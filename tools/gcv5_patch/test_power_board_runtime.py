"""Run with the service venv after installing power_board_runtime.py."""
import io
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from core.power_board_runtime import RemotePowerBoardUpdater, handle_power_board
from core.runtime_policy import RuntimeBusy, RuntimePolicy


class PowerBoardRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.engine = SimpleNamespace(
            _admission_lock=threading.RLock(), policy=RuntimePolicy(),
            LUA_SLOTS=('fg', 'bg', 'bg2'), fg_running=False,
            bg_running=False, bg2_running=False, hal_objs={})
        self.updater = Mock()
        self.patch = patch('core.power_board_update.get_power_board_updater',
                           return_value=self.updater)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def call(self, method, **kwargs):
        return handle_power_board(dict(method=method, **kwargs), self.engine)

    def test_upload_transports_bytes_without_web_hal(self):
        gateway = Mock()
        proxy = RemotePowerBoardUpdater(gateway)
        proxy.save_bin(io.BytesIO(b'firmware'), 'app.bin')
        request = gateway.rpc.call_args.args[1]
        self.updater.save_bin.side_effect = lambda stream, name: (stream.read(), name)
        self.assertEqual(handle_power_board(request, self.engine), (b'firmware', 'app.bin'))

    def test_version_reserves_and_releases_hardware_on_failure(self):
        def fail():
            self.assertTrue(self.engine.policy.maintenance)
            raise RuntimeError('SPI timeout')
        self.updater.read_running_version.side_effect = fail
        with self.assertRaisesRegex(RuntimeError, 'SPI timeout'):
            self.call('read_running_version')
        self.assertFalse(self.engine.policy.maintenance)

    def test_active_task_blocks_update(self):
        self.engine.bg2_running = True
        with self.assertRaises(RuntimeBusy):
            self.call('start_update')
        self.updater.start_update.assert_not_called()

    def test_start_failure_releases_reservation(self):
        self.updater.start_update.side_effect = ValueError('missing firmware')
        with self.assertRaises(ValueError):
            self.call('start_update')
        self.assertFalse(self.engine.policy.maintenance)

    def test_background_update_holds_reservation_until_join(self):
        finished = threading.Event()
        joined = threading.Event()
        def join():
            finished.wait(3)
            joined.set()
        self.updater._thread.join.side_effect = join
        self.call('start_update')
        self.assertTrue(self.engine.policy.maintenance)
        with self.assertRaises(RuntimeBusy):
            self.call('start_restore')
        self.call('get_state')  # Polling remains available during maintenance.
        finished.set()
        self.assertTrue(joined.wait(3))
        # Acquiring the same locks waits for the reservation cleanup if necessary.
        import time
        deadline = time.monotonic() + 3
        while self.engine.policy.maintenance and time.monotonic() < deadline:
            time.sleep(.001)
        self.assertFalse(self.engine.policy.maintenance)


if __name__ == '__main__':
    unittest.main()
