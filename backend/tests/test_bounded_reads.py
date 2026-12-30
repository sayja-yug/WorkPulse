import io
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import openpyxl
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.attendance.models import AttendanceRecord
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee, EmploymentHistory
from apps.employees.views import EmployeeViewSet
from apps.payroll.models import EmployeeSalaryStructure


def make_owner(business):
    grants = ['employee.view', 'attendance.view', 'attendance.view_reports', 'payroll.view']
    user = User.objects.create_user(email='owner@bound.test', active_business=business)
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'module': code.split('.')[0], 'name': code})
    BusinessMembership.objects.create(user=user, business=business, granted_permissions=grants, is_owner=True)
    role, _ = Role.objects.get_or_create(code='BUSINESS_OWNER', is_system=True, defaults={'name': 'Owner'})
    UserRole.objects.create(user=user, business=business, role=role)
    return user


@pytest.mark.django_db
def test_hourly_earnings_is_bounded_and_uses_constant_queries():
    business = Business.objects.create(name='BoundCo', timezone='UTC')
    owner = make_owner(business)
    emp = Employee.objects.create(
        business=business, first_name='Long', employee_code='L1',
        salary_type='HOURLY', joining_date=date(2023, 1, 1),
    )
    EmployeeSalaryStructure.objects.create(
        business=business, employee=emp, base_salary=Decimal('100.00'), effective_from=date(2023, 1, 1),
    )
    # 18 months of attendance (1 day per month).
    AttendanceRecord.objects.bulk_create([
        AttendanceRecord(
            business=business, employee=emp,
            date=date(2024 + m // 12, m % 12 + 1, 15),
            status='PRESENT', working_hours=Decimal('8.00'),
        )
        for m in range(18)
    ])

    client = APIClient()
    client.force_authenticate(owner)
    with patch('django.utils.timezone.now') as now_mock:
        from datetime import datetime, timezone
        now_mock.return_value = datetime(2025, 12, 31, tzinfo=timezone.utc)
        with CaptureQueriesContext(connection) as queries:
            res = client.get('/api/v1/payroll/payslips/hourly-earnings/', {'employee': str(emp.pk)})
        assert res.status_code == 200
        body = res.json()
        assert len(body['months']) == 12
        assert body['truncated'] is True
        # Must NOT run one salary-structure query per month.
        assert len(queries) <= 10, f'Expected <=10 queries, got {len(queries)}'

        # Explicit older month still resolves cleanly with exact total.
        older = client.get('/api/v1/payroll/payslips/hourly-earnings/', {
            'employee': str(emp.pk), 'month': '2024-01',
        }).json()
        assert len(older['months']) == 1
        assert Decimal(str(older['months'][0]['gross'])) == Decimal('800.00')


@pytest.mark.django_db
def test_attendance_report_bounds_date_range():
    business = Business.objects.create(name='RangeCo', timezone='UTC')
    owner = make_owner(business)
    client = APIClient()
    client.force_authenticate(owner)

    too_wide = client.get('/api/v1/reports/attendance/', {
        'date_from': '2020-01-01', 'date_to': '2025-12-31',
    })
    assert too_wide.status_code == 400
    assert 'date_to' in too_wide.json()['error']['details']

    ok = client.get('/api/v1/reports/attendance/', {
        'date_from': '2025-01-01', 'date_to': '2025-12-31',
    })
    assert ok.status_code == 200


@pytest.mark.django_db
def test_employee_excel_export_streams_sanitizes_and_enforces_limit():
    business = Business.objects.create(name='ExportCo', timezone='UTC')
    owner = make_owner(business)
    Employee.objects.create(
        business=business, first_name='=SUM(1,1)', last_name='Safe',
        employee_code='X1', joining_date=date(2025, 1, 1),
    )
    Employee.objects.create(
        business=business, first_name='Bob', last_name='Builder',
        employee_code='X2', joining_date=date(2025, 1, 2),
    )
    client = APIClient()
    client.force_authenticate(owner)

    res = client.get('/api/v1/employees/export-excel/')
    assert res.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(res.content), read_only=True)
    rows = list(wb.active.iter_rows(values_only=True))
    wb.close()
    assert len(rows) == 3  # header + 2 employees
    assert rows[1][1] == "'=SUM(1,1)"
    assert rows[2][1] == 'Bob'

    with patch.object(EmployeeViewSet, 'EXPORT_MAX_ROWS', 1):
        blocked = client.get('/api/v1/employees/export-excel/')
        assert blocked.status_code == 400


@pytest.mark.django_db
def test_long_employment_history_stays_paginated():
    business = Business.objects.create(name='LongHistCo', timezone='UTC')
    owner = make_owner(business)
    emp = Employee.objects.create(
        business=business, first_name='Vet', employee_code='V1', joining_date=date(2020, 1, 1),
    )
    EmploymentHistory.objects.bulk_create([
        EmploymentHistory(employee=emp, change_type='UPDATE',
                          effective_date=date(2020, 1, 1) + timedelta(days=i), notes=f'E{i}')
        for i in range(150)
    ])
    client = APIClient()
    client.force_authenticate(owner)
    url = f'/api/v1/employees/{emp.pk}/history/'
    page = client.get(url, {'page': 1, 'page_size': 50}).json()
    assert page['count'] == 150 and len(page['data']) == 50
    assert client.get(url, {'page_size': 101}).status_code == 400
