"""
Django settings for WorkPulse project - Base Configuration.
"""
import os
from datetime import timedelta
from pathlib import Path

from decouple import Csv, config

# Build paths
BASE_DIR = Path(__file__).resolve().parent.parent

# Security
SECRET_KEY = config('SECRET_KEY', default='django-insecure-change-me-in-production')
DEBUG = config('DEBUG', default=False, cast=bool)
ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='localhost,127.0.0.1,.onrender.com,.vercel.app,*', cast=Csv())

# Honor the 'X-Forwarded-Proto' header for request.is_secure() behind reverse proxies (Render, Cloudflare, etc.)
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# Application definition
DJANGO_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
]

THIRD_PARTY_APPS = [
    'rest_framework',
    'rest_framework_simplejwt',
    'rest_framework_simplejwt.token_blacklist',
    'corsheaders',
    'django_filters',
    'drf_spectacular',
    'django_celery_beat',
    'storages',
]

LOCAL_APPS = [
    'apps.accounts',
    'apps.businesses',
    'apps.branches',
    'apps.employees',
    'apps.attendance',
    'apps.shifts',
    'apps.leaves',
    'apps.payroll',
    'apps.advances',
    'apps.expenses',
    'apps.reports',
    'apps.notifications',
    'apps.subscriptions',
    'apps.audit_logs',
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

API_TIMINGS = config('API_TIMINGS', default=False, cast=bool)
SLOW_QUERY_MS = config('SLOW_QUERY_MS', default=100, cast=int)
SLOW_REQUEST_MS = config('SLOW_REQUEST_MS', default=500, cast=int)

MIDDLEWARE = [
    'common.performance.ApiTimingMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'common.middleware.TenantMiddleware',
    'common.middleware.AuditMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# Database connection options & safe session timeouts (PostgreSQL)
DB_CONN_MAX_AGE = config('CONN_MAX_AGE', default=60, cast=int)
DB_CONNECT_TIMEOUT = config('DB_CONNECT_TIMEOUT', default=5, cast=int)
DB_STATEMENT_TIMEOUT_MS = config('DB_STATEMENT_TIMEOUT_MS', default=15000, cast=int)
DB_LOCK_TIMEOUT_MS = config('DB_LOCK_TIMEOUT_MS', default=5000, cast=int)
DB_IDLE_TX_TIMEOUT_MS = config('DB_IDLE_TX_TIMEOUT_MS', default=30000, cast=int)


def build_pg_options(
    connect_timeout=DB_CONNECT_TIMEOUT,
    sslmode=None,
    statement_timeout_ms=DB_STATEMENT_TIMEOUT_MS,
    lock_timeout_ms=DB_LOCK_TIMEOUT_MS,
    idle_tx_timeout_ms=DB_IDLE_TX_TIMEOUT_MS,
):
    """Build psycopg/libpq options with bounded connect, statement, lock, and idle-tx timeouts.

    Set any *_ms timeout to 0 to omit it (useful behind PgBouncer transaction pooling).
    """
    opts = {'connect_timeout': int(connect_timeout)}
    if sslmode:
        opts['sslmode'] = sslmode
    pg_flags = []
    if statement_timeout_ms and int(statement_timeout_ms) > 0:
        pg_flags.append(f'-c statement_timeout={int(statement_timeout_ms)}')
    if lock_timeout_ms and int(lock_timeout_ms) > 0:
        pg_flags.append(f'-c lock_timeout={int(lock_timeout_ms)}')
    if idle_tx_timeout_ms and int(idle_tx_timeout_ms) > 0:
        pg_flags.append(f'-c idle_in_transaction_session_timeout={int(idle_tx_timeout_ms)}')
    if pg_flags:
        opts['options'] = ' '.join(pg_flags)
    return opts


# Database
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': config('DB_NAME', default='workpulse'),
        'USER': config('DB_USER', default='postgres'),
        'PASSWORD': config('DB_PASSWORD', default='postgres'),
        'HOST': config('DB_HOST', default='localhost'),
        'PORT': config('DB_PORT', default='5432'),
        'CONN_MAX_AGE': DB_CONN_MAX_AGE,
        'CONN_HEALTH_CHECKS': True,
        'OPTIONS': build_pg_options(),
    }
}

# Auto-parse DATABASE_URL if provided by cloud platforms (Render, Neon, Supabase, Railway)
DATABASE_URL = config('DATABASE_URL', default=None)
if DATABASE_URL:
    from urllib.parse import urlparse, unquote, parse_qs
    parsed = urlparse(DATABASE_URL)
    sslmode = parse_qs(parsed.query).get('sslmode', [None])[-1]
    # Enable SSL for cloud PostgreSQL (Render, Neon, Supabase, AWS, etc.)
    hostname = (parsed.hostname or '').lower()
    if not sslmode and hostname.endswith(('.render.com', '.neon.tech', '.supabase.co')):
        sslmode = 'require'

    DATABASES['default'] = {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': parsed.path.lstrip('/'),
        'USER': unquote(parsed.username) if parsed.username else 'postgres',
        'PASSWORD': unquote(parsed.password) if parsed.password else '',
        'HOST': parsed.hostname or 'localhost',
        'PORT': str(parsed.port or 5432),
        'CONN_MAX_AGE': DB_CONN_MAX_AGE,
        'CONN_HEALTH_CHECKS': True,
        'OPTIONS': build_pg_options(
            connect_timeout=config('DB_CONNECT_TIMEOUT', default=4, cast=int),
            sslmode=sslmode,
        ),
    }

# Custom user model
AUTH_USER_MODEL = 'accounts.User'

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 8}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = '/static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
}

# Media files
MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / 'media'

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# REST Framework
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': (
        'rest_framework_simplejwt.authentication.JWTAuthentication',
    ),
    'DEFAULT_PERMISSION_CLASSES': (
        'rest_framework.permissions.IsAuthenticated',
    ),
    'DEFAULT_FILTER_BACKENDS': (
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ),
    'DEFAULT_PAGINATION_CLASS': 'common.pagination.StandardResultsSetPagination',
    'PAGE_SIZE': 20,
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_THROTTLE_CLASSES': [
        'rest_framework.throttling.AnonRateThrottle',
        'rest_framework.throttling.UserRateThrottle',
    ],
    'DEFAULT_THROTTLE_RATES': {
        'anon': '30/minute',
        'user': '120/minute',
        'auth_login': '10/minute',
        'auth_recovery': '5/minute',
        'auth_refresh': '30/minute',
        'auth_invite': '10/minute',
    },
    'EXCEPTION_HANDLER': 'common.exceptions.custom_exception_handler',
    'DEFAULT_RENDERER_CLASSES': (
        'rest_framework.renderers.JSONRenderer',
    ),
    'DATETIME_FORMAT': '%Y-%m-%dT%H:%M:%SZ',
    'DATE_FORMAT': '%Y-%m-%d',
    'TIME_FORMAT': '%H:%M:%S',
}

# JWT Settings
SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=30),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'ROTATE_REFRESH_TOKENS': True,
    'BLACKLIST_AFTER_ROTATION': True,
    'UPDATE_LAST_LOGIN': True,
    'ALGORITHM': 'HS256',
    'SIGNING_KEY': config('JWT_SIGNING_KEY', default=SECRET_KEY),
    'AUTH_HEADER_TYPES': ('Bearer',),
    'AUTH_HEADER_NAME': 'HTTP_AUTHORIZATION',
    'USER_ID_FIELD': 'id',
    'USER_ID_CLAIM': 'user_id',
    'TOKEN_TYPE_CLAIM': 'token_type',
    'JTI_CLAIM': 'jti',
    'TOKEN_OBTAIN_SERIALIZER': 'apps.accounts.serializers.CustomTokenObtainPairSerializer',
}

# CORS Settings
CORS_ALLOW_ALL_ORIGINS = config('CORS_ALLOW_ALL_ORIGINS', default=True, cast=bool)
CORS_ALLOWED_ORIGIN_REGEXES = [
    r"^https:\/\/.*\.vercel\.app$",
    r"^https:\/\/.*\.onrender\.com$",
    r"^http:\/\/localhost:\d+$",
]
CORS_ALLOWED_ORIGINS = config(
    'CORS_ALLOWED_ORIGINS',
    default='http://localhost:5173,http://localhost:3000,https://work-pulse-ecru.vercel.app',
    cast=Csv()
)
CORS_ALLOW_CREDENTIALS = True

from corsheaders.defaults import default_headers  # noqa: E402
CORS_ALLOW_HEADERS = list(default_headers) + [
    'x-business-id',
    'x-attendance-version',
    'x-attendance-day',
]

# CSRF
CSRF_TRUSTED_ORIGINS = config(
    'CSRF_TRUSTED_ORIGINS',
    default='http://localhost:5173,http://localhost:3000,https://work-pulse-ecru.vercel.app,https://*.vercel.app,https://*.onrender.com',
    cast=Csv()
)

# drf-spectacular
SPECTACULAR_SETTINGS = {
    'TITLE': 'Arboris Group API',
    'DESCRIPTION': 'Workforce Management, Attendance, Payroll & Business Management SaaS API',
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
    'COMPONENT_SPLIT_REQUEST': True,
    'SCHEMA_PATH_PREFIX': '/api/v1/',
    'TAGS': [
        {'name': 'Auth', 'description': 'Authentication & user management'},
        {'name': 'Businesses', 'description': 'Business management'},
        {'name': 'Branches', 'description': 'Branch management'},
        {'name': 'Employees', 'description': 'Employee management'},
        {'name': 'Attendance', 'description': 'Attendance management'},
        {'name': 'Shifts', 'description': 'Shift management'},
        {'name': 'Leaves', 'description': 'Leave management'},
        {'name': 'Payroll', 'description': 'Payroll management'},
        {'name': 'Advances', 'description': 'Salary advances & loans'},
        {'name': 'Expenses', 'description': 'Expense & cashbook management'},
        {'name': 'Reports', 'description': 'Reports & analytics'},
        {'name': 'Notifications', 'description': 'Notification management'},
        {'name': 'Subscriptions', 'description': 'Subscription management'},
        {'name': 'Platform', 'description': 'Platform administration'},
    ],
}

# Celery
CELERY_BROKER_URL = config('CELERY_BROKER_URL', default='redis://localhost:6379/0')
CELERY_RESULT_BACKEND = config('CELERY_RESULT_BACKEND', default='redis://localhost:6379/0')
CELERY_ACCEPT_CONTENT = ['json']
CELERY_TASK_SERIALIZER = 'json'
CELERY_RESULT_SERIALIZER = 'json'
CELERY_TIMEZONE = 'UTC'
CELERY_BEAT_SCHEDULER = 'django_celery_beat.schedulers:DatabaseScheduler'

# Cache configuration (Safe fallback to LocMemCache if REDIS_URL is unconfigured or localhost)
REDIS_URL = config('REDIS_URL', default='').strip()

if REDIS_URL and not REDIS_URL.startswith('redis://localhost') and not REDIS_URL.startswith('redis://127.0.0.1'):
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.redis.RedisCache',
            'LOCATION': REDIS_URL,
        }
    }
else:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'workpulse-locmem-cache',
        }
    }

# File Upload
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024  # 10MB
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024  # 10MB
ALLOWED_UPLOAD_EXTENSIONS = ['.jpg', '.jpeg', '.png', '.pdf', '.doc', '.docx', '.xls', '.xlsx']
MAX_UPLOAD_SIZE = 10 * 1024 * 1024  # 10MB

# Email
EMAIL_BACKEND = config('EMAIL_BACKEND', default='django.core.mail.backends.console.EmailBackend')
EMAIL_HOST = config('EMAIL_HOST', default='localhost')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='noreply@workpulse.com')
FRONTEND_URL = config('FRONTEND_URL', default='http://localhost:5173')
PASSWORD_RESET_TIMEOUT = config('PASSWORD_RESET_TIMEOUT', default=3600, cast=int)

# Logging
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {process:d} {thread:d} {message}',
            'style': '{',
        },
        'simple': {
            'format': '{levelname} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
        'file': {
            'class': 'logging.FileHandler',
            'filename': BASE_DIR / 'logs' / 'workpulse.log',
            'formatter': 'verbose',
        },
    },
    'root': {
        'handlers': ['console', 'file'],
        'level': 'INFO',
    },
    'loggers': {
        'django': {
            'handlers': ['console', 'file'],
            'level': 'INFO',
            'propagate': False,
        },
        'apps': {
            'handlers': ['console', 'file'],
            'level': 'DEBUG',
            'propagate': False,
        },
    },
}

# Ensure logs directory exists
os.makedirs(BASE_DIR / 'logs', exist_ok=True)

# Application constants
EMPLOYEE_CODE_PREFIX = config('EMPLOYEE_CODE_PREFIX', default='WP')
MAX_EMPLOYEES_FREE_PLAN = 10
MAX_BRANCHES_FREE_PLAN = 1
TRIAL_PERIOD_DAYS = 14

