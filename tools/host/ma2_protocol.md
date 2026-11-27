# mA two-segment calibration

Superseded for current Python calibration by [ma3_protocol.md](ma3_protocol.md).
This group4 format remains supported for existing saved parameters and older clients.

CDC: `power.write_cali_group`, `group="ma2"`, `values` = 40 float32-compatible numbers.
SPI: A0 2C, byte2=4, byte3=packet 0..3, byte4..43=10 little-endian floats.
ACK: A0 2C status 43 04 packet. All four packets are required, ordered, within 5s between packets.
Commit only on packet3; reject nonfinite values, excessive values and nonpositive gains.

Rail order: VCC, IOVCC, VSP, VSN, AVDD, VDD, ELVDD, ELVSS.
Each rail: low_gain, low_offset, high_gain, high_offset, threshold_ADC_V.
Gains/offsets produce positive current magnitude in A from raw ADC V.
In mA gear, raw <= threshold selects low, otherwise high; sampling then converts A to mA.
uA gear continues to use existing voltage-segment coefficients.

Existing calibration struct and its CRC position are unchanged. Extension slots at external
Flash 0x302000 and 0x303000 alternate. Base reserved[0]=0x4D413202, reserved[1]=extension CRC,
reserved[2]=active slot. Write/verify inactive extension before committing base metadata through
existing calibration_save (readback verification and backup). Startup validates extension CRC;
missing/invalid extension falls back to legacy mA values with a log for invalid metadata/data.
Legacy mA/group2 or full writes clear activation; voltage/uA writes preserve activation.
Rollback on reported base-save failure restores RAM metadata; the alternate old slot remains intact.
This does not make the existing base Flash sector update power-loss atomic.

Install existing group support first, then run `install_ma2.py` on the service device.
New Python full calibration measures all ten rounds before committing ma2/voltage/ua separately.
Partial group success is recorded in JSON `written_groups`; full calibration is not one transaction.
Do not flash old firmware after installing ma2 unless reverting to legacy calibration deliberately.
