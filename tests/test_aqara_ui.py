"""Sanitized structural fixtures; no captured private XML or footage."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock,patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'android'))
from aqara_device import DeviceUnavailable,PACKAGE
from aqara_ui import read_list,ListReader,capture_download


def node(text,kind='TextView',bounds='[128,806][624,850]'):
    return f'<node package="{PACKAGE}" class="android.widget.{kind}" text="{text}" bounds="{bounds}"/>'


def fixture(title='Unknown person detected',time='4:13:36 PM',bottom=1058,extra=''):
    return ('<hierarchy><node>'+node('Video Event History',bounds='[104,88][596,176]')+
            '<node>'+node(title)+node(time+' | Example room | Example camera',bounds='[128,850][624,882]')+
            node('opaque-image-text','Image',f'[128,898][414,{bottom}]')+'</node>'+extra+'</node></hierarchy>').encode()


class UiTests(unittest.TestCase):
    def test_visible_rows_and_unknown_time_zone_not_invented(self):
        row=read_list(fixture(),'Example camera')[0]
        self.assertEqual(row.event_type,'unknown_face')
        self.assertEqual(row.displayed_time,'4:13:36 PM')
        self.assertEqual(row.thumbnail,(128,898,414,1058))
        self.assertEqual(read_list(fixture(),'Other camera'),[])

    def test_native_subtitle_separator_matches_visible_ocr_layout(self):
        rows=read_list(fixture(title='Unknown person detected｜Automation recording'),'Example camera')
        self.assertEqual(rows[0].title,'Unknown person detected | Automation recording')

    def test_arbitrary_named_row_is_not_assumed_known_face(self):
        self.assertIsNone(read_list(fixture(title='Example person'),'Example camera')[0].event_type)

    def test_partial_or_hidden_thumbnail_cannot_be_clicked(self):
        row=read_list(fixture(bottom=1608),'Example camera')[0]
        self.assertIsNone(row.thumbnail)
        device=Mock();device.hierarchy.return_value=fixture(bottom=1608);touch=Mock()
        with self.assertRaises(DeviceUnavailable): ListReader(device,touch,'Example camera').open_row(row)
        touch.tap.assert_not_called()

    def test_duplicate_time_and_title_are_ambiguous(self):
        raw=fixture();card=raw.decode().split('<node>',2)[2].rsplit('</node></hierarchy>',1)[0]
        # Two structurally identical cards, distinct occurrences cannot be guessed.
        duplicate=raw.replace(b'</node></hierarchy>',('<node>'+card+'</node></hierarchy>').encode())
        device=Mock();device.hierarchy.return_value=duplicate;touch=Mock()
        row=read_list(raw,'Example camera')[0]
        with self.assertRaises(DeviceUnavailable): ListReader(device,touch,'Example camera').open_row(row)
        touch.tap.assert_not_called()

    def test_changed_screen_and_invalid_clock_fail_closed(self):
        with self.assertRaises(DeviceUnavailable): read_list(b'<hierarchy/>','Example camera')
        with self.assertRaises(DeviceUnavailable): read_list(fixture(time='99:13:36 PM'),'Example camera')
        reader=ListReader(Mock(),Mock(),'Example camera')
        with self.assertRaisesRegex(DeviceUnavailable,'player_selector_not_verified'): reader.download()

    def test_fresh_row_bounds_used(self):
        device=Mock();device.hierarchy.return_value=fixture();touch=Mock()
        ListReader(device,touch,'Example camera').open_row(read_list(fixture(),'Example camera')[0])
        touch.tap.assert_called_once_with(271,978)

    def test_parallel_download_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch('aqara_ui.inventory',return_value={'camera_1234567890123.mp4':(3,1,1,'hash'),'camera_1234567890999.mp4':(3,1,1,'other')}):
                with self.assertRaisesRegex(DeviceUnavailable,'concurrent_export_or_deletion'):
                    capture_download(Mock(),'unused',{},'camera_1234567890123.mp4',directory)

    def test_verified_capture_is_still_not_upload_ready(self):
        signature=(3,1,1,'hash');name='camera_1234567890123.mp4';clock=iter(range(30));device=Mock()
        with tempfile.TemporaryDirectory() as directory:
            with patch('aqara_ui.inventory',return_value={name:signature}),patch('aqara_ui.time.monotonic',side_effect=lambda:next(clock)),patch('aqara_ui.time.sleep'):
                receipt=capture_download(device,'unused',{},name,directory)
            self.assertFalse(receipt['upload_ready']);self.assertIsNone(receipt['clip_start'])
            self.assertIsNone(receipt['canonical_event_id']);device.pull.assert_called_once()

    def test_unchanged_replacement_is_inconclusive(self):
        name='camera_1234567890123.mp4';signature=(3,1,1,'hash');clock=iter(range(30));device=Mock()
        with tempfile.TemporaryDirectory() as directory:
            with patch('aqara_ui.inventory',return_value={name:signature}),patch('aqara_ui.time.monotonic',side_effect=lambda:next(clock)),patch('aqara_ui.time.sleep'):
                with self.assertRaisesRegex(DeviceUnavailable,'export_not_proven_before_deadline'):
                    capture_download(device,'unused',{name:signature},name,directory,timeout=6)
            device.pull.assert_not_called()
