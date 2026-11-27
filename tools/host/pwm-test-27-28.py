#!/usr/bin/env python3
"""Configure hardware PWM after applying pwm-test-27-28.dtbo."""
from pathlib import Path
import time


def configure(address, period):
    chips = [p for p in Path('/sys/class/pwm').glob('pwmchip*')
             if (p / 'device').resolve().name == address]
    if len(chips) != 1:
        raise RuntimeError(f'PWM controller not found: {address}')
    chip = chips[0]
    pwm = chip / 'pwm0'
    if not pwm.exists():
        (chip / 'export').write_text('0')
        for _ in range(100):
            if pwm.exists():
                break
            time.sleep(0.01)
    (pwm / 'enable').write_text('0')
    (pwm / 'duty_cycle').write_text('0')
    (pwm / 'period').write_text(str(period))
    (pwm / 'polarity').write_text('normal')
    (pwm / 'duty_cycle').write_text(str(period // 2))
    (pwm / 'enable').write_text('1')
    print(address, {k: (pwm / k).read_text().strip()
                    for k in ('period', 'duty_cycle', 'polarity', 'enable')})


if __name__ == '__main__':
    configure('fd8b0000.pwm', 20000)
    configure('fd8b0010.pwm', 2000)
