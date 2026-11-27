# Chip-specific IDM API

`gtb_port.devices` ports the shipped C# IDM register workflows to pure Python.
Chip identifiers are **indices**, not inferred commercial chip names.
Importing the module and constructing packet plans do not open hardware.
Validation here used fake transports only; no hardware was executed.

## Coverage

| Workflow | Explicit supported indices |
| --- | --- |
| Absolute IDM read/write, register and DDI read/write, I2C and SPI | 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13 |
| IDM enter/exit (including optional DDI sequence) | 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13 |

Unknown indices raise `UnsupportedChipError`. Full MP, flash erase/program/verification, firmware
loading, reboot/remap and general DDI page-selection workflows remain future work.
Register access alone is not a full replacement of those workflows.

## API

```python
from gtb_port.devices import DeviceClient, idm_write_packets, idm_read_chunks
from gtb_port.protocol import Interface

# Offline planning, returning HID payloads without report IDs:
reports = idm_write_packets(2, Interface.I2C, 0x40000090, b"\x01\x00\x00\x00")
reads = idm_read_chunks(2, Interface.SPI, 0x40000090, 4)

# Supply an existing GTBClient or Transport; no implicit connection is opened:
# device = DeviceClient(existing_client, 2, Interface.I2C, sleep=my_sleep)
# device.enter_idm(0x26, speed=3)  # speed is an explicit source speed byte
# value = device.read_register(0x90, 4)
# device.write_register(0x90, value)
# device.exit_idm(0x26)
```

`DeviceClient(client, chip_index, interface=Interface.I2C, *,
i2c_address=0x26, sleep=time.sleep, idm_option_enable=False,
interface_speed=None)` preserves caller ownership of the client
and transport. It does not automatically enter or exit IDM. The constructor's
`i2c_address` is the source device field embedded in SPI register commands;
it is separate from entry's `idm_address` and is not auto-configured.
Both addresses are restricted to seven bits rather than reproducing byte-cast
truncation. Pass the actual field value explicitly when it differs from 0x26.

- `read_idm(address, length, *, continuous=True) -> bytes`
- `write_idm(address, data) -> None`
- `read_register(offset, length)` / `write_register(offset, data)` add `0x40000000`.
- `read_ddi(offset, length)` / `write_ddi(offset, data)` add `0x50000000`.
- `enter_idm(idm_address, *, speed)` / `exit_idm(i2c_address)` return `None`.
- `idm_write_packets(...) -> list[bytes]` builds ACK-requiring write reports.
- `idm_read_chunks(..., continuous=True) -> list[IDMReadChunk]` builds read plans.
  Each chunk has `command` (optional ACK-requiring report), `outgoing` (bytes
  for `GTBClient.read_data`) and `skip` (response prefix to discard).

`idm_option_enable` mirrors the source's boolean field (default false).
Indices 6, 9, 11, 12, 13 consume it; other overrides ignore it.
Chip 5 I2C exit reconfigures speed from the source global setting. Here it uses
the most recent `enter_idm(..., speed=...)`, or constructor `interface_speed`
for standalone exit. Missing speed raises `ProtocolError` before I/O.
The UI entry/exit signatures are unchanged.

Errors propagate as existing protocol/transport exceptions after the bounded
entry/exit attempts described below. Ordinary register operations do not retry.
Feedback is disabled on read/write failure. Chip 1
entry releases its two GPIOs after the enable transfer even when that transfer
fails. These are exception-oriented equivalents of the C# boolean paths.

## Source mapping and wire details

All paths below are relative to `evidence/decompiled/`:

- `kernel/GTB/device.cs:4587–5017`: inherited absolute IDM access. All 14
  `device_N` classes were checked for access overrides; none replace these
  methods. Writes prepend `95 27` for indices 0–1, no prefix for later I2C,
  and the shifted slave address for later SPI. Chunk capacities are 48, 50,
  and 49 bytes respectively. Report indices and target addresses increment.
  Unused write-report tail bytes retain the previous report's content, as in C#.
- `device.cs:5024–5042`: register/DDI address-space wrappers.
- I2C reads send an ACKed `04 fb` address command then read up to 52 bytes.
  SPI reads clock up to 47 data bytes after a nine-byte command/dummy prefix.
  The source uses the shifted slave prefix for SPI reads even on indices 0–1;
  this asymmetry is preserved. Continuous reads set address bit 31;
  `continuous=False` ports `GTB_ReadIDM_All_AddressNonContinue` without setting
  it. Writes always set bit 31. Callers supply absolute addresses as in C#.
- `device_0/GTB/device_0.cs:14–63`: address, speed, reset pulse, forced-I2C
  `95 27 0f f0` entry and `95 27 0a f5` exit/address restoration.
- `device_1/GTB/device_1.cs:14–105`: GPIO gating, 600 ms entry delay;
  exit writes `55 aa 66`, `26` to `0x5000ff00`, then `00` to `0x500004a0`,
  restores the address and waits 50 ms. These transfers explicitly use I2C.
- `device_2`, `device_3`, `device_4`: their `GTB_EnterIDM`/`GTB_ExitIDM`
  methods and literal 65-byte key arrays. Long-packet key transfer is followed
  by ACKed host-program-end and enable. I2C entry on 2–3 updates register
  `0x90`: bytes 0/1 become `01 00`, byte 2 is masked with `f0`; 4 omits this.
- `kernel/GTB/protocol.cs:1579–1621,1662–1691,2147–2172`: host-program-end,
  long-packet enable and chip-0 reset timing.

### Exact later override behavior

The `GTB_EnterIDM`, `GTB_EnterIDM1`, `GTB_ExitIDM`, and `GTB_ExitIDM1`
methods were compared across every `device_5` through `device_13` file.
All share the same literal key bytes and long-packet/enable framing as 2–4.

| Indices | I2C entry attempts when requested address A != 0x26 | Post-enable behavior |
| --- | --- | --- |
| 5, 7, 8 | A, 0x26, A | Register 0x90 update |
| 9 | A, 0x26, A | DDI option bit set **or cleared**, then register 0x90 update |
| 6, 11, 12, 13 | A, 0x26, 0x26 | Optional DDI bit set, then register 0x90 update |
| 10 | A, 0x26, 0x26 | No register 0x90 or DDI update |

Attempts stop on first success. With A=0x26 all later indices attempt that
address at most twice. SPI attempts entry once. All later I2C exits attempt
the requested address, then 0x26 on failure (even if identical); SPI exits
once. Only chip 5 actually changes the bridge address and speed in its exit
helper: the other I2C overrides discard the address prefix and send the same
`0a f5` bytes on fallback. No retry delay is present in these source methods.
Protocol/transport exceptions trigger retries; programming exceptions do not.

The DDI option sequence uses `TP_DP_Select(sel=1, idm_en=false)` from
`kernel/GTB/device.cs:407–447`: read register 0x94, set byte 2 bit 7, write back.
Then `GTB_UnlockPage` (`:5175–5212`) writes `55 aa 66`, then `26` to DDI
0xffa0 (page index 7); read DDI 0x57a0, set/clear bit 2, write back;
finally write `55 aa 66`, then `10` to DDI 0xff00 (page index 0).
These page addresses/values are identical in all option-capable chip tables.
Exit clears the bit only when the option is enabled. Index 9 clears it on
entry even when disabled. This sequence also runs over SPI when applicable.

The source's 0x4f check in 6/11/12/13 sets byte 0 to 0xff, immediately
overwrites it with 01, and never reports a check failure; the port preserves
its observable effect rather than inventing a rejection. The subsequent
0x90 update sets bytes 0/1 to `01 00`, masks byte 2 with `f0`, and retains byte 3.

Source failure-counter semantics are preserved: option suboperations continue
after protocol/transport failures; a failed register-0x90 read still writes
the initialized four-byte buffer with the specified masks. Entry raises the
first accumulated error, allowing the outer retry. **The source exit counts
option failures but never checks that counter**: the port likewise completes
the sequence and uses the disable transfer's result to determine success.
Successful exit therefore does not prove the optional DDI bit update succeeded.

Lengths reject byte-counter overflow rather than reproducing C# truncation.
The same conservative 255-full-chunks-plus-remainder bound is applied to SPI
reads, even though their C# loop uses an integer. Address arithmetic rejects
32-bit wrap. Zero-length operations return no data but client methods still
toggle feedback like the source. No zero-length data transfer is emitted.

Run offline checks from `tools/gtb_python`:

```console
python -m unittest discover -s tests -p test_devices.py -v
```
