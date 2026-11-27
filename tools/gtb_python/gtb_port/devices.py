"""Source-derived IDM register workflows; see ../DEVICES.md for coverage.

No discovery, hardware opening, or implicit IDM entry. Packet builders are pure.
"""
from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Callable

from .protocol import (GTBClient, Interface, ProtocolError, Transport, data_packets,
                       feedback_packet, gpio_write_packet, i2c_address_packet,
                       packet, parse_ack, speed_packet)

SUPPORTED_CHIP_INDICES = tuple(range(14))
IDM_SEQUENCE_CHIP_INDICES = SUPPORTED_CHIP_INDICES


class UnsupportedChipError(NotImplementedError):
    """Unknown chip index or an explicitly unported chip workflow."""


def _uint(value: int, maximum: int, name: str) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        raise ProtocolError(f"{name} must be an integer in 0..{maximum}")
    return value


def _chip(chip_index: int) -> int:
    if type(chip_index) is not int or chip_index not in SUPPORTED_CHIP_INDICES:
        raise UnsupportedChipError(f"unsupported chip index: {chip_index!r}")
    return chip_index


def _data(data: bytes) -> bytes:
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise ProtocolError("data must be bytes-like")
    return bytes(data)


def _span(address: int, length: int, maximum: int) -> None:
    _uint(address, 0xFFFFFFFF, "address")
    _uint(length, maximum, "length")
    if address + max(0, length - 1) > 0xFFFFFFFF:
        raise ProtocolError("IDM address range overflows 32 bits")


def _prefix(chip_index: int, interface: Interface, i2c_address: int) -> bytes:
    _chip(chip_index)
    _uint(i2c_address, 0x7F, "i2c_address")
    if chip_index < 2:
        return b"\x95\x27"
    return b"" if interface == Interface.I2C else bytes((i2c_address << 1,))


def idm_write_packets(chip_index: int, interface: Interface, address: int,
                      data: bytes, *, i2c_address: int = 0x26) -> list[bytes]:
    """GTB_WriteIDM_All_Address: increment address, 48/50/49-byte chunks."""
    interface = Interface(interface)
    prefix = _prefix(chip_index, interface, i2c_address)
    data = _data(data)
    size = 50 - len(prefix)
    _span(address, len(data), size * 256 - 1)
    result = []
    # Source reuses its report buffer, including unused tail bytes.
    report = bytearray(packet(0xF9 + int(interface)))
    for index, offset in enumerate(range(0, len(data), size)):
        chunk = data[offset:offset + size]
        body = prefix + b"\x05\xfa" + ((address + offset) | 0x80000000).to_bytes(4, "big") + chunk
        report[2:8] = bytes((0, 1, 2, index, 0, len(body)))
        report[8:8 + len(body)] = body
        result.append(bytes(report))
    return result


@dataclass(frozen=True)
class IDMReadChunk:
    """Optional ACKed address command, read outgoing bytes, response skip count."""
    command: bytes | None
    outgoing: bytes
    skip: int


def idm_read_chunks(chip_index: int, interface: Interface, address: int,
                    length: int, *, i2c_address: int = 0x26,
                    continuous: bool = True) -> list[IDMReadChunk]:
    """GTB_ReadIDM_All_Address[NonContinue], including SPI's nine-byte prefix."""
    interface = Interface(interface)
    prefix = _prefix(chip_index, interface, i2c_address)
    size = 52 if interface == Interface.I2C else 47
    _span(address, length, size * 256 - 1)
    result = []
    for index, offset in enumerate(range(0, length, size)):
        count = min(size, length - offset)
        addr = ((address + offset) | (0x80000000 if continuous else 0)).to_bytes(4, "big")
        if interface == Interface.I2C:
            body = prefix + b"\x04\xfb" + addr
            command = packet(0xF9, bytes((0, 1, 2, index, 0, len(body))) + body)
            result.append(IDMReadChunk(command, bytes(count), 0))
        else:
            # The source uses this SPI prefix even for indices 0 and 1.
            outgoing = bytes((i2c_address << 1,)) + b"\x04\xfb" + addr + b"\xff\xff" + bytes(count)
            result.append(IDMReadChunk(None, outgoing, 9))
    return result


_IDM_KEYS = bytes((
    112, 184, 92, 46, 23, 11, 5, 2, 129, 192, 96, 48, 152, 76, 38, 19,
    9, 132, 66, 161, 208, 232, 116, 58, 157, 78, 167, 83, 41, 20, 10, 5,
    2, 129, 64, 160, 208, 232, 244, 250, 125, 62, 159, 79, 167, 83, 41, 20,
    10, 5, 130, 193, 224, 240, 248, 252, 254, 255, 127, 63, 159, 207, 231, 115,
))


class DeviceClient:
    """Single-owner IDM client. Transport ownership stays with the caller.

    i2c_address is the source device field used in SPI register commands, not
    an automatic bridge configuration. Entry's idm_address is separate.
    """
    def __init__(self, client: GTBClient | Transport, chip_index: int,
                 interface: Interface = Interface.I2C, *, i2c_address: int = 0x26,
                 sleep: Callable[[float], None] = time.sleep,
                 idm_option_enable: bool = False, interface_speed: int | None = None):
        self.chip_index = _chip(chip_index)
        self.interface = Interface(interface)
        self.i2c_address = _uint(i2c_address, 0x7F, "i2c_address")
        self.client = client if isinstance(client, GTBClient) else GTBClient(client)
        self.sleep = sleep
        if type(idm_option_enable) is not bool:
            raise ProtocolError("idm_option_enable must be boolean")
        self.idm_option_enable = idm_option_enable
        self.interface_speed = (None if interface_speed is None else
                                _uint(interface_speed, 255, "interface_speed"))

    def _send(self, payload: bytes) -> None:
        self.client.transport.write(payload)

    def _ack(self, payload: bytes) -> None:
        parse_ack(self.client.exchange(payload))

    def write_idm(self, address: int, data: bytes) -> None:
        payloads = idm_write_packets(self.chip_index, self.interface, address, data,
                                     i2c_address=self.i2c_address)
        self._send(feedback_packet(True))
        try:
            for payload in payloads:
                self._ack(payload)
        finally:
            self._send(feedback_packet(False))

    def read_idm(self, address: int, length: int, *, continuous: bool = True) -> bytes:
        chunks = idm_read_chunks(self.chip_index, self.interface, address, length,
                                 i2c_address=self.i2c_address, continuous=continuous)
        self._send(feedback_packet(True))
        result = bytearray()
        try:
            for chunk in chunks:
                if chunk.command is not None:
                    self._ack(chunk.command)
                result.extend(self.client.read_data(self.interface, chunk.outgoing)[chunk.skip:])
        finally:
            self._send(feedback_packet(False))
        return bytes(result)

    def read_register(self, offset: int, length: int) -> bytes:
        return self.read_idm(0x40000000 + _uint(offset, 0xBFFFFFFF, "offset"), length)

    def write_register(self, offset: int, data: bytes) -> None:
        self.write_idm(0x40000000 + _uint(offset, 0xBFFFFFFF, "offset"), data)

    def read_ddi(self, offset: int, length: int) -> bytes:
        return self.read_idm(0x50000000 + _uint(offset, 0xAFFFFFFF, "offset"), length)

    def write_ddi(self, offset: int, data: bytes) -> None:
        self.write_idm(0x50000000 + _uint(offset, 0xAFFFFFFF, "offset"), data)

    def _sequence(self) -> None:
        if self.chip_index not in IDM_SEQUENCE_CHIP_INDICES:
            raise UnsupportedChipError(f"IDM entry/exit not ported for chip index {self.chip_index}")

    def _gpio(self, port: int, bit: int, value: int) -> None:
        self._send(gpio_write_packet(port, bit, value))

    def enter_idm(self, idm_address: int, *, speed: int) -> None:
        """Enter IDM with the chip override's exact attempt/address order."""
        self._sequence()
        _uint(idm_address, 0x7F, "idm_address")
        _uint(speed, 255, "speed")
        self.interface_speed = speed
        addresses = [idm_address]
        if self.chip_index >= 5 and self.interface == Interface.I2C:
            if idm_address == 0x26:
                addresses.append(0x26)
            else:
                addresses += [0x26, idm_address if self.chip_index in (5, 7, 8, 9) else 0x26]
        self._attempts(addresses, lambda address: self._enter_once(address, speed))

    @staticmethod
    def _attempts(addresses: list[int], operation: Callable[[int], None]) -> None:
        for index, address in enumerate(addresses):
            try:
                operation(address)
                return
            except (ProtocolError, OSError):
                if index == len(addresses) - 1:
                    raise

    def _enter_once(self, idm_address: int, speed: int) -> None:
        if self.chip_index < 2:
            if self.chip_index == 1:
                self._gpio(0, 15, 0)
                self._gpio(2, 10, 0)
            self._send(i2c_address_packet(idm_address))
            self._send(speed_packet(self.interface, speed))
            if self.chip_index == 0:
                self._gpio(1, 8, 1)
                self.sleep(0.005)
                self._gpio(1, 8, 0)
                self._gpio(1, 8, 1)
            else:
                self.sleep(0.600)
            try:
                self.client.write_data(Interface.I2C, b"\x95\x27\x0f\xf0")
            finally:
                if self.chip_index == 1:
                    self._gpio(0, 15, 1)
                    self._gpio(2, 10, 1)
            return
        prefix = b"" if self.interface == Interface.I2C else bytes((idm_address << 1,))
        if self.interface == Interface.I2C:
            self._send(i2c_address_packet(idm_address))
            self._send(speed_packet(self.interface, speed))
        self._send(packet(0xF9 + int(self.interface), b"\x00\x65"))
        previous = bytearray(64)
        for payload in data_packets(self.interface, prefix + _IDM_KEYS):
            used = 8 + payload[7]
            previous[:used] = payload[:used]
            self._send(bytes(previous))
        self._send(feedback_packet(True))
        try:
            self._ack(packet(0xF9 + int(self.interface), b"\x00\x01\x02\xdd\xee\xff"))
        except Exception:
            self._send(feedback_packet(False))
            raise
        self.client.write_data(self.interface, prefix + b"\x0f\xf0")
        errors: list[Exception] = []
        if self.chip_index in (6, 9, 11, 12, 13):
            if self.idm_option_enable or self.chip_index == 9:
                self._idm_option(self.idm_option_enable, errors)
        if self.interface == Interface.I2C and self.chip_index not in (4, 10):
            value = bytearray(4)
            self._collect(errors, lambda: value.__setitem__(slice(None), self.read_register(0x90, 4)))
            # 6/11/12/13 assign ff on any 4f byte, then immediately overwrite
            # byte zero with 01. The check has no observable wire effect.
            value[0:2] = b"\x01\x00"
            value[2] &= 0xF0
            self._collect(errors, lambda: self.write_register(0x90, value))
        if errors:
            raise errors[0]

    @staticmethod
    def _collect(errors: list[Exception], operation: Callable[[], None]) -> None:
        """The overrides count failed suboperations and continue their sequence."""
        try:
            operation()
        except (ProtocolError, OSError) as exc:
            errors.append(exc)

    def _idm_option(self, enabled: bool, errors: list[Exception]) -> None:
        # TP_DP_Select(sel=1, idm_en=false); no recursive IDM entry/exit.
        def select_dp():
            value = bytearray(self.read_register(0x94, 4))
            value[2] |= 0x80
            self.write_register(0x94, value)

        def unlock(offset, value):
            # All option-capable indices use page 7=ffa0/26, page 0=ff00/10.
            # Neither address needs GTB_UnlockPage's low-byte >= d0 preamble.
            self.write_ddi(offset, b"\x55\xaa\x66")
            self.write_ddi(offset, bytes((value,)))

        self._collect(errors, select_dp)
        self._collect(errors, lambda: unlock(0xFFA0, 0x26))
        value = bytearray(1)
        self._collect(errors, lambda: value.__setitem__(slice(None), self.read_ddi(0x57A0, 1)))
        value[0] = (value[0] | 4) if enabled else (value[0] & 0xFB)
        self._collect(errors, lambda: self.write_ddi(0x57A0, value))
        self._collect(errors, lambda: unlock(0xFF00, 0x10))

    def exit_idm(self, i2c_address: int) -> None:
        """Exit IDM with source fallback; chip 5 I2C needs a known speed."""
        self._sequence()
        _uint(i2c_address, 0x7F, "i2c_address")
        if self.chip_index == 5 and self.interface == Interface.I2C and self.interface_speed is None:
            raise ProtocolError("chip 5 I2C exit needs prior enter_idm(speed=...) or constructor interface_speed")
        addresses = [i2c_address]
        if self.chip_index >= 5 and self.interface == Interface.I2C:
            addresses.append(0x26)
        self._attempts(addresses, self._exit_once)

    def _exit_once(self, i2c_address: int) -> None:
        if self.chip_index == 0:
            try:
                self.client.write_data(Interface.I2C, b"\x95\x27\x0a\xf5")
            finally:
                self._send(i2c_address_packet(i2c_address))
        elif self.chip_index == 1:
            try:
                self._gpio(0, 15, 1)
                self._gpio(2, 10, 1)
                # This override explicitly uses I2C, regardless of selected interface.
                client = DeviceClient(self.client, 1, Interface.I2C, sleep=self.sleep)
                client.write_idm(0x5000FF00, b"\x55\xaa\x66")
                client.write_idm(0x5000FF00, b"\x26")
                client.write_idm(0x500004A0, b"\x00")
            finally:
                self._send(i2c_address_packet(i2c_address))
                self.sleep(0.050)
        else:
            if self.chip_index in (6, 9, 11, 12, 13) and self.idm_option_enable:
                errors: list[Exception] = []
                self._idm_option(False, errors)
                # Source exit increments num but never checks it. Preserve that
                # behavior: the disable transfer determines exit success.
            if self.chip_index == 5 and self.interface == Interface.I2C:
                self._send(i2c_address_packet(i2c_address))
                self._send(speed_packet(self.interface, self.interface_speed))
            prefix = b"" if self.interface == Interface.I2C else bytes((i2c_address << 1,))
            self.client.write_data(self.interface, prefix + b"\x0a\xf5")
