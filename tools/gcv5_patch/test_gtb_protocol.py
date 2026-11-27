import json
import unittest
from unittest.mock import Mock, patch
from hal.hal_gtb import HalGtb, GtbCommandError
from core.dispatcher import CommandDispatcher
from core.usb_cdc_server import UsbCdcServer


class ProtocolTests(unittest.TestCase):
    def test_commands_and_status_validation(self):
        board = HalGtb.__new__(HalGtb)
        for method, cmd in [('read_version', 0xF1), ('a_rst_b_clk2', 0xF2), ('clk1', 0xF3)]:
            board.exchange = Mock(return_value=[0xB0, cmd, 0, 1, 2, 3, 4] + [0]*57)
            self.assertEqual(getattr(board, method)(2), '1.2.3.4' if cmd == 0xF1 else 0)
            self.assertEqual(board.exchange.call_args.args[1], [0xB0, cmd]+[0]*62)
            for status in (1, 4, 5, 255):
                board.exchange.return_value = [0xB0, cmd, status]+[0]*61
                with self.assertRaises(GtbCommandError) as ctx:
                    getattr(board, method)(2)
                self.assertEqual(ctx.exception.status, status)
        for frame in ([0]*64, [0xB0,0xF2,0]+[0]*61, [0xB0,0xF1,0]):
            board.exchange.return_value = frame
            with self.assertRaises(OSError):
                board.read_version(1)

    def test_cdc_dispatch(self):
        dispatcher = CommandDispatcher({'power': object()})
        server = UsbCdcServer(dispatcher, auth_func=lambda payload: 'admin')
        with patch('core.dispatchers.gtb.GtbBoard') as factory:
            factory.return_value.read_version.return_value = '1.2.3.4'
            for method in ('read_version', 'a_rst_b_clk2', 'clk1'):
                if method != 'read_version':
                    getattr(factory.return_value, method).return_value = 0
                params = {} if method == 'clk1' else {'target':2}
                response = server._handle_line(json.dumps({'command':'gtb_board.'+method, 'params':params}))
                self.assertTrue(response['ok'])
                self.assertTrue(response['result']['success'])
                if method == 'clk1':
                    factory.return_value.clk1.assert_called_once_with()
                    self.assertEqual(response['result']['target'], 2)
                else:
                    getattr(factory.return_value, method).assert_called_once_with(2)
            factory.return_value.clk1.side_effect = GtbCommandError(0xF3,4)
            response = server._handle_line(json.dumps({'command':'gtb_board.clk1','params':{}}))
            self.assertFalse(response['result']['success'])
            self.assertEqual(response['result']['status'],4)
            response = server._handle_line(json.dumps({'command':'gtb_board.clk1','params':{'target':1}}))
            self.assertFalse(response['ok'])
            self.assertEqual(response['status'],400)


if __name__ == '__main__':
    unittest.main()
