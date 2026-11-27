"""Offline port of BinGen_Tool V4.4.0.5 (20260130), using only stdlib.

Evidence: evidence/decompiled/BinGen_Tool/BinGen_Tool/FormMain.cs:
Get_CRC32 (273), ReadDPInitCode (1407), GetHeader (1467), CheckArgsMsg
(1516), Merge (1633), get_binfile_info (2045). kernel/GTB/CRC32.cs has
the same checksum. kernel/GTB/bin.cs contains embedded firmware byte arrays,
not a BIN generator; those payloads are neither executed nor redistributed here.

All seven Merge modes and all three IC indices are supported. FW/BL lengths
are checked, but their stored CRC is only read, never verified or regenerated,
matching get_binfile_info. DP header integer fields and register indices wrap
at their C# byte widths. Three-byte FF unlock commands are discarded, while
one-byte FF page selections remain in the serialized records.

Text parsing implements the stateless Process*Format methods (617-828,
924-1010, 1110-1256) with explicit format selection; see DP_TEXT_FORMATS.
Gaotong-lk, Taisite and Guoyu-RGB are unsupported: their stateful source paths
include case-sensitive checks after uppercasing, early empty-result failures,
and missing EOF flushes. No speculative repairs are made. Arbitrary C wrappers,
mixed formats, delay directives and inline block comments raise ValueError;
callers can supply already-parsed DPRegister objects instead. The explicit
formats bypass DetectFormat (which never selects TXD). Jieli intentionally
drops its final numeric token, as the source loop does. UDC counts are decimal.
This does not reproduce the GUI, clipboard, registry, automatic output files,
or the original parser's permissive/error-prone handling of arbitrary C text.
Errors are Python exceptions, rather than UTF-8 '(B)' error buffers.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable


IC_NAMES = ("GC7274C0", "GC7275", "GC7276")
PAGE_STATUS_VALUE = (0x10, 0x20, 0x21, 0x22, 0x23, 0x24, 0x25, 0x26,
                     0x27, 0x28, 0x29, 0x2A, 0xA3, 0xB3, 0xC3)
MERGE_COMPONENTS = (("fw",), ("bl",), ("dp",), ("fw", "bl"),
                    ("fw", "dp"), ("bl", "dp"), ("fw", "bl", "dp"))
DP_TEXT_FORMATS = ("plain", "ssd_send", "MTK-lk", "MTK-kernel", "Sikai",
                   "Gaotong-kernel", "kit", "Spreadtrum", "Jieli", "UDC", "TXD")
_FORMAT_ALIASES = {"Others": "plain", "Guoyu": "ssd_send"}


def _hex_tokens(line: str) -> list[str]:
    # Only numeric rows and their delimiters; never extract numbers from C code.
    if re.search(r"[^0-9a-fA-FxX\s,{}\[\];]", line):
        raise ValueError("invalid hex byte or unsupported syntax")
    tokens = re.sub(r"[\s,{}\[\];]+", " ", line).strip().split()
    if not tokens or any(not re.fullmatch(r"(?:0[xX])?[0-9a-fA-F]{1,2}", t)
                         for t in tokens):
        raise ValueError("invalid hex byte or unsupported syntax")
    return tokens


def _vendor_record(line: str, format: str) -> DPRegister | None:
    """Translate one supported vendor row, preserving source indexing/counts."""
    if format in ("MTK-kernel", "Sikai"):
        function = "lcm_dcs_write_seq_static" if format == "MTK-kernel" else "MIPI_WR"
        match = re.fullmatch(re.escape(function) + r"\s*\(([^()]*)\)\s*;?", line,
                             re.IGNORECASE if format == "Sikai" else 0)
        if not match:
            raise ValueError(f"expected {function}(...)")
        args = match[1]
        if format == "MTK-kernel":
            # Source ignores token 1 (the context argument), validates 2 onward.
            context, sep, args = args.partition(",")
            if not sep or not re.fullmatch(r"\s*[A-Za-z_]\w*\s*", context):
                raise ValueError("expected a simple MTK context argument")
            payload = bytes(int(t, 16) for t in _hex_tokens(args))
        else:
            payload = bytes(int(t, 16) for t in _hex_tokens(args))[1:]
        if len(payload) < 2:
            # Source returns a comment for num <= 1, thus no DPREG.
            return None
    elif format == "Jieli":
        match = re.fullmatch(r"_BEGIN_\s*[,\s](.*?)\s*[,\s]_END_\s*[,;]?", line)
        if not match:
            raise ValueError("expected _BEGIN_ ... _END_ numeric row")
        values = bytes(int(t, 16) for t in _hex_tokens(match[1]))
        # ProcessJieliFormat iterates j < list.Count - 1, not list.Count.
        payload = values[:-1]
    elif format == "MTK-lk":
        match = re.fullmatch(r"\{\s*([^,{}]+),\s*([^,{}]+),\s*\{([^{}]*)\}\s*\}\s*[,;]?", line)
        if not match:
            raise ValueError("expected {address,decimal_count,{values}}")
        address = _hex_tokens(match[1])
        count_tokens = _hex_tokens(match[2])
        values = _hex_tokens(match[3]) if match[3].strip() else []
        if len(address) != 1 or len(count_tokens) != 1:
            raise ValueError("invalid MTK address/count")
        count = int(re.sub(r"^0[xX]", "", count_tokens[0]), 10)
        if not 0 <= count <= 255 or count != len(values):
            raise ValueError("Count error!")
        payload = bytes(int(t, 16) for t in address + values)
    else:
        # UDC's leading 9200 is a command word, not a byte.
        if format == "UDC":
            match = re.match(r"^(?:0[xX])?9200(?=[\s,])", line)
            if not match:
                raise ValueError("expected UDC 0x9200 command word")
            tokens = _hex_tokens(line[match.end():])
            count = int(re.sub(r"^0[xX]", "", tokens[0]), 10)
            if not 0 <= count <= 255:
                raise ValueError("UDC count must be a decimal byte")
            start = 1
            if count > 2:
                if len(tokens) < 3:
                    raise ValueError("Count error!")
                inner_count = int(re.sub(r"^0[xX]", "", tokens[1]), 10)
                if not 0 <= inner_count <= 255 or inner_count + 3 != len(tokens):
                    raise ValueError("Count error!")
                start = 3
            elif count != 2 or len(tokens) != 3:
                raise ValueError("Count error!")
            payload = bytes(int(t, 16) for t in tokens[start:])
        else:
            values = bytes(int(t, 16) for t in _hex_tokens(line))
            if format in ("Gaotong-kernel", "kit"):
                if len(values) < 8 or values[6] + 7 != len(values):
                    raise ValueError("Count error!")
                payload = values[7:]
            elif format == "Spreadtrum":
                if len(values) < 5 or values[3] + 4 != len(values):
                    raise ValueError("Count error!")
                payload = values[4:]
            else:  # TXD: first byte is discarded by ProcessTXDFormat.
                payload = values[1:]
    # AddToKeyValueDPReg only stores writes with at least one value.
    return DPRegister(payload[0], payload[1:]) if len(payload) >= 2 else None


def crc32(data: bytes, length: int | None = None) -> int:
    """Get_CRC32: polynomial 0x04C11DB7, init FFFFFFFF, no reflection/xorout."""
    data = bytes(data)
    if length is None:
        length = len(data)
    if not 0 <= length <= len(data):
        raise ValueError("CRC length outside input")
    crc = 0xFFFFFFFF
    for value in data[:length]:
        crc ^= value << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x04C11DB7 if crc & 0x80000000 else 0)) & 0xFFFFFFFF
    return crc


@dataclass(frozen=True)
class BinInfo:
    length: int
    stored_crc: int
    version_major: int
    version_minor: int


def inspect_bin(data: bytes, kind: str = "fw", ic_index: int = 1) -> BinInfo:
    """Validate source length rules and read trailer metadata (not CRC validation)."""
    if ic_index not in range(3):
        raise ValueError("IC index error")
    if kind not in ("fw", "bl"):
        raise ValueError("kind must be 'fw' or 'bl'")
    expected = (81920 if ic_index == 0 else 65536) if kind == "fw" else 4096
    if len(data) != expected:
        raise ValueError(f"{kind.upper()} length error! Not equal {expected // 1024}K!")
    return BinInfo(len(data), int.from_bytes(data[-8:-4], "big"),
                   int.from_bytes(data[-12:-10], "little"),
                   int.from_bytes(data[-10:-8], "little"))


@dataclass(frozen=True)
class DPRegister:
    address: int
    values: bytes

    def __post_init__(self):
        if not 0 <= self.address <= 255:
            raise ValueError("DP address must be a byte")
        object.__setattr__(self, "values", bytes(self.values))


def encode_dp_records(registers: Iterable[DPRegister]) -> bytes:
    """ReadDPInitCode's DPREG-to-(address, index, value) transformation."""
    result = bytearray()
    for reg in registers:
        if reg.address == 255:
            if len(reg.values) == 3:
                continue
            if len(reg.values) != 1:
                raise ValueError("Invalid cmd! FF requires one or three values")
            if reg.values[0] not in PAGE_STATUS_VALUE:
                raise ValueError(f"Invalid page! {reg.values[0]:02X}")
        for index, value in enumerate(reg.values):
            result.extend((reg.address, index & 255, value))
    if not result:
        raise ValueError("No valid reg!")
    return bytes(result)


def parse_dp_text(text: str, format: str = "plain") -> list[DPRegister]:
    """Parse explicit vendor rows; supported choices are DP_TEXT_FORMATS.

    Whole-line // comments, trailing // comments, and standalone multiline
    /* ... */ comment blocks are supported. SSD_SEND's first byte is ignored,
    as in ProcessGuoyuSikaiMTKKernelFormat; it is not a payload length.
    """
    format = _FORMAT_ALIASES.get(format, format)
    if format not in DP_TEXT_FORMATS:
        raise ValueError("Supported DP text formats: " + ", ".join(DP_TEXT_FORMATS))
    registers = []
    in_comment = False
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if in_comment:
            if "*/" in line:
                if not line.endswith("*/"):
                    raise ValueError(f"Line {number}: inline block comments unsupported")
                in_comment = False
            continue
        if line.startswith("/*"):
            if "*/" in line and not line.endswith("*/"):
                raise ValueError(f"Line {number}: inline block comments unsupported")
            in_comment = "*/" not in line
            continue
        line = line.split("//", 1)[0].strip()
        if not line:
            continue
        if format not in ("plain", "ssd_send"):
            try:
                record = _vendor_record(line, format)
            except (ValueError, IndexError) as exc:
                raise ValueError(f"Line {number} ({format}): {exc}") from exc
            if record is not None:
                registers.append(record)
            continue
        if format == "ssd_send":
            match = re.fullmatch(r"SSD_SEND\s*\(([^()]*)\)\s*;?", line)
            if not match:
                raise ValueError(f"Line {number}: expected SSD_SEND")
            line = match[1]
        tokens = re.split(r"[\s,]+", line)
        if any(not re.fullmatch(r"(?:0[xX])?[0-9a-fA-F]{1,2}", t) for t in tokens):
            raise ValueError(f"Line {number}: invalid hex byte or unsupported syntax")
        values = bytes(int(t, 16) for t in tokens)
        if format == "ssd_send":
            values = values[1:]
        if len(values) < 2:
            raise ValueError(f"Line {number}: expected address and at least one value")
        registers.append(DPRegister(values[0], values[1:]))
    if in_comment:
        raise ValueError("Unclosed block comment")
    return registers


def build_dp_header(dp_records: bytes, fspi_mode: int = 0xF0) -> bytes:
    """GetHeader: 12-byte header, four-byte-aligned records, four-byte CRC.

    Despite its source name, this returns the entire DP block. Input records
    must be unpadded triples from encode_dp_records, not an existing DP block.
    """
    records = bytes(dp_records)
    if not records or len(records) % 3:
        raise ValueError("Reg length error!")
    if not 0 <= fspi_mode <= 255:
        raise ValueError("FSPI mode must be a byte")
    count = len(records) // 3
    records += bytes((-len(records)) % 4)
    header = ((len(records) + 16) & 0xFFFF).to_bytes(2, "big")
    header += (count & 0xFFFF).to_bytes(2, "big")
    header += bytes((fspi_mode, 255 - fspi_mode, 0, 0))
    header += crc32(header).to_bytes(4, "big")
    body = header + records
    return body + crc32(body).to_bytes(4, "big")


def merge_bin(mode: int, *, ic_index: int = 1, fw: bytes | None = None,
              bl: bytes | None = None, dp_records: bytes | None = None,
              fspi_mode: int = 0xF0) -> bytes:
    """Merge modes: 0 FW, 1 BL, 2 DP, 3 FW+BL, 4 FW+DP, 5 BL+DP, 6 all.

    Mode 4 inserts 4096 FF bytes in place of BL. No leading FW space is
    inserted for modes 1, 2 or 5. Inputs not selected by mode are rejected.
    IC 2 accepts BL here, matching public Merge, although its GUI disables BL.
    """
    if mode not in range(7):
        raise ValueError("Merge mode error")
    if ic_index not in range(3):
        raise ValueError("IC index error")
    parts = {"fw": fw, "bl": bl, "dp": dp_records}
    selected = MERGE_COMPONENTS[mode]
    for name, data in parts.items():
        if (name in selected) != (data is not None):
            raise ValueError(f"Mode {mode}: incorrect presence of {name}")
    result = bytearray()
    if fw is not None:
        inspect_bin(fw, "fw", ic_index)
        result.extend(fw)
    if bl is not None:
        inspect_bin(bl, "bl", ic_index)
        result.extend(bl)
    elif mode == 4:
        result.extend(b"\xff" * 4096)
    if dp_records is not None:
        result.extend(build_dp_header(dp_records, fspi_mode))
    return bytes(result)
