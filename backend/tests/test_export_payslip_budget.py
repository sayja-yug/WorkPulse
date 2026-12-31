"""Phase 5.04 export streaming & payslip generation budget verification."""
import io
import tracemalloc
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from time import perf_counter

import openpyxl
import pytest
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import Role, User, UserRole
from apps.attendance.models import AttendanceRecord
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun, Payslip
from apps.payroll.services import PayrollService

pytestmark = pytest.mark.django_db


def _owner_client(email='owner@exportbudget.test'):
    from django.core.management import call_command
    call_command('init_system', verbosity=0)
    biz = Business.objects.create(name='Export Budget Co', timezone='Asia/Kolkata')
    owner = User.objects.create_user(email=email, active_business=biz)
    BusinessMembership.objects.create(user=owner, business=biz, is_owner=True)
    UserRole.objects.create(business=biz, user=owner, role=Role.objects.get(code='BUSINESS_OWNER'))
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION='Bearer ' + str(AccessToken.for_user(owner)),
        HTTP_X_BUSINESS_ID=str(biz.pk),
    )
    return biz, owner, client


def test_employee_excel_export_1000_rows_meets_budget_and_is_private():
    biz, _, client = _owner_client()
    Employee.objects.bulk_create([
        Employee(
            business=biz,
            employee_code=f'EX{i:04d}',
            first_name=f'User{i}',
            last_name='=cmd|calc',  # formula injection test
            salary_type='MONTHLY',
            joining_date=date(2024, 1, 1),
        )
        for i in range(1000)
    ], batch_size=500)

    tracemalloc.start()
    t0 = perf_counter()
    res = client.get('/api/v1/employees/export-excel/')
    elapsed_ms = (perf_counter() - t0) * 1000.0
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print(f'\n[5.04] 1000-row export: {elapsed_ms:.1f} ms, peak={peak_bytes / (1024 * 1024):.2f} MB')

    assert res.status_code == 200
    assert 'private' in res['Cache-Control'] and 'no-store' in res['Cache-Control']
    assert res['X-Content-Type-Options'] == 'nosniff'
    assert res['Content-Disposition'].startswith('attachment; filename="employees_')
    # Budget: 1,000-row streaming export stays well under 10 s and 64 MB peak Python memory.
    assert elapsed_ms < 10000, f'Export took {elapsed_ms:.1f} ms'
    assert peak_bytes < 64 * 1024 * 1024, f'Peak memory {peak_bytes} bytes'

    wb = openpyxl.load_workbook(io.BytesIO(res.content), read_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    wb.close()
    assert len(rows) == 1001  # header + 1000 rows
    # Formula-injection prefix must be escaped with leading apostrophe.
    assert str(rows[1][2]).startswith("'=")


def test_payslip_generation_and_private_read_for_500_staff_meets_budget():
    biz, owner, client = _owner_client('owner@slipbudget.test')
    start, end = date(2025, 11, 1), date(2025, 11, 30)
    staff = Employee.objects.bulk_create([
        Employee(
            business=biz, employee_code=f'P{i:04d}', first_name=f'Staff{i}',
            salary_type='MONTHLY', joining_date=date(2024, 1, 1),
        )
        for i in range(500)
    ], batch_size=500)
    EmployeeSalaryStructure.objects.bulk_create([
        EmployeeSalaryStructure(
            employee=e, business=biz, effective_from=date(2024, 1, 1), base_salary=Decimal('30000.00'),
        )
        for e in staff
    ], batch_size=500)
    AttendanceRecord.objects.bulk_create([
        AttendanceRecord(
            employee=e, business=biz, date=start, status='PRESENT', source='MANUAL',
            check_in=datetime(2025, 11, 1, 3, 30, tzinfo=timezone.utc),
            check_out=datetime(2025, 11, 1, 12, 30, tzinfo=timezone.utc),
            working_hours=Decimal('9.00'),
        )
        for e in staff
    ], batch_size=500)
    run = PayrollRun.objects.create(business=biz, name='Nov 500 Slips', period_start=start, period_end=end)
    PayrollService.calculate_payroll_run(run)

    t0 = perf_counter()
    PayrollService.approve_and_lock(run, approved_by=owner)
    approve_ms = (perf_counter() - t0) * 1000.0
    print(f'\n[5.04] 500-staff approve+payslips: {approve_ms:.1f} ms')

    assert Payslip.objects.filter(business=biz).count() == 500
    assert approve_ms < 10000, f'500-staff approve+payslip generation took {approve_ms:.1f} ms'

    # Printable payslip JSON endpoint stays private and paginated.
    res = client.get('/api/v1/payroll/payslips/')
    assert res.status_code == 200
    assert 'private' in res['Cache-Control'] and 'no-store' in res['Cache-Control']
    assert res.data['count'] == 500
