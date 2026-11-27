import threading
import unittest
from unittest.mock import Mock
from hal.hal_power import HalPowerControl, PROTOCOL_HEADERS
from hal.hal_base import StatusCode


class TestPowerBatchV3(unittest.TestCase):
    def power(self):
        p = object.__new__(HalPowerControl)
        p._hw_lock = threading.RLock()
        p.power_en = [0] * 8
        p._log = Mock()
        p._spi_exchange64 = Mock()
        return p

    def test_disable_sequence_uses_dedicated_opcode_and_full_state(self):
        p = self.power()
        p._spi_exchange64.return_value = (StatusCode.OK, [0xA0,0x32,0,0,3,15,1,0,0,0,0])
        self.assertEqual(p.set_disable_sequence([[0,1,1,0,0,0,0,0,0], [50,1,1,1,0,0,0,0,0], [100,1,1,1,1,0,0,0,0]]), StatusCode.OK)
        header, payload = p._spi_exchange64.call_args.args
        self.assertEqual(header, [0xA0, 0x32])
        self.assertEqual(payload, [1,3,0,0,0,0,3,50,0,0,0,7,100,0,0,0,15])
        self.assertEqual(p.power_en, [1,1,1,1,0,0,0,0])

    def test_batch_current_opcode_does_not_measure_resistance(self):
        self.assertEqual(PROTOCOL_HEADERS['SET_ALL_POWER_CURRENT_LIM'], [0xA0,0x33])

    def test_invalid_gear_batch_writes_nothing(self):
        p = self.power()
        p.select_lim_gear = Mock()
        with self.assertRaises(ValueError): p.select_all_lim_gear(1,1,1,1,1,1,1,2)
        p.select_lim_gear.assert_not_called()

    def test_mixed_enable_is_not_falsely_reported_as_supported(self):
        p = self.power()
        p.enable_lim = Mock(return_value=StatusCode.OK)
        with self.assertRaises(ValueError): p.enable_all_lim(1,0,1,1,1,1,1,1)
        p.enable_lim.assert_not_called()
        p.enable_all_lim(*([1]*8))
        p.enable_lim.assert_called_once_with(1)
