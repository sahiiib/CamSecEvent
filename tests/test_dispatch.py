import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'function'))
import dispatch
import index
import worker
from target_policy import REGIONS


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.enterContext(patch('socket.socket', side_effect=AssertionError('Network prohibited')))
        self.enterContext(patch.object(index, 'authenticate'))
        self.client = self.enterContext(patch.object(dispatch, 'Client'))
        self.enterContext(patch.object(worker, 'notify_once'))
        self.context = SimpleNamespace(credentials=SimpleNamespace(
            access_key_id='offline', access_key_secret='offline', security_token='offline'))

    def test_default_does_not_invoke_cloud(self):
        self.assertFalse(dispatch.wake_worker(self.context))
        self.client.assert_not_called()

    def test_sdk_uses_async_pinned_worker_and_bounded_no_retry(self):
        os.environ.update(EVENT_WORKER_FUNCTION='offline-worker', EVENT_WORKER_QUALIFIER='candidate')
        self.client.return_value.invoke_function_with_options.return_value.status_code = 202
        self.assertTrue(dispatch.wake_worker(self.context))
        name, request, headers, runtime = self.client.return_value.invoke_function_with_options.call_args.args
        self.assertEqual((name, request.qualifier), ('offline-worker', 'candidate'))
        self.assertEqual(json.loads(request.body.read()), {'kind': 'drain'})
        self.assertEqual(headers.x_fc_invocation_type, 'Async')
        self.assertFalse(runtime.autoretry)
        self.assertEqual((runtime.connect_timeout, runtime.read_timeout), (1000, 1000))

    def test_wake_failure_keeps_committed_receipt(self):
        payload = dict(schema_version=1, source='aqara_ifttt', camera='Gogol',
                       event_type='unknown_face_detected', reported_at='synthetic')
        with patch.object(index.EventStore, 'from_env') as store, \
             patch.object(index, 'wake_worker', side_effect=RuntimeError('unavailable')) as wake:
            store.return_value.accept.return_value = {'event_id': 'offline'}
            result = index.handler({'requestContext': {'http': {'method': 'POST'}},
                                    'body': json.dumps(payload)}, self.context)
            self.assertEqual(result['statusCode'], 202)
            store.return_value.accept.assert_called_once()
            wake.assert_called_once()

    def test_frankfurt_dispatch_leaves_eds_region_unchanged(self):
        os.environ.update(EVENT_WORKER_FUNCTION='offline-worker',
                          EVENT_WORKER_QUALIFIER='dry-run', EVENT_WORKER_REGION='eu-central-1')
        dispatch.wake_worker(self.context)
        config = self.client.call_args.args[0]
        self.assertEqual(config.region_id, 'eu-central-1')
        self.assertEqual(config.endpoint, 'fcv3.eu-central-1.aliyuncs.com')
        self.assertEqual(REGIONS, {'ap-southeast-1'})

    def test_invalid_region_never_constructs_client(self):
        os.environ.update(EVENT_WORKER_FUNCTION='offline-worker',
                          EVENT_WORKER_QUALIFIER='dry-run', EVENT_WORKER_REGION='evil.example/path')
        with self.assertRaises(ValueError):
            dispatch.wake_worker(self.context)
        self.client.assert_not_called()

    def test_failed_persistence_never_dispatches(self):
        with patch.object(index.EventStore, 'from_env', side_effect=RuntimeError('offline')), \
             patch.object(index, 'wake_worker') as wake:
            result = index.handler({'requestContext': {'http': {'method': 'POST'}},
                                    'body': '{"action":"stop-test-desktop","source":"gogol"}'}, None)
            self.assertEqual(result['statusCode'], 503)
            wake.assert_not_called()

    def test_worker_chains_only_after_processing(self):
        with patch.object(worker, 'run_once') as run, \
             patch.object(worker.EventStore, 'from_env'), patch.object(worker, 'wake_worker') as wake:
            run.return_value = {'status': 'dry_run', 'event_id': 'offline'}
            worker.handler({'kind': 'drain'}, self.context)
            wake.assert_called_once()
            wake.reset_mock()
            for status in ('busy', 'idle'):
                run.return_value = {'status': status}
                worker.handler({'triggerTime': 'synthetic'}, self.context)
                wake.assert_not_called()

    def test_long_processing_defers_notifications_but_next_timer_drains(self):
        with patch.object(worker, 'run_once', return_value={'status': 'needs_review', 'event_id': 'offline'}), \
             patch.object(worker.EventStore, 'from_env'), patch.object(worker, 'wake_worker'), \
             patch.object(worker, 'notify_once') as notify, \
             patch.object(worker.time, 'monotonic', side_effect=[0, 125]):
            worker.handler({'kind': 'drain'}, self.context)
            notify.assert_not_called()
        with patch.object(worker, 'run_once', return_value={'status': 'idle'}), \
             patch.object(worker.EventStore, 'from_env'), \
             patch.object(worker, 'notify_once') as notify, \
             patch.object(worker.time, 'monotonic', side_effect=[0, 1]):
            worker.handler({'triggerTime': 'synthetic'}, self.context)
            notify.assert_called_once()
