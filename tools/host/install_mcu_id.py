"""Add identity read API to the installed service, preserving local edits."""
from pathlib import Path
from datetime import datetime
import json
import shutil

root = Path('/home/cat/gcv5_service')
templates = Path(__file__).parent/'backlight_service'
stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
for rel, start, end in [
    ('hal/hal_power.py', '    def get_mcu_id(', '    def write_cali_channel('),
    ('core/dispatchers/power.py', "    @command('power.get_mcu_id'", "    @command('power.write_cali_channel'")]:
    p = root/rel
    text = p.read_text()
    if start in text:
        continue
    template = (templates/rel).read_text(encoding='utf-8')
    addition = template[template.index(start):template.index(end)]
    assert end in text, rel
    updated = text.replace(end, addition+end, 1)
    compile(updated, str(p), 'exec')
    shutil.copy2(p, str(p)+'.before-mcu-id-'+stamp)
    p.write_text(updated)

entry = {'sig': 'power.get_mcu_id()', 'desc': '读取STM32唯一ID和芯片ID寄存器。',
         'params': '无参数。需要支持A0 30的新固件。',
         'returns': '表：success/status/uid/uid_words/idcode/device_id/revision_id；uid按UID寄存器低地址到高地址的三个32位字拼接。',
         'example': 'local id = power.get_mcu_id()\nassert(id.success)\nprint(id.uid)'}
for rel in ('protocol/lua_api.json', 'client/lua_api.json', 'core/lua_api_catalog.py'):
    p = root/rel
    text = p.read_text()
    if entry['sig'] in text:
        continue
    if p.suffix == '.json':
        data = json.loads(text)
        next(g for g in data['groups'] if g['group']=='power')['items'].append(entry)
        updated = json.dumps(data, ensure_ascii=False, indent=2)+'\n'
    else:
        updated = text+'\nnext(g for g in LUA_API if g["group"] == "power")["items"].append('+repr(entry)+')\n'
        compile(updated, str(p), 'exec')
    shutil.copy2(p, str(p)+'.before-mcu-id-'+stamp)
    p.write_text(updated)
print('MCU identity API installed')
