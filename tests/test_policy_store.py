"""Versioned policy acceptance and concurrency tests on isolated local PostgreSQL."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg import sql
import test_event_queue as queue
import index
from target_policy import mutation_fence, require_current, POLICY_LOCK, PolicyChanged, validate, InvalidPolicy


@unittest.skipUnless(queue.DSN, 'Use the isolated local PostgreSQL runner')
class PolicyStoreTests(unittest.TestCase):
    setUp = queue.QueueTests.setUp
    publish = queue.QueueTests.publish
    accept = queue.QueueTests.accept
    rows = queue.QueueTests.rows
    run_worker = queue.QueueTests.run_worker

    def doc(self, **changes):
        document = dict(schema_version=1, region='ap-southeast-1', targets=['ecd-offline-one'],
                        stop=True, unbind=False)
        return dict(document, **changes)

    def test_policy_update_changes_next_receipt_without_code_or_environment_change(self):
        self.store.accept(self.payload)
        old = self.rows()[0]['action_policy']
        self.assertEqual(self.run_worker()['status'], 'dry_run')
        new = self.publish(['ecd-offline-two'])
        self.store.accept(self.payload)
        self.assertEqual(self.run_worker()['status'], 'dry_run')
        rows = self.rows()
        self.assertEqual(rows[0]['action_policy'], old)
        self.assertEqual(rows[1]['action_policy']['revision'], new)
        self.assertEqual(rows[1]['action_policy']['targets'], ['ecd-offline-two'])
        self.eds.assert_not_called()

    def test_fourth_migration_preserves_receipts_and_does_not_seed_live_policy(self):
        self.store.accept(self.payload)
        self.run_worker()
        before = self.rows()
        with self.store.connect() as conn:
            conn.execute('DROP TABLE target_policy_active, target_policy_revisions CASCADE')
            conn.execute('DROP FUNCTION publish_target_policy(jsonb,bigint,text)')
            migration = Path(__file__).resolve().parents[1] / 'migrations/004_target_policies.sql'
            conn.execute(migration.read_text())
            self.assertIsNone(conn.execute('SELECT * FROM target_policy_active').fetchone())
        self.assertEqual(self.rows(), before)
        self.eds.assert_not_called()

    def test_missing_configuration_receipt_archived_and_never_calls_eds(self):
        with self.store.connect() as conn:
            conn.execute('DELETE FROM target_policy_active')
        receipt = self.store.accept(self.payload)
        self.assertEqual(receipt['disposition'], 'queued')
        self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.assertEqual(self.rows()[0]['outcome']['status'], 'target_policy_unavailable')
        self.eds.assert_not_called()

    def test_invalid_configuration_does_not_fall_back_to_old_env(self):
        os.environ.update(EDS_PRIMARY_DESKTOP_ID='ecd-not-allowed', EDS_STOP_ENABLED='true')
        with self.store.connect() as conn:
            # Simulate corruption by the migration owner, not an authorized writer.
            conn.execute("UPDATE target_policy_revisions SET document='{}'")
        self.store.accept(self.payload)
        self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.eds.assert_not_called()

    def test_intake_snapshots_revision_and_gates_and_not_webhook_targets(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        rev = self.publish(['ecd-offline-one', 'ecd-offline-two'])
        self.store.accept(self.payload)
        policy = self.rows()[0]['action_policy']
        self.assertEqual(policy['revision'], rev)
        self.assertEqual(policy['targets'], ['ecd-offline-one', 'ecd-offline-two'])
        self.assertTrue(policy['stop'])
        self.assertFalse(policy['unbind'])
        with patch.object(index, 'wake_worker') as wake:
            response = index.handler({'requestContext': {'http': {'method': 'POST'}},
                'body': json.dumps(dict(self.payload, targets=['ecd-attacker']))}, None)
        self.assertEqual(response['statusCode'], 400)
        wake.assert_not_called()
        self.assertEqual(len(self.rows()), 1)

    def test_rollback_is_new_revision_and_does_not_revive_queued_work(self):
        self.store.accept(self.payload)
        old = self.rows()[0]['action_policy']
        self.publish(['ecd-offline-two'])
        rev = self.publish(['ecd-offline-one'])
        self.assertGreater(rev, old['revision'])
        self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.assertEqual(self.rows()[0]['action_policy'], old)
        self.eds.assert_not_called()

    def test_old_policy_snapshots_are_reviewed_not_executed(self):
        self.store.accept(self.payload, dict(primary='ecd-offline-one', secondary='ecd-offline-two',
                                            stop=True, unbind=True))
        self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.eds.assert_not_called()

    def test_revision_change_prevents_cross_revision_coalescing(self):
        self.store.accept(self.payload)
        self.publish(['ecd-offline-one'])  # Identical document, new authorization epoch.
        self.store.accept(self.payload)
        self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.assertEqual(self.rows()[1]['status'], 'pending')
        self.assertEqual(self.run_worker()['status'], 'dry_run')
        self.assertIsNone(self.rows()[1]['coalesced_into'])

    def test_revision_change_after_describe_blocks_stop(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        self.store.accept(self.payload)
        def describe(request, options):
            self.publish(['ecd-offline-two'])
            return NS(body=NS(desktops=[NS(desktop_id='ecd-offline-one', desktop_status='Running')]))
        self.eds.return_value.describe_desktops_with_options.side_effect = describe
        self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.eds.return_value.stop_desktops_with_options.assert_not_called()

    def test_change_between_targets_stops_further_mutations(self):
        os.environ['EDS_STOP_ENABLED'] = 'true'
        self.publish(['ecd-offline-one', 'ecd-offline-two'])
        self.store.accept(self.payload)
        client = self.eds.return_value
        client.describe_desktops_with_options.return_value = NS(body=NS(desktops=[
            NS(desktop_id=t, desktop_status='Running') for t in ['ecd-offline-one', 'ecd-offline-two']]))
        from contextlib import contextmanager
        import worker
        original = worker.mutation_fence
        @contextmanager
        def change_after_first(*args):
            with original(*args):
                yield
            self.publish(['ecd-offline-other'])
        with patch.object(worker, 'mutation_fence', side_effect=change_after_first):
            self.assertEqual(self.run_worker()['status'], 'needs_review')
        self.assertEqual([c.args[0].desktop_id for c in client.stop_desktops_with_options.call_args_list], [['ecd-offline-one']])
        self.assertEqual(self.rows()[0]['outcome']['actions'][0]['kind'], 'stop')

    def test_mutation_fence_blocks_publisher_until_request_finishes(self):
        policy = index.action_policy()
        def publish_while_locked():
            with self.store.connect() as writer:
                writer.execute('SET statement_timeout=100')
                with self.assertRaises(psycopg.errors.QueryCanceled):
                    writer.execute('SELECT publish_target_policy(%s::jsonb,%s,%s)',
                        (json.dumps(self.doc()), policy['revision'], 'must wait'))
        with self.store.connect() as reader:
            with mutation_fence(reader, policy, lambda: None):
                with ThreadPoolExecutor(max_workers=1) as pool:
                    pool.submit(publish_while_locked).result(timeout=5)
                require_current(reader, policy)
        self.assertGreater(self.publish(['ecd-offline-two']), policy['revision'])

    def test_publisher_lock_blocks_worker_mutation_entry(self):
        policy = index.action_policy()
        with self.store.connect() as admin, self.store.connect() as reader:
            with admin.transaction():
                admin.execute('SELECT pg_advisory_xact_lock(%s)', (POLICY_LOCK,))
                with self.assertRaises(PolicyChanged):
                    with mutation_fence(reader, policy, lambda: None):
                        self.fail('mutation must not be admitted')

    def test_fence_releases_on_exception_and_stale_policy_rejected(self):
        policy = index.action_policy()
        with self.store.connect() as reader:
            with self.assertRaises(RuntimeError):
                with mutation_fence(reader, policy, lambda: None):
                    raise RuntimeError('simulated mutation failure')
            self.publish(['ecd-offline-two'])
            with self.assertRaises(PolicyChanged):
                with mutation_fence(reader, policy, lambda: None):
                    self.fail('old revision admitted')

    def test_compare_and_swap_prevents_lost_administrator_update(self):
        old = index.action_policy()['revision']
        new = self.publish(['ecd-offline-two'])
        with self.store.connect() as conn:
            with self.assertRaises(psycopg.errors.RaiseException):
                conn.execute('SELECT publish_target_policy(%s::jsonb,%s,%s)',
                             (json.dumps(self.doc()), old, 'stale write'))
            rows = conn.execute('SELECT * FROM target_policy_revisions ORDER BY revision').fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[-1]['previous_revision'], old)
        self.assertEqual(rows[-1]['revision'], new)
        self.assertTrue(rows[-1]['created_by'])

    def test_sql_and_python_reject_invalid_policies(self):
        cases = [None, [], {}, dict(self.doc(), bind=True)]
        for key, values in {'region': [None, [], 'eu-central-1'],
                            'targets': [[], None, [None], ['ecd-one','ecd-one'], ['one'], [' ecd-one'], ['ecd-x\n'], ['ecd-' + 'x' * 65],
                                        ['ecd-' + str(i) for i in range(21)]],
                            'stop': [None, 'true', 1], 'unbind': [None, 'false', 0],
                            'schema_version': [None, True, '1', 1.0, 2]}.items():
            cases += [dict(self.doc(), **{key: v}) for v in values]
        revision = index.action_policy()['revision']
        with self.store.connect() as conn:
            for doc in cases:
                with self.subTest(doc=doc):
                    with self.assertRaises(InvalidPolicy):
                        validate(doc)
                    with self.assertRaises(psycopg.errors.RaiseException):
                        conn.execute('SELECT publish_target_policy(%s::jsonb,%s,%s)',
                                     (json.dumps(doc), revision, 'invalid candidate'))
            self.assertEqual(conn.execute('SELECT count(*) AS n FROM target_policy_revisions').fetchone()['n'], 1)

    def test_unbind_requested_does_not_implicitly_stop_or_instantiate_client(self):
        for stop in (False, True):
            os.environ.update(EDS_STOP_ENABLED='true', EDS_UNBIND_ENABLED='true')
            self.publish(['ecd-offline-one'], stop=stop, unbind=True)
            self.store.accept(self.payload)
            self.assertEqual(self.run_worker()['status'], 'needs_review')
            self.assertEqual(self.rows()[-1]['outcome']['status'], 'unbind_not_ready')
        self.eds.assert_not_called()

    def test_false_gates_preserve_requested_actions_but_cannot_enable_mutations(self):
        self.publish(['ecd-offline-one', 'ecd-offline-two'], stop=True, unbind=True)
        self.store.accept(self.payload)
        row = self.rows()[0]
        self.assertEqual(row['action_policy']['configured_actions'], {'stop': True, 'unbind': True})
        self.assertFalse(row['action_policy']['stop'])
        self.assertFalse(row['action_policy']['unbind'])
        self.assertEqual(self.run_worker()['status'], 'dry_run')
        self.eds.assert_not_called()

    def test_runtime_cannot_publish_or_rewrite_history_admin_only_can_append(self):
        runtime = 'policy_reader_' + uuid4().hex
        admin = 'policy_admin_' + uuid4().hex
        with self.store.connect() as conn:
            for role in (runtime, admin):
                conn.execute(sql.SQL('CREATE ROLE {}').format(sql.Identifier(role)))
            conn.execute(sql.SQL('GRANT SELECT ON target_policy_revisions, target_policy_active TO {}').format(sql.Identifier(runtime)))
            conn.execute(sql.SQL('GRANT EXECUTE ON FUNCTION publish_target_policy(jsonb,bigint,text) TO {}').format(sql.Identifier(admin)))
            conn.execute(sql.SQL('SET ROLE {}').format(sql.Identifier(runtime)))
            self.assertTrue(conn.execute('SELECT * FROM target_policy_active').fetchone())
            for statement in ("UPDATE target_policy_active SET revision=revision", 'DELETE FROM target_policy_revisions',
                              "INSERT INTO target_policy_revisions(document,reason) VALUES ('{}','bypass')",
                              "SELECT publish_target_policy('{}',1,'unauthorized')"):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    conn.execute(statement)
            conn.execute('RESET ROLE')
            # A real dedicated login is reflected in the audit; SET ROLE is not impersonation.
            conn.execute(sql.SQL('SET SESSION AUTHORIZATION {}').format(sql.Identifier(admin)))
            new = conn.execute('SELECT publish_target_policy(%s::jsonb,1,%s) AS revision',
                               (json.dumps(self.doc()), 'authorized administrator')).fetchone()['revision']
            with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                conn.execute("UPDATE target_policy_revisions SET reason='rewrite'")
            conn.execute('RESET SESSION AUTHORIZATION')
            row = conn.execute('SELECT created_by FROM target_policy_revisions WHERE revision=%s', (new,)).fetchone()
            self.assertEqual(row['created_by'], admin)
