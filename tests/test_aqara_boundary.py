"""Sanitized boundary fixtures: loaded UI coverage never means cloud completeness."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'android'))
from aqara_device import DeviceUnavailable,PACKAGE
from aqara_ui import read_list
from aqara_boundary import native_boundary
from aqara_visual import VisualNavigator
from test_aqara_ui import fixture


def boundary_xml(actions=11328):
    container=f'<node package="{PACKAGE}" class="android.view.View" bounds="[32,460][688,1608]" visible-to-user="true" scrollable="true" actions="{actions}"/>'
    return fixture().replace(b'</hierarchy>',container.encode()+b'</hierarchy>')


class BoundaryTests(unittest.TestCase):
    def test_forward_available_is_not_terminal(self):
        raw=boundary_xml(15424)
        self.assertIsNone(native_boundary(raw,read_list(raw,'Example camera'),'Example camera'))

    def test_native_tail_must_match_visible_tail(self):
        raw=boundary_xml();row=read_list(raw,'Example camera')[0]
        self.assertIsNone(native_boundary(raw,[replace(row,displayed_time='1:00:00 PM')],'Example camera'))
        self.assertIsNone(native_boundary(raw,[replace(row,thumbnail=None)],'Example camera'))

    def test_boundary_candidate_does_not_claim_verified_or_cloud_total(self):
        raw=boundary_xml();rows=read_list(raw,'Example camera')
        result=native_boundary(raw,rows,'Example camera')
        self.assertEqual(result['scope'],'rendered_day_snapshot');self.assertEqual(result['source_count'],1)
        self.assertNotIn('verified',result)

    def test_missing_actions_fail_closed(self):
        raw=boundary_xml().replace(b'actions="11328"',b'')
        with self.assertRaisesRegex(DeviceUnavailable,'list_scroll_actions_missing'):
            native_boundary(raw,read_list(raw,'Example camera'),'Example camera')

    def test_reverse_return_and_settle_are_required(self):
        raw=boundary_xml();rows=read_list(raw,'Example camera');candidate=native_boundary(raw,rows,'Example camera')
        n=VisualNavigator(Mock(),Mock(),'Example camera',Mock());n.day='2026-12-24'
        n._guard_scroll=Mock();n.scroll=Mock();away=[replace(rows[0],displayed_time='4:30:00 PM')]
        n.snapshot=Mock(side_effect=[({},away),({},rows),({},rows),({},rows)])
        result={'labels':[]}
        with patch('aqara_boundary.native_boundary',side_effect=[dict(candidate) for _ in range(4)]),patch('aqara_visual.time',create=True),patch('time.sleep'):
            self.assertTrue(n.terminal(result,rows))
        self.assertTrue(result['boundary']['verified']);n.scroll.assert_called_once();n.touch.swipe.assert_called_once()

    def test_ignored_gestures_are_not_completion(self):
        raw=boundary_xml();rows=read_list(raw,'Example camera');candidate=native_boundary(raw,rows,'Example camera')
        n=VisualNavigator(Mock(),Mock(),'Example camera',Mock());n.day='2026-12-24';n._guard_scroll=Mock()
        n.snapshot=Mock(return_value=({},rows))
        with patch('aqara_boundary.native_boundary',return_value=candidate),patch('time.sleep'):
            with self.assertRaisesRegex(DeviceUnavailable,'boundary_reverse_probe_failed'):n.terminal({'labels':[]},rows)

    def test_new_rows_arriving_during_settle_stop_completion(self):
        raw=boundary_xml();rows=read_list(raw,'Example camera');candidate=native_boundary(raw,rows,'Example camera')
        n=VisualNavigator(Mock(),Mock(),'Example camera',Mock());n.day='2026-12-24';n._guard_scroll=Mock();n.scroll=Mock()
        n.snapshot=Mock(side_effect=[({},[replace(rows[0],displayed_time='4:30:00 PM')]),({},rows),({},rows)])
        with patch('aqara_boundary.native_boundary',side_effect=[candidate,candidate,dict(candidate,source_digest='changed')]),patch('time.sleep'):
            with self.assertRaisesRegex(DeviceUnavailable,'boundary_changed_during_settle'):n.terminal({'labels':[]},rows)
