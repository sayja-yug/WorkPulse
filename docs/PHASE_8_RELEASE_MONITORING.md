# Phase 8 — Release and Monitoring (`8.01`–`8.03`, `8.05` Complete; `8.04` Staging Decision Pending)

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

### 8.04 — Isolated Staging Release (Decision / Setup Pending)
- **Status:** No separate isolated Render staging web service / database currently exists (pre-release verification ran locally on disposable PostgreSQL 18.6, loopback Redis, and production-like `manage.py check --deploy` + `collectstatic` across Phases 3–8.02).
- **To close 8.04:** Either provision an isolated staging service (Render staging web service + PG + Vercel preview) and run smoke checks, **or** explicitly record a scope decision waiving separate staging for single-environment deployment.

### 8.05 — Production Release Verification (Complete — Read-Only Live Checks)
- **Deployed Git revision:** `89d2394bb49aa173817e67131e2ba52ce741836a` (`master`).
- **Live URLs:**
  - Render API: `https://workpulse-api-5jxb.onrender.com`
  - Vercel Frontend: `https://work-pulse-psi.vercel.app` (verified live bundle `/assets/index-DXp_03ec.js` targets `https://workpulse-api-5jxb.onrender.com`).
- **Dashboard fix applied during rollout:** Replaced wildcard `CORS_ALLOWED_ORIGINS` (`https://*.vercel.app,http://localhost:5173`) and removed trailing `/` so Render Dashboard now uses exact origin `https://work-pulse-psi.vercel.app` (fixed `validate_production_config()` wildcard error and `corsheaders.E014`). Stale `https://work-pulse-ecru.vercel.app` URL replaced in `render.yaml` and `backend/config/settings/base.py`.
- **Read-only live probes (zero test/demo data created, zero DB writes):**

| Check | Status | Latency | Key Headers / Evidence |
| --- | ---: | ---: | --- |
| `GET /api/v1/health/` (Vercel origin) | **200** | 737 ms (warm: 439–571 ms) | `database: connected`, `PostgreSQL`, `database_check_ms: 15.7` (warm: `1.7`), `ACAO=https://work-pulse-psi.vercel.app`, `ACAC=true`, `XCTO=nosniff`, `XFO=DENY`, `HSTS=max-age=31536000; includeSubDomains; preload` |
| `GET /api/v1/health/` (`https://evil.example.com`) | **200** | 1,122 ms | `ACAO=None` (**untrusted origin blocked**) |
| `GET /api/v1/businesses/public-list/` (Vercel origin) | **200** | 1,189 ms (warm: 421–1,147 ms) | Real DB tenant returned (`Polaris Technologies`), `CC=private, no-store`, `ACAO=https://work-pulse-psi.vercel.app` |
| `OPTIONS /api/v1/businesses/public-list/` | **200** | 452 ms | Preflight allows `authorization`, `x-business-id`, `x-attendance-version`, `x-attendance-day` |
| `OPTIONS /api/v1/auth/login/` | **200** | 445 ms | Preflight allows `POST` + `content-type` |
| `GET /api/v1/health/metrics/` (unauth) | **401** | 501 ms | `NOT_AUTHENTICATED`, `CC=private, no-store` |
| `GET /api/v1/health/workers/` (unauth) | **401** | 456 ms | `NOT_AUTHENTICATED`, `CC=private, no-store` |
| `GET /api/v1/auth/me/` (unauth) | **401** | 514 ms | `NOT_AUTHENTICATED`, `CC=private, no-store` |
| `GET /api/v1/employees/` (unauth) | **401** | 472 ms | `NOT_AUTHENTICATED`, `CC=private, no-store` |
| `GET /api/v1/schema/` (public) | **404** | 476 ms | OpenAPI schema not publicly exposed |
| `GET https://work-pulse-psi.vercel.app/` | **200** | 528 ms | `HSTS=max-age=63072000; includeSubDomains; preload` |

- **Accepted Residual Risks & Post-Release Follow-Ups:**
  1. **Secret rotation:** Rotate `SECRET_KEY` and add an independent `JWT_SIGNING_KEY` (≥ 32 chars) in Render Dashboard (previous `SECRET_KEY` and partial `DATABASE_URL` password were visible in a shared screenshot; rotate DB password if screenshot is shared outside this session).
  2. **Separate staging (`8.04`):** No isolated staging environment provisioned yet.
  3. **Render PG backup check:** Confirm automated/manual PostgreSQL backup policy in Render Dashboard.
  4. **Free-tier network RTT & cold starts:** DB check itself is **1.7–15.7 ms**; external India↔Oregon HTTPS RTT averages **421–571 ms** warm on Render free tier.
  5. **Docker CLI:** Not installed on the Windows host (`docker build` to run in CI/Docker host).
  6. **Reporting routes (`7.02`):** `Reports overview` (542.56 ms) and `Monthly ledger` (472.17 ms) remain follow-up optimization items vs 150 ms target.
