"""Source-derived GTB HID packets and synchronous transport. See PROTOCOL.md.

Packet builders return 64-byte payloads, without the HID report ID. Importing
this module does not import hidapi, enumerate devices, or open hardware.
"""
from __future__ import annotations

from enum import IntEnum
import time
from typing import Protocol

VID = 0x8888
PID = 0xEFEF
PACKET_SIZE = 64
CHUNK_SIZE = 56


class ProtocolError(ValueError):
    """Malformed packet, unexpected reply, or checksum mismatch."""


class DeviceError(ProtocolError):
    """GTB reported a failed transfer."""


class TransportError(OSError):
    """HID access or short-write failure."""


class TransportTimeout(TransportError):
    """No input report arrived within the requested timeout."""


class Interface(IntEnum):
    I2C = 0
    SPI = 1


def _uint(value: int, maximum: int, name: str) -> int:
    if not isinstance(value, int) or not 0 <= value <= maximum:
        raise ProtocolError(f"{name} must be an integer in 0..{maximum}")
    return value


def _bytes(data: bytes) -> bytes:
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ProtocolError("data must be bytes-like")
    return bytes(data)


def packet(command: int, body: bytes = b"") -> bytes:
    """Build a zero-padded command; body starts at payload offset 2."""
    _uint(command, 255, "command")
    body = _bytes(body)
    if len(body) > 62:
        raise ProtocolError("command body exceeds 62 bytes")
    return bytes((64, command)) + body + bytes(62 - len(body))


def validate_packet(data: bytes) -> bytes:
    data = _bytes(data)
    if len(data) != 64 or data[0] != 64:
        raise ProtocolError("expected a 64-byte GTB payload starting with 0x40")
    return data


def encode_hid_report(data: bytes) -> bytes:
    return b"\x00" + validate_packet(data)


def decode_hid_report(data: bytes) -> bytes:
    """Accept hidapi's unnumbered payload or a Windows-style report-ID prefix."""
    data = _bytes(data)
    if len(data) == 65:
        if data[0] != 0:
            raise ProtocolError("expected HID report ID zero")
        data = data[1:]
    return validate_packet(data)


def version_request() -> bytes:
    return packet(0xF1)


def id_request() -> bytes:
    return packet(0xF2)


def _reply(data: bytes, command: int) -> bytes:
    data = validate_packet(data)
    if data[1] != command:
        raise ProtocolError(f"expected command 0x{command:02x}, got 0x{data[1]:02x}")
    return data


def parse_version(data: bytes) -> int:
    data = _reply(data, 0xF1)
    return (data[2] << 12) | (data[3] << 8) | (data[4] << 4) | data[5]


def parse_id(data: bytes) -> int:
    return _reply(data, 0xF2)[2]


def feedback_packet(enabled: bool) -> bytes:
    return packet(0xFC, bytes((2, bool(enabled))))


def debug_packet(enabled: bool, engineer_mode: bool = False) -> bytes:
    return packet(0xFC, bytes((3, bool(enabled and engineer_mode))))


def interrupt_packet(enabled: bool) -> bytes:
    return packet(0xFC, bytes((4, not enabled)))


def i2c_address_packet(address: int) -> bytes:
    return packet(0xF8, bytes((1, 0xC8, _uint(address, 255, "address"))))


def speed_packet(interface: Interface, speed: int) -> bytes:
    return packet(0xF8, bytes((int(Interface(interface)) + 1, 0xD8, 0,
                               _uint(speed, 255, "speed"))))


def baudrate_packet(baudrate: int) -> bytes:
    return packet(0xF8, b"\x03" + bytes(5) +
                  _uint(baudrate, 0x7FFFFFFF, "baudrate").to_bytes(4, "big"))


def gpio_write_packet(port: int, bit: int, value: int) -> bytes:
    return packet(0xF3, bytes((_uint(port, 4, "port"), _uint(bit, 16, "bit"),
                               bool(_uint(value, 255, "value")))))


def debug_packets(data: bytes) -> list[bytes]:
    """GalaxyWrite_HEX framing (also used by GalaxyWrite_String)."""
    data = _bytes(data)
    return [packet(0xF6, b"\xd6\xb6\x00\x00" + len(chunk).to_bytes(2, "big") + chunk)
            for chunk in ([data[i:i + 56] for i in range(0, len(data), 56)] or [b""])]


def debug_text_packets(text: str, newline: bool = False, encoding: str = "ascii") -> list[bytes]:
    if not text:
        raise ProtocolError("debug text must not be empty")
    return debug_packets(text.encode(encoding) + (b"\r\n" if newline else b""))


def data_packets(interface: Interface, data: bytes, *, read: bool = False) -> list[bytes]:
    """GTB_WriteData / GTB_ReadData; read data is the transmitted dummy/SPI bytes."""
    command = 0xF9 + int(Interface(interface))
    data = _bytes(data)
    # The source casts its full-chunk count to byte; reject rather than wrap.
    if len(data) > 56 * 256 - 1:
        raise ProtocolError("transfer exceeds source's byte-sized chunk counter")
    return [packet(command, bytes((0, 2 if read else 1, 2, index, 0, len(chunk))) + chunk)
            for index, chunk in enumerate(data[i:i + 56] for i in range(0, len(data), 56))]


def register_header(address: int, length: int, *, read: bool = False) -> bytes:
    """Inner six-byte register command; wrap with data_packets before sending."""
    return bytes((64, bool(read))) + _uint(address, 0xFFFF, "address").to_bytes(2, "big") + \
        _uint(length, 52, "register chunk length").to_bytes(2, "big")


def parse_ack(data: bytes) -> None:
    data = _reply(data, 0xED)
    if data[4] != 0xED:
        raise ProtocolError("missing ACK marker at payload offset 4")
    if data[3] == 0:
        raise DeviceError("GTB transfer ACK reports failure")


def parse_data_reply(data: bytes, request: bytes) -> bytes:
    request = validate_packet(request)
    data = _reply(data, request[1])
    if request[1] not in (0xF9, 0xFA) or request[3] != 2:
        raise ProtocolError("not a data-read request")
    size = int.from_bytes(request[6:8], "big")
    actual = int.from_bytes(data[6:8], "big")
    if not 1 <= size <= 56 or actual != size or data[5] != request[5]:
        raise ProtocolError("read response length or chunk index mismatch")
    if data[2] != 0:
        raise DeviceError(f"GTB read status 0x{data[2]:02x}")
    return data[8:8 + size]


def crc32_gtb(data: bytes) -> int:
    """CRC-32/MPEG-2: init FFFFFFFF, poly 04C11DB7, no reflection/final XOR."""
    crc = 0xFFFFFFFF
    for value in _bytes(data):
        crc ^= value << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x04C11DB7 if crc & 0x80000000 else 0)) & 0xFFFFFFFF
    return crc


def verify_crc_trailer(data: bytes) -> bytes:
    """Validate the big-endian CRC trailer used by GTB_GetData1; return content."""
    data = _bytes(data)
    if len(data) < 4:
        raise ProtocolError("CRC-bearing data needs at least four bytes")
    if crc32_gtb(data[:-4]) != int.from_bytes(data[-4:], "big"):
        raise ProtocolError("GTB CRC32 mismatch")
    return data[:-4]


class Transport(Protocol):
    """Transport methods exchange exactly 64-byte payloads, without report IDs."""
    def write(self, payload: bytes) -> None: ...
    def read(self, timeout_ms: int = 100) -> bytes: ...
    def close(self) -> None: ...


class HidTransport:
    """Optional PyPI hidapi adapter, opened explicitly by an enumerated byte path."""
    def __init__(self, path: bytes):
        import hid  # Optional dependency; never imported for packet/offline work.
        self._device = hid.device()
        try:
            self._device.open_path(path)
        except Exception as exc:
            self._device.close()
            raise TransportError(str(exc)) from exc

    @staticmethod
    def enumerate() -> list[dict]:
        import hid
        return hid.enumerate(VID, PID)

    def write(self, payload: bytes) -> None:
        report = encode_hid_report(payload)
        try:
            count = self._device.write(report)
        except Exception as exc:
            raise TransportError(str(exc)) from exc
        if count != len(report):
            error = getattr(self._device, "error", lambda: None)()
            raise TransportError(f"short HID write: {count} of {len(report)} bytes; HID error: {error}")

    def read(self, timeout_ms: int = 100) -> bytes:
        _uint(timeout_ms, 0x7FFFFFFF, "timeout_ms")
        if timeout_ms == 0:
            raise ProtocolError("timeout_ms must be positive")
        try:
            data = bytes(self._device.read(PACKET_SIZE, timeout_ms))
        except Exception as exc:
            raise TransportError(str(exc)) from exc
        if not data:
            raise TransportTimeout(f"no HID report in {timeout_ms} ms")
        return decode_hid_report(data)

    def close(self) -> None:
        self._device.close()

    def __enter__(self) -> HidTransport:
        return self

    def __exit__(self, *args) -> None:
        self.close()


class GTBClient:
    """Synchronous single-owner client. No automatic retries of writes."""
    def __init__(self, transport: Transport, timeout_ms: int = 100):
        self.transport = transport
        self.timeout_ms = _uint(timeout_ms, 0x7FFFFFFF, "timeout_ms")
        if not timeout_ms:
            raise ProtocolError("timeout_ms must be positive")

    def exchange(self, request: bytes) -> bytes:
        self.transport.write(validate_packet(request))
        return validate_packet(self.transport.read(self.timeout_ms))

    def get_version(self) -> int:
        return parse_version(self.exchange(version_request()))

    def get_id(self) -> int:
        return parse_id(self.exchange(id_request()))

    def send_debug(self, data: bytes) -> None:
        for payload in debug_packets(data):
            self.transport.write(payload)

    def write_data(self, interface: Interface, data: bytes, *, feedback: bool = True) -> None:
        payloads = data_packets(interface, data)
        if not payloads:
            return
        if feedback:
            self.transport.write(feedback_packet(True))
        try:
            for payload in payloads:
                if feedback:
                    parse_ack(self.exchange(payload))
                else:
                    self.transport.write(payload)
                    time.sleep(0.006 if Interface(interface) == Interface.I2C else 0.002)
        finally:
            if feedback:
                self.transport.write(feedback_packet(False))

    def read_data(self, interface: Interface, outgoing: bytes) -> bytes:
        return b"".join(parse_data_reply(self.exchange(p), p)
                        for p in data_packets(interface, outgoing, read=True))

    def write_register(self, interface: Interface, address: int, data: bytes) -> None:
        data = _bytes(data)
        register_header(address, 0)
        _uint(len(data), 52 * 256 - 1, "register data length")
        for offset in range(0, len(data), 52):
            chunk = data[offset:offset + 52]
            self.write_data(interface, register_header(address, len(chunk)))
            time.sleep(0.001)
            self.write_data(interface, chunk)

    def read_register(self, interface: Interface, address: int, length: int) -> bytes:
        register_header(address, 0)
        _uint(length, 52 * 256 - 1, "length")
        result = bytearray()
        for offset in range(0, length, 52):
            size = min(52, length - offset)
            self.write_data(interface, register_header(address, size, read=True))
            time.sleep(0.001)
            result.extend(self.read_data(interface, bytes(size)))
        return bytes(result)
