"""Production settings."""
import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration

from .base import *  # noqa: F401,F403
from .security import validate_production_config

DEBUG = False
CORS_ALLOW_ALL_ORIGINS = config('CORS_ALLOW_ALL_ORIGINS', default=False, cast=bool)  # noqa: F405
ALLOWED_HOSTS = [h.strip() for h in config('ALLOWED_HOSTS', default='', cast=Csv()) if h.strip()]  # noqa: F405
CORS_ALLOWED_ORIGINS = [o.strip() for o in config('CORS_ALLOWED_ORIGINS', default='', cast=Csv()) if o.strip()]  # noqa: F405

validate_production_config(
    debug=DEBUG,
    secret_key=SECRET_KEY,  # noqa: F405
    jwt_signing_key=SIMPLE_JWT.get('SIGNING_KEY'),  # noqa: F405
    allowed_hosts=ALLOWED_HOSTS,
    cors_allow_all_origins=CORS_ALLOW_ALL_ORIGINS,
    cors_allowed_origins=CORS_ALLOWED_ORIGINS,
    db_engine=DATABASES.get('default', {}).get('ENGINE', ''),  # noqa: F405
)

# Security
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_SSL_REDIRECT = config('SECURE_SSL_REDIRECT', default=True, cast=bool)  # noqa: F405
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
X_FRAME_OPTIONS = 'DENY'

# Shorter token lifetime in production
SIMPLE_JWT['ACCESS_TOKEN_LIFETIME'] = timedelta(minutes=15)  # noqa: F405
SIMPLE_JWT['REFRESH_TOKEN_LIFETIME'] = timedelta(days=1)  # noqa: F405

# S3 Storage (production)
USE_S3 = config('USE_S3', default=False, cast=bool)  # noqa: F405
if USE_S3:
    AWS_ACCESS_KEY_ID = config('AWS_ACCESS_KEY_ID')  # noqa: F405
    AWS_SECRET_ACCESS_KEY = config('AWS_SECRET_ACCESS_KEY')  # noqa: F405
    AWS_STORAGE_BUCKET_NAME = config('AWS_STORAGE_BUCKET_NAME')  # noqa: F405
    AWS_S3_ENDPOINT_URL = config('AWS_S3_ENDPOINT_URL', default=None)  # noqa: F405
    AWS_S3_REGION_NAME = config('AWS_S3_REGION_NAME', default='us-east-1')  # noqa: F405
    AWS_DEFAULT_ACL = 'private'
    AWS_S3_FILE_OVERWRITE = False
    AWS_QUERYSTRING_AUTH = True
    AWS_QUERYSTRING_EXPIRE = 3600
    STORAGES['default'] = {'BACKEND': 'storages.backends.s3.S3Storage'}  # noqa: F405

# Sentry
SENTRY_DSN = config('SENTRY_DSN', default='')  # noqa: F405
if SENTRY_DSN:
    sentry_sdk.init(
        dsn=SENTRY_DSN,
        integrations=[DjangoIntegration()],
        traces_sample_rate=0.1,
        send_default_pii=False,
        environment='production',
    )

# Render captures process output across instances.
LOGGING['handlers'].pop('file')  # noqa: F405
LOGGING['root']['handlers'] = ['console']  # noqa: F405
for logger_config in LOGGING['loggers'].values():  # noqa: F405
    logger_config['handlers'] = ['console']
