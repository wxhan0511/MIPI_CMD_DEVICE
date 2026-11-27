"""Install grouped calibration SPI/CDC support on the service device."""
from pathlib import Path
import datetime
import shutil

root = Path('/home/cat/gcv5_service')
stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
hal_method = '''    def write_cali_group(self, group, values):
        """A0 2C group packet float32...; commit only the selected category."""
        groups = {'voltage': (1, 32), 'ma': (2, 16), 'ua': (3, 32)}
        if group not in groups:
            raise ValueError('group must be voltage, ma or ua')
        group_id, count = groups[group]
        if len(values) != count:
            raise ValueError('Expected %d coefficients' % count)
        values = [float(value) for value in values]
        if any(not math.isfinite(value) or abs(value) > 1e12 or
               (index % 2 == 0 and abs(value) < 1e-12)
               for index, value in enumerate(values)):
            raise ValueError('Invalid calibration coefficient')
        with self._hw_lock:
            for packet, start in enumerate(range(0, count, 10)):
                payload = [group_id, packet]
                for value in values[start:start+10]:
                    payload.extend(struct.pack('<f', value))
                status, response = self._spi_exchange64([0xA0, 0x2C], payload,
                                                        read_len=self.FRAME_SIZE)
                if list(response[:2]) != [0xA0, 0x2C]:
                    return StatusCode.FAIL
                if status != StatusCode.OK:
                    return status
                if list(response[3:6]) != [0x43, group_id, packet]:
                    return StatusCode.FAIL
            return StatusCode.OK

'''
dispatch_method = '''    @command("power.write_cali_group", roles=ROLES_USER, lock=None,
             description="Write voltage/ma/ua calibration independently")
    def _power_write_cali_group(self, params, context):
        group = params.get('group')
        values = params.get('values')
        if group not in ('voltage', 'ma', 'ua') or not isinstance(values, list):
            raise CommandError('group and coefficient values required', status=400)
        try:
            status = _require_power(self.hal).write_cali_group(group, values)
        except (ValueError, TypeError, OverflowError) as exc:
            raise CommandError(str(exc), status=400) from exc
        return {'success': status == StatusCode.OK, 'status': int(status), 'group': group}

'''
for relative, marker, method, check in (
    ('hal/hal_power.py', '    def enable_lim(', hal_method, '    def write_cali_group('),
    ('core/dispatchers/power.py', '    @command("power.set_en_sequence"', dispatch_method, '    def _power_write_cali_group(')):
    path = root / relative
    text = path.read_text()
    if check in text:
        print('Already installed:', relative)
        continue
    assert marker in text
    new = text.replace(marker, method + marker, 1)
    compile(new, str(path), 'exec')
    shutil.copy2(path, str(path) + '.before-groups-' + stamp)
    path.write_text(new)
    print('Installed:', relative)
