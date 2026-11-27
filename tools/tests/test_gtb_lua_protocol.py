import importlib.util
from pathlib import Path
import sys
import types
import unittest
from contextlib import nullcontext
from unittest.mock import patch

PATH = Path(__file__).resolve().parents[1] / 'host/version_service/hal/hal_gtb.py'

class LuaProtocolTests(unittest.TestCase):
    def test_version_and_pulses_use_framed_client(self):
        calls = []
        client = types.SimpleNamespace(
            sync=lambda: {'mode': 0},
            firmware_identity=lambda: {'version': '0.0.0.1'},
            ownership=lambda: nullcontext(),
            command=lambda data: calls.append(data),
            poll=lambda: calls[-1][:2] + bytes(62))
        modules = {
            'hal.hal_base': types.SimpleNamespace(HalBase=object),
            'hal.gpio_driver': types.SimpleNamespace(GpioDriver=object),
            'app.GTB.middle_board': types.SimpleNamespace(
                shared_device=lambda target: nullcontext(target), Client=lambda t: client,
                Transport=lambda d: d, check_identity=lambda i: i),
        }
        with patch.dict(sys.modules, modules):
            spec = importlib.util.spec_from_file_location('gtb_test', PATH)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            board = module.GtbBoard(None)
            self.assertEqual(board.read_version(1), '0.0.0.1')
            self.assertEqual(board.read_version(2), '0.0.0.1')
            self.assertEqual(board.a_rst_b_clk2(1), 0)
            self.assertEqual(calls[-1][:2], b'\xb0\xf2')
            self.assertEqual(board.clk1(), 0)
            self.assertEqual(calls[-1][:2], b'\xb0\xf3')
            with self.assertRaises(ValueError): board.read_version(3)

if __name__ == '__main__': unittest.main()
