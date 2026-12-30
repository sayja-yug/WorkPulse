from datetime import date
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.attendance.models import AttendanceRecord
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun, Payslip
from apps.payroll.services import PayrollService
from apps.payroll.statements import monthly_statements

POLICY_URL = '/api/v1/payroll/runs/policy/'
REPORT_URL = '/api/v1/reports/payroll/'


def make_owner(business):
    grants = ['payroll.view', 'payroll.calculate', 'payroll.approve', 'report.view']
    user = User.objects.create_user(email='owner@ded.test', active_business=business)
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'module': code.split('.')[0], 'name': code})
    BusinessMembership.objects.create(user=user, business=business, granted_permissions=grants, is_owner=True)
    role, _ = Role.objects.get_or_create(code='BUSINESS_OWNER', is_system=True, defaults={'name': 'BUSINESS_OWNER'})
    UserRole.objects.create(user=user, business=business, role=role)
    return user


def test_round_half_up_commercial_rounding():
    # Banker's rounding (ROUND_HALF_EVEN) would give 1.00 and 2.34.
    assert PayrollService.round_money('1.005') == Decimal('1.01')
    assert PayrollService.round_money('2.345') == Decimal('2.35')
    assert PayrollService.round_money('100.004') == Decimal('100.00')


@pytest.mark.django_db
def test_hourly_and_fixed_match_across_previews_items_payslips_and_reports():
    biz = Business.objects.create(name='DeductCo', timezone='Asia/Kolkata')
    owner = make_owner(biz)
    client = APIClient()
    client.force_authenticate(owner)

    hourly = Employee.objects.create(
        business=biz, first_name='Hema', employee_code='H1',
        salary_type='HOURLY', joining_date=date(2025, 1, 1),
    )
    fixed = Employee.objects.create(
        business=biz, first_name='Farid', employee_code='F1',
        salary_type='MONTHLY', joining_date=date(2025, 1, 1),
    )
    # 10.05 * 10 = 100.50; PF 12% of 100.50 = 12.06, Tax 5% of 100.50 = 5.025 -> ROUND_HALF_UP = 5.03.
    EmployeeSalaryStructure.objects.create(
        business=biz, employee=hourly, base_salary=Decimal('10.05'), effective_from=date(2025, 1, 1),
    )
    AttendanceRecord.objects.create(
        business=biz, employee=hourly, date=date(2025, 5, 5), status='PRESENT', working_hours=Decimal('8.00'),
    )
    AttendanceRecord.objects.create(
        business=biz, employee=hourly, date=date(2025, 5, 6), status='PRESENT', working_hours=Decimal('2.00'),
    )
    # Fixed 1000.05 -> PF 12% = 120.006 -> 120.01; Tax 5% = 50.0025 -> 50.00; Net = 830.04.
    EmployeeSalaryStructure.objects.create(
        business=biz, employee=fixed, base_salary=Decimal('1000.05'), effective_from=date(2025, 1, 1),
    )

    # Preview matches ROUND_HALF_UP before any run is approved.
    preview = monthly_statements(
        AttendanceRecord.objects.filter(business=biz, employee=hourly),
        biz, [(hourly.pk, date(2025, 5, 1))],
    )[0]
    assert preview['gross'] == Decimal('100.50')
    assert preview['pf'] == Decimal('12.06')
    assert preview['tax'] == Decimal('5.03')
    assert preview['net'] == Decimal('83.41')

    may = PayrollRun.objects.create(
        business=biz, name='May 2025', period_start=date(2025, 5, 1), period_end=date(2025, 5, 31),
    )
    PayrollService.calculate_payroll_run(may)
    h_item = may.items.get(employee=hourly)
    f_item = may.items.get(employee=fixed)
    assert h_item.gross_salary == Decimal('100.50')
    assert h_item.total_deductions == Decimal('17.09')
    assert h_item.net_salary == Decimal('83.41')
    assert f_item.gross_salary == Decimal('1000.05')
    assert f_item.total_deductions == Decimal('170.01')
    assert f_item.net_salary == Decimal('830.04')

    PayrollService.approve_and_lock(may, owner)
    may_report = client.get(REPORT_URL, {'month': '2025-05'}).json()['data']
    assert Decimal(str(may_report['gross'])) == Decimal('1100.55')
    assert Decimal(str(may_report['net'])) == Decimal('913.45')

    may_hourly_slip = Payslip.objects.get(employee=hourly, payroll_item=h_item)
    assert may_hourly_slip.payroll_item.net_salary == Decimal('83.41')

    # Update policy starting June 1 (PF 10%, Tax 4%) -> does NOT alter May issued slip or May draft.
    res = client.post(POLICY_URL, {
        'pf_rate': 0.10, 'tax_rate': 0.04, 'rounding_mode': 'ROUND_HALF_UP', 'effective_from': '2025-06-01',
    }, format='json')
    assert res.status_code == 200
    biz.refresh_from_db()
    may_hourly_slip.refresh_from_db()
    assert may_hourly_slip.payroll_item.net_salary == Decimal('83.41')
    assert Decimal(str(PayrollService.get_company_policy(biz, as_of=date(2025, 5, 31))['pf_rate'])) == Decimal('0.12')
    assert Decimal(str(PayrollService.get_company_policy(biz, as_of=date(2025, 6, 30))['pf_rate'])) == Decimal('0.10')

    # June calculation uses the new June policy (PF 10% = 100.01, Tax 4% = 40.00 -> Net = 860.04 for fixed).
    june = PayrollRun.objects.create(
        business=biz, name='June 2025', period_start=date(2025, 6, 1), period_end=date(2025, 6, 30),
    )
    PayrollService.calculate_payroll_run(june)
    j_fixed = june.items.get(employee=fixed)
    assert j_fixed.total_deductions == Decimal('140.01')
    assert j_fixed.net_salary == Decimal('860.04')
    pf_comp = j_fixed.components.get(component_name__startswith='Provident Fund')
    assert pf_comp.component_name == 'Provident Fund (PF - 10%)'
    assert pf_comp.calculation_details == {'rate': 0.1, 'rounding': 'ROUND_HALF_UP'}


@pytest.mark.django_db
def test_policy_validation_rejects_bad_rates_and_rounding():
    biz = Business.objects.create(name='PolicyCo')
    owner = make_owner(biz)
    client = APIClient()
    client.force_authenticate(owner)

    assert client.post(POLICY_URL, {'pf_rate': 1.5}, format='json').status_code == 400
    assert client.post(POLICY_URL, {'tax_rate': -0.1}, format='json').status_code == 400
    assert client.post(POLICY_URL, {'rounding_mode': 'ROUND_FLOOR'}, format='json').status_code == 400
    # Zero rates are permitted (e.g. exempt company).
    assert client.post(POLICY_URL, {'pf_rate': 0, 'tax_rate': 0}, format='json').status_code == 200
