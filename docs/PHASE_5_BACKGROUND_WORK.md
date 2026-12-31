# Phase 5 — Background Work (`5.01`–`5.05`, Complete)

Phase 5 is **complete**. Zero database schema or data migrations were introduced.

## Completed Tasks

### 5.01 — Local Worker and Scheduler Foundation
- Exported `celery_app` in `backend/config/__init__.py` so Celery loads with Django.
- Hardened `backend/config/celery.py`: `task_acks_late=True`, `task_reject_on_worker_lost=True`, `worker_prefetch_multiplier=1`, `broker_connection_retry_on_startup=True`, and registered `common.tasks`.
- Added `backend/common/tasks.py`:
  - `enqueue_after_commit(task, ...)` wraps `apply_async` inside `transaction.on_commit(...)` so rolled-back transactions enqueue nothing.
  - `worker_health_snapshot()` inspects workers, active/reserved/scheduled backlog, enabled `django_celery_beat` schedules, and queue metrics without leaking broker credentials.
  - `ping_worker` task for round-trip verification.
- Added superadmin-only `GET /api/v1/health/workers/` (`Cache-Control: private, no-store`; `200` healthy / `503` unavailable) while keeping `GET /api/v1/health/` lightweight and public.
- **Verified:** `test_worker_scheduler.py`, `test_api_contracts.py`, `test_phase1.py` (**12/12** passing, including `DatabaseScheduler` load and OpenAPI validation).

### 5.02 — Retry-Safe Delivery & Token Log Redaction
- Added `backend/common/delivery.py`:
  - Atomic idempotency claim/mark/release (`claim_delivery`, `mark_delivered`, `release_delivery`) with `execute_once_with_retries()`.
  - `redact_sensitive()` scrubs `token=...`, `/reset-password?...`, `/accept-invitation?...`, and `Bearer ...` tokens from logs and error records.
  - Observable counters via `delivery_metrics_snapshot()` (`delivered`, `duplicates_skipped`, `retries`, `failed`).
- Added `backend/apps/accounts/tasks.py` (**IDs only in broker args — zero raw tokens on queue**):
  - `send_password_reset_task(user_id, event_id)`
  - `send_invitation_task(invitation_id)` (skips non-pending/expired invitations)
  - `deliver_notification_task(user_id, business_id, ..., delivery_id)` (cache claim + DB `data__delivery_id` dedupe)
- **Verified:** **17/17** passing across `test_retry_delivery.py`, `test_password_recovery.py`, `test_invitations.py`, and `test_worker_scheduler.py` (retry once, duplicate skip, DB dedupe after cache clear, zero token leaks in logs, exhausted-retry release).

### 5.03 — Scheduled Leave & Roster Maintenance
- Added `backend/apps/leaves/tasks.py`:
  - `accrue_monthly_leave()` / `accrue_monthly_leave_task`: company-timezone-aware (`business_today`), caps allocations at `max_days_per_year`, prevents duplicate runs via `ACCRUAL:YYYY-MM` transaction markers under row lock; uses explicit `Decimal('0.00')` defaults (avoiding `LeaveBalance`'s `float` default mismatch).
  - `rollover_leave_year()` / `rollover_leave_year_task`: honors `is_carry_forward` and `max_carry_forward_days` caps, idempotent via `ROLLOVER:YYYY` marker.
- Added `backend/apps/shifts/tasks.py`:
  - `ensure_recurring_assignments()` / `ensure_recurring_assignments_task`: reads `business.settings['recurring_rosters']`, validates active same-company employee & shift, skips existing/manual assignments, creates zero duplicates on rerun.
- Added `install_maintenance_schedules()` in `backend/common/tasks.py` to idempotently register all 3 `django_celery_beat` schedules (`workpulse-monthly-leave-accrual`, `workpulse-annual-leave-rollover`, `workpulse-daily-roster-maintenance`).
- **Verified:** **10/10** passing (`test_maintenance_tasks.py` + `test_worker_scheduler.py`).

### 5.04 — Export Streaming & Payslip Generation Budget
- Hardened `export_excel()` in `apps/employees/views.py` with `Cache-Control: private, no-store` and `X-Content-Type-Options: nosniff` (matching `PayslipViewSet`).
- **Measured decision — keep synchronous** (no extra temp-file/S3 expiry storage needed at current caps):
  - 1,000-row streaming Excel export (`write_only=True`, formula-sanitized, capped at `EXPORT_MAX_ROWS=10000`): **3,518.0 ms**, **5.07 MB peak Python memory** (budget: < 10 s, < 64 MB).
  - 500-staff `approve_and_lock()` + batched `Payslip` creation (`bulk_create`): **144.5 ms** (budget: < 10 s); printable JSON slips served via `PrivateResponseMixin` (`private, no-store`, paginated).
- **Verified:** **6/6** passing (`test_export_payslip_budget.py`, `test_bounded_reads.py`).

### 5.05 — Background Payroll Calculation Evaluation
- **Measured decision — retain synchronous calculation** (atomic single-transaction rollback, immediate missing-salary validation, zero orphaned-job risk):
  - Benchmarked live on disposable **PostgreSQL 18.6** (`tests/test_payroll_calc_budget.py`) with **500 employees × 30 days = 15,000 attendance records**:
    - Wall-clock time: **2,509.0 ms (2.51 s)** — **4× faster than the 10 s SRS target**.
    - SQL query count: **20 queries** (O(1) batched).
    - Totals: `gross=15,318,750.00`, `net=13,125,750.00` — identical on repeat calculation (500 `PayrollItem` rows).
  - Re-evaluate background Celery calculation only if single-company runs exceed ~1,500–2,000 staff.
- **Verified:** **1/1** passing live on disposable PostgreSQL 18.6.
