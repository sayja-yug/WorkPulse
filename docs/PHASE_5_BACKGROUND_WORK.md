# Phase 5 — Background Work (`5.01`–`5.02`, In Progress)

Tracks Celery worker/scheduler setup, retry-safe delivery, scheduled maintenance, exports, and background payroll evaluation.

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

## Remaining Phase 5 Tasks

- **5.03:** Schedule agreed leave and roster maintenance (idempotent accrual/rollover/assignments).
- **5.04:** Handle slow exports and payslip generation.
- **5.05:** Evaluate background payroll calculation.
