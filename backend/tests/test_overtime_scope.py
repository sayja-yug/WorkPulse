from datetime import date
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.attendance.models import OvertimeRecord
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun
from apps.payroll.services import PayrollService

URL = '/api/v1/attendance/overtime/'
DAY = date(2025, 5, 10)


def make_member(business, email, role_code, grants, branch=None):
    user = User.objects.create_user(email=email, active_business=business)
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'module': code.split('.')[0], 'name': code})
    BusinessMembership.objects.create(
        user=user, business=business, granted_permissions=grants, is_owner=role_code == 'BUSINESS_OWNER',
    )
    role, _ = Role.objects.get_or_create(code=role_code, is_system=True, defaults={'name': role_code})
    UserRole.objects.create(user=user, business=business, role=role, branch=branch)
    return user


@pytest.fixture
def ot_env(db):
    business = Business.objects.create(name='OvertimeCo')
    other_biz = Business.objects.create(name='OtherCo')
    branch_a = Branch.objects.create(business=business, name='A', code='A')
    branch_b = Branch.objects.create(business=business, name='B', code='B')

    owner = make_member(business, 'owner@ot.test', 'BUSINESS_OWNER', ['attendance.view', 'attendance.approve'])
    mgr_a = make_member(business, 'mgr@ot.test', 'BRANCH_MANAGER', ['attendance.view', 'attendance.approve'], branch=branch_a)
    staff_a_user = make_member(business, 'staffa@ot.test', 'EMPLOYEE', ['attendance.view'])
    staff_b_user = make_member(business, 'staffb@ot.test', 'EMPLOYEE', ['attendance.view'])

    emp_a = Employee.objects.create(
        business=business, user=staff_a_user, first_name='Alice', branch=branch_a,
        employee_code='A1', salary_type='HOURLY', joining_date=date(2025, 1, 1),
    )
    emp_b = Employee.objects.create(
        business=business, user=staff_b_user, first_name='Bob', branch=branch_b,
        employee_code='B1', salary_type='HOURLY', joining_date=date(2025, 1, 1),
    )
    emp_owner = Employee.objects.create(
        business=business, user=owner, first_name='Owner', branch=branch_a,
        employee_code='O1', salary_type='HOURLY', joining_date=date(2025, 1, 1),
    )
    foreign_emp = Employee.objects.create(
        business=other_biz, first_name='Foreign', employee_code='F1',
        salary_type='HOURLY', joining_date=date(2025, 1, 1),
    )
    EmployeeSalaryStructure.objects.create(
        business=business, employee=emp_a, base_salary=Decimal('200.00'),
        effective_from=date(2025, 1, 1), is_current=True,
    )

    client = APIClient()
    return client, business, owner, mgr_a, staff_a_user, emp_a, emp_b, emp_owner, foreign_emp


def test_overtime_visibility_scopes_to_authorized_workforce(ot_env):
    client, business, owner, mgr_a, staff_a_user, emp_a, emp_b, emp_owner, foreign_emp = ot_env
    ot_a = OvertimeRecord.objects.create(business=business, employee=emp_a, date=DAY, hours=Decimal('2.00'))
    ot_b = OvertimeRecord.objects.create(business=business, employee=emp_b, date=DAY, hours=Decimal('3.00'))
    OvertimeRecord.objects.create(business=foreign_emp.business, employee=foreign_emp, date=DAY, hours=Decimal('4.00'))

    client.force_authenticate(owner)
    res = client.get(URL)
    assert res.status_code == 200
    assert 'no-store' in res['Cache-Control']
    assert {r['id'] for r in res.json()['results']} == {str(ot_a.pk), str(ot_b.pk)}

    client.force_authenticate(mgr_a)
    assert {r['id'] for r in client.get(URL).json()['results']} == {str(ot_a.pk)}
    assert client.get(f'{URL}{ot_b.pk}/').status_code == 404

    client.force_authenticate(staff_a_user)
    assert {r['id'] for r in client.get(URL).json()['results']} == {str(ot_a.pk)}
    assert client.get(f'{URL}{ot_b.pk}/').status_code == 404


def test_server_owns_review_metadata_and_repeated_decision_cannot_change_pay(ot_env):
    client, business, owner, mgr_a, _, emp_a, emp_b, emp_owner, foreign_emp = ot_env
    client.force_authenticate(mgr_a)

    # Spoofed review metadata and amount are ignored on create.
    created = client.post(URL, {
        'employee': str(emp_a.pk), 'date': DAY.isoformat(), 'hours': '2.00', 'rate_multiplier': '1.50',
        'status': 'APPROVED', 'amount': '99999.00', 'approved_by': str(owner.pk),
        'approved_at': '2025-05-01T00:00:00Z',
    }, format='json')
    assert created.status_code == 201
    ot_id = created.json()['id']
    row = OvertimeRecord.objects.get(pk=ot_id)
    assert row.status == 'PENDING' and row.amount is None and row.approved_by is None and row.approved_at is None

    # Cannot reassign to another employee or target out-of-scope / foreign employee.
    assert client.patch(f'{URL}{ot_id}/', {'employee': str(emp_b.pk)}, format='json').status_code == 400
    assert client.post(URL, {
        'employee': str(emp_b.pk), 'date': DAY.isoformat(), 'hours': '1.00',
    }, format='json').status_code == 400
    assert client.post(URL, {
        'employee': str(foreign_emp.pk), 'date': DAY.isoformat(), 'hours': '1.00',
    }, format='json').status_code == 400

    # Approve once: server sets status, reviewer, timestamp, and computes amount (2h * 200 * 1.5 = 600.00).
    approved = client.patch(f'{URL}{ot_id}/approve/', {}, format='json')
    assert approved.status_code == 200
    data = approved.json()['data']
    assert data['status'] == 'APPROVED'
    assert data['approved_by'] == str(mgr_a.pk)
    assert data['approved_at'] is not None
    assert Decimal(str(data['amount'])) == Decimal('600.00')
    first_approved_at = data['approved_at']

    # Repeated approve, reject, update, and delete are all blocked with 409; pay stays unchanged.
    client.force_authenticate(owner)
    assert client.patch(f'{URL}{ot_id}/approve/', {}, format='json').status_code == 409
    assert client.patch(f'{URL}{ot_id}/reject/', {}, format='json').status_code == 409
    assert client.patch(f'{URL}{ot_id}/', {'hours': '8.00'}, format='json').status_code == 409
    assert client.delete(f'{URL}{ot_id}/').status_code == 409
    row.refresh_from_db()
    assert row.status == 'APPROVED' and row.amount == Decimal('600.00')
    assert row.approved_by == mgr_a and row.approved_at.isoformat().startswith(first_approved_at[:19])

    # Self-review is blocked.
    own_ot = OvertimeRecord.objects.create(business=business, employee=emp_owner, date=DAY, hours=Decimal('1.00'))
    assert client.patch(f'{URL}{own_ot.pk}/approve/', {}, format='json').status_code == 403
    assert client.patch(f'{URL}{own_ot.pk}/reject/', {}, format='json').status_code == 403


def test_overtime_validation_filters_and_closed_period_protection(ot_env):
    client, business, owner, _, _, emp_a, _, _, _ = ot_env
    client.force_authenticate(owner)

    for payload, field in [
        ({'employee': str(emp_a.pk), 'date': DAY.isoformat(), 'hours': '0'}, 'hours'),
        ({'employee': str(emp_a.pk), 'date': DAY.isoformat(), 'hours': '25'}, 'hours'),
        ({'employee': str(emp_a.pk), 'date': DAY.isoformat(), 'hours': '2', 'rate_multiplier': '6'}, 'rate_multiplier'),
    ]:
        res = client.post(URL, payload, format='json')
        assert res.status_code == 400
        assert field in res.json()['error']['details']

    for params, field in [
        ({'status': 'BOGUS'}, 'status'),
        ({'branch': 'bad-uuid'}, 'branch'),
        ({'page_size': '999'}, 'page_size'),
    ]:
        res = client.get(URL, params)
        assert res.status_code == 400
        assert field in res.json()['error']['details']

    # Closed period blocks create and approve; REVIEW run moves back to DRAFT on approval.
    run = PayrollRun.objects.create(
        business=business, name='May 2025', period_start=date(2025, 5, 1), period_end=date(2025, 5, 31),
    )
    PayrollService.calculate_payroll_run(run)
    assert run.status == PayrollRun.Status.REVIEW

    pending = OvertimeRecord.objects.create(business=business, employee=emp_a, date=DAY, hours=Decimal('2.00'))
    assert client.patch(f'{URL}{pending.pk}/approve/', {}, format='json').status_code == 200
    run.refresh_from_db()
    assert run.status == PayrollRun.Status.DRAFT

    PayrollService.calculate_payroll_run(run)
    PayrollService.approve_and_lock(run, owner)
    assert client.post(URL, {
        'employee': str(emp_a.pk), 'date': DAY.isoformat(), 'hours': '1.00',
    }, format='json').status_code == 400
    pending2 = OvertimeRecord.objects.create(business=business, employee=emp_a, date=DAY, hours=Decimal('1.00'))
    assert client.patch(f'{URL}{pending2.pk}/approve/', {}, format='json').status_code == 400
