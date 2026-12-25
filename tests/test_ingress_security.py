"""Actual auth boundary; no DB, EDS, Telegram or network access."""
from datetime import datetime, timedelta, timezone
import base64
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'function'))
import index

TOKEN = 'x' * 48


class IngressTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket', side_effect=AssertionError('Network prohibited')))
        self.enterContext(patch.dict(os.environ, {'CAMSEC_WEBHOOK_TOKEN': TOKEN}, clear=True))
        self.store = self.enterContext(patch.object(index.EventStore, 'from_env'))
        self.store.return_value.accept.return_value = {'event_id': 'offline'}
        self.wake = self.enterContext(patch.object(index, 'wake_worker'))
        self.eds = self.enterContext(patch.object(index, 'EcdClient'))
        self.alerts = self.enterContext(patch.object(index, 'TelegramAlerts'))

    def request(self, headers=None):
        return {'requestContext': {'http': {'method': 'POST'}},
                'headers': {'authorization': 'Bearer ' + TOKEN} if headers is None else headers,
                'body': json.dumps({'action': 'stop-test-desktop', 'source': 'gogol'})}

    def test_missing_duplicate_wrong_and_malformed_auth_have_no_side_effects(self):
        for headers in ({}, [], {'Authorization': 'Bearer ' + 'z'*48},
                        {'authorization': 'Bearer ' + TOKEN, 'Authorization': 'Bearer '+TOKEN},
                        {'authorization': ['Bearer '+TOKEN]}, {'authorization': 'Basic '+TOKEN},
                        {'authorization': 'Bearer é'}, {'authorization': 'Bearer '+TOKEN+'\n'}):
            with self.subTest(headers=headers):
                result = index.handler(self.request(headers), None)
                self.assertEqual(result['statusCode'], 401)
                self.assertNotIn(TOKEN, result['body'])
        for mock in (self.store, self.wake, self.eds, self.alerts):
            mock.assert_not_called()

    def test_valid_case_insensitive_header_only_accepts_receipt(self):
        self.assertEqual(index.handler(self.request({'Authorization':'Bearer '+TOKEN}), None)['statusCode'],202)
        self.store.return_value.accept.assert_called_once()
        self.eds.assert_not_called()
        self.alerts.assert_not_called()

    def test_missing_secret_fails_closed(self):
        for secret in ('', 'short', 'x'*257):
            with patch.dict(os.environ, CAMSEC_WEBHOOK_TOKEN=secret):
                self.assertEqual(index.handler(self.request(), None)['statusCode'],503)
        self.store.assert_not_called()

    def test_rotation_is_bounded_and_expired_old_token_is_rejected(self):
        old = 'y'*48
        with patch.dict(os.environ, CAMSEC_WEBHOOK_PREVIOUS_TOKEN=old,
                        CAMSEC_WEBHOOK_PREVIOUS_UNTIL=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat()):
            self.assertEqual(index.handler(self.request({'authorization':'Bearer '+old}),None)['statusCode'],202)
            self.assertEqual(index.handler(self.request(),None)['statusCode'],202)
            os.environ['CAMSEC_WEBHOOK_PREVIOUS_UNTIL']=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat()
            self.assertEqual(index.handler(self.request({'authorization':'Bearer '+old}),None)['statusCode'],401)
            self.assertEqual(index.handler(self.request(),None)['statusCode'],202)

    def test_unbounded_rotation_is_invalid(self):
        with patch.dict(os.environ, CAMSEC_WEBHOOK_PREVIOUS_TOKEN='y'*48,
                        CAMSEC_WEBHOOK_PREVIOUS_UNTIL=(datetime.now(timezone.utc)+timedelta(hours=2)).isoformat()):
            self.assertEqual(index.handler(self.request(),None)['statusCode'],503)
        self.store.assert_not_called()

    def test_oversized_plain_and_base64_payloads_rejected_before_persistence(self):
        for encoded in (False, True):
            req = self.request()
            body = b'x'*16385
            req.update(body=base64.b64encode(body).decode() if encoded else body.decode(), isBase64Encoded=encoded)
            self.assertEqual(index.handler(req,None)['statusCode'],413)
        self.store.assert_not_called()

    def test_authentication_precedes_body_and_setup_processing(self):
        req=self.request({})
        for body in ('not json', json.dumps({'action':'telegram-setup','source':'gogol'})):
            req['body']=body
            self.assertEqual(index.handler(req,None)['statusCode'],401)
        self.alerts.assert_not_called()
