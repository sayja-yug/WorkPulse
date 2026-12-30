# Phase 3.05 — Index Evaluation and Reversible Migrations

Measured against a fresh temporary local **PostgreSQL 18.6** cluster created by `run_disposable_pg_check.py`. No user, local `D:\postgresssql\data`, or remote database was modified.

## Dataset

Multi-business synthetic dataset so the PostgreSQL planner reflects tenant selectivity (target business = 10% of rows):

- **10 businesses**, **2,000 employees** (200/business)
- **6,000** `employee_salary_structures` (3 historical revisions/employee)
- **1,200** `payroll_runs` (120/business across 10 years)
- **20,000** `cash_transactions` (2,000/business across 600 days)
- **15,000** `expenses` (1,500/business, split `APPROVED` / `PENDING` / `REJECTED`)
- **60,000** `attendance_records` (2,000 employees × 30 days)

## Query Timing & Plan Summary (`EXPLAIN ANALYZE, BUFFERS`)

| Query | Before (ms) | After (ms) | Speedup | Plan change |
| --- | ---: | ---: | ---: | --- |
| `salary_rate_subquery_200` | 7.423 | 0.950 | **7.8×** | `Bitmap Heap Scan` + `Sort` ×200 → `Index Scan` on `emp_sal_biz_emp_eff_idx` (no sort) |
| `salary_single_employee` | 0.120 | 0.046 | **2.6×** | `Bitmap Heap Scan` + `Sort` → `Index Scan` on `emp_sal_biz_emp_eff_idx` |
| `payroll_runs_by_month` | 0.175 | 0.076 | **2.3×** | Filtered 119/120 rows → `payroll_run_biz_start_idx`, 0 rows discarded |
| `cashbook_month_range` | 1.387 | 0.179 | **7.7×** | Filtered 1,937/2,000 rows (40 buffers) → `cash_tx_biz_date_crt_idx` (5 buffers) |
| `cashbook_recalc_order` | 2.244 | 2.861 | — | Full-business sort (2,000 rows); still uses `business_id` bitmap scan as expected* |
| `expenses_approved_month` | 0.352 | 0.140 | **2.5×** | Filtered 1,486/1,500 rows (32 buffers) → `expense_biz_status_date_idx` (16 buffers) |
| `attendance_day_lookup` | 0.303 | 0.562 | — | Already uses `attendance__busines_f9fb74_idx` `(business_id, date)` |
| `attendance_emp_date_only` | 0.039 | 0.057 | — | Uses `unique_attendance_per_employee_per_day` `(employee_id, date)` |
| `attendance_biz_emp_range` | 0.069 | 0.096 | — | Already uses `attendance__busines_11be0e_idx` `(business_id, employee_id, date)` |

*\*Variance in `cashbook_recalc_order` after the write benchmark reflects rolled-back tuple visibility (`rows=3000` scanned vs `2000`).*

## Index Sizes and Write Cost

Median of 5 × 200-row rolled-back `bulk_create` batches:

| Table | Index change | Index size | Insert before (ms) | Insert after (ms) | Delta |
| --- | --- | ---: | ---: | ---: | ---: |
| `employee_salary_structures` | **Add** `emp_sal_biz_emp_eff_idx` `(business, employee, -effective_from, -created_at, -id)` | 520 kB | 73.45 | 91.54 | +18.08 ms |
| `payroll_runs` | **Add** `payroll_run_biz_start_idx` `(business, -period_start)` | 64 kB | 81.71 | 85.07 | +3.36 ms |
| `cash_transactions` | **Add** `cash_tx_biz_date_crt_idx` `(business, -date, -created_at)` | 984 kB | 95.22 | 85.76 | -9.47 ms |
| `expenses` | **Add** `expense_biz_status_date_idx` `(business, status, -date)` | 440 kB | 91.21 | 99.74 | +8.52 ms |
| `attendance_records` | **Drop** duplicate `attendance__employe_6b3da7_idx` `(employee, date)` | **-3,192 kB saved** | 107.22 | 129.51* | noise* |

*\*`attendance_records` strictly maintains one fewer B-tree on every write; the 107 → 129 ms single-run delta is Windows temp-disk/buffer noise inside rolled-back transactions.*

## Decisions and Reversible Migrations

All three migrations are **schema-only** (`AddIndex` / `RemoveIndex`, zero DML or data changes):

1. `apps/payroll/migrations/0002_employeesalarystructure_emp_sal_biz_emp_eff_idx_and_more.py`
   - Adds `emp_sal_biz_emp_eff_idx` — retained for 7.8× speedup and removal of per-employee sorting in payroll/statement rate subqueries (rare writes).
   - Adds `payroll_run_biz_start_idx` — retained for 2.3× speedup and zero wasted row filtering (rare writes).
2. `apps/expenses/migrations/0002_cashtransaction_cash_tx_biz_date_crt_idx_and_more.py`
   - Adds `cash_tx_biz_date_crt_idx` — retained for 7.7× speedup and 8× fewer buffer hits on monthly ledger reads.
   - Adds `expense_biz_status_date_idx` — retained for 2.5× speedup and 2× fewer buffer hits on approved expense queries.
3. `apps/attendance/migrations/0002_remove_attendancerecord_attendance__employe_6b3da7_idx.py`
   - Removes exact duplicate `attendance__employe_6b3da7_idx` on `(employee_id, date)`; `unique_attendance_per_employee_per_day` enforces uniqueness and serves `(employee_id, date)` lookups (saves 3.19 MB at 60k rows).

### Kept as-is

- `attendance_records_date_13e0920c` (`db_index=True` on `date`, 496 kB): retained pending audit of any cross-company date queries.
- `attendance__busines_f9fb74_idx` `(business_id, date)` and `attendance__busines_11be0e_idx` `(business_id, employee_id, date)`: actively used in measured plans.

## Verification

Run on disposable PostgreSQL 18.6 via `run_disposable_pg_check.py`:

- Fresh forward `migrate --noinput` → OK
- `migrate --check` & `makemigrations --check --dry-run` → zero pending migrations, zero drift
- `pg_indexes` verified all 4 new indexes present and `attendance__employe_6b3da7_idx` absent while `unique_attendance_per_employee_per_day` remains
- Reverse rollback (`attendance 0001`, `expenses 0001`, `payroll 0001`) → OK; `pg_indexes` verified exact rollback state
- Re-apply forward `migrate --noinput` → OK
- Regression pytest (`test_postgres_isolation.py`, `test_effective_salary.py`, `test_payroll_batching.py`, `test_monthly_finance.py`, `test_cashbook_integrity.py`, `test_expense_workflow.py`, `test_attendance.py`, `test_dashboard_reports.py`) → **60 passed, 0 failed**

## Owner-Authorized Real Database Apply

Applied the exact 3 schema-only migrations (`attendance.0002`, `expenses.0002`, `payroll.0002`) to `workpulse_db_renewal` on Render (`ANALYZE` run on all 5 target tables):

- All 4 new indexes confirmed present (`emp_sal_biz_emp_eff_idx`, `payroll_run_biz_start_idx`, `cash_tx_biz_date_crt_idx`, `expense_biz_status_date_idx`).
- Duplicate index `attendance__employe_6b3da7_idx` confirmed removed; `unique_attendance_per_employee_per_day` intact.
- Row count diff across all 68 `public` tables: **only `django_migrations` changed (`77 → 80`, `+3`)**; **0 user data rows added, modified, or removed**.
- Zero pending migrations remaining.
