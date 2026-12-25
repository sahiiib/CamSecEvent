"""Archive tests use fake payload bytes, mocked OSS and disposable PostgreSQL only."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'function'),str(ROOT/'android')]
from archive_contract import event_document, clip_document, KINDS
from archive_store import ArchiveStore
from archive_service import ArchiveService
from archive_oss import OSSArchive
import archive_intake
from archive_agent import Spool, ExportBridge, HTTPSArchive, ReviewRequired, Retryable, scan_inbox
import test_event_queue as queue

DATA=b'synthetic opaque test bytes; not a video'
EVENT=dict(schema_version=1,source_event_id='fixture-1',camera='Gogol',event_type='unknown_face',
    occurred_at='2026-12-24T10:00:10Z',clock_uncertainty_seconds=1,clip_expected=True)
EVIDENCE=dict(source_event_id='fixture-1',camera='Gogol',started_at='2026-12-24T10:00:00Z',
    ended_at='2026-12-24T10:01:00Z',identity_basis='source_event_id')
CLIP=dict(EVIDENCE,sha256=hashlib.sha256(DATA).hexdigest(),size=len(DATA))


class ContractTests(unittest.TestCase):
    def test_all_categories_and_unknown_time_preserved(self):
        for kind in KINDS:
            self.assertEqual(event_document(dict(EVENT,event_type=kind))['event_type'],kind)
        self.assertIsNone(event_document(dict(EVENT,occurred_at=None))['occurred_at'])

    def test_non_face_events_are_rejected(self):
        for kind in ('motion','person','sound','other','known_face_detected'):
            with self.assertRaises(ValueError):
                event_document(dict(EVENT,event_type=kind))

    def test_no_time_guessing_or_caller_targets(self):
        for event in [dict(EVENT,occurred_at=None),dict(EVENT,clock_uncertainty_seconds=None),
                      dict(EVENT,occurred_at='2026-12-24T12:00:00Z')]:
            with self.assertRaises(ValueError): clip_document(CLIP,event)
        for clip in [dict(CLIP,source_event_id='another'),dict(CLIP,identity_basis='nearest_time'),
                     dict(CLIP,ended_at='2026-12-24T10:03:01Z'),dict(CLIP,size=0),
                     dict(CLIP,started_at='2026-12-24T10:00:00')]:
            with self.assertRaises(ValueError): clip_document(clip,EVENT)
        with self.assertRaises(ValueError): event_document(dict(EVENT,targets=['forbidden']))

    def test_dry_run_does_not_construct_provider(self):
        store=Mock();store.prepare.return_value={'object_key':'fake','status':'upload_pending'}
        factory=Mock(side_effect=AssertionError('No network provider'))
        service=ArchiveService(store,factory)
        self.assertEqual(service.upload('device','id',CLIP)['status'],'dry_run')
        self.assertEqual(service.finalize('device','id',CLIP)['status'],'dry_run')
        factory.assert_not_called();store.complete.assert_not_called()

    def test_separate_archive_auth_and_no_dispatch(self):
        request={'requestContext':{'http':{'method':'POST'}},'body':json.dumps({'operation':'receive','event':EVENT})}
        with patch.dict(os.environ,{'CAMSEC_ARCHIVE_TOKEN':'a'*48,'CAMSEC_WEBHOOK_TOKEN':'w'*48}), \
             patch.object(archive_intake.ArchiveStore,'from_env') as factory:
            request['headers']={'Authorization':'Bearer '+'w'*48}
            self.assertEqual(archive_intake.handler(request,None)['statusCode'],401)
            factory.assert_not_called()
            request['headers']={'Authorization':'Bearer '+'a'*48}
            with patch.dict(os.environ,{'ARCHIVE_DEVICE_ID':'phone-test'}):
                factory.return_value.receive.return_value={'archive_id':'fake','disposition':'accepted'}
                self.assertEqual(archive_intake.handler(request,None)['statusCode'],202)
                factory.return_value.receive.assert_called_once_with('phone-test',EVENT)


class OSSAdapterTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket',side_effect=AssertionError('No network')))
        self.client=Mock()
        self.client.get_bucket_acl.return_value=SimpleNamespace(acl='private')
        self.client.get_bucket_versioning.return_value=SimpleNamespace(version_status=None)
        self.client.get_object_acl.return_value=SimpleNamespace(acl='private')
        self.provider=OSSArchive(self.client,'offline-test-bucket')

    def test_short_scoped_grant_and_no_overwrite(self):
        self.client.presign.return_value=SimpleNamespace(url='https://offline.invalid/object',signed_headers={})
        self.provider.grant('archive/v1/fake/object.mp4',CLIP)
        request=self.client.presign.call_args.args[0]
        self.assertTrue(request.forbid_overwrite)
        self.assertEqual(request.acl,'private')
        self.assertEqual(request.content_length,len(DATA))
        self.assertEqual(self.client.presign.call_args.kwargs['expires'],timedelta(seconds=300))

    def test_sdk_presign_offline_with_synthetic_credentials(self):
        import alibabacloud_oss_v2 as oss
        from urllib.parse import urlsplit, parse_qs
        real=oss.Client(oss.Config(region='eu-central-1',
            credentials_provider=oss.credentials.StaticCredentialsProvider('offline-example','offline-example-secret')))
        self.client.presign.side_effect=real.presign
        grant=self.provider.grant('archive/v1/example/clip.mp4',CLIP)
        url=urlsplit(grant['url'])
        self.assertEqual(url.hostname,'offline-test-bucket.oss-eu-central-1.aliyuncs.com')
        self.assertEqual(url.path,'/archive/v1/example/clip.mp4')
        self.assertGreater(int(parse_qs(url.query)['x-oss-expires'][0]),0)
        self.assertLessEqual(int(parse_qs(url.query)['x-oss-expires'][0]),300)
        self.assertEqual(grant['headers']['x-oss-forbid-overwrite'],'true')
        self.assertEqual(grant['headers']['x-oss-object-acl'],'private')

    def test_public_or_versioned_bucket_rejected(self):
        for acl,version in [('public-read',None),('private','Enabled'),('private','Suspended')]:
            self.client.get_bucket_acl.return_value.acl=acl
            self.client.get_bucket_versioning.return_value.version_status=version
            with self.assertRaises(ValueError): self.provider.grant('key',CLIP)
        self.client.presign.assert_not_called()

    def test_verification_reads_bytes_not_metadata_claim(self):
        self.client.get_object.return_value=SimpleNamespace(content_length=len(DATA),server_side_encryption='AES256',body=io.BytesIO(DATA))
        self.assertEqual(self.provider.verify('key',CLIP)['sha256'],CLIP['sha256'])
        self.client.get_object.return_value=SimpleNamespace(content_length=len(DATA),server_side_encryption='AES256',body=io.BytesIO(b'x'*len(DATA)))
        with self.assertRaises(ValueError): self.provider.verify('key',CLIP)


class AndroidTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket',side_effect=AssertionError('No network')))
        self.temp=self.enterContext(tempfile.TemporaryDirectory())
        self.path=Path(self.temp)/'export.mp4';self.path.write_bytes(DATA)
        self.spool=Spool(Path(self.temp)/'private-spool')
        self.addCleanup(lambda:self.spool.close())
        self.spool.ingest(EVENT,now=1)

    def ready(self):
        self.assertEqual(self.spool.attach('fixture-1',self.path,EVIDENCE,now=1),'settling')
        self.assertEqual(self.spool.attach('fixture-1',self.path,EVIDENCE,now=8),'ready')

    def test_stable_file_restart_duplicate_and_dry_run(self):
        self.ready()
        self.assertEqual(self.spool.ingest(EVENT),'duplicate')
        self.spool.close();self.spool=Spool(Path(self.temp)/'private-spool')
        self.assertEqual(self.spool.run_once(),'dry_run')
        self.assertEqual(self.spool.status()[0]['state'],'pending')

    def test_partial_write_restarts_settle_and_storage_pressure(self):
        self.spool.attach('fixture-1',self.path,EVIDENCE,now=1)
        self.path.write_bytes(DATA+b'more')
        self.assertEqual(self.spool.attach('fixture-1',self.path,EVIDENCE,now=8),'settling')
        with patch('archive_agent.shutil.disk_usage',return_value=SimpleNamespace(free=0)):
            with self.assertRaises(Retryable): self.spool.attach('fixture-1',self.path,EVIDENCE,now=15)
        self.assertIsNone(self.spool.db.execute('SELECT clip FROM jobs').fetchone()[0])

    def test_conflicting_id_and_overlapping_exports_not_guessed(self):
        self.assertEqual(self.spool.ingest(dict(EVENT,event_type='known_face')),'identity_conflict')
        self.assertEqual(self.spool.status()[0]['state'],'needs_review')
        self.assertEqual(self.spool.db.execute('SELECT count(*) FROM conflicts').fetchone()[0],1)

    def test_missing_export_and_no_clip_event(self):
        transport=Mock();transport.call.return_value={'archive_id':'id','disposition':'accepted'}
        self.assertEqual(self.spool.run_once(transport,now=700),'awaiting_export')
        self.assertEqual(self.spool.status()[0]['error'],'missing_clip')
        self.spool.ingest(dict(EVENT,source_event_id='metadata',clip_expected=False),now=2)
        self.assertEqual(self.spool.run_once(transport,now=701),'metadata_only')
        transport.put.assert_not_called()

    def test_disconnect_retry_and_finalization_ack_required(self):
        self.ready()
        transport=Mock()
        transport.call.side_effect=[{'archive_id':'id','disposition':'accepted'},TimeoutError('private URL')]
        self.assertEqual(self.spool.run_once(transport,now=10),'retry_pending')
        self.assertNotIn('private',str(self.spool.status()))
        self.assertEqual(self.spool.run_once(transport,now=11),'idle')
        transport.call.side_effect=[{'status':'upload_authorized'}, {'status':'archived','archive_id':'id'}]
        self.assertEqual(self.spool.run_once(transport,now=13),'archived')
        self.assertTrue((self.spool.root/(CLIP['sha256']+'.mp4')).exists())

    def test_source_logout_cursor_restart_and_export_failure(self):
        bridge=ExportBridge(self.spool)
        source=Mock();exporter=Mock()
        source.page.side_effect=RuntimeError('login expired')
        self.assertEqual(bridge.poll(source,exporter),'source_unavailable')
        self.assertEqual(self.spool.db.execute('SELECT count(*) FROM adapter_alerts').fetchone()[0],1)
        source.page.side_effect=None;source.page.return_value=([EVENT],'cursor-1')
        exporter.export.side_effect=RuntimeError('export unavailable')
        self.assertEqual(bridge.poll(source,exporter),'polled')
        bridge.poll(source,exporter)
        source.page.assert_called_with('cursor-1',100)
        self.assertEqual(self.spool.status()[0]['error'],'export_unavailable')

    def test_signed_url_destination_and_expiration(self):
        transport=HTTPSArchive('https://archive.example/api','fake-token','private.oss-eu-central-1.aliyuncs.com')
        for url,expiry in [('https://evil.example/key?q=secret',datetime.now(timezone.utc)+timedelta(minutes=1)),
                           ('https://private.oss-eu-central-1.aliyuncs.com/key?q=secret',datetime.now(timezone.utc)-timedelta(seconds=1))]:
            with self.assertRaises((ReviewRequired,Retryable)):
                transport.put(dict(url=url,object_key='key',headers={},expires_at=expiry.isoformat()),self.path)

    def test_malformed_manifest_does_not_block_valid_event(self):
        inbox=Path(self.temp)/'inbox';inbox.mkdir()
        (inbox/'first.event.json').write_text('{malformed')
        (inbox/'second.event.json').write_text(json.dumps(dict(EVENT,source_event_id='second')))
        scan_inbox(self.spool,inbox)
        self.assertEqual(self.spool.db.execute('SELECT count(*) FROM jobs').fetchone()[0],2)
        self.assertEqual(self.spool.db.execute('SELECT count(*) FROM scan_issues').fetchone()[0],1)

    def test_changed_spooled_file_never_uploads(self):
        self.ready()
        (self.spool.root/(CLIP['sha256']+'.mp4')).write_bytes(b'changed')
        transport=Mock();transport.call.return_value={'archive_id':'id','disposition':'accepted'}
        self.assertEqual(self.spool.run_once(transport),'needs_review')
        transport.put.assert_not_called()

    def test_two_runners_cannot_hold_the_spool(self):
        other=Spool(self.spool.root)
        try:
            with self.spool.exclusive():
                with self.assertRaises(BlockingIOError):
                    with other.exclusive():
                        self.fail('concurrent spool runner')
        finally:
            other.close()


@unittest.skipUnless(queue.DSN,'Use disposable PostgreSQL runner')
class ArchiveStoreTests(unittest.TestCase):
    setUp=queue.QueueTests.setUp
    publish=queue.QueueTests.publish
    accept=queue.QueueTests.accept

    def test_ui_binding_v2_catalog_preserves_unknown_clock_and_dry_run(self):
        from archive_contract import ui_event_document,binding_digest
        binding=dict(method='aqara_share_filename_v1',source_filename='camera_1798119800000.mp4',
            displayed_at='2026-12-24T14:43:20',list_title='Unknown person detected',
            playback_title='Unknown person detected',room='Example',ui_profile='aqara-6.4.8-720x1640')
        event=ui_event_document(binding)
        clip=dict(source_event_id=event['source_event_id'],camera='Gogol',started_at=None,ended_at=None,
            identity_basis='aqara_ui_binding',source_binding_sha256=binding_digest(binding),
            duration_seconds=29.93,sha256=CLIP['sha256'],size=CLIP['size'])
        store=ArchiveStore(queue.DSN);receipt=store.receive('phone',event)
        plan=store.prepare('phone',receipt['archive_id'],clip)
        self.assertIsNone(plan['clip']['started_at'])
        factory=Mock(side_effect=AssertionError('No provider in Dry Run'))
        service=ArchiveService(store,factory,enabled=False)
        self.assertEqual(service.upload('phone',receipt['archive_id'],clip)['status'],'dry_run')
        factory.assert_not_called()
        with self.assertRaises(ValueError):
            store.prepare('phone',receipt['archive_id'],dict(clip,source_binding_sha256='b'*64))
        with store.connect() as conn:
            doc=conn.execute('SELECT document FROM archive_events WHERE archive_id=%s',(receipt['archive_id'],)).fetchone()['document']
            self.assertIsNone(doc['occurred_at'])
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM camera_events').fetchone()['n'],0)

    def test_all_receipts_duplicates_and_conflict_persist(self):
        store=ArchiveStore(queue.DSN)
        for kind in KINDS:
            store.receive('phone',dict(EVENT,event_type=kind,source_event_id=kind))
        receipt=store.receive('phone',EVENT)
        self.assertEqual(store.receive('phone',EVENT)['archive_id'],receipt['archive_id'])
        self.assertEqual(store.receive('phone',dict(EVENT,event_type='known_face'))['disposition'],'identity_conflict')
        with store.connect() as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM archive_receipts').fetchone()['n'],len(KINDS)+3)
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM camera_events').fetchone()['n'],0)

    def test_projector_is_idempotent_and_does_not_guess_video(self):
        self.accept();self.accept()
        store=ArchiveStore(queue.DSN)
        self.assertEqual(store.project_security_receipts(),2)
        self.assertEqual(store.project_security_receipts(),0)
        with store.connect() as conn:
            self.assertEqual(conn.execute("SELECT count(*) AS n FROM archive_events WHERE status='needs_review'").fetchone()['n'],2)

    def test_end_to_end_upload_lost_ack_and_retention(self):
        store=ArchiveStore(queue.DSN)
        receipt=store.receive('phone',EVENT)
        plan=store.prepare('phone',receipt['archive_id'],CLIP)
        with self.assertRaises(ValueError): store.prepare('another-phone',receipt['archive_id'],CLIP)
        with self.assertRaises(ValueError): store.complete('phone',receipt['archive_id'],{'private':True})
        verified=dict(object_key=plan['object_key'],sha256=CLIP['sha256'],size=len(DATA),private=True)
        store.complete('phone',receipt['archive_id'],verified)
        with store.connect() as conn:
            before=conn.execute('SELECT retain_until FROM archive_events').fetchone()['retain_until']
        store.complete('phone',receipt['archive_id'],verified)
        factory=Mock(side_effect=AssertionError('Archived object must not be reissued'))
        self.assertEqual(ArchiveService(store,factory,enabled=True).upload('phone',receipt['archive_id'],CLIP)['status'],'archived')
        factory.assert_not_called()
        self.assertEqual(store.retention_preview(),[])
        with store.connect() as conn:
            self.assertEqual(conn.execute('SELECT retain_until FROM archive_events').fetchone()['retain_until'],before)
            conn.execute("UPDATE archive_events SET retain_until=clock_timestamp()-interval '1 second'")
        self.assertEqual(len(store.retention_preview()),1)
        with store.connect() as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM archive_events').fetchone()['n'],1)

    def test_missing_clip_remains_recoverable(self):
        store=ArchiveStore(queue.DSN);receipt=store.receive('phone',EVENT)
        with store.connect() as conn:
            conn.execute("UPDATE archive_events SET received_at=clock_timestamp()-interval '11 minutes'")
        self.assertEqual(store.maintenance()[0]['status'],'missing_clip')
        store.prepare('phone',receipt['archive_id'],CLIP)
        with store.connect() as conn:
            self.assertEqual(conn.execute('SELECT status FROM archive_events').fetchone()['status'],'upload_pending')


    def test_phone_to_catalog_to_verified_object_roundtrip(self):
        store=ArchiveStore(queue.DSN)
        objects={}
        class Provider:
            def grant(self,key,clip):
                return {'object_key':key}
            def verify(self,key,clip):
                body=objects[key]
                return dict(object_key=key,size=len(body),sha256=hashlib.sha256(body).hexdigest(),private=True)
        service=ArchiveService(store,Provider,enabled=True)
        class Transport:
            lose_ack=True
            def call(self,op,**kwargs):
                if op=='receive': return store.receive('phone',kwargs['event'])
                return getattr(service,op)('phone',kwargs['archive_id'],kwargs['clip'])
            def put(self,grant,path):
                # Same scoped key on retry; never create another object.
                objects.setdefault(grant['object_key'],path.read_bytes())
                if self.lose_ack:
                    self.lose_ack=False
                    raise TimeoutError('simulated lost PUT response')
        with tempfile.TemporaryDirectory() as directory:
            spool=Spool(Path(directory)/'spool')
            try:
                path=Path(directory)/'export.mp4';path.write_bytes(DATA)
                spool.ingest(EVENT)
                spool.attach('fixture-1',path,EVIDENCE,now=1)
                spool.attach('fixture-1',path,EVIDENCE,now=8)
                transport=Transport()
                self.assertEqual(spool.run_once(transport,now=10),'retry_pending')
                spool.close();spool=Spool(Path(directory)/'spool')
                self.assertEqual(spool.run_once(transport,now=13),'archived')
                self.assertEqual(spool.run_once(transport,now=14),'idle')
                self.assertEqual(len(objects),1)
                with store.connect() as conn:
                    self.assertEqual(conn.execute('SELECT status FROM archive_events').fetchone()['status'],'archived')
                    self.assertEqual(conn.execute('SELECT count(*) AS n FROM camera_events').fetchone()['n'],0)
            finally:
                spool.close()
