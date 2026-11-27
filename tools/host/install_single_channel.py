"""Install only single-channel additions, preserving other service edits."""
from pathlib import Path
from datetime import datetime
import shutil
import json

source = Path(__file__).parent/'backlight_service'
root = Path('/home/cat/gcv5_service')
for relative, start, end in [
    ('hal/hal_power.py', '    def write_cali_channel(', '    def write_cali_group('),
    ('core/dispatchers/power.py', "    @command('power.write_cali_channel'", "    @command('power.zero_current'")]:
    p = root/relative
    text = p.read_text()
    if start in text:
        print('Already installed',relative)
        continue
    template = (source/relative).read_text(encoding='utf-8')
    addition = template[template.index(start):template.index(end)]
    assert end in text
    updated = text.replace(end, addition+end, 1)
    compile(updated,str(p),'exec')
    shutil.copy2(p,str(p)+'.before-single-'+datetime.now().strftime('%Y%m%d_%H%M%S'))
    p.write_text(updated)
    print('Updated',relative)

entry = {'sig': 'power.write_cali_channel(group, channel, values)',
         'desc': '单路校准写入，其他通道系数保留。',
         'params': 'group: voltage/ua/ma3；channel: 0..7；values: voltage为DAC k,b和ADC电压k,b；ua为低压k,b和高压k,b；ma3为三段k,b及两个ADC阈值，共8项。',
         'returns': '状态码，0成功。需支持A0 2F的电源板固件。',
         'example': "-- values为当前通道实际测量计算出的参数\nassert(power.write_cali_channel('ua', 4, values) == 0)"}
for rel in ('protocol/lua_api.json', 'client/lua_api.json', 'core/lua_api_catalog.py'):
    p = root/rel
    text = p.read_text()
    if entry['sig'] in text:
        continue
    if p.suffix == '.json':
        data = json.loads(text)
        next(g for g in data['groups'] if g['group']=='power')['items'].append(entry)
        updated = json.dumps(data,ensure_ascii=False,indent=2)+'\n'
    else:
        updated = text + '\nnext(g for g in LUA_API if g["group"] == "power")["items"].append(' + repr(entry) + ')\n'
        compile(updated,str(p),'exec')
    shutil.copy2(p,str(p)+'.before-single-'+datetime.now().strftime('%Y%m%d_%H%M%S'))
    p.write_text(updated)
