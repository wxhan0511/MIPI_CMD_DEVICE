"""Synchronous Lua facade for the existing GTB USB host (not MCU flashing)."""
from contextlib import contextmanager
from pathlib import Path
import time

from .web_host import HOST, DEFAULT_PID, DEFAULT_VID, parse_int, threading

# Native lock: all HID calls and Host locks run in native threads, not greenlets.
_gate = threading.RLock()
_owner = None
_web_pending = False


@contextmanager
def web_access(action=None):
    """Serialize website mutations with Lua and reject stealing a Lua session."""
    if not _gate.acquire(blocking=False):
        raise RuntimeError('GTB正在执行Lua或网页操作，请稍后重试')
    try:
        if _owner is not None:
            raise RuntimeError('GTB USB已由Lua占用，请先调用gtb_board.usb_disconnect()')
        if _web_pending and action not in ('stop', 'touch-stop'):
            raise RuntimeError('GTB网页流程正在执行，请稍后重试')
        yield
    finally:
        _gate.release()


def start_web_flow(body):
    """Reserve before spawning, so Lua cannot race a queued web download."""
    global _web_pending
    if _web_pending:
        raise RuntimeError('GTB网页流程正在执行')
    _web_pending = True
    def run():
        global _web_pending
        try:
            HOST.run(body)
        finally:
            with _gate:
                _web_pending = False
    try:
        threading.Thread(target=run, daemon=True).start()
    except BaseException:
        _web_pending = False
        raise


class LuaGtbBoard:
    def __init__(self, board, root, check_stop, activity=None, host=None):
        self._board = board
        self._root = Path(root).resolve()
        self._check_stop = check_stop
        self._activity = activity or (lambda: None)
        self._host = host or HOST
        self._defaults = self._options(None)

    def __getattr__(self, name):
        # Existing STM32 1/2 SPI methods retain their original locking/proxy.
        return getattr(self._board, name)

    def _invoke(self, function):
        self._check_stop()
        result, done = [], threading.Event()

        def work():
            try:
                result.append((True, function()))
            except BaseException as exc:
                result.append((False, exc))
            finally:
                done.set()

        threading.Thread(target=work, name='gtb-lua-usb', daemon=True).start()
        cancelled = None
        def observe_stop():
            nonlocal cancelled
            if cancelled is None:
                try:
                    self._check_stop()
                except BaseException as exc:
                    cancelled = exc
                    self._host.stop_event.set()
        while not done.is_set():
            self._activity()
            # Never abandon an in-flight HID operation or start another.
            observe_stop()
            time.sleep(.02)  # eventlet sleep in legacy, native sleep in process
        if cancelled is not None:
            raise cancelled
        ok, value = result[0]
        if not ok:
            raise value
        self._check_stop()
        return value

    @contextmanager
    def _access(self, connected=True):
        global _owner
        if not _gate.acquire(blocking=False):
            raise RuntimeError('GTB正在执行其他操作，请稍后重试')
        try:
            if _web_pending:
                raise RuntimeError('GTB网页流程正在执行，请稍后重试')
            if connected and (_owner is not self or not self._host.connected):
                raise RuntimeError('请先调用gtb_board.usb_connect()')
            yield
        finally:
            _gate.release()

    def usb_connect(self, vid=DEFAULT_VID, pid=DEFAULT_PID):
        vid, pid = parse_int(vid), parse_int(pid)
        if not 0 <= vid <= 0xffff or not 0 <= pid <= 0xffff:
            raise ValueError('USB VID/PID必须为0..65535')

        def connect():
            global _owner
            with self._access(False):
                if _owner is self and self._host.connected:
                    raise RuntimeError('USB已连接；更换VID/PID请先usb_disconnect()')
                if _owner not in (None, self) or self._host.connected or self._host.running:
                    raise RuntimeError('GTB已有会话，请先断开网页或其他Lua的连接')
                try:
                    self._host.connect(False, vid, pid, 'usb', 1)
                    _owner = self
                except BaseException:
                    self._host.disconnect()
                    _owner = None
                    raise
                return True
        return self._invoke(connect)

    def usb_disconnect(self):
        def disconnect():
            global _owner
            with self._access(False):
                if _owner not in (None, self):
                    raise RuntimeError('USB由其他Lua会话占用')
                if _owner is self:
                    try:
                        self._host.disconnect()
                    finally:
                        _owner = None
                return True
        return self._invoke(disconnect)

    @staticmethod
    def _options(options):
        values = {} if options is None else dict(options.items())
        allowed = {'bus', 'spi_mode', 'spi_clock', 'i2c_speed', 'no_check'}
        if set(values) - allowed:
            raise ValueError('未知GTB选项: ' + ', '.join(sorted(set(values) - allowed)))
        cfg = dict(bus='SPI', spi_mode=2, spi_clock='5.0MHz', i2c_speed='100K', no_check=False)
        cfg.update(values)
        cfg['bus'] = str(cfg['bus']).upper()
        if cfg['bus'] not in ('SPI', 'I2C'):
            raise ValueError('bus必须为SPI或I2C（GTB到目标芯片的总线）')
        cfg['spi_mode'] = parse_int(cfg['spi_mode'])
        if cfg['spi_mode'] not in range(4):
            raise ValueError('spi_mode必须为0..3')
        from .web_host import SPI_CLOCK_INDEX, I2C_SPEED_VALUE
        if cfg['spi_clock'] not in SPI_CLOCK_INDEX or cfg['i2c_speed'] not in I2C_SPEED_VALUE:
            raise ValueError('SPI速率0.1..25.6MHz，步进0.1MHz；I2C仅100K或400K')
        if type(cfg['no_check']) is not bool:
            raise ValueError('no_check必须为boolean')
        if cfg['no_check'] and cfg['bus'] != 'SPI':
            raise ValueError('I2C不支持no_check')
        return cfg

    def configure_spi(self, mode=2, clock='5.0MHz'):
        """Select SPI defaults for subsequent operations; no USB traffic yet."""
        self._check_stop()
        values = dict(self._defaults, bus='SPI', spi_mode=mode, spi_clock=clock)
        self._defaults = self._options(values)
        return True

    def configure_i2c(self, speed='100K'):
        """Select I2C defaults for subsequent operations; no USB traffic yet."""
        self._check_stop()
        values = dict(self._defaults, bus='I2C', i2c_speed=speed, no_check=False)
        self._defaults = self._options(values)
        return True

    def _flow(self, flow, options=None, **params):
        values = dict(self._defaults)
        if options is not None:
            values.update(dict(options.items()))
        cfg = self._options(values)
        cfg.update(params, flow=flow, communication='usb', dry_run=False)

        def run():
            with self._access():
                if self._host.running:
                    raise RuntimeError('GTB流程正在执行')
                self._host.run(cfg)
                state = self._host.state()
                if state['error']:
                    raise RuntimeError(state['error'])
                if self._host.stop_event.is_set():
                    raise RuntimeError('GTB操作已停止')
                if not state['connected']:
                    raise RuntimeError('GTB USB已断开')
                return state
        return self._invoke(run)

    def download_firmware(self, filename, options=None):
        path = Path(str(filename))
        path = (path if path.is_absolute() else self._root / path).resolve()
        if not path.is_relative_to(self._root) or path.suffix.lower() != '.bin':
            raise ValueError('固件必须是lua_scripts目录内的.bin文件')
        if not path.is_file() or not 0 < path.stat().st_size <= 4 * 1024 * 1024:
            raise ValueError('固件不存在、为空或超过4MiB')
        state = self._flow('firmware', options, firmware_path=str(path))
        if state['download'].get('crc_match') is not True:
            raise RuntimeError('固件下载未确认CRC一致')
        return True

    def read_crc(self, options=None):
        state = self._flow('fw_crc', options)
        crc = state['fw_crc']
        if crc.get('error') or not crc.get('value'):
            raise RuntimeError(crc.get('error') or '未收到FW CRC')
        return crc['value']

    def read_register(self, page_id, offset, length=1, options=None):
        length = parse_int(length)
        if not 1 <= length <= 4:
            raise ValueError('读取长度必须为1..4')
        state = self._flow('register_read', options, page_id=parse_int(page_id),
                           offset=parse_int(offset), length=length)
        values = state['register'].get('values', [])
        if len(values) != length:
            raise RuntimeError('寄存器应答缺失或长度不足')
        return values

    def write_register(self, page_id, offset, data, options=None):
        self._flow('register_write', options, page_id=parse_int(page_id),
                   offset=parse_int(offset), data=parse_int(data), length=1)
        # Existing protocol has no independent write/readback verification.
        return True

    def close(self):
        """Runtime cleanup ignores script stop; never steals another session."""
        if _owner is not self:
            return
        def cleanup():
            global _owner
            with self._access(False):
                if _owner is self:
                    try:
                        self._host.disconnect()
                    finally:
                        _owner = None
        # Runtime calls this after the last synchronous USB operation finishes.
        result, done = [], threading.Event()
        def work():
            try:
                cleanup()
            except Exception as exc:
                result.append(exc)
            finally:
                done.set()
        threading.Thread(target=work, daemon=True).start()
        while not done.is_set():
            time.sleep(.02)
        if result:
            raise result[0]


def install(lua, globals_, board, root, check_stop, activity):
    facade = LuaGtbBoard(board, root, check_stop, activity)
    table = lua.table()
    for name in ('usb_connect', 'usb_disconnect', 'configure_spi', 'configure_i2c',
                 'download_firmware', 'read_register', 'write_register', 'read_crc',
                 'read_version', 'a_rst_b_clk2', 'clk1'):
        method = getattr(facade, name)
        def wrapper(*args, _method=method, _name=name):
            if args and args[0] is table:
                args = args[1:]
            value = _method(*args)
            return lua.table_from(value) if _name == 'read_register' else value
        table[name] = wrapper
    globals_.gtb_board = table
    return facade
