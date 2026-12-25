"""Real local PostgreSQL transactions; EDS/Telegram are always mocked."""
from contextlib import contextmanager
import importlib
import json
import os
from pathlib import Path
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'function'))
import index
import worker
import eds_processing
import notifications
from event_store import EventStore, WORKER_LOCK, WorkExpired
from psycopg.conninfo import conninfo_to_dict

DSN = os.environ.get('CAMSEC_TEST_DSN')


@unittest.skipUnless(DSN, 'Use tests/run_local_queue_tests.py for isolated PostgreSQL')
class QueueTests(unittest.TestCase):
    def setUp(self):
        info = conninfo_to_dict(DSN)
        assert info['dbname'] == 'camsecevent_test'
        assert info['host'].startswith('/tmp/camsecevent-test-')
        self.enterContext(patch.dict(os.environ, {'EVENT_DATABASE_URL': DSN}, clear=True))
        self.enterContext(patch('socket.socket', side_effect=AssertionError('Network prohibited')))
        importlib.reload(index)
        self.enterContext(patch.object(index, 'authenticate'))
        self.alerts = self.enterContext(patch.object(index, 'TelegramAlerts'))
        self.eds = self.enterContext(patch.object(index, 'EcdClient'))
        self.store = EventStore(DSN)
        with self.store.connect() as conn:
            conn.execute('DROP TABLE IF EXISTS archive_receipts, archive_events, notification_attempts, event_notifications, event_steps, camera_events, target_policy_active, target_policy_revisions, worker_heartbeat CASCADE')
            conn.execute('DROP FUNCTION IF EXISTS publish_target_policy(jsonb, bigint, text)')
            for migration in sorted((Path(__file__).resolve().parents[1] / 'migrations').glob('*.sql')):
                conn.execute(migration.read_text())
        self.publish(['ecd-offline-one'])
        self.payload = dict(schema_version=1, source='aqara_ifttt', camera='Gogol',
                            event_type='unknown_face_detected', reported_at='local synthetic date')
        self.context = SimpleNamespace(credentials=SimpleNamespace(
            access_key_id='offline', access_key_secret='offline', security_token='offline'))

    def publish(self, targets, *, stop=True, unbind=False):
        with self.store.connect() as conn:
            current = conn.execute('SELECT revision FROM target_policy_active').fetchone()
            return conn.execute('SELECT publish_target_policy(%s::jsonb, %s, %s) AS revision',
                (json.dumps(dict(schema_version=1, region='ap-southeast-1', targets=targets,
                                 stop=stop, unbind=unbind)),
                 current['revision'] if current else 0, 'local test')).fetchone()['revision']

    @contextmanager
    def targets(self, *targets):
        self.publish(list(targets))
        yield

    def accept(self):
        return self.store.accept(self.payload, index.action_policy())

    def rows(self):
        with self.store.connect() as conn:
            return conn.execute('SELECT * FROM camera_events ORDER BY received_at').fetchall()

    def run_worker(self):
        return worker.run_once(self.store, self.context)

    def test_http_receipt_is_committed_before_response_and_no_external_clients(self):
        response = index.handler({'requestContext': {'http': {'method': 'POST'}},
                                  'body': json.dumps(self.payload)}, None)
        self.assertEqual(response['statusCode'], 202)
        receipt = json.loads(response['body'])
        row = self.rows()[0]  # Separate connection observes committed acceptance.
        self.assertEqual(str(row['event_id']), receipt['event_id'])
        self.assertEqual(row['payload'], self.payload)
        self.assertEqual(row['status'], 'pending')
        self.assertAlmostEqual((row['deadline_at'] - row['received_at']).total_seconds(), 180, places=1)
        self.alerts.assert_not_called()
        self.eds.assert_not_called()

    def test_commit_failure_returns_503_without_record(self):
        with self.store.connect() as conn:
            conn.execute('''CREATE OR REPLACE FUNCTION fail_commit() RETURNS trigger LANGUAGE plpgsql
                AS $$ BEGIN RAISE EXCEPTION 'simulated commit failure'; END $$''')
            conn.execute('''CREATE CONSTRAINT TRIGGER reject_commit AFTER INSERT ON camera_events
                DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION fail_commit()''')
        result = index.handler({'requestContext': {'http': {'method': 'POST'}},
                                'body': json.dumps(self.payload)}, None)
        self.assertEqual(result['statusCode'], 503)
        self.assertEqual(self.rows(), [])
        self.eds.assert_not_called()

    def test_wake_observes_committed_event_and_failure_does_not_lose_it(self):
        def failed_wake(context):
            self.assertEqual(self.rows()[0]['status'], 'pending')
            raise RuntimeError('simulated dispatcher outage')
        with patch.object(index, 'wake_worker', side_effect=failed_wake):
            result = index.handler({'requestContext': {'http': {'method': 'POST'}},
                                    'body': json.dumps(self.payload)}, self.context)
        self.assertEqual(result['statusCode'], 202)
        self.assertEqual(self.run_worker()['status'], 'dry_run')

    def test_worker_dry_run_and_no_repeat(self):
        self.accept()
        self.assertEqual(self.run_worker()['status'], 'dry_run')
        self.assertEqual(self.run_worker()['status'], 'idle')
        row = self.rows()[0]
        self.assertEqual(row['attempts'], 1)
        self.assertEqual(row['outcome']['event'], self.payload)
        self.eds.assert_not_called()

    def test_concurrent_worker_cannot_claim(self):
        self.accept()
        with self.store.connect() as conn:
            conn.execute('SELECT pg_advisory_lock(%s)', (WORKER_LOCK,))
            self.assertEqual(self.run_worker()['status'], 'busy')
            self.assertEqual(self.rows()[0]['status'], 'pending')
        self.assertEqual(self.run_worker()['status'], 'dry_run')

    def test_interrupted_worker_is_durable_and_not_blindly_replayed(self):
        self.accept()
        with self.store.connect() as conn:
            conn.execute('SELECT pg_advisory_lock(%s)', (WORKER_LOCK,))
            self.store.claim(conn)
        self.assertEqual(self.run_worker()['status'], 'idle')
        row = self.rows()[0]
        self.assertEqual((row['status'], row['outcome']['status']),
                         ('needs_review', 'worker_interrupted'))
        self.eds.assert_not_called()

    def test_expired_event_is_archived_without_processing(self):
        self.accept()
        with self.store.connect() as conn:
            conn.execute("UPDATE camera_events SET deadline_at=clock_timestamp() - interval '1 second'")
        self.assertEqual(self.run_worker()['status'], 'idle')
        self.assertEqual(self.rows()[0]['status'], 'expired')
        self.alerts.assert_not_called()

    def test_policy_change_does_not_turn_queued_dry_run_live(self):
        self.accept()
        os.environ['EDS_STOP_ENABLED'] = 'true'
        self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.assertEqual(self.rows()[0]['outcome']['status'], 'action_policy_changed')
        self.eds.assert_not_called()

    def test_multiple_target_stop_verification_is_persisted(self):
        os.environ.update(EDS_STOP_ENABLED='true', EDS_UNBIND_ENABLED='false')
        with self.targets('ecd-offline-one', 'ecd-offline-two'):
            self.accept()
            self.eds.return_value.describe_desktops_with_options.return_value.body.desktops = [
                SimpleNamespace(desktop_id=target, desktop_name=target, end_user_ids=[],
                                desktop_status='Stopped', management_flags=[])
                for target in ('ecd-offline-one', 'ecd-offline-two')]
            self.assertEqual(self.run_worker()['status'], 'succeeded')
        self.assertEqual(self.rows()[0]['outcome']['status'], 'stopped_confirmed')
        self.eds.return_value.stop_desktops_with_options.assert_not_called()

    def test_accepted_stop_is_not_success(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        with self.targets('ecd-offline-one'):
            self.accept()
            self.eds.return_value.describe_desktops_with_options.return_value.body.desktops = [
                SimpleNamespace(desktop_id='ecd-offline-one', desktop_status='Running')]
            self.eds.return_value.stop_desktops_with_options.return_value.body.request_id = 'offline-request'
            with patch.object(eds_processing, 'POLL_SECONDS', 0):
                self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.assertEqual(self.rows()[0]['outcome']['status'], 'incomplete')

    def test_failed_final_write_recovers_as_uncertain(self):
        self.accept()
        with patch.object(self.store, 'finish', side_effect=RuntimeError('DB unavailable')):
            with self.assertRaises(RuntimeError):
                self.run_worker()
        self.assertEqual(self.rows()[0]['status'], 'processing')
        self.assertEqual(self.run_worker()['status'], 'idle')
        self.assertEqual(self.rows()[0]['outcome']['status'], 'worker_interrupted')

    def test_deadline_during_processing_prevents_eds_action(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        with self.targets('ecd-offline-one'):
            self.accept()
            def expire_after_notification(*args):
                with self.store.connect() as conn:
                    conn.execute('UPDATE camera_events SET deadline_at=clock_timestamp()')
            with patch.object(self.store, 'record_step', side_effect=expire_after_notification):
                self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.assertEqual(self.rows()[0]['outcome']['status'], 'processing_deadline_exceeded')
        self.eds.return_value.stop_desktops_with_options.assert_not_called()

    def test_unexpected_processing_error_is_persisted_without_exception_text(self):
        self.accept()
        with patch.object(index, 'process_event', side_effect=RuntimeError('secret value')):
            self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.assertEqual(self.rows()[0]['outcome']['status'], 'processing_failed')
        self.assertNotIn('secret value', json.dumps(self.rows()[0]['outcome']))

    def test_deadline_guard_and_stale_attempt_cannot_finish(self):
        self.accept()
        with self.store.connect() as conn:
            conn.execute('SELECT pg_advisory_lock(%s)', (WORKER_LOCK,))
            row = self.store.claim(conn)
            self.store.guard(conn, row)
            conn.execute("UPDATE camera_events SET deadline_at=clock_timestamp()")
            with self.assertRaises(WorkExpired):
                self.store.guard(conn, row)
            conn.execute("UPDATE camera_events SET status='needs_review'")
            with self.assertRaises(RuntimeError):
                self.store.finish(conn, row, 'dry_run', {})

    def test_every_delivery_archived_no_false_dedup_by_date(self):
        self.assertNotEqual(self.accept()['event_id'], self.accept()['event_id'])
        self.assertEqual(len(self.rows()), 2)

    def test_worker_rejects_http_before_opening_database(self):
        with patch.object(worker.EventStore, 'from_env') as factory:
            with self.assertRaises(ValueError):
                worker.handler({'requestContext': {}, 'triggerTime': 'synthetic'}, None)
            factory.assert_not_called()

    def test_concurrent_retries_archive_all_and_claim_only_one_identity(self):
        payload = dict(self.payload, schema_version=2, source_event_id='camera-event-1')
        barrier = Barrier(8)
        def submit(_):
            barrier.wait(timeout=5)
            return self.store.accept(payload, index.action_policy())
        with ThreadPoolExecutor(max_workers=8) as pool:
            receipts = list(pool.map(submit, range(8)))
        self.assertEqual(len({r['event_id'] for r in receipts}), 8)
        self.assertEqual(len({r['canonical_event_id'] for r in receipts}), 1)
        self.assertEqual(sum(r['disposition'] == 'queued' for r in receipts), 1)
        self.assertEqual(sum(r['status'] == 'duplicate' for r in self.rows()), 7)
        self.assertEqual(self.run_worker()['status'], 'dry_run')
        self.assertEqual(self.run_worker()['status'], 'idle')
        self.assertEqual(sum(r['attempts'] for r in self.rows()), 1)

    def test_retry_after_completion_or_policy_change_does_not_reexecute(self):
        payload = dict(self.payload, schema_version=2, source_event_id='persistent-identity')
        original = self.store.accept(payload, index.action_policy())
        self.run_worker()
        os.environ['EDS_STOP_ENABLED'] = 'true'
        receipt = EventStore(DSN).accept(payload, index.action_policy())
        self.assertEqual(receipt['disposition'], 'duplicate')
        self.assertEqual(receipt['canonical_event_id'], original['event_id'])
        self.assertEqual(self.run_worker()['status'], 'idle')
        self.eds.assert_not_called()

    def test_identity_conflict_archived_and_409_without_dispatch(self):
        payload = dict(self.payload, schema_version=2, source_event_id='conflict-identity')
        original = self.store.accept(payload, index.action_policy())
        changed = dict(payload, reported_at='different event content')
        with patch.object(index, 'wake_worker') as wake:
            result = index.handler({'requestContext': {'http': {'method': 'POST'}},
                                    'body': json.dumps(changed)}, self.context)
            self.assertEqual(result['statusCode'], 409)
            wake.assert_not_called()
        rows = self.rows()
        self.assertEqual(rows[0]['status'], 'pending')
        self.assertEqual(rows[1]['status'], 'needs_review')
        self.assertEqual(str(rows[1]['duplicate_of']), original['event_id'])
        self.assertEqual(rows[1]['payload'], changed)

    def test_same_date_different_id_remains_distinct_but_can_share_action(self):
        for identity in ('separate-one', 'separate-two'):
            self.store.accept(dict(self.payload, schema_version=2, source_event_id=identity),
                              index.action_policy())
        self.assertTrue(all(row['duplicate_of'] is None for row in self.rows()))
        self.run_worker()
        root, follower = self.rows()
        self.assertEqual((root['status'], follower['status']), ('dry_run', 'coalesced'))
        self.assertEqual(follower['coalesced_into'], root['event_id'])
        self.assertEqual(follower['outcome']['result_status'], 'dry_run')
        self.assertEqual(follower['attempts'], 0)

    def test_v1_burst_uses_one_processing_call_and_archives_every_payload(self):
        for number in range(6):
            self.store.accept(dict(self.payload, reported_at=f'event {number}'), index.action_policy())
        with patch.object(index, 'process_event', wraps=index.process_event) as process:
            self.run_worker()
            self.assertEqual(self.run_worker()['status'], 'idle')
            process.assert_called_once()
        rows = self.rows()
        self.assertEqual(len(rows), 6)
        self.assertEqual(sum(row['status'] == 'coalesced' for row in rows), 5)
        self.assertTrue(all(row['finished_at'] is not None for row in rows))
        self.assertEqual(len({row['payload']['reported_at'] for row in rows}), 6)

    def test_arrival_during_processing_requires_a_fresh_run_and_competing_worker_is_busy(self):
        self.accept()
        started, release = Event(), Event()
        def processing(*args, **kwargs):
            started.set()
            if not release.wait(timeout=5):
                raise RuntimeError('test synchronization timed out')
            return index.response(200, 'dry_run')
        with patch.object(index, 'process_event', side_effect=processing) as process:
            with ThreadPoolExecutor(max_workers=1) as pool:
                active = pool.submit(self.run_worker)
                try:
                    self.assertTrue(started.wait(timeout=5))
                    late = self.accept()
                    self.assertEqual(self.run_worker()['status'], 'busy')
                    self.assertEqual(self.rows()[1]['status'], 'pending')
                finally:
                    release.set()
                self.assertEqual(active.result(timeout=5)['status'], 'dry_run')
            self.assertEqual(self.run_worker()['event_id'], late['event_id'])
            self.assertEqual(process.call_count, 2)

    def test_different_policy_not_coalesced(self):
        self.accept()
        self.store.accept(self.payload, dict(index.action_policy(), primary='different-target'))
        self.run_worker()
        self.assertEqual(self.rows()[1]['status'], 'pending')
        self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.assertIsNone(self.rows()[1]['coalesced_into'])

    def test_interrupted_batch_marks_all_followers_uncertain_without_replay(self):
        self.accept()
        self.accept()
        with self.store.connect() as conn:
            conn.execute('SELECT pg_advisory_lock(%s)', (WORKER_LOCK,))
            self.store.claim(conn)
        self.assertEqual(self.run_worker()['status'], 'idle')
        root, follower = self.rows()
        self.assertEqual(root['status'], 'needs_review')
        self.assertEqual(follower['outcome']['result_status'], 'needs_review')
        self.assertIsNotNone(follower['finished_at'])
        self.eds.assert_not_called()

    def test_finish_and_follower_results_are_atomic(self):
        self.accept()
        self.accept()
        with patch.object(self.store, 'finalize_followers') as finish:
            # First call is claim-time recovery; second is finalization.
            finish.side_effect = [None, RuntimeError('simulated follower write failure')]
            with self.assertRaises(RuntimeError):
                self.run_worker()
        root, follower = self.rows()
        self.assertEqual(root['status'], 'processing')
        self.assertIsNone(follower['finished_at'])
        self.run_worker()
        self.assertEqual(self.rows()[1]['outcome']['result_status'], 'needs_review')

    def test_batch_size_bounded_and_expired_events_not_absorbed(self):
        self.accept()
        with self.store.connect() as conn:
            conn.execute('UPDATE camera_events SET deadline_at=clock_timestamp()')
        for _ in range(101):
            self.accept()
        self.run_worker()
        rows = self.rows()
        self.assertEqual(sum(row['status'] == 'expired' for row in rows), 1)
        self.assertEqual(sum(row['status'] == 'coalesced' for row in rows), 99)
        self.assertEqual(sum(row['status'] == 'pending' for row in rows), 1)
        self.assertEqual(self.run_worker()['status'], 'dry_run')

    def test_retry_of_coalesced_identity_links_to_its_shared_result(self):
        self.accept()
        payload = dict(self.payload, schema_version=2, source_event_id='batch-member')
        receipt = self.store.accept(payload, index.action_policy())
        self.run_worker()
        retry = self.store.accept(payload, index.action_policy())
        self.assertEqual(retry['canonical_event_id'], receipt['event_id'])
        self.assertEqual(retry['disposition'], 'duplicate')
        self.assertEqual(self.run_worker()['status'], 'idle')

    def test_multi_target_stop_burst_and_late_repeat_reconcile_without_duplicate_mutations(self):
        os.environ.update(EDS_STOP_ENABLED='true', EDS_UNBIND_ENABLED='false')
        desktops = {target: SimpleNamespace(desktop_id=target, desktop_name=target,
                     desktop_status='Running', end_user_ids=['offline-user'], management_flags=[])
                    for target in ('ecd-offline-one', 'ecd-offline-two')}
        client = self.eds.return_value
        client.describe_desktops_with_options.side_effect = lambda request, options: SimpleNamespace(
            body=SimpleNamespace(desktops=[desktops[target] for target in request.desktop_id]))
        def stop(request, options):
            for target in request.desktop_id:
                desktops[target].desktop_status = 'Stopped'
        client.stop_desktops_with_options.side_effect = stop
        with self.targets('ecd-offline-one', 'ecd-offline-two'), \
             patch.object(eds_processing.time, 'sleep'):
            for _ in range(5):
                self.accept()
            self.assertEqual(self.run_worker()['status'], 'succeeded')
            self.accept()  # No identity: must recheck, not falsely suppress a new incident.
            self.assertEqual(self.run_worker()['status'], 'succeeded')
        self.assertEqual(client.stop_desktops_with_options.call_count, 2)
        client.modify_entitlement.assert_not_called()
        self.assertEqual(sum(row['status'] == 'coalesced' for row in self.rows()), 4)

    def test_second_migration_preserves_stage3_record_and_outcome(self):
        receipt = self.accept()
        migrations = Path(__file__).resolve().parents[1] / 'migrations'
        with self.store.connect() as conn:
            conn.execute('DROP TABLE archive_receipts, archive_events, notification_attempts, event_notifications, event_steps, camera_events')
            conn.execute((migrations / '001_event_queue.sql').read_text())
            conn.execute('''INSERT INTO camera_events(event_id, payload, action_policy, status, outcome)
                VALUES (%s, %s::jsonb, %s::jsonb, 'needs_review', '{"status":"worker_interrupted"}')''',
                (receipt['event_id'], json.dumps(self.payload), json.dumps(index.action_policy())))
            before = conn.execute('SELECT * FROM camera_events').fetchone()
            conn.execute((migrations / '002_event_identity_and_coalescing.sql').read_text())
            after = conn.execute('SELECT * FROM camera_events').fetchone()
        self.assertEqual({key: after[key] for key in before}, before)
        self.assertIsNone(after['source_event_id'])
        self.assertIsNone(after['duplicate_of'])
        self.assertIsNone(after['coalesced_into'])

    def notification_rows(self):
        with self.store.connect() as conn:
            return conn.execute('SELECT * FROM event_notifications ORDER BY recipient').fetchall()

    def configured_reports(self):
        os.environ.update(GOGOL_TELEGRAM_GROUP_ID='group-offline', GOGOL_TELEGRAM_OWNER_ID='owner-offline',
                          GOGOL_TELEGRAM_ALI_ID='it-offline')

    def test_verified_result_commits_evidence_and_three_reports_even_if_already_done(self):
        self.configured_reports()
        os.environ.update(EDS_STOP_ENABLED='true', EDS_UNBIND_ENABLED='false')
        with self.targets('ecd-offline-one', 'ecd-offline-two'):
            self.accept()
            self.accept()
            self.eds.return_value.describe_desktops_with_options.return_value.body.desktops = [
                SimpleNamespace(desktop_id=t, desktop_name=t, desktop_status='Stopped',
                                end_user_ids=[], management_flags=[]) for t in ('ecd-offline-one', 'ecd-offline-two')]
            self.assertEqual(self.run_worker()['status'], 'succeeded')
        result = self.rows()[0]['outcome']
        self.assertTrue(result['verification_recorded'])
        self.assertEqual(set(result['observations']), {'ecd-offline-one', 'ecd-offline-two'})
        self.assertGreater(result['evidence_steps'], 0)
        reports = self.notification_rows()
        self.assertEqual(len(reports), 3)
        self.assertTrue(all('✅ EDS state verified' in r['message'] and
                            'operation: 2' in r['message'] for r in reports))
        self.alerts.assert_not_called()  # Nothing sends before committing the result.

    def test_notification_partial_failure_is_recorded_per_recipient_without_eds_retry(self):
        self.configured_reports()
        self.accept()
        self.run_worker()
        def deliver(chat, message):
            self.assertEqual(self.rows()[0]['status'], 'dry_run')  # committed before send
            return {'status': 'failed', 'error_code': 403} if chat == 'it-offline' else {
                'status': 'accepted', 'message_id': 12}
        with patch.object(notifications.TelegramAlerts, 'deliver', side_effect=deliver) as sender:
            notifications.run_once(self.store)
            notifications.run_once(self.store)
            self.assertEqual(sender.call_count, 3)
        self.assertEqual({r['recipient']: r['status'] for r in self.notification_rows()},
                         {'Group': 'accepted', 'IT': 'failed', 'Owner': 'accepted'})
        self.assertEqual(self.run_worker()['status'], 'idle')
        self.assertEqual(self.rows()[0]['attempts'], 1)
        self.eds.assert_not_called()

    def test_rate_limit_retries_are_bounded_and_do_not_resend_successful_recipient(self):
        self.configured_reports()
        self.accept()
        self.run_worker()
        with patch.object(notifications.TelegramAlerts, 'deliver', side_effect=lambda chat, text:
                          {'status': 'retry', 'retry_after': 30, 'error_code': 429} if chat == 'it-offline'
                          else {'status': 'accepted', 'message_id': 1}) as send:
            for _ in range(3):
                notifications.run_once(self.store)
                with self.store.connect() as conn:
                    conn.execute("UPDATE event_notifications SET next_attempt_at=clock_timestamp() WHERE status='pending'")
            notifications.run_once(self.store)
            self.assertEqual(send.call_count, 5)
        self.assertEqual(next(r for r in self.notification_rows() if r['recipient'] == 'IT')['attempts'], 3)
        self.assertEqual(next(r for r in self.notification_rows() if r['recipient'] == 'IT')['status'], 'failed')
        with self.store.connect() as conn:
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM notification_attempts').fetchone()['n'], 5)

    def test_notification_failure_after_send_is_uncertain_and_not_repeated(self):
        self.configured_reports()
        self.accept()
        self.run_worker()
        with self.store.connect() as conn:
            conn.execute('''CREATE OR REPLACE FUNCTION reject_ack() RETURNS trigger LANGUAGE plpgsql
                AS $$ BEGIN IF NEW.status='accepted' THEN RAISE EXCEPTION 'simulated DB outage'; END IF;
                RETURN NEW; END $$''')
            conn.execute('''CREATE TRIGGER no_ack BEFORE UPDATE ON event_notifications
                FOR EACH ROW EXECUTE FUNCTION reject_ack()''')
        with patch.object(notifications.TelegramAlerts, 'deliver', return_value={'status': 'accepted', 'message_id': 8}) as send:
            with self.assertRaises(Exception):
                notifications.run_once(self.store)
            self.assertEqual(send.call_count, 1)
            with self.store.connect() as conn:
                conn.execute('DROP TRIGGER no_ack ON event_notifications')
            notifications.run_once(self.store)
            self.assertEqual(send.call_count, 3)  # Remaining recipients, never repeat the uncertain one.
        self.assertEqual(sum(r['status'] == 'uncertain' for r in self.notification_rows()), 1)

    def test_outbox_failure_rolls_back_result_and_recovers_warning_not_success(self):
        self.accept()
        with patch.object(self.store, 'queue_reports', side_effect=[None, RuntimeError('outbox failed')]):
            with self.assertRaises(RuntimeError):
                self.run_worker()
        self.assertEqual(self.rows()[0]['status'], 'processing')
        self.assertEqual(self.notification_rows(), [])
        self.run_worker()
        self.assertEqual(self.rows()[0]['status'], 'needs_review')
        self.assertTrue(all('success NOT confirmed' in r['message'] for r in self.notification_rows()))

    def test_unverified_success_label_does_not_become_persisted_success_or_green_report(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        self.accept()
        with patch.object(index, 'process_event', return_value=index.response(200, 'stopped_and_unbound')):
            self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.assertTrue(all('✅' not in r['message'] for r in self.notification_rows()))

    def test_journal_outage_before_mutation_leaves_no_cloud_effect_and_saves_partial_evidence(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        original = self.store.record_step
        def audit(conn, row, kind, target, detail):
            if kind == 'action_intent':
                raise RuntimeError('journal failure')
            return original(conn, row, kind, target, detail)
        with self.targets('ecd-offline-one'), patch.object(self.store, 'record_step', side_effect=audit):
            self.accept()
            self.eds.return_value.describe_desktops_with_options.return_value.body.desktops = [
                SimpleNamespace(desktop_id='ecd-offline-one', desktop_status='Running')]
            self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.eds.return_value.stop_desktops_with_options.assert_not_called()
        self.assertEqual(self.rows()[0]['outcome']['observations']['ecd-offline-one']['state'], 'Running')

    def test_notification_lock_prevents_concurrent_senders(self):
        self.accept()
        self.run_worker()
        with self.store.connect() as conn, patch.object(notifications.TelegramAlerts, 'deliver') as send:
            conn.execute('SELECT pg_advisory_lock(%s)', (notifications.NOTIFICATION_LOCK,))
            self.assertEqual(notifications.run_once(self.store)['status'], 'busy')
            send.assert_not_called()

    def test_missing_telegram_configuration_is_durable_and_not_success(self):
        self.accept()
        self.run_worker()
        notifications.run_once(self.store)
        self.assertTrue(all(r['status'] == 'not_configured' for r in self.notification_rows()))

    def test_expired_event_and_identity_conflict_both_queue_warning_reports(self):
        self.accept()
        with self.store.connect() as conn:
            conn.execute('UPDATE camera_events SET deadline_at=clock_timestamp()')
        payload = dict(self.payload, schema_version=2, source_event_id='report-conflict')
        self.store.accept(payload, index.action_policy())
        self.store.accept(dict(payload, reported_at='changed'), index.action_policy())
        self.run_worker()
        messages = [r['message'] for r in self.notification_rows()]
        self.assertEqual(len(messages), 9)  # Expired, conflict, and original Dry Run.
        self.assertTrue(any('queue_deadline_exceeded' in m for m in messages))
        self.assertTrue(any('identity_conflict' in m for m in messages))

    def test_same_chat_destinations_share_one_report_and_snapshot_is_stable(self):
        os.environ.update(GOGOL_TELEGRAM_GROUP_ID='same-chat', GOGOL_TELEGRAM_OWNER_ID='same-chat',
                          GOGOL_TELEGRAM_ALI_ID='same-chat')
        self.accept()
        self.run_worker()
        os.environ['GOGOL_TELEGRAM_GROUP_ID'] = 'different-chat'
        reports = self.notification_rows()
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0]['chat_id'], 'same-chat')
        self.assertEqual(reports[0]['recipient'], 'Group/Owner/IT')

    def test_success_cannot_commit_without_durable_verification_journal(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        with self.targets('ecd-offline-one'):
            self.accept()
            with self.store.connect() as conn:
                conn.execute('SELECT pg_advisory_lock(%s)', (WORKER_LOCK,))
                row = self.store.claim(conn)
                with self.assertRaises(ValueError):
                    self.store.finish(conn, row, 'succeeded', dict(verified=True,
                        observations={'ecd-offline-one': {'state': 'Stopped', 'observed_at': 'synthetic'}}))
        self.assertEqual(self.rows()[0]['status'], 'processing')
        self.assertEqual(self.notification_rows(), [])

    def test_third_migration_preserves_history_without_broadcasting_old_results(self):
        self.accept()
        self.run_worker()
        with self.store.connect() as conn:
            conn.execute('DROP TABLE notification_attempts, event_notifications, event_steps')
            conn.execute('ALTER TABLE camera_events DROP COLUMN report_pending')
            before = conn.execute('SELECT * FROM camera_events').fetchone()
            conn.execute((Path(__file__).resolve().parents[1] /
                          'migrations/003_results_and_notifications.sql').read_text())
            after = conn.execute('SELECT * FROM camera_events').fetchone()
        self.assertEqual({key: after[key] for key in before}, before)
        self.assertFalse(after['report_pending'])
        self.assertEqual(self.run_worker()['status'], 'idle')
        self.assertEqual(self.notification_rows(), [])
