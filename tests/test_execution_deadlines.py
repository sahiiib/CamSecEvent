"""Virtual clocks + isolated PostgreSQL; no live EDS, network or deliberate wall-clock sleeps."""
from copy import deepcopy
from pathlib import Path
import os
import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'function'))
import execution_budget as timing
import eds_processing as eds
import worker
import index
import test_event_queue as queue
from event_store import WORKER_LOCK
from test_eds_evidence import desktop


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket', side_effect=AssertionError('Network prohibited')))
        self.now = 0
        self.enterContext(patch.object(timing.time, 'monotonic', side_effect=lambda: self.now))

    def test_queue_time_counts_and_refresh_never_adds_budget(self):
        b = timing.ExecutionBudget(80)  # Already spent 100 of the original 180 seconds.
        self.assertEqual(b.remaining(), 70)
        self.now = 20
        b.constrain(180)  # Stale sample or DB wall clock moving backwards.
        self.assertEqual(b.remaining(), 50)
        b.constrain(25)
        self.assertEqual(b.remaining(), 15)

    def test_rpc_roundtrip_time_cannot_extend_database_deadline(self):
        b = timing.ExecutionBudget(180)
        self.now = 10
        with self.assertRaises(timing.BudgetExpired):
            b.constrain(20, sampled_at=0)

    def test_90_130_150_180_boundaries(self):
        b = timing.ExecutionBudget(180)
        self.now = 90
        b.check(5)  # Old 90s polling cap no longer cuts this short.
        for t in (130, 150, 180):
            self.now = t
            with self.assertRaises(timing.BudgetExpired) as error:
                b.check()
            self.assertEqual(error.exception.reason, 'worker_budget_exhausted')

    def test_exact_reserve_and_request_boundary_are_closed(self):
        for remaining in (0, 10, 15):
            with self.subTest(remaining=remaining), self.assertRaises(timing.BudgetExpired):
                timing.ExecutionBudget(remaining).options()
        self.assertIsNotNone(timing.ExecutionBudget(16).options())

    def test_startup_time_is_included(self):
        self.now = 125
        b = timing.ExecutionBudget(180, started=0)
        self.assertEqual(b.remaining(), 5)
        with self.assertRaises(timing.BudgetExpired):
            b.options()

    def test_sdk_has_explicit_no_retry_timeouts_and_no_call_without_budget(self):
        client = Mock()
        b = timing.ExecutionBudget(180)
        bounded = timing.BoundedEDS(client, b)
        client.stop_desktops_with_options.side_effect = TimeoutError('private SDK detail')
        with self.assertRaises(TimeoutError):
            bounded.stop_desktops('request')
        client.stop_desktops_with_options.assert_called_once()
        options = client.stop_desktops_with_options.call_args.args[1]
        self.assertFalse(options.autoretry)
        self.assertEqual(options.max_attempts, 1)
        self.assertEqual(options.connect_timeout + options.read_timeout, 5000)
        self.now = 126
        with self.assertRaises(timing.BudgetExpired):
            bounded.describe_desktops('request')
        client.describe_desktops_with_options.assert_not_called()

    def test_late_stopped_response_preserves_observation_without_success(self):
        client, trace = Mock(), []
        b = timing.ExecutionBudget(20)
        def describe(request):
            self.now = 11
            return NS(body=NS(desktops=[desktop()]))
        client.describe_desktops.side_effect = describe
        with self.assertRaises(timing.BudgetExpired):
            eds.reconcile(client, ['one'], b.check, lambda *args: trace.append(deepcopy(args)), budget=b)
        self.assertIn('observation', [s[0] for s in trace])
        self.assertNotIn('verification_complete', [s[0] for s in trace])
        client.stop_desktops.assert_not_called()

    def test_low_budget_after_intent_is_recorded_not_sent(self):
        b = timing.ExecutionBudget(20)
        raw, trace = Mock(), []
        raw.describe_desktops_with_options.return_value = NS(body=NS(desktops=[desktop(state='Running')]))
        def audit(kind, target, detail):
            trace.append((kind, target, deepcopy(detail)))
            if kind == 'action_intent':
                self.now = 6  # Not expired, but less than five seconds for SDK call.
        with self.assertRaises(timing.BudgetExpired):
            eds.reconcile(timing.BoundedEDS(raw, b), ['one'], b.check, audit, budget=b)
        raw.stop_desktops_with_options.assert_not_called()
        self.assertEqual(trace[-1][2]['status'], 'not_sent')

    def test_delayed_stopping_and_updating_never_repeat_stop(self):
        client, trace = Mock(), []
        b = timing.ExecutionBudget(180)
        def describe(request):
            state = 'Running' if self.now == 0 else 'FotaUpdating' if self.now >= 90 else 'Stopping'
            return NS(body=NS(desktops=[desktop(state=state)]))
        client.describe_desktops.side_effect = describe
        with patch.object(eds.time, 'sleep', side_effect=lambda n: setattr(self, 'now', self.now+n)):
            with self.assertRaises(timing.BudgetExpired):
                eds.reconcile(client, ['one'], b.check, lambda *args: trace.append(args), budget=b)
        client.stop_desktops.assert_called_once()
        self.assertNotIn('verification_complete', [s[0] for s in trace])


@unittest.skipUnless(queue.DSN, 'Use isolated local PostgreSQL runner')
class DeadlineStoreTests(unittest.TestCase):
    setUp = queue.QueueTests.setUp
    publish = queue.QueueTests.publish
    accept = queue.QueueTests.accept
    rows = queue.QueueTests.rows
    run_worker = queue.QueueTests.run_worker
    notification_rows = queue.QueueTests.notification_rows
    configured_reports = queue.QueueTests.configured_reports

    def test_near_deadline_queue_is_expired_without_cloud_call(self):
        self.accept()
        with self.store.connect() as conn:
            conn.execute("UPDATE camera_events SET deadline_at=clock_timestamp()+interval '5 seconds'")
        self.assertEqual(self.run_worker()['status'], 'idle')
        self.assertEqual(self.rows()[0]['outcome']['status'], 'queue_budget_exhausted')
        self.eds.assert_not_called()

    def test_queue_leaves_insufficient_time_for_sdk_request(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        self.accept()
        with self.store.connect() as conn:
            conn.execute("UPDATE camera_events SET deadline_at=clock_timestamp()+interval '14 seconds'")
        self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.eds.assert_not_called()

    def test_mutation_timeout_followed_by_read_failure_stays_uncertain(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        self.accept()
        client = self.eds.return_value
        client.describe_desktops_with_options.side_effect = [
            NS(body=NS(desktops=[desktop('ecd-offline-one', 'Running')])), TimeoutError('private')]
        client.stop_desktops_with_options.side_effect = TimeoutError('private')
        with patch.object(eds.time, 'sleep'):
            self.assertEqual(self.run_worker()['status'], 'needs_review')
        row = self.rows()[0]
        self.assertEqual(row['outcome']['actions'][0]['status'], 'uncertain')
        self.assertFalse(row['outcome']['verified'])
        self.assertNotIn('private', str(row['outcome']))
        self.assertEqual(self.run_worker()['status'], 'idle')
        client.stop_desktops_with_options.assert_called_once()

    def test_timeout_may_be_confirmed_by_fresh_on_time_observation_only(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        self.accept()
        client = self.eds.return_value
        client.describe_desktops_with_options.side_effect = [
            NS(body=NS(desktops=[desktop('ecd-offline-one', 'Running')])),
            NS(body=NS(desktops=[desktop('ecd-offline-one')]))]
        client.stop_desktops_with_options.side_effect = TimeoutError()
        with patch.object(eds.time, 'sleep'):
            self.assertEqual(self.run_worker()['status'], 'succeeded')
        row = self.rows()[0]
        self.assertEqual(row['outcome']['actions'][0]['status'], 'uncertain')
        self.assertTrue(row['outcome']['deadline_met'])
        client.stop_desktops_with_options.assert_called_once()

    def test_crash_after_durable_intent_is_reviewed_never_replayed(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        self.accept()
        with self.store.connect() as conn:
            conn.execute('SELECT pg_advisory_lock(%s)', (WORKER_LOCK,))
            row = self.store.claim(conn)
            self.store.record_step(conn, row, 'action_intent', 'ecd-offline-one',
                                   dict(kind='stop', target='ecd-offline-one', status='intent'))
        self.assertEqual(self.run_worker()['status'], 'idle')
        result = self.rows()[0]['outcome']
        self.assertEqual(result['status'], 'worker_interrupted')
        self.assertEqual(result['actions'][0]['status'], 'uncertain')
        self.assertEqual(result['actions'][0]['reason'], 'action_result_missing')
        self.eds.assert_not_called()

    def test_final_atomic_deadline_gate_downgrades_success_and_report(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        self.configured_reports()
        self.accept()
        self.eds.return_value.describe_desktops_with_options.return_value = NS(
            body=NS(desktops=[desktop('ecd-offline-one')]))
        complete = self.store.complete_outcome
        def delay_finish(conn, row, outcome):
            result = complete(conn, row, outcome)
            if row['status'] == 'processing':
                conn.execute('UPDATE camera_events SET deadline_at=clock_timestamp()')
            return result
        with patch.object(self.store, 'complete_outcome', side_effect=delay_finish):
            self.assertEqual(self.run_worker()['status'], 'needs_review')
        row = self.rows()[0]
        self.assertEqual(row['outcome']['status'], 'result_deadline_exceeded')
        self.assertFalse(row['outcome']['verified'])
        self.assertFalse(row['outcome']['deadline_met'])
        self.assertTrue(row['outcome']['late_observation'])
        self.assertTrue(all('✅' not in r['message'] for r in self.notification_rows()))
        self.assertEqual(self.run_worker()['status'], 'idle')

    def test_partial_multi_target_result_cannot_be_aggregate_success(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        self.publish(['ecd-offline-one', 'ecd-offline-two'])
        self.accept()
        self.eds.return_value.describe_desktops_with_options.return_value = NS(
            body=NS(desktops=[desktop('ecd-offline-one'), desktop('ecd-offline-two', 'FotaUpdating')]))
        with patch.object(eds, 'POLL_SECONDS', 0):
            self.assertEqual(self.run_worker()['status'], 'needs_review')
        outcome = self.rows()[0]['outcome']
        self.assertEqual(outcome['results']['ecd-offline-one'], 'stopped_confirmed')
        self.assertEqual(outcome['results']['ecd-offline-two'], 'unconfirmed')
        self.assertFalse(outcome['verified'])
        self.eds.return_value.stop_desktops_with_options.assert_not_called()

    def test_later_safe_recovery_does_not_rewrite_expired_outcome(self):
        self.accept()
        with self.store.connect() as conn:
            conn.execute('UPDATE camera_events SET deadline_at=clock_timestamp()')
        self.run_worker()
        before = self.rows()[0]
        self.publish(['ecd-offline-two'])
        self.assertEqual(self.run_worker()['status'], 'idle')
        self.assertEqual(self.rows()[0], before)
        self.eds.assert_not_called()

    def test_final_write_failure_after_stop_is_not_replayed_or_reported_success(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        self.accept()
        client = self.eds.return_value
        client.describe_desktops_with_options.side_effect = [
            NS(body=NS(desktops=[desktop('ecd-offline-one', 'Running')])),
            NS(body=NS(desktops=[desktop('ecd-offline-one')]))]
        with patch.object(eds.time, 'sleep'), \
             patch.object(self.store, 'finish', side_effect=RuntimeError('simulated DB failure')):
            with self.assertRaises(RuntimeError):
                self.run_worker()
        self.assertEqual(self.rows()[0]['status'], 'processing')
        self.assertEqual(self.run_worker()['status'], 'idle')
        row = self.rows()[0]
        self.assertEqual(row['status'], 'needs_review')
        self.assertFalse(row['outcome']['verified'])
        self.assertEqual(row['outcome']['observations']['ecd-offline-one']['state'], 'Stopped')
        client.stop_desktops_with_options.assert_called_once()

    def test_deadline_after_first_stop_preserves_ack_and_blocks_second_target(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        self.publish(['ecd-offline-one', 'ecd-offline-two'])
        self.accept()
        client = self.eds.return_value
        client.describe_desktops_with_options.return_value = NS(body=NS(desktops=[
            desktop(t, 'Running') for t in ('ecd-offline-one', 'ecd-offline-two')]))
        def stop(request, options):
            with self.store.connect() as conn:
                conn.execute('UPDATE camera_events SET deadline_at=clock_timestamp()')
            return NS(body=NS(request_id='offline-accepted'))
        client.stop_desktops_with_options.side_effect = stop
        self.assertEqual(self.run_worker()['status'], 'needs_review')
        client.stop_desktops_with_options.assert_called_once()
        action = self.rows()[0]['outcome']['actions'][0]
        self.assertEqual(action['target'], 'ecd-offline-one')
        self.assertEqual(action['status'], 'accepted')
        self.assertEqual(self.rows()[0]['outcome']['status'], 'processing_deadline_exceeded')

    def test_lost_ownership_is_distinct_from_deadline_expiry(self):
        self.accept()
        with self.store.connect() as conn:
            conn.execute('SELECT pg_advisory_lock(%s)', (WORKER_LOCK,))
            row = self.store.claim(conn)
            conn.execute("UPDATE camera_events SET status='needs_review'")
            with self.assertRaises(timing.BudgetExpired) as error:
                self.store.guard(conn, row)
            self.assertEqual(error.exception.reason, 'work_ownership_lost')
            with self.assertRaises(RuntimeError):
                self.store.finish(conn, row, 'dry_run', {})
