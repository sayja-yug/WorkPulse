import secrets

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import Role, User, UserRole, UserSession
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership

AUTH = '/api/v1/auth/'


@pytest.fixture
def workspace(db):
    a = Business.objects.create(name='Alpha')
    b = Business.objects.create(name='Beta')
    disabled = Business.objects.create(name='Closed', is_active=False)
    user = User.objects.create_user(email='staff@example.test', active_business=a)
    for business in (a, b, disabled):
        BusinessMembership.objects.create(business=business, user=user, granted_permissions=[])
    for business, code in [(a, 'EMPLOYEE'), (b, 'BRANCH_MANAGER')]:
        branch = Branch.objects.create(business=business, code='HQ', name=business.name)
        role, _ = Role.objects.get_or_create(code=code, is_system=True, defaults={'name': code})
        UserRole.objects.create(user=user, role=role, branch=branch, business=business)
    client = APIClient()
    client.force_authenticate(user)
    return client, user, a, b, disabled


def test_selected_company_is_consistent_and_switch_rejects_inactive(workspace):
    client, user, a, b, disabled = workspace
    url = AUTH + 'me/'
    preview = client.get(url + '?include=session', HTTP_X_BUSINESS_ID=str(b.pk))
    data = preview.json()['data']
    assert data['user']['role'] == data['roles'][0] == 'BRANCH_MANAGER'
    assert data['user']['active_business'] == data['active_business_id'] == str(b.pk)
    assert data['user']['assigned_branch'] == data['assigned_branch']
    assert data['user']['branch_name'] == 'Beta'
    assert 'no-store' in preview['Cache-Control']
    user.refresh_from_db()
    assert user.active_business == a
    switch = url + 'switch-business/'
    for target in [disabled, Business.objects.create(name='Other')]:
        assert client.post(switch, {'business_id': target.pk}, format='json').status_code == 404
    user.refresh_from_db()
    assert user.active_business == a
    result = client.post(switch, {'business_id': b.pk}, format='json')
    assert result.status_code == 200
    assert result.json()['data']['assigned_branch'] == data['assigned_branch']
    assert result.json()['data']['user']['role'] == 'BRANCH_MANAGER'
    assert client.get(url + '?include=session').json()['data']['active_business_id'] == str(b.pk)


def test_unavailable_membership_does_not_leak_another_role(workspace):
    client, user, a, b, _ = workspace
    user.business_memberships.update(is_active=False)
    data = client.get(AUTH + 'me/?include=session').json()['data']
    assert data['active_business_id'] is None and data['roles'] == []
    assert data['user']['active_business'] is None and data['user']['branch_name'] is None
    assert data['user']['role'] == 'EMPLOYEE'


def test_active_company_list_constant_query_count(workspace):
    client, user, a, b, _ = workspace
    url = AUTH + 'me/businesses/'
    with CaptureQueriesContext(connection) as small:
        response = client.get(url)
    rows = response.json()['data']
    assert [r['name'] for r in rows] == ['Alpha', 'Beta']
    assert rows[1]['roles'][0]['code'] == 'BRANCH_MANAGER'
    for i in range(10):
        BusinessMembership.objects.create(business=Business.objects.create(name=f'company-{i}'), user=user)
    with CaptureQueriesContext(connection) as large:
        response = client.get(url)
    assert len(response.json()['data']) == 12
    assert len(large) == len(small) <= 8
    assert 'no-store' in response['Cache-Control']


def test_login_validates_company_before_tokens_and_returns_session(workspace):
    _, user, a, b, disabled = workspace
    client = APIClient()
    password = secrets.token_urlsafe(22)
    user.set_password(password)
    user.save()
    login = AUTH + 'login/?include=session'
    payload = {'email': user.email, 'password': password}
    for invalid in [disabled.pk, 'bad-id', 'PLATFORM_ADMIN', Business.objects.create(name='Outside').pk]:
        result = client.post(login, dict(payload, business_id=invalid), format='json')
        assert result.status_code == 400
    user.refresh_from_db()
    assert user.last_login is None and user.active_business == a
    assert not OutstandingToken.objects.filter(user=user).exists()
    assert not UserSession.objects.filter(user=user).exists()
    response = client.post(login, dict(payload, business_id=b.pk), format='json')
    assert response.status_code == 200 and 'no-store' in response['Cache-Control']
    data = response.json()['data']
    assert data['user']['branch_name'] == 'Beta'
    assert data['roles'] == ['BRANCH_MANAGER'] and data['permissions'] == []
    assert len(data['businesses']) == 2
    assert data['active_business_id'] == AccessToken(data['access'])['active_business_id'] == str(b.pk)
    assert UserSession.objects.filter(user=user).count() == 1
    token_url = AUTH + 'token/refresh/'
    rotated = client.post(token_url, {'refresh': data['refresh']}, format='json')
    assert rotated.status_code == 200 and 'no-store' in rotated['Cache-Control']
    tokens = rotated.json()
    assert tokens['refresh'] != data['refresh']
    client.credentials(HTTP_AUTHORIZATION='Bearer ' + tokens['access'])
    assert client.post(AUTH + 'logout/', {'refresh': tokens['refresh']}, format='json').status_code == 200
    client.credentials()
    assert client.post(token_url, {'refresh': tokens['refresh']}, format='json').status_code == 401


def test_legacy_login_and_role_priority(workspace):
    _, user, a, _, _ = workspace
    password = secrets.token_urlsafe(22)
    user.set_password(password)
    user.save()
    owner, _ = Role.objects.get_or_create(code='BUSINESS_OWNER', is_system=True, defaults={'name': 'Owner'})
    UserRole.objects.create(user=user, business=a, role=owner)
    client = APIClient()
    login = client.post(AUTH + 'login/', {'email': user.email, 'password': password}, format='json')
    assert login.status_code == 200
    data = login.json()['data']
    assert {'access', 'refresh', 'user', 'active_business_id'} <= data.keys()
    assert 'businesses' not in data
    assert data['active_business_id'] == str(a.pk)
    assert data['user']['role'] == 'BUSINESS_OWNER'
    client.credentials(HTTP_AUTHORIZATION='Bearer ' + data['access'])
    profile = client.get(AUTH + 'me/').json()['data']
    assert profile['id'] == str(user.pk) and 'businesses' not in profile
    assert client.get(AUTH + 'me/?include=session').json()['data']['roles'] == ['BUSINESS_OWNER', 'EMPLOYEE']


def test_session_schema():
    from django.urls import path, resolve
    from drf_spectacular.generators import SchemaGenerator
    from drf_spectacular.validation import validate_schema

    routes = [AUTH + suffix for suffix in ('login/', 'me/', 'me/switch-business/')]
    patterns = [path(url.lstrip('/'), resolve(url).func) for url in routes]
    schema = SchemaGenerator(patterns=patterns).get_schema(public=True)
    validate_schema(schema)
    for url, method in zip(routes, ('post', 'get', 'post')):
        operation = schema['paths'][url][method]
        if url != routes[-1]:
            assert 'include' in {p['name'] for p in operation['parameters']}
        body = operation['responses']['200']['content']['application/json']['schema']
        assert 'data' in body['properties']
