from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Permission, User
from apps.attendance.models import AttendancePunch, AttendanceRecord
from apps.attendance.services import AttendanceService
from apps.audit_logs.models import AuditLog
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee
from apps.subscriptions.models import Invoice, Subscription, SubscriptionPlan

BILLING = '/api/v1/subscriptions/'
LOGS = '/api/v1/audit-logs/'
FIELD = '/api/v1/attendance/field-logs/'
TODAY = timezone.localdate()


@pytest.fixture
def company(db):
    business = Business.objects.create(name='Local')
    user = User.objects.create_user(email='owner@example.test')
    grants = ['subscription.view', 'audit.view', 'attendance.view', 'employee.view']
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'name': code, 'module': 'local'})
    membership = BusinessMembership.objects.create(business=business, user=user, is_owner=True, granted_permissions=grants)
    plan = SubscriptionPlan.objects.create(name='Professional', code='PRO', monthly_price=99, annual_price=990)
    client = APIClient()
    client.force_authenticate(user)
    client.credentials(HTTP_X_BUSINESS_ID=str(business.pk))
    return client, membership, plan


def subscribe(business, plan, cycle='MONTHLY'):
    return Subscription.objects.create(business=business, plan=plan, status='ACTIVE', billing_cycle=cycle,
                                       current_period_start=TODAY, current_period_end=TODAY + timedelta(days=30))


def test_billing_reads_do_not_provision_or_charge(company):
    client, member, plan = company
    for path in ['current/', 'current/read-only/']:
        response = client.get(BILLING + path)
        assert response.status_code == 200
        assert response.json()['data']['status'] == 'No subscription'
        assert 'no-store' in response['Cache-Control']
    assert not Subscription.objects.exists()
    assert client.get('/api/v1/businesses/').json()['results'][0]['subscription_status'] is None
    subscribe(member.business, plan)
    assert client.get(BILLING + 'current/').json()['data']['plan_code'] == 'PRO'
    for path in ['invoices/', 'invoices/read-only/']:
        with CaptureQueriesContext(connection) as queries:
            assert client.get(BILLING + path).json()['count'] == 0
        assert not any(q['sql'].startswith(('INSERT', 'UPDATE', 'DELETE')) for q in queries)
    assert not Invoice.objects.exists()


def test_invoice_pages_only_include_valid_company_links(company):
    client, member, plan = company
    own = subscribe(member.business, plan)
    other = subscribe(Business.objects.create(name='Other'), plan)
    for i, sub in enumerate([own, own, other]):
        Invoice.objects.create(business=member.business, subscription=sub, invoice_number=str(i),
                               amount=99, total=99, status='SENT', due_date=TODAY)
    response = client.get(BILLING + 'invoices/?page_size=1')
    assert response.json()['count'] == 2
    assert response.json()['results'][0]['status'] == 'SENT'
    assert 'no-store' in response['Cache-Control']


@pytest.mark.parametrize('path', [BILLING + 'plans/', BILLING + 'invoices/', FIELD, LOGS])
def test_invalid_paging(company, path):
    assert company[0].get(path + '?page_size=101').status_code == 400


def test_audit_permissions_and_company_selection(company):
    client, member, _ = company
    mine = AuditLog.objects.create(business=member.business, action='read', resource_type='employee')
    foreign = AuditLog.objects.create(business=Business.objects.create(name='Other'), user=member.user,
                                      action='read', resource_type='employee')
    response = client.get(LOGS)
    assert [r['id'] for r in response.json()['results']] == [str(mine.pk)]
    assert 'no-store' in response['Cache-Control']
    assert client.get(f'{LOGS}{foreign.pk}/').status_code == 404
    member.granted_permissions = []
    member.save()
    assert client.get(LOGS).status_code == 403
    client.credentials()
    assert client.get(LOGS).status_code == 403


def test_field_logs_exclude_office_punches_and_unrelated_staff(company):
    client, member, _ = company
    now = timezone.now()
    other = Business.objects.create(name='Other')
    for i, business in enumerate([member.business, member.business, other, member.business]):
        emp = Employee.objects.create(business=business, user=member.user if i == 0 else None,
                                      first_name=str(i), employee_code=str(i), is_field_employee=i != 1,
                                      joining_date=TODAY)
        record = AttendanceRecord.objects.create(business=business, employee=emp, date=TODAY, check_in=now)
        if i != 3:
            AttendancePunch.objects.create(attendance=record, punch_type='CHECK_IN', latitude=0, longitude=0,
                                           timestamp=now, is_valid=i != 0, validation_notes='Distance: 300m (Allowed: 200m)')
    response = client.get(FIELD + '?page_size=1')
    assert response.status_code == 200
    body = response.json()
    assert body['count'] == 2 and body['gps_count'] == 1
    assert 'no-store' in response['Cache-Control']
    rows = client.get(FIELD).json()['results']
    assert {row['employee_name'] for row in rows} == {'0', '3'}
    assert {row['location_status'] for row in rows} == {'Outside radius', 'No coordinates'}
    assert all('punches' not in row and 'latitude' not in row for row in rows)


def test_platform_totals_and_query_growth(company):
    client, member, plan = company
    url = BILLING + 'platform-overview/'
    assert client.get(url).status_code == 403
    admin = User.objects.create_user(email='admin@example.test', is_superuser=True)
    client.force_authenticate(admin)
    subscribe(member.business, plan, 'ANNUAL')
    subscribe(Business.objects.create(name='Suspended', is_active=False), plan)
    with CaptureQueriesContext(connection) as before:
        body = client.get(url).json()['data']
    assert body['metrics']['mrr'] == 82.5
    assert body['metrics']['arr'] == 990
    assert body['plans'][0]['active_subscriptions'] == 1
    for i in range(5):
        another = SubscriptionPlan.objects.create(name=str(i), code=str(i), monthly_price=Decimal('10.00'))
        subscribe(Business.objects.create(name=f'Site {i}'), another)
    with CaptureQueriesContext(connection) as after:
        data = client.get(url).json()['data']
    assert len(after) == len(before)
    assert data['metrics']['mrr'] == 132.5
    assert client.get('/api/v1/businesses/?search=Site&page_size=2').json()['count'] == 5
    assert client.get('/api/v1/businesses/?plan=PRO&state=ACTIVE').json()['count'] == 1
    assert client.get('/api/v1/businesses/?state=bad').status_code == 400


def test_verified_workspace_is_recorded_for_audited_writes(company):
    client, member, _ = company
    from apps.branches.models import Department
    Permission.objects.get_or_create(code='business.update', defaults={'name': 'Update', 'module': 'business'})
    member.granted_permissions.append('business.update')
    member.save()
    department = Department.objects.create(name='Operations', code='OPS', business=member.business)
    path = f'/api/v1/branches/departments/{department.pk}/'
    assert client.patch(path, {'name': 'Operations team'}, format='json').status_code == 200
    entry = AuditLog.objects.get(user=member.user, action='PATCH')
    assert entry.business_id == member.business_id
    assert entry.resource_id == department.pk
    assert client.get(LOGS).json()['count'] == 1


def test_platform_preview_limits_company_names_without_changing_totals(company):
    client, _, plan = company
    user = User.objects.create_user(email='admin@example.test', is_superuser=True)
    client.force_authenticate(user)
    for index in range(4):
        subscribe(Business.objects.create(name=f'Customer {index}'), plan)
    url = BILLING + 'platform-overview/'
    preview = client.get(url + '?preview=true').json()['data']['plans'][0]
    assert preview['active_subscriptions'] == 4 and len(preview['companies']) == 2
    assert len(client.get(url).json()['data']['plans'][0]['companies']) == 4
    assert client.get(url + '?preview=bad').status_code == 400


def test_step5_schema():
    from django.urls import path, resolve
    from drf_spectacular.generators import SchemaGenerator
    from drf_spectacular.validation import validate_schema

    paths = [FIELD, LOGS, BILLING + 'current/', BILLING + 'invoices/', BILLING + 'platform-overview/',
             '/api/v1/businesses/']
    patterns = [path(url.lstrip('/'), resolve(url).func) for url in paths]
    schema = SchemaGenerator(patterns=patterns).get_schema(public=True)
    validate_schema(schema)
    for route in [FIELD, LOGS, BILLING + 'invoices/', '/api/v1/businesses/']:
        assert {'page', 'page_size'} <= {p['name'] for p in schema['paths'][route]['get']['parameters']}


@pytest.mark.parametrize('first_gps', [True, False])
def test_field_log_matches_latest_check_in(company, first_gps):
    client, member, _ = company
    emp = Employee.objects.create(business=member.business, employee_code='R', first_name='Return',
                                  is_field_employee=True, joining_date=TODAY)
    start = timezone.now().replace(hour=5, minute=0)
    coords = {'latitude': 0, 'longitude': 0}
    AttendanceService.check_in(emp, timestamp=start, **(coords if first_gps else {}))
    AttendanceService.check_out(emp, timestamp=start + timedelta(hours=1))
    AttendanceService.check_in(emp, timestamp=start + timedelta(hours=2), **({} if first_gps else coords))
    data = client.get(FIELD).json()
    assert data['count'] == 1
    assert data['gps_count'] == (0 if first_gps else 1)
    assert data['results'][0]['location_status'] == ('No coordinates' if first_gps else 'Coordinates recorded')
    assert data['results'][0]['source'] == ('SELF' if first_gps else 'GPS')
    assert AttendancePunch.objects.filter(attendance__employee=emp).count() == 3
