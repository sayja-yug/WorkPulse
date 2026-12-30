import importlib
import os

import pytest
from django.core.exceptions import ImproperlyConfigured

from config.settings.testing_postgres import LOOPBACK_HOSTS, validate_loopback_host


@pytest.mark.parametrize('host', ['', 'db.example.com', 'dpg-abc.render.com', '10.0.0.5', '192.168.1.10'])
def test_testing_postgres_refuses_non_loopback_hosts(host):
    with pytest.raises(ImproperlyConfigured, match='refuses non-loopback'):
        validate_loopback_host(host)


@pytest.mark.parametrize('host', sorted(LOOPBACK_HOSTS))
def test_testing_postgres_allows_loopback_hosts(host):
    assert validate_loopback_host(host) == host


def test_testing_postgres_overrides_remote_env_and_uses_local_backends(monkeypatch):
    monkeypatch.setenv('DATABASE_URL', 'postgres://user:pass@remote.example.com:5432/prod')
    monkeypatch.setenv('REDIS_URL', 'redis://remote.example.com:6379/0')
    monkeypatch.setenv('LOCAL_PG_HOST', '127.0.0.1')
    monkeypatch.setenv('LOCAL_PG_NAME', 'workpulse_disposable')

    import config.settings.testing_postgres as pg_settings
    reloaded = importlib.reload(pg_settings)

    assert reloaded.DATABASES['default']['ENGINE'] == 'django.db.backends.postgresql'
    assert reloaded.DATABASES['default']['HOST'] == '127.0.0.1'
    assert reloaded.DATABASES['default']['NAME'] == 'workpulse_disposable'
    assert reloaded.EMAIL_BACKEND == 'django.core.mail.backends.locmem.EmailBackend'
    assert reloaded.CACHES['default']['BACKEND'] == 'django.core.cache.backends.locmem.LocMemCache'
    assert reloaded.CELERY_TASK_ALWAYS_EAGER is True
    assert os.environ['DATABASE_URL'] == ''
    assert os.environ['REDIS_URL'] == ''


@pytest.mark.django_db
def test_live_postgres_loopback_migration_check():
    from django.db import connection

    if connection.vendor != 'postgresql':
        pytest.skip('Run with DJANGO_SETTINGS_MODULE=config.settings.testing_postgres against a local Postgres server.')
    host = connection.settings_dict.get('HOST', '')
    assert host in LOOPBACK_HOSTS
    with connection.cursor() as cursor:
        cursor.execute('SELECT current_database(), 1')
        db_name, one = cursor.fetchone()
    assert one == 1
    assert 'test_' in db_name or 'disposable' in db_name
