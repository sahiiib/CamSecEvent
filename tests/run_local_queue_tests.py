"""Disposable PostgreSQL, no network/ports, then unit and queue integration tests."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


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
            return subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-v'],
                                  cwd=ROOT, env=env).returncode
        finally:
            subprocess.run(['docker', 'rm', '-f', name], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=False)


if __name__ == '__main__':
    sys.exit(main())
