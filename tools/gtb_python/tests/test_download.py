import hashlib
import unittest

from gtb_port.devices import DeviceClient, UnsupportedChipError
from gtb_port.download import (IMAGE_SIZE, RAM_BASE, VerificationError,
                                download_ram, ram_download_packets)
from gtb_port.protocol import DeviceError, ProtocolError, feedback_packet, packet


IMAGE = bytes(range(256)) * 256
DIGEST = hashlib.sha256(IMAGE).hexdigest()
ACK = packet(0xED, b"\x00\x01\xed")


class MemoryTransport:
    """Offline IDM memory/ACK model; records when execution would be enabled."""
    def __init__(self, *, corrupt_at=None, fail_at=None, fail_exit=False):
        self.writes = []
        self.ram = bytearray(IMAGE_SIZE)
        self.corrupt_at = corrupt_at
        self.fail_at = fail_at
        self.fail_exit = fail_exit
        self.read_address = None
        self.remapped = False
        self.exited = False
        self.verified_reads = 0
        self.pending = ACK

    def write(self, p):
        self.writes.append(p)
        if p[1] not in (0xF9, 0xFA) or p[3] not in (1, 2):
            return
        if p[5:8] == b"\xdd\xee\xff":
            self.pending = ACK
            return
        mode = p[1] - 0xF9
        body = p[8:8 + p[7]]
        if mode:
            body = body[1:]
        self.pending = ACK
        if p[3] == 2:
            address = int.from_bytes(body[2:6], "big") & 0x7FFFFFFF if mode else self.read_address
            size = p[7] - 9 if mode else p[7]
            if RAM_BASE <= address < RAM_BASE + IMAGE_SIZE:
                offset = address - RAM_BASE
                data = bytearray(self.ram[offset:offset + size])
                if self.corrupt_at is not None and offset <= self.corrupt_at < offset + size:
                    data[self.corrupt_at - offset] ^= 1
                self.verified_reads += size
            else:
                data = bytes(size)
            data = (bytes(9) if mode else b"") + data
            self.pending = packet(p[1], bytes((0, 2, 2, p[5], 0, len(data))) + data)
        elif body[:2] == b"\x04\xfb":
            self.read_address = int.from_bytes(body[2:6], "big") & 0x7FFFFFFF
        elif body[:2] == b"\x05\xfa":
            address = int.from_bytes(body[2:6], "big")
            if address == 0x40000050:
                if self.verified_reads != IMAGE_SIZE:
                    raise AssertionError("remap before full verification")
                self.remapped = True
            address &= 0x7FFFFFFF
            if RAM_BASE <= address < RAM_BASE + IMAGE_SIZE:
                offset = address - RAM_BASE
                if offset == self.fail_at:
                    self.pending = packet(0xED, b"\x00\x00\xed")
                else:
                    self.ram[offset:offset + len(body) - 6] = body[6:]
        elif body == b"\x0a\xf5":
            self.exited = True
            if self.fail_exit:
                self.pending = packet(0xED, b"\x00\x00\xed")

    def read(self, timeout_ms=100):
        return self.pending

    def close(self):
        raise AssertionError("caller owns transport")


def run_download(fake, mode=0, **overrides):
    options = dict(expected_sha256=DIGEST, idm_address=0x26, exit_address=0x26,
                   speed=2, bus_mode=False if mode == 0 else 2, t2_enable=False)
    options.update(overrides)
    return download_ram(DeviceClient(fake, 6, mode, i2c_address=0x26), IMAGE, **options)


class DownloadTests(unittest.TestCase):
    def test_packet_vectors_index_rollover_and_last_packet(self):
        for mode, capacity, count in ((0, 50, 1311), (1, 49, 1338)):
            reports = ram_download_packets(IMAGE, mode, i2c_address=0x26)
            prefix = b"" if mode == 0 else b"\x4c"
            self.assertEqual(len(reports), count)
            self.assertEqual(reports[0][8:14 + mode], prefix + bytes.fromhex("05 fa 80 02 00 00"))
            self.assertEqual(reports[255][2], 0)
            self.assertEqual(reports[255][5], 255)
            self.assertEqual(reports[256][2], 1)
            self.assertEqual(reports[256][5], 0)
            self.assertEqual(reports[-1][10 + mode:14 + mode],
                             (0x80020000 + (count - 1) * capacity).to_bytes(4, "big"))
            reconstructed = b"".join(p[14 + mode:8 + p[7]] for p in reports)
            self.assertEqual(reconstructed, IMAGE)
            self.assertEqual(reports[-1][8 + reports[-1][7]:], reports[-2][8 + reports[-1][7]:])

    def test_complete_download_and_full_verification_both_buses(self):
        for mode in (0, 1):
            fake = MemoryTransport()
            result = run_download(fake, mode, t2_enable=True)
            self.assertEqual(fake.ram, IMAGE)
            self.assertEqual(result.bytes_written, IMAGE_SIZE)
            self.assertEqual(result.bytes_verified, IMAGE_SIZE)
            self.assertEqual(result.sha256, DIGEST)
            self.assertTrue(result.remapped and fake.remapped and fake.exited)
            self.assertEqual(fake.writes[-1], feedback_packet(False))
            self.assertIn(packet(0xFB, b"\x01\x09\x00\x02"), fake.writes)
            self.assertEqual(fake.writes[0], packet(0xFC, b"\x00\x01") if mode == 0 else
                             packet(0xF8, b"\x02\xb8\x00\x00\x02"))
            self.assertIn(packet(0xF8, bytes((mode + 1, 0xD8, 0, 2))), fake.writes)
            # Host end always has flash_en=false (payload byte 2 = zero).
            ends = [p for p in fake.writes if p[1] == 249 + mode and p[5:8] == b"\xdd\xee\xff"]
            self.assertEqual(len(ends), 2)  # entry keys and RAM transfer
            self.assertTrue(all(p[2] == 0 for p in ends))

    def test_any_readback_corruption_blocks_remap_and_exit(self):
        for offset in (0, 8192, IMAGE_SIZE - 12, IMAGE_SIZE - 1):
            fake = MemoryTransport(corrupt_at=offset)
            with self.assertRaisesRegex(VerificationError, f"0x{offset:04x}"):
                run_download(fake)
            self.assertFalse(fake.remapped or fake.exited)
            self.assertEqual(fake.writes[-1], feedback_packet(False))

    def test_failed_write_stops_without_execution_or_image_retry(self):
        fake = MemoryTransport(fail_at=50)
        with self.assertRaises(DeviceError):
            run_download(fake)
        self.assertEqual(fake.ram[:50], IMAGE[:50])
        self.assertEqual(fake.ram[50:], bytes(IMAGE_SIZE - 50))
        self.assertEqual(fake.verified_reads, 0)
        self.assertFalse(fake.remapped or fake.exited)
        self.assertEqual(fake.writes[-1], feedback_packet(False))

    def test_exit_failure_does_not_report_download_success(self):
        fake = MemoryTransport(fail_exit=True)
        with self.assertRaises(DeviceError):
            run_download(fake)
        self.assertTrue(fake.remapped)
        self.assertEqual(fake.writes[-1], feedback_packet(False))

    def test_preflight_rejections_do_not_touch_transport(self):
        for settings in (dict(expected_sha256="0" * 64), dict(expected_sha256="invalid"),
                         dict(idm_address=128), dict(exit_address=-1), dict(speed=256),
                         dict(bus_mode=0), dict(t2_enable=1)):
            fake = MemoryTransport()
            with self.assertRaises(ProtocolError):
                run_download(fake, **settings)
            self.assertEqual(fake.writes, [])
        fake = MemoryTransport()
        with self.assertRaises(UnsupportedChipError):
            download_ram(DeviceClient(fake, 5), IMAGE, expected_sha256=DIGEST,
                         idm_address=38, exit_address=38, speed=1, bus_mode=False, t2_enable=False)
        self.assertEqual(fake.writes, [])
        for size in (0, 65535, 65537, 131072):
            with self.assertRaises(ProtocolError):
                ram_download_packets(bytes(size), 0, i2c_address=38)


if __name__ == "__main__":
    unittest.main()
