"""Complete public power Lua API documentation in all three catalogs."""
import ast
import json
import pprint
from pathlib import Path

root = Path(__file__).parent / 'backlight_service'
p = root/'core/lua_api_catalog.py'
scope = {}
exec(p.read_text(encoding='utf-8'), scope)
groups = scope['LUA_API']
power = next(g for g in groups if g['group'] == 'power')['items']
backlight = next(g for g in groups if g['group'] == '背光控制')['items']
def item(sig, desc, params, example, note=''):
    return dict(sig=sig, desc=desc, params=params, returns='状态码：0成功，非0失败；非法参数可能抛出异常。', example=example, note=note)

new = [
    item('power.zero_current()', '八路当前挡位临时校零。', '无参数；在空载条件下调用。', 'assert(power.zero_current() == 0)', '每路4次取平均，k不变、b修正。mA三段统一平移，µA仅当前电压段；只在RAM生效，电源板重启恢复。需支持A0 2E的固件。'),
    item('power.set_levelshift_voltage(value)', '设置电平转换电压。', 'value: mV，映射DAC通道16。', 'assert(power.set_levelshift_voltage(1800) == 0)'),
    item('power.enable_lim(en)', '开启或关闭八路电源的限流功能。', 'en: 1开启，0关闭。', 'assert(power.enable_lim(1) == 0)'),
    item('power.read_ad_data(idx, data_type, gear)', '读取未校准ADC数据。', 'idx: 电压0..14、电流0..10，前8项为电源；data_type: 0电压、1电流；gear: 0=µA、1=mA。', 'local status, raw = power.read_ad_data(0, 1, 1)\nassert(status == 0)\nprint(raw)', '返回两个值status、raw（ADC V）；当前固件不使用gear参数切挡，需先用select_lim_gear设置。未使能电源返回0。'),
    item('power.read_da_data(idx)', '读取DAC设置码。', 'idx: DAC逻辑索引0..19，0..7为八路电源。', 'local status, code = power.read_da_data(0)\nassert(status == 0)\nprint(code)', '返回两个值status、code；code为DAC码，不是mV。'),
    item('power.write_cali_group(group, values)', '分组写入校准参数并保存。', 'group: voltage(32)、ma(16)、ua(32)、ma2(40)、ma3(64)；括号为values数组长度。', "-- values须为实际测量计算的64个三段参数\nassert(power.write_cali_group('ma3', values) == 0)", '通道顺序VCC、IOVCC、VSP、VSN、AVDD、VDD、ELVDD、ELVSS。ma3每路：tiny_k,b,low_k,b,high_k,b,threshold1,threshold2；电流系数输出A，阈值为ADC V。ma2每路low_k,b,high_k,b,threshold。voltage为16个DAC k/b加16个ADC电压k/b；ua为低压16个、高压16个k/b。ma为旧单段。写ma/ma2会切换到相应格式。'),
    item('power.write_cali_data(...)', '旧格式全量写入校准参数。', '80个位置参数，或用table.unpack(values)展开80项数组。', '-- values须为实测校准参数\nassert(power.write_cali_data(table.unpack(values)) == 0)', '依次为DAC16、ADC电压16、mA16、µA低压16、µA高压16；k/b交替。会将mA切回单段并写Flash。'),
]
new[-3]['returns'] = '两个值：status, code（DAC码）。'
new[-4]['returns'] = '两个值：status, raw（ADC V）。'
known = {v['sig'].split('(')[0] for g in groups for v in g['items']}
updates = {v['sig'].split('(')[0]: v for v in new}
power[:] = [updates.get(v['sig'].split('(')[0], v) for v in power]
power.extend(v for v in new if v['sig'].split('(')[0] not in known)
if 'power.set_backlight_cur' not in known:
    backlight.append(item('power.set_backlight_cur(current_limit)', '旧版第一路背光设置接口。', 'current_limit: 0..80，原PWM控制刻度，非标定mA。', 'assert(power.set_backlight_cur(10) == 0)', '只控制第一路；新固件0关闭，小数由MCU截断。两路控制使用power.set_backlight。'))
for v in power:
    name = v['sig'].split('(')[0]
    if name == 'power.get_current':
        v['params'] = 'num: 八路索引0..7或名字；额外电流采样索引8..10。'
        v['note'] = '新固件按实际EN状态：未使能电源返回成功及0，已使能正常采样。失败时数值可能为缓存，须检查status。'
    if name == 'power.set_current_limit':
        v['params'] = 'num: 八路索引0..7或名字；ma: 有限非负数，单位mA。'
        v['note'] = 'µA挡位下参数仍以mA表示。'
tree = ast.parse((root/'hal/hal_power.py').read_text(encoding='utf-8'))
methods = {n.name for c in tree.body if isinstance(c, ast.ClassDef) for n in c.body if isinstance(n, ast.FunctionDef) and not n.name.startswith('_')}
documented = {v['sig'].split('(')[0].removeprefix('power.') for g in groups for v in g['items'] if v['sig'].startswith('power.')}
assert methods <= documented, methods-documented
p.write_text('"""Lua API command catalog."""\nLUA_API = '+pprint.pformat(groups, width=120, sort_dicts=False)+'\n', encoding='utf-8')
for rel in ('protocol/lua_api.json', 'client/lua_api.json'):
    p = root/rel
    data = json.loads(p.read_text(encoding='utf-8'))
    replacements = {g['group']: g for g in groups if g['group'] in ('power', '背光控制')}
    data['groups'] = [replacements.get(g['group'], g) for g in data['groups']]
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
print('PASS: documented all', len(methods), 'public power methods plus inherited set_debug')
