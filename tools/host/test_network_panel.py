import threading
import unittest
from unittest.mock import Mock, patch
from core.wifi_manager import WifiPanelManager, fields, StatusCode


class NetworkPanelTests(unittest.TestCase):
    def manager(self):
        meter = Mock()
        meter._hw_lock = threading.RLock()
        meter.get_panel_event.return_value = (StatusCode.OK, 1, 7)
        return WifiPanelManager(meter)

    def test_escaped_nmcli_fields(self):
        self.assertEqual(fields(r'Office\:A:abc\\def'), ['Office:A', 'abc\\def'])

    def test_one_switch_until_ack_succeeds(self):
        manager = self.manager()
        manager._poll()
        self.assertTrue(manager._request.is_set())
        manager._request.clear()
        for _ in range(3):
            manager._poll()
        self.assertFalse(manager._request.is_set())
        manager._done.set()
        manager._meter.ack_panel_event.return_value = (StatusCode.FAIL, 0)
        manager._poll()
        manager._poll()
        self.assertFalse(manager._request.is_set())
        manager._meter.ack_panel_event.return_value = (StatusCode.OK, 0)
        manager._poll()
        self.assertIsNone(manager._pending_sequence)

    def test_busy_spi_bus_is_skipped(self):
        manager = self.manager()
        manager._meter._hw_lock = Mock()
        manager._meter._hw_lock.acquire.return_value = False
        manager._poll()
        manager._meter.get_panel_event.assert_not_called()

    def test_no_event_sends_current_ip_on_every_poll(self):
        manager = self.manager()
        manager._meter.get_panel_event.return_value = (StatusCode.OK, 0, 0)
        manager._state = (2, 255, '192.168.10.81', 'Tools')
        manager._poll()
        manager._poll()
        self.assertEqual(manager._meter.set_network_info.call_count, 2)
        manager._meter.set_network_info.assert_called_with(2, 255, '192.168.10.81', 'Tools')
        manager._state = (2, 255, '192.168.1.20', 'eth0')
        manager._poll()
        manager._meter.set_network_info.assert_called_with(2, 255, '192.168.1.20', 'eth0')
        self.assertFalse(manager._request.is_set())

    def test_boot_priority_and_button_rotation_with_fallback(self):
        manager = self.manager()
        candidates = [dict(key=k, name=k) for k in ['GCSH', 'GCSZ', 'Tools', 'wired:eth0']]
        manager._candidates = Mock(return_value=candidates)
        manager._current_key = Mock(return_value='Tools')
        manager._activate = Mock(side_effect=[False, False, True])
        self.assertTrue(manager._switch_next_wifi(startup=True))
        self.assertEqual([c.args[0]['key'] for c in manager._activate.call_args_list], ['GCSH', 'GCSZ', 'Tools'])
        manager._activate = Mock(return_value=True)
        self.assertTrue(manager._switch_next_wifi())
        self.assertEqual(manager._activate.call_args.args[0]['key'], 'wired:eth0')

    def test_no_candidates_reports_failure(self):
        manager = self.manager()
        manager._candidates = Mock(return_value=[])
        manager._current_key = Mock(return_value=None)
        self.assertFalse(manager._switch_next_wifi())
        self.assertEqual(manager._state[0], 3)

    def test_continuous_one_second_poll_after_thirty_seconds(self):
        manager = self.manager()
        times = []
        now = [0.0]
        manager._poll = lambda: times.append(now[0])
        manager._stop = Mock()
        manager._stop.is_set.side_effect = lambda: now[0] >= 65
        manager._stop.wait.side_effect = lambda seconds: now.__setitem__(0, now[0] + seconds)
        with patch('core.wifi_manager.time.monotonic', side_effect=lambda: now[0]):
            manager._run()
        self.assertEqual(times, list(range(65)))


if __name__ == '__main__':
    unittest.main()
