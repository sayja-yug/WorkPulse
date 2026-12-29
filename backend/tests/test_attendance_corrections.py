from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from rest_framework.test import APIClient
from django.utils.dateparse import parse_datetime

from apps.accounts.models import Permission, Role, User, UserRole
from apps.attendance.models import AttendanceCorrection, AttendancePunch, AttendanceRecord
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun, Payslip
from apps.payroll.services import PayrollService

URL = '/api/v1/attendance/corrections/'
DAY = date(2025, 4, 30)
START = datetime(2025, 4, 30, 3, 30, tzinfo=timezone.utc)  # 09:00 in Kolkata


def member(business, code, grants, branch=None):
    user = User.objects.create_user(email=code + '@local.test', active_business=business)
    for grant in grants:
        Permission.objects.get_or_create(code=grant, defaults={'module': grant.split('.')[0], 'name': grant})
    BusinessMembership.objects.create(user=user, business=business, granted_permissions=grants,
                                      is_owner=code == 'BUSINESS_OWNER')
    role, _ = Role.objects.get_or_create(code=code, is_system=True, defaults={'name': code})
    UserRole.objects.create(user=user, business=business, role=role, branch=branch)
    return user


@pytest.fixture
def team(db):
    business = Business.objects.create(name='Local', timezone='Asia/Kolkata')
    grants = ['attendance.view', 'attendance.correct']
    owner = member(business, 'BUSINESS_OWNER', grants + ['attendance.approve', 'attendance.mark', 'payroll.approve'])
    staff = member(business, 'EMPLOYEE', grants)
    branch = Branch.objects.create(business=business, name='Main', code='MAIN')
    emp = Employee.objects.create(business=business, user=staff, first_name='Staff', branch=branch,
                                   employee_code='A', salary_type='HOURLY', joining_date=DAY)
    EmployeeSalaryStructure.objects.create(employee=emp, business=business, base_salary=100, effective_from=DAY)
    row = AttendanceRecord.objects.create(business=business, employee=emp, date=DAY, check_in=START,
                                           check_out=START + timedelta(hours=4), working_hours=4)
    client = APIClient()
    client.force_authenticate(staff)
    return client, owner, row


def submit(client, row, **changes):
    payload = {'attendance': str(row.pk), 'corrected_status': 'PRESENT',
               'corrected_check_out': '2025-04-30T17:30:00', 'reason': 'Missing afternoon hours'}
    return client.post(URL, {**payload, **changes}, format='json')


def test_approval_updates_hours_and_requires_fresh_payroll(team):
    client, owner, row = team
    AttendancePunch.objects.create(attendance=row, punch_type='CHECK_IN', timestamp=START)
    run = PayrollRun.objects.create(business=row.business, name='April', period_start=DAY, period_end=DAY)
    PayrollService.calculate_payroll_run(run)
    assert run.items.get().gross_salary == 400
    response = submit(client, row, original_status='ABSENT', original_check_in=None, status='APPROVED',
                      review_notes='ignored', reviewed_by=str(owner.pk))
    assert response.status_code == 201
    correction = AttendanceCorrection.objects.get()
    assert correction.original_status == 'PRESENT' and correction.original_check_in == START
    assert correction.original_check_out == row.check_out and correction.requested_by == row.employee.user
    assert correction.status == 'PENDING' and not correction.review_notes and not correction.reviewed_by
    assert submit(client, row).status_code == 409
    decision = URL + str(correction.pk) + '/approve/'
    assert client.patch(decision).status_code == 403
    client.force_authenticate(owner)
    assert client.patch(decision, {'review_notes': 'Verified'}).status_code == 200
    assert client.patch(decision).status_code == 409
    row.refresh_from_db()
    correction.refresh_from_db()
    assert correction.reviewed_by == owner and correction.review_notes == 'Verified'
    assert row.working_hours == Decimal('8.50') and row.check_out == START + timedelta(hours=8.5)
    assert row.overtime_hours == Decimal('0.50')
    assert row.punches.get().timestamp == START
    history = client.get('/api/v1/attendance/history/', {'employee': row.employee_id}).json()
    assert history['results'][0]['working_hours'] == 8.5
    approve = f'/api/v1/payroll/runs/{run.pk}/approve/'
    assert client.post(approve).status_code == 400
    assert not Payslip.objects.exists()
    PayrollService.calculate_payroll_run(run)
    assert run.items.get().gross_salary == 875
    assert client.post(approve).status_code == 200
    assert Payslip.objects.count() == 1
    assert submit(client, row, corrected_check_out='2025-04-30T18:00:00').status_code == 400


def test_reject_is_final_and_preserves_attendance(team):
    client, owner, row = team
    response = submit(client, row)
    assert response.status_code == 201
    detail = URL + response.json()['id'] + '/'
    client.force_authenticate(owner)
    assert client.patch(detail + 'reject/', {'review_notes': 'Check the log'}).status_code == 200
    assert client.patch(detail + 'approve/').status_code == 409
    assert client.patch(detail, {'corrected_status': 'ABSENT'}).status_code == 405
    assert client.delete(detail).status_code == 405
    row.refresh_from_db()
    assert row.working_hours == 4
    assert AttendanceCorrection.objects.get().status == 'REJECTED'
    assert submit(client, row).status_code == 201


def test_stale_approval_and_separate_reviewer(team):
    client, owner, row = team
    client.force_authenticate(owner)
    correction = submit(client, row).json()
    detail = URL + correction['id'] + '/'
    assert client.patch(detail + 'approve/').status_code == 403
    reviewer = member(row.business, 'HR_MANAGER', ['attendance.view', 'attendance.approve'])
    client.force_authenticate(reviewer)
    row.working_hours = 6
    row.save()
    assert client.patch(detail + 'approve/').status_code == 409
    assert client.patch(detail + 'reject/').status_code == 200
    row.refresh_from_db()
    assert row.working_hours == 6


@pytest.mark.parametrize('changes', [
    {'corrected_status': 'NOT_VALID'}, {'reason': '   '},
    {'corrected_check_out': '2025-04-30T08:00:00'},
    {'corrected_check_in': '2025-04-29T22:00:00'},
    {'corrected_check_out': '2025-04-30T13:00:00'},
    {'corrected_check_out': '2025-05-02T01:00:00'},
])
def test_invalid_proposals_do_not_write(team, changes):
    client, _, row = team
    assert submit(client, row, **changes).status_code == 400
    assert not AttendanceCorrection.objects.exists()


def test_missing_check_in_and_overnight_checkout(team):
    client, owner, row = team
    row.check_in = None
    row.check_out = START + timedelta(hours=17)
    row.working_hours = 0
    row.save()
    response = submit(client, row, corrected_check_in='2025-04-30T22:00:00', corrected_check_out=None)
    assert response.status_code == 201
    client.force_authenticate(owner)
    assert client.patch(URL + response.json()['id'] + '/approve/').status_code == 200
    row.refresh_from_db()
    assert row.working_hours == 4 and row.date == DAY


def test_correction_timestamps_use_one_company_timezone_and_preserve_instants(team):
    client, owner, row = team
    start = START.replace(microsecond=842000)
    end = (START + timedelta(hours=4)).replace(microsecond=125000)
    row.check_in = start
    row.check_out = end
    row.save(update_fields=['check_in', 'check_out', 'updated_at'])

    response = submit(client, row)
    assert response.status_code == 201
    payload = response.json()

    # Original and proposed values for the same instant must render identically.
    assert payload['original_check_in'] == payload['corrected_check_in']
    assert payload['original_check_in'].endswith('+05:30')
    assert payload['original_check_out'].endswith('+05:30')
    assert payload['corrected_check_out'].endswith('+05:30')
    assert parse_datetime(payload['original_check_in']).astimezone(timezone.utc) == start
    assert parse_datetime(payload['original_check_out']).astimezone(timezone.utc) == end
    assert parse_datetime(payload['corrected_check_out']).astimezone(timezone.utc) == START + timedelta(hours=8.5)

    detail = client.get(URL + payload['id'] + '/').json()
    listed = client.get(URL, {'status': 'PENDING'}).json()['results'][0]
    for view in (detail, listed):
        for key in ('original_check_in', 'original_check_out', 'corrected_check_in', 'corrected_check_out'):
            assert view[key] == payload[key]

    # Reject and re-submit the exact serialized output to verify full round-trip.
    client.force_authenticate(owner)
    rejected = client.patch(URL + payload['id'] + '/reject/').json()['data']
    assert rejected['original_check_in'] == payload['original_check_in']
    assert rejected['corrected_check_in'] == payload['corrected_check_in']
    assert rejected['corrected_check_out'] == payload['corrected_check_out']

    client.force_authenticate(row.employee.user)
    resubmitted = submit(
        client, row,
        corrected_check_in=detail['corrected_check_in'],
        corrected_check_out=detail['corrected_check_out'],
    )
    assert resubmitted.status_code == 201
    second = resubmitted.json()
    assert second['corrected_check_in'] == payload['original_check_in']
    assert second['corrected_check_out'] == payload['corrected_check_out']
    assert parse_datetime(second['corrected_check_in']).astimezone(timezone.utc) == start


@pytest.mark.parametrize(('zone', 'work_day', 'start', 'end', 'in_suffix', 'out_suffix', 'expected_hours'), [
    # Daytime in UTC, Kolkata, and DST / standard time in New York
    ('UTC', date(2025, 4, 30),
     datetime(2025, 4, 30, 9, 30, tzinfo=timezone.utc),
     datetime(2025, 4, 30, 17, 30, tzinfo=timezone.utc),
     'Z', 'Z', Decimal('8.00')),
    ('Asia/Kolkata', date(2025, 4, 30),
     datetime(2025, 4, 30, 3, 30, tzinfo=timezone.utc),
     datetime(2025, 4, 30, 11, 30, tzinfo=timezone.utc),
     '+05:30', '+05:30', Decimal('8.00')),
    ('America/New_York', date(2025, 4, 30),
     datetime(2025, 4, 30, 13, 30, tzinfo=timezone.utc),
     datetime(2025, 4, 30, 21, 30, tzinfo=timezone.utc),
     '-04:00', '-04:00', Decimal('8.00')),
    ('America/New_York', date(2025, 1, 15),
     datetime(2025, 1, 15, 14, 30, tzinfo=timezone.utc),
     datetime(2025, 1, 15, 22, 30, tzinfo=timezone.utc),
     '-05:00', '-05:00', Decimal('8.00')),
    # Overnight shifts across midnight in UTC, Kolkata, and both US DST transitions
    ('UTC', date(2025, 4, 30),
     datetime(2025, 4, 30, 22, 0, tzinfo=timezone.utc),
     datetime(2025, 5, 1, 6, 0, tzinfo=timezone.utc),
     'Z', 'Z', Decimal('8.00')),
    ('Asia/Kolkata', date(2025, 4, 30),
     datetime(2025, 4, 30, 16, 30, tzinfo=timezone.utc),  # 22:00 IST
     datetime(2025, 5, 1, 0, 30, tzinfo=timezone.utc),    # 06:00 IST
     '+05:30', '+05:30', Decimal('8.00')),
    ('America/New_York', date(2025, 3, 8),
     datetime(2025, 3, 9, 3, 0, tzinfo=timezone.utc),     # 22:00 EST (spring forward)
     datetime(2025, 3, 9, 10, 0, tzinfo=timezone.utc),    # 06:00 EDT
     '-05:00', '-04:00', Decimal('7.00')),
    ('America/New_York', date(2025, 11, 1),
     datetime(2025, 11, 2, 2, 0, tzinfo=timezone.utc),    # 22:00 EDT (fall back)
     datetime(2025, 11, 2, 11, 0, tzinfo=timezone.utc),   # 06:00 EST
     '-04:00', '-05:00', Decimal('9.00')),
])
def test_correction_timestamps_round_trip_zones_and_overnight_shifts(
    team, zone, work_day, start, end, in_suffix, out_suffix, expected_hours,
):
    client, owner, row = team
    row.business.timezone = zone
    row.business.save(update_fields=['timezone', 'updated_at'])
    row.date = work_day
    row.check_in = start
    row.check_out = start + timedelta(hours=1)
    row.working_hours = 1
    row.save(update_fields=['date', 'check_in', 'check_out', 'working_hours', 'updated_at'])

    response = submit(client, row, corrected_check_in=start.isoformat(), corrected_check_out=end.isoformat())
    assert response.status_code == 201
    payload = response.json()

    assert payload['original_check_in'] == payload['corrected_check_in']
    assert payload['original_check_in'].endswith(in_suffix)
    assert payload['corrected_check_out'].endswith(out_suffix)
    assert parse_datetime(payload['original_check_in']).astimezone(timezone.utc) == start
    assert parse_datetime(payload['corrected_check_in']).astimezone(timezone.utc) == start
    assert parse_datetime(payload['original_check_out']).astimezone(timezone.utc) == start + timedelta(hours=1)
    assert parse_datetime(payload['corrected_check_out']).astimezone(timezone.utc) == end

    # Round-trip the API output strings on a second submission after rejecting.
    client.force_authenticate(owner)
    assert client.patch(URL + payload['id'] + '/reject/').status_code == 200
    client.force_authenticate(row.employee.user)
    retried = submit(
        client, row,
        corrected_check_in=payload['corrected_check_in'],
        corrected_check_out=payload['corrected_check_out'],
    )
    assert retried.status_code == 201
    second = retried.json()
    assert second['corrected_check_in'] == payload['original_check_in']
    assert second['corrected_check_out'] == payload['corrected_check_out']

    client.force_authenticate(owner)
    approved = client.patch(URL + second['id'] + '/approve/')
    assert approved.status_code == 200
    data = approved.json()['data']
    assert data['original_check_in'] == payload['original_check_in']
    assert data['corrected_check_out'] == payload['corrected_check_out']
    row.refresh_from_db()
    assert row.check_in == start and row.check_out == end
    assert row.working_hours == expected_hours


def test_correction_timestamps_distinguish_dst_fallback_ambiguous_hour(team):
    client, _, row = team
    row.business.timezone = 'America/New_York'
    row.business.save(update_fields=['timezone', 'updated_at'])
    first_0130 = datetime(2025, 11, 2, 5, 30, tzinfo=timezone.utc)   # 01:30 EDT (-04:00)
    second_0130 = datetime(2025, 11, 2, 6, 30, tzinfo=timezone.utc)  # 01:30 EST (-05:00)
    row.date = date(2025, 11, 2)
    row.check_in = first_0130
    row.check_out = second_0130
    row.working_hours = 1
    row.save(update_fields=['date', 'check_in', 'check_out', 'working_hours', 'updated_at'])

    response = submit(client, row, corrected_status='HALF_DAY',
                      corrected_check_in=first_0130.isoformat(),
                      corrected_check_out=second_0130.isoformat())
    assert response.status_code == 201
    payload = response.json()
    assert payload['original_check_in'] == '2025-11-02T01:30:00-04:00'
    assert payload['original_check_out'] == '2025-11-02T01:30:00-05:00'
    assert payload['corrected_check_in'] == payload['original_check_in']
    assert payload['corrected_check_out'] == payload['original_check_out']


def test_scope_filters_and_privacy(team):
    client, owner, row = team
    other = Branch.objects.create(business=row.business, name='Other', code='B')
    manager = member(row.business, 'BRANCH_MANAGER', ['attendance.view', 'attendance.correct', 'attendance.approve'], other)
    response = submit(client, row)
    assert response.status_code == 201
    detail = URL + response.json()['id'] + '/'
    client.force_authenticate(manager)
    assert client.get(URL).json()['count'] == 0
    assert client.patch(detail + 'approve/').status_code == 404
    assert submit(client, row).status_code == 400
    client.force_authenticate(owner)
    pending = client.get(URL, {'status': 'PENDING', 'employee': row.employee_id})
    assert pending['Cache-Control'] == 'private, no-store'
    assert pending.json()['count'] == 1 and pending.json()['results'][0]['can_review']
    assert client.get(URL, {'status': 'REJECTED'}).json()['count'] == 0
    for key, value in [('status', 'unknown'), ('page_size', 201), ('branch', 'invalid')]:
        assert client.get(URL, {key: value}).status_code == 400


@pytest.mark.parametrize('state', ['locked', 'leave', 'approved_payroll'])
def test_protected_attendance_rechecked_at_approval(team, state):
    client, owner, row = team
    response = submit(client, row)
    assert response.status_code == 201
    if state == 'locked':
        row.is_locked = True
        row.save()
    elif state == 'leave':
        row.status = 'PAID_LEAVE'
        row.save()
    else:
        run = PayrollRun.objects.create(business=row.business, name='April', period_start=DAY, period_end=DAY)
        PayrollService.calculate_payroll_run(run)
        PayrollService.approve_and_lock(run, owner)
    client.force_authenticate(owner)
    detail = URL + response.json()['id'] + '/'
    assert client.patch(detail + 'approve/').status_code == 400
    assert AttendanceCorrection.objects.get().status == 'PENDING'
    assert client.patch(detail + 'reject/').status_code == 200
    assert submit(client, row).status_code == 400


def test_history_version_and_duplicate_request_indicator(team):
    client, owner, row = team
    history = '/api/v1/attendance/history/'
    def latest():
        return client.get(history, {'own': 'true'}).json()['results'][0]

    old = latest()
    assert old['status_code'] == 'PRESENT' and not old['pending_correction'] and not old['protected']
    row.working_hours = 6
    row.save()
    assert submit(client, row, expected_version=old['version']).status_code == 409
    assert not AttendanceCorrection.objects.exists()
    assert submit(client, row, expected_version=latest()['version']).status_code == 201
    assert latest()['pending_correction']
    run = PayrollRun.objects.create(business=row.business, name='April', period_start=DAY, period_end=DAY)
    PayrollService.calculate_payroll_run(run)
    PayrollService.approve_and_lock(run, owner)
    assert latest()['protected']


def test_request_list_query_count_and_scope(team):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    client, owner, row = team
    for i in range(12):
        AttendanceCorrection.objects.create(
            attendance=row, requested_by=row.employee.user, original_status='PRESENT',
            corrected_status='HALF_DAY', reason='Historical', status='REJECTED')
    client.force_authenticate(owner)
    for size in (1, 12):
        with CaptureQueriesContext(connection) as queries:
            response = client.get(URL, {'page_size': size, 'status': 'REJECTED'}).json()
        assert len(response['results']) == size
        assert all('bank_account_number' not in q['sql'] for q in queries)
        if size == 1:
            first = len(queries)
        else:
            assert len(queries) == first
    foreign = Business.objects.create(name='Other company')
    outsider = Employee.objects.create(business=foreign, first_name='Other', employee_code='B', joining_date=DAY)
    outside = AttendanceRecord.objects.create(business=foreign, employee=outsider, date=DAY)
    assert submit(client, outside).status_code == 400


def test_correction_schema():
    from django.urls import path, resolve
    from drf_spectacular.generators import SchemaGenerator
    from drf_spectacular.validation import validate_schema

    routes = [path(URL.lstrip('/'), resolve(URL).func)]
    for action in ['approve', 'reject']:
        routes.append(path(URL.lstrip('/') + '<uuid:pk>/' + action + '/',
                           resolve(URL + 'record/' + action + '/').func))
    schema = SchemaGenerator(patterns=routes).get_schema(public=True)
    validate_schema(schema)
    listing = schema['paths'][URL]['get']
    assert {'branch', 'employee', 'own', 'status', 'page_size'} <= {p['name'] for p in listing['parameters']}
    for route, methods in schema['paths'].items():
        if route != URL:
            operation = methods['patch']
            assert '409' in operation['responses']
            body = operation['responses']['200']['content']['application/json']['schema']
            if '$ref' in body:
                body = schema['components']['schemas'][body['$ref'].split('/')[-1]]
            assert 'data' in body['properties']


def test_attendance_cannot_move_or_delete_its_review_history(team):
    client, owner, row = team
    assert submit(client, row).status_code == 201
    client.force_authenticate(owner)
    detail = f'/api/v1/attendance/{row.pk}/'
    assert client.patch(detail, {'date': '2025-05-02'}).status_code == 400
    assert client.delete(detail).status_code == 400
    row.refresh_from_db()
    assert row.date == DAY and row.corrections.count() == 1


def test_half_day_uses_company_overtime_rules(team):
    client, owner, row = team
    company = row.business
    company.settings = {'payroll_policy': {'standard_daily_hours': 9}}
    company.save()
    proposal = submit(client, row, corrected_status='HALF_DAY', corrected_check_out='2025-04-30T14:00')
    assert proposal.status_code == 201
    client.force_authenticate(owner)
    assert client.patch(URL + proposal.json()['id'] + '/approve/').status_code == 200
    row.refresh_from_db()
    assert row.working_hours == 5 and row.overtime_hours == Decimal('0.50')
