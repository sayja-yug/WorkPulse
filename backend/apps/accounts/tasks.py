"""Retry-safe Celery tasks for reset emails, invitations, and notifications.

Security invariant: task arguments contain database IDs and idempotency keys
only — never raw reset tokens, invitation tokens, or signed URLs.
"""
import logging

from celery import shared_task
from django.utils import timezone

from common.delivery import execute_once_with_retries, make_delivery_key

logger = logging.getLogger(__name__)


@shared_task(name='accounts.send_password_reset_task')
def send_password_reset_task(user_id, event_id, max_retries=3, backoff_base=0.0):
    from apps.accounts.models import User
    from apps.accounts.recovery import send_password_reset_email

    user = User.objects.filter(pk=user_id, is_active=True).first()
    if not user:
        return {'status': 'skipped', 'reason': 'inactive_or_missing'}

    key = make_delivery_key('reset_email', user.pk, event_id)
    return execute_once_with_retries(
        lambda: send_password_reset_email(user),
        idempotency_key=key,
        label=f'reset_email:user={user.pk}',
        max_retries=max_retries,
        backoff_base=backoff_base,
    )


@shared_task(name='accounts.send_invitation_task')
def send_invitation_task(invitation_id, max_retries=3, backoff_base=0.0):
    from apps.accounts.models import Invitation
    from apps.accounts.recovery import send_invitation_email

    invitation = (
        Invitation.objects.select_related('business', 'role')
        .filter(pk=invitation_id)
        .first()
    )
    if not invitation or invitation.status != Invitation.Status.PENDING:
        return {'status': 'skipped', 'reason': 'not_pending'}
    if invitation.expires_at and invitation.expires_at <= timezone.now():
        return {'status': 'skipped', 'reason': 'expired'}

    key = make_delivery_key('invitation_email', invitation.pk, invitation.status)
    return execute_once_with_retries(
        lambda: send_invitation_email(invitation),
        idempotency_key=key,
        label=f'invitation_email:inv={invitation.pk}',
        max_retries=max_retries,
        backoff_base=backoff_base,
    )


@shared_task(name='accounts.deliver_notification_task')
def deliver_notification_task(
    user_id, business_id, title, message, notif_type, delivery_id, data=None, max_retries=3, backoff_base=0.0
):
    from apps.accounts.models import User
    from apps.businesses.models import Business
    from apps.notifications.models import Notification
    from apps.notifications.services import create_notification

    user = User.objects.filter(pk=user_id, is_active=True).first()
    business = Business.objects.filter(pk=business_id).first()
    if not user or not business:
        return {'status': 'skipped', 'reason': 'inactive_or_missing'}

    key = make_delivery_key('notification', user.pk, delivery_id)

    def _deliver():
        # DB-level idempotency protects against duplicate notifications even after cache expiry.
        if Notification.objects.filter(
            user=user, business=business, data__delivery_id=str(delivery_id)
        ).exists():
            return 'already_persisted'
        payload = {**(data or {}), 'delivery_id': str(delivery_id)}
        created = create_notification(user, business, title, message, notif_type, data=payload)
        return str(created.pk) if created else 'suppressed_by_preference'

    return execute_once_with_retries(
        _deliver,
        idempotency_key=key,
        label=f'notification:user={user.pk}:biz={business.pk}',
        max_retries=max_retries,
        backoff_base=backoff_base,
    )
