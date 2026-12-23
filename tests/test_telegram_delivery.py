from io import BytesIO
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'function'))
from telegram_alerts import TelegramAlerts
from reporting import render_report


class TelegramDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {'GOGOL_TELEGRAM_BOT_TOKEN': 'offline-secret'}, clear=True))
        self.enterContext(patch('socket.socket', side_effect=AssertionError('Network prohibited')))
        self.urlopen = self.enterContext(patch('telegram_alerts.urlopen'))

    def respond(self, data):
        self.urlopen.return_value = BytesIO(json.dumps(data).encode())
        return TelegramAlerts().deliver('offline-chat', 'report')

    def test_acceptance_requires_message_id_and_does_not_claim_read_receipt(self):
        self.assertEqual(self.respond({'ok': True, 'result': {'message_id': 7}}),
                         {'status': 'accepted', 'message_id': 7})
        request = self.urlopen.call_args.args[0]
        self.assertEqual(json.loads(request.data), {'chat_id': 'offline-chat', 'text': 'report'})
        self.assertEqual(self.urlopen.call_args.kwargs['timeout'], 3)

    def test_ok_without_message_id_is_uncertain(self):
        for result in (None, {}, {'message_id': True}):
            self.assertEqual(self.respond({'ok': True, 'result': result})['status'], 'uncertain')

    def test_known_rate_limit_is_retryable_with_bounded_retry_after(self):
        result = self.respond({'ok': False, 'error_code': 429, 'parameters': {'retry_after': 9000}})
        self.assertEqual((result['status'], result['retry_after']), ('retry', 3600))

    def test_permanent_failure_and_http_error_keep_only_sanitized_code(self):
        self.urlopen.side_effect = HTTPError('https://example.invalid/offline-secret', 403, 'blocked', {},
                                            BytesIO(b'{"ok":false,"error_code":403,"description":"secret text"}'))
        result = TelegramAlerts().deliver('offline-chat', 'report')
        self.assertEqual(result['status'], 'failed')
        self.assertNotIn('secret', str(result))

    def test_network_timeout_is_uncertain_never_automatic_retry(self):
        self.urlopen.side_effect = TimeoutError('https://example.invalid/offline-secret')
        self.assertEqual(TelegramAlerts().deliver('offline-chat', 'report'),
                         {'status': 'uncertain', 'error_type': 'TimeoutError'})

    def test_invalid_json_and_unexpected_shapes_are_uncertain(self):
        self.urlopen.return_value = BytesIO(b'not JSON')
        self.assertEqual(TelegramAlerts().deliver('offline-chat', 'report')['status'], 'uncertain')
        for data in (None, [], {'ok': False}, {'ok': False, 'error_code': '429'}):
            self.assertEqual(self.respond(data)['status'], 'uncertain')

    def test_missing_configuration_never_opens_network(self):
        os.environ.clear()
        self.assertEqual(TelegramAlerts().deliver('offline-chat', 'report')['status'], 'not_configured')
        os.environ['GOGOL_TELEGRAM_BOT_TOKEN'] = 'offline-secret'
        self.assertEqual(TelegramAlerts().deliver(None, 'report')['status'], 'not_configured')
        self.urlopen.assert_not_called()

    def test_report_is_bounded_plain_text_and_success_label_alone_is_not_green(self):
        now = datetime.now(timezone.utc)
        row = dict(event_id='offline', attempt_id='offline-attempt', received_at=now, finished_at=now,
                   status='succeeded', action_policy=dict(primary='one', secondary='two', stop=True, unbind=True),
                   outcome={'status': 'stopped_and_unbound', 'observations': {'one': {
                       'name': 'large name\nINJECT' + '😀' * 3000, 'users': ['u' * 100] * 100,
                       'management_flags': [], 'state': 'Stopped', 'observed_at': now.isoformat()}}})
        report = render_report(row, 100)
        self.assertIn('success NOT confirmed', report)
        self.assertNotIn('✅', report)
        self.assertNotIn('\nINJECT', report)
        self.assertLessEqual(len(report.encode('utf-16-le')) // 2, 3800)
