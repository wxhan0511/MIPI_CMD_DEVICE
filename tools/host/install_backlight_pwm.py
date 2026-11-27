"""Install PWM API without replacing unrelated service modifications."""
from pathlib import Path
from datetime import datetime
import shutil
import json

root = Path('/home/cat/gcv5_service')
templates = Path(__file__).parent/'backlight_service'
stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
for rel, start, end in [
    ('hal/hal_power.py', '    def set_backlight_pwm(', '    def get_mcu_id('),
    ('core/dispatchers/power.py', "    @command('power.set_backlight_pwm'", "    @command('power.get_mcu_id'")]:
    p = root/rel
    text = p.read_text()
    if start in text: continue
    template = (templates/rel).read_text(encoding='utf-8')
    anchor = end if end in text else ('    def write_cali_channel(' if rel.startswith('hal/')
                                     else "    @command('power.write_cali_channel'")
    assert anchor in text
    updated = text.replace(anchor, template[template.index(start):template.index(end)]+anchor, 1)
    compile(updated, str(p), 'exec')
    shutil.copy2(p, str(p)+'.before-pwm-'+stamp)
    p.write_text(updated)
entry = {'sig': 'power.set_backlight_pwm(channel, frequency_hz, duty_percent)',
         'desc': '背光PWM：1=PE12/TIM1_CH3N，2=PA3/TIM2_CH4；频率1～1000000Hz，占空比为引脚高电平百分比0～100。',
         'params': 'channel:1/2；frequency_hz:整数Hz；duty_percent:0～100，命令分辨率0.01%。0恒低关闭，100恒高；实际分辨率受定时器限制。',
         'returns': '表：success/status/frequency_hz/duty_percent/output_mode，返回实际定时器配置。需新版A0 31固件。',
         'example': 'local r = power.set_backlight_pwm(1, 10000, 5)\nassert(r.success)\nprint(r.frequency_hz, r.duty_percent)'}
for rel in ('protocol/lua_api.json', 'client/lua_api.json', 'core/lua_api_catalog.py'):
    p = root/rel
    text = p.read_text()
    if entry['sig'] in text: continue
    if p.suffix == '.json':
        data = json.loads(text)
        next(g for g in data['groups'] if g['group']=='power')['items'].append(entry)
        updated = json.dumps(data, ensure_ascii=False, indent=2)+'\n'
    else:
        updated = text+'\nnext(g for g in LUA_API if g["group"] == "power")["items"].append('+repr(entry)+')\n'
        compile(updated, str(p), 'exec')
    shutil.copy2(p, str(p)+'.before-pwm-'+stamp)
    p.write_text(updated)
print('Backlight PWM API installed')
