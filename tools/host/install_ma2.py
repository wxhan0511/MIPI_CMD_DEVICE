"""Upgrade existing grouped calibration API with ma2 (group=4, 40 floats)."""
from pathlib import Path
import datetime
import shutil

root = Path('/home/cat/gcv5_service')
for relative in ['hal/hal_power.py', 'core/dispatchers/power.py']:
    path = root / relative
    text = path.read_text()
    if "'ma2'" in text:
        if relative.startswith('hal/'):
            grouped = text.split('    def write_cali_group(', 1)[1]
            if "group == 'ma2' and index % 5" in grouped:
                print('Already installed:', relative)
                continue
            # Restore the original backup before applying the method-scoped edit.
            backups = sorted(path.parent.glob(path.name+'.before-ma2-*'))
            if not backups:
                raise RuntimeError('Missing pre-ma2 backup')
            text = backups[0].read_text()
        else:
            print('Already installed:', relative)
            continue
    if relative.startswith('hal/'):
        old = "'ua': (3, 32)}"
        assert old in text
        updated = text.replace(old, "'ua': (3, 32), 'ma2': (4, 40)}", 1)
        old = '(index % 2 == 0 and abs(value) < 1e-12)'
        assert old in updated
        before, method = updated.split('    def write_cali_group(', 1)
        method = method.replace(old, "((group == 'ma2' and index % 5 in (0, 2) and value <= 1e-12) or\n                (group != 'ma2' and index % 2 == 0 and abs(value) < 1e-12))", 1)
        updated = before + '    def write_cali_group(' + method
    else:
        old = "group not in ('voltage', 'ma', 'ua')"
        assert old in text
        updated = text.replace(old, "group not in ('voltage', 'ma', 'ua', 'ma2')", 1)
    compile(updated, str(path), 'exec')
    shutil.copy2(path, str(path)+'.before-ma2-'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S'))
    path.write_text(updated)
    print('Updated:', relative)
