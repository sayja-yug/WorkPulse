"""Commit-safe Celery enqueue helpers, queue metrics, and worker health inspection."""
import logging
import threading
from datetime import datetime, timezone
from urllib.parse import urlparse

from celery import shared_task
from django.conf import settings
from django.db import transaction

logger = logging.getLogger(__name__)

_METRICS_LOCK = threading.Lock()
_QUEUE_METRICS = {
    'scheduled': 0,
    'enqueued': 0,
    'errors': 0,
}


def reset_queue_metrics():
    with _METRICS_LOCK:
        for key in _QUEUE_METRICS:
            _QUEUE_METRICS[key] = 0


def queue_metrics_snapshot():
    with _METRICS_LOCK:
        return dict(_QUEUE_METRICS)


def _inc(name):
    with _METRICS_LOCK:
        _QUEUE_METRICS[name] += 1


def enqueue_after_commit(task, *args, queue=None, countdown=None, **kwargs):
    """Schedule a Celery task to enqueue ONLY after the DB transaction commits.

    Rolled-back transactions never publish jobs to the broker.
    """
    _inc('scheduled')
    options = {}
    if queue is not None:
        options['queue'] = queue
    if countdown is not None:
        options['countdown'] = countdown

    def _publish():
        try:
            task.apply_async(args=args, kwargs=kwargs, **options)
            _inc('enqueued')
        except Exception as exc:
            _inc('errors')
            logger.error(
                'Failed to enqueue task %s after commit (%s).',
                getattr(task, 'name', repr(task)),
                exc.__class__.__name__,
            )

    transaction.on_commit(_publish)


def _count_worker_items(mapping):
    if not isinstance(mapping, dict):
        return 0
    return sum(len(items) for items in mapping.values() if isinstance(items, (list, tuple)))


def worker_health_snapshot(celery_app=None, timeout=1.0):
    """Inspect Celery workers, queue backlog, and enabled Beat schedules safely.

    Never returns broker URLs, passwords, or task argument payloads.
    """
    from config.celery import app as default_app

    app = celery_app or default_app
    broker_url = getattr(settings, 'CELERY_BROKER_URL', '') or ''
    broker_scheme = urlparse(broker_url).scheme or 'unknown'

    beat_enabled = 0
    try:
        from django_celery_beat.models import PeriodicTask
        beat_enabled = PeriodicTask.objects.filter(enabled=True).count()
    except Exception as exc:
        logger.warning('Beat schedule count unavailable (%s).', exc.__class__.__name__)

    snapshot = {
        'status': 'unavailable',
        'broker_scheme': broker_scheme,
        'workers_online': 0,
        'worker_names': [],
        'active': 0,
        'reserved': 0,
        'scheduled': 0,
        'queue_backlog': 0,
        'beat_enabled_tasks': beat_enabled,
        'metrics': queue_metrics_snapshot(),
    }
    try:
        inspector = app.control.inspect(timeout=timeout)
        pings = inspector.ping() if inspector else None
        if isinstance(pings, dict) and pings:
            worker_names = sorted(pings.keys())
            active = _count_worker_items(inspector.active())
            reserved = _count_worker_items(inspector.reserved())
            scheduled = _count_worker_items(inspector.scheduled())
            snapshot.update(
                status='healthy',
                workers_online=len(worker_names),
                worker_names=worker_names,
                active=active,
                reserved=reserved,
                scheduled=scheduled,
                queue_backlog=active + reserved + scheduled,
            )
    except Exception as exc:
        logger.warning('Celery worker health inspect failed (%s).', exc.__class__.__name__)
    return snapshot


@shared_task(name='common.ping_worker')
def ping_worker():
    """Lightweight task used to verify local worker and scheduler execution."""
    return {'ok': True, 'ts': datetime.now(timezone.utc).isoformat()}


def install_maintenance_schedules():
    """Idempotently register default Beat schedules for leave and roster maintenance."""
    from django_celery_beat.models import CrontabSchedule, PeriodicTask

    specs = [
        (
            'workpulse-monthly-leave-accrual',
            'leaves.accrue_monthly_leave_task',
            {'minute': '0', 'hour': '1', 'day_of_month': '1'},
        ),
        (
            'workpulse-annual-leave-rollover',
            'leaves.rollover_leave_year_task',
            {'minute': '30', 'hour': '0', 'day_of_month': '1', 'month_of_year': '1'},
        ),
        (
            'workpulse-daily-roster-maintenance',
            'shifts.ensure_recurring_assignments_task',
            {'minute': '0', 'hour': '2'},
        ),
    ]
    created_or_updated = []
    for name, task_name, cron in specs:
        sched, _ = CrontabSchedule.objects.get_or_create(**cron)
        task, _ = PeriodicTask.objects.update_or_create(
            name=name,
            defaults={'task': task_name, 'crontab': sched, 'enabled': True},
        )
        created_or_updated.append(task.name)
    return created_or_updated
