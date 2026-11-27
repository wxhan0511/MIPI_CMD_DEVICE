# GC7272 SPI touch capture

`gtb_port.touch.capture_touch(client, timeout_ms=5000, max_frames=100)` operates
on a supplied, already-open `GTBClient`. Import and tests are hardware-free.
The intended device is chip index **6**, HID **8888:EFEF**, serial
**0001A0000000**, bridge version **1027**, ID **1**, address **0x26**,
SPI speed **2**, saved CPOL/CPHA **0/0** (bridge wire mode **3**).
The caller is responsible for selecting that device and finishing IDM/CRC
operations before capture. The client must have exclusive ownership.

```python
from gtb_port.touch import capture_touch

# client is the same already-open GTBClient used by the caller.
result = capture_touch(client, timeout_ms=10000, max_frames=500)
print(result.stop_reason, len(result.frames), result.errors)
for frame in result.frames:
    print([(p.id, p.x, p.y) for p in frame.contacts])
# result.reports retains all received payloads, including rejected frames.
```

The function enables interrupt transfers **before** speed/mode configuration,
selects normal firmware demo mode by default, configures the bridge's SPI
stream, and receives until the deadline or frame/report limit.
`configure_bridge=False` skips SPI speed/mode configuration; `select_demo=False`
skips the startup firmware-mode write. Both flags preserve the streaming lifecycle.
No startup interrupt-disable or feedback-disable command is sent.
After a successful stream-start write, cleanup follows the GUI stop path:
disable interrupt transfers, set bridge I2C address 0x26 (2 ms delay), set firmware
demo mode (SPI write's 2 ms delay plus SetFWMode's 10 ms), send `FD FF E0`
**20 times with 2 ms after each**, then re-enable interrupt transfers. The
firmware remains in demo mode; no previous stream is restored. Stop is not
acknowledged. On stop failure remaining stop steps are skipped, but interrupt
re-enable is attempted. A failed startup does not trigger further stop writes.
Queued reports may remain after cleanup: the owner should drain them with a
bounded read loop before a subsequent synchronous request/response operation.

The monotonic deadline includes setup, and each HID read uses at most the
remaining whole milliseconds and the client's per-read timeout. There are
also finite frame/report limits. The transport's `write()` API has no timeout,
so a blocked native HID write cannot be bounded here; the fixed 10 ms firmware
settling sleep and cleanup can extend elapsed wall time beyond the deadline.
Transport errors propagate; checksum/framing errors are retained in `errors`.
The **original exception** is preserved if cleanup also fails. Its
`touch_capture` attribute contains frames, raw reports, capture errors,
`cleanup_errors`, and all attempted `writes` (including failed writes, which
must not be interpreted as delivered). Cleanup-only failure also raises with
this evidence attached. Save it even if no frames were collected:

```python
from dataclasses import asdict
try:
    result = capture_touch(client, configure_bridge=False, select_demo=False)
except Exception as exc:
    partial = getattr(exc, "touch_capture", None)
    if partial is not None:
        print(asdict(partial))  # persist with the caller's bytes-aware serializer
    raise
```
An empty capture is a diagnostic result, not a successful touch verification.

## Source chain

All paths below are under `evidence/decompiled/`; these are existing retained
REA decompilations. `evidence/manifest.json` binds the artifacts to SHA-256:
GTB_Tool `38030667965cdb47c178bd706d502017a5231aa2a034413bf7cff4df75bb5eae`,
kernel `8d3dea3042970f890c83d3f2827ec033b9b73a44e618681f5b6e407c7b84c7ae`,
device_6 `bae99c160c5cbde0984d9e3d4c356e7483a2f809fca7dfcd2273b6a5555c4fe7`.

* Original `D:\GC上位机\GTB_TOOL\GTB_Tool_20260202_1_最新版本\GTBsetting.ini`,
  `[MP_SETTING]` and `[TOUCHREPORT_DEMO_0]` (lines 187–215): 65-byte frame,
  offset zero, ten six-byte slots, ID byte 0 shifted right 3, X high byte 1,
  Y high byte 2, X/Y low nibbles in byte 3. Native panel dimensions 720×1600.
  Saved `FW_mode=1` means raw data; this API deliberately selects mode 0.
* `kernel/GTB/ini_config.cs:1371–1490`: section uses **IC_type**, not chip
  index; both command bytes 1 and 9 become address 0x26, and read length is 65.
* `kernel/GTB/device.cs:4510–4540`: inherited `SetFWMode(0,0,0,false)` sends
  inner `40 A0 00 00 73 71 00 00 00` using GTB SPI data-write framing,
  without an IDM prefix, followed by 10 ms delay. `device_6` has no override.
* `kernel/GTB/protocol.cs:1183–1223` and
  `GTB_Tool/GTB_Tool/FormDebug.cs:3751–3803`: dynamic command packet is
  `40 FD 00 E0 01 00 00 41 00 26 01 00 41 FF FF FF FF 26 FF FF`, padded
  to 64 bytes. E0 encodes chip=6/type=0/report_format=1.
* `FormDebug.cs:6075–6112`: GUI buffers include HID report ID at offset zero.
  In this adapter's **unnumbered 64-byte payload**, command is at 1, chunk
  index at 5, big-endian length at 6:8, data at 8. A demo frame comprises
  chunk 0 with 56 bytes then chunk 1 with 9. Only SPI `FD` is assembled.
* `FormDebug.cs:6165–6391`: ESD signature at frame offsets 2:6 is
  `72 02 00 01`; checksum is two's-complement sum of the first 64 bytes in
  byte 64 (equivalently all 65 sum to zero modulo 256). ID range is 1–10;
  `X=(byte1<<4)|(byte3>>4)`, `Y=(byte2<<4)|(byte3&15)`. More than two
  zero-coordinate entries is GUI UNKNOWN_ERROR. Duplicate IDs overwrite the
  earlier slot. The API always validates checksum, even if GUI checkbox is off.
* `kernel/GTB/TouchReportMutual.cs` supplies ID/X/Y/raw arrays; it defines no
  additional wire header. `FormDebug.cs:3098–3106` supplies stream stop.

## Validation and limits

### Lifecycle repair after operator-reported hardware results

The operator reported that startup `FC 04 01` succeeded but the immediately
following feedback-disable write returned -1, and subsequent operations hung.
After priming with the original tool, a reduced capture received one valid idle
frame (`40 FD 00 E0 ED 00 00 38 ...`, then `40 FD 00 E0 ED 01 00 09 ...`).
After a single stop write, the next start failed and identity requests hung.
These observations establish one valid frame, not repeatable streaming. They
do not establish disconnection; PnP reportedly remained OK.

The source-backed discrepancies repaired here are:

* `FormDebug.cs:4149–4190`: interrupt disable encloses **stop/reset**, not start.
  `FormMain.cs:1193–1195,1258–1444` reconnects, queries identity, sends software
  reset `F0 01`, configures voltage/debug, then enables interrupts before
  `FormDebug.cs:3657` configures the interface. Start sends FD at line 3803
  and begins async reads at 3884–3886; there is no post-FD interrupt toggle.
* `FormDebug.cs:3093–3106`: stop sets address, restores demo mode while the
  debug form is visible, and repeats FD stop 20 times with 2 ms spacing.
  The previous one-write cleanup omitted those lifecycle steps.
* `protocol.cs:1331–1427`: non-feedback SPI writes wait 2 ms and do **not**
  send a feedback toggle. `device.SetFWMode` adds a further 10 ms delay.
* `protocol.cs:431–445,1183–1223,2061–2082` routes both dynamic commands and
  interrupt-enable commands through **interrupt**, not control, transfers.
  `GenericHid/USBHID.cs:263–274` uses synchronous `FileStream.Write`; control
  uses `HidD_SetOutputReport` in a separate method at 251–260. No arbitrary
  generic inter-command delay or control-transfer fallback is supported here.
  Also, `GalaxyWrite_64Bytes` assigns the low-level return to `flag` but returns
  true regardless: original GUI success alone does not prove every write worked.

Incorrect start/stop ordering and incomplete stop pacing are plausible causes
of bridge state mismatches. The exact reason for -1/hangs remains unknown.
This patch has **not** been hardware-verified and does not claim recovery of
the current stalled bridge. In particular, disabling interrupts during stop
is sourced, but may still expose the reported next-write failure; it is now
observable without masking earlier errors.

The supplied-client API still does not reproduce the GUI's handle reconnect,
queue flush, `F0 01` software reset, voltage/debug configuration or async read
machinery. Those operations are outside this narrow adapter and require a
caller-established working bridge state. The port uses the sourced non-feedback
SetFWMode variant (also used by ResetAllState); interactive start uses the ACKed
variant when its firmware-switch checkbox is enabled. Neither retained static
source nor the single idle frame establishes which remaining difference causes
the observed stall. No automatic reset, reconnect, or retry of failed writes
has been added.

`python -m unittest discover -s tests -p test_touch.py` tests synthetic frames,
checksum corruption, ESD, bit extraction, ordered reassembly/resynchronization,
source command bytes, bounded reads, error cleanup and evidence retention.
Fixtures are synthetic source-derived vectors, now using the operator-reported
E0/ED report-header bytes. Tests also check exact lifecycle order, 20-stop pacing,
the preserved configuration flags, primary-error identity, partial capture on
cleanup failure, and no cleanup after failed start.

Only this INI's normal demo layout is implemented. No guessed FA read polling,
raw/mixed frame parsing, pressure, or status-bit meanings are used. Coordinates
are native and unscaled; the generic GUI path does not reject coordinates
outside its configured panel. Reserved slot bytes and frame bytes 60–63 are
preserved but not interpreted. The bridge frame has no sourced sequence number
to distinguish lost whole frames or every possible cross-frame fragment mix;
ordered chunks plus checksum are the available checks. A new first chunk
resynchronizes an incomplete frame. No live hardware was accessed during this
implementation, and neither touch functionality nor firmware CRC readback is
claimed verified by these offline tests. A live checksum-valid empty-contact
frame establishes reporting, while touch/move/release frames are needed to
demonstrate changing contacts. Firmware CRC verification is a separate caller
operation, unrelated to this 8-bit report checksum.
