# WorkPulse backend roadmap

**27 open tasks across 8 phases.** Phase 1 and Phase 2 are complete. Phase 3 has tasks 3.01–3.05 complete and 1 open task. Phases 4–8 have not started.

This is the working plan for the backend, its web and mobile API contracts, and release readiness at revision `48a24af`. See the [closing audit](PHASE_2_CLOSING_AUDIT.md) for the evidence, remaining risks, and reconciliation of all 20 unchecked legacy entries. The scope excludes optional product expansion and a separate mobile store release.

| Phase | Open | State | Completion evidence |
| --- | ---: | --- | --- |
| 1. Baseline and local safety | 0 | Complete | [Benchmark and isolation checks](PHASE_1_BACKEND.md) |
| 2. API and business rules | 0 | Complete (gate review) | All 15 closing checks (2.10–2.24) + full regression suite passed |
| 3. Database performance | 1 | Open | Tasks 3.01–3.05 complete; 3.06 remaining |
| 4. Caching | 4 | Planned | Correct results across workspaces, writes and outages |
| 5. Background work | 5 | Planned | Safe retries, bounded workloads and recoverable jobs |
| 6. Security and reliability | 6 | Planned | Access matrix, operational controls and recovery tests |
| 7. Scale and end-to-end testing | 6 | Planned | Reproducible performance and workflow results |
| 8. Release and monitoring | 5 | Planned | Approved release, rollback evidence and monitoring |
| **Total** | **27** | | **1 in Phase 3 and 26 in Phases 4–8** |

## How to use the plan

Each numbered checkbox is one unit of work. Its second sentence is the acceptance test. The links, phase gates, audit findings and legacy checklist add no extra tasks. These counts describe the units in this plan. Effort varies by task, and new findings may change the scope.

Start at **3.06**. Keep the IDs stable. After a task passes, record its test or review evidence, mark it complete and update the totals. Log any new work separately before changing the baseline. A measured decision to skip an optimization can close a task only where specified. Resolve business-policy choices with the owner before changing pay outcomes.

Stay local through Phase 7 with disposable data and local service substitutes. Use temporary local PostgreSQL and Redis only when their phases begin. Remote checks, pushes and deployments need separate authorization. Never seed production.

## Phase 1 — Baseline and local safety

No work remains in the original Phase 1 scope. Reuse its benchmark and isolated settings. PostgreSQL load and network latency remain to be measured in Phases 3 and 7.

## Phase 2 — API and business rules

[Steps 1–9](PHASE_2_API.md) are delivered. The closing audit adds the following work. The first group addresses incorrect times, pay and access boundaries.

### Time, attendance and approvals

- [x] **2.10** Fix correction timestamps on API output. The original and proposed times for the same instant round-trip unchanged in UTC, Kolkata and a daylight-saving timezone, including overnight shifts. Evidence: `tests/test_attendance_corrections.py` 29/29 passing (UTC, Kolkata, EST/EDT, DST spring-forward/fall-back overnight shifts, ambiguous fall-back hour, microsecond round-trip), `node --test src/api/corrections.test.js` 3/3 passing, Django check & migration check clean.
- [x] **2.11** Aggregate multiple work intervals and breaks on a single attendance date. Two completed sessions, a break, an open session and a repeated punch produce consistent hours in history, payroll and reports without double counting. Evidence: `AttendanceService.calculate_punch_hours` / `record_hours` shared across `services.py`, `history.py`, `payroll/services.py` and `reports/personal.py`; 102/102 tests passing across `test_attendance.py`, `test_mobile_attendance.py`, `test_workforce_api.py`, `test_attendance_corrections.py`, `test_personal_overview.py`, `test_dashboard_reports.py` and `test_step5.py`; Django check & migration check clean.
- [x] **2.12** Protect closed periods across ordinary edits, manual marks, punches, deletes and leave changes. Every relevant route blocks changes to finalized employee periods, and a material change after calculation requires a fresh review before approval. Evidence: `AttendanceService.ensure_period_range_open` / `ensure_period_open` / `require_recalculation` enforced across `attendance/services.py`, `attendance/views.py`, `attendance/corrections.py`, `leaves/services.py` and `payroll/services.py`; 94/94 tests passing across `test_closed_periods.py`, `test_attendance_corrections.py`, `test_step3.py`, `test_workforce_api.py` and `test_attendance.py`; Django check & migration check clean.
- [x] **2.13** Scope holidays to the permitted company and branches. Company holidays remain visible to authorized staff, restricted users cannot change other branches or company-wide dates, and duplicate names and invalid filters return field errors. Evidence: `HolidayQuery` and `HolidaySerializer` validation + `HolidayViewSet` branch scoping and write guards; `tests/test_holidays_scope.py` 3/3 passing, `test_attendance.py` + `test_dashboard_reports.py` 22/22 passing; Django check & migration check clean.
- [x] **2.14** Scope overtime entries and review actions. Staff and managers see only authorized rows, review metadata comes from the server, and a repeated decision cannot change pay twice. Evidence: `OvertimeQuery` and `OvertimeRecordSerializer` server-owned fields/validation + `OvertimeRecordViewSet` workforce scoping, `approve`/`reject` actions with 409 repeat-decision guard, self-review block and closed-period protection; 40/40 tests passing across `test_overtime_scope.py`, `test_holidays_scope.py`, `test_attendance.py` and `test_attendance_corrections.py`; Django check & migration check clean.

### Finance integrity

- [x] **2.15** Separate expense submission from approval. A submitter cannot set the approval state, and duplicate decisions or ordinary edits cannot change an approved amount in reports. Evidence: `ExpenseSerializer` `status` read-only + `ExpenseViewSet` server-owned `PENDING` create, `approve`/`reject` actions with 409 repeat-decision/edit/delete guards and self-review 403 block; 18/18 tests passing across `test_expense_workflow.py` and `test_monthly_finance.py`; Django check & migration check clean.
- [x] **2.16** Protect cashbook balances on changes and retries. A documented edit or reversal policy preserves the ledger, stored balances and report totals for backdated and repeated entries. Evidence: `CashbookService.recalculate_balances` / `reverse_transaction`, idempotent reference retries (409 on mismatch), immutable financial terms and delete block (409) documented in `docs/MONTHLY_FINANCE.md`; 21/21 tests passing across `test_cashbook_integrity.py`, `test_expense_workflow.py` and `test_monthly_finance.py`; Django check & migration check clean.
- [x] **2.17** Use salary structures effective for the pay period. A rate change across two months leaves earlier earnings intact, multiple effective rates follow an agreed rule and missing pay configuration is surfaced instead of silently assigning a salary. Evidence: owner-approved rule (latest effective on or before `period_end`, ordered by `effective_from, created_at, pk`; HTTP 400 blocking missing non-hourly structures without ₹30,000 fallback) via `PayrollService.effective_rate_subquery` / `effective_structure` across payroll, statements, hourly earnings and overtime; 66/66 tests passing across `test_effective_salary.py`, `test_payroll.py`, `test_monthly_finance.py`, `test_overtime_scope.py`, `test_phase1.py`, `test_step3.py` and `test_closed_periods.py`; Django check & migration check clean.
- [x] **2.18** Make deduction and rounding rules explicit. Owner-approved example calculations match previews, payroll items, payslips and reports for hourly and fixed pay, with effective dates and no retroactive change to issued slips. Evidence: owner-approved defaults (`pf_rate` 0.12, `tax_rate` 0.05 configurable with `effective_from` policy history; `ROUND_HALF_UP` via `PayrollService.round_money`) applied consistently across payroll runs, previews, hourly earnings and reports; `tests/test_deductions_rounding.py` 3/3 passing and 55/55 existing payroll/finance/phase1/step3 tests passing; Django check & migration check clean.
- [x] **2.19** Connect loan repayments to payroll. A scheduled installment, final partial installment, repeat calculation and failed approval reconcile the outstanding balance exactly once, separately from advances. Evidence: `PayrollService.loan_schedule` / `loan_deductions` integrated into `calculate_payroll_run` and transactional `approve_and_lock` using existing `Loan`, `LoanRepayment` and `PayrollItem.loan_deduction` models (separate `'Loan EMI Repayment'` component, same-period duplicate guard, auto-close on zero balance, stale-balance guard); 44/44 tests passing across `test_loan_repayments.py`, `test_step3.py`, `test_payroll.py`, `test_phase1.py`, `test_deductions_rounding.py` and `test_effective_salary.py`; Django check & migration check clean.
- [x] **2.20** Enforce one payment lifecycle for all salary payment routes. A direct create, edit, delete, retry or disbursement cannot bypass run approval, duplicate settlement or leave payroll and cashbook out of balance. Evidence: `SalaryPaymentViewSet` made read-only (`405` on direct POST/PUT/PATCH/DELETE; all settlements go through `POST /api/v1/payroll/runs/{id}/disburse/`) + `SalaryPaymentSerializer` marks `amount`/`status` read-only and rejects unapproved/duplicate items; 55/55 tests passing across `test_payment_lifecycle.py`, `test_workforce_api.py`, `test_monthly_finance.py`, `test_payroll.py` and `test_cashbook_integrity.py`; Django check & migration check clean.

### Account and API completion

- [x] **2.21** Complete password recovery using local mail capture. A valid single-use link changes the password, invalid or reused links fail, and requesting a reset does not reveal account existence. Evidence: `apps/accounts/recovery.py` + `ForgotPasswordView`/`ResetPasswordView` using signed expiring tokens (`PASSWORD_RESET_TIMEOUT=3600`), local mail capture, row-locked single-use reset, refresh token revocation and identical enumeration-safe responses; 11/11 tests passing across `test_password_recovery.py`, `test_step6.py` and `test_session_startup.py`; Django check & migration check clean.
- [x] **2.22** Complete invitation delivery and acceptance using local mail capture. A permitted invitation is delivered once, expires correctly, and rechecks the inviter's grants before joining the intended company and branch. Evidence: `send_invitation_email()` in `apps/accounts/recovery.py` + `InvitationCreateView`/`InvitationListView`/`InvitationAcceptView` with case-insensitive dedupe, stale expiry handling, active inviter/company/branch rechecks and `private, no-store`; `tests/test_invitations.py` 3/3 passing (plus 9/9 recovery/step6 tests); Django check & migration check clean.
- [x] **2.23** Finish pagination and error states on the employee profile. Shifts, leave, payslips, advances and employment history show all available pages for the selected employee, with no stale results after a switch. Evidence: `EmployeeViewSet.history` uses `optional_data_page` (legacy array preserved when unpaged) + `EmployeeProfile.jsx` keyed by `id` with `useRecordPage`, `Pagination`, `AbortController` and `TabError`/retry states across all 5 tabs and earnings preview; `test_employee_history_pagination.py` + `test_workforce_api.py` 28/28 passing, frontend typecheck & production build clean.
- [x] **2.24** Complete full API contract coverage. Schema generation and validation finish without unresolved generator errors, warnings are fixed or explicitly explained, and tests verify the actual response forms used by web, mobile and legacy clients. Evidence: fixed all 18 unique generator errors (`@extend_schema` annotations, `swagger_fake_view` guards, serializer type hints) — `manage.py spectacular --validate` now passes with `0 errors` and `32 warnings` (25 intentional legacy `/auth/*` & `/health/` alias collisions, 6 DRF enum disambiguations, 1 free-form `PATCH /api/v1/businesses/{id}/settings/` body); full regression passed: **245/245** backend tests, **21/21** frontend tests, typecheck clean, production build clean, Django check & migration check clean.

**Phase 3 entry gate.** Complete 2.10–2.24, rerun the isolated backend and frontend checks, record the results and review the remaining risks with the owner. Record the go-ahead before starting database work.

## Phase 3 — Database performance

- [x] **3.01** Establish a disposable PostgreSQL test environment. Migration, reset and isolation checks work without deployment credentials or a remote database. Evidence: `config/settings/testing_postgres.py` (loopback-only guard, clears `DATABASE_URL`/`REDIS_URL`, ephemeral keys, `locmem` cache/mail), `docker-compose.postgres-test.yml` (`tmpfs`), and `run_disposable_pg_check.py` using a temporary `initdb` PostgreSQL 18.6 cluster on `127.0.0.1:55432` (never touches `D:\postgresssql\data` or any linked DB) — fresh `migrate`, `migrate --check`, `makemigrations --check --dry-run`, `flush --noinput`, and `pytest --ds=config.settings.testing_postgres tests/test_postgres_isolation.py -v` **10/10 passed** live on PostgreSQL 18.6, temp cluster stopped and deleted cleanly.
- [x] **3.02** Record a representative PostgreSQL baseline. Capture dataset size, query count, execution plans and latency for dashboard, directory, attendance, finance, payroll and history. Evidence: `benchmark_postgres.py` run via `run_disposable_pg_check.py` on temporary PostgreSQL 18.6 (200 staff, 6,000 attendance rows, 1,000 punches, 100 cash entries, 50 approved expenses, 60 history rows); report and `EXPLAIN (ANALYZE, BUFFERS)` plans saved in [PHASE_3_PG_BASELINE.md](PHASE_3_PG_BASELINE.md). Key finding for 3.05: correlated `employee_salary_structures` subquery did 200 sequential scans (10.36 ms, 800 buffer hits).
- [x] **3.03** Remove per-employee work from approval and disbursement. Compare 1, 100 and 500 staff and verify batched payslip and notification queries preserve amounts, uniqueness and rollback. Evidence: batched `Payslip` creation in `approve_and_lock()` (`values_list` + `bulk_create`) and `notify_employees_bulk()` in `disburse()`; verified live on temporary PostgreSQL 18.6 — `approve_and_lock`: **14 / 14 / 16 queries** and `disburse`: **9 / 10 / 14 queries** for **1 / 100 / 500 staff** (60/60 tests passing across `test_payroll_batching.py`, `test_workforce_api.py`, `test_loan_repayments.py`, `test_payment_lifecycle.py` and `test_step3.py`).
- [x] **3.04** Bound growing history and reporting reads. Long employee histories, monthly statements and exports preserve totals while rows fetched, response size and memory stay within recorded budgets. Evidence: `export_excel()` uses `write_only=True`, `values_list` + `iterator(chunk_size=500)`, formula sanitization and `EXPORT_MAX_ROWS=10000`; `hourly_earnings()` bounds unfiltered reads to `MAX_EARNINGS_MONTHS=12` (`truncated: True`), streams named tuples and resolves rates in one query; `AttendanceReportView` enforces `MAX_RANGE_DAYS=366`; **41/41** tests passing live on disposable PostgreSQL 18.6 (`test_bounded_reads.py`, `test_effective_salary.py`, `test_dashboard_reports.py`, `test_monthly_finance.py`, `test_employee_history_pagination.py`).
- [x] **3.05** Evaluate indexes using measured plans. Retain only demonstrated improvements with reversible migrations and write-cost checks, or document why current indexes suffice. Evidence: multi-business disposable PostgreSQL 18.6 evaluation (10 businesses, 2,000 staff, 6,000 salary structures, 1,200 payroll runs, 20,000 cash transactions, 15,000 expenses, 60,000 attendance rows) documented in [PHASE_3_INDEX_EVAL.md](PHASE_3_INDEX_EVAL.md) — added 4 composite indexes (`emp_sal_biz_emp_eff_idx` 7.8×, `payroll_run_biz_start_idx` 2.3×, `cash_tx_biz_date_crt_idx` 7.7×, `expense_biz_status_date_idx` 2.5×) and dropped duplicate `attendance__employe_6b3da7_idx` (-3.19 MB); schema-only migrations (`attendance/0002`, `expenses/0002`, `payroll/0002`) verified forward → reverse → forward on PG 18.6 with **60/60** tests passing.
- [ ] **3.06** Size connections and set regression limits. Document the worker and connection budget, timeouts and safe pool settings, then enforce query limits for the measured routes.

## Phase 4 — Caching

- [ ] **4.01** Classify reads using the Phase 3 results. List safe candidates, freshness limits and exclusions for payroll, bank data, credentials and other sensitive reads.
- [ ] **4.02** Verify shared Redis behavior locally. Two application processes reuse authorized lookup results without sharing company, branch, role or user-specific data across access boundaries.
- [ ] **4.03** Invalidate on committed changes. Membership, role, branch, shift and settings updates refresh the correct browser and server entries while rolled-back writes retain valid results.
- [ ] **4.04** Test expiry and failure recovery. Concurrent misses, outages and reconnection produce bounded database work, correct fallbacks and measurable cache hit and miss rates.

## Phase 5 — Background work

- [ ] **5.01** Verify a local worker and scheduler. Jobs start after commit, failed transactions enqueue nothing, and the worker and queue expose health and backlog.
- [ ] **5.02** Make delivery retry-safe. Reset mail, invitations and notifications from Phase 2 reach the right recipient once under retries, with failures observable and sensitive tokens excluded from logs.
- [ ] **5.03** Schedule agreed leave and roster maintenance. Accrual, year rollover and recurring assignments respect company dates and policy limits, and a rerun creates no duplicate entries.
- [ ] **5.04** Handle slow exports and payslip generation. Demonstrate private, expiring output and retry safety for large jobs or show that existing streaming and printable slips already meet the measured budget.
- [ ] **5.05** Evaluate background payroll calculation. Demonstrate one calculation per run with visible progress and recovery, or retain synchronous calculation with measured evidence that it meets the target.

## Phase 6 — Security and reliability

- [ ] **6.01** Complete the role and tenant test matrix. Owner, HR, accountant, branch, team, employee and platform scenarios verify allowed and denied API operations including exports and private files.
- [ ] **6.02** Enforce safe configuration and secret handling. Local production-like startup rejects missing keys and unrestricted hosts or origins, and the credential inventory identifies any provider rotation needed before release.
- [ ] **6.03** Verify authentication controls across processes. Login, reset, invitation and refresh limits, revocation and logout behavior remain consistent across tabs and workers.
- [ ] **6.04** Protect documents, GPS and selfie evidence. Upload validation, retention, scoped access and expired downloads are tested and the supported web and mobile capture flows have explicit acceptance results.
- [ ] **6.05** Complete the audit trail. Important writes and reviews show actor, company, target and outcome, sensitive values are masked, and audit failures are observable.
- [ ] **6.06** Guard destructive and setup commands. Demo, reset and cleanup commands refuse unsafe environments before writes, and deployment scripts remain free of demo-data creation.

## Phase 7 — Scale and end-to-end testing

Use the targets from [SRS performance requirements](SRS.md#4-non-functional-requirements) and document the machine, concurrency, data size and repeat count for each run.

- [ ] **7.01** Exercise PostgreSQL concurrency. Simultaneous corrections, leave requests, advances, salary approvals and cash writes preserve locks, balances and single decisions under rollback and retries.
- [ ] **7.02** Measure normal-load read performance. Publish results for the declared read routes against the SRS target of 95% of read API endpoints responding in under 150 ms, with cold and warm results separate.
- [ ] **7.03** Measure the 500-employee payroll target. Calculation finishes within 10 seconds with correct totals, with approval and payment timings reported separately.
- [ ] **7.04** Check browser performance and layouts. The agreed desktop and mobile browser profiles achieve first contentful paint under 1.2 seconds, with navigation and permission-specific dashboards checked.
- [ ] **7.05** Run end-to-end journeys against local services. Cover sign-in, company switch, employee setup, attendance, correction, leave, pay, reports and cashbook across the supported roles and client contracts.
- [ ] **7.06** Make the regression run repeatable. One documented run checks API contracts, backend tests, frontend types, tests and build, tracks the warning baseline and fails on unexplained regressions.

## Phase 8 — Release and monitoring

- [ ] **8.01** Rehearse release packaging locally. Clean container builds, static assets, dependency versions and startup checks work from a clean checkout without seeding data.
- [ ] **8.02** Rehearse backup, migration and rollback locally. Restore a disposable backup, verify data and balances, and record recovery time, rollback steps and release stop conditions.
- [ ] **8.03** Prepare operational monitoring. Demonstrate request timing, errors, slow queries, worker backlog, cache failures and alert routing with local simulations and a response guide.
- [ ] **8.04** Validate an authorized staging release. Confirm effective configuration, secret rotation where needed, cross-origin login, service readiness and representative workflows on an isolated staging deployment.
- [ ] **8.05** Perform an owner-approved production release. Verify the exact GitHub revision, Render and Vercel rollout, read-only health and performance checks, rollback readiness and post-release observation without adding production test data.

**Finish condition.** All 47 baseline items have closure evidence or an explicitly recorded scope decision. The release report identifies the deployed revision and any accepted residual risks.
