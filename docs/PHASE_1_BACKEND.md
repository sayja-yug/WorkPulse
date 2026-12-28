# Phase 1 | Local safety and API performance

The review used WorkPulse revision 669c3d0 as the baseline. All execution used local Python, Django and SQLite. No production endpoint, database, deployment or backup was accessed. No schema migration was introduced.

## Results

The benchmark uses a temporary SQLite database with one company, 100 hourly employees, 30 days each and 3,000 attendance records. It sends requests through Django's API client with JWT authentication. Each endpoint gets one warm-up and 20 measured requests. The table shows maximum SQL executions, median time and 95th percentile time in milliseconds. Each calculation starts with the same draft and rolls back after the response. The harness checks net payroll of ₹24,42,000 each time.

| Endpoint | Queries before → after | Median ms before → after | p95 ms before → after |
| --- | ---: | ---: | ---: |
| Employee directory | 9 → 9 | 18.50 → 19.39 | 22.77 → 27.08 |
| Attendance register | 9 → 9 | 27.10 → 18.28 | 39.78 → 20.32 |
| Dashboard punches | 12 → 12 | 20.55 → 15.21 | 44.46 → 18.09 |
| Reports overview | 28 → 22 | 106.67 → 54.37 | 171.35 → 81.00 |
| Monthly ledger | 17 → 17 | 97.89 → 50.10 | 145.99 → 63.40 |
| Provisional statements | 13 → 13 | 46.05 → 44.13 | 60.99 → 68.20 |
| Calculate payroll | 920 → 27 | 522.73 → 239.20 | 598.51 → 376.71 |

These are sequential, in-process measurements. They exclude network delay, browser rendering, hosting startup, PostgreSQL contention and concurrent traffic. Timings varied even on unchanged endpoints. For example, the first baseline payroll median was 1,165 ms. The table uses a repeat baseline from a clean local archive and the final version. The query reduction was reproducible. Employee and statement tail latency needs a longer controlled run before drawing conclusions. The payroll measurement covers calculation and serialization, not approval or disbursement.

## Changes and checks

1. **Isolation.** The local environment selected a remote PostgreSQL URL. Development now refuses non-loopback database hosts. The Windows launcher selects development settings and SQLite. Pytest and the benchmark use separate in-memory settings with temporary signing keys and local service backends. A credential-like URL was replaced in the tracked template. The private .env file and history were left alone. Treat any previously committed active password as exposed and rotate it through the provider with authorization.
2. **Observation.** API_TIMINGS defaults on for development and off elsewhere. With it enabled, the API logs a generated request ID, named route, method, response status, total time, database execution time, statement count and slowest slow-query code location. Defaults are SLOW_REQUEST_MS=500 and SLOW_QUERY_MS=100. The timer never stores SQL, bind parameters, request bodies, raw URLs or tokens. Only debug mode includes Server-Timing and X-Query-Count. Database timing excludes ORM object construction and fetching outside execute. A cold local health request took about 544 ms with just one SQL call, illustrating why database health alone cannot measure page speed.
3. **Payroll.** Replaced per-person rate and attendance lookups with a correlated rate lookup and employee batches of 200. Insert parent rows before component rows within the existing transaction. Prefetch related data for the response. Test coverage includes 201 employees, distinct rates, component values and rollback after a forced component write failure. Bulk inserts bypass model save hooks. Review this if future hooks are added.
4. **Reports.** Combined employee, department and attendance counts into one scoped aggregate. Monthly statements load only the necessary employee fields and stream named rows for attendance. Tests cover empty branches, inactive employees and multiple statuses. Pay policy, rates, approvals and permission rules remain unchanged.

## Schema, indexes and connection limits

The local model inventory found 49 application models, 104 local relationship fields, 25 explicit model indexes and 19 declared constraints. These counts exclude implicit indexes from keys. Both the Django system check and migration drift check passed.

- The attendance day query used the company/date index. The explicit employee/date index overlaps the uniqueness constraint on the same columns. Check PostgreSQL index usage and dependencies before considering removal.
- Monthly payroll runs used the business-only index on SQLite. Evaluate a business/period_start index against representative PostgreSQL plans. Compare business/date for cash transactions, business/status/date for expenses and the current employee rate lookup. No speculative indexes were applied.
- The URL-based PostgreSQL configuration uses persistent connections with a 60-second default lifetime and health checks. Gunicorn declares four threads. Size the connection budget from actual instances × workers × threads, plus job workers and maintenance headroom. Measure open connections, wait time and server limits before changing pooling. SQLite cannot establish the production connection ceiling.
- No new salary fallback or deduction policy was introduced. The existing non-hourly ₹30,000 fallback, fixed deduction percentages, attendance correction handling and leave conflicts remain separate business-rule work.

## Local reproduction

From WorkPulse/backend in PowerShell, use the project virtual environment.

```powershell
$env:DJANGO_SETTINGS_MODULE = 'config.settings.testing'
venv/Scripts/python.exe -m pytest -q
venv/Scripts/python.exe manage.py check
venv/Scripts/python.exe manage.py makemigrations --check --dry-run
venv/Scripts/python.exe benchmark_local.py
```

The benchmark creates a fresh memory database, checks the database engine and name before setup, runs migrations and fixtures only there, and discards the data on exit. It also copies an in-memory snapshot into a separate database, runs integrity and foreign-key checks and verifies all 3,000 records still join to the correct company and employee.

For ordinary local development use a separate shell with DJANGO_SETTINGS_MODULE=config.settings.development and USE_SQLITE=True. A fresh local database needs local migrations before first use. The local database contains no production accounts.

## Recovery plan requiring separate production authorization

The earlier Render review reported an expiry of 7 January 2027. This phase did not recheck the provider. Verify the actual deadline and available retention before relying on that date. The local restore exercise is not a production backup.

1. Confirm the production database identity, PostgreSQL version, backup coverage, responsible operator and acceptable recovery time and data loss. Agree on retention and an independent encrypted storage location.
2. Before any migration or expiry, create a consistent PostgreSQL backup through an authorized private connection or provider snapshot. Include uploaded files separately. Protect credentials and backup artifacts outside the repository. Keep an independent copy and verify its checksum.
3. Restore into a new isolated PostgreSQL instance. Disable outbound mail, background jobs and external integrations. Verify schema migrations, constraints, employee counts, attendance relationships, payroll components, payment totals and tenant isolation. Record the backup timestamp and measured restore time.
4. Only after approval, plan a write pause, final consistent backup, restore and cutover. Compare totals and health checks before reopening writes. Retain the old instance for rollback and reconcile any intervening writes before reverting. Schedule repeat restore drills and alerts for missed backups and expiry.
