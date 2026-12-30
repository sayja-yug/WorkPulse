# Phase 4.01 — Read Classification for Caching

Based on Phase 3 measurements ([PHASE_3_PG_BASELINE.md](PHASE_3_PG_BASELINE.md), [PHASE_3_INDEX_EVAL.md](PHASE_3_INDEX_EVAL.md), [PHASE_3_CONNECTION_BUDGET.md](PHASE_3_CONNECTION_BUDGET.md)) and an audit of existing cache usage in `backend/`.

## Current Caching State

- **Active cache entry:** only `wp:public_businesses` in `apps/businesses/views.py` (`public_list()`, TTL `30s`).
  - *Issue flagged for **4.03**:* `BusinessViewSet.create()` calls `cache.delete('wp:public_businesses')` directly instead of `transaction.on_commit(...)`.
- **Unused invalidation hook:** `PermissionService.invalidate_cache()` deletes `user_perms:{user_id}:{business_id}`, but permission reads are not yet cached.
- **Local Redis note for **4.02**:** `config/settings/base.py` falls back to `LocMemCache` whenever `REDIS_URL` is empty or starts with `redis://localhost` / `redis://127.0.0.1`, so multi-process Redis tests in **4.02** need a dedicated local Redis test settings override.

## 1. Safe Cache Candidates

Low-churn reference, configuration, and permission metadata that is read repeatedly across API requests:

| Read / Data | Cache Key Scope | Max TTL | Invalidate On (`transaction.on_commit`) |
| --- | --- | ---: | --- |
| Public company selector (`GET /api/v1/businesses/public-list/`) | Global (`wp:v1:public_businesses`) | 30 s | `Business` create, update, `toggle_status` |
| Effective permission codes (`PermissionService`) | `wp:v1:perms:{business_id}:{user_id}` | 60–120 s | `BusinessMembership`, `UserRole`, `Role`, grant or `is_active` change |
| Branches list (`GET /api/v1/branches/`) | `wp:v1:branches:{business_id}:{scope_hash}` | 120–300 s | `Branch` create/update/delete, membership branch scope change |
| Departments & Designations | `wp:v1:depts:{business_id}`, `wp:v1:desigs:{business_id}` | 300 s | `Department` / `Designation` create/update/delete |
| Shifts catalog (`GET /api/v1/shifts/`) | `wp:v1:shifts:{business_id}:{scope_hash}` | 300 s | `Shift` create/update/delete |
| Holidays calendar (`GET /api/v1/attendance/holidays/`) | `wp:v1:holidays:{business_id}:{year}:{branch_scope}` | 300 s | `Holiday` create/update/delete |
| Expense categories (`GET /api/v1/expenses/categories/`) | `wp:v1:exp_cats:{business_id}` | 300 s | `ExpenseCategory` create/update/delete |
| Company dashboard counts (`GET /api/v1/businesses/{id}/stats/`) | `wp:v1:stats:{business_id}:{scope_hash}` | 30–60 s | `Branch`, `Department`, `Employee` create/update/deactivate |

*`scope_hash` encodes the caller's resolved access scope (`BUSINESS` vs sorted accessible `branch_ids` / `department_ids` / `user_id`) so restricted roles can never read another branch's or company's cached payload.*

## 2. Conditional / Deferred Summary Reads

Do **not** cache these in Phase 4 unless Phase 7 normal-load testing shows p95 > 150 ms after Phase 3 indexes and query budgets:

| Route | Phase 3 Baseline (`3.02`) | Rationale & Guardrails If Ever Cached |
| --- | --- | --- |
| `GET /api/v1/reports/overview/?month=YYYY-MM` | 22 queries, 281.81 ms median | High churn during punch/approval windows; if needed later, cap TTL ≤ 30 s and key by `business_id + scope_hash + month + data_version`. |
| `GET /api/v1/expenses/ledger/?month=YYYY-MM` | 18 queries, 298.81 ms median (now indexed `7.7×` faster via `3.05`) | Re-measure with `cash_tx_biz_date_crt_idx` and `expense_biz_status_date_idx` in Phase 7 before considering short-TTL caching. |
| `GET /api/v1/reports/punches/` | 11 queries, 51.15 ms median | Live operational view; already well under 150 ms — keep uncached. |
| `GET /api/v1/employees/` | 9 queries, 58.91 ms median | Already fast and paginated; keep uncached to avoid stale status/filter results. |

## 3. Strict Exclusions (Never Cache)

These reads must always hit PostgreSQL directly (and emit `Cache-Control: private, no-store` where applicable):

- **Payroll & pay outcomes:** `payroll/runs/*`, `payroll/items/*`, `payroll/payslips/*` (including `provisional/`), `payroll/payments/*`, `payroll/salary-structures/*`, `payroll/hourly-earnings/*`
- **Financial ledgers & balances:** `expenses/cashbook/*`, `expenses/balance/`, transactional `expenses/` list/detail, `advances/*`, `loans/*`
- **Bank, tax, identity & private files:** employee bank details, PAN/Aadhaar/government IDs, `employees/{id}/documents/*`, signed download URLs, `employees/export/`
- **Credentials, auth & recovery:** `/auth/*`, JWT access/refresh tokens, blacklisted token checks, `forgot-password/`, `reset-password/`, `invitations/*`, `lookup-by-email/`
- **Live attendance, evidence & approvals:** `attendance/check-in/`, `attendance/check-out/`, `attendance/register/`, `attendance/history/`, `attendance/corrections/*`, `attendance/overtime/*`, GPS/selfie evidence, `leaves/requests/*`
- **Governance & owner policy:** `GET/PATCH /api/v1/businesses/{id}/settings/` (contains payroll policy history), `audit-logs/*`, `platform/*`

## 4. Mandatory Rules for Tasks 4.02–4.04

1. **Tenant & scope isolation:** Every non-public key must begin with `wp:v1:{namespace}:{business_id}:...` and include resolved `scope_hash` or `user_id` when access varies by role, branch, department, or employee.
2. **Commit-safe invalidation:** Never invalidate inside an uncommitted transaction; always wrap mutations with `transaction.on_commit(...)` so rolled-back writes do not evict or poison live entries.
3. **Zero sensitive payloads:** Never store passwords, reset/invite tokens, bank fields, selfies, raw request objects, or serialized `HttpResponse` headers in shared cache.
4. **Fail-open degradation:** Redis timeouts or outages must fall back cleanly to PostgreSQL (protected by Phase 3 indexes and `statement_timeout=15000ms`), logging failures without exposing connection strings.
5. **Bounded TTLs:** Every key must set an explicit TTL; no immortal (`timeout=None`) application cache entries.
