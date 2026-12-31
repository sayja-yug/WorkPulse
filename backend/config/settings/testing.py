"""Isolated local tests. Never use deployment databases, caches, keys or mail."""
import os
import secrets

# Override service URLs before base.py reads the local .env file.
os.environ.update(
    DATABASE_URL='', USE_SQLITE='True', REDIS_URL='',
    CELERY_BROKER_URL='memory://', CELERY_RESULT_BACKEND='cache+memory://',
    SECRET_KEY=secrets.token_urlsafe(48), JWT_SIGNING_KEY=secrets.token_urlsafe(48),
)
from .base import *  # noqa: E402,F403

DEBUG = False
API_TIMINGS = False
ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
CELERY_TASK_ALWAYS_EAGER = True
REST_FRAMEWORK['DEFAULT_THROTTLE_RATES'] = {
    'anon': '1000/minute',
    'user': '5000/minute',
    'auth_login': '1000/minute',
    'auth_recovery': '1000/minute',
    'auth_refresh': '1000/minute',
    'auth_invite': '1000/minute',
}
