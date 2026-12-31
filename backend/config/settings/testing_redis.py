"""Isolated local Redis test settings (loopback only).

Never inherits remote database or Redis URLs from a developer's .env file.
"""
import os
import secrets

from django.core.exceptions import ImproperlyConfigured

os.environ.update(
    DATABASE_URL='',
    USE_SQLITE='True',
    REDIS_URL='',
    CELERY_BROKER_URL='memory://',
    CELERY_RESULT_BACKEND='cache+memory://',
    SECRET_KEY=os.environ.get('LOCAL_TEST_SECRET_KEY') or secrets.token_urlsafe(48),
    JWT_SIGNING_KEY=os.environ.get('LOCAL_TEST_JWT_KEY') or secrets.token_urlsafe(48),
)

from .base import *  # noqa: E402,F403
from common.cache import validate_loopback_redis_url  # noqa: E402

LOCAL_REDIS_URL = os.environ.get('LOCAL_REDIS_URL', 'redis://127.0.0.1:6379/1').strip()
try:
    validate_loopback_redis_url(LOCAL_REDIS_URL)
except ValueError as exc:
    raise ImproperlyConfigured(str(exc)) from exc

DEBUG = False
API_TIMINGS = False
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']

_TEST_DB_PATH = os.environ.get('LOCAL_SQLITE_PATH', '').strip()
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': _TEST_DB_PATH or ':memory:',
    }
}

CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.redis.RedisCache',
        'LOCATION': LOCAL_REDIS_URL,
        'KEY_PREFIX': 'wp_test',
        'OPTIONS': {
            'socket_connect_timeout': 1,
            'socket_timeout': 1,
        },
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
