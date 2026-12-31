# Phase 6 — Security and Reliability (`6.01`–`6.03`, In Progress)

Tracks role/tenant access verification, safe startup config, auth controls across workers, document/GPS/selfie evidence protection, audit trails, and destructive command guards.

## Completed Tasks

### 6.01 — Role and Tenant Access Matrix
- Added `backend/tests/test_role_tenant_matrix.py` exercising all 7 personas (**Owner, HR Manager, Accountant, Branch Manager, Supervisor, Employee, Platform Superadmin**) plus anonymous callers and cross-company `X-Business-ID` switches across:
  - Employees directory, self profile, peer profile isolation
  - Excel exports (`export-excel/`, `private, no-store`)
  - Private employee documents (`documents/`, `BANK_STATEMENT` gating on `employee.view_bank`, branch scoping)
  - Payroll runs & payslips, monthly ledger, audit logs, owner-only company settings, and platform controls (`toggle-status`, `/api/v1/health/workers/`)
- **Real bug found & fixed:** `EmployeeDocumentViewSet.get_serializer()` in `apps/employees/views.py` raised a **500 `AttributeError`** on `GET /api/v1/employees/documents/` (`ListSerializer` has no `.fields`). Fixed to unwrap `getattr(serializer, 'child', serializer)`, added `.order_by('-created_at', 'pk')`, and added `PrivateListMixin` (`Cache-Control: private, no-store`).
- **Verified:** **33/33** passing (`test_role_tenant_matrix.py`, `test_workforce_api.py`).

### 6.02 — Safe Production Configuration & Secret Inventory
- Added `backend/config/settings/security.py` (`validate_production_config()`) and wired it into `backend/config/settings/production.py`:
  - Defaults `CORS_ALLOW_ALL_ORIGINS` to `False`, removes wildcard defaults from `ALLOWED_HOSTS` and `CORS_ALLOWED_ORIGINS`.
  - Fails fast (`ImproperlyConfigured`) on `DEBUG=True`, missing/placeholder/short (`< 32` chars) `SECRET_KEY` or `JWT_SIGNING_KEY`, empty or wildcard `ALLOWED_HOSTS` / `CORS_ALLOWED_ORIGINS`, `CORS_ALLOW_ALL_ORIGINS=True`, SQLite engine, or blank `DATABASE_URL`.
- **Git hygiene verified:** `git ls-files '*env*'` confirms neither `backend/.env` nor `frontend/.env` is tracked.
- **Credential Inventory (key names only — zero secret values recorded):**

| Variable | Scope | Pre-release rotation status |
| --- | --- | --- |
| `DATABASE_URL` | Render PostgreSQL (`workpulse_db_renewal`) | **Rotate before public launch** if credentials ever lived on developer machines; restrict to Render private env |
| `SECRET_KEY` | Django signing/sessions/reset tokens | **Use Render-generated strong secret** (≥ 32 chars, distinct from local `.env`) |
| `JWT_SIGNING_KEY` | JWT HS256 signing | **Generate & rotate independently** of `SECRET_KEY` (≥ 32 chars) |
| `REDIS_URL` / `CELERY_BROKER_URL` | Shared cache & Celery broker | **Provision dedicated managed Redis** with TLS (`rediss://`) before multi-instance release |
| `EMAIL_HOST_PASSWORD` | SMTP delivery (reset & invite mail) | **Use provider-scoped API key/app password** in Render env only |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | Optional private S3 storage (`USE_S3=True`) | **Least-privilege IAM user** scoped to the single private bucket |
| `SENTRY_DSN` | Error monitoring | Set in Render env (`send_default_pii=False` already enabled) |

- **Deployment note:** `render.yaml` currently sets `CORS_ALLOWED_ORIGINS="https://*.vercel.app,http://localhost:5173"` — replace the wildcard with the exact production frontend origin (e.g. `https://work-pulse-ecru.vercel.app`) before release so `production.py` passes startup validation.
- **Verified:** **16/16** passing (`tests/test_security_config.py`, including fresh subprocess `production.py` startup rejection).

### 6.03 — Cross-Process Authentication Controls
- Added dedicated Redis-backed DRF `ScopedRateThrottle` limits in `config/settings/base.py` and `apps/accounts/views.py`:
  - `auth_login`: `10/minute` (`LoginView`)
  - `auth_recovery`: `5/minute` (`ForgotPasswordView`, `ResetPasswordView`)
  - `auth_refresh`: `30/minute` (`SessionRefreshView`)
  - `auth_invite`: `10/minute` (`InvitationAcceptView`)
- Updated `config/settings/testing.py`, `testing_postgres.py`, and `testing_redis.py` with permissive test rates plus ephemeral `LOCAL_TEST_SECRET_KEY` / `LOCAL_TEST_JWT_KEY` support for sibling test workers (still 100% isolated from `.env`).
- Verified **two separate Django OS processes** sharing a DB + loopback TCP RESP2 Redis server (`tests/test_auth_controls_cross_process.py`): rotated token replay (`401`), logout revocation (`401`), password reset revocation (`401`), and shared `auth_login`/`auth_recovery`/`auth_invite` rate limits (`429`).
- **Verified:** cross-process auth test (**1/1**), `test_password_recovery.py` + `test_invitations.py` + `test_session_startup.py` (**8/8**), frontend cross-tab `session.test.js` (**7/7**).

## Remaining Phase 6 Tasks

- **6.04:** Protect documents, GPS and selfie evidence.
- **6.05:** Complete the audit trail.
- **6.06:** Guard destructive and setup commands.
