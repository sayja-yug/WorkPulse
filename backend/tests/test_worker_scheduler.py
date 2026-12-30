"""Phase 5.01 local Celery worker, Beat scheduler, commit safety, and health tests."""
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from django.db import transaction
from django_celery_beat.models import CrontabSchedule, PeriodicTask
from django_celery_beat.schedulers import DatabaseScheduler
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

import config
from apps.accounts.models import User
from common.tasks import (
    enqueue_after_commit,
    ping_worker,
    queue_metrics_snapshot,
    reset_queue_metrics,
    worker_health_snapshot,
)

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def clean_queue_metrics():
    reset_queue_metrics()
    yield
    reset_queue_metrics()


def test_celery_app_exported_and_tasks_registered():
    assert config.celery_app.main == 'workpulse'
    assert config.celery_app.conf.task_acks_late is True
    assert config.celery_app.conf.task_reject_on_worker_lost is True
    assert config.celery_app.conf.worker_prefetch_multiplier == 1
    assert 'common.ping_worker' in config.celery_app.tasks


def test_enqueue_after_commit_vs_rollback():
    fake_task = Mock()
    fake_task.name = 'test.fake_job'

    # Failed transaction must enqueue nothing.
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            enqueue_after_commit(fake_task, 'arg1', queue='emails', countdown=5, flag=True)
            assert fake_task.apply_async.call_count == 0
            raise RuntimeError('rollback')

    assert fake_task.apply_async.call_count == 0
    assert queue_metrics_snapshot() == {'scheduled': 1, 'enqueued': 0, 'errors': 0}

    # Committed transaction enqueues exactly once AFTER commit.
    with transaction.atomic():
        enqueue_after_commit(fake_task, 'arg2', queue='emails', countdown=10, flag=False)
        assert fake_task.apply_async.call_count == 0

    fake_task.apply_async.assert_called_once_with(
        args=('arg2',),
        kwargs={'flag': False},
        queue='emails',
        countdown=10,
    )
    assert queue_metrics_snapshot() == {'scheduled': 2, 'enqueued': 1, 'errors': 0}


def test_enqueue_broker_error_is_counted_and_non_fatal():
    fake_task = Mock()
    fake_task.name = 'test.boom_job'
    fake_task.apply_async.side_effect = ConnectionError('broker down')

    with transaction.atomic():
        enqueue_after_commit(fake_task, 'x')

    assert queue_metrics_snapshot() == {'scheduled': 1, 'enqueued': 0, 'errors': 1}


def test_local_worker_task_and_beat_scheduler_load():
    result = ping_worker.delay()
    payload = result.get(timeout=5)
    assert payload['ok'] is True
    assert 'ts' in payload

    schedule, _ = CrontabSchedule.objects.get_or_create(minute='0', hour='*/1')
    PeriodicTask.objects.create(
        name='workpulse-hourly-ping',
        task='common.ping_worker',
        crontab=schedule,
        enabled=True,
    )
    scheduler = DatabaseScheduler(app=config.celery_app)
    try:
        entries = scheduler.all_as_schedule()
        assert 'workpulse-hourly-ping' in entries
        assert entries['workpulse-hourly-ping'].task == 'common.ping_worker'
    finally:
        scheduler.close()


def test_worker_health_snapshot_healthy_and_unavailable():
    CrontabSchedule.objects.get_or_create(minute='*/5')
    sched = CrontabSchedule.objects.first()
    PeriodicTask.objects.create(name='enabled-job', task='common.ping_worker', crontab=sched, enabled=True)
    PeriodicTask.objects.create(name='disabled-job', task='common.ping_worker', crontab=sched, enabled=False)

    fake_inspector = Mock()
    fake_inspector.ping.return_value = {'celery@node1': {'ok': 'pong'}}
    fake_inspector.active.return_value = {'celery@node1': [{'id': '1'}]}
    fake_inspector.reserved.return_value = {'celery@node1': [{'id': '2'}, {'id': '3'}]}
    fake_inspector.scheduled.return_value = {'celery@node1': [{'id': '4'}]}
    healthy_app = SimpleNamespace(control=SimpleNamespace(inspect=Mock(return_value=fake_inspector)))

    snap = worker_health_snapshot(celery_app=healthy_app)
    assert snap['status'] == 'healthy'
    assert snap['workers_online'] == 1
    assert snap['worker_names'] == ['celery@node1']
    assert snap['active'] == 1
    assert snap['reserved'] == 2
    assert snap['scheduled'] == 1
    assert snap['queue_backlog'] == 4
    assert snap['beat_enabled_tasks'] == 1
    assert snap['broker_scheme'] == 'memory'

    down_app = SimpleNamespace(control=SimpleNamespace(inspect=Mock(side_effect=ConnectionError('secret-url'))))
    down = worker_health_snapshot(celery_app=down_app)
    assert down['status'] == 'unavailable'
    assert down['workers_online'] == 0
    assert down['queue_backlog'] == 0
    assert 'secret-url' not in str(down)


def test_worker_health_endpoint_permissions_and_headers():
    client = APIClient()

    # Public health endpoint remains fast and accessible.
    assert client.get('/api/v1/health/').status_code == 200

    # Anonymous rejected.
    assert client.get('/api/v1/health/workers/').status_code == 401

    # Regular authenticated user rejected.
    regular = User.objects.create_user(email='user@worker.test')
    client.credentials(HTTP_AUTHORIZATION='Bearer ' + str(AccessToken.for_user(regular)))
    assert client.get('/api/v1/health/workers/').status_code == 403

    # Superuser receives worker health & private, no-store headers.
    admin = User.objects.create_superuser(email='admin@worker.test', password='StrongPassword123!')
    client.credentials(HTTP_AUTHORIZATION='Bearer ' + str(AccessToken.for_user(admin)))

    mock_snap = {
        'status': 'healthy', 'broker_scheme': 'memory', 'workers_online': 1,
        'worker_names': ['celery@local'], 'active': 0, 'reserved': 2, 'scheduled': 0,
        'queue_backlog': 2, 'beat_enabled_tasks': 1, 'metrics': {'scheduled': 1, 'enqueued': 1, 'errors': 0},
    }
    with patch('common.views.worker_health_snapshot', return_value=mock_snap):
        res = client.get('/api/v1/health/workers/')
    assert res.status_code == 200
    assert res.data['queue_backlog'] == 2
    assert 'no-store' in res['Cache-Control']

    mock_down = {**mock_snap, 'status': 'unavailable', 'workers_online': 0}
    with patch('common.views.worker_health_snapshot', return_value=mock_down):
        res_down = client.get('/api/v1/health/workers/')
    assert res_down.status_code == 503
