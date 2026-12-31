# Phase 7 — Scale and End-to-End Testing (`7.01`, In Progress)

Tracks real PostgreSQL concurrency, normal-load read latency, 500-employee payroll target, browser performance/layouts, end-to-end journeys, and repeatable regression runs.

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

## Remaining Phase 7 Tasks

- **7.02:** Measure normal-load read performance (target: 95% < 150 ms).
- **7.03:** Measure the 500-employee payroll target (< 10 s).
- **7.04:** Check browser performance and layouts.
- **7.05:** Run end-to-end journeys against local services.
- **7.06:** Make the regression run repeatable.
