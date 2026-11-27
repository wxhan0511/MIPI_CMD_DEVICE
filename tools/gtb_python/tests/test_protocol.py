import unittest
from unittest.mock import patch

from gtb_port.protocol import (
    GTBClient, Interface, ProtocolError, DeviceError, TransportTimeout,
    HidTransport, TransportError, baudrate_packet, crc32_gtb, data_packets,
    debug_packets, debug_packet, debug_text_packets, decode_hid_report,
    encode_hid_report, feedback_packet, id_request, packet, parse_ack,
    parse_data_reply, parse_version, register_header, verify_crc_trailer,
)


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
        pass


ACK = packet(0xED, b"\x00\x01\xed")


class ProtocolTests(unittest.TestCase):
    def test_hid_framing_and_rejection(self):
        expected = bytes.fromhex("40 f2") + bytes(62)
        self.assertEqual(id_request(), expected)
        self.assertEqual(encode_hid_report(expected), b"\0" + expected)
        for report in (expected, b"\0" + expected):
            self.assertEqual(decode_hid_report(report), expected)
        for report in (b"", expected[:-1], expected + b"\0\0", b"\1" + expected,
                       bytes(64)):
            with self.subTest(report=report), self.assertRaises(ProtocolError):
                decode_hid_report(report)

    def test_version_and_settings_vectors(self):
        self.assertEqual(parse_version(packet(0xF1, bytes((1, 2, 3, 4)))), 0x1234)
        self.assertEqual(baudrate_packet(115200)[:12],
                         bytes.fromhex("40 f8 03 00 00 00 00 00 00 01 c2 00"))
        self.assertEqual(debug_packet(True, False)[:4], bytes.fromhex("40 fc 03 00"))
        self.assertEqual(debug_packet(True, True)[:4], bytes.fromhex("40 fc 03 01"))

    def test_debug_chunks_and_text(self):
        packets = debug_packets(bytes(range(57)))
        self.assertEqual(packets[0][:8], bytes.fromhex("40 f6 d6 b6 00 00 00 38"))
        self.assertEqual(packets[1][:10], bytes.fromhex("40 f6 d6 b6 00 00 00 01 38 00"))
        self.assertEqual(debug_text_packets("A", True)[0][7:11], b"\x03A\r\n")
        self.assertEqual(len(debug_packets(b"")), 1)

    def test_data_boundaries_and_register_header(self):
        for mode, command in ((Interface.I2C, 0xF9), (Interface.SPI, 0xFA)):
            packets = data_packets(mode, bytes(range(57)))
            self.assertEqual(packets[0][:8], bytes((64, command, 0, 1, 2, 0, 0, 56)))
            self.assertEqual(packets[1][:9], bytes((64, command, 0, 1, 2, 1, 0, 1, 56)))
        self.assertEqual(register_header(0x1234, 52, read=True), bytes.fromhex("40 01 12 34 00 34"))
        with self.assertRaises(ProtocolError):
            data_packets(0, bytes(56 * 256))
        with self.assertRaises(ProtocolError):
            register_header(0x10000, 1)

    def test_reply_status_length_index_and_ack(self):
        req = data_packets(1, b"\0\0", read=True)[0]
        good = packet(0xFA, bytes.fromhex("00 02 02 00 00 02 aa bb"))
        self.assertEqual(parse_data_reply(good, req), b"\xaa\xbb")
        for offset, value in ((1, 0xF9), (5, 1), (6, 1), (7, 57)):
            bad = bytearray(good)
            bad[offset] = value
            with self.subTest(offset=offset), self.assertRaises(ProtocolError):
                parse_data_reply(bad, req)
        bad = bytearray(good)
        bad[2] = 1
        with self.assertRaises(DeviceError):
            parse_data_reply(bad, req)
        parse_ack(ACK)
        with self.assertRaises(DeviceError):
            parse_ack(packet(0xED, b"\0\0\xed"))
        with self.assertRaises(ProtocolError):
            parse_ack(packet(0xED))

    def test_crc_known_vector_and_corruption(self):
        self.assertEqual(crc32_gtb(b"123456789"), 0x0376E6E7)
        full = b"123456789" + bytes.fromhex("03 76 e6 e7")
        self.assertEqual(verify_crc_trailer(full), b"123456789")
        for bad in (full[:-1] + b"\0", b"\0\0\0"):
            with self.assertRaises(ProtocolError):
                verify_crc_trailer(bad)

    @patch("gtb_port.protocol.time.sleep")
    def test_register_write_sequence_preserves_source_address(self, sleep):
        transport = FakeTransport([ACK] * 4)
        GTBClient(transport).write_register(0, 0x1234, bytes(range(53)))
        self.assertEqual(len(transport.writes), 12)
        self.assertEqual(transport.writes[0], feedback_packet(True))
        self.assertEqual(transport.writes[1][8:14], bytes.fromhex("40 00 12 34 00 34"))
        self.assertEqual(transport.writes[7][8:14], bytes.fromhex("40 00 12 34 00 01"))
        self.assertEqual(transport.writes[-1], feedback_packet(False))

    @patch("gtb_port.protocol.time.sleep")
    def test_register_read_sequence(self, sleep):
        reply = packet(0xF9, bytes.fromhex("00 02 02 00 00 02 ab cd"))
        transport = FakeTransport([ACK, reply])
        self.assertEqual(GTBClient(transport).read_register(0, 0x1234, 2), b"\xab\xcd")
        self.assertEqual(transport.writes[1][8:14], bytes.fromhex("40 01 12 34 00 02"))

    def test_feedback_disabled_after_timeout(self):
        transport = FakeTransport()
        with self.assertRaises(TransportTimeout):
            GTBClient(transport).write_data(0, b"x")
        self.assertEqual(transport.writes[-1], feedback_packet(False))

    def test_hid_adapter_failures_without_hardware(self):
        from unittest.mock import Mock
        transport = HidTransport.__new__(HidTransport)
        transport._device = Mock()
        transport._device.write.return_value = 2
        with self.assertRaises(TransportError):
            transport.write(id_request())
        transport._device.read.return_value = []
        with self.assertRaises(TransportTimeout):
            transport.read()


if __name__ == "__main__":
    unittest.main()
