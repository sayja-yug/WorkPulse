from datetime import date
from decimal import Decimal

import pytest
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.attendance.models import AttendanceRecord, OvertimeRecord
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun
from apps.payroll.services import PayrollService
from apps.payroll.statements import monthly_statements


def make_owner(business):
    grants = ['payroll.view', 'payroll.calculate', 'payroll.approve', 'attendance.view', 'attendance.approve']
    user = User.objects.create_user(email='owner@sal.test', active_business=business)
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'module': code.split('.')[0], 'name': code})
    BusinessMembership.objects.create(user=user, business=business, granted_permissions=grants, is_owner=True)
    role, _ = Role.objects.get_or_create(code='BUSINESS_OWNER', is_system=True, defaults={'name': 'BUSINESS_OWNER'})
    UserRole.objects.create(user=user, business=business, role=role)
    return user


@pytest.fixture
def sal_env(db):
    business = Business.objects.create(name='SalaryCo')
    owner = make_owner(business)
    emp = Employee.objects.create(
        business=business, first_name='Ravi', employee_code='E1',
        salary_type='HOURLY', joining_date=date(2025, 1, 1),
    )
    # Earlier rate is no longer is_current, newer rate starts May 1.
    EmployeeSalaryStructure.objects.create(
        business=business, employee=emp, base_salary=Decimal('100.00'),
        effective_from=date(2025, 4, 1), effective_to=date(2025, 4, 30), is_current=False,
    )
    EmployeeSalaryStructure.objects.create(
        business=business, employee=emp, base_salary=Decimal('150.00'),
        effective_from=date(2025, 5, 1), is_current=True,
    )
    AttendanceRecord.objects.create(
        business=business, employee=emp, date=date(2025, 4, 10), status='PRESENT', working_hours=Decimal('8.00'),
    )
    AttendanceRecord.objects.create(
        business=business, employee=emp, date=date(2025, 5, 10), status='PRESENT', working_hours=Decimal('8.00'),
    )
    client = APIClient()
    client.force_authenticate(owner)
    return client, business, owner, emp


def test_rate_change_across_months_preserves_earlier_earnings(sal_env):
    client, business, _, emp = sal_env

    april = PayrollRun.objects.create(
        business=business, name='April', period_start=date(2025, 4, 1), period_end=date(2025, 4, 30),
    )
    may = PayrollRun.objects.create(
        business=business, name='May', period_start=date(2025, 5, 1), period_end=date(2025, 5, 31),
    )
    PayrollService.calculate_payroll_run(april)
    PayrollService.calculate_payroll_run(may)
    assert april.items.get().gross_salary == Decimal('800.00')
    assert may.items.get().gross_salary == Decimal('1200.00')

    # Provisional monthly statements use each month's effective rate.
    stmts = {
        s['period']: s for s in monthly_statements(
            AttendanceRecord.objects.filter(business=business),
            business, [(emp.pk, date(2025, 4, 1)), (emp.pk, date(2025, 5, 1))],
        )
    }
    assert stmts[date(2025, 4, 1)]['gross'] == Decimal('800.00')
    assert stmts[date(2025, 5, 1)]['gross'] == Decimal('1200.00')

    # Hourly earnings endpoint uses each month's effective rate.
    res = client.get('/api/v1/payroll/payslips/hourly-earnings/', {'employee': str(emp.pk)})
    assert res.status_code == 200
    by_month = {m['month']: Decimal(str(m['gross'])) for m in res.json()['months']}
    assert by_month['April 2025'] == Decimal('800.00')
    assert by_month['May 2025'] == Decimal('1200.00')

    # Overtime approval uses the rate effective on the overtime date.
    ot_apr = OvertimeRecord.objects.create(business=business, employee=emp, date=date(2025, 4, 10), hours=Decimal('2.00'))
    ot_may = OvertimeRecord.objects.create(business=business, employee=emp, date=date(2025, 5, 10), hours=Decimal('2.00'))
    assert Decimal(str(client.patch(f'/api/v1/attendance/overtime/{ot_apr.pk}/approve/', {}, format='json').json()['data']['amount'])) == Decimal('300.00')
    assert Decimal(str(client.patch(f'/api/v1/attendance/overtime/{ot_may.pk}/approve/', {}, format='json').json()['data']['amount'])) == Decimal('450.00')


def test_overlapping_rates_use_latest_effective_on_or_before_period_end(sal_env):
    _, business, _, emp = sal_env
    # Mid-month raise effective May 15 takes effect for the May period.
    EmployeeSalaryStructure.objects.create(
        business=business, employee=emp, base_salary=Decimal('200.00'),
        effective_from=date(2025, 5, 15), is_current=False,
    )
    may = PayrollRun.objects.create(
        business=business, name='May', period_start=date(2025, 5, 1), period_end=date(2025, 5, 31),
    )
    PayrollService.calculate_payroll_run(may)
    assert may.items.get().gross_salary == Decimal('1600.00')


def test_missing_non_hourly_salary_structure_blocks_calculation_without_fallback(sal_env):
    client, business, _, emp = sal_env
    salaried = Employee.objects.create(
        business=business, first_name='NoPay', last_name='User', employee_code='E2',
        salary_type='MONTHLY', joining_date=date(2025, 1, 1),
    )
    run = PayrollRun.objects.create(
        business=business, name='May', period_start=date(2025, 5, 1), period_end=date(2025, 5, 31),
    )
    with pytest.raises(ValidationError) as exc:
        PayrollService.calculate_payroll_run(run)
    assert 'salary_structure' in exc.value.detail
    assert 'E2' in str(exc.value.detail)
    assert not run.items.exists()

    # API returns 400 naming the missing employee.
    res = client.post(f'/api/v1/payroll/runs/{run.pk}/calculate/')
    assert res.status_code == 400
    assert 'E2' in str(res.json())

    # Expired structure does not satisfy May.
    EmployeeSalaryStructure.objects.create(
        business=business, employee=salaried, base_salary=Decimal('40000.00'),
        effective_from=date(2025, 1, 1), effective_to=date(2025, 4, 30), is_current=True,
    )
    assert client.post(f'/api/v1/payroll/runs/{run.pk}/calculate/').status_code == 400

    # Invalid structure dates/amounts rejected by serializer.
    assert client.post('/api/v1/payroll/structures/', {
        'employee': str(salaried.pk), 'base_salary': '0.00', 'effective_from': '2025-05-01',
    }, format='json').status_code == 400
    assert client.post('/api/v1/payroll/structures/', {
        'employee': str(salaried.pk), 'base_salary': '40000.00',
        'effective_from': '2025-05-10', 'effective_to': '2025-05-01',
    }, format='json').status_code == 400
