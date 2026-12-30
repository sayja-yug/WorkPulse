"""Idempotent, company-timezone-aware recurring roster maintenance tasks."""
from datetime import timedelta

from celery import shared_task
from django.db import transaction

from apps.businesses.models import Business
from apps.employees.models import Employee
from apps.employees.services import business_today
from .models import Shift, ShiftAssignment
from .services import active_on


def ensure_recurring_assignments(business_id=None, as_of=None, horizon_days=14):
    """Populate upcoming recurring shift assignments from `business.settings['recurring_rosters']`.

    Never overwrites existing assignments and creates zero duplicates on rerun.
    Rule shape: {'employee_id': str, 'shift_id': str, 'weekdays': [0..6]}.
    """
    businesses = Business.objects.filter(is_active=True)
    if business_id is not None:
        businesses = businesses.filter(pk=business_id)

    summary = {'created': 0, 'skipped_existing': 0, 'skipped_invalid': 0}
    horizon = max(1, min(int(horizon_days), 62))
    for business in businesses:
        rules = (business.settings or {}).get('recurring_rosters') or []
        if not isinstance(rules, list) or not rules:
            continue
        start_day = as_of or business_today(business)
        days = [start_day + timedelta(days=offset) for offset in range(horizon)]

        for rule in rules:
            if not isinstance(rule, dict):
                summary['skipped_invalid'] += 1
                continue
            emp_id = rule.get('employee_id')
            shift_id = rule.get('shift_id')
            weekdays = {int(d) for d in (rule.get('weekdays') or []) if 0 <= int(d) <= 6}
            if not emp_id or not shift_id or not weekdays:
                summary['skipped_invalid'] += 1
                continue
            employee = Employee.objects.filter(pk=emp_id, business=business, status='ACTIVE').first()
            shift = Shift.objects.filter(pk=shift_id, business=business, is_active=True).first()
            if not employee or not shift:
                summary['skipped_invalid'] += 1
                continue

            for day in days:
                if day.weekday() not in weekdays:
                    continue
                with transaction.atomic():
                    if ShiftAssignment.objects.filter(active_on(day), employee=employee).exists():
                        summary['skipped_existing'] += 1
                        continue
                    ShiftAssignment.objects.create(
                        employee=employee,
                        shift=shift,
                        effective_from=day,
                        effective_to=day,
                    )
                    summary['created'] += 1
    return summary


@shared_task(name='shifts.ensure_recurring_assignments_task')
def ensure_recurring_assignments_task(business_id=None, horizon_days=14):
    return ensure_recurring_assignments(business_id=business_id, horizon_days=horizon_days)
