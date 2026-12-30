from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from django.core import mail
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Invitation, Permission, Role, User, UserRole
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership

CREATE = '/api/v1/auth/invitations/create/'
LIST = '/api/v1/auth/invitations/'
ACCEPT = '/api/v1/auth/invitations/accept/'


def extract_token(message):
    for line in message.body.splitlines():
        if '/accept-invitation?token=' in line:
            return parse_qs(urlparse(line.strip()).query)['token'][0]
    raise AssertionError('Invitation link missing from email body')


@pytest.fixture
def inv_env(db):
    business = Business.objects.create(name='InviteCo')
    branch = Branch.objects.create(business=business, name='West', code='WEST')
    grants = ['employee.create', 'role.assign']
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'module': code.split('.')[0], 'name': code})
    owner_role, _ = Role.objects.get_or_create(code='BUSINESS_OWNER', is_system=True, defaults={'name': 'Owner'})
    staff_role, _ = Role.objects.get_or_create(code='BRANCH_MANAGER', is_system=True, defaults={'name': 'Branch Manager'})
    owner = User.objects.create_user(email='owner@inv.test', password='OwnerPassword!1', active_business=business)
    BusinessMembership.objects.create(user=owner, business=business, granted_permissions=grants, is_owner=True)
    UserRole.objects.create(user=owner, business=business, role=owner_role)
    client = APIClient()
    client.force_authenticate(owner)
    return client, business, branch, owner, staff_role


def test_invitation_delivered_once_and_joins_intended_company_and_branch(inv_env):
    client, business, branch, _, staff_role = inv_env

    payload = {
        'email': 'Joinee@Inv.test', 'first_name': 'Sam',
        'role_id': str(staff_role.pk), 'branch_id': str(branch.pk),
    }
    created = client.post(CREATE, payload, format='json')
    assert created.status_code == 201
    assert 'no-store' in created['Cache-Control']
    assert 'token' not in created.json()['data']
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == ['joinee@inv.test']
    token = extract_token(mail.outbox[0])

    # Duplicate pending invite (case-insensitive) rejected and sends no second email.
    dup = client.post(CREATE, {**payload, 'email': 'JOINEE@INV.TEST'}, format='json')
    assert dup.status_code == 400
    assert len(mail.outbox) == 1

    # Listing does not expose tokens and is marked private, no-store.
    listed = client.get(LIST)
    assert listed.status_code == 200
    assert 'no-store' in listed['Cache-Control']
    assert all('token' not in row for row in listed.json()['results'])

    # Accept joins the exact company, branch, and role; token cannot be reused.
    anon = APIClient()
    accepted = anon.post(ACCEPT, {
        'token': token, 'password': 'JoinPassword!234', 'password_confirm': 'JoinPassword!234',
    }, format='json')
    assert accepted.status_code == 200
    assert 'no-store' in accepted['Cache-Control']
    user = User.objects.get(email='joinee@inv.test')
    assert user.active_business == business
    assert BusinessMembership.objects.filter(user=user, business=business, is_owner=False).exists()
    assert UserRole.objects.filter(user=user, business=business, role=staff_role, branch=branch).exists()

    reused = anon.post(ACCEPT, {
        'token': token, 'password': 'JoinPassword!234', 'password_confirm': 'JoinPassword!234',
    }, format='json')
    assert reused.status_code == 404


def test_expired_invitation_fails_and_allows_reinvite(inv_env):
    client, business, branch, _, staff_role = inv_env
    client.post(CREATE, {
        'email': 'late@inv.test', 'role_id': str(staff_role.pk), 'branch_id': str(branch.pk),
    }, format='json')
    token = extract_token(mail.outbox[0])
    inv = Invitation.objects.get(email='late@inv.test')
    inv.expires_at = timezone.now() - timedelta(minutes=1)
    inv.save(update_fields=['expires_at'])

    anon = APIClient()
    expired = anon.post(ACCEPT, {
        'token': token, 'password': 'JoinPassword!234', 'password_confirm': 'JoinPassword!234',
    }, format='json')
    assert expired.status_code == 410
    inv.refresh_from_db()
    assert inv.status == Invitation.Status.EXPIRED
    assert not User.objects.filter(email='late@inv.test').exists()

    # Re-inviting after expiry succeeds and dispatches one fresh email.
    reinvite = client.post(CREATE, {
        'email': 'late@inv.test', 'role_id': str(staff_role.pk), 'branch_id': str(branch.pk),
    }, format='json')
    assert reinvite.status_code == 201
    assert len(mail.outbox) == 2


def test_accept_rechecks_inviter_grants_and_active_state(inv_env):
    client, business, branch, owner, staff_role = inv_env
    client.post(CREATE, {
        'email': 'revoked@inv.test', 'role_id': str(staff_role.pk), 'branch_id': str(branch.pk),
    }, format='json')
    token = extract_token(mail.outbox[0])

    # Revoke inviter's role.assign grant after invitation was sent.
    membership = BusinessMembership.objects.get(user=owner, business=business)
    membership.granted_permissions = ['employee.create']
    membership.save(update_fields=['granted_permissions'])

    anon = APIClient()
    denied = anon.post(ACCEPT, {
        'token': token, 'password': 'JoinPassword!234', 'password_confirm': 'JoinPassword!234',
    }, format='json')
    assert denied.status_code == 403
    assert not User.objects.filter(email='revoked@inv.test').exists()

    # Restore grant, then deactivate inviter -> still blocked.
    membership.granted_permissions = ['employee.create', 'role.assign']
    membership.save(update_fields=['granted_permissions'])
    owner.is_active = False
    owner.save(update_fields=['is_active'])
    assert anon.post(ACCEPT, {
        'token': token, 'password': 'JoinPassword!234', 'password_confirm': 'JoinPassword!234',
    }, format='json').status_code == 403
    assert not User.objects.filter(email='revoked@inv.test').exists()

    # Reactivate inviter, then deactivate company -> still blocked.
    owner.is_active = True
    owner.save(update_fields=['is_active'])
    business.is_active = False
    business.save(update_fields=['is_active'])
    assert anon.post(ACCEPT, {
        'token': token, 'password': 'JoinPassword!234', 'password_confirm': 'JoinPassword!234',
    }, format='json').status_code == 403
    assert not User.objects.filter(email='revoked@inv.test').exists()
