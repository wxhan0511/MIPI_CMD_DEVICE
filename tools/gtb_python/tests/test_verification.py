import unittest
from gtb_port.verification import read_gc7272_crc


class Engine:
    chip_index = 6

    def __init__(self, residue=0):
        self.regs = {0x200: bytes(4), 0x20c: bytes(4), 0x218: bytes(4)}
        self.writes = []
        self.residue = residue
        self.sleep = lambda seconds: None

    def read_register(self, offset, length):
        if offset == 0x230:
            count = int.from_bytes(self.regs[0x218][2:], "little")
            return (self.residue if count == 32768 else 0x354CF33F).to_bytes(4, "little")
        return self.regs[offset]

    def write_register(self, offset, value):
        self.writes.append((offset, bytes(value)))
        self.regs[offset] = bytes(value) + self.regs[offset][len(value):]


class VerificationTests(unittest.TestCase):
    def test_engine_ranges_and_endianness(self):
        engine = Engine()
        result = read_gc7272_crc(engine)
        self.assertEqual(result.full_residue, 0)
        self.assertEqual(result.hardware_crc, 0x354CF33F)
        self.assertEqual([v[2:] for a, v in engine.writes if a == 0x218], [b"\x00\x80", b"\xfc\x7f"])
        self.assertEqual(engine.regs[0x20c][0] & 1, 0)

    def test_bad_residue_does_not_claim_firmware_crc(self):
        result = read_gc7272_crc(Engine(0x12345678))
        self.assertEqual(result.full_residue, 0x12345678)
        self.assertIsNone(result.hardware_crc)


if __name__ == "__main__":
    unittest.main()
