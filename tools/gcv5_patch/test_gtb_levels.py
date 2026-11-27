"""Level handshake tests; run using the service venv."""
import threading
import unittest
from unittest.mock import Mock
from hal.hal_gtb import HalGtb


class GtbLevelTests(unittest.TestCase):
    def board(self, levels):
        board = HalGtb.__new__(HalGtb)
        board._lock = threading.RLock()
        board.is_idle = Mock(side_effect=levels)
        board._transfer = Mock(side_effect=[
            [0] * 64, [0xB0, 0xF1, 0, 1, 2, 3, 4] + [0] * 57])
        return board

    def test_high_without_busy_is_accepted(self):
        board = self.board([True, True])
        self.assertEqual(board.read_version(1), '1.2.3.4')
        self.assertEqual(board._transfer.call_args_list[0].args,
                         (1, [0xB0, 0xF1] + [0] * 62))
        self.assertEqual(board._transfer.call_args_list[1].args, (1, [0] * 64))

    def test_low_levels_wait_until_high(self):
        board = self.board([False, True, False, False, True])
        self.assertEqual(board.read_version(2), '1.2.3.4')

    def test_busy_before_send_does_not_transmit(self):
        board = self.board([False])
        with self.assertRaises(TimeoutError):
            board.read_version(1, 0)
        board._transfer.assert_not_called()

    def test_busy_after_send_does_not_read(self):
        board = self.board([True, False])
        with self.assertRaises(TimeoutError):
            board.read_version(1, 0)
        self.assertEqual(board._transfer.call_count, 1)


if __name__ == '__main__':
    unittest.main()
