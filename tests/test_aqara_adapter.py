"""Offline fixtures. No physical device, EDS, OSS or real camera frames."""
import base64
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock,patch
from PIL import Image
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'android'));sys.path.insert(0,str(ROOT/'function'))
from aqara_device import DeviceUnavailable,PACKAGE,AqaraDevice
from aqara_ui import Row,read_list
from aqara_playback import PlayerReader,parse_playback,LocalOCR,PROFILE
from aqara_scan import Scanner,Journal,row_key
from archive_agent import Spool
from archive_contract import ui_event_document,clip_document,event_document,binding_digest

BINDING=dict(method='aqara_share_filename_v1',source_filename='camera_1798119800000.mp4',
 displayed_at='2026-12-24T14:43:20',list_title='Unknown person detected',playback_title='Unknown person detected',
 room='Example room',ui_profile='aqara-6.4.8-720x1640')
ROW=Row('Unknown person detected','2:43:20 PM','Example room','Gogol',(128,898,414,1058))


def evidence(event):
 return dict(source_event_id=event['source_event_id'],camera='Gogol',started_at=None,ended_at=None,
  identity_basis='aqara_ui_binding',source_binding_sha256=binding_digest(event['source_binding']),duration_seconds=29.93)


def picture():
 profile=json.loads(PROFILE.read_text());image=Image.new('L',tuple(profile['size']))
 for icon in profile['icons'].values():
  x1,y1,x2,y2=icon['box'];mask=Image.frombytes('1',(x2-x1,y2-y1),base64.b64decode(icon['bits']))
  image.paste(mask,(x1,y1))
 out=io.BytesIO();image.save(out,format='PNG');return out.getvalue()


class PlaybackTests(unittest.TestCase):
 def test_exact_profile_and_text_match(self):
  ocr=Mock();ocr.lines.return_value=['Unknown person detected','12/24/2026, 2:43:20 PM | Example room | Gogol']
  observed=PlayerReader(None,None,ocr).recognize(picture())
  self.assertTrue(observed.matches(ROW,'2026-12-24'));self.assertFalse(observed.matches(ROW,'2026-12-23'))
  self.assertFalse(observed.matches(replace(ROW,camera='other'),'2026-12-24'))

 def test_missing_controls_and_wrong_size_fail_closed(self):
  reader=PlayerReader(None,None,Mock())
  for size in [(720,1640),(1080,1920)]:
   out=io.BytesIO();Image.new('RGB',size).save(out,format='PNG')
   with self.assertRaises(DeviceUnavailable):reader.recognize(out.getvalue())
  reader.ocr.lines.assert_not_called()

 def test_no_timezone_is_invented(self):
  value=parse_playback(['Example person detected','12/24/2026, 1:51:05 PM | Room | Gogol'])
  self.assertEqual(value.local_time,'2026-12-24T13:51:05')
  with self.assertRaises(DeviceUnavailable):parse_playback(['bad','tomorrow'])

 def test_mismatched_event_never_clicks(self):
  reader=PlayerReader(Mock(),Mock(),Mock());reader.read=Mock(return_value=parse_playback(
   ['Unknown person detected','12/24/2026, 3:43:20 PM | Example room | Gogol']))
  with self.assertRaisesRegex(DeviceUnavailable,'playback_event_mismatch'):reader.act('download',ROW,'2026-12-24')
  reader.touch.tap.assert_not_called()

 def test_changed_label_preserved_but_time_must_still_match(self):
  reader=PlayerReader(Mock(),Mock(),Mock());observed=parse_playback(
   ['Example person detected','12/24/2026, 2:43:20 PM | Example room | Gogol'])
  reader.read=Mock(return_value=observed)
  with patch('aqara_playback.time.sleep'):
   self.assertEqual(reader.verified(ROW,'2026-12-24',allow_label_change=True),observed)
  with self.assertRaises(DeviceUnavailable):reader.verified(ROW,'2026-12-23',allow_label_change=True)

 def test_foreign_activity_never_reads_or_clicks(self):
  device=Mock();reader=PlayerReader(device,Mock(),Mock())
  with patch('aqara_playback.foreground',return_value='foreign/.Activity'):
   with self.assertRaises(DeviceUnavailable):reader.read()
   with self.assertRaises(DeviceUnavailable):reader.reveal()
  device.screen.assert_not_called();reader.touch.tap.assert_not_called()

 def test_ocr_low_confidence_rejected(self):
  tsv=b'block_num\tpar_num\tline_num\ttext\tconf\n1\t1\t1\tbad\t40\n'
  with patch('aqara_playback.subprocess.run',return_value=Mock(stdout=tsv)):
   with self.assertRaisesRegex(DeviceUnavailable,'ocr_low_confidence'):LocalOCR('/unused').lines(Image.new('RGB',(10,10)))


class BindingTests(unittest.TestCase):
 def test_v2_preserves_unknown_clock_and_bound_media_duration(self):
  event=ui_event_document(BINDING);clip=dict(evidence(event),sha256='a'*64,size=10)
  self.assertIsNone(event['occurred_at']);self.assertEqual(clip_document(clip,event),clip)
  self.assertEqual(event_document(event),event)

 def test_identity_and_binding_tampering_rejected(self):
  event=ui_event_document(BINDING);clip=dict(evidence(event),sha256='a'*64,size=10)
  with self.assertRaises(ValueError):event_document(dict(event,source_event_id='other'))
  for change in [dict(source_binding_sha256='b'*64),dict(duration_seconds=float('nan')),dict(duration_seconds=True),
                 dict(duration_seconds=181),dict(started_at='2026-12-24T10:00:00Z')]:
   with self.assertRaises(ValueError):clip_document(dict(clip,**change),event)
  with self.assertRaises(ValueError):event_document(dict(event,occurred_at='2026-12-24T10:00:00Z'))

 def test_known_and_unknown_and_compound_source_labels(self):
  self.assertEqual(ui_event_document(dict(BINDING,playback_title='Example person detected'))['event_type'],'known_face')
  self.assertEqual(ui_event_document(dict(BINDING,playback_title='Unknown person and Person detected'))['event_type'],'unknown_face')
  for title in ('Person detected','Motion detected','Fire detected','unreadable'):
   with self.assertRaises(ValueError):ui_event_document(dict(BINDING,playback_title=title))

 def test_same_filename_changes_are_conflicts_not_new_ids(self):
  one=ui_event_document(BINDING);two=ui_event_document(dict(BINDING,playback_title='Example person detected'))
  self.assertEqual(one['source_event_id'],two['source_event_id'])
  with tempfile.TemporaryDirectory() as directory:
   spool=Spool(directory)
   try:self.assertEqual(spool.ingest(one),'accepted');self.assertEqual(spool.ingest(two),'identity_conflict')
   finally:spool.close()

 def test_local_spool_attaches_v2_without_any_transport(self):
  with tempfile.TemporaryDirectory() as directory:
   path=Path(directory)/'existing.mp4';path.write_bytes(b'fixture media bytes')
   spool=Spool(Path(directory)/'spool');event=ui_event_document(BINDING)
   try:
    spool.ingest(event);self.assertEqual(spool.attach(event['source_event_id'],path,evidence(event),now=1),'settling')
    self.assertEqual(spool.attach(event['source_event_id'],path,evidence(event),now=8),'ready')
    self.assertEqual(spool.run_once(),'dry_run')
   finally:spool.close()


class ScanTests(unittest.TestCase):
 def run_scan(self,pages,terminal,max_pages=10,exporter=None):
  nav=Mock();nav.snapshot.side_effect=pages;nav.terminal.side_effect=terminal
  with tempfile.TemporaryDirectory() as directory:
   spool=Spool(directory);journal=Journal(spool)
   try:
    with patch('aqara_scan.time.sleep'):
     result=Scanner(nav,journal,exporter,max_pages=max_pages).run('2026-12-24','2026-12-24')
    stored=[dict(r) for r in spool.db.execute('SELECT * FROM aqara_scan_days')]
    return result,stored,nav
   finally:spool.close()

 def test_repeated_page_without_explicit_end_is_incomplete(self):
  result,days,_=self.run_scan([(b'', [ROW])]*4,[False]*4)
  self.assertEqual(result['error'],'pagination_stalled_without_end');self.assertEqual(days[0]['status'],'incomplete')

 def test_overlap_and_explicit_end_complete_inventory(self):
  second=replace(ROW,displayed_time='2:40:00 PM')
  result,days,_=self.run_scan([(b'',[ROW]),(b'',[ROW,second]),(b'',[ROW,second])],[False,True,True])
  self.assertEqual(result['status'],'inventory_complete');self.assertEqual(result['events'],2);self.assertFalse(result['upload'])

 def test_duplicate_seconds_are_never_silently_deduplicated(self):
  result,_,nav=self.run_scan([(b'',[ROW,replace(ROW,title='Different person detected')])],[True])
  self.assertEqual(result['error'],'ambiguous_same_second_events');nav.scroll.assert_not_called()

 def test_label_changes_across_overlapping_pages_require_review(self):
  result,_,_=self.run_scan([(b'',[ROW]),(b'',[replace(ROW,title='Changed person detected')])],[False])
  self.assertEqual(result['error'],'source_label_changed')

 def test_nonoverlapping_pages_cannot_claim_coverage(self):
  result,_,_=self.run_scan([(b'',[ROW]),(b'',[replace(ROW,displayed_time='1:00:00 PM')])],[False])
  self.assertEqual(result['error'],'pagination_overlap_missing')

 def test_boundary_count_cannot_hide_unobserved_events(self):
  from dataclasses import asdict
  missing=replace(ROW,displayed_time='1:00:00 PM')
  raw={'boundary':{'verified':True,'source_rows':[asdict(ROW),asdict(missing)]}}
  result,_,_=self.run_scan([(raw,[ROW]),(raw,[ROW])],[True,True])
  self.assertEqual(result['error'],'source_inventory_not_reconciled')

 def test_page_budget_never_claims_complete(self):
  result,_,_=self.run_scan([(b'',[ROW])],[False],max_pages=1)
  self.assertEqual(result['error'],'scan_page_limit')

 def test_empty_day_requires_two_explicit_terminal_observations(self):
  result,_,_=self.run_scan([(b'',[]),(b'',[])],[True,True])
  self.assertEqual(result['events'],0);self.assertEqual(result['status'],'inventory_complete')

 def test_interrupted_run_restarts_without_advancing_watermark(self):
  with tempfile.TemporaryDirectory() as directory:
   spool=Spool(directory);journal=Journal(spool)
   try:
    first=journal.start('2026-12-23','2026-12-24');journal.observe(first,'2026-12-23',1,[ROW])
    second=journal.start('2026-12-23','2026-12-24')
    self.assertNotEqual(first,second);self.assertEqual(spool.db.execute('SELECT status FROM aqara_scan_runs WHERE id=?',(first,)).fetchone()[0],'interrupted')
    self.assertEqual(spool.db.execute('SELECT count(*) FROM aqara_page_observations').fetchone()[0],1)
   finally:spool.close()

class ExporterTests(unittest.TestCase):
 def test_mismatched_playback_never_downloads(self):
  from aqara_exporter import Exporter
  nav=Mock();device=Mock();touch=Mock()
  with tempfile.TemporaryDirectory() as directory,patch('aqara_exporter.inventory',return_value={}),patch('aqara_exporter.foreground',return_value=PACKAGE+'/com.lumi.module.camera.aqara.album.AlbumActivity'):
   exporter=Exporter(device,touch,'Gogol','unused',directory,'unused',nav)
   exporter.player=Mock();exporter.player.verified.side_effect=DeviceUnavailable('playback_event_mismatch')
   with self.assertRaises(DeviceUnavailable):exporter.export(ROW,'2026-12-24')
   exporter.player.act.assert_not_called()

 def test_changed_player_after_share_never_downloads(self):
  from aqara_exporter import Exporter
  from aqara_playback import Playback,CHOOSER
  observed=Playback(ROW.title,'2026-12-24T14:43:20',ROW.room,ROW.camera)
  with tempfile.TemporaryDirectory() as directory,patch('aqara_exporter.inventory',return_value={}),patch('aqara_exporter.foreground',side_effect=[PACKAGE+'/com.lumi.module.camera.aqara.album.AlbumActivity',CHOOSER]),patch('aqara_exporter.share_filename',return_value=('camera_1234.mp4',None)),patch('aqara_exporter.close_share'):
   exporter=Exporter(Mock(),Mock(),'Gogol','unused',directory,'unused',Mock());exporter.player=Mock()
   exporter.player.verified.side_effect=[observed,replace(observed,local_time='2026-12-24T14:43:21')]
   with self.assertRaisesRegex(DeviceUnavailable,'playback_changed_after_share'):exporter.export(ROW,'2026-12-24')
   self.assertEqual([call.args[0] for call in exporter.player.act.call_args_list],['share'])

class ShareTests(unittest.TestCase):
 def test_ambiguous_share_filenames_are_not_guessed(self):
  from aqara_navigation import share_filename
  from aqara_playback import CHOOSER
  device=Mock();device.hierarchy.return_value=b'<hierarchy><node text="camera_1111111111.mp4" bounds="[10,100][500,200]"/><node text="camera_2222222222.mp4" bounds="[10,200][500,300]"/></hierarchy>'
  with patch('aqara_navigation.foreground',return_value=CHOOSER):
   with self.assertRaisesRegex(DeviceUnavailable,'share_filename_ambiguous'):share_filename(device)

 def test_unverified_close_cannot_tap_a_share_recipient(self):
  from aqara_navigation import close_share
  from aqara_playback import CHOOSER
  device=Mock();touch=Mock();device.hierarchy.return_value=b'<hierarchy><node text="camera_1111111111.mp4" bounds="[10,100][500,200]"/><node text="Send" bounds="[10,200][500,300]"/></hierarchy>'
  with patch('aqara_navigation.foreground',return_value=CHOOSER):
   with self.assertRaisesRegex(DeviceUnavailable,'share_close_unverified'):close_share(device,touch)
  touch.contact.assert_not_called()
