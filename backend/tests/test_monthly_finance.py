from datetime import date
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.attendance.models import AttendanceRecord
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee
from apps.expenses.models import CashTransaction, Expense, ExpenseCategory
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun, SalaryPayment
from apps.payroll.services import PayrollService

LEDGER = '/api/v1/expenses/ledger/'
REPORT = '/api/v1/reports/overview/'


@pytest.fixture
def finance(db):
    biz = Business.objects.create(name='Finance test')
    owner = User.objects.create_user(email='finance@example.test', active_business=biz)
    grants = ['report.view', 'payroll.view', 'payroll.approve', 'expense.view', 'expense.create']
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'module': code.split('.')[0], 'name': code})
    membership = BusinessMembership.objects.create(user=owner, business=biz, is_owner=True, granted_permissions=grants)
    role, _ = Role.objects.get_or_create(code='BUSINESS_OWNER', is_system=True, defaults={'name': 'Owner'})
    UserRole.objects.create(business=biz, user=owner, role=role)
    emp = Employee.objects.create(business=biz, employee_code='A', first_name='Example',
                                  joining_date=date(2025, 1, 1), salary_type='HOURLY')
    EmployeeSalaryStructure.objects.create(business=biz, employee=emp, effective_from=date(2025, 1, 1),
                                           base_salary=100)
    AttendanceRecord.objects.create(business=biz, employee=emp, date=date(2025, 11, 1), working_hours=9)
    client = APIClient()
    client.force_authenticate(owner)
    return client, membership


def test_payment_lifecycle(finance):
    client, member = finance
    biz = member.business
    def summary(month='2025-11'):
        report = client.get(REPORT, {'month': month}).json()['data']['financials']
        ledger = client.get(LEDGER, {'month': month}).json()
        assert ledger['financials'] == report
        return report

    assert summary()['payroll']['provisional'] == 814
    assert summary()['monthly_expenses_total'] == 950
    assert not CashTransaction.objects.exists()
    run = PayrollRun.objects.create(business=biz, name='November', period_start=date(2025, 11, 1),
                                    period_end=date(2025, 11, 30))
    PayrollService.calculate_payroll_run(run)
    data = summary()
    assert data['payroll']['review'] == 814 and data['payroll']['provisional'] == 0
    PayrollService.approve_and_lock(run, member.user)
    data = summary()
    assert data['payroll']['issued'] == 814 and data['cash']['outflow'] == 0
    url = f'/api/v1/payroll/runs/{run.pk}/disburse/'
    assert client.post(url, {'payment_date': '2025-12-02'}).status_code == 200
    assert client.post(url, {'payment_date': '2025-12-02'}).status_code == 400
    assert SalaryPayment.objects.count() == 1
    assert summary()['monthly_expenses_total'] == 950
    assert summary()['cash']['outflow'] == 0
    dec = summary('2025-12')
    assert dec['monthly_expenses_total'] == 0 and dec['cash']['payroll_paid'] == 814
    assert dec['cash']['closing'] == -814
    assert summary('2026-01')['cash']['opening'] == -814
    line = client.get(LEDGER, {'month': '2025-12'}).json()['results'][0]
    assert line['source'] == 'Payroll' and line['narration'] == 'November'
    assert line['entry_date'] == '2025-12-02' and line['direction'] == 'CASH_OUT'
    assert Decimal(client.get('/api/v1/expenses/balance/').json()['data']['current_balance']) == -814
    SalaryPayment.objects.update(status='FAILED')
    assert summary('2025-12')['cash']['outflow'] == 0


def test_register_pagination_validation_and_permissions(finance):
    client, member = finance
    day = date(2025, 11, 2)
    biz = member.business
    for i in range(25):
        CashTransaction.objects.create(business=biz, type='CASH_OUT', amount=10, date=day, created_by=member.user)
    CashTransaction.objects.create(business=Business.objects.create(name='Other'), type='CASH_IN',
                                   amount=4000, date=day, created_by=member.user)
    category = ExpenseCategory.objects.create(business=biz, name='Office', code='O')
    for status in ('APPROVED', 'PENDING', 'REJECTED'):
        Expense.objects.create(business=biz, category=category, amount=20, date=day,
                               status=status, created_by=member.user)
    result = client.get(LEDGER, {'month': '2025-11'}).json()
    assert result['count'] == 25 and len(result['results']) == 20
    assert result['financials']['monthly_expenses_total'] == 1220
    assert result['financials']['cash']['closing'] == -250
    assert client.get(REPORT, {'month': '2025-13'}).status_code == 400
    assert client.get(LEDGER, {'month': '2025-1'}).status_code == 400
    assert client.post('/api/v1/expenses/transactions/', dict(
        type='CASH_OUT', date=day, amount=-1, description='bad')).status_code == 400
    member.granted_permissions = ['expense.view', 'report.view']
    member.save()
    data = client.get(LEDGER, {'month': '2025-11'}).json()['financials']
    assert 'payroll' not in data and data['monthly_expenses_total'] == 270
    member.granted_permissions = ['report.view']
    member.save()
    assert client.get(LEDGER).status_code == 403
    assert 'cash' not in client.get(REPORT).json()['data']['financials']


def test_payroll_summary_batches_employees(finance, django_assert_max_num_queries):
    from apps.expenses.finance import payroll_month

    _, member = finance
    business = member.business
    employees = Employee.objects.bulk_create([
        Employee(business=business, employee_code=f'T{i}', first_name='Test',
                 joining_date=date(2025, 1, 1), salary_type='HOURLY') for i in range(60)
    ])
    EmployeeSalaryStructure.objects.bulk_create([
        EmployeeSalaryStructure(business=business, employee=emp, effective_from=date(2025, 1, 1),
                                base_salary=100) for emp in employees
    ])
    AttendanceRecord.objects.bulk_create([
        AttendanceRecord(business=business, employee=emp, date=date(2025, 11, 2), working_hours=8)
        for emp in employees
    ])
    # Two run sums, one employee list and three bulk reads for wages, advances and hours.
    with django_assert_max_num_queries(6):
        data = payroll_month(business, (date(2025, 11, 1), date(2025, 11, 30)))
    assert data['entries'] == 61
    assert data['gross'] == 950 + 60 * 800
    assert data['net'] == 814 + 60 * 664


def test_branch_payroll_filters_period_and_employee_together(finance):
    from apps.branches.models import Branch
    from apps.payroll.models import PayrollItem

    client, member = finance
    business = member.business
    branch = Branch.objects.create(business=business, name='West', code='W')
    employee = Employee.objects.get(business=business)
    employee.branch = branch
    employee.save()
    other = Employee.objects.create(business=business, employee_code='B', first_name='Other',
                                    joining_date=date(2025, 1, 1))
    for month in [10, 11]:
        run = PayrollRun.objects.create(business=business, name=str(month), period_start=date(2025, month, 1),
                                        period_end=date(2025, month, 30), total_net=900)
        PayrollItem.objects.create(payroll_run=run, employee=employee, net_salary=100)
        PayrollItem.objects.create(payroll_run=run, employee=other, net_salary=800)
    url = '/api/v1/reports/payroll/'
    result = client.get(url, {'branch': branch.pk, 'month': '2025-11'})
    rows = result.json()['data']
    assert [(r['name'], r['employee_count'], r['net']) for r in rows] == [('11', 1, 100)]
    assert result['Cache-Control'] == 'private, no-store'
    assert len(client.get(url, {'branch': branch.pk}).json()['data']) == 2
    invalid = client.get(url, {'branch': branch.pk, 'month': '2025-13'})
    assert invalid.status_code == 400 and invalid.json()['success'] is False
    assert client.get(url, {'month': '2025-11'}).json()['data']['net'] == 814
    assert len(client.get(url).json()['data']) == 2
    assert client.get(REPORT, {'branch': branch.pk}).json()['data']['financials'] == {}


@pytest.mark.parametrize('params', [
    {'month': ''}, {'page_size': '2.0'}, {'page': ''},
    {'month': '2025-02-01'}, {'month': '0000-12'}, {'page_size': '101'},
    {'page': '0'}, {'page': '1.0'}, {'page_size': 'invalid'},
])
def test_ledger_invalid_query_returns_field_errors(finance, params):
    client, _ = finance
    response = client.get(LEDGER, params)
    assert response.status_code == 400
    body = response.json()
    assert body['success'] is False and body['error']['code'] == 'VALIDATION_ERROR'
    assert isinstance(body['error']['details'][next(iter(params))], list)


def test_cash_routes_share_validation_and_preserve_category(finance):
    client, member = finance
    category = ExpenseCategory.objects.create(business=member.business, name='Office', code='O')
    foreign = ExpenseCategory.objects.create(business=Business.objects.create(name='Other'), name='Office', code='O')
    base = '/api/v1/expenses/'
    tx = base + 'transactions/'
    fields = dict(amount='10.50', date='2025-11-04', description='Paper')
    for url in (base, tx):
        assert client.post(url, [], format='json').status_code == 400
        assert client.post(url, dict(fields, type='CASH_OUT', category=foreign.pk)).status_code == 400
    assert client.post(base, dict(fields, category=foreign.pk)).status_code == 400
    assert client.post(base, dict(fields, category=category.pk, amount=0)).status_code == 400
    assert not Expense.objects.exists() and not CashTransaction.objects.exists()
    legacy = client.post(base, dict(fields, type='CASH_OUT', category='O')).json()
    assert legacy['success'] and Decimal(legacy['data']['balance_after']) == Decimal('-10.50')
    row = client.post(tx, dict(fields, type='CASH_IN', category=category.pk)).json()
    assert Decimal(row['balance_after']) == 0
    updated = client.patch(tx + row['id'] + '/', {'description': 'Updated'}).json()
    assert updated['category'] == str(category.pk)
    page = client.get(LEDGER, {'month': '2025-11', 'page_size': 1, 'page': 'last'}).json()
    assert page['count'] == 2 and page['previous'] and not page['next']
    assert len(page['results']) == 1 and page['financials']['cash']['closing'] == 0


def test_nested_errors_keep_field_names_and_lists():
    from django.core.exceptions import ValidationError as DjangoError
    from rest_framework.exceptions import ValidationError
    from common.exceptions import custom_exception_handler

    details = {'items': [{'amount': ['Invalid amount']}]}
    assert custom_exception_handler(ValidationError(details), {}).data['error']['details'] == details
    error = DjangoError({'amount': ['Required']})
    assert custom_exception_handler(error, {}).data['error']['details'] == {'amount': ['Required']}


def test_monthly_openapi_contract():
    from django.urls import path
    from drf_spectacular.generators import SchemaGenerator
    from drf_spectacular.validation import validate_schema
    from apps.expenses.views import MonthlyLedgerView
    from apps.reports.views import BusinessOverviewView, PayrollReportView

    endpoints = {
        LEDGER: (MonthlyLedgerView, {'month', 'page', 'page_size'}),
        REPORT: (BusinessOverviewView, {'month', 'branch'}),
        '/api/v1/reports/payroll/': (PayrollReportView, {'month', 'branch'}),
    }
    patterns = [path(url.lstrip('/'), view.as_view()) for url, (view, _) in endpoints.items()]
    schema = SchemaGenerator(patterns=patterns).get_schema(public=True)
    validate_schema(schema)
    for url, (_, names) in endpoints.items():
        operation = schema['paths'][url]['get']
        assert {param['name'] for param in operation['parameters']} == names
        assert '400' in operation['responses']
        payload = operation['responses']['200']['content']['application/json']['schema']
        assert ('financials' if url == LEDGER else 'data') in payload['properties']
