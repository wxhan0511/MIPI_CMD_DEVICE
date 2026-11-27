# mA three-segment calibration

Extends ma2 with a new 5/15mA segment at 5V magnitude; original low/high points remain.
CDC group `ma3`, SPI A0 2C group5, 64 floats in seven packets (10*6+4).
ACK: A0 2C status 43 05 packet. No writes to hardware on unsupported firmware success echoes.

Each rail (VCC,IOVCC,VSP,VSN,AVDD,VDD,ELVDD,ELVSS):
`tiny_gain,tiny_offset,low_gain,low_offset,high_gain,high_offset,threshold1,threshold2`.
Fits map raw ADC V to A; sampling output remains mA. Gains positive, finite values,
threshold1<threshold2. Gain checks use absolute float index across packet boundaries.
raw<=threshold1 uses tiny; raw<=threshold2 uses low; otherwise high. uA unchanged.
threshold1 is measured ADC at 15mA target; threshold2 is the midpoint between low
maximum ADC and high minimum ADC. Original 5mA low anchor intentionally overlaps tiny fit.

Same dual extension slots as ma2, magic 0x4D413303, CRC over 256 bytes.
Old ma2 magic/160-byte CRC still loads, so updating firmware preserves existing two-segment calibration.
Inactive-slot write/readback then base metadata commit; existing base sector still not power-loss atomic.
Legacy writes disable extension, group4 switches to ma2, group5 switches to ma3.
Install `install_ma3.py` after existing ma2 support. Python ma mode: six rounds/48 samples/64 values;
all mode: twelve rounds/96 samples/128 values, three independent commits ma3/voltage/ua.
Startup prints `[CALI] ma3` values for comparison with Python output.
