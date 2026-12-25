"""Synthetic pixels/OCR observations only; no camera frames or device traffic."""
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock,patch
from PIL import Image,ImageDraw
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'android'))
from aqara_visual import Screen,VisualNavigator
from aqara_device import DeviceUnavailable
from aqara_playback import LocalOCR


def screen():
 im=Image.new('RGB',(720,1640),'white');out=io.BytesIO();im.save(out,format='PNG')
 return Screen(out.getvalue(),Mock())


def line(text,y,confidence=95):
 return dict(text=text,confidence=confidence,box=(129,y,450,y+23))


class VisualTests(unittest.TestCase):
 def test_selected_day_requires_blue_cell_and_ocr(self):
  s=screen();s.words=Mock(return_value=[dict(text='24',confidence=94)])
  self.assertFalse(s.selected_day(24))
  ImageDraw.Draw(s.image).rectangle((420,255,505,340),fill=(70,96,255))
  self.assertTrue(s.selected_day(24));self.assertFalse(s.selected_day(23))
  s.words.return_value[0]['confidence']=50;self.assertFalse(s.selected_day(24))

 def test_selected_calendar_day_uses_actual_pixels(self):
  s=screen();s.words=Mock(return_value=[dict(text='24',confidence=95)])
  self.assertIsNone(s.blue_calendar_day())
  ImageDraw.Draw(s.image).rectangle((420,1310,490,1385),fill=(70,96,255))
  self.assertEqual(s.blue_calendar_day()[0],24)

 def test_blue_date_digits_do_not_shift_selection_center(self):
  s=screen();s.words=Mock(return_value=[dict(text='24',confidence=95)])
  draw=ImageDraw.Draw(s.image)
  draw.rectangle((420,1190,490,1265),fill=(70,96,255))
  draw.rectangle((540,1217,565,1237),fill=(185,193,255))
  day,x,y=s.blue_calendar_day()
  self.assertEqual(day,24);self.assertEqual(x,455);self.assertTrue(1220<y<1235)

 def test_calendar_retry_revalidates_before_second_tap(self):
  n=VisualNavigator(Mock(),Mock(),'Gogol',Mock())
  calendar=Mock();calendar.month.return_value=(2026,12);calendar.calendar_day.return_value=(455,1228)
  n.screen=Mock(return_value=calendar)
  n.wait=Mock(side_effect=[DeviceUnavailable('visual_transition_not_verified'),'confirmed'])
  self.assertEqual(n.choose_calendar_day(24,(2026,12)),'confirmed')
  self.assertEqual(n.screen.call_count,2);self.assertEqual(n.touch.tap.call_count,2)

 def test_changed_calendar_prevents_retry_tap(self):
  n=VisualNavigator(Mock(),Mock(),'Gogol',Mock())
  calendar=Mock();calendar.month.return_value=(2026,11)
  n.screen=Mock(return_value=calendar)
  with self.assertRaisesRegex(DeviceUnavailable,'calendar_changed_before_selection'):
   n.choose_calendar_day(24,(2026,12))
  n.touch.tap.assert_not_called()

 def test_obscured_list_rejects_rows(self):
  s=screen();s.list_screen=Mock(return_value=True);s.month=Mock(return_value=(2026,12))
  with self.assertRaisesRegex(DeviceUnavailable,'visual_list_not_verified'):s.rows('Gogol')

 def test_rows_use_text_only_and_clipped_rows_are_not_click_targets(self):
  s=screen();s.list_screen=Mock(return_value=True);s.month=Mock(return_value=None);s.face_filter=Mock(return_value=False)
  s.lines=Mock(return_value=[line('Example person detected',600),line('2:43:20 PM | Example room | Gogol',640),
                            line('Unknown person detected',1440),line('2:40:00 PM | Example room | Gogol',1480)])
  rows=s.rows('Gogol');self.assertEqual(len(rows),2);self.assertIsNotNone(rows[0].thumbnail);self.assertIsNone(rows[1].thumbnail)

 def test_automation_recording_subtitle_is_preserved(self):
  s=screen();s.list_screen=Mock(return_value=True);s.month=Mock(return_value=None);s.face_filter=Mock(return_value=False)
  s.lines=Mock(return_value=[line('Unknown person detected |',600),line('Automation recording',640),
                            line('11:59:52 AM | Example room | Gogol',680)])
  rows=s.rows('Gogol');self.assertEqual(rows[0].title,'Unknown person detected | Automation recording')

 def test_clipped_top_title_is_deferred_to_overlap(self):
  s=screen();s.list_screen=Mock(return_value=True);s.month=Mock(return_value=None);s.face_filter=Mock(return_value=False)
  s.lines=Mock(return_value=[line('clipped unreadable',470,20),line('2:43:20 PM | Room | Gogol',505),
                            line('Unknown person detected',800),line('2:40:00 PM | Room | Gogol',840)])
  rows=s.rows('Gogol');self.assertEqual([r.displayed_time for r in rows],['2:40:00 PM'])

 def test_low_confidence_cannot_be_repaired_by_different_time(self):
  s=screen();s.list_screen=Mock(return_value=True);s.month=Mock(return_value=None);s.face_filter=Mock(return_value=False)
  s.lines=Mock(return_value=[line('Unknown person detected',600),line('2:43:20 PM | Room | Gogol',640,50)])
  s.ocr.records.return_value=[dict(text='2:43:21 PM | Room | Gogol',confidence=99)]
  with self.assertRaisesRegex(DeviceUnavailable,'event_metadata_ocr_low_confidence'):s.rows('Gogol')

 def test_head_is_not_inferred_from_a_stalled_page(self):
  s=screen();s.words=Mock(return_value=[]);self.assertFalse(s.head())
  tokens=['Add','"Video','Event','History"','card','to','"Home"','Add']
  s.words.return_value=[dict(text=t,confidence=95) for t in tokens];self.assertTrue(s.head())
  s.words.return_value[0]['text']='Other';self.assertFalse(s.head())

 def test_ocr_quotes_are_literal_tsv_not_csv_quotes(self):
  output='level\tleft\ttop\twidth\theight\tconf\ttext\n5\t1\t2\t3\t4\t95\t"Video\n5\t5\t2\t3\t4\t96\tHistory"\n'
  with patch('aqara_playback.subprocess.run',return_value=Mock(stdout=output.encode())):
   rows=LocalOCR('/unused').records(Image.new('L',(10,10)))
  self.assertEqual([r['text'] for r in rows],['"Video','History"'])

 def test_unknown_terminal_is_never_success(self):
  n=VisualNavigator(Mock(),Mock(),'Gogol',Mock())
  self.assertFalse(n.terminal({'labels':['Loading','Network error']},[]))

if __name__=='__main__':unittest.main()
