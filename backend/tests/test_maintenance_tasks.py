"""Phase 5.03 idempotent leave accrual, year rollover, and roster maintenance tests."""
from datetime import date
from decimal import Decimal

import pytest
from django_celery_beat.models import PeriodicTask

import config
from apps.businesses.models import Business
from apps.employees.models import Employee
from apps.leaves.models import LeaveBalance, LeaveTransaction, LeaveType
from apps.leaves.tasks import accrue_monthly_leave, rollover_leave_year
from apps.shifts.models import Shift, ShiftAssignment
from apps.shifts.tasks import ensure_recurring_assignments
from common.tasks import install_maintenance_schedules

pytestmark = pytest.mark.django_db


def test_monthly_leave_accrual_caps_and_idempotent_rerun():
    biz = Business.objects.create(name='Leave Co', timezone='Asia/Kolkata')
    emp = Employee.objects.create(
        business=biz, employee_code='E1', first_name='Asha', joining_date=date(2024, 1, 1),
    )
    lt = LeaveType.objects.create(business=biz, name='Casual', code='CL', max_days_per_year=12)

    s1 = accrue_monthly_leave(business_id=biz.pk, as_of=date(2025, 11, 1))
    assert s1 == {'processed': 1, 'skipped_duplicate': 0, 'capped': 0}

    # Rerun for the exact same month creates zero duplicates.
    s2 = accrue_monthly_leave(business_id=biz.pk, as_of=date(2025, 11, 15))
    assert s2 == {'processed': 0, 'skipped_duplicate': 1, 'capped': 0}

    bal = LeaveBalance.objects.get(employee=emp, leave_type=lt, year=2025)
    assert bal.allocated == Decimal('1.00')
    assert LeaveTransaction.objects.filter(employee=emp, leave_type=lt).count() == 1

    # Policy cap enforced: at 11.50 allocated, December accrual adds only 0.50 (total 12.00).
    bal.allocated = Decimal('11.50')
    bal.save(update_fields=['allocated'])
    accrue_monthly_leave(business_id=biz.pk, as_of=date(2025, 12, 1))
    bal.refresh_from_db()
    assert bal.allocated == Decimal('12.00')

    # Subsequent month sees capped = 1 and adds nothing.
    s4 = accrue_monthly_leave(business_id=biz.pk, as_of=date(2025, 12, 20))
    assert s4 == {'processed': 0, 'skipped_duplicate': 1, 'capped': 0}


def test_year_rollover_respects_carry_policy_cap_and_idempotency():
    biz = Business.objects.create(name='Rollover Co', timezone='Asia/Kolkata')
    emp = Employee.objects.create(
        business=biz, employee_code='E2', first_name='Ravi', joining_date=date(2024, 1, 1),
    )
    lt_carry = LeaveType.objects.create(
        business=biz, name='Earned', code='EL', max_days_per_year=18,
        is_carry_forward=True, max_carry_forward_days=5,
    )
    lt_no_carry = LeaveType.objects.create(
        business=biz, name='Sick', code='SL', max_days_per_year=10,
        is_carry_forward=False, max_carry_forward_days=0,
    )
    LeaveBalance.objects.create(
        employee=emp, leave_type=lt_carry, year=2025,
        allocated=Decimal('12.00'), used=Decimal('2.00'),  # 10 available -> capped at 5
    )
    LeaveBalance.objects.create(
        employee=emp, leave_type=lt_no_carry, year=2025,
        allocated=Decimal('10.00'), used=Decimal('0.00'),
    )

    s1 = rollover_leave_year(business_id=biz.pk, new_year=2026)
    assert s1 == {'rolled_over': 1, 'skipped_duplicate': 0, 'skipped_no_carry': 1}

    # Rerun creates zero duplicates and keeps carried_forward at 5.00.
    s2 = rollover_leave_year(business_id=biz.pk, new_year=2026)
    assert s2 == {'rolled_over': 0, 'skipped_duplicate': 1, 'skipped_no_carry': 1}

    el_2026 = LeaveBalance.objects.get(employee=emp, leave_type=lt_carry, year=2026)
    sl_2026 = LeaveBalance.objects.get(employee=emp, leave_type=lt_no_carry, year=2026)
    assert el_2026.carried_forward == Decimal('5.00')
    assert sl_2026.carried_forward == Decimal('0.00')
    assert LeaveTransaction.objects.filter(
        employee=emp, transaction_type=LeaveTransaction.TxType.CARRY_FORWARD
    ).count() == 1


def test_recurring_roster_respects_existing_company_dates_and_idempotency():
    biz_a = Business.objects.create(name='Roster A', timezone='Asia/Kolkata')
    biz_b = Business.objects.create(name='Roster B', timezone='Asia/Kolkata')
    emp = Employee.objects.create(
        business=biz_a, employee_code='R1', first_name='Kiran', joining_date=date(2024, 1, 1),
    )
    shift_day = Shift.objects.create(
        business=biz_a, name='Day', code='DAY', start_time='09:00', end_time='17:00',
    )
    shift_override = Shift.objects.create(
        business=biz_a, name='Special', code='SPC', start_time='10:00', end_time='18:00',
    )
    shift_other_biz = Shift.objects.create(
        business=biz_b, name='Foreign', code='FOR', start_time='09:00', end_time='17:00',
    )
    # Manual override on Monday 2025-11-03 must NOT be overwritten.
    ShiftAssignment.objects.create(
        employee=emp, shift=shift_override,
        effective_from=date(2025, 11, 3), effective_to=date(2025, 11, 3),
    )
    biz_a.settings = {
        'recurring_rosters': [
            {'employee_id': str(emp.pk), 'shift_id': str(shift_day.pk), 'weekdays': [0, 2]},  # Mon, Wed
            {'employee_id': str(emp.pk), 'shift_id': str(shift_other_biz.pk), 'weekdays': [1]},  # Invalid cross-biz
        ]
    }
    biz_a.save(update_fields=['settings'])

    # 7-day window starting Mon 2025-11-03 -> Mon (skip override) + Wed 2025-11-05 (create).
    s1 = ensure_recurring_assignments(business_id=biz_a.pk, as_of=date(2025, 11, 3), horizon_days=7)
    assert s1 == {'created': 1, 'skipped_existing': 1, 'skipped_invalid': 1}

    # Rerun creates zero duplicate assignments.
    s2 = ensure_recurring_assignments(business_id=biz_a.pk, as_of=date(2025, 11, 3), horizon_days=7)
    assert s2 == {'created': 0, 'skipped_existing': 2, 'skipped_invalid': 1}

    assert ShiftAssignment.objects.filter(employee=emp).count() == 2
    assert ShiftAssignment.objects.get(employee=emp, effective_from=date(2025, 11, 3)).shift == shift_override
    assert ShiftAssignment.objects.get(employee=emp, effective_from=date(2025, 11, 5)).shift == shift_day


def test_install_maintenance_schedules_idempotent_and_tasks_registered():
    first = install_maintenance_schedules()
    second = install_maintenance_schedules()
    assert first == second
    assert len(first) == 3
    assert PeriodicTask.objects.filter(name__in=first).count() == 3

    config.celery_app.loader.import_default_modules()
    for name in (
        'leaves.accrue_monthly_leave_task',
        'leaves.rollover_leave_year_task',
        'shifts.ensure_recurring_assignments_task',
    ):
        assert name in config.celery_app.tasks
