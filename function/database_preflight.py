"""Temporary deployment handler: read-only DB checks, no event/EDS/Telegram work.

Select database_preflight.handler only during controlled deployment validation;
restore index.handler / worker.handler before publishing the dry-run aliases.
"""
import json
import os

from event_store import EventStore
from security_checks import environment_issues


def read_security_state(conn):
    return conn.execute('''SELECT current_user AS role,
                current_database() AS database,
                (SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()) AS tls,
                (SELECT version FROM pg_stat_ssl WHERE pid=pg_backend_pid()) AS tls_version,
                has_table_privilege(current_user, 'camera_events', 'SELECT') AS can_read,
                has_table_privilege(current_user, 'camera_events', 'INSERT') AS can_insert,
                has_table_privilege(current_user, 'camera_events', 'UPDATE') AS can_update,
                has_table_privilege(current_user, 'camera_events', 'DELETE') AS can_delete,
                has_schema_privilege(current_user, 'public', 'CREATE') AS can_create,
                has_table_privilege(current_user, 'target_policy_revisions', 'SELECT') AND
                    has_table_privilege(current_user, 'target_policy_active', 'SELECT') AS policy_read,
                EXISTS (SELECT 1 FROM pg_roles r WHERE pg_has_role(current_user,r.oid,'MEMBER') AND
                    (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls
                     OR has_function_privilege(r.oid,'publish_target_policy(jsonb,bigint,text)','EXECUTE')
                     OR has_table_privilege(r.oid,'target_policy_revisions','INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER')
                     OR has_table_privilege(r.oid,'target_policy_active','INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER')
                     OR has_schema_privilege(r.oid,'public','CREATE'))) AS unsafe_policy_access,
                (SELECT count(*) FROM camera_events) AS event_count''').fetchone()


def handler(event, context):
    request = event if isinstance(event, dict) else json.loads(event)
    if request != {'kind': 'database_preflight'}:
        raise ValueError('Invalid preflight request')
    if any(os.environ.get(key) != 'false' for key in
           ('EDS_STOP_ENABLED', 'EDS_UNBIND_ENABLED', 'GOGOL_TELEGRAM_SETUP_ENABLED')):
        raise ValueError('Preflight requires explicit dry-run flags')
    kind = {'camsec_intake': 'intake', 'camsec_worker': 'worker'}.get(os.getenv('DATABASE_EXPECTED_ROLE'))
    if environment_issues(os.environ, kind):
        raise ValueError('Unsafe deployment configuration')
    with EventStore.from_env().connect() as conn:
        with conn.transaction():
            conn.execute('SET TRANSACTION READ ONLY')
            result = read_security_state(conn)
            if not result['tls'] or result['tls_version'] not in ('TLSv1.2','TLSv1.3') or result['database'] != 'camsecevent':
                raise RuntimeError('Unexpected database or TLS state')
            expected_role = os.environ.get('DATABASE_EXPECTED_ROLE')
            if expected_role not in ('camsec_intake', 'camsec_worker') or result['role'] != expected_role:
                raise RuntimeError('Unexpected database role')
            if (not result['can_read'] or result['can_delete'] or result['can_create']
                    or not result['policy_read'] or result['unsafe_policy_access']):
                raise RuntimeError('Unexpected database privileges')
            if (result['can_insert'], result['can_update']) != (expected_role == 'camsec_intake', expected_role == 'camsec_worker'):
                raise RuntimeError('Unexpected event privileges')
            return {'status': 'database_preflight_ok', **result}
