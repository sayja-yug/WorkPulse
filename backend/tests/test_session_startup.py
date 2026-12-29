from unittest.mock import patch

import pytest
from django.db import OperationalError
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership


@pytest.mark.django_db
def test_session_selects_only_active_memberships_and_keeps_query_count_fixed(django_assert_max_num_queries):
    first = Business.objects.create(name='First company')
    second = Business.objects.create(name='Second company', timezone='America/New_York')
    outsider = Business.objects.create(name='Outside company')
    inactive = Business.objects.create(name='Inactive company', is_active=False)
    user = User.objects.create_user(email='session@example.test', active_business=first)
    for company in (first, second, inactive):
        BusinessMembership.objects.create(user=user, business=company, granted_permissions=[])

    branch = Branch.objects.create(business=second, name='Second branch', code='SECOND')
    role, _ = Role.objects.get_or_create(code='BRANCH_MANAGER', is_system=True, defaults={'name': 'Branch manager'})
    UserRole.objects.create(user=user, business=second, role=role, branch=branch)
    permission, _ = Permission.objects.get_or_create(
        code='attendance.view', defaults={'name': 'Attendance view', 'module': 'attendance'},
    )
    BusinessMembership.objects.filter(business=second, user=user).update(granted_permissions=[permission.code])

    client = APIClient()
    client.force_authenticate(user)
    url = '/api/v1/auth/me/'
    assert 'businesses' not in client.get(url).data['data']

    with django_assert_max_num_queries(12):
        response = client.get(url, {'include': 'session'}, HTTP_X_BUSINESS_ID=str(second.pk))
    data = response.json()['data']
    assert response.status_code == 200
    assert data['active_business_id'] == str(second.pk)
    assert data['businesses'][1]['timezone'] == 'America/New_York'
    assert data['roles'] == ['BRANCH_MANAGER']
    assert data['permissions'] == ['attendance.view']
    assert data['assigned_branch']['id'] == str(branch.pk)
    assert [company['id'] for company in data['businesses']] == [str(first.pk), str(second.pk)]

    for index in range(10):
        company = Business.objects.create(name=f'Additional company {index}')
        BusinessMembership.objects.create(user=user, business=company)
    with django_assert_max_num_queries(12):
        response = client.get(url, {'include': 'session'}, HTTP_X_BUSINESS_ID=str(outsider.pk))
    assert response.json()['data']['active_business_id'] == str(first.pk)
    assert response.json()['data']['permissions'] == []


@pytest.mark.django_db
def test_readiness_probes_database_and_reports_failure():
    client = APIClient()
    url = '/api/v1/health/'
    response = client.get(url)
    assert response.status_code == 200
    assert response.json()['database'] == 'connected'
    assert response.json()['database_check_ms'] >= 0
    assert 'database_host' not in response.json()

    with patch('common.views.connection.cursor', side_effect=OperationalError('unreachable')):
        response = client.get(url)
    assert response.status_code == 503
    assert response.json()['database'] == 'disconnected'
