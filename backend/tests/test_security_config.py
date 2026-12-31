"""Phase 6.02 production configuration and secret-handling startup guards."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured

from config.settings.security import validate_production_config

BACKEND_DIR = Path(__file__).resolve().parent.parent
STRONG_KEY = 'x' * 40
STRONG_JWT = 'y' * 40


def _valid_kwargs(**overrides):
    data = {
        'debug': False,
        'secret_key': STRONG_KEY,
        'jwt_signing_key': STRONG_JWT,
        'allowed_hosts': ['api.workpulse.example'],
        'cors_allow_all_origins': False,
        'cors_allowed_origins': ['https://app.workpulse.example'],
        'db_engine': 'django.db.backends.postgresql',
    }
    data.update(overrides)
    return data


def test_valid_production_config_passes():
    validate_production_config(**_valid_kwargs())


@pytest.mark.parametrize('override', [
    {'debug': True},
    {'secret_key': ''},
    {'secret_key': 'short'},
    {'secret_key': 'django-insecure-change-me-in-production'},
    {'jwt_signing_key': 'change-in-production-' + 'a' * 30},
    {'jwt_signing_key': 'tiny'},
    {'allowed_hosts': []},
    {'allowed_hosts': ['*']},
    {'allowed_hosts': ['api.example.com', '*.example.com']},
    {'cors_allow_all_origins': True},
    {'cors_allowed_origins': []},
    {'cors_allowed_origins': ['https://*.vercel.app']},
    {'db_engine': 'django.db.backends.sqlite3'},
    {'database_url': '   '},
])
def test_unsafe_production_config_rejected(override):
    with pytest.raises(ImproperlyConfigured):
        validate_production_config(**_valid_kwargs(**override))


def test_production_settings_subprocess_rejects_missing_or_wildcard_env():
    env = os.environ.copy()
    env.update(
        DJANGO_SETTINGS_MODULE='config.settings.production',
        SECRET_KEY='django-insecure-placeholder',
        JWT_SIGNING_KEY='short',
        ALLOWED_HOSTS='*',
        CORS_ALLOW_ALL_ORIGINS='True',
        CORS_ALLOWED_ORIGINS='*',
        DATABASE_URL='',
    )
    res = subprocess.run(
        [sys.executable, '-c', 'import django; django.setup()'],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert res.returncode != 0
    assert 'ImproperlyConfigured' in res.stderr
