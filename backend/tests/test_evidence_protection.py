"""Phase 6.04 document upload validation, signed expiring downloads, and GPS/selfie evidence tests."""
import io
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from PIL import Image
from rest_framework import serializers
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import Role, User, UserRole
from apps.attendance.serializers import CheckInPunchSerializer
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee, EmployeeDocument
from common.uploads import validate_uploaded_file, verify_download_token

pytestmark = pytest.mark.django_db


def _png_upload(name='selfie.png', size_px=(4, 4)):
    buf = io.BytesIO()
    Image.new('RGB', size_px, (100, 150, 200)).save(buf, format='PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


def _setup_users(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    call_command('init_system', verbosity=0)
    biz = Business.objects.create(name='Evidence Co', timezone='Asia/Kolkata')
    br1 = Branch.objects.create(business=biz, name='B1', code='B1')
    br2 = Branch.objects.create(business=biz, name='B2', code='B2')

    owner = User.objects.create_user(email='owner@ev.test', active_business=biz)
    BusinessMembership.objects.create(user=owner, business=biz, is_owner=True, is_active=True)
    UserRole.objects.create(user=owner, business=biz, role=Role.objects.get(code='BUSINESS_OWNER'))

    bm2 = User.objects.create_user(email='bm2@ev.test', active_business=biz)
    BusinessMembership.objects.create(user=bm2, business=biz, is_active=True)
    UserRole.objects.create(user=bm2, business=biz, role=Role.objects.get(code='BRANCH_MANAGER'), branch=br2)

    emp = Employee.objects.create(
        business=biz, branch=br1, employee_code='E1', first_name='Maya', joining_date=date(2024, 1, 1),
    )

    def client_for(u):
        c = APIClient()
        c.credentials(HTTP_AUTHORIZATION='Bearer ' + str(AccessToken.for_user(u)), HTTP_X_BUSINESS_ID=str(biz.pk))
        return c

    return biz, emp, client_for(owner), client_for(bm2)


def test_upload_validation_blocks_bad_extensions_empty_oversize_and_traversal():
    for name in ('malware.exe', 'xss.html', 'evil.svg', 'script.js'):
        with pytest.raises(serializers.ValidationError):
            validate_uploaded_file(SimpleUploadedFile(name, b'abc'))

    with pytest.raises(serializers.ValidationError):
        validate_uploaded_file(SimpleUploadedFile('empty.pdf', b''))

    big = SimpleUploadedFile('big.pdf', b'x', content_type='application/pdf')
    big.size = 11 * 1024 * 1024
    with pytest.raises(serializers.ValidationError):
        validate_uploaded_file(big)

    trav = SimpleUploadedFile('../../secret/doc.pdf', b'%PDF-1.4 ok', content_type='application/pdf')
    cleaned = validate_uploaded_file(trav)
    assert cleaned.name == 'doc.pdf'


def test_signed_document_download_lifecycle_scope_tamper_and_expiry(settings, tmp_path):
    _, emp, owner_c, bm2_c = _setup_users(settings, tmp_path)

    # Reject disallowed upload through API.
    bad = owner_c.post('/api/v1/employees/documents/', {
        'employee': str(emp.pk), 'document_type': 'AADHAAR',
        'file_name': 'bad.svg', 'file': SimpleUploadedFile('bad.svg', b'<svg/>', content_type='image/svg+xml'),
    }, format='multipart')
    assert bad.status_code == 400

    # Valid upload succeeds.
    ok = owner_c.post('/api/v1/employees/documents/', {
        'employee': str(emp.pk), 'document_type': 'BANK_STATEMENT',
        'file_name': 'bank.pdf', 'file': SimpleUploadedFile('bank.pdf', b'%PDF-1.4 bank', content_type='application/pdf'),
    }, format='multipart')
    assert ok.status_code == 201, ok.data
    doc_id = ok.data['id']

    # Branch 2 manager cannot mint download link for Branch 1 employee's document.
    assert bm2_c.get(f'/api/v1/employees/documents/{doc_id}/download-link/').status_code == 404

    # Owner mints short-lived download link and downloads privately.
    link_res = owner_c.get(f'/api/v1/employees/documents/{doc_id}/download-link/')
    assert link_res.status_code == 200
    assert link_res.data['expires_in_seconds'] == 300
    url = link_res.data['download_url']
    token = url.split('token=')[1]

    dl = APIClient().get(url)
    assert dl.status_code == 200
    assert 'private' in dl['Cache-Control'] and 'no-store' in dl['Cache-Control']
    assert dl['X-Content-Type-Options'] == 'nosniff'
    assert 'attachment' in dl['Content-Disposition']
    assert b''.join(dl.streaming_content) == b'%PDF-1.4 bank'

    # Tampered token rejected.
    assert APIClient().get(url + 'tampered').status_code == 403

    # Expired token rejected.
    with pytest.raises(ValueError, match='expired'):
        verify_download_token(token, max_age=-1)
    with patch('common.uploads.verify_download_token', side_effect=ValueError('expired')):
        exp_res = APIClient().get(url)
    assert exp_res.status_code == 403


def test_gps_and_selfie_capture_validation_web_and_mobile():
    # Valid mobile GPS + PNG selfie.
    s_mobile = CheckInPunchSerializer(data={
        'latitude': Decimal('23.0225050'),
        'longitude': Decimal('72.5713621'),
        'accuracy': Decimal('12.50'),
        'selfie': _png_upload('punch.png'),
    })
    assert s_mobile.is_valid(), s_mobile.errors

    # Valid web check-in without GPS or selfie.
    s_web = CheckInPunchSerializer(data={})
    assert s_web.is_valid(), s_web.errors

    # Reject half-coordinates.
    assert not CheckInPunchSerializer(data={'latitude': Decimal('23.0')}).is_valid()
    # Reject out-of-range latitude/longitude/accuracy.
    assert not CheckInPunchSerializer(data={'latitude': Decimal('95.0'), 'longitude': Decimal('72.0')}).is_valid()
    assert not CheckInPunchSerializer(data={'latitude': Decimal('23.0'), 'longitude': Decimal('190.0')}).is_valid()
    assert not CheckInPunchSerializer(data={'latitude': Decimal('23.0'), 'longitude': Decimal('72.0'), 'accuracy': Decimal('-1')}).is_valid()

    # Reject oversized selfie.
    big_selfie = _png_upload('huge.png')
    big_selfie.size = 6 * 1024 * 1024
    assert not CheckInPunchSerializer(data={'selfie': big_selfie}).is_valid()
