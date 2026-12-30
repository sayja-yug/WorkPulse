from datetime import date

import pytest
from drf_spectacular.generators import SchemaGenerator
from drf_spectacular.validation import validate_schema
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee, EmploymentHistory
from apps.expenses.models import ExpenseCategory


@pytest.mark.django_db
def test_full_openapi_schema_generates_and_validates():
    schema = SchemaGenerator().get_schema(public=True)
    validate_schema(schema)
    paths = schema['paths']
    assert '/api/v1/health/' in paths
    assert '/health/' in paths
    assert '/api/v1/auth/login/' in paths
    assert '/auth/login/' in paths
    assert '/api/v1/auth/password/forgot/' in paths
    assert '/api/v1/auth/password/reset/' in paths
    assert '/api/v1/auth/invitations/create/' in paths
    assert '/api/v1/auth/invitations/accept/' in paths
    assert '/api/v1/attendance/corrections/' in paths
    assert '/api/v1/attendance/holidays/' in paths
    assert '/api/v1/attendance/overtime/' in paths
    assert '/api/v1/expenses/transactions/{id}/reverse/' in paths
    assert '/api/v1/payroll/payments/' in paths
    # Payment endpoint must be read-only (no POST/PUT/PATCH/DELETE).
    assert set(paths['/api/v1/payroll/payments/'].keys()) == {'get'}
    assert set(paths['/api/v1/payroll/payments/{id}/'].keys()) == {'get'}


@pytest.mark.django_db
def test_web_mobile_and_legacy_response_contracts():
    business = Business.objects.create(name='ContractCo', timezone='Asia/Kolkata')
    grants = [
        'employee.view', 'attendance.view', 'expense.view', 'expense.create',
        'report.view', 'role.view', 'role.assign',
    ]
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'module': code.split('.')[0], 'name': code})
    role, _ = Role.objects.get_or_create(code='BUSINESS_OWNER', is_system=True, defaults={'name': 'Owner'})
    owner = User.objects.create_user(
        email='owner@contract.test', password='ContractPassword!1', active_business=business,
    )
    BusinessMembership.objects.create(user=owner, business=business, granted_permissions=grants, is_owner=True)
    UserRole.objects.create(user=owner, business=business, role=role)
    emp = Employee.objects.create(
        business=business, user=owner, first_name='Owner', employee_code='C1', joining_date=date(2025, 1, 1),
    )
    EmploymentHistory.objects.create(
        employee=emp, change_type='JOINED', effective_date=date(2025, 1, 1), notes='Joined',
    )
    category = ExpenseCategory.objects.create(business=business, name='Ops', code='OPS', type='EXPENSE')

    client = APIClient()

    # Legacy health endpoint
    health = client.get('/health/')
    assert health.status_code == 200 and health.json()['status'] == 'healthy'

    # Legacy unprefixed auth login vs v1 mobile login vs v1 web login (?include=session)
    creds = {'email': owner.email, 'password': 'ContractPassword!1'}
    legacy_login = client.post('/auth/login/', creds, format='json').json()
    assert legacy_login['success'] is True and 'access' in legacy_login['data']

    mobile_login = client.post('/api/v1/auth/login/', creds, format='json').json()
    assert mobile_login['success'] is True and 'access' in mobile_login['data']
    assert 'permissions' not in mobile_login['data']

    web_login = client.post('/api/v1/auth/login/?include=session', creds, format='json').json()
    assert web_login['success'] is True
    assert {'access', 'refresh', 'user', 'permissions', 'active_business_id'} <= set(web_login['data'])

    client.force_authenticate(owner)

    # Mobile/legacy array vs web paginated member-grants contract
    unpaged_grants = client.get('/api/v1/auth/member-grants/').json()
    assert isinstance(unpaged_grants['data'], list) and 'count' not in unpaged_grants
    paged_grants = client.get('/api/v1/auth/member-grants/', {'page': 1, 'page_size': 20}).json()
    assert isinstance(paged_grants['data'], list) and 'count' in paged_grants

    # Legacy unpaged vs web paginated employee history contract
    unpaged_hist = client.get(f'/api/v1/employees/{emp.pk}/history/').json()
    assert unpaged_hist['success'] is True and isinstance(unpaged_hist['data'], list) and 'count' not in unpaged_hist
    paged_hist = client.get(f'/api/v1/employees/{emp.pk}/history/', {'page': 1, 'page_size': 20}).json()
    assert paged_hist['success'] is True and paged_hist['count'] == 1 and isinstance(paged_hist['data'], list)

    # Legacy cash POST on /api/v1/expenses/ returns {success, data}
    legacy_cash = client.post('/api/v1/expenses/', {
        'type': 'CASH_IN', 'amount': '100.00', 'date': '2025-11-01',
        'description': 'Seed', 'category': str(category.pk),
    }, format='json')
    assert legacy_cash.status_code == 201 and legacy_cash.json()['success'] is True

    # v1 overview & ledger response shapes
    overview = client.get('/api/v1/reports/overview/', {'month': '2025-11'}).json()
    assert overview['success'] is True and 'financials' in overview['data']
    ledger = client.get('/api/v1/expenses/ledger/', {'month': '2025-11'}).json()
    assert {'count', 'next', 'previous', 'results', 'financials'} <= set(ledger)
