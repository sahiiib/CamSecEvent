"""Offline contract tests: clients mocked and sockets prohibited."""
import base64
import importlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'function'))
import index


class DirectEventTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        importlib.reload(index)
        self.enterContext(patch('socket.socket', side_effect=AssertionError('Network prohibited')))
        self.enterContext(patch.object(index, 'authenticate'))
        self.alerts = self.enterContext(patch.object(index, 'TelegramAlerts'))
        self.client = self.enterContext(patch.object(index, 'EcdClient'))
        self.store = self.enterContext(patch.object(index.EventStore, 'from_env')).return_value
        self.store.accept.return_value = {'event_id': 'offline-receipt'}
        self.payload = dict(schema_version=1, source='aqara_ifttt', camera='Gogol',
                            event_type='unknown_face_detected', reported_at='December 16, 2026 at 02:39PM')

    def envelope(self, payload):
        return {'requestContext': {'http': {'method': 'POST'}}, 'body': json.dumps(payload)}

    def invoke(self, event):
        result = index.handler(event, SimpleNamespace(credentials=SimpleNamespace(
            access_key_id='offline', access_key_secret='offline', security_token='offline')))
        return result['statusCode'], json.loads(result['body'])

    def test_acceptance_preserves_event_and_date_text(self):
        for date in (self.payload['reported_at'], '2026-12-16T10:39:00Z',
                     '۱۶ دسامبر ۲۰۲۶', ' date "quoted" ', 'x', 'x' * 128):
            with self.subTest(date=date):
                payload = dict(self.payload, reported_at=date)
                status, body = self.invoke(self.envelope(payload))
                self.assertEqual((status, body['status']), (202, 'accepted'))
                self.assertEqual(self.store.accept.call_args.args[0], payload)
        self.client.assert_not_called()

    def test_serialized_wrapper_with_base64_body(self):
        event = self.envelope(self.payload)
        event['body'] = base64.b64encode(event['body'].encode()).decode()
        event['isBase64Encoded'] = True
        status, body = self.invoke(json.dumps(event).encode())
        self.assertEqual(status, 202)
        self.assertEqual(self.store.accept.call_args.args[0], self.payload)
        self.client.assert_not_called()

    def test_invalid_schema_has_no_side_effects_even_with_actions_enabled(self):
        os.environ.update(EDS_STOP_ENABLED='true', EDS_UNBIND_ENABLED='true')
        cases = [None, [], 'event', 1, True]
        cases += [{k: v for k, v in self.payload.items() if k != field} for field in self.payload]
        for field, values in {
            'schema_version': [0, 2, True, '1', 1.0, None],
            'source': ['n8n', 'AQARA_IFTTT', None],
            'camera': ['Other', 'gogol', [], None],
            'event_type': ['known_face_detected', 'motion_detected', None],
            'reported_at': [None, 1, [], '', '  ', '{{Date}}', 'x{{Date}}', 'a\nb', 'a\x00b', 'x' * 129],
        }.items():
            cases += [dict(self.payload, **{field: value}) for value in values]
        for field in ('desktop_id', 'action', 'test', 'expected_event', 'extra'):
            cases.append(dict(self.payload, **{field: 'untrusted'}))
        for payload in cases:
            with self.subTest(payload=payload):
                status, body = self.invoke(self.envelope(payload))
                self.assertEqual((status, body['status']), (400, 'invalid_event'))
                self.assertNotIn('untrusted', json.dumps(body))
        self.store.accept.assert_not_called()
        self.alerts.assert_not_called()
        self.client.assert_not_called()

    def test_old_ifttt_body_is_rejected(self):
        payload = dict(source='aqara_ifttt', camera='Gogol', ifttt_trigger='camera_detects_motion',
                       expected_event='unknown_face_detected', reported_at='{{Date}}')
        status, body = self.invoke(self.envelope(payload))
        self.assertEqual((status, body['status']), (400, 'invalid_event'))
        self.alerts.assert_not_called()
        self.client.assert_not_called()

    def test_bad_transport_and_duplicate_json_keys(self):
        event = self.envelope(self.payload)
        cases = [None, {}, [], '{', dict(event, body='{'), dict(event, body=self.payload),
                 dict(event, body='{"schema_version":1,"schema_version":1}'),
                 dict(event, body='{"action":"stop-test-desktop","source":"gogol","source":"gogol"}'),
                 dict(event, body='!invalid-base64!', isBase64Encoded=True),
                 dict(event, body='/w==', isBase64Encoded=True), '{"body":"{}","body":"{}"}']
        for bad in cases:
            with self.subTest(event=bad):
                status, body = self.invoke(bad)
                self.assertEqual((status, body['status']), (400, 'invalid_request'))
        self.alerts.assert_not_called()
        self.client.assert_not_called()

    def test_non_post_is_rejected(self):
        event = self.envelope(self.payload)
        event['requestContext']['http']['method'] = 'GET'
        self.assertEqual(self.invoke(event)[0], 405)
        self.alerts.assert_not_called()
        self.client.assert_not_called()

    def test_exact_legacy_command_still_works(self):
        status, body = self.invoke(self.envelope(dict(action='stop-test-desktop', source='gogol')))
        self.assertEqual((status, body['status']), (202, 'accepted'))
        self.assertNotIn('event', body)
        self.client.assert_not_called()

    def test_setup_commands_still_gated(self):
        for action in ('telegram-test', 'telegram-setup'):
            status, body = self.invoke(self.envelope(dict(action=action, source='gogol')))
            self.assertEqual((status, body['status']), (403, 'setup_disabled'))
        self.alerts.assert_not_called()
        self.client.assert_not_called()

    def test_storage_failure_does_not_acknowledge_or_act(self):
        self.store.accept.side_effect = RuntimeError('private DSN must not escape')
        status, body = self.invoke(self.envelope(self.payload))
        self.assertEqual((status, body['status']), (503, 'event_store_unavailable'))
        self.assertNotIn('private', json.dumps(body))
        self.alerts.assert_not_called()
        self.client.assert_not_called()

    def test_actions_enabled_still_only_persists(self):
        os.environ.update(EDS_STOP_ENABLED='true', EDS_UNBIND_ENABLED='true')
        self.assertEqual(self.invoke(self.envelope(self.payload))[0], 202)
        self.assertEqual(self.store.accept.call_args.args, (self.payload,))  # Policy is resolved by the store, never the caller.
        self.alerts.assert_not_called()
        self.client.assert_not_called()

    def test_v2_requires_stable_source_identity_and_preserves_it(self):
        for identity in ('a', 'camera-1:2026.12_event', 'a' * 128):
            payload = dict(self.payload, schema_version=2, source_event_id=identity)
            self.assertEqual(self.invoke(self.envelope(payload))[0], 202)
            self.assertEqual(self.store.accept.call_args.args[0], payload)

    def test_invalid_v2_identity_and_v1_identity_extension_rejected(self):
        for identity in (None, 1, True, [], '', 'a' * 129, '{{Date}}', 'two words', 'خط', 'a\nb'):
            payload = dict(self.payload, schema_version=2, source_event_id=identity)
            self.assertEqual(self.invoke(self.envelope(payload))[0], 400)
        self.assertEqual(self.invoke(self.envelope(dict(self.payload, source_event_id='a')))[0], 400)
        self.store.accept.assert_not_called()

    def test_conflict_receipt_is_409_and_never_wakes_worker(self):
        self.store.accept.return_value = dict(event_id='offline', disposition='identity_conflict',
                                            canonical_event_id='original')
        with patch.object(index, 'wake_worker') as wake:
            status, body = self.invoke(self.envelope(self.payload))
            self.assertEqual((status, body['status']), (409, 'event_identity_conflict'))
            wake.assert_not_called()


if __name__ == '__main__':
    unittest.main()
