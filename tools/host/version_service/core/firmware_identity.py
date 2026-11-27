"""Read-only identities plus explicit publication to the power-board screen."""
import hashlib
import json
from pathlib import Path

from config import config
from core import ota_storage


def local_identity():
    # Hash a canonical file inventory, not a ZIP and not the stale .git HEAD.
    with ota_storage.update_lock(config):
        files = ota_storage.source_files(Path(config.BASE_DIR))
        records = []
        for name, path in sorted(files.items()):
            records.append([name, ota_storage.digest(path)])
        content = json.dumps(records, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return dict(version=str(config.VERSION), sha256=hashlib.sha256(content).hexdigest(),
                hash_schema='gcv5-source-inventory-sha256-v1', file_count=len(records))


def _power_exchange(power, command, payload=()):
    status, response = power._spi_exchange_frame([0xA0, command], list(payload), timeout=10.0)
    if int(status) != 0 or len(response) != 64 or response[:2] != [0xA0, command]:
        raise RuntimeError('Power board response failed: command 0x%02X' % command)
    return bytes(response)


def power_identity(power):
    response = _power_exchange(power, 0x11)
    result = dict(version='.'.join(map(str, response[3:7])), crc32=None, crc_status='UNSUPPORTED')
    if response[7:11] == b'CRC1':
        result.update(crc32='%08X' % int.from_bytes(response[11:15], 'little'), crc_status='OK')
    return result


def publish(power, slot, identity):
    version = str(identity.get('version') or 'Unavailable').encode('ascii', 'replace')[:20].ljust(20, b'\0')
    digest = identity.get('sha256') if slot == 3 else identity.get('crc32')
    value = bytes(32)
    if digest:
        value = bytes.fromhex(digest) if slot == 3 else int(digest, 16).to_bytes(4, 'little') + bytes(28)
    payload = bytes([slot, bool(digest)]) + version + value
    _power_exchange(power, 0x35, payload)


def query_firmware():
    from web.extensions import get_dispatcher, HAL_OBJS
    from hal.hal_base import HalBase
    from app.GTB.middle_board import shared_device, hardware_session, Client, Transport, check_identity
    get_dispatcher()
    power = HAL_OBJS.get('power')
    if power is None or not hasattr(power, '_spi_exchange_frame'):
        raise RuntimeError('Real power-board HAL is unavailable')
    result = dict(linux=local_identity(), errors={})
    with hardware_session(HalBase._hw_lock):
        try:
            result['power'] = power_identity(power)
        except Exception as exc:
            result['power'] = dict(version=None, crc32=None)
            result['errors']['power'] = str(exc)
        for target in (1, 2):
            key = 'interface%d' % target
            try:
                with shared_device(target) as device:
                    client = Client(Transport(device))
                    info = check_identity(client.sync())
                    if info['mode'] != 0:
                        raise RuntimeError('Interface board is in Boot mode')
                    result[key] = client.firmware_identity()
            except Exception as exc:
                result[key] = dict(version=None, crc32=None)
                result['errors'][key] = str(exc)
        # Do not send an unsupported command to an older power board.
        if result['power'].get('crc_status') == 'OK':
            try:
                for slot, name in enumerate(('power', 'interface1', 'interface2', 'linux')):
                    publish(power, slot, result[name])
                result['screen_updated'] = True
            except Exception as exc:
                result['errors']['screen'] = str(exc)
                result['screen_updated'] = False
        else:
            result['screen_updated'] = False
            result['errors']['screen'] = 'Power board needs firmware identity support'
    return result
