"""Offline security lint and local operational/containment checks."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4
from psycopg import sql

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'function'))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import security_checks as security
import operations
import database_preflight
import publish_target_policy as publisher
import worker
import test_event_queue as queue


def environment(kind='intake'):
    return dict(EDS_STOP_ENABLED='false',EDS_UNBIND_ENABLED='false',GOGOL_TELEGRAM_SETUP_ENABLED='false',
        DATABASE_EXPECTED_ROLE='camsec_'+kind,
        EVENT_DATABASE_URL='host=db.internal hostaddr=10.0.0.9 port=5433 dbname=camsecevent user=camsec_'+kind+' sslmode=verify-full sslrootcert=/private/ca.pem',
        EVENT_WORKER_FUNCTION='gogol-event-worker-dry-run',EVENT_WORKER_REGION='eu-central-1',
        EVENT_WORKER_QUALIFIER='dry-run',CAMSEC_WEBHOOK_TOKEN='x'*48)


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch('socket.socket',side_effect=AssertionError('Network prohibited')))

    def test_correct_offline_environments_pass(self):
        for kind in ('intake','worker'):
            self.assertEqual(security.environment_issues(environment(kind),kind),[])

    def test_unsafe_environment_rejected_without_disclosing_values(self):
        for key,value in [('EDS_STOP_ENABLED','true'),('EDS_UNBIND_ENABLED','true'),
                          ('GOGOL_TELEGRAM_SETUP_ENABLED','true'),('EVENT_WORKER_QUALIFIER','LATEST'),
                          ('EVENT_WORKER_REGION','ap-southeast-1'),('DATABASE_EXPECTED_ROLE','postgres'),
                          ('CAMSEC_WEBHOOK_TOKEN','private-invalid'),('CAMSEC_WEBHOOK_PREVIOUS_TOKEN','old')]:
            env=environment();env[key]=value
            issues=security.environment_issues(env,'intake')
            self.assertTrue(issues)
            self.assertNotIn('private-invalid',str(issues))
        original=environment()['EVENT_DATABASE_URL']
        for dsn in [original.replace('verify-full','require'), original.replace('10.0.0.9','8.8.8.8'),
                    original.replace('5433','5432'),original.replace('camsec_intake','postgres'),
                    original.replace('/private/ca.pem','relative.pem'), 'password=private-password host=']:
            env=environment();env['EVENT_DATABASE_URL']=dsn
            self.assertTrue(security.environment_issues(env,'intake'))
            self.assertNotIn('private-password',str(security.environment_issues(env,'intake')))

    def test_role_lint_requires_eds_deny_and_exact_reviewed_resources(self):
        deny={'Effect':'Deny','Action':'ecd:*','Resource':'*'}
        resource='acs:fc:eu-central-1:0000000000000000:functions/offline-worker'
        allow={'Effect':'Allow','Action':'fc:InvokeFunction','Resource':resource}
        doc={'Statement':[deny,allow]}
        self.assertEqual(security.dry_role_issues(doc,[resource]),[])
        self.assertIn('role_allow_too_broad',security.dry_role_issues(doc))
        for statement in [dict(allow,Action='ecd:StopDesktops'),dict(allow,Resource='*'),dict(allow,Action='*'),
                          dict(deny,Condition={'any':'condition'}),dict(allow,Action='ram:PassRole')]:
            self.assertTrue(security.dry_role_issues({'Statement':[statement]},[resource]))

    def test_pause_preview_does_not_connect(self):
        with patch.object(sys,'argv',['publish','--pause','--expected-revision','1','--reason','offline exercise']), \
             patch.object(publisher,'EventStore') as store,redirect_stdout(io.StringIO()):
            publisher.main()
            store.assert_not_called()

    def test_probe_errors_are_critical_and_sanitized(self):
        with patch.object(operations.EventStore,'from_env',side_effect=RuntimeError('password=private')):
            result=operations.handler({'kind':'operations_check'},None)
            self.assertEqual(result['status'],'critical')
            self.assertNotIn('private',str(result))
        with patch.object(operations.EventStore,'from_env') as store:
            with self.assertRaises(ValueError):
                operations.handler({'requestContext':{},'kind':'operations_check'},None)
            store.assert_not_called()

    def test_alert_thresholds(self):
        base=dict(oldest_pending_seconds=None,pending_events=0,oldest_processing_seconds=None,
                  heartbeat_age_seconds=1,recent_review_events=0,notification_problems=0,
                  oldest_notification_seconds=None,policy_valid=True)
        self.assertEqual(operations.assess(base)['status'],'ok')
        for key,value,severity in [('oldest_pending_seconds',30,'warning'),('oldest_pending_seconds',120,'critical'),
                                  ('pending_events',100,'critical'),('oldest_processing_seconds',150,'critical'),
                                  ('heartbeat_age_seconds',None,'critical'),('heartbeat_age_seconds',180,'critical'),
                                  ('recent_review_events',1,'critical'),('notification_problems',1,'critical'),
                                  ('oldest_notification_seconds',60,'warning'),('policy_valid',False,'critical')]:
            self.assertEqual(operations.assess(dict(base,**{key:value}))['status'],severity)


@unittest.skipUnless(queue.DSN,'Use disposable PostgreSQL runner')
class OperationsStoreTests(unittest.TestCase):
    setUp=queue.QueueTests.setUp
    publish=queue.QueueTests.publish
    accept=queue.QueueTests.accept
    rows=queue.QueueTests.rows
    run_worker=queue.QueueTests.run_worker

    def test_read_only_probe_does_not_consume_or_mutate_events(self):
        self.accept()
        self.store.heartbeat('idle')
        before=self.rows()
        result=operations.handler({'kind':'operations_check'},None)
        self.assertEqual(result['status'],'ok')
        self.assertEqual(result['metrics']['pending_events'],1)
        self.assertEqual(self.rows(),before)
        self.eds.assert_not_called()
        self.assertNotIn('event_id',str(result))

    def test_stale_heartbeat_and_queue_produce_actionable_alerts(self):
        self.accept();self.store.heartbeat('idle')
        with self.store.connect() as conn:
            conn.execute("UPDATE worker_heartbeat SET last_seen=clock_timestamp()-interval '4 minutes'")
            conn.execute("UPDATE camera_events SET received_at=clock_timestamp()-interval '121 seconds'")
        result=operations.handler({'kind':'operations_check'},None)
        self.assertEqual(result['status'],'critical')
        self.assertTrue({'event_queue_age','worker_heartbeat_missing'} <= {a['code'] for a in result['alerts']})
        self.eds.assert_not_called()

    def test_worker_handler_records_idle_heartbeat(self):
        with patch.object(worker,'notify_once'),patch.object(worker,'wake_worker'):
            worker.handler({'kind':'drain'},self.context)
        with self.store.connect() as conn:
            row=conn.execute('SELECT * FROM worker_heartbeat').fetchone()
        self.assertEqual(row['last_status'],'idle')
        self.eds.assert_not_called()

    def test_pause_appends_revision_and_invalidates_existing_live_intent(self):
        os.environ['EDS_STOP_ENABLED']='true'
        self.accept()
        old=self.rows()[0]['action_policy']
        args=['publish','--pause','--expected-revision',str(old['revision']),'--reason','local containment test','--apply']
        with patch.object(sys,'argv',args),patch.dict(os.environ,CAMSEC_POLICY_ADMIN_DATABASE_URL=queue.DSN),redirect_stdout(io.StringIO()):
            publisher.main()
        self.assertEqual(self.run_worker()['status'],'needs_review')
        self.store.accept(self.payload)
        self.assertEqual(self.run_worker()['status'],'dry_run')
        new=self.rows()[1]['action_policy']
        self.assertGreater(new['revision'],old['revision'])
        self.assertEqual(new['targets'],old['targets'])
        self.assertFalse(new['stop']);self.assertFalse(new['unbind'])
        self.eds.assert_not_called()

    def test_runtime_membership_in_noninherited_admin_role_is_detected(self):
        runtime='readonly_'+uuid4().hex;admin='admin_'+uuid4().hex
        with self.store.connect() as conn:
            conn.execute(sql.SQL('CREATE ROLE {} NOINHERIT').format(sql.Identifier(runtime)))
            conn.execute(sql.SQL('CREATE ROLE {}').format(sql.Identifier(admin)))
            conn.execute(sql.SQL('GRANT SELECT ON camera_events,target_policy_active,target_policy_revisions TO {}').format(sql.Identifier(runtime)))
            conn.execute(sql.SQL('SET ROLE {}').format(sql.Identifier(runtime)))
            self.assertFalse(database_preflight.read_security_state(conn)['unsafe_policy_access'])
            conn.execute('RESET ROLE')
            conn.execute(sql.SQL('GRANT EXECUTE ON FUNCTION publish_target_policy(jsonb,bigint,text) TO {}').format(sql.Identifier(admin)))
            conn.execute(sql.SQL('GRANT {} TO {}').format(sql.Identifier(admin),sql.Identifier(runtime)))
            conn.execute(sql.SQL('SET ROLE {}').format(sql.Identifier(runtime)))
            self.assertTrue(database_preflight.read_security_state(conn)['unsafe_policy_access'])
            conn.execute('RESET ROLE')
