# Phase 8 — Release and Monitoring (`8.01`–`8.03` Complete; `8.04`–`8.05` Awaiting Owner Dashboards)

Tracks local release packaging rehearsal, backup/migration/rollback drills, operational monitoring, staging validation, and owner-approved production release.

## Completed Tasks

### 8.01 — Local Release Packaging Rehearsal
- **Python dependencies (`pip check`):** **No broken requirements found.**
- **Production startup check (`manage.py check --deploy` with `config.settings.production` & ephemeral strong keys, explicit hosts/CORS):** **`rc=0`**, **0 security/deploy errors** (only the 32 documented OpenAPI baseline warnings).
- **Static asset packaging (`collectstatic --no-input --clear` with `CompressedManifestStaticFilesStorage`):** **`rc=0`**, **154 static files copied, 444 post-processed**.
- **Deployment script hygiene:**
  - `backend/build.sh` runs `requirements/production.txt`, `collectstatic --no-input`, and `migrate --check` — **zero demo-data seeding**.
  - `backend/Dockerfile` uses `requirements/production.txt` and Gunicorn.
  - `render.yaml` specifies `DJANGO_SETTINGS_MODULE=config.settings.production`, `healthCheckPath=/api/v1/health/`, and `USE_SQLITE=False`.
- **Environment notes (honestly recorded):**
  - Docker CLI is **not installed** on this Windows host, so container image builds (`docker build`) could not be executed locally; run them in CI or on a Docker-enabled host before container deployment.
  - `frontend/Dockerfile` uses `npm install`; consider switching to `npm ci` once `package-lock.json` is verified in clean builds.
  - Replace the wildcard `https://*.vercel.app` in `render.yaml`'s `CORS_ALLOWED_ORIGINS` with the exact production frontend URL (per **6.02**) before Render release.

### 8.02 — Local Backup, Migration & Rollback Drill
- **Environment:** disposable local **PostgreSQL 18.6** (`run_disposable_pg_check.py`) with `pg_dump -Fc` and `pg_restore` into a separate empty database (`workpulse_restore_drill`). Zero real/remote databases touched.
- **Measured Recovery Drill Results:**

| Step | Time (ms) | Notes |
| --- | ---: | --- |
| `pg_dump -Fc` backup | **792.9 ms** | `252,514 B` (~246.6 kB) custom-format archive |
| Rollback migrations (`0002 → 0001`) | **2,836.0 ms** | `attendance`, `expenses`, `payroll`; balances & payslips intact |
| Re-forward migrations (`0001 → 0002`) | **1,178.5 ms** | Indexes restored cleanly |
| `pg_restore` into empty DB | **2,911.2 ms** | **< 3 s local RTO** (network/volume time scales with DB size) |

- **Restored integrity verified exact:** `businesses=1`, `employees=1`, `attendance=1`, `payroll_runs=1`, `payslips=1`, `cash_transactions=2`, `gross=30,187.50`, `net=25,087.50`, `cash_balance=37,499.50`.
- **Standard Rollback Runbook:**
  1. Freeze writes / put maintenance notice if mid-incident.
  2. Roll back code deploy on Render to previous known-good Git commit.
  3. Reverse only incompatible schema migrations (`manage.py migrate <app> <prev> --noinput`).
  4. If data corruption occurred, restore pre-release `pg_dump -Fc` backup into a clean DB, verify row counts & financial balances (`SELECT count(*)`, `payroll_runs` totals, `cash_transactions` net), then swap connection string.
  5. Re-run `GET /api/v1/health/` and read-only smoke checks.
- **Release Stop Conditions (halt rollout immediately if any trigger):**
  - `manage.py check --deploy` or `migrate --check` exits non-zero.
  - Pre-release backup missing, unreadable, or restore test fails.
  - `/api/v1/health/` returns non-`200` for > 60 s post-deploy.
  - Elevated `5xx` error rate (> 1%), `AuditMiddleware` failure counter rising, or payroll/cashbook balance mismatch.

### 8.03 — Operational Monitoring & Alert Response Guide
- Added `backend/common/monitoring.py` (`record_request()`, `record_slow_query()`, `operational_snapshot()`, `evaluate_alerts()`), aggregating DB health, request timing/errors/slow queries, cache metrics, delivery metrics, audit failures, and Celery queue backlog.
- Exposed superadmin-only `GET /api/v1/health/metrics/` (`Cache-Control: private, no-store`; optional `?inspect_workers=true`), zero credentials leaked.
- **Alert Routing Table & Response Guide:**

| Alert Code | Threshold | Severity | Route | Immediate Action |
| --- | --- | --- | --- | --- |
| `db_down` | DB check != `connected` | Critical | `pager` | Verify PostgreSQL status, connection count, and `DATABASE_URL`; halt writes if unavailable |
| `high_5xx_rate` | `> 1%` over ≥ 10 requests | Critical | `pager` | Inspect Sentry + Render logs, check recent deploy, roll back if correlated |
| `audit_failures` | `failures > 0` | Critical | `pager` | Check DB write health/table space on `audit_logs`; restore audit sink before continuing sensitive operations |
| `slow_queries` | any query `>= 500 ms` | Warning | `ops-channel` | Run `EXPLAIN (ANALYZE, BUFFERS)` on culprit query; check Phase 3 indexes and `statement_timeout` |
| `cache_failures` | `errors > 0` or `circuit_skips > 0` | Warning | `ops-channel` | Check Redis reachability; system stays fail-open to PostgreSQL while breaker cools down |
| `delivery_failures` | `failed > 0` | Warning | `ops-channel` | Inspect SMTP/provider status; replay idempotent tasks once recovered |
| `worker_backlog_high` | `queue_backlog > 50` | Warning | `ops-channel` | Inspect `/api/v1/health/workers/`; verify Celery worker & Beat health and scale workers if needed |

- **Verified:** **5/5** passing (`test_operational_monitoring.py` + `test_api_contracts.py` OpenAPI validation). *(`backend/tests/` stays local per `.gitignore`.)*

### 8.04 & 8.05 — Staging & Production Release Readiness (Action Needed in Owner Dashboards)
- **Config hardened in repo (`render.yaml`):**
  - Added `JWT_SIGNING_KEY` (`generateValue: true`) so JWT signing is rotated independently of `SECRET_KEY`.
  - Replaced wildcard `CORS_ALLOWED_ORIGINS="https://*.vercel.app,http://localhost:5173"` with explicit origin `https://work-pulse-ecru.vercel.app` (satisfies Phase 6.02 `validate_production_config()` startup guard).
- **Live probe results (read-only, zero test data created):**
  - `https://work-pulse-ecru.vercel.app` → **`DEPLOYMENT_NOT_FOUND`** on Vercel (update `CORS_ALLOWED_ORIGINS` if your live Vercel URL changed).
  - No `render` or `vercel` CLI is installed locally, and `backend/.env` no longer sets `DATABASE_URL` (note: all **3.05** schema-only migrations were already applied and verified on `workpulse_db_renewal` with zero pending migrations and zero data changes).
- **Remaining Owner Steps to Complete `8.04` (Staging) & `8.05` (Production):**
  1. **Staging (`8.04`):** Create isolated Render staging web service + Postgres (+ Redis if testing multi-worker cache/Celery) and Vercel preview deploy. Set strong rotated `SECRET_KEY`, `JWT_SIGNING_KEY`, exact `ALLOWED_HOSTS`, exact `CORS_ALLOWED_ORIGINS`, `USE_SQLITE=False`, `DEBUG=False`, `DJANGO_SETTINGS_MODULE=config.settings.production`. Verify `/api/v1/health/` → `200`, login/company switch, and `/api/v1/health/metrics/` (as superadmin).
  2. **Production (`8.05`):**
     - Take a pre-release Render PostgreSQL snapshot/backup.
     - Deploy exact GitHub `master` revision to Render (`build.sh` runs `migrate --check`, zero demo seeding) and Vercel (`frontend/`, `npm run build`).
     - Run read-only checks only: `GET /api/v1/health/` (`200`), `GET /api/v1/businesses/public-list/` (`200`), superadmin `GET /api/v1/health/metrics/` (`overall_status: healthy`), and confirm zero unexpected `5xx` errors or audit failures.
     - Do **not** add test/demo data in production.
     - If any **8.02** stop condition triggers, roll back Render deploy to previous commit immediately.
