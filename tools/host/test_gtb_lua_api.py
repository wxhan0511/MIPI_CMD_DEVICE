import tempfile
import threading
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest.mock import patch

from app.GTB import lua_api as api
from app.GTB.web_host import threading
from lupa.lua54 import LuaRuntime


def fake_board():
    return SimpleNamespace(read_version=lambda target: '1.2.03',
                           a_rst_b_clk2=lambda target: 0, clk1=lambda: 0)


class FakeHost:
    def __init__(self):
        self.connected = False
        self.running = False
        self.stop_event = threading.Event()
        self.calls = []
        self.result = dict(error='', connected=True,
                           download=dict(crc_match=True),
                           fw_crc=dict(value='12345678', error=''),
                           register=dict(values=[17, 34]))

    def connect(self, *args):
        self.connected = True

    def disconnect(self):
        self.connected = False

    def run(self, cfg):
        self.calls.append(cfg)
        self.stop_event.clear()

    def state(self):
        return self.result


class Tests(unittest.TestCase):
    def setUp(self):
        api._owner = None
        api._web_pending = False
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'lua_scripts'
        self.root.mkdir()
        self.host = FakeHost()
        self.board = api.LuaGtbBoard(object(), self.root, lambda: None, host=self.host)

    def tearDown(self):
        self.board.close()
        api._owner = None
        self.tmp.cleanup()

    def test_require_connection(self):
        with self.assertRaisesRegex(RuntimeError, 'usb_connect'):
            self.board.read_crc()

    def test_usb_crc_registers(self):
        self.assertTrue(self.board.usb_connect())
        self.assertEqual(self.board.read_crc(), '12345678')
        self.assertEqual(self.board.read_register(0x10, 1, 2), [17, 34])
        self.assertTrue(self.board.write_register(0x10, 1, 0x55))
        self.assertTrue(self.board.usb_disconnect())
        self.assertFalse(self.host.connected)

    def test_path_and_crc_confirmation(self):
        (self.root / 'test.bin').write_bytes(b'firmware')
        self.board.usb_connect()
        self.assertTrue(self.board.download_firmware('test.bin'))
        self.assertEqual(Path(self.host.calls[-1]['firmware_path']), self.root / 'test.bin')
        self.host.result['download']['crc_match'] = False
        with self.assertRaisesRegex(RuntimeError, 'CRC'):
            self.board.download_firmware('test.bin')

    def test_reject_escape_absolute_and_symlink(self):
        outside = Path(self.tmp.name) / 'outside.bin'
        outside.write_bytes(b'firmware')
        (self.root / 'escape.bin').symlink_to(outside)
        for name in ('../outside.bin', str(outside), 'escape.bin', 'missing.bin', 'wrong.txt'):
            with self.assertRaises(ValueError):
                self.board.download_firmware(name)
        self.assertFalse(self.host.calls)

    def test_web_and_other_script_cannot_steal(self):
        self.board.usb_connect()
        with self.assertRaises(RuntimeError), api.web_access():
            pass
        other = api.LuaGtbBoard(object(), self.root, lambda: None, host=self.host)
        with self.assertRaises(RuntimeError):
            other.usb_connect()
        other.close()
        self.assertTrue(self.host.connected)

    def test_errors_not_reported_success(self):
        self.board.usb_connect()
        self.host.result['error'] = 'device failed'
        with self.assertRaisesRegex(RuntimeError, 'device failed'):
            self.board.read_crc()

    def test_missing_crc_and_register(self):
        self.board.usb_connect()
        self.host.result['fw_crc'] = dict(value='', error='no CRC')
        with self.assertRaisesRegex(RuntimeError, 'no CRC'):
            self.board.read_crc()
        with self.assertRaisesRegex(RuntimeError, '长度'):
            self.board.read_register(0x10, 1, 4)

    def test_options_validation(self):
        for cfg in ({'bus': 'bad'}, {'spi_mode': 4}, {'unknown': 1},
                    {'no_check': 1}, {'bus': 'I2C', 'no_check': True}):
            with self.assertRaises(ValueError):
                self.board.read_crc(cfg)

    def test_bus_configuration_defaults_and_override(self):
        self.board.configure_spi(3, '25.6MHz')
        self.assertFalse(self.host.calls)
        self.board.usb_connect()
        self.board.read_crc()
        self.assertEqual(self.host.calls[-1]['spi_mode'], 3)
        self.assertEqual(self.host.calls[-1]['spi_clock'], '25.6MHz')
        self.board.configure_i2c('400K')
        self.board.read_crc()
        self.assertEqual(self.host.calls[-1]['bus'], 'I2C')
        self.assertEqual(self.host.calls[-1]['i2c_speed'], '400K')
        self.board.read_crc({'bus': 'SPI', 'spi_clock': '0.1MHz'})
        self.assertEqual(self.host.calls[-1]['spi_clock'], '0.1MHz')
        self.board.read_crc()
        self.assertEqual(self.host.calls[-1]['bus'], 'I2C')

    def test_bus_configuration_invalid_does_not_change_defaults(self):
        for mode, clock in ((4, '5.0MHz'), (2, '0.0MHz'), (2, '25.7MHz'), (2, '0.15MHz')):
            with self.assertRaises(ValueError):
                self.board.configure_spi(mode, clock)
        for speed in ('200K', '1M', 400000):
            with self.assertRaises(ValueError):
                self.board.configure_i2c(speed)
        self.assertEqual(self.board._defaults['bus'], 'SPI')

    def test_cleanup_on_error(self):
        self.board.usb_connect()
        self.board.close()
        self.assertFalse(self.host.connected)
        self.assertIsNone(api._owner)

    def test_website_flow_reservation(self):
        api._web_pending = True
        with self.assertRaises(RuntimeError):
            self.board.usb_connect()

    def test_real_lua_table_arguments_and_array_results(self):
        lua = LuaRuntime(unpack_returned_tuples=True)
        with patch.object(api, 'HOST', self.host):
            facade = api.install(lua, lua.globals(), fake_board(), self.root, lambda: None, lambda: None)
        try:
            result = lua.execute('''
                assert(gtb_board.usb_connect())
                assert(gtb_board.configure_i2c('400K'))
                assert(gtb_board.configure_spi(0, '0.1MHz'))
                local r = gtb_board.read_register(0x10, 1, 2, {bus='SPI'})
                assert(#r == 2 and r[1] == 17 and r[2] == 34)
                assert(gtb_board.read_crc() == '12345678')
                assert(gtb_board.usb_disconnect())
                return true
            ''')
            self.assertTrue(result)
        finally:
            facade.close()

    def test_runtime_finally_disconnects_on_lua_error(self):
        from core.lua_engine_bindings import LuaRuntimeFactory
        lua = LuaRuntime(unpack_returned_tuples=True)
        with patch.object(api, 'HOST', self.host):
            facade = api.install(lua, lua.globals(), fake_board(), self.root, lambda: None, lambda: None)
        factory = LuaRuntimeFactory(None)
        factory._gtb_cleanup = facade.close
        with self.assertRaises(Exception):
            factory.run_editor_chunk(lua, 'gtb_board.usb_connect(); error("test failure")')
        self.assertFalse(self.host.connected)
        self.assertIsNone(api._owner)

    def test_stop_waits_for_native_operation_cleanup(self):
        self.board.usb_connect()
        started = threading.Event()
        finished = threading.Event()
        def run(cfg):
            started.set()
            self.host.stop_event.wait(2)
            finished.set()
        self.host.run = run
        def stop():
            if started.is_set():
                raise RuntimeError('Script stopped by user')
        self.board._check_stop = stop
        with self.assertRaisesRegex(RuntimeError, 'stopped by user'):
            self.board.read_crc()
        self.assertTrue(finished.is_set())


if __name__ == '__main__':
    unittest.main()
