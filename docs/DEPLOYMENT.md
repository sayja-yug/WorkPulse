# WorkPulse Deployment Guide & Infrastructure Architecture

## 1. Live Production Architecture

- **Frontend (Vercel):** `https://work-pulse-psi.vercel.app` (Static Vite SPA with `frontend/vercel.json` rewrite)
- **Backend API (Render):** `https://workpulse-api-5jxb.onrender.com` (Python 3.11.9, Gunicorn + WhiteNoise, `rootDir: backend`)
- **Database (Render PostgreSQL):** Managed PostgreSQL with `CONN_MAX_AGE=60`, `CONN_HEALTH_CHECKS=True`, and query/lock timeouts configured in `backend/config/settings/base.py`
- **Cache & Async Queue (Optional Redis + Celery):** Fail-open Redis cache (`common/cache.py`) and Celery worker/Beat (`config/celery.py`)
- **Object Storage (Optional):** S3-compatible storage when `USE_S3=True`

> See [render.yaml](../render.yaml) and [PHASE_8_RELEASE_MONITORING.md](PHASE_8_RELEASE_MONITORING.md) for the exact release configuration, verified probe results, and rollback runbook.

---

## 2. Production Environment Variables

Startup validation (`backend/config/settings/security.py`) runs on import in `config.settings.production` and fails fast if any value is missing or unsafe.

### Backend (Render Dashboard / `render.yaml`)
```ini
PYTHON_VERSION=3.11.9
DEBUG=False
DJANGO_SETTINGS_MODULE=config.settings.production
USE_SQLITE=False
SECRET_KEY=<strong-random-32+-chars>
JWT_SIGNING_KEY=<separate-strong-random-32+-chars>
DATABASE_URL=postgresql://<user>:<password>@<host>/<db>?sslmode=require
ALLOWED_HOSTS=.onrender.com,localhost,127.0.0.1
CORS_ALLOWED_ORIGINS=https://work-pulse-psi.vercel.app
CORS_ALLOW_ALL_ORIGINS=False
```

Rules enforced by `validate_production_config()`:
- **No wildcards (`*`)** in `ALLOWED_HOSTS` or `CORS_ALLOWED_ORIGINS` (use `.onrender.com` leading-dot syntax for Render hosts; Vercel preview domains are handled by `CORS_ALLOWED_ORIGIN_REGEXES`).
- **No trailing slash (`/`)** on origins in `CORS_ALLOWED_ORIGINS` (avoids `corsheaders.E014`).
- `SECRET_KEY` and `JWT_SIGNING_KEY` must each be **≥ 32 characters** with no placeholder markers.
- `USE_SQLITE=False` and valid PostgreSQL `DATABASE_URL` required.

Optional integrations:
```ini
REDIS_URL=rediss://default:<token>@<host>:6379
USE_S3=True
AWS_ACCESS_KEY_ID=<key>
AWS_SECRET_ACCESS_KEY=<secret>
AWS_STORAGE_BUCKET_NAME=<bucket>
AWS_S3_REGION_NAME=<region>
SENTRY_DSN=<dsn>
DEFAULT_FROM_EMAIL=notifications@workpulse.com
```

### Frontend (Vercel)
```ini
VITE_API_BASE_URL=https://workpulse-api-5jxb.onrender.com
VITE_APP_TITLE=WorkPulse
```

---

## 3. Build & Start Commands

### Backend on Render (`rootDir: backend`)
- **Build Command:** `bash build.sh`
  - Installs `requirements/production.txt`
  - Runs `python manage.py collectstatic --no-input`
  - Runs `python manage.py migrate --check` (**no demo-data seeding**)
- **Start Command:** `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT` (tuned via `backend/gunicorn.conf.py`: `WEB_CONCURRENCY=1`, `GUNICORN_THREADS=4`, worker recycling & graceful timeouts)
- **Health Check Path:** `/api/v1/health/`

### Frontend on Vercel (`rootDir: frontend`)
- **Build Command:** `npm run build`
- **Output Directory:** `dist`
- **SPA Rewrite (`frontend/vercel.json`):** routes all paths to `/index.html`

---

## 4. Production Verification Checklist

- [x] `validate_production_config()` blocks weak keys, `DEBUG=True`, SQLite, and wildcard hosts/CORS
- [x] HTTPS enforced everywhere with HSTS (`max-age=31536000; includeSubDomains; preload`), `nosniff`, and `X-Frame-Options: DENY`
- [x] Zero hardcoded secrets and zero demo-data seeding in build/deploy scripts
- [x] Exact CORS allowlist verified live (`https://work-pulse-psi.vercel.app` allowed, untrusted origin blocked, preflight `200`)
- [x] `GET /api/v1/health/` returns `200` with PostgreSQL connectivity status
- [x] Unauthenticated `/api/v1/health/metrics/`, `/api/v1/health/workers/`, `/api/v1/auth/me/`, and `/api/v1/employees/` return `401`
- [x] Public `/api/v1/schema/` returns `404`
- [x] Rate limiting active on auth endpoints (`auth_login`, `auth_recovery`, `auth_refresh`, `auth_invite`)
- [ ] Rotate `SECRET_KEY` and add an independent `JWT_SIGNING_KEY` in Render Dashboard
- [ ] Confirm automated/manual PostgreSQL backup policy in Render Dashboard
