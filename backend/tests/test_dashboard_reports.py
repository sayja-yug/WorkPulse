import csv
from datetime import timedelta
from io import StringIO

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.attendance.models import AttendanceRecord
from apps.attendance.scope import business_zone
from apps.attendance.services import AttendanceService
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee


def stream_text(response):
    assert response.streaming and response['Cache-Control'] == 'private, no-store'
    return b''.join(response.streaming_content).decode()


@pytest.fixture
def workspace(db):
    company = Business.objects.create(name='Report test company')
    owner = User.objects.create_user(email='owner@reports.test', first_name='Owner')
    grants = ['attendance.view_reports', 'employee.view_bank', 'attendance.view', 'attendance.mark']
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'name': code, 'module': code.split('.')[0]})
    membership = BusinessMembership.objects.create(user=owner, business=company, is_owner=True, granted_permissions=grants)
    role, _ = Role.objects.get_or_create(code='BUSINESS_OWNER', is_system=True, defaults={'name': 'Owner'})
    UserRole.objects.create(user=owner, business=company, role=role)
    client = APIClient()
    client.force_authenticate(owner)
    client.credentials(HTTP_X_BUSINESS_ID=str(company.pk))
    north, south, empty = [Branch.objects.create(business=company, name=name, code=name) for name in ('North', 'South', 'Empty')]
    today = timezone.localdate(timezone=business_zone(company))
    staff = []
    for code, branch in [('A', north), ('B', north), ('C', south), ('D', south)]:
        staff.append(Employee.objects.create(business=company, employee_code=code, branch=branch, first_name=code, joining_date=today))
    a, b, c, d = staff
    for days in range(12):
        AttendanceRecord.objects.create(business=company, employee=a, date=today - timedelta(days=days), check_in=timezone.now() - timedelta(days=days))
    AttendanceRecord.objects.create(business=company, employee=c, date=today, status='HALF_DAY')
    AttendanceRecord.objects.create(business=company, employee=d, date=today, status='PAID_LEAVE')
    return client, company, membership, north, south, empty, a, today


@pytest.mark.django_db
def test_scoped_rows_totals_and_export(workspace):
    client, company, membership, north, south, empty, employee, today = workspace
    url = '/api/v1/reports/punches/'
    query = {'branch': north.pk, 'page_size': 3}
    page = client.get(url, query).data['data']
    assert len(page['results']) == 3 and page['count'] == 12
    assert page['totals'] == {'active': 2, 'present': 1, 'absent': 1, 'on_leave': 0}
    assert all(row['check_out'] is None for row in page['results'])
    assert client.get('/api/v1/reports/workforce/', {'branch': north.pk, 'group': 'absent'}).data['results'][0]['employee'] == 'B'
    csv_response = client.get(url, {**query, 'download': 'csv', 'page': 3})
    rows = list(csv.DictReader(StringIO(stream_text(csv_response))))
    assert len(rows) == 12 and {r['Employee code'] for r in rows} == {'A'}
    assert all(row['Punch out'] == 'Missing punch' for row in rows)
    pages = [client.get(url, {**query, 'page': n}).data['data']['results'] for n in range(1, 5)]
    assert [(r['Attendance date'], r['Punch in']) for r in rows] == [(str(r['date']), r['check_in']) for page in pages for r in page]
    filtered = {**query, 'date_from': str(today), 'date_to': str(today)}
    assert client.get(url, filtered).data['data']['count'] == 1
    assert len(list(csv.DictReader(StringIO(stream_text(client.get(url, {**filtered, 'download': 'csv'})))))) == 1
    south_page = client.get(url, {'branch': south.pk}).data['data']
    assert south_page['count'] == 2
    assert south_page['totals'] == {'active': 2, 'present': 1, 'absent': 0, 'on_leave': 1}
    assert client.get(url, {'branch': empty.pk}).data['data']['count'] == 0
    assert len(stream_text(client.get(url, {'branch': empty.pk, 'download': 'csv'})).splitlines()) == 1
    employee.status = 'INACTIVE'
    employee.save()
    after = client.get(url, query).data['data']
    assert after['count'] == 12 and after['totals']['active'] == 1 and after['totals']['present'] == 0


@pytest.mark.django_db
def test_direct_bank_report_and_punch_permissions(workspace):
    client, company, membership, north, south, empty, employee, today = workspace
    bank_url = '/api/v1/reports/bank-details/'
    punch_url = '/api/v1/reports/punches/'
    assert client.get(bank_url, {'branch': north.pk}).data['count'] == 2
    hr = User.objects.create_user(email='hr@reports.test', first_name='HR')
    member = BusinessMembership.objects.create(user=hr, business=company, granted_permissions=['attendance.view_reports'])
    role, _ = Role.objects.get_or_create(code='HR_MANAGER', is_system=True, defaults={'name': 'HR'})
    UserRole.objects.create(user=hr, business=company, role=role)
    client.force_authenticate(hr)
    assert client.get(punch_url).status_code == 200
    assert client.get(bank_url).status_code == 403
    assert client.post('/api/v1/attendance/punch-employee/', {'employee_id': employee.pk}).status_code == 403
    foreign = Business.objects.create(name='Second company')
    foreign_branch = Branch.objects.create(business=foreign, name='Outside', code='OUT')
    assert client.get(punch_url, {'branch': foreign_branch.pk}).status_code == 403
    client.credentials(HTTP_X_BUSINESS_ID=str(foreign.pk))
    assert client.get(punch_url, {'download': 'csv'}).status_code == 403
    client.credentials(HTTP_X_BUSINESS_ID=str(company.pk))
    member.granted_permissions = []
    member.save()
    assert client.get(punch_url, {'download': 'csv'}).status_code == 403


@pytest.mark.django_db
def test_missing_punch_and_employment_status(workspace):
    client, company, membership, north, south, empty, employee, today = workspace
    emp = Employee.objects.get(business=company, employee_code='B')
    record = AttendanceService.check_out(emp)
    assert record.check_in is None and record.check_out
    emp.refresh_from_db()
    assert emp.status == 'ACTIVE'
    emp.status = 'INACTIVE'
    emp.deactivated_on = today
    emp.save()
    response = client.post('/api/v1/attendance/punch-employee/', {'employee_id': emp.pk, 'action': 'IN'})
    assert response.status_code == 400
    assert AttendanceRecord.objects.get(pk=record.pk).check_in is None


def test_overview_counts_match_scoped_attendance(workspace):
    client, company, membership, north, south, empty, employee, today = workspace
    Permission.objects.get_or_create(code='report.view', defaults={'name': 'Reports', 'module': 'report'})
    membership.granted_permissions.append('report.view')
    membership.save()
    url = '/api/v1/reports/overview/'
    summary = client.get(url).json()['data']
    assert summary['active_employees'] == 4
    assert summary['attendance_today'] == {'present': 2, 'absent': 1, 'on_leave': 1}
    Employee.objects.filter(pk=employee.pk).update(status='INACTIVE')
    branch = client.get(url, {'branch': str(north.pk)}).json()['data']
    assert (branch['total_employees'], branch['active_employees']) == (2, 1)
    assert branch['attendance_today'] == {'present': 0, 'absent': 1, 'on_leave': 0}
    assert branch['financials'] == {}
    assert client.get(url, {'branch': str(empty.pk)}).json()['data']['active_employees'] == 0


@pytest.mark.parametrize('route,key,value', [
    ('punches', 'page_size', '51'), ('punches', 'page', '0'),
    ('punches', 'download', 'pdf'), ('workforce', 'group', 'everyone'),
    ('workforce', 'page_size', '2.0'), ('bank-details', 'branches_only', 'maybe'),
    ('bank-details', 'page_size', '0'), ('attendance', 'branch', 'bad-id'),
])
def test_report_parameters_fail_with_field_errors(workspace, route, key, value):
    client = workspace[0]
    response = client.get(f'/api/v1/reports/{route}/', {key: value})
    assert response.status_code == 400
    assert key in response.json()['error']['details']
    assert response['Cache-Control'] == 'private, no-store'


def test_dashboard_status_counts_and_historical_punches(workspace):
    client, company, membership, north, south, _, employee, today = workspace
    Permission.objects.get_or_create(code='report.view', defaults={'name': 'Reports', 'module': 'report'})
    membership.granted_permissions.append('report.view')
    membership.save()
    Employee.objects.filter(pk=employee.pk).update(status='INACTIVE')
    AttendanceRecord.objects.filter(employee__branch=south, date=today, status='HALF_DAY').update(status='ON_DUTY')
    for status in ('WEEKLY_OFF', 'HOLIDAY', 'COMPENSATORY_OFF'):
        person = Employee.objects.create(business=company, branch=north, employee_code=status,
                                         first_name=status, joining_date=today)
        AttendanceRecord.objects.create(business=company, employee=person, date=today, status=status)
    url = '/api/v1/reports/'
    report = client.get(url + 'punches/').json()['data']
    assert report['totals'] == {'active': 6, 'present': 1, 'absent': 1, 'on_leave': 1}
    assert report['trend'][-1]['present'] == 1 and report['trend'][-2]['present'] == 1
    assert report['count'] == 17
    assert client.get(url + 'overview/').json()['data']['attendance_today'] == {
        'present': 1, 'absent': 1, 'on_leave': 1,
    }
    for group, count in report['totals'].items():
        response = client.get(url + 'workforce/', {'group': group})
        assert response.json()['count'] == count
        assert response['Cache-Control'] == 'private, no-store'
    assert client.get(url + 'punches/', {'branch': north.pk}).json()['data']['trend'][-1]['present'] == 0


def test_bank_directory_and_report_dates(workspace):
    client, _, _, _, _, _, _, today = workspace
    url = '/api/v1/reports/'
    result = client.get(url + 'bank-details/', {'branches_only': 'True'})
    assert set(result.json()) == {'branches'}
    assert result['Cache-Control'] == 'private, no-store'
    for route in ('punches/', 'attendance/'):
        error = client.get(url + route, {'date_from': today, 'date_to': today - timedelta(days=1)})
        assert error.status_code == 400 and 'date_to' in error.json()['error']['details']
    punches = client.get(url + 'punches/', {'page': 'last', 'page_size': 5})
    assert len(punches.json()['data']['results']) == 4
    assert punches['Cache-Control'] == 'private, no-store'
    assert client.get(url + 'punches/', {'page': '3', 'page_size': 10}).status_code == 404


def test_report_queries_stay_bounded(workspace, django_assert_max_num_queries):
    client, _, _, north, *_ = workspace
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    for route in ('punches', 'workforce', 'bank-details'):
        def fetch(size):
            return client.get(f'/api/v1/reports/{route}/', {'branch': north.pk, 'page_size': size})

        with CaptureQueriesContext(connection) as queries:
            assert fetch(1).status_code == 200
        with django_assert_max_num_queries(len(queries)):
            assert fetch(50).status_code == 200
        if route != 'bank-details':
            assert all('bank_account_number' not in q['sql'] for q in queries)


def test_large_csv_is_chunked_and_keeps_user_input_as_text(workspace):
    client, company, _, north, _, _, employee, today = workspace
    employee.first_name = '=2+2'
    employee.save()
    AttendanceRecord.objects.bulk_create([
        AttendanceRecord(employee=employee, business=company, date=today - timedelta(days=n))
        for n in range(12, 1012)
    ])
    response = client.get('/api/v1/reports/punches/', {'branch': north.pk, 'download': 'csv'})
    chunks = list(response.streaming_content)
    assert len(chunks) >= 2
    rows = list(csv.DictReader(StringIO(b''.join(chunks).decode())))
    assert len(rows) == 1012 and {r['Employee'] for r in rows} == {"'=2+2"}


def test_report_schema():
    from django.urls import path, resolve
    from drf_spectacular.generators import SchemaGenerator
    from drf_spectacular.validation import validate_schema

    routes = {
        'me': {'include'}, 'workforce': {'branch', 'page', 'page_size', 'group'},
        'bank-details': {'branch', 'page', 'page_size', 'branches_only'},
        'attendance': {'branch', 'date_from', 'date_to'},
        'punches': {'branch', 'date_from', 'date_to', 'download', 'page', 'page_size'},
    }
    prefix = '/api/v1/reports/'
    patterns = [path(url.lstrip('/'), resolve(url).func) for url in (prefix + r + '/' for r in routes)]
    schema = SchemaGenerator(patterns=patterns).get_schema(public=True)
    validate_schema(schema)
    for route, keys in routes.items():
        operation = schema['paths'][prefix + route + '/']['get']
        assert {p['name'] for p in operation['parameters']} >= keys
        content = operation['responses']['200']['content']
        assert 'application/json' in content
        if route == 'punches':
            assert 'text/csv' in content
