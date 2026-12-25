import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'function'))
import database_preflight as probe


class DatabasePreflightTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, dict(EDS_STOP_ENABLED='false',
            EDS_UNBIND_ENABLED='false', GOGOL_TELEGRAM_SETUP_ENABLED='false',
            DATABASE_EXPECTED_ROLE='camsec_intake',
            EVENT_DATABASE_URL='host=db.internal hostaddr=10.0.0.9 port=5433 dbname=camsecevent user=camsec_intake sslmode=verify-full sslrootcert=/private/ca.pem',
            EVENT_WORKER_FUNCTION='gogol-event-worker-dry-run', EVENT_WORKER_REGION='eu-central-1',
            EVENT_WORKER_QUALIFIER='dry-run',CAMSEC_WEBHOOK_TOKEN='x'*48), clear=True))
        self.enterContext(patch('socket.socket', side_effect=AssertionError('Network prohibited')))
        self.store = self.enterContext(patch.object(probe.EventStore, 'from_env'))
        self.conn = self.store.return_value.connect.return_value.__enter__.return_value
        self.row = dict(role='camsec_intake', database='camsecevent', tls=True,
            tls_version='TLSv1.3', can_read=True, can_insert=True, can_update=False,
            can_delete=False, can_create=False, event_count=0,policy_read=True,unsafe_policy_access=False)
        self.conn.execute.return_value.fetchone.return_value = self.row

    def test_read_only_success_without_event_processing(self):
        result = probe.handler({'kind': 'database_preflight'}, None)
        self.assertEqual(result['status'], 'database_preflight_ok')
        queries = [c.args[0] for c in self.conn.execute.call_args_list]
        self.assertEqual(queries[0], 'SET TRANSACTION READ ONLY')
        self.assertTrue(queries[1].startswith('SELECT'))
        self.assertEqual(len(queries), 2)

    def test_invalid_request_or_flags_do_not_connect(self):
        for request in ({'requestContext': {}, 'kind': 'database_preflight'}, {'kind': 'drain'}):
            with self.assertRaises(ValueError):
                probe.handler(request, None)
        for key in ('EDS_STOP_ENABLED', 'EDS_UNBIND_ENABLED', 'GOGOL_TELEGRAM_SETUP_ENABLED'):
            with patch.dict(os.environ, {key: 'true'}):
                with self.assertRaises(ValueError):
                    probe.handler({'kind': 'database_preflight'}, None)
        self.store.assert_not_called()

    def test_wrong_database_role_tls_or_privileges_fail(self):
        for key, value in [('database', 'other'), ('role', 'postgres'), ('tls', False),
                           ('can_read', False), ('can_delete', True), ('can_create', True),
                           ('can_insert', False), ('can_update', True), ('policy_read', False), ('unsafe_policy_access',True), ('tls_version','TLSv1.1')]:
            with patch.dict(self.row, {key: value}):
                with self.assertRaises(RuntimeError):
                    probe.handler({'kind': 'database_preflight'}, None)

    def test_worker_privileges(self):
        os.environ['DATABASE_EXPECTED_ROLE'] = 'camsec_worker'
        os.environ['EVENT_DATABASE_URL']=os.environ['EVENT_DATABASE_URL'].replace('user=camsec_intake','user=camsec_worker')
        self.row.update(role='camsec_worker', can_insert=False, can_update=True)
        self.assertEqual(probe.handler('{"kind":"database_preflight"}', None)['role'], 'camsec_worker')
