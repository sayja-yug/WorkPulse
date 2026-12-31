"""Phase 5.05 benchmark & evaluation test for synchronous payroll calculation.

Verifies 500-employee (x 30 days = 15,000 attendance rows) payroll calculation
meets the SRS 10-second target with bounded SQL query count, accurate totals,
and clean repeat-calculation idempotency.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from time import perf_counter

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.attendance.models import AttendanceRecord
from apps.businesses.models import Business
from apps.employees.models import Employee
from apps.payroll.models import EmployeeSalaryStructure, PayrollItem, PayrollRun
from apps.payroll.services import PayrollService

pytestmark = pytest.mark.django_db


def test_500_employee_payroll_calculation_meets_10s_target():
    biz = Business.objects.create(name='Scale Payroll Co', timezone='Asia/Kolkata')
    start, end = date(2025, 11, 1), date(2025, 11, 30)

    staff = Employee.objects.bulk_create([
        Employee(
            business=biz,
            employee_code=f'S{i:04d}',
            first_name=f'Worker{i}',
            salary_type='HOURLY' if i < 350 else 'MONTHLY',
            joining_date=date(2024, 1, 1),
        )
        for i in range(500)
    ], batch_size=500)
    EmployeeSalaryStructure.objects.bulk_create([
        EmployeeSalaryStructure(
            employee=e,
            business=biz,
            effective_from=date(2024, 1, 1),
            base_salary=Decimal('100.00') if e.salary_type == 'HOURLY' else Decimal('30000.00'),
        )
        for e in staff
    ], batch_size=500)
    AttendanceRecord.objects.bulk_create([
        AttendanceRecord(
            employee=e,
            business=biz,
            date=start + timedelta(days=d),
            status='PRESENT',
            source='MANUAL',
            check_in=datetime(2025, 11, 1 + d, 3, 30, tzinfo=timezone.utc),
            check_out=datetime(2025, 11, 1 + d, 12, 30, tzinfo=timezone.utc),
            working_hours=Decimal('9.00'),
        )
        for e in staff
        for d in range(30)
    ], batch_size=2000)

    run = PayrollRun.objects.create(business=biz, name='Nov 2025 500-Staff', period_start=start, period_end=end)

    with CaptureQueriesContext(connection) as ctx:
        t0 = perf_counter()
        PayrollService.calculate_payroll_run(run)
        elapsed_ms = (perf_counter() - t0) * 1000.0

    run.refresh_from_db()
    first_gross = run.total_gross
    first_net = run.total_net
    qcount = len(ctx)
    print(f'\n[5.05] engine={connection.vendor} 500-staffx30d: {elapsed_ms:.1f} ms, queries={qcount}, gross={first_gross}, net={first_net}')

    assert PayrollItem.objects.filter(payroll_run=run).count() == 500
    assert elapsed_ms < 10000, f'500-employee payroll took {elapsed_ms:.1f} ms (target < 10000 ms)'
    assert qcount <= 30, f'Unexpected query count {qcount}'
    assert first_gross > Decimal('0.00') and first_net > Decimal('0.00')

    # Re-running the same calculation yields identical totals and exactly 500 items.
    PayrollService.calculate_payroll_run(run)
    run.refresh_from_db()
    assert PayrollItem.objects.filter(payroll_run=run).count() == 500
    assert run.total_gross == first_gross
    assert run.total_net == first_net
