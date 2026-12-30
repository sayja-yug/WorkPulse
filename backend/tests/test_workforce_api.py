from datetime import date, datetime, timezone
from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.attendance.models import AttendanceRecord
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun, PayrollItem, Payslip, SalaryPayment


EMPLOYEES = '/api/v1/employees/'
ATTENDANCE = '/api/v1/attendance/'
RUNS = '/api/v1/payroll/runs/'
SLIPS = '/api/v1/payroll/payslips/'


@pytest.fixture
def workspace(db):
    business = Business.objects.create(name='Workspace', timezone='Asia/Kolkata')
    user = User.objects.create_user(email='owner@workspace.test', is_superuser=True, active_business=business)
    client = APIClient()
    client.force_authenticate(user)
    staff = []
    for code in ['A', 'B']:
        branch = Branch.objects.create(business=business, name=code, code=code)
        employee = Employee.objects.create(business=business, branch=branch, first_name=code, employee_code=code,
                                           joining_date=date(2024, 1, 1), salary_type='HOURLY')
        EmployeeSalaryStructure.objects.create(employee=employee, business=business, effective_from=date(2024, 1, 1),
                                               base_salary=100)
        staff.append(employee)
    return client, business, *staff


def record(employee, day, **fields):
    return AttendanceRecord.objects.create(business=employee.business, employee=employee, date=day, **fields)


@pytest.mark.parametrize('path,key,value', [
    (EMPLOYEES, 'status', 'invalid'), (EMPLOYEES, 'page_size', '101'),
    (ATTENDANCE, 'own', 'invalid'), (ATTENDANCE + 'register/', 'field', 'typo'),
    (ATTENDANCE + 'register/', 'active', 'maybe'),
    (ATTENDANCE + 'register/', 'page', '0'), (ATTENDANCE + 'daily/', 'date', '2025-02-30'),
    (RUNS, 'month', '2025-1'), (SLIPS, 'page_size', '0'), (SLIPS + 'provisional/', 'employee', 'invalid'),
    (SLIPS + 'hourly-earnings/', 'employee', 'invalid'),
])
def test_invalid_filters_return_named_errors(workspace, path, key, value):
    client, *_ = workspace
    response = client.get(path, {key: value})
    assert response.status_code == 400
    error = response.json()['error']
    assert error['code'] == 'VALIDATION_ERROR' and key in error['details']


def test_employee_days_and_activity_use_local_midnight(workspace):
    client, _, a, b = workspace
    now = datetime(2025, 3, 1, 20, tzinfo=timezone.utc)  # March 2 in Kolkata
    record(a, date(2025, 3, 2), check_in=now)
    record(b, date(2025, 2, 27), check_in=datetime(2025, 2, 27, 8, tzinfo=timezone.utc))
    with patch('django.utils.timezone.now', return_value=now):
        rows = {row['employee_code']: row for row in client.get(EMPLOYEES).json()['results']}
        assert rows['A']['is_punched_in']
        assert rows['B']['unpunched_days'] == 3 and rows['B']['duty_status'] == 'INACTIVE'
        filtered = client.get(EMPLOYEES, {'status': 'inactive_3_days'}).json()
        assert [r['employee_code'] for r in filtered['results']] == ['B']


def test_daily_counts_are_scoped_and_batched(workspace, django_assert_num_queries):
    from apps.attendance.services import AttendanceService

    client, business, a, b = workspace
    day = date(2025, 3, 2)
    record(a, day, status='HALF_DAY')
    record(b, day, status='PAID_LEAVE')
    with django_assert_num_queries(1):
        result = AttendanceService.get_daily_summary(business, day)
    assert result['leave'] == result['half_day'] == 1 and result['total_marked'] == 2
    data = client.get(ATTENDANCE + 'daily/', {'branch': a.branch_id, 'date': day}).json()['data']
    assert data == dict(date=str(day), half_day=1, total_marked=1, leave=0, absent=0, present=0)


def test_locked_day_and_malformed_manual_requests(workspace):
    client, _, a, _ = workspace
    day = date(2025, 1, 2)
    row = record(a, day, working_hours=8, is_locked=True)
    url = ATTENDANCE + 'mark-manual/'
    assert client.post(url, [], format='json').status_code == 400
    assert client.post(url, dict(employee_id=a.pk, date=day, status='ABSENT')).status_code == 400
    detail = ATTENDANCE + str(row.pk) + '/'
    assert client.patch(detail, {'working_hours': 2}).status_code == 400
    assert client.delete(detail).status_code == 400
    row.refresh_from_db()
    assert row.working_hours == 8 and row.status == 'PRESENT'


def test_statement_scope_and_periods(workspace):
    client, biz, a, b = workspace
    for employee in [a, b]:
        for month in [1, 2, 3]:
            record(employee, date(2025, month, 1), working_hours=5)
    provisional = SLIPS + 'provisional/'
    rows = client.get(provisional, {'employee': a.pk, 'month': '2025-02'}).json()['results']
    assert [(row['employee'], row['period']) for row in rows] == [(str(a.pk), '2025-02-01')]
    for month in [1, 2]:
        run = PayrollRun.objects.create(business=biz, name=str(month), period_start=date(2025, month, 1),
                                        period_end=date(2025, month, 28), status='APPROVED')
        for employee in [a, b]:
            item = PayrollItem.objects.create(payroll_run=run, employee=employee, net_salary=400)
            Payslip.objects.create(payroll_item=item, business=biz, employee=employee,
                                   payslip_number=str(item.pk), period_display=str(month))
    assert client.get(RUNS, {'month': '2025-02'}).json()['count'] == 1
    assert client.get(SLIPS, {'own': 'true'}).json()['count'] == 0
    manager = User.objects.create_user(email='manager@workspace.test', active_business=biz)
    Permission.objects.get_or_create(code='payroll.view', defaults={'module': 'payroll', 'name': 'View payroll'})
    BusinessMembership.objects.create(user=manager, business=biz, granted_permissions=['payroll.view'])
    role, _ = Role.objects.get_or_create(code='BRANCH_MANAGER', is_system=True, defaults={'name': 'Branch'})
    UserRole.objects.create(user=manager, role=role, business=biz, branch=a.branch)
    client.force_authenticate(manager)
    for path, month in [(SLIPS, '2025-01'), (provisional, '2025-03')]:
        res = client.get(path, {'month': month})
        assert res['Cache-Control'] == 'private, no-store'
        assert [row['employee'] for row in res.json()['results']] == [str(a.pk)]
        assert client.get(path, {'employee': b.pk}).json()['count'] == 0
    assert client.get(SLIPS + 'hourly-earnings/', {'employee': b.pk}).status_code == 404
    assert client.get(RUNS).status_code == 403


def test_payroll_input_and_transition_guards(workspace):
    client, biz, a, _ = workspace
    draft = dict(name='April', period_start='2025-04-01', period_end='2025-04-30')
    for invalid in [dict(period_end='2025-03-31'), dict(status='APPROVED'), dict(total_net=500)]:
        assert client.post(RUNS, {**draft, **invalid}).status_code == 400
    assert not PayrollRun.objects.exists()
    row = client.post(RUNS, dict(draft, status='DRAFT')).json()
    run = PayrollRun.objects.get(pk=row['id'])
    run.status = 'APPROVED'
    run.save()
    PayrollItem.objects.create(payroll_run=run, employee=a, net_salary=500)
    detail = RUNS + row['id'] + '/'
    assert client.patch(detail, {'name': 'Changed'}).status_code == 400
    assert client.delete(detail).status_code == 400
    for invalid in [dict(payment_date='bad'), dict(payment_mode='invalid')]:
        assert client.post(detail + 'disburse/', invalid).status_code == 400
    assert not SalaryPayment.objects.exists()
    run.refresh_from_db()
    assert run.status == 'APPROVED'


def test_policy_parses_booleans_and_rejects_invalid_hours(workspace):
    client, business, *_ = workspace
    url = RUNS + 'policy/'
    assert client.post(url, {'standard_daily_hours': -1}).status_code == 400
    assert client.post(url, {'overtime_multiplier': 'NaN'}).status_code == 400
    response = client.post(url, {'enable_overtime': 'false'}, format='json')
    assert response.json()['data']['enable_overtime'] is False
    business.refresh_from_db()
    assert business.settings['payroll_policy']['standard_daily_hours'] == 8


def test_workforce_openapi_contract():
    from django.urls import path, resolve
    from drf_spectacular.generators import SchemaGenerator
    from drf_spectacular.validation import validate_schema

    endpoints = {
        EMPLOYEES: {'page', 'page_size', 'status', 'branch'},
        ATTENDANCE: {'own', 'date', 'page_size'},
        ATTENDANCE + 'history/': {'branch', 'page', 'page_size', 'employee', 'own'},
        ATTENDANCE + 'register/': {'active', 'field', 'search', 'date', 'branch', 'page'},
        ATTENDANCE + 'daily/': {'date', 'branch', 'own'},
        RUNS: {'month', 'page_size'},
        SLIPS: {'month', 'own', 'employee', 'branch'},
        SLIPS + 'provisional/': {'month', 'own', 'employee', 'page'},
        SLIPS + 'hourly-earnings/': {'month', 'employee'},
    }
    patterns = [path(url.lstrip('/'), resolve(url).func) for url in endpoints]
    schema = SchemaGenerator(patterns=patterns).get_schema(public=True)
    validate_schema(schema)
    for url, names in endpoints.items():
        operation = schema['paths'][url]['get']
        assert names <= {item['name'] for item in operation['parameters']}
        payload = operation['responses']['200']['content']['application/json']['schema']
        if '$ref' in payload:
            payload = schema['components']['schemas'][payload['$ref'].split('/')[-1]]
        if url.endswith('daily/'):
            assert 'total_marked' in payload['properties']['data']['properties']
        elif url.endswith('hourly-earnings/'):
            assert 'months' in payload['properties']
        else:
            assert 'results' in payload['properties']


def test_payment_and_structure_foreign_keys_are_scoped(workspace):
    client, biz, a, b = workspace
    foreign = Business.objects.create(name='Elsewhere')
    outsider = Employee.objects.create(business=foreign, employee_code='X', first_name='X', joining_date=date(2025, 1, 1))
    structures = '/api/v1/payroll/structures/'
    assert client.post(structures, {'employee': outsider.pk, 'effective_from': '2025-01-01',
                                    'base_salary': 10}).status_code == 400
    assert not EmployeeSalaryStructure.objects.filter(employee=outsider).exists()
    run = PayrollRun.objects.create(business=biz, name='January', status='APPROVED',
                                    period_start=date(2025, 1, 1), period_end=date(2025, 1, 31))
    item = PayrollItem.objects.create(employee=a, payroll_run=run, net_salary=400)
    payments = '/api/v1/payroll/payments/'
    # Direct payment writes are disabled; all settlements go through run disbursement (task 2.20).
    for employee in [outsider, b]:
        response = client.post(payments, {'payroll_item': item.pk, 'employee': employee.pk,
                                          'amount': 400, 'payment_date': '2025-02-02'})
        assert response.status_code == 405
    SalaryPayment.objects.create(employee=a, payroll_item=item, amount=400, payment_date=date(2025, 2, 1),
                                 status='FAILED')
    assert client.post(f'{RUNS}{run.pk}/disburse/').status_code == 400
    run.refresh_from_db()
    assert run.status == 'APPROVED' and not run.pay_date
    assert SalaryPayment.objects.count() == 1


def test_disbursement_batches_payment_rows_and_rolls_back(workspace, django_assert_max_num_queries):
    from apps.payroll.services import PayrollService

    _, biz, a, b = workspace
    user = User.objects.get(active_business=biz)
    run = PayrollRun.objects.create(business=biz, name='March', status='APPROVED',
                                    period_start=date(2025, 3, 1), period_end=date(2025, 3, 31))
    employees = [a, b] + Employee.objects.bulk_create([
        Employee(business=biz, employee_code=f'D{n}', first_name='Example', joining_date=date(2024, 1, 1))
        for n in range(28)
    ])
    PayrollItem.objects.bulk_create([
        PayrollItem(employee=employee, payroll_run=run, net_salary=100) for employee in employees
    ])
    with patch('apps.payroll.services.notify_employees_bulk', side_effect=RuntimeError('roll back')):
        with pytest.raises(RuntimeError, match='roll back'):
            PayrollService.disburse(run, user, 'BANK_TRANSFER')
    run.refresh_from_db()
    assert not SalaryPayment.objects.exists() and run.status == 'APPROVED'
    with patch('apps.payroll.services.notify_employees_bulk') as notify, django_assert_max_num_queries(8):
        assert PayrollService.disburse(run, user, 'BANK_TRANSFER') == 30
    assert notify.call_count == 1
    assert len(notify.call_args.args[0]) == 30
    assert SalaryPayment.objects.filter(status='COMPLETED').count() == 30


HISTORY = ATTENDANCE + 'history/'
REGISTER = ATTENDANCE + 'register/'


def test_recorded_hours_are_independent_of_page_and_device_date(workspace):
    from datetime import timedelta

    client, _, a, b = workspace
    now = datetime(2025, 3, 30, 20, tzinfo=timezone.utc)  # Monday, March 31 in Kolkata
    today = date(2025, 3, 31)
    for offset in range(31):
        record(a, today - timedelta(days=offset), working_hours='7.25')
    record(a, date(2025, 4, 1), working_hours=9)
    record(b, today, working_hours=9)
    with patch('django.utils.timezone.now', return_value=now):
        pages = [client.get(HISTORY, {'employee': a.pk, 'page': page}).json() for page in (1, 2)]
    first, second = pages
    assert first['count'] == 32 and len(second['results']) == 12
    assert first['today'] == '2025-03-31' and first['timezone'] == 'Asia/Kolkata'
    assert first['summary'] == second['summary'] == {
        'today': 7.25, 'weekly': 7.25, 'monthly': 224.75,
        'week_start': '2025-03-31', 'month_start': '2025-03-01',
    }
    assert first['current'] == second['current']
    assert first['current']['date'] == '2025-03-31'


def test_history_cross_month_overnight_and_limited_fields(workspace):
    from datetime import timedelta
    from apps.attendance.models import AttendancePunch

    client, _, a, _ = workspace
    now = datetime(2025, 4, 1, 1, tzinfo=timezone.utc)
    monday = date(2025, 3, 31)
    row = record(a, monday, check_in=now - timedelta(hours=8))
    AttendancePunch.objects.create(attendance=row, punch_type='CHECK_IN', timestamp=row.check_in,
                                   latitude=10, longitude=12, device_info={'model': 'private'})
    with patch('django.utils.timezone.now', return_value=now):
        data = client.get(HISTORY, {'employee': a.pk}).json()
        assert set(data['results'][0]['punches'][0]) == {'punch_type', 'timestamp'}
        assert data['summary']['weekly'] == 0
        current = data['current']
        assert current['can_mark'] and current['in'] and not current['out']
        headers = {'HTTP_X_ATTENDANCE_DAY': data['today'], 'HTTP_X_ATTENDANCE_VERSION': current['version']}
        payload = {'employee_id': str(a.pk), 'action': 'OUT'}
        url = ATTENDANCE + 'punch-employee/'
        assert client.post(url, payload, **headers).status_code == 200
        assert client.post(url, payload, **headers).status_code == 409
        updated = client.get(HISTORY, {'employee': a.pk}).json()
        assert updated['summary']['weekly'] == 8 and updated['summary']['monthly'] == 0
        assert updated['current']['version'] == 'empty'
        assert not AttendanceRecord.objects.filter(employee=a, date=now.date()).exists()


def test_history_uses_completed_punches_and_explicit_recorded_hours(workspace):
    from datetime import timedelta

    client, _, a, _ = workspace
    now = datetime(2025, 4, 4, 10, tzinfo=timezone.utc)
    record(a, date(2025, 4, 1), status='PAID_LEAVE', working_hours=8)
    record(a, date(2025, 4, 2), status='HALF_DAY', working_hours='3.25')
    record(a, date(2025, 4, 3), status='ON_DUTY', source='MANUAL')
    record(a, now.date(), check_in=now - timedelta(minutes=135), check_out=now)
    with patch('django.utils.timezone.now', return_value=now):
        data = client.get(HISTORY, {'employee': a.pk}).json()
    assert data['summary']['today'] == data['results'][0]['working_hours'] == 2.25
    assert data['summary']['weekly'] == data['summary']['monthly'] == 5.5
    assert not data['current']['can_mark']


def test_register_active_filter_and_paging_without_extra_queries(workspace):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    client, business, a, b = workspace
    b.status = 'INACTIVE'
    b.save()
    for index in range(25):
        Employee.objects.create(business=business, employee_code=f'R{index}', first_name='Roster',
                                branch=a.branch, joining_date=date(2024, 1, 1))
    record(a, date(2025, 4, 3), working_hours=7, is_locked=True)
    for size in (1, 20):
        with CaptureQueriesContext(connection) as queries:
            response = client.get(REGISTER, {'active': True, 'page_size': size, 'date': '2025-04-03'})
            data = response.json()
        assert data['count'] == 26
        assert data['results'][0]['working_hours'] == 7 and not data['results'][0]['can_mark']
        assert all('bank_account_number' not in q['sql'] for q in queries)
        if size == 1:
            query_count = len(queries)
        else:
            assert len(queries) == query_count
    assert len(client.get(REGISTER, {'active': True, 'page': 2}).json()['results']) == 6
    assert client.get(REGISTER).json()['count'] == 27
    assert client.post(ATTENDANCE + 'punch-employee/', {'employee_id': b.pk, 'action': 'IN'}).status_code == 400


def test_history_visibility_and_validation(workspace):
    client, company, a, b = workspace
    user = User.objects.create_user(email='viewer@example.test', active_business=company)
    Permission.objects.get_or_create(code='attendance.view', defaults={'name': 'View', 'module': 'attendance'})
    membership = BusinessMembership.objects.create(user=user, business=company, granted_permissions=['attendance.view'])
    a.user = user
    a.save()
    for staff in (a, b):
        record(staff, date(2025, 1, 22), working_hours=5)
    client.force_authenticate(user)
    response = client.get(HISTORY, {'own': True})
    assert response.status_code == 200 and response['Cache-Control'] == 'private, no-store'
    assert response.json()['count'] == 1
    assert client.get(HISTORY, {'employee': b.pk}).status_code == 404
    assert client.get(HISTORY, {'branch': b.branch_id}).status_code == 403
    assert not client.get(HISTORY, {'employee': a.pk}).json()['current']['can_mark']
    for params in ({'page_size': 101}, {'employee': 'bad'}, {'own': 'maybe'}, {'own': True, 'employee': a.pk}):
        assert client.get(HISTORY, params).status_code == 400
    membership.granted_permissions = []
    membership.save()
    assert client.get(HISTORY).status_code == 403


def test_profile_batches_punches_and_team_history_filters_before_paging(workspace):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from apps.attendance.models import AttendancePunch

    client, _, a, b = workspace
    for day in range(1, 26):
        stamp = datetime(2025, 2, day, 7, tzinfo=timezone.utc)
        row = record(a, stamp.date(), check_in=stamp)
        AttendancePunch.objects.create(attendance=row, punch_type='CHECK_IN', timestamp=stamp)
    record(b, date(2025, 2, 26), working_hours=4)
    for size in (1, 20):
        with CaptureQueriesContext(connection) as queries:
            response = client.get(HISTORY, {'employee': a.pk, 'page_size': size})
            data = response.json()
        assert len(data['results']) == size and all(len(r['punches']) == 1 for r in data['results'])
        if size == 1:
            query_count = len(queries)
        else:
            assert len(queries) == query_count
        sql = ' '.join(q['sql'] for q in queries)
        for field in ('bank_account_number', 'device_info', 'latitude', 'selfie', 'ip_address'):
            assert field not in sql
    team = client.get(HISTORY, {'branch': a.branch_id, 'page': 2}).json()
    assert team['count'] == 25 and len(team['results']) == 5
    assert all(r['employee'] == str(a.pk) and 'punches' not in r for r in team['results'])
    assert 'current' not in team and 'summary' not in team
    assert {r['code'] for r in team['branches']} == {'A', 'B'}
    assert client.get(HISTORY, {'branch': a.branch_id, 'employee': b.pk}).status_code == 404


def test_closed_shift_cannot_be_reopened_by_old_roster(workspace):
    client, _, a, _ = workspace
    now = datetime(2025, 2, 20, 7, tzinfo=timezone.utc)
    with patch('django.utils.timezone.now', return_value=now):
        data = client.get(REGISTER, {'active': True, 'branch': a.branch_id}).json()
        row = data['results'][0]
        assert row['can_mark'] and row['version'] == 'empty'
        headers = {'HTTP_X_ATTENDANCE_DAY': data['today'], 'HTTP_X_ATTENDANCE_VERSION': row['version']}
        record(a, now.date(), check_in=now.replace(hour=1), check_out=now, working_hours=6)
        response = client.post(ATTENDANCE + 'punch-employee/', {'employee_id': a.pk, 'action': 'IN'}, **headers)
        assert response.status_code == 409
        updated = client.get(REGISTER, {'active': True, 'branch': a.branch_id}).json()['results'][0]
        assert updated['out'] and updated['working_hours'] == 6 and not updated['can_mark']
