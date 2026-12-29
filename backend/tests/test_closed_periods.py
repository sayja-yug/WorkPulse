from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.attendance.models import AttendanceRecord
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee
from apps.leaves.models import LeaveBalance, LeaveRequest, LeaveType
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun
from apps.payroll.services import PayrollService

ATT = '/api/v1/attendance/'
LEAVES = '/api/v1/leaves/'
RUNS = '/api/v1/payroll/runs/'
DAY = date(2025, 5, 10)
OPEN_DAY = date(2025, 6, 10)
START = datetime(2025, 5, 10, 3, 30, tzinfo=timezone.utc)  # 09:00 IST


def make_owner(business):
    grants = [
        'attendance.view', 'attendance.mark', 'attendance.mark_own', 'attendance.approve',
        'leave.view', 'leave.apply', 'leave.approve', 'leave.reject',
        'payroll.view', 'payroll.calculate', 'payroll.approve',
    ]
    user = User.objects.create_user(email='owner@closed.test', active_business=business)
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'module': code.split('.')[0], 'name': code})
    BusinessMembership.objects.create(user=user, business=business, granted_permissions=grants, is_owner=True)
    role, _ = Role.objects.get_or_create(code='BUSINESS_OWNER', is_system=True, defaults={'name': 'BUSINESS_OWNER'})
    UserRole.objects.create(user=user, business=business, role=role)
    return user


@pytest.fixture
def env(db):
    business = Business.objects.create(name='ClosedCo', timezone='Asia/Kolkata')
    branch = Branch.objects.create(business=business, name='HQ', code='HQ')
    owner = make_owner(business)
    emp = Employee.objects.create(
        business=business, user=owner, first_name='Alice', branch=branch,
        employee_code='E1', salary_type='HOURLY', joining_date=date(2025, 1, 1),
    )
    EmployeeSalaryStructure.objects.create(
        business=business, employee=emp, base_salary=Decimal('100.00'),
        effective_from=date(2025, 1, 1), is_current=True,
    )
    leave_type = LeaveType.objects.create(
        business=business, name='Casual Leave', code='CL', max_days_per_year=12, is_paid=True,
    )
    LeaveBalance.objects.create(
        employee=emp, leave_type=leave_type, year=2025, allocated=Decimal('12.00'),
    )
    record = AttendanceRecord.objects.create(
        business=business, employee=emp, date=DAY, status='PRESENT',
        check_in=START, check_out=START + timedelta(hours=8), working_hours=Decimal('8.00'),
    )
    run = PayrollRun.objects.create(
        business=business, name='May 2025', period_start=date(2025, 5, 1), period_end=date(2025, 5, 31),
    )
    PayrollService.calculate_payroll_run(run)
    client = APIClient()
    client.force_authenticate(owner)
    return client, owner, business, emp, record, run, leave_type


def finalize(run, owner, status='APPROVED'):
    PayrollService.approve_and_lock(run, owner)
    if status == 'LOCKED':
        run.status = PayrollRun.Status.LOCKED
        run.save(update_fields=['status', 'updated_at'])


@pytest.mark.parametrize('final_status', ['APPROVED', 'LOCKED'])
def test_finalized_period_blocks_all_attendance_and_leave_writes(env, final_status):
    client, owner, business, emp, record, run, leave_type = env

    # Submit a leave request before finalization (both full-day and half-day tested).
    pending_leave = LeaveRequest.objects.create(
        business=business, employee=emp, leave_type=leave_type,
        start_date=date(2025, 5, 12), end_date=date(2025, 5, 12), days=Decimal('1.0'), reason='Personal',
    )
    pending_half = LeaveRequest.objects.create(
        business=business, employee=emp, leave_type=leave_type,
        start_date=date(2025, 5, 13), end_date=date(2025, 5, 13), days=Decimal('0.5'),
        is_half_day=True, reason='Half day',
    )
    finalize(run, owner, status=final_status)

    # Ordinary create inside closed period
    assert client.post(ATT, {
        'employee': str(emp.pk), 'date': '2025-05-11', 'status': 'PRESENT',
    }, format='json').status_code == 400

    # Ordinary update inside closed period
    assert client.patch(f'{ATT}{record.pk}/', {'working_hours': '2.00'}, format='json').status_code == 400

    # Moving OUT of closed period
    assert client.patch(f'{ATT}{record.pk}/', {'date': OPEN_DAY.isoformat()}, format='json').status_code == 400

    # Moving INTO closed period
    open_rec = AttendanceRecord.objects.create(
        business=business, employee=emp, date=OPEN_DAY, status='PRESENT', working_hours=Decimal('4.00'),
    )
    assert client.patch(f'{ATT}{open_rec.pk}/', {'date': '2025-05-14'}, format='json').status_code == 400

    # Delete inside closed period
    assert client.delete(f'{ATT}{record.pk}/').status_code == 400

    # Manual mark inside closed period (both existing and new date)
    assert client.post(ATT + 'mark-manual/', {
        'employee_id': str(emp.pk), 'date': DAY.isoformat(), 'status': 'ABSENT',
    }, format='json').status_code == 400
    assert client.post(ATT + 'mark-manual/', {
        'employee_id': str(emp.pk), 'date': '2025-05-15', 'status': 'PRESENT',
    }, format='json').status_code == 400

    # Self check-in, check-out, and team punch inside closed period
    with patch('django.utils.timezone.now', return_value=START + timedelta(hours=9)):
        assert client.post(ATT + 'check-in/', {}, format='json').status_code == 400
        assert client.post(ATT + 'check-out/', {}, format='json').status_code == 400
        assert client.post(ATT + 'punch-employee/', {
            'employee_id': str(emp.pk), 'action': 'IN',
        }, format='json').status_code == 400

    # Leave apply and approve (full-day and half-day) inside closed period
    assert client.post(LEAVES, {
        'leave_type': str(leave_type.pk), 'start_date': '2025-05-16', 'end_date': '2025-05-16', 'reason': 'Trip',
    }, format='json').status_code == 400
    assert client.patch(f'{LEAVES}{pending_leave.pk}/approve/', {}, format='json').status_code == 400
    assert client.patch(f'{LEAVES}{pending_half.pk}/approve/', {}, format='json').status_code == 400

    # Rejecting a stale pending leave request remains allowed and leaves attendance intact.
    assert client.patch(f'{LEAVES}{pending_leave.pk}/reject/', {}, format='json').status_code == 200
    record.refresh_from_db()
    assert record.working_hours == Decimal('8.00')
    assert not AttendanceRecord.objects.filter(employee=emp, date=date(2025, 5, 12)).exists()


@pytest.mark.parametrize('change', ['update', 'manual', 'punch', 'delete', 'leave_half'])
def test_material_change_after_calculation_requires_recalc_before_approval(env, change):
    client, owner, business, emp, record, run, leave_type = env
    assert run.status == PayrollRun.Status.REVIEW

    if change == 'update':
        assert client.patch(f'{ATT}{record.pk}/', {'working_hours': '6.00'}, format='json').status_code == 200
    elif change == 'manual':
        assert client.post(ATT + 'mark-manual/', {
            'employee_id': str(emp.pk), 'date': '2025-05-11', 'status': 'PRESENT',
        }, format='json').status_code == 200
    elif change == 'punch':
        with patch('django.utils.timezone.now', return_value=START + timedelta(days=1)):
            assert client.post(ATT + 'check-in/', {}, format='json').status_code == 201
    elif change == 'delete':
        assert client.delete(f'{ATT}{record.pk}/').status_code == 204
    elif change == 'leave_half':
        req = LeaveRequest.objects.create(
            business=business, employee=emp, leave_type=leave_type,
            start_date=DAY, end_date=DAY, days=Decimal('0.5'), is_half_day=True, reason='Morning off',
        )
        assert client.patch(f'{LEAVES}{req.pk}/approve/', {}, format='json').status_code == 200

    run.refresh_from_db()
    assert run.status == PayrollRun.Status.DRAFT
    assert client.post(f'{RUNS}{run.pk}/approve/').status_code == 400

    # Recalculating returns the run to REVIEW and allows approval.
    assert client.post(f'{RUNS}{run.pk}/calculate/').status_code == 200
    assert client.post(f'{RUNS}{run.pk}/approve/').status_code == 200


def test_employee_outside_finalized_run_remains_editable(env):
    client, owner, business, _, _, run, _ = env
    finalize(run, owner)
    other = Employee.objects.create(
        business=business, first_name='Bob', employee_code='E2',
        salary_type='HOURLY', joining_date=date(2025, 5, 1),
    )
    assert client.post(ATT + 'mark-manual/', {
        'employee_id': str(other.pk), 'date': DAY.isoformat(), 'status': 'PRESENT',
    }, format='json').status_code == 200
