"""Disposable local PostgreSQL test settings.

Refuses non-loopback hosts and overrides deployment URLs, keys, cache and mail.
"""
import os
import secrets

from django.core.exceptions import ImproperlyConfigured

# Never inherit remote service URLs or secrets from a developer's .env file.
os.environ.update(
    DATABASE_URL='',
    USE_SQLITE='False',
    REDIS_URL='',
    CELERY_BROKER_URL='memory://',
    CELERY_RESULT_BACKEND='cache+memory://',
    SECRET_KEY=secrets.token_urlsafe(48),
    JWT_SIGNING_KEY=secrets.token_urlsafe(48),
)

from .base import *  # noqa: E402,F403

LOOPBACK_HOSTS = {'127.0.0.1', 'localhost', '::1'}

PG_HOST = os.environ.get('LOCAL_PG_HOST', '127.0.0.1').strip()
PG_PORT = os.environ.get('LOCAL_PG_PORT', '5432').strip()
PG_NAME = os.environ.get('LOCAL_PG_NAME', 'workpulse_disposable').strip()
PG_USER = os.environ.get('LOCAL_PG_USER', 'postgres').strip()
PG_PASSWORD = os.environ.get('LOCAL_PG_PASSWORD', 'postgrespassword')


def validate_loopback_host(host):
    if not host or host.lower() not in LOOPBACK_HOSTS:
        raise ImproperlyConfigured(
            f'testing_postgres refuses non-loopback database host {host!r}. '
            'Use 127.0.0.1, localhost, or ::1 only.'
        )
    return host


validate_loopback_host(PG_HOST)

DEBUG = False
API_TIMINGS = False
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': PG_NAME,
        'USER': PG_USER,
        'PASSWORD': PG_PASSWORD,
        'HOST': PG_HOST,
        'PORT': PG_PORT,
        'CONN_MAX_AGE': 0,
        'OPTIONS': build_pg_options(),  # noqa: F405
        'TEST': {
            'NAME': f'test_{PG_NAME}',
        },
    }
}
CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'workpulse-pg-test-cache',
    }
}
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
CELERY_TASK_ALWAYS_EAGER = True
REST_FRAMEWORK['DEFAULT_THROTTLE_RATES'] = {  # noqa: F405
    'anon': '1000/minute',
    'user': '5000/minute',
    'auth_login': '1000/minute',
    'auth_recovery': '1000/minute',
    'auth_refresh': '1000/minute',
    'auth_invite': '1000/minute',
}
