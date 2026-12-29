from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Permission, User
from apps.attendance.models import AttendanceRecord
from apps.attendance.scope import business_zone
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee


@pytest.mark.django_db
def test_personal_overview_uses_account_company_and_grants():
    company = Business.objects.create(name='Company')
    other = Business.objects.create(name='Other', slug='other')
    user = User.objects.create_user(email='personal@example.test', first_name='Employee')
    Permission.objects.get_or_create(code='attendance.view', defaults={'name': 'View attendance', 'module': 'attendance'})
    membership = BusinessMembership.objects.create(business=company, user=user, granted_permissions=['attendance.view'])
    today = timezone.localdate(timezone=business_zone(company))
    mine = Employee.objects.create(business=company, user=user, employee_code='SELF', first_name='Me', joining_date=today)
    colleague = Employee.objects.create(business=company, employee_code='OTHER', first_name='Another', joining_date=today)
    AttendanceRecord.objects.create(employee=colleague, business=company, date=today)
    client = APIClient()
    client.force_authenticate(user)
    url = '/api/v1/reports/me/'
    headers = {'HTTP_X_BUSINESS_ID': str(company.pk)}
    empty = client.get(url, {'employee': colleague.pk}, **headers).data['data']
    assert empty['attendance'] == {'current': None, 'recent': [], 'locked': False, 'version': 'empty'}
    assert {'payslip', 'leave', 'shift'}.isdisjoint(empty)
    for days in (2, 1):
        record = AttendanceRecord.objects.create(employee=mine, business=company, date=today - timedelta(days=days), check_in=timezone.now() - timedelta(days=days))
        current = client.get(url, **headers).data['data']['attendance']['current']
        if days == 2:
            assert current is None
        else:
            assert current['date'] == record.date
    assert client.get(url, HTTP_X_BUSINESS_ID=str(other.pk)).status_code == 403
    membership.granted_permissions = []
    membership.save()
    assert 'attendance' not in client.get(url, **headers).data['data']
    mine.user = None
    mine.save()
    assert client.get(url, **headers).data['data']['linked'] is False


@pytest.fixture
def workday(db):
    company = Business.objects.create(name='Company')
    user = User.objects.create_user(email='person@example.test', first_name='Staff')
    grants = ['attendance.mark_own', 'payroll.view_own', 'shift.view', 'leave.view']
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'name': code, 'module': code.split('.')[0]})
    BusinessMembership.objects.create(business=company, user=user, granted_permissions=grants)
    today = timezone.localdate(timezone=business_zone(company))
    employee = Employee.objects.create(business=company, user=user, employee_code='SELF', first_name='Me',
                                       joining_date=today - timedelta(days=5))
    client = APIClient()
    client.force_authenticate(user)
    client.credentials(HTTP_X_BUSINESS_ID=str(company.pk))
    return client, employee, today


def test_workday_snapshot_and_stale_browser_punch(workday):
    client, employee, today = workday
    url = '/api/v1/reports/me/?include=attendance'
    AttendanceRecord.objects.create(employee=employee, business=employee.business, date=today - timedelta(days=2),
                                    check_in=timezone.now() - timedelta(days=2))
    employee.deactivated_on = today + timedelta(days=1)
    employee.save()
    data = client.get(url).json()['data']
    assert data['can_punch'] and data['attendance']['version'] == 'empty'
    assert {'shift', 'payslip', 'leave'}.isdisjoint(data)
    headers = {'HTTP_X_ATTENDANCE_VERSION': 'empty', 'HTTP_X_ATTENDANCE_DAY': data['today']}
    assert client.post('/api/v1/attendance/check-in/', **headers).status_code == 201
    assert client.post('/api/v1/attendance/check-in/', **headers).status_code == 409
    active = client.get(url).json()['data']
    headers['HTTP_X_ATTENDANCE_VERSION'] = active['attendance']['version']
    assert client.post('/api/v1/attendance/check-out/', **headers).status_code == 200
    assert client.post('/api/v1/attendance/check-out/', **headers).status_code == 409
    assert not client.get(url).json()['data']['can_punch']
    assert employee.attendance_records.get(date=today).punches.count() == 2


@pytest.mark.parametrize('status,locked', [('PAID_LEAVE', False), ('UNPAID_LEAVE', False), ('PRESENT', True)])
def test_leave_and_locked_records_are_protected_from_punches(workday, status, locked):
    client, employee, today = workday
    record = AttendanceRecord.objects.create(employee=employee, business=employee.business, date=today,
                                               status=status, is_locked=locked)
    data = client.get('/api/v1/reports/me/').json()['data']
    assert not data['can_punch']
    for action in ('check-in', 'check-out'):
        assert client.post('/api/v1/attendance/' + action + '/').status_code == 400
    record.refresh_from_db()
    assert record.status == status and not record.punches.exists()


def test_browser_can_send_attendance_headers(workday):
    client, _, _ = workday
    response = client.options('/api/v1/attendance/check-in/', HTTP_ORIGIN='http://localhost:5173',
                              HTTP_ACCESS_CONTROL_REQUEST_METHOD='POST',
                              HTTP_ACCESS_CONTROL_REQUEST_HEADERS='x-attendance-version,x-attendance-day')
    for name in ('x-attendance-version', 'x-attendance-day'):
        assert name in response['Access-Control-Allow-Headers']
