import ipaddress
import subprocess
import threading
import time

from core.logger import logger
from hal.hal_base import StatusCode
from core.wifi_config import snapshot


WIFI_INTERFACE = "wlan0"

PANEL_EVENT_NEXT_WIFI = 1
NET_OFFLINE = 0
NET_CONNECTING = 1
NET_CONNECTED = 2
NET_FAILED = 3


class WifiPanelManager:
    """处理电源板启动长按事件，循环切换已保存的 Wi-Fi。"""

    def __init__(self, meter):
        self._meter = meter
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name="wifi-panel-manager", daemon=True)
        self._last_sync = 0.0
        self._deadline = time.monotonic() + 30.0

    def start(self):
        self._thread.start()

    @staticmethod
    def _run_command(args, timeout=15):
        return subprocess.run(
            args,
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    def _active_profile(self):
        result = self._run_command([
            "nmcli", "-t", "-f", "NAME,TYPE,DEVICE",
            "connection", "show", "--active",
        ])
        if result.returncode != 0:
            return ""
        for line in result.stdout.splitlines():
            fields = line.split(":")
            if len(fields) >= 3 and fields[1] == "802-11-wireless" and fields[2] == WIFI_INTERFACE:
                return fields[0]
        return ""

    def _visible_ssids(self):
        result = self._run_command([
            "nmcli", "--escape", "no", "-t", "-f", "SSID", "device", "wifi", "list",
            "ifname", WIFI_INTERFACE, "--rescan", "yes",
        ], timeout=20)
        if result.returncode != 0:
            logger.warning("WiFi scan failed: %s", result.stderr.strip())
            return set()
        return {line.strip() for line in result.stdout.splitlines() if line.strip()}

    @staticmethod
    def _interface_ipv4():
        result = WifiPanelManager._run_command([
            "ip", "-4", "-o", "addr", "show", "dev", WIFI_INTERFACE,
            "scope", "global",
        ])
        if result.returncode != 0:
            return "0.0.0.0"
        for line in result.stdout.splitlines():
            fields = line.split()
            if "inet" not in fields:
                continue
            try:
                address = fields[fields.index("inet") + 1].split("/", 1)[0]
                return str(ipaddress.ip_address(address))
            except (ValueError, IndexError):
                continue
        return "0.0.0.0"

    def _profile_index(self, profile):
        try:
            return [n['profile'] for n in snapshot()[0]].index(profile)
        except ValueError:
            return 0xFF

    def _send_current_network(self):
        profile = self._active_profile()
        ipv4 = self._interface_ipv4()
        state = NET_CONNECTED if profile and ipv4 != "0.0.0.0" else NET_OFFLINE
        names = {n['profile']: n['ssid'] for n in snapshot()[0]}
        self._meter.set_network_info(
            state, self._profile_index(profile), ipv4, names.get(profile, profile))
        self._last_sync = time.monotonic()

    def _candidate_order(self, current):
        profiles = tuple(n['profile'] for n in snapshot()[0])
        try:
            current_index = profiles.index(current)
        except ValueError:
            current_index = -1
        for offset in range(1, len(profiles) + 1):
            yield profiles[(current_index + offset) % len(profiles)]

    def _switch_next_wifi(self):
        current = self._active_profile()
        current_ip = self._interface_ipv4()
        visible = self._visible_ssids()

        self._meter.set_network_info(
            NET_CONNECTING, self._profile_index(current), current_ip, current)

        for candidate in self._candidate_order(current):
            names = {n['profile']: n['ssid'] for n in snapshot()[0]}
            if names.get(candidate, candidate) not in visible:
                logger.info("WiFi %s is not visible; trying next profile", candidate)
                continue

            if candidate == current and current_ip != "0.0.0.0":
                logger.info("No other configured WiFi is visible; keeping %s", current)
                self._send_current_network()
                return True

            logger.info("Switching WiFi from %s to %s", current or "<none>", candidate)
            result = self._run_command([
                "nmcli", "--wait", "25", "connection", "up", "id", candidate,
                "ifname", WIFI_INTERFACE,
            ], timeout=30)
            if result.returncode != 0:
                logger.warning("Failed to activate WiFi %s: %s", candidate,
                               result.stderr.strip())
                continue

            ipv4 = self._interface_ipv4()
            if ipv4 != "0.0.0.0":
                self._meter.set_network_info(
                        NET_CONNECTED, self._profile_index(candidate), ipv4, names.get(candidate, candidate))
                self._last_sync = time.monotonic()
                logger.info("WiFi switched to %s, IPv4=%s", candidate, ipv4)
                return True

        logger.warning("No configured visible WiFi could be activated")
        self._meter.set_network_info(
            NET_FAILED, self._profile_index(current), current_ip, current)
        time.sleep(2.0)
        self._send_current_network()
        return False

    def _run(self):
        # Wait for the STM32 SPI slave and LVGL task to finish booting.
        time.sleep(3.0)
        started = time.monotonic()
        protocol_ready = False
        while not self._stop.is_set() and time.monotonic() < self._deadline:
            try:
                # Never queue a panel poll behind an upgrade or other HAL job.
                # Bound READY waits by the remaining startup window.
                remaining = self._deadline - time.monotonic()
                if remaining <= 0:
                    break
                if not self._meter._hw_lock.acquire(blocking=False):
                    self._stop.wait(min(0.1, remaining))
                    continue
                try:
                    status, event_type, sequence = self._meter.get_panel_event(timeout=min(0.25, remaining / 2))
                finally:
                    self._meter._hw_lock.release()
                if status != StatusCode.OK:
                    if not protocol_ready and time.monotonic() - started < 10.0:
                        logger.warning("STM32 network-panel protocol is not ready")
                    self._stop.wait(min(5.0, max(0.0, self._deadline - time.monotonic())))
                    continue

                if not protocol_ready:
                    protocol_ready = True
                    self._send_current_network()
                    logger.info("STM32 network-panel protocol detected")

                if status == StatusCode.OK and event_type == PANEL_EVENT_NEXT_WIFI:
                    try:
                        self._switch_next_wifi()
                    finally:
                        ack_status, _ = self._meter.ack_panel_event(sequence)
                        if ack_status != StatusCode.OK:
                            logger.warning("Panel event ACK failed: seq=%s status=%s",
                                           sequence, ack_status)

                if time.monotonic() - self._last_sync >= 60.0:
                    self._send_current_network()
            except Exception:
                logger.exception("WiFi panel manager iteration failed")

            # Poll quickly during boot, then reduce SPI traffic.
            self._stop.wait(min(0.5, max(0.0, self._deadline - time.monotonic())))
        logger.info('WiFi panel startup polling stopped (30-second window ended)')


_manager = None
_manager_lock = threading.Lock()


def start_wifi_panel_manager(meter):
    global _manager
    if not hasattr(meter, "get_panel_event"):
        logger.info("WiFi panel manager disabled for mock/unsupported meter HAL")
        return None

    with _manager_lock:
        if _manager is None:
            _manager = WifiPanelManager(meter)
            _manager.start()
            logger.info("WiFi panel manager started")
        return _manager
