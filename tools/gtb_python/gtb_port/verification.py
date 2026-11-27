"""GC7272 hardware CRC reader, ported from device_6.cs:294–428.

Caller owns IDM entry/exit. The engine computes a full 64-KiB residue, then
the CRC excluding the last eight bytes. CRC registers are little-endian.
Unlike the original second pass, both runs allow two milliseconds to settle.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class CRCResult:
    full_residue: int
    hardware_crc: int | None


def read_gc7272_crc(device) -> CRCResult:
    if device.chip_index != 6:
        raise ValueError("Only GC7272/index6 is implemented")

    def read(offset):
        data = device.read_register(offset, 4)
        if len(data) != 4:
            raise ValueError(f"Short CRC register read: {offset:#x}")
        return bytearray(data)

    def stop():
        control = read(0x20C)
        if control[2] & 8:
            control[2] |= 2
            device.write_register(0x20C, control)
            control[2] &= 0xFD
            device.write_register(0x20C, control)
        control[0] &= 0xFE
        device.write_register(0x20C, control)

    config = read(0x200)
    config[0:3] = bytes((0, 0, 4))
    device.write_register(0x200, config)
    control = read(0x20C)
    control[2] = (control[2] & 0x3F) | 0x40
    control[3] = (control[3] & 0xF8) | 2
    start_byte = bytes((control[0] | 1,))
    control[0] &= 0xFE
    device.write_register(0x20C, control)

    def run(halfwords):
        length = read(0x218)
        length[2:4] = halfwords.to_bytes(2, "little")
        device.write_register(0x218, length)
        try:
            device.write_register(0x20C, start_byte)
            device.sleep(0.002)
            return int.from_bytes(read(0x230), "little")
        finally:
            stop()

    full = run(65536 // 2)
    if full != 0:
        return CRCResult(full, None)
    return CRCResult(full, run(65536 // 2 - 4))
