"""Device-side installer. Run as root after staging companion files here."""
import ast
import datetime
import importlib.util
import json
from pathlib import Path
import pprint
import shutil

ROOT = Path('/home/cat/gcv5_service')
STAGE = Path(__file__).resolve().parent
BACKUP = Path('/home/cat/gcv5_backups') / ('gtb-lua-usb-' + datetime.datetime.now().strftime('%Y%m%d-%H%M%S'))
BACKUP.mkdir(parents=True)


def save(relative, data):
    path = ROOT / relative
    if path.exists():
        target = BACKUP / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


binding_path = ROOT / 'core/lua_engine_bindings.py'
binding = binding_path.read_bytes()
newline = b'\r\r\n' if b'\r\r\n' in binding else b'\r\n' if b'\r\n' in binding else b'\n'


def change(old, new):
    global binding
    old = old.encode()
    if old == b'        return lua':
        assert binding.count(old) >= 1
        binding = binding.replace(old, new.encode().replace(b'\n', newline), 1)
        return
    assert binding.count(old) == 1, old
    binding = binding.replace(old, new.encode().replace(b'\n', newline))


change('__slots__ = ("_eng",)', '__slots__ = ("_eng", "_gtb_cleanup")')
change('self._eng = engine', 'self._eng = engine\n        self._gtb_cleanup = None')
change('        return lua', '''        if g.gtb_board is not None:
            from app.GTB.lua_api import install as install_gtb_lua
            facade = install_gtb_lua(
                lua, g, g.gtb_board, self._eng.scripts_dir, py_check_stop,
                lambda: setattr(self._eng, activity_time_name, time.time()))
            self._gtb_cleanup = facade.close
        return lua''')
change('            g._gcv5_user_code = None', '''            g._gcv5_user_code = None
            if self._gtb_cleanup is not None:
                try:
                    self._gtb_cleanup()
                except Exception:
                    logger.exception("GTB Lua USB cleanup failed")
                finally:
                    self._gtb_cleanup = None''')
ast.parse(binding)

routes_path = ROOT / 'app/GTB/routes.py'
routes = routes_path.read_text()
tree = ast.parse(routes)
start = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'start_flow')
lines = routes.splitlines(keepends=True)
lines[start.lineno-1:start.end_lineno] = ['''def start_flow(body):
    from .lua_api import start_web_flow
    start_web_flow(body)
''']
routes = ''.join(lines)
assert routes.count('def dispatch(action, body):') == 1
routes = routes.replace('def dispatch(action, body):', '''def dispatch(action, body):
    from .lua_api import web_access
    with web_access(action):
        return _dispatch(action, body)


def _dispatch(action, body):''')
ast.parse(routes)

spec = importlib.util.spec_from_file_location('gtb_catalog_before', ROOT / 'core/lua_api_catalog.py')
catalog = importlib.util.module_from_spec(spec)
spec.loader.exec_module(catalog)
group = next(g for g in catalog.LUA_API if g['group'] == 'gtb_board')
assert not any('usb_connect' in i['sig'] for i in group['items'])
entries = [
    dict(sig='gtb_board.usb_connect([vid[, pid]])', desc='连接GTB USB HID，与网页共用设备会话；操作前先调用。',
         params='默认VID=0x8888，PID=0xEFEF；选择首个匹配设备。先断开网页连接。',
         returns='成功true；失败抛异常。脚本结束/停止/异常时自动断开。',
         example='gtb_board.usb_connect()'),
    dict(sig='gtb_board.usb_disconnect()', desc='断开本Lua脚本的GTB USB连接，不影响其他会话。',
         params='无', returns='true', example='gtb_board.usb_disconnect()'),
    dict(sig='gtb_board.download_firmware(path[, cfg])', desc='通过GTB向目标芯片下载BIN；不是刷中间板STM32。等待完成并确认CRC一致。',
         params='path相对lua_scripts根目录，例如firmware/GC7272_NS.bin；只允许目录内BIN，1字节..4MiB。cfg={bus="SPI",spi_mode=2,spi_clock="5.0MHz",i2c_speed="100K",no_check=false}；bus指GTB到目标芯片的总线。',
         returns='完成且CRC一致返回true；失败抛异常。',
         example='gtb_board.usb_connect()\ngtb_board.download_firmware("GC7272_NS.bin", {bus="SPI",spi_mode=2,spi_clock="5.0MHz"})\ngtb_board.usb_disconnect()',
         note='拒绝越界路径/软链接。调用会修改目标固件；不自动选择或烧写中间板升级包。'),
    dict(sig='gtb_board.read_register(page_id, offset[, length[, cfg]])', desc='通过USB读取目标芯片寄存器，Page ID/Offset与GTB网页一致。',
         params='page_id:0x10、0x20..0x28、0x3A..0x3C；offset从1开始；length默认1，范围1..4。cfg同download_firmware，默认SPI。',
         returns='Lua字节数组，索引1..length；失败抛异常。',
         example='gtb_board.usb_connect()\nlocal r=gtb_board.read_register(0x10,1,1,{bus="SPI"})\nprint(string.format("0x%02X",r[1]))\ngtb_board.usb_disconnect()'),
    dict(sig='gtb_board.write_register(page_id, offset, data[, cfg])', desc='通过USB写目标芯片寄存器。',
         params='page_id/offset与网页一致；data为整数或0x开头的字符串；cfg同download_firmware。',
         returns='现有写命令流程完成返回true；不包含独立读回验证，失败抛异常。',
         example='gtb_board.usb_connect()\ngtb_board.write_register(0x10,1,0x55,{bus="SPI"})\ngtb_board.usb_disconnect()'),
    dict(sig='gtb_board.read_crc([cfg])', desc='通过USB执行现有FW_CRC流程，读取目标芯片固件CRC。',
         params='cfg同download_firmware；bus=SPI/I2C，默认SPI。',
         returns='8位十六进制字符串，沿用网页字节序；无应答/错误抛异常。',
         example='gtb_board.usb_connect()\nprint("FW CRC:",gtb_board.read_crc({bus="SPI"}))\ngtb_board.usb_disconnect()',
         note='I2C CRC缓冲布局沿用现有网页实现，底层仍有待核实项；未收到有效CRC不会返回成功。'),
]
group['items'].extend(entries)
catalog_before = (ROOT / 'core/lua_api_catalog.py').read_bytes()
catalog_tree = ast.parse(catalog_before)
assignment = next(n for n in catalog_tree.body if isinstance(n, ast.Assign)
                  and any(isinstance(t, ast.Name) and t.id == 'LUA_API' for t in n.targets))
node = next(n for n in assignment.value.elts
            if isinstance(n, ast.Dict) and any(isinstance(v, ast.Constant) and v.value == 'gtb_board'
                                               for v in n.values))
catalog_lines = catalog_before.splitlines(keepends=True)
start = sum(map(len, catalog_lines[:node.lineno-1])) + node.col_offset
end = sum(map(len, catalog_lines[:node.end_lineno-1])) + node.end_col_offset
catalog_newline = b'\r\r\n' if b'\r\r\n' in catalog_before else b'\r\n' if b'\r\n' in catalog_before else b'\n'
group_source = pprint.pformat(group, width=120, sort_dicts=False).encode().replace(b'\n', catalog_newline)
catalog_source = catalog_before[:start] + group_source + catalog_before[end:]
ast.parse(catalog_source)

# Parse all staged Python files before any repository writes.
for name in ('gtb_lua_api.py', 'test_gtb_lua_api.py'):
    ast.parse((STAGE / name).read_bytes())
save('app/GTB/lua_api.py', (STAGE / 'gtb_lua_api.py').read_bytes())
save('app/GTB/test_lua_api.py', (STAGE / 'test_gtb_lua_api.py').read_bytes())
save('docs/gtb_lua_usb.md', (STAGE / 'gtb_lua_docs.md').read_bytes())
save('core/lua_engine_bindings.py', binding)
save('app/GTB/routes.py', routes.encode())
save('core/lua_api_catalog.py', catalog_source)
print('BACKUP:', BACKUP)
print('Added Lua methods:', ', '.join(i['sig'] for i in entries))
