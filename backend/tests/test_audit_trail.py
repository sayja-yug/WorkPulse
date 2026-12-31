"""Phase 6.05 audit trail completeness, masking, JWT actor capture, and failure observability."""
import logging
from unittest.mock import patch

import pytest
from django.core.management import call_command
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import Role, User, UserRole
from apps.audit_logs.models import AuditLog
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership
from common.middleware import AuditMiddleware

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def reset_audit_metrics():
    AuditMiddleware.reset_metrics()
    yield
    AuditMiddleware.reset_metrics()


def _setup_env():
    call_command('init_system', verbosity=0)
    biz = Business.objects.create(name='Audit Co', timezone='Asia/Kolkata')
    owner = User.objects.create_user(email='owner@audit.test', password='StrongPassword123!', active_business=biz)
    BusinessMembership.objects.create(user=owner, business=biz, is_owner=True, is_active=True)
    UserRole.objects.create(user=owner, business=biz, role=Role.objects.get(code='BUSINESS_OWNER'))

    emp_user = User.objects.create_user(email='emp@audit.test', password='StrongPassword123!', active_business=biz)
    BusinessMembership.objects.create(user=emp_user, business=biz, is_active=True)
    UserRole.objects.create(user=emp_user, business=biz, role=Role.objects.get(code='EMPLOYEE'))

    def client_for(u):
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION='Bearer ' + str(AccessToken.for_user(u)), HTTP_X_BUSINESS_ID=str(biz.pk))
        return c

    return biz, owner, emp_user, client_for(owner), client_for(emp_user)


def test_mask_sensitive_data_masks_credentials_and_bank_fields_recursively():
    payload = {
        'name': 'Alice',
        'password': 'SuperSecretPassword!',
        'refresh': 'jwt.refresh.tok',
        'nested': {
            'bank_account_number': '123456789012',
            'ifsc_code': 'HDFC0001234',
            'pan': 'ABCDE1234F',
            'aadhaar': '123412341234',
            'city': 'Ahmedabad',
        },
        'items': [{'api_key': 'sk-live-secret', 'note': 'ok'}],
    }
    masked = AuditMiddleware.mask_sensitive_data(payload)
    assert masked['name'] == 'Alice'
    assert masked['password'] == '[MASKED]'
    assert masked['refresh'] == '[MASKED]'
    assert masked['nested']['bank_account_number'] == '[MASKED]'
    assert masked['nested']['ifsc_code'] == '[MASKED]'
    assert masked['nested']['pan'] == '[MASKED]'
    assert masked['nested']['aadhaar'] == '[MASKED]'
    assert masked['nested']['city'] == 'Ahmedabad'
    assert masked['items'][0]['api_key'] == '[MASKED]'
    assert masked['items'][0]['note'] == 'ok'


def test_jwt_writes_record_actor_company_target_and_outcomes_with_masking():
    biz, owner, emp_user, owner_c, emp_c = _setup_env()

    # Successful write via JWT records actor, business, target, and outcome=success.
    res = owner_c.post('/api/v1/branches/', {'name': 'West Hub', 'code': 'WH1'}, format='json')
    assert res.status_code == 201, res.data
    branch_id = res.data['id'] if 'id' in res.data else res.data['data']['id']

    log_ok = AuditLog.objects.filter(resource_type='branches', action='POST', user=owner).first()
    assert log_ok is not None
    assert log_ok.business_id == biz.pk
    assert log_ok.metadata['outcome'] == 'success'
    assert log_ok.metadata['status_code'] == 201
    assert log_ok.metadata['payload']['name'] == 'West Hub'

    # Denied write via JWT records outcome=denied (403).
    res_denied = emp_c.delete(f'/api/v1/branches/{branch_id}/')
    assert res_denied.status_code == 403
    log_denied = AuditLog.objects.filter(resource_type='branches', action='DELETE', user=emp_user).first()
    assert log_denied is not None
    assert str(log_denied.resource_id) == str(branch_id)
    assert log_denied.metadata['outcome'] == 'denied'
    assert log_denied.metadata['status_code'] == 403

    # Password change masks password fields in audit payload.
    owner_c.post('/api/v1/auth/password/change/', {
        'old_password': 'StrongPassword123!',
        'new_password': 'NewStrongPassword456!',
        'new_password_confirm': 'NewStrongPassword456!',
    }, format='json')
    pw_log = AuditLog.objects.filter(resource_type='auth', user=owner, action='POST').order_by('-created_at').first()
    assert pw_log is not None
    assert 'StrongPassword123!' not in str(pw_log.metadata)
    assert 'NewStrongPassword456!' not in str(pw_log.metadata)
    assert pw_log.metadata['payload']['new_password'] == '[MASKED]'

    snap = AuditMiddleware.metrics_snapshot()
    assert snap['recorded'] >= 3
    assert snap['failures'] == 0


def test_audit_write_failure_is_observable_and_non_fatal(caplog):
    caplog.set_level(logging.ERROR)
    _, _, _, owner_c, _ = _setup_env()

    with patch('apps.audit_logs.models.AuditLog.objects.create', side_effect=RuntimeError('audit db down')):
        res = owner_c.post('/api/v1/branches/', {'name': 'Resilient', 'code': 'RES1'}, format='json')

    # Business write succeeds even if audit sink fails, and failure is logged + counted.
    assert res.status_code == 201
    assert Branch.objects.filter(code='RES1').exists()
    assert AuditMiddleware.metrics_snapshot()['failures'] == 1
    assert 'Failed to create audit log' in caplog.text
