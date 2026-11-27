"""Update the three Lua command catalogs with a dedicated backlight section."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])
group = {'group': '背光控制', 'items': [
    {'sig': 'power.set_backlight(channel, level)', 'desc': '设置并开启指定背光；level=0关闭。上电默认两路关闭。',
     'params': 'channel: 1=LED/PE12，2=BIASI/PA3；level: 整数0..80，沿用PWM控制刻度，非标定mA或百分比。',
     'returns': '状态码：0成功，非0失败。需要支持A0 2D的新电源板固件。',
     'example': "assert(power.set_backlight(1, 10) == 0)\nassert(power.set_backlight(2, 10) == 0)",
     'note': '第一路与TIM1测频功能共用定时器；背光控制会切换TIM1用途。'},
    {'sig': 'power.backlight_off(channel)', 'desc': '关闭指定一路背光。',
     'params': 'channel: 1或2', 'returns': '状态码：0成功，非0失败。',
     'example': 'assert(power.backlight_off(1) == 0)\nassert(power.backlight_off(2) == 0)'}]}
p = root/'core/lua_api_catalog.py'
text = p.read_text(encoding='utf-8')
text += '\n# Two power-board backlight outputs\nLUA_API = [g for g in LUA_API if g["group"] != "背光控制"]\nLUA_API.append(' + repr(group) + ')\n'
p.write_text(text, encoding='utf-8')
for rel in ('protocol/lua_api.json', 'client/lua_api.json'):
    p = root/rel
    data = json.loads(p.read_text(encoding='utf-8'))
    data['groups'] = [g for g in data['groups'] if g['group'] != '背光控制'] + [group]
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
