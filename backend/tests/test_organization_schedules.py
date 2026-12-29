from datetime import time, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.branches.models import Branch, Department
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee
from apps.employees.services import business_today
from apps.shifts.models import Shift, ShiftAssignment


@pytest.fixture
def workspace(db):
    business = Business.objects.create(name='Local', timezone='Asia/Kolkata')
    owner = User.objects.create_user(email='owner@example.test')
    grants = ['business.update', 'role.view', 'role.assign', 'shift.view', 'shift.create', 'shift.assign']
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'name': code, 'module': 'test'})
    BusinessMembership.objects.create(business=business, user=owner, is_owner=True, granted_permissions=grants)
    role, _ = Role.objects.get_or_create(code='BUSINESS_OWNER', is_system=True, defaults={'name': 'Owner'})
    UserRole.objects.create(user=owner, business=business, role=role)
    client = APIClient()
    client.force_authenticate(user=owner)
    client.credentials(HTTP_X_BUSINESS_ID=str(business.pk))
    return client, business, owner


def employee(business, code, **kwargs):
    return Employee.objects.create(business=business, employee_code=code, first_name=code,
                                   joining_date=business_today(business) - timedelta(days=30), **kwargs)


def schedule(business, code):
    return Shift.objects.create(business=business, name=code, code=code, start_time=time(9), end_time=time(17))


@pytest.mark.parametrize('path', ['branches/', 'branches/departments/', 'branches/designations/',
                                  'shifts/', 'shifts/assignments/', 'auth/member-grants/', 'auth/roles/'])
def test_page_bounds(workspace, path):
    client, _, _ = workspace
    assert client.get('/api/v1/' + path + '?page_size=101').status_code == 400


def test_company_settings_merge_and_validation(workspace):
    client, business, owner = workspace
    business.settings = {'ui': {'a': 1}, 'payroll_policy': {'daily_hours': 8}}
    business.save()
    url = f'/api/v1/businesses/{business.pk}/'
    response = client.patch(url + 'settings/', {'ui': {'b': 2}}, format='json')
    assert response.status_code == 200
    assert response.json()['data']['ui'] == {'a': 1, 'b': 2}
    assert client.patch(url, {'settings': {'employee_code_prefix': 'ab'}}, format='json').status_code == 200
    business.refresh_from_db()
    assert business.settings == {'ui': {'a': 1, 'b': 2}, 'payroll_policy': {'daily_hours': 8},
                                 'employee_code_prefix': 'AB'}
    for body in [{'settings': []}, {'timezone': 'bad/zone'}, {'working_days': ['Mon', 'Monday']},
                 {'settings': {'payroll_policy': {}}}, {'settings': {'employee_code_prefix': '$'}}]:
        assert client.patch(url, body, format='json').status_code == 400
    assert client.patch(url + 'settings/', [], format='json').status_code == 400
    other = Business.objects.create(name='Other')
    BusinessMembership.objects.create(business=other, user=owner, granted_permissions=['business.update'])
    other_url = f'/api/v1/businesses/{other.pk}/'
    assert client.patch(other_url + 'settings/', {'x': True}, format='json').status_code == 403
    assert client.patch(other_url, {'settings': {'x': True}}, format='json').status_code == 403
    assert client.patch(url, {'working_days': ['Monday', 'Wed']}, format='json').json()['data']['working_days'] == ['Mon', 'Wed']


def test_organization_validation(workspace):
    client, business, _ = workspace
    url = '/api/v1/branches/'
    for invalid in [{'latitude': 91, 'longitude': 40}, {'latitude': 20}, {'geofence_radius': -1}]:
        assert client.post(url, dict(invalid, name='Test', code='TEST'), format='json').status_code == 400
    Department.objects.create(business=business, name='Sales', code='SA')
    dept = Department.objects.create(business=business, name='HR', code='HR')
    path = url + f'departments/{dept.pk}/'
    assert client.patch(path, {'code': ' sa '}, format='json').status_code == 400
    assert client.post(url + 'designations/', {'name': 'Staff', 'level': 0}, format='json').status_code == 400
    employee(business, 'HR1', department=dept)
    assert client.delete(path).status_code == 400


def test_roster_dates_retries_and_history(workspace, monkeypatch):
    client, business, _ = workspace
    calls = []
    monkeypatch.setattr('apps.shifts.views.notify_employee', lambda **kwargs: calls.append(kwargs))
    today = business_today(business)
    day = timedelta(days=1)
    emp = employee(business, 'A')
    first, second = schedule(business, 'ONE'), schedule(business, 'TWO')
    previous = ShiftAssignment.objects.create(employee=emp, shift=first, effective_from=today - 5 * day)
    future = ShiftAssignment.objects.create(employee=emp, shift=first, effective_from=today + 4 * day)
    url = f'/api/v1/shifts/{second.pk}/'
    data = {'employee_id': str(emp.pk), 'effective_from': today - day}
    for _ in range(2):
        assert client.post(url + 'assign-employee/', data, format='json').status_code == 200
    assert len(calls) == 1
    previous.refresh_from_db()
    assert previous.effective_to == today - 2 * day
    assert second.assignments.get().effective_to == today + 3 * day
    assert client.get(f'/api/v1/shifts/{first.pk}/').json()['assigned_count'] == 0
    assert client.get(url).json()['assigned_count'] == len(client.get(url + 'roster/').json()['data']) == 1
    assert client.post(url + 'remove-employee/', data, format='json').status_code == 200
    assert second.assignments.get().effective_to == today - day
    assert client.get(url + 'roster/').json()['data'] == []
    assert ShiftAssignment.objects.filter(pk=future.pk, effective_to=None).exists()
    assert client.delete(url).status_code == 400


def test_grants_company_scope_and_overrides(workspace):
    client, business, _ = workspace
    url = '/api/v1/auth/member-grants/'
    user = User.objects.create_user(email='member@example.test')
    other = Business.objects.create(name='Other')
    UserRole.objects.create(user=user, role=Role.objects.get(code='BUSINESS_OWNER'), business=other)
    member = BusinessMembership.objects.create(user=user, business=business, granted_permissions=['shift.view'])
    assert client.get(url + '?page=1').json()['data'][0]['permissions'] == ['shift.view']
    assert client.patch(url, {'user_id': 'bad', 'permissions': []}, format='json').status_code == 400
    assert client.patch(url, {'user_id': str(user.pk), 'permissions': []}, format='json').status_code == 200
    member.refresh_from_db()
    assert member.granted_permissions == []


def manager_role():
    role, _ = Role.objects.get_or_create(code='BRANCH_MANAGER', is_system=True, defaults={'name': 'Site manager'})
    return role


def test_query_growth_and_inherited_permissions(workspace):
    client, business, _ = workspace
    role = manager_role()
    role.permissions.set(Permission.objects.filter(code='shift.view'))
    shift = schedule(business, 'Early')

    def add(index):
        user = User.objects.create_user(email=f'user{index}@example.test')
        BusinessMembership.objects.create(user=user, business=business, granted_permissions=None if index != 1 else [])
        branch = Branch.objects.create(business=business, name='Site', code=str(index))
        UserRole.objects.create(user=user, business=business, branch=branch, role=role)
        emp = employee(business, str(index), user=user, branch=branch)
        ShiftAssignment.objects.create(employee=emp, shift=shift, effective_from=business_today(business))

    def read(path):
        with CaptureQueriesContext(connection) as queries:
            response = client.get('/api/v1/' + path + '?page=1&page_size=20')
            assert response.status_code == 200
            assert 'no-store' in response['Cache-Control']
            body = response.json()
        return len(queries), body.get('results', body.get('data'))

    paths = ['branches/', 'auth/member-grants/', 'shifts/', f'shifts/{shift.pk}/roster/']
    add(0)
    baseline = [read(path)[0] for path in paths]
    for index in range(1, 10):
        add(index)
    results = [read(path) for path in paths]
    assert [n for n, _ in results] == baseline
    branches, grants, shifts, roster = [rows for _, rows in results]
    assert len(branches) == len(grants) == shifts[0]['assigned_count'] == len(roster) == 10
    assert all(row['employee_count'] == 1 and row['manager']['employee_code'] == row['code'] for row in branches)
    assert grants[0]['permissions'] == ['shift.view'] and grants[1]['permissions'] == []
    assert client.get('/api/v1/auth/member-grants/?page_size=2').json()['count'] == 10


def test_branch_manager_and_scope(workspace):
    client, business, owner = workspace
    user = User.objects.create_user(email='manager@example.test')
    BusinessMembership.objects.create(user=user, business=business, granted_permissions=['shift.view', 'shift.assign'])
    role = manager_role()
    role.permissions.clear()
    a = Branch.objects.create(business=business, name='North', code='N')
    b = Branch.objects.create(business=business, name='South', code='S')
    manager = employee(business, 'M', branch=b, user=user)
    emp = employee(business, 'E', branch=a)
    assert client.get('/api/v1/branches/manager-options/').json()['results'][0]['id'] == str(user.pk)
    url = f'/api/v1/branches/{a.pk}/'
    response = client.patch(url, {'manager_id': str(user.pk)}, format='json')
    assert response.status_code == 200 and response.json()['manager']['employee_id'] == str(manager.pk)
    manager.refresh_from_db()
    assert manager.branch == b
    shift = schedule(business, 'DAY')
    for staff in [manager, emp]:
        ShiftAssignment.objects.create(employee=staff, shift=shift, effective_from=business_today(business))
    client.force_authenticate(user=user)
    url = f'/api/v1/shifts/{shift.pk}/'
    assert client.get(url).json()['assigned_count'] == 1
    assert client.get(url + 'roster/').json()['data'][0]['employee_id'] == str(emp.pk)
    assert client.get('/api/v1/shifts/staff/').json()['count'] == 1
    assert client.post(url + 'remove-employee/', {'employee_id': manager.pk}, format='json').status_code == 404
    assert client.get('/api/v1/branches/manager-options/').status_code == 403


def test_schedule_inputs_and_intervals(workspace):
    client, business, _ = workspace
    emp = employee(business, 'A')
    url = '/api/v1/shifts/'
    payload = {'name': 'Night', 'start_time': '22:00', 'end_time': '06:00', 'code': 'N'}
    response = client.post(url, payload, format='json')
    assert response.status_code == 201 and response.json()['is_overnight']
    shift = response.json()['id']
    assert client.post(url, dict(payload, code='n'), format='json').status_code == 400
    for invalid in [{'end_time': '22:00'}, {'grace_period_minutes': -1}]:
        assert client.patch(url + shift + '/', invalid, format='json').status_code == 400
    for invalid in [{'employee_id': 'abc'}, {'employee_id': emp.pk, 'effective_from': 'bad'}]:
        assert client.post(url + shift + '/assign-employee/', invalid, format='json').status_code == 400
    start = business_today(business)
    data = {'employee': emp.pk, 'shift': shift, 'effective_from': start}
    path = url + 'assignments/'
    assert client.post(path, dict(data, effective_to=start - timedelta(days=1)), format='json').status_code == 400
    response = client.post(path, data, format='json')
    assert response.status_code == 201
    assert client.post(path, data, format='json').status_code == 400
    detail = path + response.json()['id'] + '/'
    assert client.patch(detail, {'effective_to': start}, format='json').status_code == 200
    assert client.delete(detail).status_code == 204
    assert not ShiftAssignment.objects.filter(employee=emp).exists()


def test_workspace_schema():
    from django.urls import path, resolve
    from drf_spectacular.generators import SchemaGenerator
    from drf_spectacular.validation import validate_schema

    endpoints = {
        '/api/v1/branches/manager-options/': 'results',
        '/api/v1/shifts/staff/': 'results',
        '/api/v1/auth/member-grants/': 'data',
        '/api/v1/shifts/example/roster/': 'data',
    }
    patterns = [path(url.lstrip('/'), resolve(url).func) for url in endpoints]
    schema = SchemaGenerator(patterns=patterns).get_schema(public=True)
    validate_schema(schema)
    for url, key in endpoints.items():
        operation = schema['paths'][url]['get']
        assert {'page', 'page_size'} <= {p['name'] for p in operation['parameters']}
        payload = operation['responses']['200']['content']['application/json']['schema']
        assert {key, 'count', 'next', 'previous'} <= payload['properties'].keys()


def test_role_assignment_requires_active_staff_and_valid_branch(workspace):
    client, business, owner = workspace
    role = manager_role()
    role.permissions.clear()
    branch = Branch.objects.create(business=business, name='Local', code='L')
    foreign = Branch.objects.create(business=Business.objects.create(name='Remote'), name='Remote', code='L')
    user = User.objects.create_user(email='staff@example.test')
    BusinessMembership.objects.create(business=business, user=user)
    url = '/api/v1/auth/roles/assign/'
    body = {'user_id': user.pk, 'role_id': role.pk}
    for bad in [body, dict(body, branch_id=foreign.pk), dict(body, user_id=owner.pk, branch_id=branch.pk)]:
        assert client.post(url, bad, format='json').status_code == 400
    assert client.post(url, dict(body, branch_id=branch.pk), format='json').status_code == 201
    user.is_active = False
    user.save()
    assert client.post(url, dict(body, branch_id=branch.pk), format='json').status_code == 400
    assert client.get('/api/v1/auth/member-grants/').json()['data'] == []


def test_legacy_overlaps_and_inactive_schedule(workspace):
    client, business, _ = workspace
    today = business_today(business)
    emp = employee(business, 'A')
    first, second = schedule(business, 'FIRST'), schedule(business, 'SECOND')
    ShiftAssignment.objects.create(employee=emp, shift=first, effective_from=today - timedelta(days=5))
    ShiftAssignment.objects.create(employee=emp, shift=second, effective_from=today)
    path = '/api/v1/shifts/'
    counts = {s['code']: s['assigned_count'] for s in client.get(path).json()['results']}
    assert counts == {'FIRST': 0, 'SECOND': 1}
    detail = path + str(second.pk) + '/'
    assert client.patch(detail, {'is_active': False}, format='json').status_code == 200
    assert client.get(detail + 'roster/').json()['data'] == []
    assert client.post(detail + 'assign-employee/', {'employee_id': emp.pk}, format='json').status_code == 400
    assert ShiftAssignment.objects.filter(employee=emp).count() == 2
