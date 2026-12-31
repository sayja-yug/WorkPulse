"""Startup validation guards for production-like Django configuration."""
from django.core.exceptions import ImproperlyConfigured

_INSECURE_MARKERS = (
    'django-insecure',
    'change-me',
    'change-in-production',
    'changeme',
    'placeholder',
    'example',
)
_MIN_KEY_LENGTH = 32


def _validate_secret(name, value):
    raw = (value or '').strip()
    if len(raw) < _MIN_KEY_LENGTH:
        raise ImproperlyConfigured(
            f'{name} must be set to a strong random value (at least {_MIN_KEY_LENGTH} characters).'
        )
    lowered = raw.lower()
    if any(marker in lowered for marker in _INSECURE_MARKERS):
        raise ImproperlyConfigured(f'{name} cannot use a default or placeholder value in production.')


def validate_production_config(
    *,
    debug,
    secret_key,
    jwt_signing_key,
    allowed_hosts,
    cors_allow_all_origins,
    cors_allowed_origins,
    db_engine,
    database_url=None,
):
    """Fail fast on unsafe production settings before serving traffic."""
    if debug:
        raise ImproperlyConfigured('DEBUG must be False in production.')

    _validate_secret('SECRET_KEY', secret_key)
    _validate_secret('JWT_SIGNING_KEY', jwt_signing_key)

    hosts = [h.strip() for h in (allowed_hosts or []) if h and h.strip()]
    if not hosts:
        raise ImproperlyConfigured('ALLOWED_HOSTS must list at least one explicit hostname in production.')
    if any(h == '*' or '*' in h for h in hosts):
        raise ImproperlyConfigured('ALLOWED_HOSTS cannot contain wildcards (*) in production.')

    if cors_allow_all_origins:
        raise ImproperlyConfigured('CORS_ALLOW_ALL_ORIGINS must be False in production.')

    origins = [o.strip() for o in (cors_allowed_origins or []) if o and o.strip()]
    if not origins:
        raise ImproperlyConfigured('CORS_ALLOWED_ORIGINS must list explicit origins in production.')
    if any('*' in o for o in origins):
        raise ImproperlyConfigured('CORS_ALLOWED_ORIGINS cannot contain wildcards (*) in production.')

    if 'sqlite' in (db_engine or '').lower():
        raise ImproperlyConfigured('SQLite is not permitted in production; configure PostgreSQL.')

    if database_url is not None and not str(database_url).strip():
        raise ImproperlyConfigured('DATABASE_URL cannot be blank when explicitly provided in production.')
