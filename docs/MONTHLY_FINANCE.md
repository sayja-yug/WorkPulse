# Monthly payroll, expenses and cash

The Reports and Cashbook screens use the same calculation in `apps/expenses/finance.py`. Reads do not generate slips, insert vouchers or post payments.

## Requests

| GET path under /api/v1 | Access | Response |
| --- | --- | --- |
| reports/overview/?month=2026-12 | report.view | Workforce counts plus data.financials for company-wide viewers with finance permissions |
| expenses/ledger/?month=2026-12&page=1 | Company-wide expense.view | financials plus count, next, previous and results |
| reports/payroll/?month=2026-12 | Company-wide payroll.view and report.view | Monthly payroll breakdown |
| reports/payroll/ | payroll.view and report.view | Existing run history |

The default month follows the business time zone. Invalid months return HTTP 400. Branch-specific overview requests omit company financial totals. Payroll and salary payment amounts require payroll.view. An expense-only view shows manual cash movements and approved expenses. The financial responses use private, no-store. The web app fetches again after a month change, cash entry, window focus or manual refresh.

## Reconciliation

- Wages belong to the month of the payroll period start. Count issued items first, then review items for employees without an issued item, then attendance estimates for hourly workers without either. A draft with no calculated items cannot erase earned wages.
- The payroll card shows net pay. The expense card includes gross payroll, approved expense records and manual cash withdrawals. Hourly estimates use the same current rates and deduction rules as provisional slips. Missing rates are flagged and excluded.
- Salary payments enter cash flow only when completed, on their payment date. Payment rows come directly from the salary payment table. No second cash voucher is generated. Closing balance equals opening balance plus deposits less manual withdrawals and completed salary payments.
- Workflows assume one source per non-payroll expense. An approved expense and a manual withdrawal for the same purchase have no shared identifier. Do not enter both. Historical manual salary vouchers also need reconciliation if the same payment was separately recorded in Payroll. No historical entries are edited automatically.
- The cash register combines manual entries and completed salary payments with UNION ALL. The database orders by date, timestamp, source and ID before pagination. Monthly totals always cover the full period.
- **Cashbook edit and reversal policy:** Stored `balance_after` values are recomputed in chronological order (`date`, `created_at`, `id`) under a company row lock so backdated entries keep every running balance accurate. Descriptive fields (`description`, `payment_mode`, `category`) may be edited in place; changing financial terms (`amount`, `type`, `date`, `reference`) or deleting an entry returns HTTP 409. Corrections to posted amounts, types or dates must use `POST /api/v1/expenses/transactions/{id}/reverse/` (requires `expense.approve`), which posts one opposing `REV:<id>` entry and recomputes running balances. Reversing an already-reversed entry or a reversal entry returns HTTP 409, and the `REV:` reference prefix is reserved for system reversals. Repeating a POST with the same non-empty `reference`, `type`, `amount` and `date` returns the existing row idempotently; reusing a non-empty `reference` with different terms returns HTTP 409.
- Attendance estimates use batches of 200 employee IDs. Test coverage includes a six-query budget for the payroll calculation with 61 employees. This budget excludes authentication and other dashboard metrics. Recheck database query plans with representative PostgreSQL data before production rollout.

## Local checks

Run `python -m pytest tests/test_monthly_finance.py` with USE_SQLITE=True in the backend environment. The tests cover payroll transitions, payment retries, split work and payment months, pagination, permissions, invalid amounts, tenant isolation and query growth.

The supplied Backend from First Principles guide informed the service boundary, validation, pagination, query budgeting and lifecycle tests (pages 11–15, 23–25 and 29–31).
