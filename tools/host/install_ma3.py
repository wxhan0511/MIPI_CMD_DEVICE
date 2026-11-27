"""Add ma3 to an existing ma2-capable service without changing other methods."""
from pathlib import Path
import shutil
from datetime import datetime

root = Path('/home/cat/gcv5_service')
for relative in ('hal/hal_power.py', 'core/dispatchers/power.py'):
    path = root/relative
    text = path.read_text()
    if "'ma3'" in text:
        print('Already installed:', relative)
        continue
    if relative.startswith('hal/'):
        before, method = text.split('    def write_cali_group(', 1)
        assert "'ma2': (4, 40)" in method
        method = method.replace("'ma2': (4, 40)", "'ma2': (4, 40), 'ma3': (5, 64)", 1)
        old = "(group != 'ma2' and index % 2 == 0 and abs(value) < 1e-12)"
        assert old in method
        method = method.replace(old, "(group == 'ma3' and index % 8 in (0, 2, 4) and value <= 1e-12) or\n                (group not in ('ma2', 'ma3') and index % 2 == 0 and abs(value) < 1e-12)", 1)
        marker = '        with self._hw_lock:'
        assert marker in method
        method = method.replace(marker, "        if group == 'ma3' and any(values[i+6] >= values[i+7] for i in range(0, 64, 8)):\n            raise ValueError('ma3 thresholds must be increasing')\n"+marker, 1)
        updated = before+'    def write_cali_group('+method
    else:
        old = "group not in ('voltage', 'ma', 'ua', 'ma2')"
        assert old in text
        updated = text.replace(old, "group not in ('voltage', 'ma', 'ua', 'ma2', 'ma3')", 1)
    compile(updated, str(path), 'exec')
    shutil.copy2(path, str(path)+'.before-ma3-'+datetime.now().strftime('%Y%m%d_%H%M%S'))
    path.write_text(updated)
    print('Updated:', relative)
