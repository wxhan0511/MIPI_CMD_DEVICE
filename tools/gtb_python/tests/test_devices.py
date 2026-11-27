import unittest

from gtb_port.devices import (DeviceClient, UnsupportedChipError,
                              idm_read_chunks, idm_write_packets)
from gtb_port.protocol import (GTBClient, ProtocolError, TransportTimeout,
                               feedback_packet, packet)


ACK = packet(0xED, b"\x00\x01\xed")


class FakeTransport:
    def __init__(self, replies=()):
        self.replies = list(replies)
        self.writes = []

    def write(self, payload):
        self.writes.append(payload)

    def read(self, timeout_ms=100):
        if not self.replies:
            raise TransportTimeout("fake timeout")
        return self.replies.pop(0)

    def close(self):
        raise AssertionError("DeviceClient must not own the transport")


def reply(mode, data):
    return packet(0xF9 + mode, bytes((0, 2, 2, 0, 0, len(data))) + data)


class DeviceTests(unittest.TestCase):
    def test_all_indices_write_framing_and_increment(self):
        for chip in range(14):
            for mode in (0, 1):
                with self.subTest(chip=chip, mode=mode):
                    prefix = b"\x95\x27" if chip < 2 else (b"" if mode == 0 else b"\x4c")
                    size = 50 - len(prefix)
                    reports = idm_write_packets(chip, mode, 0x40000090, bytes(range(size + 1)))
                    self.assertEqual(reports[0][:8], bytes((64, 249 + mode, 0, 1, 2, 0, 0, 56)))
                    self.assertEqual(reports[0][8:14 + len(prefix)], prefix + bytes.fromhex("05 fa c0 00 00 90"))
                    self.assertEqual(reports[1][5], 1)
                    self.assertEqual(reports[1][10 + len(prefix):14 + len(prefix)],
                                     (0xC0000090 + size).to_bytes(4, "big"))
                    self.assertEqual(reports[1][14 + len(prefix)], size)
                    self.assertEqual(reports[1][15 + len(prefix):], reports[0][15 + len(prefix):])

    def test_read_commands_and_noncontinuous_flag(self):
        for chip in range(14):
            for continuous in (True, False):
                chunks = idm_read_chunks(chip, 0, 0x1234, 53, continuous=continuous)
                prefix = b"\x95\x27" if chip < 2 else b""
                addr = 0x80001234 if continuous else 0x1234
                self.assertEqual(chunks[0].command[8:14 + len(prefix)],
                                 prefix + b"\x04\xfb" + addr.to_bytes(4, "big"))
                self.assertEqual(chunks[1].command[5], 1)
                self.assertEqual(len(chunks[0].outgoing), 52)
                self.assertEqual(len(chunks[1].outgoing), 1)
                spi = idm_read_chunks(chip, 1, 0x1234, 48, continuous=continuous)
                self.assertIsNone(spi[0].command)
                self.assertEqual(spi[0].outgoing[:9], b"\x4c\x04\xfb" + addr.to_bytes(4, "big") + b"\xff\xff")
                self.assertEqual(len(spi[0].outgoing), 56)
                self.assertEqual(len(spi[1].outgoing), 10)

    def test_client_i2c_read_and_ddi_mapping(self):
        fake = FakeTransport([ACK, reply(0, bytes(range(52))), ACK, reply(0, b"z")])
        client = DeviceClient(GTBClient(fake), 13)
        self.assertEqual(client.read_ddi(0x57A0, 53), bytes(range(52)) + b"z")
        self.assertEqual(fake.writes[1][8:14], bytes.fromhex("04 fb d0 00 57 a0"))
        self.assertEqual(fake.writes[3][8:14], bytes.fromhex("04 fb d0 00 57 d4"))
        self.assertEqual(fake.writes[-1], feedback_packet(False))

    def test_spi_strips_echo(self):
        fake = FakeTransport([reply(1, b"123456789" + b"x" * 47), reply(1, b"123456789z")])
        self.assertEqual(DeviceClient(fake, 0, 1).read_idm(0x20, 48), b"x" * 47 + b"z")

    def test_failure_disables_feedback_and_stops(self):
        for operation in (lambda c: c.read_idm(0, 100), lambda c: c.write_idm(0, bytes(100))):
            fake = FakeTransport()
            with self.assertRaises(TransportTimeout):
                operation(DeviceClient(fake, 4))
            self.assertEqual(len(fake.writes), 3)
            self.assertEqual(fake.writes[-1], feedback_packet(False))

    def test_validation_happens_before_io(self):
        fake = FakeTransport()
        client = DeviceClient(fake, 5)
        with self.assertRaises(ProtocolError):
            client.exit_idm(0x26)  # chip 5 exit reconfigures the source speed
        for chip in (-1, 14, True, "0"):
            with self.assertRaises(UnsupportedChipError):
                DeviceClient(fake, chip)
        for op in (lambda: client.write_idm(0xFFFFFFFF, b"xx"),
                   lambda: client.read_idm(0, 52 * 256),
                   lambda: client.write_idm(0, bytes(50 * 256)),
                   lambda: client.write_register(-1, b"x")):
            with self.assertRaises(ProtocolError):
                op()
        self.assertEqual(fake.writes, [])

    def test_chip_zero_reset_and_forced_i2c_entry_exit(self):
        fake = FakeTransport([ACK, ACK])
        sleeps = []
        client = DeviceClient(fake, 0, 1, sleep=sleeps.append)
        client.enter_idm(2, speed=7)
        self.assertEqual([p[:5] for p in fake.writes[2:5]],
                         [bytes.fromhex(s) for s in ("40 f3 01 08 01", "40 f3 01 08 00", "40 f3 01 08 01")])
        self.assertEqual(fake.writes[6][1], 0xF9)
        self.assertEqual(fake.writes[6][8:12], bytes.fromhex("95 27 0f f0"))
        client.exit_idm(2)
        self.assertEqual(fake.writes[-1][:5], bytes.fromhex("40 f8 01 c8 02"))
        self.assertEqual(sleeps, [0.005])

    def test_chip_one_entry_and_special_exit(self):
        fake = FakeTransport([ACK] * 4)
        sleeps = []
        client = DeviceClient(fake, 1, 1, sleep=sleeps.append)
        client.enter_idm(0x26, speed=2)
        client.exit_idm(0x26)
        writes = [p for p in fake.writes if p[1] == 0xF9]
        self.assertEqual([p[8:16] for p in writes[1:]],
                         [bytes.fromhex(s) for s in ("95 27 05 fa d0 00 ff 00", "95 27 05 fa d0 00 ff 00", "95 27 05 fa d0 00 04 a0")])
        self.assertEqual([p[16:16 + p[7] - 8] for p in writes[1:]], [b"\x55\xaa\x66", b"\x26", b"\x00"])
        self.assertEqual(sleeps, [0.6, 0.05])

    def test_key_entry_register_update_and_exit(self):
        for chip in (2, 3, 4):
            for mode in (0, 1):
                with self.subTest(chip=chip, mode=mode):
                    replies = [ACK, ACK]
                    if chip in (2, 3) and mode == 0:
                        replies += [ACK, reply(0, b"\xaa\xbb\xcd\xef"), ACK]
                    replies += [ACK]
                    fake = FakeTransport(replies)
                    client = DeviceClient(fake, chip, mode)
                    client.enter_idm(0x26, speed=3)
                    client.exit_idm(0x26)
                    data = [p for p in fake.writes if p[1] == 249 + mode]
                    self.assertEqual(data[0][3], 0x65)
                    self.assertEqual(data[1][7], 56)
                    self.assertEqual(data[2][7], 8 + mode)
                    self.assertEqual(data[2][5], 1)
                    self.assertEqual(data[3][5:8], b"\xdd\xee\xff")
                    self.assertEqual(data[-1][8:10 + mode], (b"\x4c" if mode else b"") + b"\x0a\xf5")
                    if chip in (2, 3) and mode == 0:
                        self.assertEqual(data[-2][8:18], bytes.fromhex("05 fa c0 00 00 90 01 00 c0 ef"))
                    self.assertEqual(fake.replies, [])

    def test_later_chips_both_interfaces_and_option_branches(self):
        for chip in range(5, 14):
            for mode in (0, 1):
                for option in (False, True):
                    with self.subTest(chip=chip, mode=mode, option=option):
                        fake = RegisterTransport()
                        client = DeviceClient(fake, chip, mode, idm_option_enable=option)
                        client.enter_idm(0x12, speed=7)
                        entered = list(fake.register_writes)
                        has_option = chip in (6, 9, 11, 12, 13) and (option or chip == 9)
                        expected = []
                        if has_option:
                            expected += option_writes(option)
                        if mode == 0 and chip != 10:
                            expected.append((0x40000090, b"\x01\x00\x40\x4f"))
                        self.assertEqual(entered, expected)
                        fake.register_writes.clear()
                        client.exit_idm(0x12)
                        expected = option_writes(False) if option and chip in (6, 9, 11, 12, 13) else []
                        self.assertEqual(fake.register_writes, expected)
                        disables = [p for p in fake.writes if p[1] == 249 + mode and p[8:8 + p[7]] ==
                                    ((b"\x24" if mode else b"") + b"\x0a\xf5")]
                        self.assertEqual(len(disables), 1)
                        addresses = [p[4] for p in fake.writes if p[1:4] == b"\xf8\x01\xc8"]
                        self.assertEqual(addresses, ([0x12, 0x12] if chip == 5 else [0x12]) if mode == 0 else [])

    def test_exact_enter_retry_addresses_for_every_later_index(self):
        for chip in range(5, 14):
            for address in (0x12, 0x26):
                fake = RegisterTransport(fail_ends=2 if address != 0x26 else 1)
                DeviceClient(fake, chip).enter_idm(address, speed=9)
                expected = [0x26, 0x26] if address == 0x26 else [0x12, 0x26, 0x12 if chip in (5, 7, 8, 9) else 0x26]
                self.assertEqual([p[4] for p in fake.writes if p[1:4] == b"\xf8\x01\xc8"], expected)
                self.assertEqual(fake.ends, len(expected))
            fake = RegisterTransport(fail_ends=10)
            with self.assertRaises(ProtocolError):
                DeviceClient(fake, chip, 1).enter_idm(0x12, speed=1)
            self.assertEqual(fake.ends, 1)

    def test_retry_exhaustion_and_post_enable_read_failure(self):
        fake = RegisterTransport(fail_ends=10)
        with self.assertRaises(ProtocolError):
            DeviceClient(fake, 6).enter_idm(0x12, speed=1)
        self.assertEqual(fake.ends, 3)
        self.assertEqual(fake.writes[-1], feedback_packet(False))
        fake = RegisterTransport(fail_register_reads=1)
        DeviceClient(fake, 6).enter_idm(0x26, speed=1)
        self.assertEqual(fake.ends, 2)
        # Failed source read still leads to the zero-initialized register write,
        # then the accumulated error causes the complete entry retry.
        self.assertEqual(fake.register_writes, [(0x40000090, b"\x01\x00\x00\x00"),
                                                (0x40000090, b"\x01\x00\x40\x4f")])

    def test_exit_fallback_and_chip_five_speed_dependency(self):
        for chip in range(5, 14):
            fake = RegisterTransport(fail_disables=1)
            DeviceClient(fake, chip, interface_speed=8).exit_idm(0x12)
            self.assertEqual(fake.disables, 2)
            settings = [p[:6] for p in fake.writes if p[1] == 0xF8]
            expected = [bytes.fromhex(s) for s in ("40 f8 01 c8 12 00", "40 f8 01 d8 00 08",
                                                   "40 f8 01 c8 26 00", "40 f8 01 d8 00 08")] if chip == 5 else []
            self.assertEqual(settings, expected)
            fake = RegisterTransport(fail_disables=1)
            with self.assertRaises(ProtocolError):
                DeviceClient(fake, chip, 1).exit_idm(0x12)
            self.assertEqual(fake.disables, 1)

    def test_option_exit_preserves_source_ignored_error_counter(self):
        fake = RegisterTransport(fail_register_reads=1)
        DeviceClient(fake, 6, idm_option_enable=True).exit_idm(0x26)
        self.assertEqual(fake.disables, 1)
        # TP_DP_Select failed; the remaining page/bit sequence still ran.
        self.assertEqual(fake.register_writes, option_writes(False)[1:])


def option_writes(enabled):
    return [(0x40000094, b"\x4f\x4f\xcf\x4f"),
            (0x5000FFA0, b"\x55\xaa\x66"), (0x5000FFA0, b"\x26"),
            (0x500057A0, b"\x4f" if enabled else b"\x4b"),
            (0x5000FF00, b"\x55\xaa\x66"), (0x5000FF00, b"\x10")]


class RegisterTransport:
    """Offline bridge simulator with deterministic 4f data and fault injection."""
    def __init__(self, *, fail_ends=0, fail_disables=0, fail_register_reads=0):
        self.writes = []
        self.register_writes = []
        self.fail_ends = fail_ends
        self.fail_disables = fail_disables
        self.fail_register_reads = fail_register_reads
        self.ends = 0
        self.disables = 0

    def write(self, payload):
        self.writes.append(payload)
        if payload[1] not in (0xF9, 0xFA) or payload[3] != 1:
            return
        body = payload[8:8 + payload[7]]
        if payload[1] == 0xFA:
            body = body[1:]
        if body[:2] == b"\x05\xfa":
            self.register_writes.append((int.from_bytes(body[2:6], "big") & 0x7FFFFFFF, body[6:]))

    def read(self, timeout_ms=100):
        p = self.writes[-1]
        if p[5:8] == b"\xdd\xee\xff":
            self.ends += 1
            if self.fail_ends:
                self.fail_ends -= 1
                return packet(0xED, b"\x00\x00\xed")
        body = p[8:8 + p[7]]
        if p[1] == 0xFA:
            body = body[1:]
        if body == b"\x0a\xf5":
            self.disables += 1
            if self.fail_disables:
                self.fail_disables -= 1
                return packet(0xED, b"\x00\x00\xed")
        if p[3] == 2:
            if self.fail_register_reads:
                self.fail_register_reads -= 1
                raise TransportTimeout("injected register read failure")
            return reply(p[1] - 0xF9, b"\x4f" * p[7])
        return ACK

    def close(self):
        raise AssertionError("not owned")


if __name__ == "__main__":
    unittest.main()
