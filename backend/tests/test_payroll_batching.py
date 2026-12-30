from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import User
from apps.businesses.models import Business
from apps.employees.models import Employee
from apps.notifications.models import Notification, NotificationPreference
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun, Payslip, SalaryPayment
from apps.payroll.services import PayrollService


@pytest.mark.django_db
@pytest.mark.parametrize('size', [1, 100, 500])
def test_approve_and_disburse_batch_queries_at_scale(size):
    business = Business.objects.create(name=f'Batch{size}', timezone='Asia/Kolkata')
    owner = User.objects.create_user(email=f'owner{size}@batch.test', active_business=business)
    users = User.objects.bulk_create([
        User(email=f'u{size}-{i}@batch.test', first_name=f'U{i}', active_business=business)
        for i in range(size)
    ], batch_size=200)
    employees = Employee.objects.bulk_create([
        Employee(
            business=business, user=users[i], employee_code=f'B{i:04d}',
            first_name=f'Worker{i}', salary_type='MONTHLY', joining_date=date(2025, 1, 1),
        )
        for i in range(size)
    ], batch_size=200)
    EmployeeSalaryStructure.objects.bulk_create([
        EmployeeSalaryStructure(
            business=business, employee=emp, base_salary=Decimal('10000.00'),
            effective_from=date(2025, 1, 1),
        )
        for emp in employees
    ], batch_size=200)

    # Opt out the first user via company-specific IN_APP preference when present.
    NotificationPreference.objects.create(
        user=users[0], business=business, channel='IN_APP', event_type='PAYROLL', is_enabled=False,
    )

    run = PayrollRun.objects.create(
        business=business, name=f'May {size}', period_start=date(2025, 5, 1), period_end=date(2025, 5, 31),
    )
    PayrollService.calculate_payroll_run(run)

    with CaptureQueriesContext(connection) as approve_q:
        PayrollService.approve_and_lock(run, owner)

    assert Payslip.objects.filter(business=business).count() == size
    # All payslip numbers unique and totals preserved.
    nums = list(Payslip.objects.filter(business=business).values_list('payslip_number', flat=True))
    assert len(set(nums)) == size
    assert run.total_net == Decimal('8300.00') * size
    # Batched in chunks of 200 (never O(N) per-employee queries).
    assert len(approve_q) <= 25, f'approve_and_lock used {len(approve_q)} queries for {size} staff'

    with CaptureQueriesContext(connection) as disburse_q:
        count = PayrollService.disburse(run, owner, 'BANK_TRANSFER', payment_date=date(2025, 5, 31))

    assert count == size
    assert SalaryPayment.objects.filter(payroll_item__payroll_run=run, status='COMPLETED').count() == size
    assert sum(SalaryPayment.objects.filter(payroll_item__payroll_run=run).values_list('amount', flat=True)) == run.total_net
    # User 0 opted out; everyone else receives exactly 1 notification.
    assert Notification.objects.filter(business=business, type='PAYROLL').count() == size - 1
    assert not Notification.objects.filter(business=business, user=users[0]).exists()
    assert len(disburse_q) <= 20, f'disburse used {len(disburse_q)} queries for {size} staff'
    print(f'\n[BATCH {size}] approve_queries={len(approve_q)} disburse_queries={len(disburse_q)}', flush=True)


@pytest.mark.django_db
def test_batched_approve_rolls_back_and_dedupes_collisions():
    business = Business.objects.create(name='RollbackCo', timezone='Asia/Kolkata')
    owner = User.objects.create_user(email='owner@rb.test', active_business=business)
    emps = Employee.objects.bulk_create([
        Employee(business=business, employee_code=code, first_name=f'W{i}',
                 salary_type='MONTHLY', joining_date=date(2025, 1, 1))
        for i, code in enumerate(['D1', 'D-1', 'D--1'])
    ])
    EmployeeSalaryStructure.objects.bulk_create([
        EmployeeSalaryStructure(business=business, employee=e, base_salary=Decimal('10000.00'),
                                effective_from=date(2025, 1, 1))
        for e in emps
    ])
    run = PayrollRun.objects.create(
        business=business, name='May', period_start=date(2025, 5, 1), period_end=date(2025, 5, 31),
    )
    PayrollService.calculate_payroll_run(run)

    with patch.object(Payslip.objects, 'bulk_create', side_effect=RuntimeError('insert failed')):
        with pytest.raises(RuntimeError, match='insert failed'):
            PayrollService.approve_and_lock(run, owner)
    run.refresh_from_db()
    assert run.status == PayrollRun.Status.REVIEW
    assert not Payslip.objects.exists()

    PayrollService.approve_and_lock(run, owner)
    nums = list(Payslip.objects.filter(business=business).values_list('payslip_number', flat=True))
    assert len(nums) == 3 and len(set(nums)) == 3
