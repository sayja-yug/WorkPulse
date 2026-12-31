# Phase 6 — Security and Reliability (`6.01`–`6.06`, Complete)

Phase 6 is **complete**. Zero database schema or data migrations were introduced.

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

### 6.04 — Documents, GPS & Selfie Evidence Protection
- Added `backend/common/uploads.py` (`validate_uploaded_file()`, `make_download_token()`, `verify_download_token()`):
  - Rejects unsupported extensions, empty files, and oversized uploads (`> 10 MB` documents, `> 5 MB` selfies); strips path traversal (`../`).
  - Short-lived HMAC-signed download tokens (`TimestampSigner`, TTL `300s`).
- Hardened `EmployeeDocumentSerializer` (`validate_file()`) and `EmployeeDocumentViewSet`:
  - Added `GET /api/v1/employees/documents/{id}/download-link/` (`permission_map: ['employee.view']`, branch/bank-scoped via `get_object()`).
  - Added `GET /api/v1/employees/documents/download/?token=...` streaming attachments with `Cache-Control: private, no-store` and `X-Content-Type-Options: nosniff`; tampered/expired tokens return `403`.
- Hardened `CheckInPunchSerializer` (`apps/attendance/serializers.py`):
  - Requires `latitude` and `longitude` together (`[-90, 90]`, `[-180, 180]`), `accuracy` in `[0, 5000]m`, and selfie extension in `{.jpg, .jpeg, .png, .webp}` ≤ `5 MB`.
  - **Capture acceptance:** valid mobile GPS+selfie and web no-GPS check-in pass cleanly; invalid coordinates/selfies are rejected.
- **Retention policy note:** private documents & punch evidence stay scoped per company/branch and are removed via soft/hard offboarding retention policies defined before public launch (`S3` private ACL + `AWS_QUERYSTRING_EXPIRE=3600` already enforced when `USE_S3=True`).
- **Verified:** **5/5** passing (`test_evidence_protection.py` + `test_api_contracts.py` OpenAPI validation).

### 6.05 — Complete Audit Trail
- Upgraded `AuditMiddleware` in `backend/common/middleware.py`:
  - **Bug fixed:** now reads `api_request.user` from DRF `renderer_context` so **JWT-authenticated writes** actually record the actor and authorized company.
  - Logs all mutating requests (`POST`/`PUT`/`PATCH`/`DELETE`) with `metadata.outcome` (`success` / `denied` / `failed`), `status_code`, `path`, target `resource_type`/`resource_id`, and masked payload.
  - Added recursive `mask_sensitive_data()` (masks passwords, tokens, refresh/access JWTs, authorization, bank account/IFSC/PAN/Aadhaar/UPI, API keys, OTP/CVV; converts non-JSON objects safely).
  - Added thread-safe `AuditMiddleware.metrics_snapshot()` (`recorded`, `failures`) and structured error logging so audit sink failures are observable without breaking primary business writes.
- **Verified:** **9/9** passing (`test_audit_trail.py` + `test_role_tenant_matrix.py`).

### 6.06 — Destructive & Demo Command Guards
- Added shared `backend/common/command_guards.py` (`require_safe_local_environment()`):
  - Refuses `production` settings modules, non-loopback PostgreSQL hosts, and `DEBUG=False` outside test settings **before any database write**.
  - Requires explicit `--confirm` on destructive `clean_slate` even locally.
- Wired into `clean_slate.py`, `seed_demo_data.py`, `seed_role_accounts.py`, and `seed_trinetra.py`.
- Verified deployment scripts (`backend/build.sh`, `backend/Dockerfile`, `render.yaml`, `docker-compose.yml`) never invoke demo-seeding or destructive commands.
- **Verified:** **11/11** passing (`tests/test_command_guards.py`).
