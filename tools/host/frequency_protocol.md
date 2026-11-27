# TE frequency measurement

Service API: `meter.get_freq(ref_vol, te)` returns
`(status, frequency_hz, duty_percent, duty_status, message)`.
Lua callers reading only the first two results remain supported.
`ref_vol` is the signal high level in **mV**, in `(0, 8190]`; the comparator
threshold is `ref_vol / 2`. `te` is required: `1` selects TE1, `2` selects TE2.

```lua
local status1, hz1 = meter.get_freq(3300, 1)
local status2, hz2 = meter.get_freq(3300, 2)
print(status1, hz1, status2, hz2)
```

`meter.read` / `POST /meter/read` parameters:
```json
{"metric": "freq", "ref_vol": 3300, "te": 2}
```

64-byte SPI request: `[0xA0, 0x1C, float32_le(ref_vol), uint8(te), padding...]`.
Byte 6 is the TE selector. Response byte 2 is status; bytes 3..6 contain a
little-endian float32 frequency in Hz. No pulses during the approximately
one-second measurement returns timeout status and zero data, not success.
The HAL returns timeout status (3) with unavailable values as None (Lua nil)
instead of raising on measurement failure. The Lua meter binding prints the
diagnostic message automatically. Invalid arguments still raise ValueError.
Bytes 7..10 contain float32 duty (%), byte 11 is duty status
(0=valid, 1=out of range, 2=timeout, 3=unstable), byte 12 is version marker 0xD1.
Older firmware without this marker returns service duty status 4, never a
misleading 0% reading.

U15 TE1 is S1 (pin 4), TE2 is S3 (pin 6); S2 (pin 5) is the 408D net.
U32 Q0 / 408A0 remains low; Q1 / 408A1 is low for TE1, high for TE2.
A2 is grounded. Q6 / 408EN4 enables the switch. Selection changes with
the switch disabled.

The schematic requires measuring the selected input before enabling the
frequency path and allowing only 0..5 V. The TE-to-voltage-ADC routing is
not identified in the available source/schematic excerpt, so this hardware
precheck is not implemented. The supplied ref_vol is a requested threshold
parameter, not a measurement of the input and cannot replace this check.

TIM1 counts rising edges from PE11. Frequency uses the actual DWT CPU-cycle
interval and the system clock, with no empirical scale factor. The counter
is stopped before an interrupt-protected count/overflow snapshot. TIM1's
configuration and prior enable state are restored; TIM2 is not modified.
TIM1 PWM is paused during measurement, so phase continuity is not guaranteed.
After gated counting, 10 Hz..20 kHz signals use CH2 rising / CH1 falling
input capture with a free-running counter and overflow timestamps. The
prescaler targets 40000 ticks per period. Discard two cycles, collect 16,
and calculate 100 * sum(high) / sum(period). Overcapture, missing edges,
or periods differing by more than 15% from the gated result invalidate duty.
Capture times out after 2.2 seconds; total measurement can take about 3.2 s.
Higher/lower frequencies retain frequency results with unavailable duty.
Very slow signals may produce no edge in the window; verify supported
frequency range and accuracy on hardware with a known signal generator.

Deploy the updated service and firmware together. Older clients without a
TE selector are rejected by the updated firmware. Source changes alone do
not flash the MCU or reload a running service.
