"""Run on the device with its venv; fake transport only, no hardware access."""
import struct
import sys
import types
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from hal.hal_gtb import GtbBoard, GtbCommandError
from app.GTB.spi_client.stm32_spi_gtb.codec import (
    APP_BASE, BOARD_ID, IMAGE_MAX, Op, Status, decode, encode,
)


class Device:
    def __init__(self, claimed=False, status=0, mismatch=False):
        self.claimed = claimed
        self.status = status
        self.mismatch = mismatch
        self.ops = []
        self.reply = None
        self.command = None

    def ready(self):
        return True

    def transfer(self, data):
        if not any(data):
            reply, self.reply = self.reply, None
            return reply
        f = decode(data)
        self.ops.append(f.op)
        payload = b''
        if f.op == Op.INFO:
            payload = struct.pack('<IIIBBBB', BOARD_ID, APP_BASE, IMAGE_MAX,
                                  0, self.claimed, 0, 0)
        elif f.op == Op.VERSION:
            payload = struct.pack('<III', 1, 2, 3)
        elif f.op == Op.COMMAND:
            self.command = f.payload
        elif f.op == Op.POLL:
            command = 0xFF if self.mismatch else self.command[1]
            payload = bytes([0xB0, command, self.status] + [0] * 61)
        self.reply = encode(f.op | 0x80, f.seq, payload, Status.OK)
        return bytes(80)


class FacadeTests(unittest.TestCase):
    def call(self, device, method, *args):
        @contextmanager
        def shared_device(target):
            self.assertIn(target, (1, 2))
            yield device
        module = types.ModuleType('app.GTB.middle_board')
        module.shared_device = shared_device
        with patch.dict(sys.modules, {'app.GTB.middle_board': module}), \
                patch('app.GTB.spi_client.stm32_spi_gtb.transport.time.sleep'):
            return getattr(GtbBoard(None), method)(*args)

    def test_version_uses_version_rpc(self):
        d = Device()
        self.assertEqual(self.call(d, 'read_version', 1), '1.2.03')
        self.assertEqual(d.ops, [Op.INFO, Op.VERSION])

    def test_pulse_claim_command_poll_release(self):
        for method, args, command in [('a_rst_b_clk2', (1,), 0xF2),
                                      ('clk1', (), 0xF3)]:
            d = Device()
            self.assertEqual(self.call(d, method, *args), 0)
            self.assertEqual(d.command[:2], bytes([0xB0, command]))
            self.assertEqual(d.ops, [Op.INFO, Op.CLAIM, Op.COMMAND, Op.POLL, Op.RELEASE])

    def test_existing_owner_not_released(self):
        d = Device(claimed=True)
        with self.assertRaises(RuntimeError):
            self.call(d, 'a_rst_b_clk2', 1)
        self.assertEqual(d.ops, [Op.INFO])

    def test_command_error_releases(self):
        d = Device(status=4)
        with self.assertRaises(GtbCommandError):
            self.call(d, 'a_rst_b_clk2', 1)
        self.assertEqual(d.ops[-1], Op.RELEASE)

    def test_bad_report_releases(self):
        d = Device(mismatch=True)
        with self.assertRaises(IOError):
            self.call(d, 'a_rst_b_clk2', 1)
        self.assertEqual(d.ops[-1], Op.RELEASE)

    def test_invalid_target(self):
        for target in (True, 0, 3):
            with self.assertRaises(ValueError):
                self.call(Device(), 'read_version', target)


if __name__ == '__main__':
    unittest.main()
