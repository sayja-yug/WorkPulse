"""Idempotent, company-timezone-aware leave accrual and year-rollover tasks."""
from decimal import Decimal, ROUND_HALF_UP

from celery import shared_task
from django.db import transaction

from apps.businesses.models import Business
from apps.employees.models import Employee
from apps.employees.services import business_today
from .models import LeaveBalance, LeaveTransaction, LeaveType


_ZERO = Decimal('0.00')
_BALANCE_DEFAULTS = {
    'allocated': _ZERO,
    'used': _ZERO,
    'carried_forward': _ZERO,
    'adjusted': _ZERO,
}


def _round_days(value):
    return Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def accrue_monthly_leave(business_id=None, as_of=None):
    """Accrue one month of leave per active employee/leave type, capped at max_days_per_year.

    Strictly idempotent per (employee, leave_type, year, month) via a transaction marker.
    """
    businesses = Business.objects.filter(is_active=True)
    if business_id is not None:
        businesses = businesses.filter(pk=business_id)

    summary = {'processed': 0, 'skipped_duplicate': 0, 'capped': 0}
    for business in businesses:
        today = as_of or business_today(business)
        marker = f'ACCRUAL:{today.year}-{today.month:02d}'
        leave_types = list(LeaveType.objects.filter(business=business, is_active=True, max_days_per_year__gt=0))
        employees = list(Employee.objects.filter(business=business, status='ACTIVE'))
        if not leave_types or not employees:
            continue

        for emp in employees:
            for lt in leave_types:
                with transaction.atomic():
                    if LeaveTransaction.objects.filter(
                        employee=emp, leave_type=lt, transaction_type=LeaveTransaction.TxType.ALLOCATED,
                        notes=marker,
                    ).exists():
                        summary['skipped_duplicate'] += 1
                        continue
                    balance, _ = LeaveBalance.objects.select_for_update().get_or_create(
                        employee=emp, leave_type=lt, year=today.year, defaults=_BALANCE_DEFAULTS,
                    )
                    cap = _round_days(lt.max_days_per_year)
                    allocated = _round_days(balance.allocated)
                    remaining = max(_ZERO, cap - allocated)
                    if remaining == _ZERO:
                        summary['capped'] += 1
                        continue
                    monthly = _round_days(cap / Decimal('12'))
                    delta = min(monthly, remaining)
                    balance.allocated = _round_days(allocated + delta)
                    balance.save(update_fields=['allocated', 'updated_at'])
                    balance.refresh_from_db()
                    LeaveTransaction.objects.create(
                        employee=emp,
                        leave_type=lt,
                        transaction_type=LeaveTransaction.TxType.ALLOCATED,
                        days=delta,
                        balance_after=_round_days(balance.available),
                        notes=marker,
                    )
                    summary['processed'] += 1
    return summary


def rollover_leave_year(business_id=None, new_year=None):
    """Carry forward unused leave balances into `new_year` within policy caps.

    Strictly idempotent per (employee, leave_type, new_year) via a transaction marker.
    """
    businesses = Business.objects.filter(is_active=True)
    if business_id is not None:
        businesses = businesses.filter(pk=business_id)

    summary = {'rolled_over': 0, 'skipped_duplicate': 0, 'skipped_no_carry': 0}
    for business in businesses:
        target_year = int(new_year or business_today(business).year)
        prev_year = target_year - 1
        marker = f'ROLLOVER:{target_year}'
        leave_types = list(LeaveType.objects.filter(business=business, is_active=True))
        employees = list(Employee.objects.filter(business=business, status='ACTIVE'))
        if not leave_types or not employees:
            continue

        for emp in employees:
            for lt in leave_types:
                with transaction.atomic():
                    if not lt.is_carry_forward or lt.max_carry_forward_days <= 0:
                        LeaveBalance.objects.get_or_create(
                            employee=emp, leave_type=lt, year=target_year, defaults=_BALANCE_DEFAULTS,
                        )
                        summary['skipped_no_carry'] += 1
                        continue
                    if LeaveTransaction.objects.filter(
                        employee=emp, leave_type=lt, transaction_type=LeaveTransaction.TxType.CARRY_FORWARD,
                        notes=marker,
                    ).exists():
                        summary['skipped_duplicate'] += 1
                        continue
                    prev = LeaveBalance.objects.filter(employee=emp, leave_type=lt, year=prev_year).first()
                    available = _round_days(prev.available) if prev else _ZERO
                    carry = min(max(_ZERO, available), _round_days(lt.max_carry_forward_days))
                    balance, _ = LeaveBalance.objects.select_for_update().get_or_create(
                        employee=emp, leave_type=lt, year=target_year, defaults=_BALANCE_DEFAULTS,
                    )
                    balance.carried_forward = carry
                    balance.save(update_fields=['carried_forward', 'updated_at'])
                    balance.refresh_from_db()
                    LeaveTransaction.objects.create(
                        employee=emp,
                        leave_type=lt,
                        transaction_type=LeaveTransaction.TxType.CARRY_FORWARD,
                        days=carry,
                        balance_after=_round_days(balance.available),
                        notes=marker,
                    )
                    summary['rolled_over'] += 1
    return summary


@shared_task(name='leaves.accrue_monthly_leave_task')
def accrue_monthly_leave_task(business_id=None):
    return accrue_monthly_leave(business_id=business_id)


@shared_task(name='leaves.rollover_leave_year_task')
def rollover_leave_year_task(business_id=None, new_year=None):
    return rollover_leave_year(business_id=business_id, new_year=new_year)
