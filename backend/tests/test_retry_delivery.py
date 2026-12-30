"""Phase 5.02 retry-safe delivery, deduplication, and token log redaction tests."""
import logging
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core import mail
from django.core.cache import cache
from django.utils import timezone

from apps.accounts.models import Invitation, Role, User
from apps.accounts.tasks import (
    deliver_notification_task,
    send_invitation_task,
    send_password_reset_task,
)
from apps.businesses.models import Business
from apps.notifications.models import Notification
from common.delivery import (
    delivery_metrics_snapshot,
    execute_once_with_retries,
    redact_sensitive,
    reset_delivery_metrics,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def reset_state():
    cache.clear()
    reset_delivery_metrics()
    mail.outbox.clear()
    yield
    cache.clear()
    reset_delivery_metrics()


def test_redact_sensitive_scrubs_tokens_links_and_bearer_secrets():
    sample = (
        'Failed sending https://app.example.com/reset-password?token=abc.def123&x=1 '
        'or /accept-invitation?token=secretInviteTok99 with Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.foo.bar'
    )
    redacted = redact_sensitive(sample)
    assert 'abc.def123' not in redacted
    assert 'secretInviteTok99' not in redacted
    assert 'eyJhbGciOiJIUzI1NiJ9.foo.bar' not in redacted
    assert '[REDACTED]' in redacted


def test_password_reset_retries_once_dedupes_and_hides_token_from_logs(caplog):
    caplog.set_level(logging.INFO)
    user = User.objects.create_user(email='reset@retry.test')

    attempts = {'count': 0}
    orig_send = mail.send_mail

    def flaky_send(*args, **kwargs):
        attempts['count'] += 1
        if attempts['count'] == 1:
            raise TimeoutError('SMTP timeout for /reset-password?token=LEAKED_TOKEN_XYZ')
        return orig_send(*args, **kwargs)

    with patch('apps.accounts.recovery.send_mail', side_effect=flaky_send):
        r1 = send_password_reset_task(str(user.pk), event_id='req-1', max_retries=2, backoff_base=0.0)
        # Replaying the exact same delivery must skip sending a duplicate email.
        r2 = send_password_reset_task(str(user.pk), event_id='req-1', max_retries=2, backoff_base=0.0)

    assert r1['status'] == 'delivered' and r1['attempts'] == 2
    assert r2['status'] == 'duplicate_skipped'
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ['reset@retry.test']

    # Confirm no token or reset link leaked into logs.
    log_text = caplog.text
    assert 'LEAKED_TOKEN_XYZ' not in log_text
    assert 'reset-password?token=' not in log_text
    # Extract actual token from email body and verify it never entered logs.
    body = mail.outbox[0].body
    token_val = body.split('token=')[1].splitlines()[0]
    assert token_val not in log_text

    assert delivery_metrics_snapshot() == {
        'delivered': 1, 'duplicates_skipped': 1, 'retries': 1, 'failed': 0,
    }


def test_invitation_task_skips_expired_retries_transient_and_redacts_token(caplog):
    caplog.set_level(logging.INFO)
    biz = Business.objects.create(name='Invite Co')
    inviter = User.objects.create_user(email='owner@invite.test', active_business=biz)
    role = Role.objects.create(code='HR_MANAGER', name='HR Manager', is_system=True)

    expired = Invitation.objects.create(
        business=biz, invited_by=inviter, email='old@invite.test', role=role,
        token='EXPIRED_TOK_111', expires_at=timezone.now() - timedelta(hours=1),
    )
    assert send_invitation_task(str(expired.pk))['status'] == 'skipped'
    assert len(mail.outbox) == 0

    inv = Invitation.objects.create(
        business=biz, invited_by=inviter, email='new@invite.test', role=role,
        token='SECRET_INVITE_TOK_222', expires_at=timezone.now() + timedelta(days=2),
    )
    calls = {'n': 0}
    orig_send = mail.send_mail

    def flaky_send(*args, **kwargs):
        calls['n'] += 1
        if calls['n'] == 1:
            raise ConnectionError('SMTP drop')
        return orig_send(*args, **kwargs)

    with patch('apps.accounts.recovery.send_mail', side_effect=flaky_send):
        r1 = send_invitation_task(str(inv.pk), max_retries=2, backoff_base=0.0)
        r2 = send_invitation_task(str(inv.pk), max_retries=2, backoff_base=0.0)

    assert r1['status'] == 'delivered'
    assert r2['status'] == 'duplicate_skipped'
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ['new@invite.test']
    assert 'SECRET_INVITE_TOK_222' not in caplog.text


def test_notification_task_dedupes_in_cache_and_database_after_cache_clear():
    biz = Business.objects.create(name='Notify Co')
    user = User.objects.create_user(email='emp@notify.test', active_business=biz)

    r1 = deliver_notification_task(
        str(user.pk), str(biz.pk), 'Payslip Ready', 'Your slip is ready',
        Notification.Type.PAYROLL, delivery_id='run-1-emp-1',
    )
    r2 = deliver_notification_task(
        str(user.pk), str(biz.pk), 'Payslip Ready', 'Your slip is ready',
        Notification.Type.PAYROLL, delivery_id='run-1-emp-1',
    )
    # Even if Redis/cache expires or flushes, DB check prevents a duplicate notification.
    cache.clear()
    r3 = deliver_notification_task(
        str(user.pk), str(biz.pk), 'Payslip Ready', 'Your slip is ready',
        Notification.Type.PAYROLL, delivery_id='run-1-emp-1',
    )

    assert r1['status'] == 'delivered'
    assert r2['status'] == 'duplicate_skipped'
    assert r3['result'] == 'already_persisted'
    assert Notification.objects.filter(user=user, business=biz).count() == 1


def test_exhausted_retries_record_failure_and_release_claim():
    calls = {'n': 0}

    def always_fail():
        calls['n'] += 1
        raise RuntimeError('permanent failure')

    with pytest.raises(RuntimeError):
        execute_once_with_retries(
            always_fail, idempotency_key='wp:v1:dlv:test:fail1',
            label='test:fail1', max_retries=2, backoff_base=0.0,
        )
    assert calls['n'] == 3
    snap = delivery_metrics_snapshot()
    assert snap['retries'] == 2
    assert snap['failed'] == 1

    # Claim was released so a manual replay after outage recovery can succeed.
    res = execute_once_with_retries(
        lambda: 'ok', idempotency_key='wp:v1:dlv:test:fail1',
        label='test:fail1', max_retries=1, backoff_base=0.0,
    )
    assert res['status'] == 'delivered' and res['result'] == 'ok'
