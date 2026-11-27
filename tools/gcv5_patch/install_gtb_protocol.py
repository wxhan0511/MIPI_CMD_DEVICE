"""Run on device after staging hal_gtb.py and gtb_dispatcher.py in /tmp."""
import datetime
import json
import re
from pathlib import Path
import shutil

root = Path('/home/cat/gcv5_service')
backup = Path('/home/cat/gcv5_backups') / ('gtb-protocol-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
backup.mkdir()
for name in ('hal/hal_gtb.py', 'core/dispatcher.py', 'core/lua_api_catalog.py'):
    shutil.copy2(root / name, backup / Path(name).name)
p = root / 'core/dispatcher.py'
text = p.read_text()
if 'from core.dispatchers.gtb import GtbCommandsMixin' not in text:
    text = text.replace('class CommandDispatcher(\n',
                        'class CommandDispatcher(\n    GtbCommandsMixin,\n')
    text = text.replace('from core.dispatchers.protocol import ProtocolCommandsMixin',
                        'from core.dispatchers.protocol import ProtocolCommandsMixin\nfrom core.dispatchers.gtb import GtbCommandsMixin')
p.write_text(text)
p = root / 'core/lua_api_catalog.py'
text = p.read_text()
match = re.search(r'    \{\s*"group": "gtb_board",', text)
if match is None:
    raise ValueError('gtb_board catalog group not found')
start = match.start()
end = text.index('    {\n        "group": "rpc ', start)
items = []
for method, cmd, desc, returns in (
    ('read_version', 'F1', '查询 GTB 固件版本', '版本字符串 a.b.c.d，取应答第4～7字节 rx[3:7]'),
    ('a_rst_b_clk2', 'F2', 'target=1复位；target=2执行一次CLK2', '成功返回0；失败抛出异常'),
    ('clk1', 'F3', '执行一次 CLK1', '成功返回0；失败抛出异常')):
    signature = '()' if method == 'clk1' else '(target)'
    example_args = '()' if method == 'clk1' else '(1)'
    items.append(dict(sig='gtb_board.' + method + signature, desc=desc,
        params=('无参数，固定向STM32 2发送；每阶段等待超时固定为1秒。' if method == 'clk1'
                else 'target: 1或2；每阶段等待超时固定为1秒。'), returns=returns,
        example='print(gtb_board.' + method + example_args + ')'))
group = {'group': 'gtb_board', 'items': items}
p.write_text(text[:start] + '    ' + json.dumps(group, ensure_ascii=False, indent=4) + ',\n' + text[end:])
shutil.copyfile('/tmp/hal_gtb.py', root / 'hal/hal_gtb.py')
shutil.copyfile('/tmp/gtb_dispatcher.py', root / 'core/dispatchers/gtb.py')
print('Backup:', backup)
