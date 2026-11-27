"""Device-side installer: lock all eight calibration packets as one transaction."""
from pathlib import Path
import datetime
import shutil

p = Path('/home/cat/gcv5_service/hal/hal_power.py')
text = p.read_text()
start = text.index('    def write_cali_data(self, *args):')
end = text.index('    def enable_lim(', start)
old = text[start:end]
if 'def _write_cali_data_locked' not in text:
    backup = str(p) + '.before-calibration-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    shutil.copy2(p, backup)
    wrapper = '''    def write_cali_data(self, *args):
        """Validate and serialize the complete eight-packet calibration write."""
        if len(args) != 80:
            return StatusCode.FAIL
        values = [float(value) for value in args]
        if any(not math.isfinite(value) or abs(value) > 1e12 or
               (index % 2 == 0 and abs(value) < 1e-12)
               for index, value in enumerate(values)):
            return StatusCode.FAIL
        with self._hw_lock:
            return self._write_cali_data_locked(*values)

'''
    body = old.replace('def write_cali_data(self, *args):', 'def _write_cali_data_locked(self, *args):', 1)
    # Validate each packet's ACK header as well as its status. Never retry a commit.
    body = body.replace('            if status != StatusCode.OK:',
                        '            if list(resp[:2]) != PROTOCOL_HEADERS["WRITE_CALI_DATA"]:\n'
                        '                return StatusCode.FAIL\n'
                        '            if status != StatusCode.OK:')
    new = text[:start] + wrapper + body + text[end:]
    compile(new, str(p), 'exec')
    p.write_text(new)
    print('Backup:', backup)
else:
    print('Calibration transaction lock already installed')
