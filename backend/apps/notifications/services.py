"""Deliver in-app alerts only to linked recipients in the selected workspace."""
import logging

from django.db import transaction
from django.db.models import Q

from apps.accounts.models import User, UserRole
from apps.businesses.models import BusinessMembership
from .models import Notification, NotificationPreference

logger = logging.getLogger(__name__)


def _deliver(users, business, title, message, notif_type, data):
    users = list(users)
    if not users:
        return []
    try:
        with transaction.atomic():
            preferences = NotificationPreference.objects.filter(
                user_id__in=[user.pk for user in users], channel='IN_APP', event_type=notif_type,
            ).filter(Q(business=business) | Q(business__isnull=True))
            enabled = {}
            for user_id, company, value in preferences.values_list('user_id', 'business_id', 'is_enabled'):
                if company or user_id not in enabled:
                    enabled[user_id] = value
            return Notification.objects.bulk_create([
                Notification(user=user, business=business, title=title.strip(), message=message.strip(),
                             type=notif_type, data=data or {})
                for user in users if enabled.get(user.pk, True)
            ], batch_size=200)
    except Exception:
        logger.exception('Unable to save in-app notifications')
        return []


def create_notification(user, business=None, title='', message='', notif_type=Notification.Type.INFO, data=None):
    if not user or not user.is_active:
        return None
    results = _deliver([user], business or user.active_business, title, message, notif_type, data)
    return results[0] if results else None


def get_business_managers(business, exclude_user=None, employee=None, permissions=()):
    if not business:
        return User.objects.none()
    roles = UserRole.objects.filter(business=business, role__is_active=True)
    allowed = Q(role__code__in=['BUSINESS_OWNER', 'HR_MANAGER', 'SUPER_ADMIN', 'ACCOUNTANT'])
    if employee and employee.branch_id:
        allowed |= Q(role__code='BRANCH_MANAGER', branch_id=employee.branch_id)
    managers = roles.filter(allowed).values('user_id')
    memberships = BusinessMembership.objects.filter(
        business=business, is_active=True, user__is_active=True,
    ).filter(Q(is_owner=True) | Q(user_id__in=managers))
    if exclude_user:
        memberships = memberships.exclude(user=exclude_user)
    if not permissions:
        return User.objects.filter(pk__in=memberships.values('user_id'))
    inherited = set(roles.filter(role__permissions__code__in=permissions).values_list('user_id', flat=True))
    recipients = [pk for pk, grants in memberships.values_list('user_id', 'granted_permissions')
                  if (pk in inherited if grants is None else set(grants).intersection(permissions))]
    return User.objects.filter(pk__in=recipients)


def notify_business_managers(business, title, message, notif_type=Notification.Type.INFO, exclude_user=None,
                             data=None, employee=None):
    permissions = {'LEAVE': ('leave.approve', 'leave.reject'), 'PAYROLL': ('advance.approve',)}.get(notif_type, ())
    recipients = get_business_managers(business, exclude_user, employee, permissions)
    return _deliver(recipients, business, title, message, notif_type, data)


def notify_employee(employee, title, message, notif_type=Notification.Type.INFO, data=None):
    if not employee or not employee.user_id:
        return None
    return create_notification(employee.user, employee.business, title, message, notif_type, data)


def notify_employees_bulk(entries, business):
    """Deliver distinct per-employee in-app notifications in a single batched write.

    `entries` is an iterable of (employee, title, message, notif_type, data).
    Preserves active-user checks and company-over-global IN_APP preferences.
    """
    deliverable = [
        (emp.user, title, message, notif_type, data)
        for emp, title, message, notif_type, data in entries
        if emp and emp.user_id and emp.user and emp.user.is_active
    ]
    if not deliverable:
        return []
    user_ids = {user.pk for user, *_ in deliverable}
    event_types = {notif_type for _, _, _, notif_type, _ in deliverable}
    try:
        with transaction.atomic():
            preferences = NotificationPreference.objects.filter(
                user_id__in=user_ids, channel='IN_APP', event_type__in=event_types,
            ).filter(Q(business=business) | Q(business__isnull=True))
            enabled = {}
            for user_id, event_type, company, value in preferences.values_list(
                'user_id', 'event_type', 'business_id', 'is_enabled'
            ):
                key = (user_id, event_type)
                if company or key not in enabled:
                    enabled[key] = value
            return Notification.objects.bulk_create([
                Notification(
                    user=user, business=business, title=title.strip(),
                    message=message.strip(), type=notif_type, data=data or {},
                )
                for user, title, message, notif_type, data in deliverable
                if enabled.get((user.pk, notif_type), True)
            ], batch_size=200)
    except Exception:
        logger.exception('Unable to save bulk in-app notifications')
        return []


def notify_all_employees(business, title, message, notif_type=Notification.Type.INFO, data=None):
    if not business:
        return []
    users = User.objects.filter(is_active=True, employee_profiles__business=business,
                                employee_profiles__status='ACTIVE').distinct()
    return _deliver(users, business, title, message, notif_type, data)
