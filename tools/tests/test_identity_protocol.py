"""Exercise identity decoding/publication without opening GPIO or SPI."""
import importlib.util
from pathlib import Path
import struct
import sys
import types
import unittest
from contextlib import nullcontext
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2] / 'tools/host/version_service'
sys.path.insert(0, str(ROOT / 'app/GTB/spi_client'))
from stm32_spi_gtb.client import Client, DeviceError
from stm32_spi_gtb.codec import Op, Status, encode, response, ProtocolError

sys.modules['config'] = types.SimpleNamespace(config=types.SimpleNamespace(VERSION='1.4.0'))
sys.modules['core'] = types.SimpleNamespace(ota_storage=types.SimpleNamespace())
spec = importlib.util.spec_from_file_location('identity', ROOT / 'core/firmware_identity.py')
identity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(identity)


class ProtocolTests(unittest.TestCase):
    def test_clean_session_skips_recovery_only(self):
        for clean in (False, True):
            recovered = []
            transport = types.SimpleNamespace(device=types.SimpleNamespace(recover_required=not clean),
                                              recover=lambda: recovered.append(True))
            c = Client(transport)
            payload = struct.pack('<III', 1, 2, 3) + bytes(4)
            c.rpc = lambda op: types.SimpleNamespace(payload=payload)
            self.assertEqual(c.sync()['mode'], 0)
            self.assertEqual(len(recovered), 0 if clean else 1)

    def test_identity_complete_wire_frame(self):
        payload = b'CRC1' + bytes([0, 0, 0, 1]) + struct.pack('<I', 0xEB357B0D)
        raw = encode(int(Op.IDENTITY) | 0x80, 42, payload)
        frame = response(raw, Op.IDENTITY, 42)
        c = Client(None)
        c.rpc = lambda op: frame
        self.assertEqual(c.firmware_identity()['crc32'], 'EB357B0D')
        for bad in (b'', payload[:-1], payload + b'\0'):
            with self.assertRaises(ProtocolError):
                response(encode(int(Op.IDENTITY) | 0x80, 42, bad), Op.IDENTITY, 42)
        unsupported = response(encode(int(Op.IDENTITY) | 0x80, 42, status=Status.UNSUPPORTED), Op.IDENTITY, 42)
        self.assertEqual(unsupported.status, Status.UNSUPPORTED)

    def test_both_boards_queried_even_when_one_fails(self):
        targets, slots = [], []
        def device(target):
            targets.append(target)
            if target == 1: raise RuntimeError('Board 1 disconnected')
            return nullcontext(object())
        client = types.SimpleNamespace(sync=lambda: {'mode': 0},
                                       firmware_identity=lambda: dict(version='0.0.0.1', crc32='12345678'))
        power = types.SimpleNamespace(_spi_exchange_frame=lambda: None)
        modules = {
            'web.extensions': types.SimpleNamespace(get_dispatcher=lambda: None, HAL_OBJS={'power': power}),
            'hal.hal_base': types.SimpleNamespace(HalBase=types.SimpleNamespace(_hw_lock=None)),
            'app.GTB.middle_board': types.SimpleNamespace(shared_device=device,
                hardware_session=lambda lock: nullcontext(), Client=lambda t: client,
                Transport=lambda d: d, check_identity=lambda i: i),
        }
        with patch.dict(sys.modules, modules), \
             patch.object(identity, 'local_identity', return_value={'version': '1.4.0', 'sha256': '01'*32}), \
             patch.object(identity, 'power_identity', return_value={'version': '0.0.0.1', 'crc32': '12345678', 'crc_status': 'OK'}), \
             patch.object(identity, 'publish', side_effect=lambda p,s,i: slots.append(s)):
            result = identity.query_firmware()
        self.assertEqual(targets, [1, 2])
        self.assertEqual(slots, [0, 1, 2, 3])
        self.assertIn('interface1', result['errors'])
        self.assertEqual(result['interface2']['crc32'], '12345678')
        self.assertTrue(result['screen_updated'])

    def test_interface_identity(self):
        c = Client(None)
        c.rpc = lambda op: types.SimpleNamespace(payload=b'CRC1'+bytes([0, 0, 0, 1])+bytes([0x78,0x56,0x34,0x12]))
        result = c.firmware_identity()
        self.assertEqual(result['version'], '0.0.0.1')
        self.assertEqual(result['crc32'], '12345678')

    def test_legacy_fallback(self):
        c = Client(None)
        def rpc(op):
            if op == Op.IDENTITY:
                raise DeviceError(op, types.SimpleNamespace(status=Status.UNSUPPORTED, seq=1, payload=b''))
            return types.SimpleNamespace(payload=struct.pack('<III', 0, 0, 1))
        c.rpc = rpc
        self.assertEqual(c.firmware_identity()['version'], '0.0.01')
        self.assertIsNone(c.firmware_identity()['crc32'])

    def test_invalid_identity(self):
        c = Client(None)
        c.rpc = lambda op: types.SimpleNamespace(payload=b'SHA1'+bytes(36))
        with self.assertRaises(ValueError): c.firmware_identity()

    def test_power_and_screen_wire(self):
        calls = []
        def exchange(header, payload, **kwargs):
            calls.append((header, payload))
            response = bytearray(64)
            response[:2] = bytes(header)
            if header[1] == 0x11:
                response[3:7] = bytes([0, 0, 0, 1])
                response[7:11] = b'CRC1'
                response[11:15] = bytes([0x78,0x56,0x34,0x12])
            return 0, list(response)
        power = types.SimpleNamespace(_spi_exchange_frame=exchange)
        result = identity.power_identity(power)
        identity.publish(power, 2, result)
        header, payload = calls[-1]
        self.assertEqual(header, [0xA0, 0x35])
        self.assertEqual(len(payload), 54)
        self.assertEqual(payload[:2], [2, 1])
        self.assertEqual(bytes(payload[22:26]), bytes([0x78,0x56,0x34,0x12]))
        identity.publish(power, 3, dict(version='1.4.0', sha256=bytes(range(32)).hex()))
        self.assertEqual(bytes(calls[-1][1][22:]), bytes(range(32)))
        power._spi_exchange_frame = lambda *a, **k: (0, [0] * 64)
        with self.assertRaises(RuntimeError): identity.power_identity(power)

if __name__ == '__main__': unittest.main()
