# Phase 7 — Scale and End-to-End Testing (`7.01`–`7.06`, Complete)

Phase 7 is **complete**. Zero database schema or data migrations were introduced.

## Completed Tasks

### 7.01 — PostgreSQL Concurrency
- **Environment:** disposable local **PostgreSQL 18.6** via `run_disposable_pg_check.py` (separate DB connections per thread, synchronized with `threading.Barrier`).
- **Real concurrency bug found & fixed:** `PayrollService.approve_and_lock()` (`apps/payroll/services.py`) relied solely on callers holding the row lock. Added `PayrollRun.objects.select_for_update().get(pk=payroll_run.pk)` and rejected `APPROVED`/`LOCKED` reruns so direct concurrent service calls cannot double-approve.
- **Verified (`tests/test_postgres_concurrency.py`, 5/5 passed live on PG 18.6):**
  - Simultaneous attendance correction reviews → 1 success, 1 conflict, single decision
  - Simultaneous leave approvals → 1 success, 1 error, `LeaveBalance.used` deducted exactly once (`2.00`)
  - Simultaneous advance approvals → `[200, 400]`, single decision preserved
  - Simultaneous `approve_and_lock()` calls → 1 success, 1 error, single `Payslip` created
  - 5 distinct concurrent cashbook entries + 2 duplicate-reference retries (`CONC-REF-1`) → exact 6 rows, 1 deduped reference, exact `₹600.00` balance

### 7.02 — Normal-Load Read Performance (Cold & Warm)
- **Environment:** disposable local **PostgreSQL 18.6** (`run_disposable_pg_check.py`), **200 employees**, **6,000 attendance rows**, 1,000 punches, 60 history rows, 100 cash transactions, 50 approved expenses, 1 payroll run, Phase 3.05 indexes active. 1 cold + 10 warm requests per route.
- **Real bug found & fixed:** `GET /api/v1/businesses/{id}/stats/` threw **500 `AttributeError`** (`business.branches` → `TenantModel` generates `branchs`). Fixed in `apps/businesses/views.py` to query `Branch`, `Department`, and `Employee` directly.

| Route | Max Q | Cold ms | Warm p50 ms | Warm p95 ms | < 150 ms |
| --- | ---: | ---: | ---: | ---: | --- |
| Health | 1 | 2,387.38 | 2.23 | 3.07 | PASS |
| Branches | 11 | 218.18 | 48.24 | 54.08 | PASS |
| Departments | 9 | 54.50 | 37.06 | 56.60 | PASS |
| Designations | 9 | 53.57 | 38.84 | 55.99 | PASS |
| Shifts | 6 | 31.34 | 35.72 | 45.24 | PASS |
| Holidays | 8 | 35.79 | 36.62 | 46.22 | PASS |
| Business stats | 10 | 45.84 | 34.83 | 44.39 | PASS |
| Employees list | 9 | 111.52 | 74.60 | 99.70 | PASS |
| Employee detail | 9 | 59.94 | 56.91 | 71.40 | PASS |
| Employment history | 8 | 62.22 | 51.16 | 58.72 | PASS |
| Attendance register | 12 | 68.74 | 55.84 | 65.93 | PASS |
| Attendance history | 13 | 87.85 | 67.65 | 80.60 | PASS |
| Dashboard punches | 11 | 53.63 | 57.70 | 76.10 | PASS |
| Reports overview | 22 | 462.68 | 329.47 | 542.56 | **SLOW** |
| Payroll runs | 8 | 38.79 | 42.80 | 48.76 | PASS |
| Provisional statements | 13 | 121.83 | 134.87 | 139.88 | PASS *(was 215.87 in 3.02)* |
| Expenses list | 7 | 45.78 | 44.04 | 53.46 | PASS |
| Expense categories | 7 | 37.98 | 36.52 | 60.79 | PASS |
| Monthly ledger | 18 | 327.89 | 325.98 | 472.17 | **SLOW** |
| Audit logs | 5 | 23.27 | 20.56 | 25.22 | PASS |

- **Result:** **18/20 (90.0%)** routes meet warm `p95 < 150 ms` (vs 95% SRS target).
- **Gap note (honestly recorded):** `Reports overview` (22 q, 542.56 ms p95) and `Monthly ledger` (18 q, 472.17 ms p95) aggregate across 6,000 attendance rows / multi-table finance data in-request and are the top follow-up optimization candidates (SQL pushdown or short-TTL scoped caching). Minor warning noted: `ExpenseCategory` list pagination lacks explicit `.order_by()`.

### 7.03 — 500-Employee Payroll Lifecycle Target
- **Environment:** disposable local **PostgreSQL 18.6** (`run_disposable_pg_check.py`), **500 employees** (350 hourly, 150 monthly) × **30 days = 15,000 attendance records**, all linked to user accounts.

| Stage | Time (ms) | SQL queries | Target |
| --- | ---: | ---: | --- |
| `calculate` | **885.4 ms** | 18 | **PASS (< 10,000 ms, 11.3× headroom)** |
| `approve_and_lock` | **200.7 ms** | 16 | Separate timing reported |
| `disburse` | **250.1 ms** | 13 | Separate timing reported |

- **Totals verified exact:** `gross=15,318,750.00`, `deductions=2,193,000.00`, `net=13,125,750.00` (`gross - deductions == net`).
- **Row counts verified exact:** `items=500`, `payslips=500`, `payments=500`, `notifications=500`.

### 7.04 — Browser Performance and Layouts
- **Production build (`vite build`, 27.08 s):** `index.html` 1.14 kB (0.61 kB gzip), CSS 55.02 kB (10.56 kB gzip), entry JS 315.32 kB (100.76 kB gzip), lazy `Dashboard` chunk 420.41 kB (116.12 kB gzip); all routes code-split cleanly.
- **Headless Google Chrome (`--headless=new`) against built SPA (`frontend/dist`):**

| Profile | FCP (ms) | DCL (ms) | Load (ms) | Horizontal overflow | < 1,200 ms |
| --- | ---: | ---: | ---: | --- | --- |
| Desktop (`1440×900`) | **488 ms** | 359 ms | 360 ms | `false` | **PASS** |
| Mobile (`390×844`) | **268 ms** | 138 ms | 139 ms | `false` | **PASS** |

- **Verified:** `npm run typecheck` **0 errors**, `node --test src/api/*.test.js` **21/21 passed**, `vite build` clean. Authenticated permission-specific navigation/dashboard checks run via unit & API RBAC tests (`test_role_tenant_matrix.py`, `session.test.js`); full end-to-end journeys follow in **7.05**.

### 7.05 — End-to-End Journeys Against Local Services
- Added `backend/tests/test_e2e_journeys.py` and executed live on disposable **PostgreSQL 18.6** (`run_disposable_pg_check.py`):
  - Owner & employee JWT sign-in, `/me/businesses/`, and company switch (`Alpha ↔ Beta`)
  - Branch, department, designation, employee, and effective salary structure creation
  - Attendance mark → employee correction request → owner `PATCH` approval
  - Leave request → owner approval
  - Payroll run create → `calculate` → `approve` (`Payslip`) → `disburse` (`SalaryPayment`); employee sees own payslip only
  - Reports (`overview`, `punches`), monthly ledger, cashbook entry + reversal
  - Logout blacklists refresh token (`401` on replay)
- **Verified:** **1/1 passed live on PostgreSQL 18.6** (12.20 s).

### 7.06 — Repeatable Full-Stack Regression Runner
- Added `backend/run_regression.py` (`python backend/run_regression.py`) enforcing 7 sequential isolated checks and failing on any error or OpenAPI warning regression (`OPENAPI_WARNING_BASELINE = 36`).
- **Bugs caught & fixed by the full run:**
  - Synced caller's `payroll_run` instance attributes inside `PayrollService.approve_and_lock()` after acquiring `select_for_update()` (so immediate follow-up calls see `APPROVED` without requiring a manual `refresh_from_db()`).
  - Made `tests/test_payroll_calc_budget.py` query limit engine-aware (`<= 30` on PostgreSQL where it measured `18`, `<= 45` on SQLite where `bulk_create` splits 500-row inserts).
- **Verified full run (`294.1 s` total, all 7 steps PASSED):**
  - Django check (`11.3 s`): **0 issues**
  - Migration drift check (`12.7 s`): **No changes detected**
  - OpenAPI contract check (`16.3 s`): **`errors=0, warnings=32`** (`<= 36` baseline)
  - Backend pytest suite (`203.5 s`): **`335 passed, 7 skipped, 0 failed`**
  - Frontend typecheck (`17.4 s`): **0 errors**
  - Frontend unit tests (`2.7 s`): **`21 passed, 0 failed`**
  - Frontend production build (`30.2 s`): **clean**
