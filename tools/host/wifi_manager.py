"""Continuous panel polling and saved Wi-Fi / wired network selection."""
import fcntl
import ipaddress
import subprocess
import threading
import time
from pathlib import Path

from core.logger import logger
from hal.hal_base import StatusCode

PANEL_EVENT_NEXT_WIFI = 1
NET_OFFLINE, NET_CONNECTING, NET_CONNECTED, NET_FAILED = range(4)
BOOT_MARKER = '/run/gcv5-network-boot'


def fields(line):
    """Decode nmcli terse fields, including escaped ':' and backslashes."""
    result, part, escaped = [], '', False
    for char in line:
        if escaped:
            part += char
            escaped = False
        elif char == '\\':
            escaped = True
        elif char == ':':
            result.append(part)
            part = ''
        else:
            part += char
    result.append(part)
    return result


class WifiPanelManager:
    def __init__(self, meter):
        self._meter = meter
        self._stop = threading.Event()
        self._request = threading.Event()
        self._done = threading.Event()
        self._pending_sequence = None
        self._selected = None
        self._state = (NET_OFFLINE, 0xFF, '0.0.0.0', '')
        self._thread = threading.Thread(target=self._run, name='wifi-panel-manager', daemon=True)
        self._worker = threading.Thread(target=self._network_run, name='panel-network-worker', daemon=True)

    def start(self):
        self._worker.start()
        self._thread.start()

    @staticmethod
    def _run_command(args, timeout=15):
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)

    def _nm(self, *args):
        result = self._run_command(['nmcli', '-t', *args])
        if result.returncode:
            raise RuntimeError(result.stderr.strip())
        return [fields(line) for line in result.stdout.splitlines() if line]

    def _ipv4(self, interface):
        result = self._run_command(['ip', '-4', '-o', 'addr', 'show', 'dev', interface, 'scope', 'global'])
        for line in result.stdout.splitlines():
            words = line.split()
            if 'inet' in words:
                return str(ipaddress.ip_address(words[words.index('inet') + 1].split('/')[0]))
        return '0.0.0.0'

    def _active(self):
        return {row[0]: row[2] for row in self._nm('-f', 'UUID,TYPE,DEVICE', 'connection', 'show', '--active')
                if len(row) == 3 and row[1] in ('802-11-wireless', '802-3-ethernet')}

    def _candidates(self):
        devices = self._nm('-f', 'DEVICE,TYPE,STATE', 'device', 'status')
        wifi_devices = [r[0] for r in devices if r[1] == 'wifi' and r[2] not in ('unavailable', 'unmanaged')]
        visible = {}
        for device in wifi_devices:
            scan = self._run_command(['nmcli', '-t', '--escape', 'yes', '-f', 'SSID', 'device', 'wifi',
                                      'list', 'ifname', device, '--rescan', 'yes'], timeout=20)
            visible[device] = {fields(line)[0] for line in scan.stdout.splitlines()} if not scan.returncode else set()
        candidates = []
        for row in self._nm('-f', 'UUID,TYPE', 'connection', 'show'):
            uuid, kind = row
            if kind != '802-11-wireless':
                continue
            detail = self._nm('-g', '802-11-wireless.ssid,connection.interface-name', 'connection', 'show', uuid)
            ssid = detail[0][0] if detail else ''
            bound = detail[1][0] if len(detail) > 1 else ''
            for device in wifi_devices:
                if bound not in ('', '--', device) or ssid not in visible[device]:
                    continue
                candidates.append(dict(key=uuid, uuid=uuid, interface=device, name=ssid))
                break
        # Cable-carrier state, rather than merely having an Ethernet profile.
        for row in devices:
            device, kind, state = row
            if kind != 'ethernet' or state in ('unavailable', 'unmanaged'):
                continue
            try:
                carrier = Path('/sys/class/net', device, 'carrier').read_text().strip() == '1'
            except OSError:
                carrier = False
            if carrier:
                candidates.append(dict(key='wired:' + device, uuid=None, interface=device, name=device))
        # Stable order, with both user spelling GCSH/GCSZ and existing GC-SH/GC-SZ supported.
        def order(item):
            name = item['name'].upper().replace('-', '')
            priority = {'GCSH': 0, 'GCSZ': 1}.get(name, 2)
            return priority, item['name'].casefold(), item['key']
        return sorted(candidates, key=order)

    def _current_key(self, candidates):
        active = self._active()
        if self._selected and self._ipv4(self._selected['interface']) != '0.0.0.0':
            if self._selected['uuid'] in active or (self._selected['uuid'] is None and self._selected['interface'] in active.values()):
                return self._selected['key']
        # Use the actual preferred default route when recovering after service restart.
        routes = self._run_command(['ip', '-4', 'route', 'show', 'default']).stdout.splitlines()
        def metric(line):
            words = line.split()
            return int(words[words.index('metric') + 1]) if 'metric' in words else 0
        for line in sorted(routes, key=metric):
            words = line.split()
            if 'dev' not in words:
                continue
            device = words[words.index('dev') + 1]
            for item in candidates:
                if item['interface'] == device and (item['uuid'] in active or item['uuid'] is None):
                    return item['key']
        return None

    def _activate(self, item):
        active = self._active()
        device = item['interface']
        already = item['uuid'] in active if item['uuid'] else device in active.values()
        if not already:
            command = (['connection', 'up', 'uuid', item['uuid'], 'ifname', device] if item['uuid']
                       else ['device', 'connect', device])
            result = self._run_command(['nmcli', '--wait', '25', *command], timeout=30)
            if result.returncode:
                logger.warning('Network activation failed for %s: %s', item['name'], result.stderr.strip())
                return False
        if self._ipv4(device) == '0.0.0.0':
            return False
        # Select the default route without dropping other local management connections.
        for interface in sorted(set(self._active().values())):
            metric = '50' if interface == device else '600'
            result = self._run_command(['nmcli', 'device', 'modify', interface,
                                       'ipv4.route-metric', metric, 'ipv6.route-metric', metric])
            if result.returncode:
                logger.warning('Route selection failed on %s: %s', interface, result.stderr.strip())
                return False
        self._selected = item
        self._state = (NET_CONNECTED, 0xFF, self._ipv4(device), item['name'])
        logger.info('Panel selected network %s on %s, IP=%s', item['name'], device, self._state[2])
        return True

    def _switch_next_wifi(self, startup=False):
        self._state = (NET_CONNECTING, 0xFF, '0.0.0.0', '')
        candidates = self._candidates()
        current = self._current_key(candidates)
        if not startup and current in {item['key'] for item in candidates}:
            index = next(i for i, item in enumerate(candidates) if item['key'] == current)
            candidates = candidates[index + 1:] + candidates[:index + 1]
        for item in candidates:
            try:
                if self._activate(item):
                    return True
            except Exception:
                logger.exception('Network candidate failed: %s', item['name'])
        self._state = (NET_FAILED, 0xFF, '0.0.0.0', '')
        return False

    def _sync_current(self):
        active = self._active()
        if self._selected:
            device = self._selected['interface']
            if self._selected['uuid'] in active or (self._selected['uuid'] is None and device in active.values()):
                ip = self._ipv4(device)
                if ip != '0.0.0.0':
                    self._state = (NET_CONNECTED, 0xFF, ip, self._selected['name'])
                    return
        self._selected = None
        routes = self._run_command(['ip', '-4', 'route', 'show', 'default']).stdout.splitlines()
        for line in routes:
            words = line.split()
            if 'dev' in words:
                device = words[words.index('dev') + 1]
                if device in active.values():
                    ip = self._ipv4(device)
                    if ip != '0.0.0.0':
                        self._state = (NET_CONNECTED, 0xFF, ip, device)
                        return
        self._state = (NET_OFFLINE, 0xFF, '0.0.0.0', '')

    def _network_run(self):
        try:
            # /run is cleared at power-on. Service restarts do not change networks again.
            with open(BOOT_MARKER, 'a+') as marker:
                fcntl.flock(marker, fcntl.LOCK_EX)
                marker.seek(0)
                if not marker.read().strip():
                    self._switch_next_wifi(startup=True)
                    marker.write('done\n')
                    marker.flush()
        except Exception:
            logger.exception('Boot network selection failed')
        while not self._stop.is_set():
            try:
                if self._request.wait(1.0):
                    self._request.clear()
                    try:
                        self._switch_next_wifi()
                    finally:
                        self._done.set()
                    # Make a failure indication visible before refreshing actual connectivity.
                    self._stop.wait(2.0)
                else:
                    self._sync_current()
            except Exception:
                logger.exception('Panel network worker failed')

    def _poll(self):
        # Skip an occupied SPI bus rather than blocking an upgrade or measurement.
        if not self._meter._hw_lock.acquire(blocking=False):
            return
        try:
            status, event, sequence = self._meter.get_panel_event(timeout=0.25)
            if status != StatusCode.OK:
                return
            if self._pending_sequence is not None and self._done.is_set():
                # Retry only ACK, never repeat a switch because an ACK was lost.
                ack, _ = self._meter.ack_panel_event(self._pending_sequence)
                if ack == StatusCode.OK:
                    self._pending_sequence = None
                    self._done.clear()
                return
            if event == PANEL_EVENT_NEXT_WIFI and self._pending_sequence is None:
                self._pending_sequence = sequence
                self._request.set()
            self._meter.set_network_info(*self._state)
        finally:
            self._meter._hw_lock.release()

    def _run(self):
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self._poll()
            except Exception:
                logger.exception('WiFi panel poll failed')
            self._stop.wait(max(0.0, 1.0 - (time.monotonic() - started)))


_manager = None
_manager_lock = threading.Lock()


def start_wifi_panel_manager(meter):
    global _manager
    if not hasattr(meter, 'get_panel_event'):
        return None
    with _manager_lock:
        if _manager is None:
            _manager = WifiPanelManager(meter)
            _manager.start()
            logger.info('Continuous 1-second panel network polling started')
        return _manager
