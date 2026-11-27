"""GC7272/index-6, 64 KiB online IDM RAM download. See ../DOWNLOAD.md.

No HID discovery/opening or file access occurs here. Calling download_ram is
the explicit execution boundary; packet planning and hashing are offline.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib

from .devices import DeviceClient, UnsupportedChipError
from .protocol import (Interface, ProtocolError, feedback_packet,
                       i2c_address_packet, packet, parse_ack, speed_packet)

RAM_BASE = 0x00020000
IMAGE_SIZE = 65536
REQUESTED_SHA256 = "76aba61546571ecd414c3a53d51ab15cc46a5aa138da45f3b4b9a97918e45a65"


class VerificationError(ProtocolError):
    """Input digest or RAM readback differs from the requested image."""


def _uint(value: int, maximum: int, name: str) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        raise ProtocolError(f"{name} must be an integer in 0..{maximum}")
    return value


def _image(image: bytes) -> bytes:
    if not isinstance(image, (bytes, bytearray, memoryview)):
        raise ProtocolError("image must be bytes-like")
    image = bytes(image)
    if len(image) != IMAGE_SIZE:
        raise ProtocolError("only the source's 65536-byte GC7272 RAM image path is supported")
    return image


def ram_download_packets(image: bytes, interface: Interface, *, i2c_address: int) -> list[bytes]:
    """Build the source's 16-bit-indexed transfer, NOT generic byte-index IDM writes."""
    image = _image(image)
    interface = Interface(interface)
    _uint(i2c_address, 0x7F, "i2c_address")
    prefix = b"" if interface == Interface.I2C else bytes((i2c_address << 1,))
    capacity = 50 - len(prefix)
    report = bytearray(packet(0xF9 + int(interface)))
    result = []
    for index, offset in enumerate(range(0, len(image), capacity)):
        data = image[offset:offset + capacity]
        body = prefix + b"\x05\xfa" + (0x80000000 | (RAM_BASE + offset)).to_bytes(4, "big") + data
        report[2:8] = bytes((index >> 8, 1, 2, index & 255, 0, len(body)))
        report[8:8 + len(body)] = body
        result.append(bytes(report))
    return result


@dataclass(frozen=True)
class DownloadResult:
    bytes_written: int
    bytes_verified: int
    sha256: str
    write_packets: int
    remapped: bool


def download_ram(device: DeviceClient, image: bytes, *, expected_sha256: str,
                 idm_address: int, exit_address: int, speed: int,
                 bus_mode: bool | int, t2_enable: bool) -> DownloadResult:
    """Write, fully verify, remap and exit GC7272 RAM; never erase/program flash.

    All settings are explicit. bus_mode is the source I2C_mode boolean for
    I2C, or spi_cpol_cpha integer 0..3 for SPI. DeviceClient carries the SPI
    command slave address and idm_option_enable setting. Transport stays owned
    by the caller. Failures before remap leave IDM active; no image retry.
    """
    if not isinstance(device, DeviceClient):
        raise TypeError("device must be an existing DeviceClient")
    if device.chip_index != 6:
        raise UnsupportedChipError("RAM host-download is implemented only for GC7272/index 6")
    image = _image(image)
    digest = hashlib.sha256(image).hexdigest()
    if (not isinstance(expected_sha256, str) or len(expected_sha256) != 64 or
            any(c not in "0123456789abcdefABCDEF" for c in expected_sha256)):
        raise ProtocolError("expected_sha256 must contain exactly 64 hexadecimal digits")
    if digest != expected_sha256.lower():
        raise VerificationError(f"input SHA256 mismatch: expected {expected_sha256.lower()}, got {digest}")
    _uint(idm_address, 0x7F, "idm_address")
    _uint(exit_address, 0x7F, "exit_address")
    _uint(speed, 255, "speed")
    if type(t2_enable) is not bool:
        raise ProtocolError("t2_enable must be boolean")
    interface = device.interface
    if interface == Interface.I2C:
        if type(bus_mode) is not bool:
            raise ProtocolError("I2C bus_mode must be the source I2C_mode boolean")
        configure = packet(0xFC, bytes((0, not bus_mode)))
    else:
        configure = packet(0xF8, b"\x02\xb8\x00\x00" + bytes((_uint(bus_mode, 3, "SPI bus_mode"),)))
    reports = ram_download_packets(image, interface, i2c_address=device.i2c_address)
    client = device.client
    send = client.transport.write
    # Config_interface: explicit bus mode/speed and optional T2 GPIO config.
    send(configure)
    if interface == Interface.I2C:
        send(i2c_address_packet(device.i2c_address))
    send(speed_packet(interface, speed))
    if t2_enable:
        send(packet(0xFB, b"\x01\x09\x00\x02"))
    try:
        device.enter_idm(idm_address, speed=speed)
        send(feedback_packet(True))
        for report in reports:
            parse_ack(client.exchange(report))
        # Source Host_Program_End(waitACK=false, flash_en=false).
        send(packet(0xF9 + int(interface), b"\x00\x01\x02\xdd\xee\xff"))

        # Source ReadRamIDM maps to RAM_BASE. Bounded windows avoid inherited
        # byte-sized read counters. Full comparison subsumes the source's
        # eight-byte check at fw_len-12 and gates execution on verification.
        verified = hashlib.sha256()
        for offset in range(0, len(image), 4096):
            expected = image[offset:offset + 4096]
            actual = device.read_idm(RAM_BASE + offset, len(expected))
            if actual != expected:
                mismatch = next((i for i, (a, b) in enumerate(zip(actual, expected)) if a != b),
                                min(len(actual), len(expected)))
                raise VerificationError(f"RAM readback mismatch at image offset 0x{offset + mismatch:04x}; no remap performed")
            verified.update(actual)

        # GTB_IDMRemap differs from an ordinary IDM write: address bit31 is
        # NOT set. I2C explicitly switches the bridge to 0x26 first.
        if interface == Interface.I2C:
            send(i2c_address_packet(0x26))
            prefix = b""
        else:
            prefix = bytes((device.i2c_address << 1,))
        client.write_data(interface, prefix + b"\x05\xfa\x40\x00\x00\x50\x01")
        device.exit_idm(exit_address)
        return DownloadResult(len(image), len(image), verified.hexdigest(), len(reports), True)
    finally:
        send(feedback_packet(False))
