from datetime import date

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.attendance.models import Holiday
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee

URL = '/api/v1/attendance/holidays/'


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
def setup_holidays(db):
    business = Business.objects.create(name='HolidayCo')
    other_biz = Business.objects.create(name='OtherCo')
    branch_a = Branch.objects.create(business=business, name='Branch A', code='A')
    branch_b = Branch.objects.create(business=business, name='Branch B', code='B')
    other_branch = Branch.objects.create(business=other_biz, name='Foreign', code='F')

    owner = make_member(business, 'owner@hol.test', 'BUSINESS_OWNER', ['attendance.view', 'attendance.mark'])
    manager_a = make_member(business, 'mgr@hol.test', 'BRANCH_MANAGER', ['attendance.view', 'attendance.mark'], branch=branch_a)
    staff_a = make_member(business, 'staff@hol.test', 'EMPLOYEE', ['attendance.view'])
    Employee.objects.create(
        business=business, user=staff_a, first_name='Staff', branch=branch_a,
        employee_code='S1', joining_date=date(2025, 1, 1),
    )

    company_hol = Holiday.objects.create(business=business, name='Republic Day', date=date(2025, 1, 26), type='PUBLIC')
    hol_a = Holiday.objects.create(business=business, branch=branch_a, name='Branch A Day', date=date(2025, 3, 10), type='COMPANY')
    hol_b = Holiday.objects.create(business=business, branch=branch_b, name='Branch B Day', date=date(2025, 4, 10), type='COMPANY')
    Holiday.objects.create(business=other_biz, branch=other_branch, name='Foreign Day', date=date(2025, 5, 1), type='PUBLIC')

    client = APIClient()
    return client, owner, manager_a, staff_a, branch_a, branch_b, other_branch, company_hol, hol_a, hol_b


def test_holiday_visibility_scopes_to_company_and_permitted_branches(setup_holidays):
    client, owner, manager_a, staff_a, branch_a, branch_b, _, company_hol, hol_a, hol_b = setup_holidays

    client.force_authenticate(owner)
    owner_res = client.get(URL)
    assert owner_res.status_code == 200
    assert 'no-store' in owner_res['Cache-Control']
    assert {r['id'] for r in owner_res.json()['results']} == {str(company_hol.pk), str(hol_a.pk), str(hol_b.pk)}

    # Owner filtering by branch A keeps company-wide holidays visible.
    filtered = client.get(URL, {'branch': str(branch_a.pk)})
    assert filtered.status_code == 200
    assert {r['id'] for r in filtered.json()['results']} == {str(company_hol.pk), str(hol_a.pk)}

    # Branch manager and employee see company-wide + branch A, never branch B or foreign company.
    for user in (manager_a, staff_a):
        client.force_authenticate(user)
        res = client.get(URL)
        assert res.status_code == 200
        assert {r['id'] for r in res.json()['results']} == {str(company_hol.pk), str(hol_a.pk)}


def test_restricted_user_cannot_change_company_wide_or_other_branch_holidays(setup_holidays):
    client, owner, manager_a, _, branch_a, branch_b, other_branch, company_hol, hol_a, hol_b = setup_holidays

    client.force_authenticate(manager_a)
    # Allowed: manage own branch holiday
    created = client.post(URL, {
        'branch': str(branch_a.pk), 'name': 'Local Fair', 'date': '2025-08-15', 'type': 'OPTIONAL',
    }, format='json')
    assert created.status_code == 201
    assert client.patch(f'{URL}{hol_a.pk}/', {'name': 'Branch A Annual'}, format='json').status_code == 200

    # Denied: create company-wide or other-branch holiday
    assert client.post(URL, {
        'branch': None, 'name': 'Global Off', 'date': '2025-09-01', 'type': 'COMPANY',
    }, format='json').status_code == 403
    assert client.post(URL, {
        'branch': str(branch_b.pk), 'name': 'Other Branch Off', 'date': '2025-09-02', 'type': 'COMPANY',
    }, format='json').status_code == 403

    # Denied: modify/delete company-wide holiday
    assert client.patch(f'{URL}{company_hol.pk}/', {'name': 'Hijacked'}, format='json').status_code == 403
    assert client.delete(f'{URL}{company_hol.pk}/').status_code == 403

    # Hidden/denied: modify/delete other branch holiday
    assert client.patch(f'{URL}{hol_b.pk}/', {'name': 'Hijacked'}, format='json').status_code == 404
    assert client.delete(f'{URL}{hol_b.pk}/').status_code == 404

    # Denied: promote own branch holiday to company-wide or move to branch B
    assert client.patch(f'{URL}{hol_a.pk}/', {'branch': None}, format='json').status_code == 403
    assert client.patch(f'{URL}{hol_a.pk}/', {'branch': str(branch_b.pk)}, format='json').status_code == 403

    # Allowed: delete own newly created branch holiday
    assert client.delete(f'{URL}{created.json()["id"]}/').status_code == 204

    # Owner cannot target a foreign company's branch
    client.force_authenticate(owner)
    foreign = client.post(URL, {
        'branch': str(other_branch.pk), 'name': 'Cross Tenant', 'date': '2025-10-01', 'type': 'PUBLIC',
    }, format='json')
    assert foreign.status_code == 400
    assert 'branch' in str(foreign.json())


def test_duplicate_names_blank_names_and_invalid_filters_return_field_errors(setup_holidays):
    client, owner, manager_a, _, branch_a, branch_b, _, company_hol, hol_a, _ = setup_holidays
    client.force_authenticate(owner)

    # Duplicate name (case-insensitive & padded whitespace) on same date
    dup = client.post(URL, {
        'name': '  republic day  ', 'date': '2025-01-26', 'type': 'PUBLIC',
    }, format='json')
    assert dup.status_code == 400
    assert 'name' in dup.json()['error']['details']

    # Blank name
    blank = client.post(URL, {'name': '   ', 'date': '2025-11-01', 'type': 'PUBLIC'}, format='json')
    assert blank.status_code == 400
    assert 'name' in blank.json()['error']['details']

    # Updating a holiday to another holiday's name/date fails cleanly; keeping its own succeeds.
    clash = client.patch(f'{URL}{hol_a.pk}/', {'name': 'Republic Day', 'date': '2025-01-26'}, format='json')
    assert clash.status_code == 400
    assert 'name' in clash.json()['error']['details']
    assert client.patch(f'{URL}{company_hol.pk}/', {'name': 'Republic Day', 'is_optional': True}, format='json').status_code == 200

    # Invalid filters return field errors
    for params, expected_field in [
        ({'branch': 'not-a-uuid'}, 'branch'),
        ({'type': 'INVALID'}, 'type'),
        ({'is_active': 'maybe'}, 'is_active'),
        ({'page_size': '500'}, 'page_size'),
    ]:
        res = client.get(URL, params)
        assert res.status_code == 400
        assert expected_field in res.json()['error']['details']

    # Restricted user filtering by another branch gets 403
    client.force_authenticate(manager_a)
    assert client.get(URL, {'branch': str(branch_b.pk)}).status_code == 403
