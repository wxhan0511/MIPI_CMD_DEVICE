"""Explicit App v1/80-byte and Boot v2/4096-byte little-endian formats."""
from dataclasses import dataclass
from enum import IntEnum
import struct
import zlib

BOARD_ID = 0x07235001
APP_BASE = 0x08020000
IMAGE_MAX = 0x80000
FRAME_SIZE = 80
BOOT_FRAME_SIZE = 4096
BOOT_DATA_SIZE = 4064


def layout(mode):
    if mode not in ('app', 'boot'):
        raise ValueError('mode must be app or boot')
    return (1, 80, 64) if mode == 'app' else (2, 4096, 4080)


class Op(IntEnum):
    INFO = 1
    COMMAND = 2
    POLL = 3
    CLAIM = 4
    RELEASE = 5
    VERSION = 6
    IDENTITY = 7
    ENTER_BOOT = 0x10
    BEGIN = 0x11
    DATA = 0x12
    COMMIT = 0x13
    REBOOT = 0x14
    ABORT = 0x15


class Status(IntEnum):
    OK = 0
    BAD_FRAME = 1
    BAD_LENGTH = 2
    BUSY = 3
    UNSUPPORTED = 4
    BAD_STATE = 5
    RANGE = 6
    CRC = 7
    FLASH = 8
    OVERFLOW = 9
    SEQUENCE = 10
    EMPTY = 11


class ProtocolError(ValueError):
    pass


def crc32(data):
    return zlib.crc32(data) & 0xffffffff


def encode(op, seq, payload=b'', status=0, mode='app'):
    version, size, capacity = layout(mode)
    payload = bytes(payload)
    if len(payload) > capacity or not 0 <= seq <= 0xffffffff:
        raise ProtocolError('Invalid payload length or sequence')
    head = struct.pack('<2sBBIHBB', b'GT', version, int(op), seq, len(payload), int(status), 0)
    body = head + payload.ljust(capacity, b'\0')
    return body + struct.pack('<I', crc32(body))


@dataclass(frozen=True)
class Frame:
    op: int
    seq: int
    status: Status
    payload: bytes


def decode(raw, mode='app'):
    expected_version, size, capacity = layout(mode)
    raw = bytes(raw)
    if len(raw) != size:
        raise ProtocolError('Frame must be exactly %d bytes, got %d' % (size, len(raw)))
    magic, version, op, seq, length, status, reserved = struct.unpack('<2sBBIHBB', raw[:12])
    if magic != b'GT' or version != expected_version or length > capacity or reserved:
        raise ProtocolError('Invalid magic/version/length/reserved')
    if crc32(raw[:-4]) != struct.unpack('<I', raw[-4:])[0]:
        raise ProtocolError('Frame CRC32 mismatch')
    if any(raw[12 + length:-4]):
        raise ProtocolError('Nonzero payload padding')
    try:
        status = Status(status)
    except ValueError as exc:
        raise ProtocolError('Unknown response status %d' % status) from exc
    return Frame(op, seq, status, raw[12:12 + length])


def response(raw, op, seq, mode='app'):
    f = decode(raw, mode)
    if f.op != (int(op) | 0x80) or f.seq != seq:
        raise ProtocolError('Response opcode/sequence mismatch')
    if f.status == Status.OK:
        lengths = {Op.INFO: (16, 24), Op.VERSION: (12,), Op.IDENTITY: (12,), Op.POLL: (64,), Op.BEGIN: (4,),
                   Op.DATA: (4,), Op.COMMIT: (4,), Op.ABORT: (4,)}
        if len(f.payload) not in lengths.get(Op(op), (0,)):
            raise ProtocolError('Unexpected response payload length')
        if op == Op.INFO:
            device_mode = f.payload[12]
            if device_mode != int(mode == 'boot') or len(f.payload) != (24 if device_mode else 16):
                raise ProtocolError('INFO mode/length mismatch')
            if device_mode and f.payload[15]:
                raise ProtocolError('INFO reserved byte is nonzero')
    elif op in (Op.BEGIN, Op.DATA, Op.COMMIT, Op.ABORT):
        # Protocol-level BAD_FRAME/SEQUENCE can precede the update dispatcher.
        allowed = (0, 4) if mode == 'boot' or f.status in (Status.BAD_FRAME, Status.SEQUENCE) else (4,)
        if len(f.payload) not in allowed:
            raise ProtocolError('Invalid updater error payload')
    elif f.payload:
        raise ProtocolError('Unexpected error payload')
    return f
