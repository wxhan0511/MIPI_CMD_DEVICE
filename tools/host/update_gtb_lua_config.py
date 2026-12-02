"""Apply the GTB Lua configuration extension on the device, with backups."""
import ast
import datetime
import importlib.util
from pathlib import Path
import pprint
import shutil

root = Path('/home/cat/gcv5_service')
stage = Path(__file__).resolve().parent
backup = Path('/home/cat/gcv5_backups') / ('gtb-lua-config-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
backup.mkdir(parents=True)

path = root / 'core/lua_api_catalog.py'
source = path.read_bytes()
spec = importlib.util.spec_from_file_location('catalog', path)
catalog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(catalog)
group = next(g for g in catalog.LUA_API if g['group'] == 'gtb_board')
original = group['items']
tail_names = ('read_version', 'a_rst_b_clk2', 'clk1')
tail = [next(i for i in original if i['sig'].startswith('gtb_board.' + n + '(')) for n in tail_names]
items = [i for i in original if i not in tail and not i['sig'].startswith(('gtb_board.configure_spi(', 'gtb_board.configure_i2c('))]
note = '配置只保存在当前Lua脚本，下一次下载/寄存器/CRC操作时才通过USB应用，不会立即发送配置包；可在usb_connect之前调用。单次cfg字段覆盖默认值，不改变已保存配置。'
entries = [
    dict(sig='gtb_board.configure_spi([mode[, clock]])', desc='选择SPI总线并设置当前脚本后续操作的默认SPI配置。',
         params='mode默认2，范围0..3（CPOL/CPHA：0=0/0，1=0/1，2=1/0，3=1/1）；clock默认"5.0MHz"，范围"0.1MHz".."25.6MHz"，步进0.1MHz，必须包含一位小数和MHz后缀。',
         returns='成功true，参数无效抛异常且不改变原配置。', note=note,
         example='gtb_board.configure_spi(2,"5.0MHz")\ngtb_board.usb_connect()\nprint(gtb_board.read_crc())\ngtb_board.usb_disconnect()'),
    dict(sig='gtb_board.configure_i2c([speed])', desc='选择I2C总线并设置当前脚本后续操作的默认I2C速率。',
         params='speed默认"100K"；仅支持"100K"（100kHz）和"400K"（400kHz）两档，不支持中间速率或1MHz。',
         returns='成功true，参数无效抛异常且不改变原配置。', note=note,
         example='gtb_board.configure_i2c("400K")\ngtb_board.usb_connect()\nlocal r=gtb_board.read_register(0x10,1,1)\nprint(r[1])\ngtb_board.usb_disconnect()'),
]
items[2:2] = entries
for item in items:
    if any(item['sig'].startswith('gtb_board.' + n + '(') for n in ('download_firmware', 'read_register', 'write_register', 'read_crc')):
        item['params'] += ' 未指定cfg字段时使用configure_spi/configure_i2c保存的配置；初始SPI mode2、5.0MHz，I2C 100K。SPI范围0.1..25.6MHz（步进0.1MHz）；I2C仅100K/400K。'
group['items'] = items + tail
tree = ast.parse(source)
assignment = next(n for n in tree.body if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'LUA_API' for t in n.targets))
node = next(n for n in assignment.value.elts if isinstance(n, ast.Dict) and any(isinstance(v, ast.Constant) and v.value == 'gtb_board' for v in n.values))
lines = source.splitlines(keepends=True)
start = sum(map(len, lines[:node.lineno-1])) + node.col_offset
end = sum(map(len, lines[:node.end_lineno-1])) + node.end_col_offset
updated = source[:start] + pprint.pformat(group, width=120, sort_dicts=False).encode() + source[end:]
ast.parse(updated)

docpath = root / 'docs/gtb_lua_usb.md'
doc = docpath.read_text() + '''

## 脚本级 SPI / I2C 配置

`gtb_board.configure_spi([mode[, clock]])`：选择SPI，mode为0..3，默认2；clock默认"5.0MHz"。
SPI速率范围 **0.1–25.6 MHz，步进0.1 MHz**，字符串格式如"0.1MHz"、"5.0MHz"、"25.6MHz"。
mode对应CPOL/CPHA：0=0/0、1=0/1、2=1/0、3=1/1。

`gtb_board.configure_i2c([speed])`：选择I2C，默认"100K"。
I2C仅支持 **100 kHz / 400 kHz** 两档（"100K"/"400K"），不是连续范围，不支持1MHz。

两条指令返回true，参数无效抛异常并保留原配置。配置仅属于当前脚本，可在USB连接前调用；
指令本身不发USB包，配置在下一次下载、寄存器或CRC流程中应用。
单次操作传入cfg可覆盖相应字段，但不会修改保存的默认配置。
这些配置针对GTB到目标芯片的总线，不改变鲁班猫到中间板的SPI接口。

```lua
gtb_board.configure_spi(2, "5.0MHz")
gtb_board.usb_connect()
print(gtb_board.read_crc()) -- 使用上面的SPI配置
gtb_board.configure_i2c("400K")
local values = gtb_board.read_register(0x10, 1, 1) -- 改用I2C 400kHz
print(values[1])
gtb_board.usb_disconnect()
```
'''
changes = {'app/GTB/lua_api.py': (stage/'gtb_lua_api.py').read_bytes(),
           'app/GTB/test_lua_api.py': (stage/'test_gtb_lua_api.py').read_bytes(),
           'core/lua_api_catalog.py': updated, 'docs/gtb_lua_usb.md': doc.encode()}
for rel, data in changes.items():
    if rel.endswith('.py'):
        ast.parse(data)
for rel, data in changes.items():
    dest = root / rel
    old = backup / rel
    old.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(dest, old)
    dest.write_bytes(data)
print('Backup:', backup)
print('Order:', [i['sig'] for i in group['items']])
