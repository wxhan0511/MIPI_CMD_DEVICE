# Versions and checksums (CRC revision)

The update page queries **both** interface boards, without a target selector.
It shows Power Board, Interface Board 1, Interface Board 2 and Linux Service.
Board rows show version + CRC32; Linux shows version + SHA-256.
The same four rows are sent to the power-board third page; successful publication
of the Linux row requests switching to page 3. Each board failure is reported
independently, with unavailable values replacing stale screen data.

## Power board

The original 16-byte version/CRC metadata stays at `0x0808FFF0`.
No embedded SHA-256 field is used. The existing boot CRC32 covers App offsets
`[0, 0x7FFF0)` (excluding metadata) and is stored at offset `0x7FFF8`.
The build finalizer writes it automatically.

`A0 11` preserves the four version bytes at response 3..6, adds `CRC1` at
7..10 and CRC32 little-endian at 11..14.

`A0 35` screen publication: byte 2 slot (0 power, 1 interface 1, 2 interface 2,
3 Linux), byte 3 valid, bytes 4..23 ASCII version, bytes 24..55 checksum.
For boards use 4-byte little-endian CRC followed by 28 zeros. Linux uses 32-byte SHA.
The Linux slot requests the third page. Screen data is RAM-only.

## Interface boards

Reserve the final 64 bytes of the 512-KiB App slot at `0x0809FFC0`:
`GCI1`, four version bytes, reserved bytes; CRC32 is at metadata + 32.
CRC covers offsets `[0, 0x7FFC0)` (App data excluding metadata).
CMake finalizes it automatically; `package_cubeide.py` verifies it before release.
The bootloader's separate whole-image transfer CRC remains unchanged and can
differ from this App data CRC.

Existing `HL_VERSION=6` is unchanged. `HL_IDENTITY=7` returns 12 bytes:
`CRC1`, four version bytes, CRC32 little-endian.

Both builds emit `.identity.json` documenting version, CRC32, coverage and offset.
Flash finalized BIN/HEX outputs, not raw ELF images.

## Linux

`GET /update/local-identity` uses OTA `source_files`, sorts relative paths,
computes each file SHA-256, encodes `[path, digest]` entries as compact UTF-8 JSON
(`ensure_ascii=False`, separators `,` and `:`), then SHA-256 of those bytes.
It creates no ZIP and excludes Git, caches, uploads, and other OTA exclusions.
It identifies source files currently on disk, including selected Lua source,
not already-loaded Python modules. Restart after deployment to align them.

`POST /update/firmware-identity` needs no target argument. It uses shared SPI
locking and queries both interfaces independently. Old firmware without CRC
support displays unavailable rather than guessing values.

Remote files: `172.30.92.92:/home/cat/gcv5_service`.
Local editable mirror: `tools/host/version_service`.
Changes deployed without restarting the service; hardware firmware is not flashed.
