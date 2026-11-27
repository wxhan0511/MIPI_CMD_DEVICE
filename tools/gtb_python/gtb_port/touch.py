"""GC7272 SPI demo capture from retained GTB sources; see ../TOUCH.md.

Importing this module never opens hardware. The supplied client is single-owner.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import time

from .protocol import (GTBClient, Interface, ProtocolError, TransportTimeout,
                       data_packets, interrupt_packet, i2c_address_packet, packet,
                       speed_packet, validate_packet)


@dataclass(frozen=True)
class Contact:
    id: int
    x: int
    y: int


@dataclass(frozen=True)
class TouchFrame:
    raw: bytes
    contacts: tuple[Contact, ...]


@dataclass(frozen=True)
class TouchCapture:
    frames: tuple[TouchFrame, ...]
    reports: tuple[bytes, ...]
    errors: tuple[str, ...]
    ignored_reports: int
    elapsed_seconds: float
    stop_reason: str
    writes: tuple[bytes, ...] = ()
    cleanup_errors: tuple[str, ...] = ()


def decode_demo_frame(data: bytes) -> TouchFrame:
    """Decode the INI's TOUCHREPORT_DEMO_0 layout, always checking checksum.

    Coordinates are native, without GUI axis reversal/scaling. Invalid/sentinel
    IDs are ignored as in CalculateTouchData; duplicate IDs use the last slot.
    """
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ProtocolError("demo data must be bytes-like")
    data = bytes(data)
    if len(data) != 65:
        raise ProtocolError("demo frame must contain exactly 65 bytes")
    if data[2:6] == b"\x72\x02\x00\x01":
        raise ProtocolError("ESD packet, not a touch frame")
    if sum(data) & 0xFF:
        raise ProtocolError("demo checksum mismatch")
    contacts = {}
    zero_count = 0
    for offset in range(0, 60, 6):
        contact_id = data[offset] >> 3
        if 1 <= contact_id <= 10:
            x = (data[offset + 1] << 4) | (data[offset + 3] >> 4)
            y = (data[offset + 2] << 4) | (data[offset + 3] & 15)
            contacts[contact_id] = Contact(contact_id, x, y)
            zero_count += x == 0 and y == 0
    if zero_count > 2:
        raise ProtocolError("more than two zero-coordinate contacts (GUI UNKNOWN_ERROR)")
    return TouchFrame(data, tuple(contacts[key] for key in sorted(contacts)))


class DemoAssembler:
    """Strict ordered 56+9 reassembly of unnumbered 64-byte SPI HID payloads."""
    def __init__(self):
        self._first: bytes | None = None

    def feed(self, report: bytes) -> TouchFrame | None:
        report = validate_packet(report)
        if report[1] != 0xFD:
            return None
        index = report[5]
        length = int.from_bytes(report[6:8], "big")
        if index == 0 and length == 56:
            self._first = report[8:64]
            return None
        first, self._first = self._first, None
        if index != 1 or length != 9:
            raise ProtocolError(f"invalid demo chunk index/length: {index}/{length}")
        if first is None:
            raise ProtocolError("demo continuation without first chunk")
        return decode_demo_frame(first + report[8:17])


def demo_stream_packet(*, stop: bool = False, i2c_address: int = 0x26) -> bytes:
    """GTB_WriteDynamicCMD, chip=6/type=0/report_format=1, SPI, mode=0."""
    if type(i2c_address) is not int or not 0 <= i2c_address <= 0x7F:
        raise ProtocolError("i2c_address must be an integer in 0..127")
    if stop:
        return packet(0xFD, b"\xff\xe0")
    # ini_config replaces CMD1 bytes 1 AND 9 with the selected address.
    command = bytes((0, i2c_address, 1, 0, 65, 255, 255, 255, 255,
                     i2c_address, 255, 255))
    return packet(0xFD, b"\x00\xe0\x01\x00\x00\x41" + command)


def capture_touch(client: GTBClient, *, timeout_ms: int = 5000,
                   max_frames: int = 100, max_reports: int = 10000,
                   select_demo: bool = True, configure_bridge: bool = True) -> TouchCapture:
    """Capture configured chip-6 SPI demo frames on an already-open GTBClient.

    Configure SPI speed=2/wire mode=3, optionally select firmware demo mode,
    then start the sourced bridge stream. Stop it with the GUI sequence. Every read is
    bounded by the remaining total deadline and client's per-read timeout.
    Writes retain the supplied transport's blocking behavior (see TOUCH.md).
    Invalid frames are recorded, never returned as valid frames. Limit reached
    or elapsed deadline returns diagnostics, including an empty frame tuple.
    On failure the original exception is raised with a ``touch_capture``
    attribute containing partial evidence, including attempted writes and
    cleanup errors. No cleanup writes follow a failed stream-start write.
    """
    for name, value in (("timeout_ms", timeout_ms), ("max_frames", max_frames),
                        ("max_reports", max_reports)):
        if type(value) is not int or not 1 <= value <= 0x7FFFFFFF:
            raise ProtocolError(f"{name} must be a positive 32-bit integer")
    if type(select_demo) is not bool or type(configure_bridge) is not bool:
        raise ProtocolError("select_demo/configure_bridge must be boolean")
    start = time.monotonic()
    deadline = start + timeout_ms / 1000
    frames, reports, errors, writes, cleanup_errors = [], [], [], [], []
    ignored = 0
    assembler = DemoAssembler()
    def send(payload):
        writes.append(payload)
        client.transport.write(payload)

    def firmware_demo():
        # GTB_WriteData(..., ee_enable:false) waits 2 ms for SPI; SetFWMode
        # then sleeps another 10 ms. No feedback-toggle command in this path.
        for payload in data_packets(
                Interface.SPI, b"\x40\xa0\x00\x00\x73\x71\x00\x00\x00"):
            send(payload)
            time.sleep(0.002)
        time.sleep(0.010)

    reason = "timeout"
    started = False
    primary = None
    try:
        # FormMain.GTB_Connect enables interrupts before Config_interface and
        # FormDebug's dynamic command. Disabling here was a stop/start mix-up.
        send(interrupt_packet(True))
        if configure_bridge:
            send(packet(0xF8, b"\x02\xb8\x00\x00\x03"))
            send(speed_packet(Interface.SPI, 2))
        if select_demo:
            firmware_demo()
        if time.monotonic() < deadline:
            send(demo_stream_packet())
            started = True
        while time.monotonic() < deadline:
            remaining = math.floor((deadline - time.monotonic()) * 1000)
            if remaining < 1:
                break
            try:
                report = client.transport.read(min(client.timeout_ms, remaining))
            except TransportTimeout:
                continue
            reports.append(bytes(report))
            try:
                report = validate_packet(report)
                if report[1] != 0xFD:
                    ignored += 1
                frame = assembler.feed(report)
                if frame is not None:
                    frames.append(frame)
            except ProtocolError as exc:
                errors.append(str(exc))
            if len(frames) >= max_frames:
                reason = "max_frames"
                break
            if len(reports) >= max_reports:
                reason = "max_reports"
                break
    except Exception as exc:
        primary = exc
        reason = "error"
        errors.append(f"capture: {type(exc).__name__}: {exc}")
    finally:
        if started:
            # FormDebug stop -> ResetAllState -> re-enable. Do not keep issuing
            # the 20 repeated stop commands after a transport failure.
            try:
                send(interrupt_packet(False))
                send(i2c_address_packet(0x26))
                time.sleep(0.002)  # Change_I2C_Address
                firmware_demo()  # ResetAllState while debug form is visible
                for _ in range(20):
                    send(demo_stream_packet(stop=True))
                    time.sleep(0.002)
            except Exception as exc:
                cleanup_errors.append(f"stop: {type(exc).__name__}: {exc}")
                if primary is None:
                    primary = exc
                    reason = "cleanup_error"
            finally:
                try:
                    send(interrupt_packet(True))
                except Exception as exc:
                    cleanup_errors.append(f"enable interrupts: {type(exc).__name__}: {exc}")
                    if primary is None:
                        primary = exc
                        reason = "cleanup_error"
    result = TouchCapture(tuple(frames), tuple(reports), tuple(errors), ignored,
                          time.monotonic() - start, reason, tuple(writes),
                          tuple(cleanup_errors))
    if primary is not None:
        primary.touch_capture = result
        raise primary
    return result
