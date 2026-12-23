"""Temporary deployment handler: read-only DB checks, no event/EDS/Telegram work.

Select database_preflight.handler only during controlled deployment validation;
restore index.handler / worker.handler before publishing the dry-run aliases.
"""
import json
import os

from event_store import EventStore


def handler(event, context):
    request = event if isinstance(event, dict) else json.loads(event)
    if request != {'kind': 'database_preflight'}:
        raise ValueError('Invalid preflight request')
    if any(os.environ.get(key) != 'false' for key in
           ('EDS_STOP_ENABLED', 'EDS_UNBIND_ENABLED', 'GOGOL_TELEGRAM_SETUP_ENABLED')):
        raise ValueError('Preflight requires explicit dry-run flags')
    with EventStore.from_env().connect() as conn:
        with conn.transaction():
            conn.execute('SET TRANSACTION READ ONLY')
            result = conn.execute('''SELECT current_user AS role,
                current_database() AS database,
                (SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()) AS tls,
                (SELECT version FROM pg_stat_ssl WHERE pid=pg_backend_pid()) AS tls_version,
                has_table_privilege(current_user, 'camera_events', 'SELECT') AS can_read,
                has_table_privilege(current_user, 'camera_events', 'INSERT') AS can_insert,
                has_table_privilege(current_user, 'camera_events', 'UPDATE') AS can_update,
                has_table_privilege(current_user, 'camera_events', 'DELETE') AS can_delete,
                has_schema_privilege(current_user, 'public', 'CREATE') AS can_create,
                (SELECT count(*) FROM camera_events) AS event_count''').fetchone()
            if not result['tls'] or result['database'] != 'camsecevent':
                raise RuntimeError('Unexpected database or TLS state')
            expected_role = os.environ.get('DATABASE_EXPECTED_ROLE')
            if expected_role not in ('camsec_intake', 'camsec_worker') or result['role'] != expected_role:
                raise RuntimeError('Unexpected database role')
            if not result['can_read'] or result['can_delete'] or result['can_create']:
                raise RuntimeError('Unexpected database privileges')
            if (result['can_insert'], result['can_update']) != (expected_role == 'camsec_intake', expected_role == 'camsec_worker'):
                raise RuntimeError('Unexpected event privileges')
            return {'status': 'database_preflight_ok', **result}
