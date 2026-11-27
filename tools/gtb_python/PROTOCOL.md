# GTB protocol port: evidence, API, and limits

This is a bounded pure-Python port of the decompiled managed implementation,
not a .NET wrapper. Findings below are **static source observations**, not
hardware validation. No original executable or hardware was run for this port.
Paths below are relative to `evidence/decompiled/kernel/`.

## Evidence map

| Feature | Source |
|---|---|
| 64-byte payload / zero report-ID prefix | `GTB/protocol.cs:320–332`, `453–485`, `2620–2661` |
| Interrupt transfers use Windows file-stream read/write | `GenericHid/USBHID.cs:174–182`, `263–268` |
| Enumerated bridge VID/PID = `8888:EFEF` | `GTB/protocol.cs:374–396` (decimal 34952 / 61423) |
| UART/debug framing | `GTB/protocol.cs:498–626` |
| Version and bridge ID | `GTB/protocol.cs:628–767` |
| GPIO write | `GTB/protocol.cs:769–799` |
| Bus speed, I2C address, UART baud rate | `GTB/protocol.cs:1127–1158`, `1281–1329` |
| Ordinary I2C/SPI data write/read | `GTB/protocol.cs:1331–1429`, `1752–1827` |
| Ordinary register write/read | `GTB/protocol.cs:1693–1750`, `1947–2005` |
| Feedback, debug, interrupt enable | `GTB/protocol.cs:2007–2088` |
| Transfer ACK | `GTB/protocol.cs:2922–2982` |
| CRC algorithm / raw-data trailer | `GTB/CRC32.cs:5–19`, `GTB/protocol.cs:2416–2426` |
| IDM register/DDI address spaces differ | `GTB/device.cs:5024–5041` |

These file/line references identify exported decompilation evidence; this worker
did not create a separate REA evidence record or reopen the parent's target.

## Wire format

All builder results are **64 bytes**, starting with `40`. HID output adds one
leading `00` report ID, for 65 bytes. Input is normalized from either an
unnumbered 64-byte hidapi payload or a 65-byte report with ID zero. The original
Windows reader uses the latter. `1A 2C 3B 59` at the tail of its read buffer is a
host-side asynchronous completion sentinel, **not a wire trailer or checksum**.

Common command layouts (offsets exclude the HID report ID):

* `F1`: version request; reply bytes 2..5 combined as four nibbles using shifts
  12, 8, 4, 0. `F2`: bridge ID in reply byte 2.
* `F6 D6 B6 00 00 LL LL`: UART/debug bytes from offset 8, at most 56 bytes;
  each chunk has its own big-endian length. Text can append CRLF.
* `F9` = I2C, `FA` = SPI. Byte 2 = zero, byte 3 = 1 write / 2 read,
  byte 4 = 2, byte 5 = chunk index, bytes 6..7 = big-endian chunk length,
  data at offset 8. Read requests carry outgoing SPI/dummy bytes too.
  Read response byte 2 must be zero.
* `FC 02 01/00`: feedback enable/disable. ACK has command `ED`, marker `ED`
  at byte 4 and a **nonzero success** byte at offset 3.
* `FC 03 01` enables debug only when both enable and engineer-mode flags are
  true. Interrupt enable uses `FC 04 00`; disable uses `FC 04 01`.
* `F8 01 C8 AA`: I2C address byte; `F8 (01/02) D8 00 SS`: bus speed selector;
  `F8 03` with a big-endian 32-bit baud rate at offsets 8..11.

Ordinary registers use an **inner** six-byte command `40 RW AH AL LH LL`,
where RW is zero for write, one for read. This is sent through ordinary
`write_data` with feedback, followed after 1 ms by a separate data write/read.
Register chunks are at most 52 bytes. Importantly, the source **reuses the same
16-bit address for every chunk**; the port preserves that behavior and does
not infer auto-increment semantics. This API is not the 32-bit IDM interface.

There is no generic HID-packet checksum in these functions. `crc32_gtb` ports
the actual non-reflected `04C11DB7` polynomial with initial `FFFFFFFF` and no
final XOR (CRC-32/MPEG-2). `verify_crc_trailer` checks the big-endian four-byte
trailer observed in MP raw data, independently of HID framing. It does not
claim that every data reply has a CRC. Check vector: `123456789 -> 0376E6E7`.

## Integration API

```python
from gtb_port.protocol import (
    GTBClient, HidTransport, Interface, data_packets, debug_text_packets,
)

# Offline; no optional dependency or hardware access:
frames = data_packets(Interface.I2C, bytes.fromhex("40 01 12 34 00 02"))
debug_frames = debug_text_packets("help", newline=True, encoding="ascii")

# Only explicit caller actions enumerate/open hardware:
# devices = HidTransport.enumerate()
# with HidTransport(devices[0]["path"]) as transport:
#     client = GTBClient(transport)
#     version = client.get_version()
#     bridge_id = client.get_id()
#     value = client.read_register(Interface.I2C, 0x1234, 2)
```

`Transport` is a structural interface: `write(payload) -> None`,
`read(timeout_ms=100) -> bytes`, `close() -> None`. Its payloads are exactly
64 bytes without the report ID. A UI can inject a fake or its own transport.
`GTBClient` exposes `exchange`, `get_version`, `get_id`, `send_debug`,
`write_data`, `read_data`, `write_register`, `read_register`.
Other settings are standalone `*_packet` builders, sent by `transport.write`.
`read_data` takes the outgoing dummy/SPI bytes, whose length is the read length.
`write_data` defaults to feedback; without feedback it applies the source's
6 ms I2C / 2 ms SPI pacing. The caller owns transport lifetime and serialization;
the client is synchronous and should run off a UI thread.

The optional dependency is the PyPI **hidapi** package exposing `hid.device()`.
It is imported only when enumerating/opening. Explicit device paths avoid
silently selecting one of multiple bridges. Live compatibility, report
descriptor details, OS permissions and driver behavior remain unverified.

## Deliberate validation differences

* Raises `ProtocolError`, `DeviceError`, `TransportError`, or `TransportTimeout`
  rather than swallowing exceptions and returning false. Missing optional
  hidapi produces the ordinary `ImportError`.
* Rejects malformed payload lengths, command mismatches, read lengths/indexes,
  failed ACKs and bad CRC trailers. Read length/index echo validation is stricter
  than the original, which merely checks response status and copies requested
  bytes; firmware echo behavior has not been tested on hardware.
* Zeroes unused tail bytes. Original chunk loops reuse buffers, sometimes
  retaining previous chunk tails beyond the declared length.
* Rejects out-of-range addresses instead of truncating to 16 bits. Data transfer
  lengths reject source byte-counter overflow (maximum 14335 bytes per call).
* Does not emulate busy-spin async completion, dropped write failures in
  `GalaxyWrite_64Bytes`, or repeated reads waiting for an ACK. A timeout or
  unexpected response is explicit; writes are not automatically replayed.
* Defaults text to explicit ASCII, not Windows `Encoding.Default`; choose an
  encoding explicitly for the source machine's legacy code page.

## Remaining functionality

Not a complete replacement for all of `protocol.cs` or `device.cs`: long-packet
2048-byte transfers, flash programming/erase/host-download acknowledgments,
dynamic firmware commands, IDM entry/exit and per-chip 32-bit register access,
DDI sequences, MP-test acquisition/reassembly/retry logic, INА226 power
measurement, reset and power sequencing, LCD/autostart, GPIO reads/config,
serial/ADB and device discovery through WMI remain unported. The base device
class maps IDM registers to `0x40000000 + offset` and DDI to
`0x50000000 + offset`; substituting the ordinary register API would be wrong.
The standalone CRC helper does not implement those large MP workflows.

Validation is offline: deterministic framing vectors, transfer sequences,
boundary/error replies, known CRC vector/corruption, and fake HID I/O failures.
Run from this directory: `python -m unittest discover -s tests -p test_protocol.py`.
