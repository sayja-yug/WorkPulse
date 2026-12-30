"""Run WorkPulse checks against a temporary, disposable local PostgreSQL cluster.

Creates a fresh data directory with initdb inside the system temp folder on an
isolated loopback port (55432), never touching any existing PostgreSQL cluster,
database, .env credential, or remote server. Always stops and deletes the
temporary cluster on exit.
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
PG_BIN = Path(os.environ.get('LOCAL_PG_BIN', r'D:\postgresssql\bin'))
PG_PORT = int(os.environ.get('LOCAL_PG_PORT', '55432'))
PG_DB = 'workpulse_disposable'


def _exe(name):
    path = PG_BIN / (f'{name}.exe' if os.name == 'nt' else name)
    if not path.exists():
        raise FileNotFoundError(f'Missing PostgreSQL binary: {path}')
    return str(path)


def _find_free_port(preferred):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(('127.0.0.1', preferred))
            return preferred
        except OSError:
            s.bind(('127.0.0.1', 0))
            return s.getsockname()[1]


def _wait_ready(pg_isready, port, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        res = subprocess.run(
            [pg_isready, '-h', '127.0.0.1', '-p', str(port), '-U', 'postgres'],
            capture_output=True, text=True,
        )
        if res.returncode == 0:
            return
        time.sleep(0.3)
    raise RuntimeError(f'Temporary PostgreSQL failed to start on 127.0.0.1:{port}')


def _run(cmd, env, label):
    print(f'\n=== {label} ===', flush=True)
    res = subprocess.run(cmd, cwd=BACKEND_DIR, env=env)
    if res.returncode != 0:
        raise RuntimeError(f'{label} failed with exit code {res.returncode}')


def main():
    initdb = _exe('initdb')
    pg_ctl = _exe('pg_ctl')
    pg_isready = _exe('pg_isready')
    psql = _exe('psql')
    port = _find_free_port(PG_PORT)

    root = Path(tempfile.mkdtemp(prefix='workpulse_pg_tmp_'))
    data_dir = root / 'data'
    log_file = root / 'postgres.log'
    started = False

    env = os.environ.copy()
    env.update(
        DJANGO_SETTINGS_MODULE='config.settings.testing_postgres',
        LOCAL_PG_HOST='127.0.0.1',
        LOCAL_PG_PORT=str(port),
        LOCAL_PG_NAME=PG_DB,
        LOCAL_PG_USER='postgres',
        LOCAL_PG_PASSWORD='',
        DATABASE_URL='',
        REDIS_URL='',
        USE_SQLITE='False',
    )

    try:
        subprocess.run(
            [initdb, '-D', str(data_dir), '-U', 'postgres', '-A', 'trust', '--encoding=UTF8', '--no-locale'],
            check=True,
        )
        pg_opts = f"-h 127.0.0.1 -p {port} -c fsync=off -c synchronous_commit=off -c full_page_writes=off"
        subprocess.run(
            [pg_ctl, '-D', str(data_dir), '-l', str(log_file), '-o', pg_opts, 'start'],
            check=True,
        )
        started = True
        _wait_ready(pg_isready, port)

        subprocess.run(
            [psql, '-h', '127.0.0.1', '-p', str(port), '-U', 'postgres', '-d', 'postgres',
             '-v', 'ON_ERROR_STOP=1', '-c', f'CREATE DATABASE {PG_DB};'],
            check=True,
        )

        extra_args = sys.argv[1:]
        if extra_args:
            _run([sys.executable, *extra_args], env, 'Custom command on disposable PostgreSQL')
            return

        _run([sys.executable, 'manage.py', 'migrate', '--noinput'], env, 'Fresh migrate on PostgreSQL')
        _run([sys.executable, 'manage.py', 'migrate', '--check'], env, 'Verify zero pending migrations')
        _run([sys.executable, 'manage.py', 'makemigrations', '--check', '--dry-run'], env, 'Verify zero model drift')
        _run([sys.executable, 'manage.py', 'flush', '--noinput'], env, 'Reset (flush) disposable database')
        _run([sys.executable, '-m', 'pytest', '--ds=config.settings.testing_postgres',
              'tests/test_postgres_isolation.py', '-v'], env, 'PostgreSQL isolation pytest')
        print('\nDisposable PostgreSQL 3.01 verification PASSED.', flush=True)
    finally:
        if started:
            subprocess.run([pg_ctl, '-D', str(data_dir), 'stop', '-m', 'immediate'], check=False)
        shutil.rmtree(root, ignore_errors=True)


if __name__ == '__main__':
    main()
