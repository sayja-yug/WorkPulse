"""Phase 7.01 live PostgreSQL concurrency tests.

Runs against disposable loopback PostgreSQL 18.6 via run_disposable_pg_check.py
to exercise real row-level locks (SELECT ... FOR UPDATE), single-decision
guarantees, balance integrity, and idempotent retries across concurrent threads.
"""
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.db import connection, connections
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import Role, User, UserRole
from apps.advances.models import Advance
from apps.attendance.corrections import request_correction, review_correction
from apps.attendance.models import AttendanceCorrection, AttendanceRecord
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee
from apps.expenses.models import CashTransaction
from apps.expenses.services import CashbookService
from apps.leaves.models import LeaveBalance, LeaveRequest, LeaveType
from apps.leaves.services import LeaveService
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun, Payslip
from apps.payroll.services import PayrollService

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(connection.vendor != 'postgresql', reason='Requires live PostgreSQL row locks'),
]


def _run_concurrent(n, fn):
    barrier = threading.Barrier(n)

    def wrapper(idx):
        connections.close_all()
        try:
            barrier.wait(timeout=10)
            return ('ok', fn(idx))
        except Exception as exc:
            return ('err', exc)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=n) as pool:
        return list(pool.map(wrapper, range(n)))


def _seed_base():
    call_command('init_system', verbosity=0)
    biz = Business.objects.create(name='Conc Co', timezone='Asia/Kolkata')
    owner = User.objects.create_user(email='owner@conc.test', active_business=biz)
    hr = User.objects.create_user(email='hr@conc.test', active_business=biz)
    emp_u = User.objects.create_user(email='emp@conc.test', active_business=biz)
    for u, is_own, rc in ((owner, True, 'BUSINESS_OWNER'), (hr, False, 'HR_MANAGER'), (emp_u, False, 'EMPLOYEE')):
        BusinessMembership.objects.create(user=u, business=biz, is_owner=is_own, is_active=True)
        UserRole.objects.create(user=u, business=biz, role=Role.objects.get(code=rc))
    emp = Employee.objects.create(
        business=biz, user=emp_u, employee_code='C1', first_name='Conny',
        salary_type='MONTHLY', joining_date=date(2024, 1, 1),
    )
    return biz, owner, hr, emp_u, emp


def test_concurrent_correction_review_single_decision():
    biz, owner, hr, emp_u, emp = _seed_base()
    att = AttendanceRecord.objects.create(
        business=biz, employee=emp, date=date(2025, 11, 10), status='ABSENT', source='MANUAL',
    )
    corr = request_correction(
        emp_u, biz, att, 'PRESENT', 'Forgot punch',
        corrected_check_in=datetime(2025, 11, 10, 3, 30, tzinfo=timezone.utc),
        corrected_check_out=datetime(2025, 11, 10, 12, 30, tzinfo=timezone.utc),
    )

    reviewers = [owner, hr]
    outcomes = _run_concurrent(
        2, lambda i: review_correction(
            AttendanceCorrection.objects.get(pk=corr.pk), reviewers[i], biz, True, f'ok-{i}',
        )
    )
    ok_count = sum(1 for k, _ in outcomes if k == 'ok')
    err_count = sum(1 for k, _ in outcomes if k == 'err')
    assert ok_count == 1 and err_count == 1, outcomes
    corr.refresh_from_db()
    assert corr.status == AttendanceCorrection.Status.APPROVED


def test_concurrent_leave_approval_deducts_balance_once():
    biz, owner, hr, _, emp = _seed_base()
    lt = LeaveType.objects.create(business=biz, name='Casual', code='CL', max_days_per_year=12)
    LeaveBalance.objects.create(
        employee=emp, leave_type=lt, year=2025,
        allocated=Decimal('10.00'), used=Decimal('0.00'),
        carried_forward=Decimal('0.00'), adjusted=Decimal('0.00'),
    )
    req = LeaveService.apply_leave(emp, lt, date(2025, 11, 12), date(2025, 11, 13), 'Personal')

    approvers = [owner, hr]
    outcomes = _run_concurrent(
        2, lambda i: LeaveService.approve_leave(
            LeaveRequest.objects.get(pk=req.pk), approvers[i], f'approved-{i}',
        )
    )
    assert sum(1 for k, _ in outcomes if k == 'ok') == 1, outcomes
    assert sum(1 for k, _ in outcomes if k == 'err') == 1, outcomes
    bal = LeaveBalance.objects.get(employee=emp, leave_type=lt, year=2025)
    assert bal.used == Decimal('2.00')


def test_concurrent_advance_approval_single_decision():
    biz, owner, _, _, emp = _seed_base()
    owner2 = User.objects.create_user(email='owner2@conc.test', active_business=biz)
    BusinessMembership.objects.create(user=owner2, business=biz, is_owner=True, is_active=True)
    UserRole.objects.create(user=owner2, business=biz, role=Role.objects.get(code='BUSINESS_OWNER'))
    adv = Advance.objects.create(
        business=biz, employee=emp, amount=Decimal('2000.00'),
        reason='Medical', status=Advance.Status.PENDING,
    )

    def approve_api(idx):
        user = owner if idx == 0 else owner2
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION='Bearer ' + str(AccessToken.for_user(user)), HTTP_X_BUSINESS_ID=str(biz.pk))
        return c.post(f'/api/v1/advances/{adv.pk}/approve/', {}, format='json').status_code

    outcomes = _run_concurrent(2, approve_api)
    statuses = sorted(v for k, v in outcomes if k == 'ok')
    assert statuses == [200, 400], outcomes
    adv.refresh_from_db()
    assert adv.status == Advance.Status.APPROVED


def test_concurrent_payroll_approval_creates_single_payslip():
    biz, owner, hr, _, emp = _seed_base()
    EmployeeSalaryStructure.objects.create(
        employee=emp, business=biz, effective_from=date(2024, 1, 1), base_salary=Decimal('30000.00'),
    )
    AttendanceRecord.objects.create(
        business=biz, employee=emp, date=date(2025, 11, 1), status='PRESENT', source='MANUAL',
        check_in=datetime(2025, 11, 1, 3, 30, tzinfo=timezone.utc),
        check_out=datetime(2025, 11, 1, 12, 30, tzinfo=timezone.utc),
        working_hours=Decimal('9.00'),
    )
    run = PayrollRun.objects.create(
        business=biz, name='Nov Conc Run', period_start=date(2025, 11, 1), period_end=date(2025, 11, 30),
    )
    PayrollService.calculate_payroll_run(run)

    approvers = [owner, hr]
    outcomes = _run_concurrent(
        2, lambda i: PayrollService.approve_and_lock(PayrollRun.objects.get(pk=run.pk), approved_by=approvers[i])
    )
    assert sum(1 for k, _ in outcomes if k == 'ok') == 1, outcomes
    assert sum(1 for k, _ in outcomes if k == 'err') == 1, outcomes
    assert Payslip.objects.filter(business=biz).count() == 1


def test_concurrent_cashbook_writes_and_idempotent_reference_preserve_balance():
    biz, owner, _, _, _ = _seed_base()

    # 5 distinct concurrent CASH_IN entries of 100.00 each + 2 duplicate-reference retries of 100.00.
    def write_tx(idx):
        ref = 'CONC-REF-1' if idx >= 5 else ''
        return CashbookService.record_transaction(
            business=biz,
            tx_type='CASH_IN',
            amount=Decimal('100.00'),
            description='Concurrent entry' if ref else f'Entry {idx}',
            date=date(2025, 11, 15),
            created_by=owner,
            reference=ref,
        )

    outcomes = _run_concurrent(7, write_tx)
    assert all(k == 'ok' for k, _ in outcomes), outcomes
    assert CashTransaction.objects.filter(business=biz).count() == 6
    assert CashTransaction.objects.filter(business=biz, reference='CONC-REF-1').count() == 1
    assert CashbookService.get_current_balance(biz, include_payroll=False) == Decimal('600.00')
