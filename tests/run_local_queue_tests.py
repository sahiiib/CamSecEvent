"""Disposable PostgreSQL, no network/ports, then unit and queue integration tests."""
import hashlib
import os
import psycopg
from psycopg import sql
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def verify_local_restore(name, directory):
    """Only the disposable container created below; never accepts an external DSN."""
    assert name.startswith('camsecevent-test-') and directory.startswith('/tmp/camsecevent-test-')
    dsn=f'host={directory} dbname=camsecevent_test user=postgres'
    with psycopg.connect(dsn,autocommit=True) as conn:
        conn.execute("""INSERT INTO camera_events(event_id,payload,action_policy,status,finished_at,outcome)
            VALUES (%s,'{"source":"offline-restore-test"}','{"stop":false,"unbind":false}',
                    'dry_run',clock_timestamp(),'{"status":"dry_run"}')""",(uuid4(),))
        archive_id = uuid4()
        conn.execute("""INSERT INTO archive_events(archive_id,device_id,source_event_id,document,status)
            VALUES (%s,'offline-device','restore-fixture',
            '{"schema_version":1,"camera":"Gogol","source_event_id":"restore-fixture",
              "event_type":"other","occurred_at":null,"clock_uncertainty_seconds":null,"clip_expected":false}',
            'metadata_only')""", (archive_id,))
        conn.execute("""INSERT INTO archive_receipts(receipt_id,archive_id,document,disposition)
            SELECT %s,archive_id,document,'accepted' FROM archive_events WHERE archive_id=%s""",(uuid4(),archive_id))
    def fingerprint(database):
        with psycopg.connect(host=directory,dbname=database,user='postgres') as conn:
            names=[r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")]
            data={table:conn.execute(sql.SQL('SELECT to_jsonb(t)::text FROM public.{} t ORDER BY to_jsonb(t)::text').format(sql.Identifier(table))).fetchall() for table in names}
            columns=conn.execute("SELECT table_name,column_name,data_type,is_nullable FROM information_schema.columns WHERE table_schema='public' ORDER BY table_name,ordinal_position").fetchall()
            return data,columns
    before=fingerprint('camsecevent_test')
    dump=subprocess.run(['docker','exec',name,'pg_dump','-U','postgres','-Fc','--no-owner','--no-acl','camsecevent_test'],
                        check=True,capture_output=True).stdout
    subprocess.run(['docker','exec',name,'createdb','-U','postgres','camsecevent_restore_test'],check=True)
    subprocess.run(['docker','exec','-i',name,'pg_restore','-U','postgres','--exit-on-error','--no-owner','--no-acl',
                    '-d','camsecevent_restore_test'],input=dump,check=True,capture_output=True)
    if fingerprint('camsecevent_restore_test') != before:
        raise AssertionError('Local restore data/schema comparison failed')
    print('Local backup/restore passed; all public table rows and columns match. SHA256 '+hashlib.sha256(dump).hexdigest(),flush=True)


def main():
    name = 'camsecevent-test-' + uuid4().hex
    with tempfile.TemporaryDirectory(prefix='camsecevent-test-', dir='/tmp') as directory:
        os.chmod(directory, 0o777)  # Container postgres user creates its Unix socket here.
        try:
            subprocess.run(['docker', 'run', '--detach', '--name', name, '--network', 'none',
                            '--tmpfs', '/var/lib/postgresql/data',
                            '--mount', f'type=bind,source={directory},target={directory}',
                            '-e', 'POSTGRES_HOST_AUTH_METHOD=trust',
                            '-e', 'POSTGRES_DB=camsecevent_test', 'postgres:17-alpine',
                            '-c', f'unix_socket_directories=/var/run/postgresql,{directory}'], check=True,
                           stdout=subprocess.DEVNULL)
            for _ in range(40):
                ready = subprocess.run(['docker', 'exec', name, 'pg_isready', '-h', '127.0.0.1',
                                        '-U', 'postgres', '-d', 'camsecevent_test'],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if ready.returncode == 0:
                    break
                time.sleep(0.5)
            else:
                subprocess.run(['docker', 'logs', name], check=False)
                raise RuntimeError('Local PostgreSQL did not start')
            env = dict(os.environ, CAMSEC_TEST_DSN=(
                f'host={directory} dbname=camsecevent_test user=postgres'))
            code = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-v'],
                                  cwd=ROOT, env=env).returncode
            if code == 0:
                verify_local_restore(name, directory)
            return code
        finally:
            subprocess.run(['docker', 'rm', '-f', name], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=False)


if __name__ == '__main__':
    sys.exit(main())
