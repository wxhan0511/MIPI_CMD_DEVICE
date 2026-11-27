import unittest
from unittest.mock import patch

from gtb_port.protocol import (GTBClient, ProtocolError, TransportTimeout, packet,
                               interrupt_packet, i2c_address_packet)
from gtb_port.touch import (DemoAssembler, capture_touch, decode_demo_frame,
                            demo_stream_packet)


def demo(contacts=()):
    data = bytearray(b"\xff" * 60 + bytes(5))
    for slot, (contact_id, x, y) in enumerate(contacts):
        data[slot * 6:slot * 6 + 6] = bytes((contact_id << 3, x >> 4,
                                            y >> 4, ((x & 15) << 4) | (y & 15), 0, 0))
    data[-1] = -sum(data[:-1]) & 255
    return bytes(data)


def reports(data):
    return [packet(0xFD, b"\x00\xe0\xed\x00\x00\x38" + data[:56]),
            packet(0xFD, b"\x00\xe0\xed\x01\x00\x09" + data[56:])]


class FakeTransport:
    def __init__(self, incoming=()):
        self.incoming = iter(incoming)
        self.writes = []
        self.timeouts = []

    def write(self, payload):
        self.writes.append(payload)

    def read(self, timeout_ms):
        self.timeouts.append(timeout_ms)
        value = next(self.incoming, TransportTimeout())
        if isinstance(value, Exception):
            raise value
        return value


class TouchTests(unittest.TestCase):
    def test_checksum_and_full_coordinate_bits(self):
        frame = decode_demo_frame(demo(((10, 0xABC, 0xDEF), (1, 720, 1600))))
        self.assertEqual([(c.id, c.x, c.y) for c in frame.contacts],
                         [(1, 720, 1600), (10, 0xABC, 0xDEF)])
        corrupt = bytearray(frame.raw)
        corrupt[61] ^= 1
        with self.assertRaisesRegex(ProtocolError, "checksum"):
            decode_demo_frame(corrupt)

    def test_empty_frame_and_invalid_length(self):
        self.assertEqual(decode_demo_frame(demo()).contacts, ())
        for length in (0, 64, 66):
            with self.assertRaises(ProtocolError):
                decode_demo_frame(bytes(length))

    def test_esd_and_zero_coordinates_rejected(self):
        esd = bytearray(demo())
        esd[2:6] = b"\x72\x02\x00\x01"
        esd[-1] = -sum(esd[:-1]) & 255
        with self.assertRaisesRegex(ProtocolError, "ESD"):
            decode_demo_frame(esd)
        with self.assertRaisesRegex(ProtocolError, "zero-coordinate"):
            decode_demo_frame(demo(((1, 0, 0), (2, 0, 0), (3, 0, 0))))

    def test_order_resync_and_unrelated_report(self):
        assembler = DemoAssembler()
        first, last = reports(demo(((2, 123, 456),)))
        with self.assertRaisesRegex(ProtocolError, "without first"):
            assembler.feed(last)
        self.assertIsNone(assembler.feed(first))
        self.assertIsNone(assembler.feed(packet(0xF1)))
        self.assertEqual(assembler.feed(last).contacts[0].x, 123)
        assembler.feed(first)
        malformed = bytearray(last)
        malformed[7] = 8
        with self.assertRaises(ProtocolError):
            assembler.feed(malformed)
        with self.assertRaises(ProtocolError):
            assembler.feed(last)
        # A fresh first chunk supersedes an abandoned/incomplete frame.
        assembler.feed(first)
        new = reports(demo(((3, 789, 321),)))
        assembler.feed(new[0])
        self.assertEqual(assembler.feed(new[1]).contacts[0].id, 3)

    def test_source_command_bytes(self):
        expected = bytes.fromhex("40 fd 00 e0 01 00 00 41 00 26 01 00 41 ff ff ff ff 26 ff ff")
        self.assertEqual(demo_stream_packet(), expected + bytes(64 - len(expected)))
        self.assertEqual(demo_stream_packet(stop=True), packet(0xFD, b"\xff\xe0"))

    @patch("gtb_port.touch.time.sleep")
    def test_capture_rejects_bad_checksum_and_retains_evidence(self, sleep):
        bad = bytearray(demo())
        bad[-1] ^= 1
        incoming = [packet(0xF1)] + reports(bad) + reports(demo(((1, 200, 300),)))
        transport = FakeTransport(incoming)
        result = capture_touch(GTBClient(transport, timeout_ms=37), max_frames=1)
        self.assertEqual(result.stop_reason, "max_frames")
        self.assertEqual(len(result.frames), 1)
        self.assertEqual(result.frames[0].contacts[0].y, 300)
        self.assertEqual(result.ignored_reports, 1)
        self.assertEqual(result.errors, ("demo checksum mismatch",))
        self.assertEqual(result.reports, tuple(incoming))
        self.assertTrue(all(0 < t <= 37 for t in transport.timeouts))
        self.assertEqual(transport.writes[-1], interrupt_packet(True))
        self.assertEqual(transport.writes[3][8:17], bytes.fromhex("40 a0 00 00 73 71 00 00 00"))
        self.assertEqual(transport.writes[0], interrupt_packet(True))
        self.assertEqual(transport.writes[4], demo_stream_packet())
        self.assertEqual(transport.writes[5:7], [interrupt_packet(False), i2c_address_packet(0x26)])
        self.assertEqual(transport.writes[-21:-1], [demo_stream_packet(stop=True)] * 20)
        self.assertEqual(result.writes, tuple(transport.writes))
        self.assertEqual([call.args[0] for call in sleep.call_args_list],
                         [.002, .010, .002, .002, .010] + [.002] * 20)

    @patch("gtb_port.touch.time.sleep")
    def test_read_deadline_and_cleanup_on_failure(self, sleep):
        transport = FakeTransport()
        with patch("gtb_port.touch.time.monotonic", side_effect=[0, 0, 0, 0, .01, .01]):
            result = capture_touch(GTBClient(transport), timeout_ms=10, select_demo=False)
        self.assertEqual(result.stop_reason, "timeout")
        self.assertEqual(result.frames, ())
        self.assertEqual(transport.timeouts, [10])
        self.assertEqual(transport.writes[-1], interrupt_packet(True))
        transport = FakeTransport([OSError("disconnect")])
        with self.assertRaisesRegex(OSError, "disconnect"):
            capture_touch(GTBClient(transport), select_demo=False)
        self.assertEqual(transport.writes[-1], interrupt_packet(True))

    @patch("gtb_port.touch.time.sleep")
    def test_primary_error_preserved_with_partial_evidence(self, sleep):
        original = OSError("read failed")
        class FailingStop(FakeTransport):
            def write(self, payload):
                super().write(payload)
                if payload == interrupt_packet(False):
                    raise OSError("stop failed")
        incoming = reports(demo()) + [original]
        transport = FailingStop(incoming)
        with self.assertRaises(OSError) as caught:
            capture_touch(GTBClient(transport), select_demo=False, configure_bridge=False)
        self.assertIs(caught.exception, original)
        evidence = caught.exception.touch_capture
        self.assertEqual(len(evidence.frames), 1)
        self.assertEqual(evidence.reports, tuple(incoming[:2]))
        self.assertIn("stop failed", evidence.cleanup_errors[0])
        self.assertEqual(transport.writes[-1], interrupt_packet(True))

    def test_failed_start_does_not_issue_stop(self):
        class FailingStart(FakeTransport):
            def write(self, payload):
                super().write(payload)
                if payload == demo_stream_packet():
                    raise OSError("start failed")
        transport = FailingStart()
        with self.assertRaises(OSError) as caught:
            capture_touch(GTBClient(transport), select_demo=False, configure_bridge=False)
        self.assertEqual(transport.writes, [interrupt_packet(True), demo_stream_packet()])
        self.assertEqual(caught.exception.touch_capture.writes, tuple(transport.writes))

    @patch("gtb_port.touch.time.sleep")
    def test_cleanup_only_failure_keeps_successful_frames(self, sleep):
        class FailingStop(FakeTransport):
            def write(self, payload):
                super().write(payload)
                if payload == demo_stream_packet(stop=True):
                    raise OSError("stop write failed")
        transport = FailingStop(reports(demo()))
        with self.assertRaises(OSError) as caught:
            capture_touch(GTBClient(transport), max_frames=1,
                          select_demo=False, configure_bridge=False)
        evidence = caught.exception.touch_capture
        self.assertEqual(evidence.stop_reason, "cleanup_error")
        self.assertEqual(len(evidence.frames), 1)
        self.assertEqual(transport.writes.count(demo_stream_packet(stop=True)), 1)
        self.assertEqual(transport.writes[-1], interrupt_packet(True))

    def test_report_limit_and_validation_before_writes(self):
        transport = FakeTransport([packet(0xF1)])
        result = capture_touch(GTBClient(transport), max_reports=1, select_demo=False)
        self.assertEqual(result.stop_reason, "max_reports")
        transport = FakeTransport()
        with self.assertRaises(ProtocolError):
            capture_touch(GTBClient(transport), timeout_ms=0)
        self.assertEqual(transport.writes, [])


if __name__ == "__main__":
    unittest.main()
