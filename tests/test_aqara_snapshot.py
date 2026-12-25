"""Read-only snapshot transition handling; no device or subprocess calls."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'android'))
from aqara_snapshot import SnapshotDevice
from aqara_device import DeviceUnavailable


class SnapshotTransitionTests(unittest.TestCase):
    def test_new_native_window_is_reread_without_reusing_old_xml(self):
        device=SnapshotDevice('fixture','unused')
        with patch.object(device,'_hierarchy_once',side_effect=[DeviceUnavailable('snapshot_expected_window_missing'),b'fresh']) as read,patch('aqara_snapshot.time.sleep'):
            self.assertEqual(device.hierarchy('com.android.intentresolver'),b'fresh')
            self.assertEqual(read.call_count,2)

    def test_foreground_change_is_not_hidden_by_retry(self):
        device=SnapshotDevice('fixture','unused')
        with patch.object(device,'_hierarchy_once',side_effect=DeviceUnavailable('snapshot_foreground_changed')) as read:
            with self.assertRaisesRegex(DeviceUnavailable,'snapshot_foreground_changed'):device.hierarchy()
            self.assertEqual(read.call_count,1)

    def test_missing_window_has_a_bounded_deadline(self):
        device=SnapshotDevice('fixture','unused')
        with patch.object(device,'_hierarchy_once',side_effect=DeviceUnavailable('snapshot_expected_window_missing')) as read,patch('aqara_snapshot.time.monotonic',side_effect=[0,9]):
            with self.assertRaisesRegex(DeviceUnavailable,'snapshot_expected_window_missing'):device.hierarchy()
            self.assertEqual(read.call_count,1)
