# Phase 3.02 — Disposable PostgreSQL Baseline

Measured against a fresh temporary local PostgreSQL cluster created by `run_disposable_pg_check.py` (no user or remote database touched).

## Environment and Dataset

- **PostgreSQL:** `PostgreSQL 18.6 on x86_64-windows, compiled by msvc-19.44.35229, 64-bit`
- **Host:** `Windows 11` / Python `3.14.6`
- **Dataset:** 1 business, 4 branches, 5 departments, 5 designations, **200 employees** (150 hourly, 50 monthly), 200 salary structures, **6,000 attendance records** (30 days × 200), 1,000 attendance punches, 60 employment history entries, 100 cash transactions, 50 approved expenses, 1 payroll run.
- **Method:** 1 warm-up + 10 measured requests per endpoint via DRF `APIClient` with JWT auth inside rolled-back transactions.

## Endpoint Baseline

| Endpoint | Max SQL queries | Median ms | p95 ms |
| --- | ---: | ---: | ---: |
| Dashboard punches | 11 | 51.15 | 60.40 |
| Employee directory | 9 | 58.91 | 71.63 |
| Attendance register | 12 | 49.09 | 53.22 |
| Attendance history (emp) | 13 | 49.40 | 64.51 |
| Reports overview | 22 | 281.81 | 423.00 |
| Monthly ledger | 18 | 298.81 | 346.50 |
| Provisional statements | 13 | 107.90 | 215.87 |
| Employment history | 8 | 37.89 | 41.84 |
| Calculate payroll (200) | 26 | 1207.34 | 1328.99 |

## Execution Plans (`EXPLAIN ANALYZE, BUFFERS`)

### Attendance day lookup

```text
Bitmap Heap Scan on attendance_records  (cost=5.83..142.31 rows=200 width=151) (actual time=0.094..0.317 rows=200.00 loops=1)
  Recheck Cond: (date = '2025-11-15'::date)
  Filter: (business_id = '30146ccf-14a5-4e34-a3a8-b545c34c95e1'::uuid)
  Heap Blocks: exact=128
  Buffers: shared hit=130
  ->  Bitmap Index Scan on attendance_records_date_13e0920c  (cost=0.00..5.78 rows=200 width=0) (actual time=0.047..0.048 rows=200.00 loops=1)
        Index Cond: (date = '2025-11-15'::date)
        Index Searches: 1
        Buffers: shared hit=2
Planning:
  Buffers: shared hit=27
Planning Time: 0.387 ms
Execution Time: 0.361 ms
```

### Attendance employee/date range

```text
Index Scan Backward using attendance__busines_11be0e_idx on attendance_records  (cost=0.28..54.53 rows=30 width=151) (actual time=0.035..0.053 rows=30.00 loops=1)
  Index Cond: ((business_id = '30146ccf-14a5-4e34-a3a8-b545c34c95e1'::uuid) AND (employee_id = 'cd5f16d2-4e92-402c-8adb-207bf0632b34'::uuid) AND (date >= '2025-11-01'::date) AND (date <= '2025-11-30'::date))
  Index Searches: 1
  Buffers: shared hit=4
Planning Time: 0.552 ms
Execution Time: 0.091 ms
```

### Payroll runs by month

```text
Seq Scan on payroll_runs  (cost=0.00..1.02 rows=1 width=135) (actual time=0.041..0.043 rows=1.00 loops=1)
  Filter: ((period_start >= '2025-11-01'::date) AND (period_start <= '2025-11-30'::date) AND (business_id = '30146ccf-14a5-4e34-a3a8-b545c34c95e1'::uuid))
  Buffers: shared hit=1
Planning Time: 0.199 ms
Execution Time: 0.071 ms
```

### Cashbook month range

```text
Sort  (cost=7.07..7.32 rows=100 width=111) (actual time=0.124..0.131 rows=100.00 loops=1)
  Sort Key: date DESC, created_at DESC
  Sort Method: quicksort  Memory: 38kB
  Buffers: shared hit=2
  ->  Seq Scan on cash_transactions  (cost=0.00..3.75 rows=100 width=111) (actual time=0.022..0.058 rows=100.00 loops=1)
        Filter: ((date >= '2025-11-01'::date) AND (date <= '2025-11-30'::date) AND (business_id = '30146ccf-14a5-4e34-a3a8-b545c34c95e1'::uuid))
        Buffers: shared hit=2
Planning:
  Buffers: shared hit=15
Planning Time: 0.227 ms
Execution Time: 0.157 ms
```

### Approved expenses by month

```text
Seq Scan on expenses  (cost=0.00..2.00 rows=50 width=127) (actual time=0.020..0.041 rows=50.00 loops=1)
  Filter: ((date >= '2025-11-01'::date) AND (date <= '2025-11-30'::date) AND (business_id = '30146ccf-14a5-4e34-a3a8-b545c34c95e1'::uuid) AND ((status)::text = 'APPROVED'::text))
  Buffers: shared hit=1
Planning:
  Buffers: shared hit=27
Planning Time: 0.238 ms
Execution Time: 0.059 ms
```

### Effective salary rate subquery

```text
Seq Scan on employees  (cost=0.00..1611.50 rows=200 width=32) (actual time=0.092..10.309 rows=200.00 loops=1)
  Filter: (business_id = '30146ccf-14a5-4e34-a3a8-b545c34c95e1'::uuid)
  Buffers: shared hit=806
  SubPlan 1
    ->  Limit  (cost=8.01..8.02 rows=1 width=33) (actual time=0.050..0.050 rows=1.00 loops=200)
          Buffers: shared hit=800
          ->  Sort  (cost=8.01..8.02 rows=1 width=33) (actual time=0.050..0.050 rows=1.00 loops=200)
                Sort Key: u0.effective_from DESC, u0.created_at DESC, u0.id DESC
                Sort Method: quicksort  Memory: 25kB
                Buffers: shared hit=800
                ->  Seq Scan on employee_salary_structures u0  (cost=0.00..8.00 rows=1 width=33) (actual time=0.022..0.042 rows=1.00 loops=200)
                      Filter: ((effective_from <= '2025-11-30'::date) AND ((effective_to IS NULL) OR (effective_to >= '2025-11-01'::date)) AND (business_id = '30146ccf-14a5-4e34-a3a8-b545c34c95e1'::uuid) AND (employee_id = employees.id))
                      Rows Removed by Filter: 199
                      Buffers: shared hit=800
Planning Time: 0.359 ms
Execution Time: 10.356 ms
```

## Observations for Tasks 3.03–3.06

- Compare these sequential in-process plans before adding any index migration (3.05).
- Check approval/disbursement per-employee work at 1, 100, and 500 staff next in **3.03**.
- Bound growing history/reporting reads and evaluate indexes for `payroll_runs`, `cash_transactions`, `expenses`, and `employee_salary_structures` using the measured plans above.
