from datetime import date
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.advances.models import Advance, Loan, Reimbursement
from apps.attendance.models import AttendanceRecord
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee
from apps.leaves.models import LeaveBalance, LeaveRequest, LeaveTransaction, LeaveType
from apps.notifications.models import Notification, NotificationPreference
from apps.notifications.services import notify_employee
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun
from apps.payroll.services import PayrollService

LEAVE = '/api/v1/leaves/'
ADV = '/api/v1/advances/'
NOTES = '/api/v1/notifications/'
DAY = date(2025, 12, 31)


def member(biz, name, role, grants, branch=None):
    user = User.objects.create_user(email=f'{name}@local.test', active_business=biz)
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'module': code.split('.')[0], 'name': code})
    BusinessMembership.objects.create(user=user, business=biz, granted_permissions=grants,
                                      is_owner=role == 'BUSINESS_OWNER')
    group, _ = Role.objects.get_or_create(code=role, is_system=True, defaults={'name': role})
    UserRole.objects.create(user=user, business=biz, role=group, branch=branch)
    return user


@pytest.fixture
def team(db):
    biz = Business.objects.create(name='Local')
    grants = ['leave.view', 'leave.apply', 'advance.view', 'advance.request']
    owner = member(biz, 'owner', 'BUSINESS_OWNER', grants + ['leave.approve', 'leave.reject', 'advance.approve'])
    staff = member(biz, 'staff', 'EMPLOYEE', grants)
    a, b = [Employee.objects.create(business=biz, first_name=code, employee_code=code, joining_date=DAY,
            branch=Branch.objects.create(business=biz, name=code, code=code), user=user)
            for code, user in [('A', staff), ('B', None)]]
    leave = LeaveType.objects.create(business=biz, name='Paid', code='PL', max_days_per_year=4)
    client = APIClient()
    client.force_authenticate(staff)
    return client, owner, a, b, leave


def application(kind='PL', **values):
    return {'leave_type': kind, 'start_date': str(DAY), 'end_date': str(DAY), 'reason': 'Family', **values}


def test_unlinked_requests_do_not_seed_data(team):
    client, owner, a, b, kind = team
    client.force_authenticate(owner)
    assert client.post(LEAVE + 'apply/', application()).status_code == 400
    assert client.post(ADV + 'request/', {'amount': 10}).status_code == 400
    assert Employee.objects.count() == 2 and LeaveType.objects.count() == 1
    assert not Advance.objects.exists() and not LeaveRequest.objects.exists()


def test_strict_type_overlap_and_annual_balances(team):
    client, owner, a, b, kind = team
    assert client.post(LEAVE, application('OTHER')).status_code == 400
    assert client.post(LEAVE, application(end_date='2025-10-01')).status_code == 400
    payload = application(str(kind.pk), end_date='2026-01-02', is_half_day='false')
    response = client.post(LEAVE + 'apply/', payload, format='json')
    assert response.status_code == 201, response.data
    pk = response.json()['data']['id']
    assert client.post(LEAVE + 'requests/', application()).status_code == 400
    client.force_authenticate(owner)
    assert client.post(f'{LEAVE}{pk}/approve/').status_code == 200
    assert client.post(f'{LEAVE}{pk}/approve/').status_code == 400
    assert list(LeaveBalance.objects.order_by('year').values_list('allocated', 'used')) == [(4, 1), (4, 2)]
    assert LeaveTransaction.objects.count() == 2 and AttendanceRecord.objects.count() == 3
    assert client.delete(f'{LEAVE}requests/{pk}/').status_code in (403, 405)
    assert LeaveRequest.objects.get(pk=pk).status == 'APPROVED'
    assert client.get(LEAVE).json()['summary']['approved'] == 1


@pytest.mark.parametrize('conflict', ['locked', 'worked', 'insufficient'])
def test_leave_conflict_rolls_back(team, conflict):
    client, owner, a, b, kind = team
    pk = client.post(LEAVE, application()).json()['data']['id']
    if conflict == 'insufficient':
        LeaveBalance.objects.create(employee=a, leave_type=kind, year=2025, allocated=0)
    else:
        AttendanceRecord.objects.create(business=a.business, employee=a, date=DAY, status='PRESENT',
                                         working_hours=5 if conflict == 'worked' else 0, is_locked=conflict == 'locked')
    client.force_authenticate(owner)
    result = client.post(f'{LEAVE}{pk}/approve/')
    assert result.status_code == 400
    assert LeaveRequest.objects.get().status == 'PENDING'
    assert not LeaveTransaction.objects.exists() and not LeaveBalance.objects.filter(used__gt=0).exists()
    assert not AttendanceRecord.objects.exclude(status='PRESENT').exists()


def test_half_day_does_not_erase_hours(team):
    client, owner, a, b, kind = team
    record = AttendanceRecord.objects.create(business=a.business, employee=a, date=DAY, status='HALF_DAY', working_hours=4)
    pk = client.post(LEAVE, application(is_half_day=True), format='json').json()['data']['id']
    client.force_authenticate(owner)
    assert client.post(f'{LEAVE}{pk}/approve/').status_code == 200
    record.refresh_from_db()
    assert record.status == 'HALF_DAY' and record.working_hours == 4
    assert LeaveBalance.objects.get().used == Decimal('0.5')


def test_scope_and_decision_guards(team):
    client, owner, a, b, kind = team
    for employee in (a, b):
        LeaveBalance.objects.create(employee=employee, leave_type=kind, year=2025, allocated=5)
        LeaveTransaction.objects.create(employee=employee, leave_type=kind, days=1, balance_after=4, transaction_type='USED')
        Loan.objects.create(business=a.business, employee=employee, amount=10, emi_amount=5, tenure_months=2)
        Reimbursement.objects.create(business=a.business, employee=employee, amount=10)
    for path in [LEAVE + 'balances/', LEAVE + 'transactions/', ADV + 'loans/', ADV + 'reimbursements/']:
        data = client.get(path).json()
        assert [r['employee'] for r in data['results']] == [str(a.pk)]
    loan = dict(employee=str(a.pk), amount=30, emi_amount=10, tenure_months=3, reason='Family')
    for change in [dict(employee=str(b.pk)), dict(amount=-1), dict(tenure_months=0), dict(status='ACTIVE')]:
        assert client.post(ADV + 'loans/', {**loan, **change}).status_code == 400
    response = client.post(ADV + 'loans/', loan)
    assert response.status_code == 201
    url = ADV + 'loans/' + response.json()['id'] + '/'
    client.force_authenticate(owner)
    assert client.post(url + 'approve/').status_code == 200
    assert client.post(url + 'approve/').status_code == 400
    assert client.patch(url, {'status': 'CLOSED'}).status_code in (400, 405)


def test_advance_validation_and_summary(team):
    client, owner, a, b, kind = team
    for payload in [[], {'amount': 'NaN'}, {'amount': 'invalid'}, {'amount': '1.234'},
                    {'amount': 10, 'repayment_months': 0}, {'amount': 10, 'repayment_months': 'x'},
                    {'amount': 10, 'employee': str(b.pk)}]:
        assert client.post(ADV + 'request/', payload, format='json').status_code == 400
    assert not Advance.objects.exists()
    response = client.post(ADV + 'request/', {'amount': 100, 'repayment_months': 3})
    assert response.status_code == 201
    adv = Advance.objects.get()
    assert adv.status == 'PENDING' and adv.monthly_deduction == Decimal('33.34')
    client.force_authenticate(owner)
    assert client.post(f'{ADV}{adv.pk}/approve/').status_code == 200
    assert client.patch(f'{ADV}{adv.pk}/', {'remaining_balance': 0}).status_code in (400, 405)
    assert not PayrollService.advance_deductions(a.business, [a.pk])
    assert client.post(f'{ADV}{adv.pk}/disburse/').status_code == 200
    totals = client.get(ADV).json()['summary']
    assert Decimal(str(totals['outstanding'])) == 100


def test_recover_each_disbursed_installment_only_once_per_approval(team):
    client, owner, a, b, kind = team
    EmployeeSalaryStructure.objects.create(business=a.business, employee=a, effective_from=DAY, base_salary=1000)
    EmployeeSalaryStructure.objects.create(business=b.business, employee=b, effective_from=DAY, base_salary=30000)
    for monthly in [10, 20]:
        Advance.objects.create(business=a.business, employee=a, amount=100, monthly_deduction=monthly, status='DISBURSED')
    run = PayrollRun.objects.create(business=a.business, period_start=DAY, period_end=DAY, name='December')
    PayrollService.calculate_payroll_run(run)
    PayrollService.approve_and_lock(run, owner)
    assert list(Advance.objects.order_by('monthly_deduction').values_list('remaining_balance', flat=True)) == [90, 80]


def test_notification_inbox_and_preferences(team):
    client, owner, a, b, kind = team
    user = a.user
    outside = Business.objects.create(name='Other')
    other = NotificationPreference.objects.create(user=user, business=outside, event_type='LEAVE')
    assert client.get(NOTES + 'preferences/').json()['count'] == 0
    assert client.patch(f'{NOTES}preferences/{other.pk}/', {'is_enabled': False}, format='json').status_code == 404
    pref = client.post(NOTES + 'preferences/', {'event_type': 'LEAVE', 'is_enabled': False}, format='json')
    assert pref.status_code == 201 and pref.json()['business'] == str(a.business_id)
    notify_employee(a, 'Leave', 'Details', notif_type='LEAVE')
    assert not Notification.objects.exists()
    for n in range(3):
        Notification.objects.create(user=user, business=a.business, title=str(n))
    hidden = Notification.objects.create(user=user, business=outside, title='Other')
    result = client.get(NOTES, {'page_size': 1})
    assert result.json()['unread_count'] == 3 and result['Cache-Control'] == 'private, no-store'
    first = result.json()['results'][0]
    url = NOTES + first['id'] + '/read/'
    assert client.post(url).json()['data']['read_at'] == client.post(url).json()['data']['read_at']
    assert client.get(NOTES, {'is_read': 'false'}).json()['count'] == 2
    assert client.post(NOTES + 'mark-all-read/').json()['data']['marked_read_count'] == 2
    hidden.refresh_from_db()
    assert not hidden.is_read


def test_manager_alerts_respect_membership_and_branch(team):
    client, owner, a, b, kind = team
    grants = ['leave.approve', 'leave.view']
    manager = member(a.business, 'local', 'BRANCH_MANAGER', grants, a.branch)
    member(a.business, 'elsewhere', 'BRANCH_MANAGER', grants, b.branch)
    User.objects.create_user(email='outside@local.test', is_superuser=True)
    assert client.post(LEAVE, application()).status_code == 201
    assert set(Notification.objects.values_list('user_id', flat=True)) == {owner.pk, manager.pk, a.user_id}


@pytest.mark.parametrize('url', [LEAVE, LEAVE + 'balances/', ADV, ADV + 'loans/', NOTES, NOTES + 'preferences/'])
def test_pagination_is_validated(team, url):
    result = team[0].get(url, {'page_size': 101})
    assert result.status_code == 400
    assert 'page_size' in result.json()['error']['details']


def test_step3_schema_exposes_staff_filters_and_page_totals():
    from django.urls import path, resolve
    from drf_spectacular.generators import SchemaGenerator
    from drf_spectacular.validation import validate_schema

    endpoints = {
        LEAVE: {'summary', 'balances'}, LEAVE + 'balances/': set(), LEAVE + 'transactions/': set(),
        ADV: {'summary'}, ADV + 'loans/': set(), ADV + 'reimbursements/': set(),
        NOTES: {'unread_count'}, NOTES + 'preferences/': set(),
    }
    patterns = [path(url.lstrip('/'), resolve(url).func) for url in endpoints]
    schema = SchemaGenerator(patterns=patterns).get_schema(public=True)
    validate_schema(schema)
    for url, extra in endpoints.items():
        operation = schema['paths'][url]['get']
        parameters = {param['name'] for param in operation['parameters']}
        assert {'page', 'page_size'} <= parameters
        if not url.startswith(NOTES):
            assert {'employee', 'branch', 'own'} <= parameters
        payload = operation['responses']['200']['content']['application/json']['schema']
        if '$ref' in payload:
            payload = schema['components']['schemas'][payload['$ref'].split('/')[-1]]
        assert {'count', 'results'} | extra <= payload['properties'].keys()


def test_summary_includes_every_page_but_excludes_other_employees(team):
    client, _, a, b, kind = team
    for employee in [a, a, b]:
        Advance.objects.create(employee=employee, business=a.business, amount=100, status='DISBURSED')
        LeaveRequest.objects.create(employee=employee, business=a.business, leave_type=kind, start_date=DAY,
                                    end_date=DAY, days=1)
    page = client.get(ADV, {'page_size': 1}).json()
    assert page['count'] == 2 and len(page['results']) == 1
    assert page['summary'] == {'active': 2, 'pending': 0, 'outstanding': 200}
    assert client.get(LEAVE, {'page_size': 1}).json()['summary']['pending'] == 2


def test_no_notification_side_effect_for_unlinked_email(team):
    _, _, a, b, _ = team
    b.email = a.user.email
    b.save()
    notify_employee(b, 'Private payroll', 'Details', notif_type='PAYROLL')
    b.refresh_from_db()
    assert b.user_id is None and not Notification.objects.exists()


def test_insufficient_second_year_rolls_back_both_years(team):
    client, owner, a, _, kind = team
    pk = client.post(LEAVE, application(end_date='2026-01-01')).json()['data']['id']
    LeaveBalance.objects.create(employee=a, leave_type=kind, year=2026, allocated=0)
    client.force_authenticate(owner)
    assert client.post(f'{LEAVE}{pk}/approve/').status_code == 400
    assert not LeaveBalance.objects.filter(year=2025).exists()
    assert not AttendanceRecord.objects.exists() and not LeaveTransaction.objects.exists()
    assert LeaveRequest.objects.get().status == 'PENDING'


@pytest.mark.parametrize('paid', [True, False])
def test_half_leave_is_not_a_full_absence_or_a_shortfall(team, paid):
    client, owner, a, b, kind = team
    kind.is_paid = paid
    kind.save()
    EmployeeSalaryStructure.objects.create(business=a.business, employee=a, effective_from=DAY, base_salary=1000)
    EmployeeSalaryStructure.objects.create(business=b.business, employee=b, effective_from=DAY, base_salary=30000)
    AttendanceRecord.objects.create(employee=a, business=a.business, date=DAY, working_hours=4, status='PRESENT')
    pk = client.post(LEAVE, application(is_half_day=True), format='json').json()['data']['id']
    client.force_authenticate(owner)
    assert client.post(f'{LEAVE}{pk}/approve/').status_code == 200
    run = PayrollRun.objects.create(business=a.business, period_start=DAY, period_end=DAY, name='Test')
    PayrollService.calculate_payroll_run(run)
    item = run.items.get(employee=a)
    assert item.leave_days == Decimal('0.5') and item.present_days == Decimal('0.5')
    assert item.net_salary == (830 if paid else 330)


def test_advance_cannot_exceed_pay_or_repeat_in_same_month(team):
    _, owner, a, b, kind = team
    EmployeeSalaryStructure.objects.create(business=a.business, employee=a, effective_from=DAY, base_salary=100)
    EmployeeSalaryStructure.objects.create(business=b.business, employee=b, effective_from=DAY, base_salary=30000)
    advance = Advance.objects.create(employee=a, business=a.business, amount=200, monthly_deduction=100,
                                     status='DISBURSED')
    for expected in [83, 0]:
        run = PayrollRun.objects.create(business=a.business, period_start=DAY, period_end=DAY, name='Limit')
        PayrollService.calculate_payroll_run(run)
        assert run.items.get(employee=a).advance_deduction == expected
        PayrollService.approve_and_lock(run, owner)
    advance.refresh_from_db()
    assert advance.remaining_balance == 117


def test_manual_hourly_half_day_matches_estimates_and_payroll(team):
    from apps.payroll.statements import monthly_statements

    client, owner, a, b, _ = team
    a.salary_type = 'HOURLY'
    a.save()
    EmployeeSalaryStructure.objects.create(business=a.business, employee=a, effective_from=DAY, base_salary=100)
    EmployeeSalaryStructure.objects.create(business=b.business, employee=b, effective_from=DAY, base_salary=30000)
    AttendanceRecord.objects.create(employee=a, business=a.business, date=DAY, status='PRESENT', source='MANUAL')
    pk = client.post(LEAVE, application(is_half_day=True), format='json').json()['data']['id']
    client.force_authenticate(owner)
    assert client.post(f'{LEAVE}{pk}/approve/').status_code == 200
    preview = monthly_statements(a.attendance_records.all(), a.business, [(a.pk, DAY.replace(day=1))])[0]
    assert preview['hours'] == 4 and preview['assumed'] == 1
    run = PayrollRun.objects.create(business=a.business, period_start=DAY, period_end=DAY, name='Hourly')
    PayrollService.calculate_payroll_run(run)
    assert run.items.get(employee=a).gross_salary == preview['gross'] == 400
