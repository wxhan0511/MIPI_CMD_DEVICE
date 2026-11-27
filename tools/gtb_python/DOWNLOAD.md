# GC7272 RAM host-download

`gtb_port.download` implements the **online IDM RAM host-download** path for
**GC7272, source chip index 6, exactly 65,536 bytes**. It does not erase or
program flash. RAM download is volatile; it is not a persistent firmware update.
There is no flash option, offline-bridge mode, or non-IDM download fallback.

## Requested artifact and execution status

The local file was read offline and its size/hash independently confirmed:

- Path: `D:\IC_FW\7272_TDDI_trunk_20250227_65156B2G5\GC7272.bin`
- Size: **65,536 bytes**
- SHA256: `76ABA61546571ECD414C3A53D51AB15CC46A5AA138DA45F3B4B9A97918E45A65`

**No hardware was opened, enumerated, reset, downloaded, or executed during
implementation/testing.** The caller now reports one connected VID:PID
`8888:EFEF`, serial `0001A0000000`, version `0x1027`, ID `1`, and confirms RAM
HostDownload over SPI with saved speed selector `2`. These are caller-provided
hardware observations, not hardware test results from this module. Tests use
only an in-memory bridge/register/RAM simulator.

## API and explicit settings

```python
from pathlib import Path
from gtb_port.devices import DeviceClient
from gtb_port.download import download_ram, ram_download_packets, REQUESTED_SHA256

image = Path(r"D:\IC_FW\7272_TDDI_trunk_20250227_65156B2G5\GC7272.bin").read_bytes()

# Offline: interface and SPI command slave address must come from actual settings.
# reports = ram_download_packets(image, interface, i2c_address=slave_address)

# EXECUTION API, shown for integration only. The module never opens a device.
# device = DeviceClient(existing_gtb_client, 6, interface,
#                       i2c_address=slave_address,
#                       idm_option_enable=idm_option_enable)
# result = download_ram(device, image, expected_sha256=REQUESTED_SHA256,
#                       idm_address=idm_address, exit_address=application_address,
#                       speed=interface_speed, bus_mode=bus_mode,
#                       t2_enable=t2_enable)
```

`ram_download_packets(image, interface, *, i2c_address)` is pure and returns
64-byte HID payloads without report IDs. It validates image size and framing;
the execution API additionally requires and checks the expected SHA256 before I/O.

`download_ram(device, image, *, expected_sha256, idm_address, exit_address,
speed, bus_mode, t2_enable)` accepts an existing **index-6 DeviceClient** and
returns `DownloadResult(bytes_written, bytes_verified, sha256, write_packets,
remapped)` only after verified download, remap ACK, and successful IDM exit.
The caller keeps ownership of the underlying GTBClient/Transport.

| Setting | Meaning / required choice |
| --- | --- |
| DeviceClient `interface` | Explicit I2C (0) or SPI (1), according to wiring |
| DeviceClient `i2c_address` | Seven-bit source device-field address; embedded in SPI commands, initial I2C configuration |
| DeviceClient `idm_option_enable` | Source optional DDI bit sequence; explicitly match the intended setting |
| `idm_address` | Seven-bit address for IDM entry; DeviceClient retains the source retry/fallback sequence |
| `exit_address` | Source application I2C address argument for IDM exit |
| `speed` | Source interface speed **selector byte**, not a frequency in Hz |
| `bus_mode` on I2C | Exact source `I2C_mode` **boolean**; true sends `fc 00 00`, false sends `fc 00 01` |
| `bus_mode` on SPI | Source `spi_cpol_cpha` integer 0–3 |
| `t2_enable` | Boolean selecting source PB9 GPIO configuration (port 1, bit 9, config 0, mode 2) |

No bus, address, speed, or GPIO setting is inferred from the file name or hash.
Image size/hash validation does not establish target identity or board compatibility.

## Recovered sequence and source evidence

Paths refer to `evidence/decompiled/`:

1. `GTB_Tool/GTB_Tool/FormDataAnalyze.cs:940` explicitly defines
   `IC_INDEX_GC_7272 = 6`; index 10 is separately named GC7272CA.
2. `FormISP.cs:1663–1675,1741–1760,2606–2613` configures the interface,
   obtains the source settings, disables offline mode and dispatches to
   `Program_HostDownloadIDM` when IDM is selected. The module performs the
   applicable bus mode/address/speed/T2 configuration from
   `kernel/GTB/device.cs:4180–4219`, using packet definitions in
   `kernel/GTB/protocol.cs:1046–1098,1127–1158,801–839`.
   FormISP's `ResetGTBDevice` calls the application's `GTB_Connect` connection
   workflow (`FormMain.cs:1193–1196`). Connection/reconnection belongs to the
   caller here; this API expects an open, exclusively owned, clean transport.
3. `device_6/GTB/device_6.cs` does not override `Program_HostDownloadIDM`,
   `GTB_ReadRamIDM`, or `GTB_IDMRemap`. Its entry/exit overrides are delegated
   to the existing DeviceClient, including source retries/options.
4. `kernel/GTB/device.cs:1003–1215` supplies the <=64 KiB online IDM transfer.
   For index >=3, RAM bank byte is 02, so the first address bytes are
   `80 02 00 00` (write/continuous bit plus RAM address `0x00020000`).
   Data capacities are **50 bytes I2C**, **49 bytes SPI**. SPI prepends the
   shifted device-field slave address. Packet index high/low bytes occupy
   payload offsets **2 and 5**, allowing transfers beyond index 255.
   Each write requires a GTB ACK. A 64 KiB image uses 1,311 I2C packets or
   1,338 SPI packets. The final report retains the source's unused tail bytes.
   Generic DeviceClient.write_idm has a byte-counter bound and is deliberately
   not used for the full image transfer.
5. `device.cs:1330–1368` sends `Host_Program_End(waitACK=false, flash_en=false)`,
   reads eight bytes at image offset `fw_len-12`, remaps, then exits IDM.
   `GTB_ReadRamIDM` at `:5249–5256` maps index 6 reads to `0x00020000 + offset`.
6. This port **strengthens verification**: all 65,536 bytes are read back in
   4,096-byte windows and compared byte-for-byte before remap. These windows
   stay within DeviceClient's read-counter limit. A SHA256 of the verified
   readback is returned. The source's eight-byte trailer check is included
   in this full comparison, and corruption anywhere blocks remap and exit.
7. `GTB_IDMRemap` at `device.cs:4543–4584` switches I2C to address 0x26 and
   writes `05 fa 40 00 00 50 01`; SPI prepends the shifted device slave
   address. **Address bit 31 is not set in the remap command.** It therefore
   cannot be replaced with an ordinary DeviceClient register write.
8. Source chip-6 IDM exit follows successful remap, then feedback is disabled.
   No extra reset, flash erase, or power cycling is added.

The separate non-IDM `Program_HostDownload` (`device.cs:834–1001`) uses
HostDownloadStart, reset/bootloader-ready ACK, 56-byte data packets and its own
retry/end-status semantics. This module does **not** mix that boot-handshake
workflow into IDM download.

`FormISP.cs:1832–1860` also calls a post-download hardware CRC routine, entering
IDM again after 150 ms. That CRC-engine workflow is not ported here; mandatory
full-RAM readback is the implemented verification method. It confirms bytes
loaded, not successful firmware startup, hardware CRC-engine status, or working
touch/display functionality. No claim of those post-boot properties is made.

## Failure semantics

- All image/hash/settings checks occur before transport writes.
- No automatic image-transfer retry. Only existing chip entry/exit retries run.
- `VerificationError` identifies the first mismatching image offset. Protocol,
  ACK and transport errors propagate. Exit failure does not return success.
- Feedback is disabled in the transfer cleanup path. A failure before remap
  does **not** automatically exit IDM or execute a partially written image.
- A failure during/after remap may leave execution state uncertain; do not
  assume a failed call means the target never started the image.
- DeviceClient's documented source exit behavior still applies: its optional
  DDI-operation error counter is ignored by the source; successful disable
  does not prove every optional DDI write succeeded.

## Remaining execution blockers

1. The caller has resolved USB enumeration/identity and selected SPI RAM
   HostDownload with speed selector 2. The execution owner must use that
   explicitly identified HID connection; this module does not select hardware.
2. Supply saved SPI CPOL/CPHA, slave/IDM/application addresses and T2 flag from
   the intended setup. Use `DeviceClient(..., 6, Interface.SPI,
   idm_option_enable=False)` for the source-default IDM option; SPI entry does
   not use the optional DDI path with that setting. Pass `speed=2` to download.
3. Supply an open exclusive GTBClient with no competing UI/debug readers or
   stale pending reports. Connection management is outside this module.
4. The implementation is source-derived and fake-transport tested, not
   hardware validated. Post-boot checks and the GUI's hardware CRC routine
   remain separate work. Flash/persistent programming remains unsupported.

Run offline tests from `tools/gtb_python`:

```console
python -m unittest discover -s tests -p test_download.py -v
```
