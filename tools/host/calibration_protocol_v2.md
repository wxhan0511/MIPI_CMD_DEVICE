# Eight-rail calibration contract (2026-11-09)

2026-11-10: current Python mA calibration uses the three-segment extension;
see [ma3_protocol.md](ma3_protocol.md). The 80-float layout below remains the
legacy single-segment contract. Legacy full/mA writes disable the ma2 extension.

Use the updated `main_v2.py` and MCU firmware together. Earlier host versions
fit current in mA; this version fits current in A and positive magnitude for
all rails. Do not write old reports into this firmware, or new reports into
the earlier firmware. This change does not automatically migrate saved data.

80 little-endian floats, k/b pairs, rail order:
VCC, IOVCC, VSP, VSN, AVDD, VDD, ELVDD, ELVSS.

| Indices | Meaning | Fit |
|---|---|---|
|0..15|DAC voltage|signed output mV = k * DAC value + b|
|16..31|ADC voltage|signed output mV = k * (raw ADC V * 1000) + b|
|32..47|ADC current mA gear|positive current A = k * raw ADC V + b|
|48..63|ADC current uA gear, abs(set voltage) <= 2250mV|same A fit|
|64..79|ADC current uA gear, abs(set voltage) > 2250mV|same A fit|

The last 16 floats are NOT independent current-source calibration.
MCU multiplies voltage gain by 1000 at storage, and current output by 1000
at sampling. There is no rail-specific sign inversion on current writes.

## Independent categories

PC entry points in `D:/pyproject/cali_board`:
- `calibrate_voltage.py`: voltage, 2 rounds, 32 coefficients.
- `calibrate_ma.py`: mA3, 6 rounds at 5V magnitude, 48 coefficients + 16 thresholds.
- `calibrate_ua.py`: uA low/high voltage segments, 4 rounds, 32 coefficients.
- `main_v2.py`: all 12 rounds / 128 values via three group writes, or `--mode voltage|ma|ua`.
All accept `--write`, serial-port arguments and token/environment configuration.
Without `--write`, they only measure and save the report.

CDC command `power.write_cali_group` takes `group` (`voltage`, `ma`, `ua`)
and `values` (32, 16, 32 floats respectively). No old coefficients are required.
SPI command A0 2C: byte2=group (1/2/3), byte3=packet index, byte4 onward
up to 10 float32 values, zero-pad the frame to 64 bytes. Packet counts are
4/2/4; unused floats in the final packet are ignored. The selected group maps
to offsets 0/32/48 of the 80-value layout. Other groups remain unchanged.
ACK bytes: A0 2C status 43 group packet; the 43 signature rejects old firmware
that merely echoes an unknown command. Commit happens only on the last valid
packet, with Flash result and RAM rollback handled like the full write.

SPI: A0 24 packet_index [10 float32] zero-padding to 64 bytes.
Packets must be 0..7 in order, <=5 seconds apart; packet 0 starts a new batch.
Invalid finite/range/gain checks abort the batch. Packet 7 commits only a
complete batch. Flash write/readback failure returns failed and restores RAM.
Flash failure can still leave the primary Flash copy damaged; the previous
backup remains available through the existing recovery mechanism.
There is no transaction ID in this legacy wire format: all clients must use
the shared HAL owner and the host's complete-batch lock.

MCU build: `cmake --build build --parallel 4`.
Case regression: `python -X utf8 tools/host/test_calibration_write.py`.
Python math tests: in cali_board run `python -m unittest test_calibration_v2.py`.
The firmware is built but not flashed; real instruments and persistence across
power cycles still require hardware validation.
