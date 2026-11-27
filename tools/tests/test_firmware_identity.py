"""Host-side integrity checks; no hardware access."""
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import zlib
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('finalize', ROOT / 'tools/finalize_firmware.py')
finalize = importlib.util.module_from_spec(spec)
spec.loader.exec_module(finalize)


class FirmwareIdentityTests(unittest.TestCase):
    def test_power_hash_crc_and_tampering(self):
        raw = bytearray(0x80000)
        struct.pack_into('<II', raw, 0, 0x20010000, 0x08010101)
        image, crc = finalize.finalize_app(raw)
        finalize.verify_app(image, crc)
        self.assertEqual(finalize.finalize_app(image)[0], image)
        changed = bytearray(image)
        changed[123] ^= 1
        with self.assertRaises(SystemExit):
            finalize.verify_app(changed, crc)

    def test_built_firmware_identities(self):
        paths = [ROOT / 'build/GC5_MIPI_CMD_DEVICE_Firmware_V0.0.0.1.bin',
                 Path('D:/Project/gtb_40_to_50_baseboard_migrate/build/GC5_MIDDLE_DEVICE_Firmware_V0.0.0.1.bin')]
        for path in paths:
            with self.subTest(path=path):
                image = path.read_bytes()
                info = json.loads(path.with_suffix('.identity.json').read_text())
                offset, length = info['crc_range']
                crc = zlib.crc32(image[offset:offset+length]) & 0xffffffff
                self.assertEqual('%08X' % crc, info['crc32'])
                self.assertEqual(struct.unpack_from('<I', image, info['crc_offset'])[0], crc)

if __name__ == '__main__':
    unittest.main()
