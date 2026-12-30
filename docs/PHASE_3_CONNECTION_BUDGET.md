# Phase 3.06 — Connection Budget, Timeouts, and Query Regression Limits

Phase 3 closes with bounded PostgreSQL connection sizing, defensive per-session timeouts, safe pooling defaults, and automated SQL query-count budgets on all measured routes.

## Worker and Connection Budget

Formula per deployment:

```text
total_db_conns = (web_instances * WEB_CONCURRENCY * GUNICORN_THREADS)
               + celery_worker_concurrency
               + admin_migration_reserve
```

| Profile | Web setup | Max web conns | Celery reserve | Admin/migration reserve | Total | Target PG `max_connections` |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| **Render Free (default)** | 1 instance × 1 worker × 4 threads (`gunicorn.conf.py`) | 4 | 0 | 4 | **8** | ~20–25 (safe headroom) |
| **Render Starter / Basic** | 1 instance × 2 workers × 4 threads (`WEB_CONCURRENCY=2`) | 8 | 2 | 5 | **15** | ~25–97 |
| **Docker (`backend/Dockerfile`)** | 1 container × 4 workers × 2 threads | 8 | 2 | 5 | **15** | ≥ 50 |
| **Scaled Web (2 replicas)** | 2 instances × 2 workers × 4 threads | 16 | 4 | 10 | **30** | ≥ 97 (or PgBouncer) |

`backend/gunicorn.conf.py` now sets explicit, env-configurable defaults:

- `WEB_CONCURRENCY=1`, `GUNICORN_THREADS=4` (4 concurrent DB connections max per web dyno)
- `GUNICORN_TIMEOUT=60`, `GUNICORN_GRACEFUL_TIMEOUT=30`, `GUNICORN_KEEPALIVE=5`
- `GUNICORN_MAX_REQUESTS=1000`, `GUNICORN_MAX_REQUESTS_JITTER=100` (prevents slow memory/connection creep)

## Pool Settings and Defensive Timeouts (`config/settings/base.py`)

Applied uniformly to both `DB_*` and `DATABASE_URL` PostgreSQL configurations via `build_pg_options()`:

| Setting / Env Var | Default | Purpose |
| --- | --- | --- |
| `CONN_MAX_AGE` | `60` s | Reuses healthy connections per thread instead of reconnecting on every request (`0` in `testing_postgres.py` and behind PgBouncer transaction mode) |
| `CONN_HEALTH_CHECKS` | `True` | Verifies pooled connections before reuse so server restarts/idle drops fail cleanly |
| `DB_CONNECT_TIMEOUT` | `5` s (`4` s on `DATABASE_URL`) | Bounds TCP/TLS/auth hang time |
| `DB_STATEMENT_TIMEOUT_MS` | `15000` ms (15 s) | Cancels runaway SQL statements before exhausting worker threads |
| `DB_LOCK_TIMEOUT_MS` | `5000` ms (5 s) | Fails fast on row/table lock contention instead of piling up requests |
| `DB_IDLE_TX_TIMEOUT_MS` | `30000` ms (30 s) | Closes abandoned transactions holding locks and connections |

Set any `*_MS` timeout env var to `0` to omit startup `-c` flags when connecting through a transaction-mode pooler (e.g., PgBouncer) that rejects startup parameters.

No schema or data migrations are required for **3.06**; timeouts apply per session at connection time.

## Enforced Route Query-Count Budgets (`tests/test_db_budget.py`)

Derived from [PHASE_3_PG_BASELINE.md](PHASE_3_PG_BASELINE.md) and verified against 50 seeded employees (250 attendance rows, punches, history, cashbook, approved expenses, payroll run):

| Route | Baseline (`3.02`) | Enforced limit |
| --- | ---: | ---: |
| `GET /api/v1/reports/punches/` | 11 | **≤ 12** |
| `GET /api/v1/employees/` | 9 | **≤ 10** |
| `GET /api/v1/attendance/register/` | 12 | **≤ 13** |
| `GET /api/v1/attendance/history/` | 13 | **≤ 14** |
| `GET /api/v1/reports/overview/` | 22 | **≤ 24** |
| `GET /api/v1/expenses/ledger/` | 18 | **≤ 20** |
| `GET /api/v1/payroll/payslips/provisional/` | 13 | **≤ 15** |
| `GET /api/v1/employees/{id}/history/` | 8 | **≤ 9** |
| `POST /api/v1/payroll/runs/{id}/calculate/` | 26 | **≤ 28** |

## Phase 3 Summary

- **3.01:** Disposable local PostgreSQL 18.6 harness (`run_disposable_pg_check.py`)
- **3.02:** Baseline timings & `EXPLAIN (ANALYZE, BUFFERS)` plans ([PHASE_3_PG_BASELINE.md](PHASE_3_PG_BASELINE.md))
- **3.03:** Batched `approve_and_lock` (**14/14/16 q**) & `disburse` (**9/10/14 q**) at 1/100/500 staff
- **3.04:** Bounded exports (`write_only=True`, 10k cap), hourly earnings (12-month cap), and attendance reports (366-day cap)
- **3.05:** 4 composite indexes added + 1 duplicate attendance index removed via reversible schema-only migrations ([PHASE_3_INDEX_EVAL.md](PHASE_3_INDEX_EVAL.md)); verified and applied to `workpulse_db_renewal` with zero data changes
- **3.06:** Connection sizing, timeouts, safe pooling, and enforced query limits (`tests/test_db_budget.py`)
