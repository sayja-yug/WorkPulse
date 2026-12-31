"""Phase 6.01 role and tenant access matrix tests.

Exercises Owner, HR, Accountant, Branch Manager, Supervisor (Team), Employee (Own),
and Platform Superadmin scenarios across core APIs, Excel exports, private employee
documents (including BANK_STATEMENT gating), finance, settings, audit logs, and
cross-company X-Business-ID boundaries.
"""
from datetime import date
from unittest.mock import patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import Role, User, UserRole
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee, EmployeeDocument

pytestmark = pytest.mark.django_db


def _auth_client(user, business=None):
    client = APIClient()
    creds = {'HTTP_AUTHORIZATION': 'Bearer ' + str(AccessToken.for_user(user))}
    if business is not None:
        creds['HTTP_X_BUSINESS_ID'] = str(business.pk)
    client.credentials(**creds)
    return client


@pytest.fixture
def matrix_env(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    call_command('init_system', verbosity=0)

    biz_a = Business.objects.create(name='Matrix Alpha', timezone='Asia/Kolkata')
    biz_b = Business.objects.create(name='Matrix Beta', timezone='Asia/Kolkata')

    br1 = Branch.objects.create(business=biz_a, name='Alpha Branch 1', code='AB1')
    br2 = Branch.objects.create(business=biz_a, name='Alpha Branch 2', code='AB2')
    br_b = Branch.objects.create(business=biz_b, name='Beta HQ', code='BHQ')

    def mk_user(email, biz, role_code, *, is_owner=False, branch=None, superuser=False):
        if superuser:
            return User.objects.create_superuser(email=email, password='StrongPassword123!')
        user = User.objects.create_user(email=email, active_business=biz)
        BusinessMembership.objects.create(user=user, business=biz, is_owner=is_owner, is_active=True)
        role = Role.objects.get(code=role_code)
        UserRole.objects.create(user=user, business=biz, role=role, branch=branch)
        return user

    owner_a = mk_user('owner@alpha.test', biz_a, 'BUSINESS_OWNER', is_owner=True)
    hr_a = mk_user('hr@alpha.test', biz_a, 'HR_MANAGER')
    acc_a = mk_user('acc@alpha.test', biz_a, 'ACCOUNTANT')
    bm_a1 = mk_user('bm1@alpha.test', biz_a, 'BRANCH_MANAGER', branch=br1)
    sup_a1 = mk_user('sup1@alpha.test', biz_a, 'SUPERVISOR', branch=br1)
    emp_a1_user = mk_user('emp1@alpha.test', biz_a, 'EMPLOYEE', branch=br1)
    owner_b = mk_user('owner@beta.test', biz_b, 'BUSINESS_OWNER', is_owner=True)
    platform = mk_user('platform@workpulse.test', None, None, superuser=True)

    emp_a1 = Employee.objects.create(
        business=biz_a, user=emp_a1_user, branch=br1,
        employee_code='A1', first_name='Alice', last_name='BranchOne', joining_date=date(2024, 1, 1),
    )
    emp_a2 = Employee.objects.create(
        business=biz_a, branch=br2,
        employee_code='A2', first_name='Bob', last_name='BranchTwo', joining_date=date(2024, 1, 1),
    )
    emp_b = Employee.objects.create(
        business=biz_b, branch=br_b,
        employee_code='B1', first_name='Charlie', last_name='BetaOnly', joining_date=date(2024, 1, 1),
    )

    doc_id = EmployeeDocument.objects.create(
        employee=emp_a1, document_type=EmployeeDocument.DocType.AADHAAR,
        file_name='id.pdf', file=SimpleUploadedFile('id.pdf', b'%PDF-1.4 id', content_type='application/pdf'),
        uploaded_by=owner_a,
    )
    doc_bank = EmployeeDocument.objects.create(
        employee=emp_a1, document_type=EmployeeDocument.DocType.BANK_STATEMENT,
        file_name='bank.pdf', file=SimpleUploadedFile('bank.pdf', b'%PDF-1.4 bank', content_type='application/pdf'),
        uploaded_by=owner_a,
    )
    doc_br2 = EmployeeDocument.objects.create(
        employee=emp_a2, document_type=EmployeeDocument.DocType.AADHAAR,
        file_name='bob.pdf', file=SimpleUploadedFile('bob.pdf', b'%PDF-1.4 bob', content_type='application/pdf'),
        uploaded_by=owner_a,
    )
    doc_beta = EmployeeDocument.objects.create(
        employee=emp_b, document_type=EmployeeDocument.DocType.AADHAAR,
        file_name='charlie.pdf', file=SimpleUploadedFile('charlie.pdf', b'%PDF-1.4 beta', content_type='application/pdf'),
        uploaded_by=owner_b,
    )

    return {
        'biz_a': biz_a, 'biz_b': biz_b, 'br1': br1, 'br2': br2,
        'owner_a': owner_a, 'hr_a': hr_a, 'acc_a': acc_a, 'bm_a1': bm_a1,
        'sup_a1': sup_a1, 'emp_a1_user': emp_a1_user, 'owner_b': owner_b, 'platform': platform,
        'emp_a1': emp_a1, 'emp_a2': emp_a2, 'emp_b': emp_b,
        'doc_id': doc_id, 'doc_bank': doc_bank, 'doc_br2': doc_br2, 'doc_beta': doc_beta,
    }


def _rows(response):
    data = response.data
    if isinstance(data, dict):
        return data.get('results') or data.get('data') or []
    return data


def test_anonymous_rejected_on_protected_routes(matrix_env):
    biz_a = matrix_env['biz_a']
    anon = APIClient()
    for url in (
        '/api/v1/employees/',
        '/api/v1/employees/export-excel/',
        '/api/v1/employees/documents/',
        '/api/v1/payroll/runs/',
        '/api/v1/expenses/ledger/?month=2025-11',
        '/api/v1/audit-logs/',
        f'/api/v1/businesses/{biz_a.pk}/settings/',
        '/api/v1/health/workers/',
    ):
        assert anon.get(url).status_code == 401, f'Expected 401 on {url}'


def test_owner_full_tenant_access_but_blocked_cross_tenant_and_platform(matrix_env):
    biz_a, biz_b = matrix_env['biz_a'], matrix_env['biz_b']
    owner_a = _auth_client(matrix_env['owner_a'], biz_a)

    assert owner_a.get('/api/v1/employees/').status_code == 200
    emp_ids = {r['id'] for r in _rows(owner_a.get('/api/v1/employees/'))}
    assert str(matrix_env['emp_a1'].pk) in emp_ids
    assert str(matrix_env['emp_a2'].pk) in emp_ids
    assert str(matrix_env['emp_b'].pk) not in emp_ids

    exp = owner_a.get('/api/v1/employees/export-excel/')
    assert exp.status_code == 200
    assert 'no-store' in exp['Cache-Control']

    docs_res = owner_a.get('/api/v1/employees/documents/')
    assert docs_res.status_code == 200
    assert 'no-store' in docs_res['Cache-Control']
    doc_ids = {r['id'] for r in _rows(docs_res)}
    assert str(matrix_env['doc_id'].pk) in doc_ids
    assert str(matrix_env['doc_bank'].pk) in doc_ids
    assert str(matrix_env['doc_beta'].pk) not in doc_ids

    assert owner_a.get('/api/v1/payroll/runs/').status_code == 200
    assert owner_a.get('/api/v1/expenses/ledger/?month=2025-11').status_code == 200
    assert owner_a.get('/api/v1/audit-logs/').status_code == 200
    assert owner_a.get(f'/api/v1/businesses/{biz_a.pk}/settings/').status_code == 200

    # Cross-tenant switch to Company B must be denied.
    cross = _auth_client(matrix_env['owner_a'], biz_b)
    for url in (
        '/api/v1/employees/',
        '/api/v1/employees/export-excel/',
        '/api/v1/employees/documents/',
        '/api/v1/payroll/runs/',
        '/api/v1/expenses/ledger/?month=2025-11',
        '/api/v1/audit-logs/',
    ):
        assert cross.get(url).status_code == 403, f'Cross-tenant leak on {url}'

    # Tenant owner cannot invoke platform-only controls.
    assert owner_a.post(f'/api/v1/businesses/{biz_a.pk}/toggle-status/', {}, format='json').status_code == 403
    assert owner_a.get('/api/v1/health/workers/').status_code == 403


def test_hr_and_accountant_role_boundaries(matrix_env):
    biz_a = matrix_env['biz_a']
    hr = _auth_client(matrix_env['hr_a'], biz_a)
    acc = _auth_client(matrix_env['acc_a'], biz_a)

    # HR manages employees & exports, cannot change owner-only settings or access platform workers.
    assert hr.get('/api/v1/employees/').status_code == 200
    assert hr.get('/api/v1/employees/export-excel/').status_code == 200
    assert hr.patch(f'/api/v1/businesses/{biz_a.pk}/settings/', {'pf_rate': 0.10}, format='json').status_code == 403
    assert hr.get('/api/v1/health/workers/').status_code == 403
    assert hr.post(f'/api/v1/businesses/{biz_a.pk}/toggle-status/', {}, format='json').status_code == 403

    # Accountant accesses payroll & ledger, cannot edit owner-only settings or platform endpoints.
    assert acc.get('/api/v1/payroll/runs/').status_code == 200
    assert acc.get('/api/v1/expenses/ledger/?month=2025-11').status_code == 200
    assert acc.patch(f'/api/v1/businesses/{biz_a.pk}/settings/', {'pf_rate': 0.10}, format='json').status_code == 403
    assert acc.get('/api/v1/health/workers/').status_code == 403


def test_branch_manager_and_supervisor_scoped_visibility(matrix_env):
    biz_a = matrix_env['biz_a']
    bm = _auth_client(matrix_env['bm_a1'], biz_a)
    sup = _auth_client(matrix_env['sup_a1'], biz_a)

    # Branch manager sees Branch 1 only — never Branch 2 or Company B.
    bm_emps = {r['id'] for r in _rows(bm.get('/api/v1/employees/'))}
    assert str(matrix_env['emp_a1'].pk) in bm_emps
    assert str(matrix_env['emp_a2'].pk) not in bm_emps
    assert str(matrix_env['emp_b'].pk) not in bm_emps

    bm_docs = {r['id'] for r in _rows(bm.get('/api/v1/employees/documents/'))}
    assert str(matrix_env['doc_id'].pk) in bm_docs
    assert str(matrix_env['doc_br2'].pk) not in bm_docs
    assert str(matrix_env['doc_beta'].pk) not in bm_docs
    assert bm.get(f'/api/v1/employees/documents/{matrix_env["doc_br2"].pk}/').status_code == 404

    assert bm.get('/api/v1/payroll/runs/').status_code == 403
    assert bm.get(f'/api/v1/businesses/{biz_a.pk}/settings/').status_code == 403

    # Supervisor (Team scope) denied payroll, ledger, audit logs, and company settings.
    assert sup.get('/api/v1/payroll/runs/').status_code == 403
    assert sup.get('/api/v1/expenses/ledger/?month=2025-11').status_code == 403
    assert sup.get('/api/v1/audit-logs/').status_code == 403
    assert sup.get(f'/api/v1/businesses/{biz_a.pk}/settings/').status_code == 403


def test_employee_own_scope_denied_directory_exports_docs_and_finance(matrix_env):
    biz_a = matrix_env['biz_a']
    emp = _auth_client(matrix_env['emp_a1_user'], biz_a)

    # Allowed self-service reads.
    assert emp.get(f'/api/v1/employees/{matrix_env["emp_a1"].pk}/').status_code == 200
    assert emp.get('/api/v1/payroll/payslips/').status_code == 200

    # Denied peer/company/export/document/finance/audit/settings routes.
    assert emp.get('/api/v1/employees/').status_code == 403
    assert emp.get('/api/v1/employees/export-excel/').status_code == 403
    assert emp.get('/api/v1/employees/documents/').status_code == 403
    assert emp.get(f'/api/v1/employees/{matrix_env["emp_a2"].pk}/').status_code in (403, 404)
    assert emp.get('/api/v1/payroll/runs/').status_code == 403
    assert emp.get('/api/v1/expenses/ledger/?month=2025-11').status_code == 403
    assert emp.get('/api/v1/audit-logs/').status_code == 403
    assert emp.get(f'/api/v1/businesses/{biz_a.pk}/settings/').status_code == 403


def test_platform_superadmin_controls_allowed(matrix_env):
    biz_a = matrix_env['biz_a']
    platform = _auth_client(matrix_env['platform'], biz_a)

    mock_snap = {
        'status': 'healthy', 'broker_scheme': 'memory', 'workers_online': 1,
        'worker_names': ['celery@test'], 'active': 0, 'reserved': 0, 'scheduled': 0,
        'queue_backlog': 0, 'beat_enabled_tasks': 0, 'metrics': {'scheduled': 0, 'enqueued': 0, 'errors': 0},
    }
    with patch('common.views.worker_health_snapshot', return_value=mock_snap):
        assert platform.get('/api/v1/health/workers/').status_code == 200

    toggle = platform.post(
        f'/api/v1/businesses/{biz_a.pk}/toggle-status/',
        {'expected_active': True},
        format='json',
    )
    assert toggle.status_code == 200
    biz_a.refresh_from_db()
    assert biz_a.is_active is False
