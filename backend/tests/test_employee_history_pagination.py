from datetime import date, timedelta

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee, EmploymentHistory


@pytest.mark.django_db
def test_employee_history_supports_optional_pagination_and_preserves_legacy_shape():
    business = Business.objects.create(name='HistCo')
    owner = User.objects.create_user(email='owner@hist.test', active_business=business)
    Permission.objects.get_or_create(code='employee.view', defaults={'module': 'employee', 'name': 'View'})
    BusinessMembership.objects.create(user=owner, business=business, granted_permissions=['employee.view'], is_owner=True)
    role, _ = Role.objects.get_or_create(code='BUSINESS_OWNER', is_system=True, defaults={'name': 'Owner'})
    UserRole.objects.create(user=owner, business=business, role=role)

    emp = Employee.objects.create(
        business=business, first_name='Neha', employee_code='H1', joining_date=date(2025, 1, 1),
    )
    EmploymentHistory.objects.bulk_create([
        EmploymentHistory(
            employee=emp, change_type='PROMOTION',
            effective_date=date(2025, 1, 1) + timedelta(days=i), notes=f'Event {i}',
        )
        for i in range(25)
    ])

    client = APIClient()
    client.force_authenticate(owner)
    url = f'/api/v1/employees/{emp.pk}/history/'

    # Legacy shape without page/page_size keeps all rows in data.
    legacy = client.get(url)
    assert legacy.status_code == 200
    assert legacy.json()['success'] is True
    assert len(legacy.json()['data']) == 25
    assert 'count' not in legacy.json()

    # Paginated shape returns page 1 and page 2 with exact counts.
    p1 = client.get(url, {'page': 1, 'page_size': 20})
    p2 = client.get(url, {'page': 2, 'page_size': 20})
    assert p1.status_code == 200 and p2.status_code == 200
    assert p1.json()['count'] == 25 and len(p1.json()['data']) == 20 and p1.json()['next']
    assert p2.json()['count'] == 25 and len(p2.json()['data']) == 5 and p2.json()['previous']
    ids1 = {row['id'] for row in p1.json()['data']}
    ids2 = {row['id'] for row in p2.json()['data']}
    assert ids1.isdisjoint(ids2) and len(ids1 | ids2) == 25

    # Invalid pagination parameters return field error 400.
    assert client.get(url, {'page_size': 500}).status_code == 400
    assert client.get(url, {'page': 0}).status_code == 400
