from urllib.parse import parse_qs, urlparse

import pytest
from django.core import mail
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import User

FORGOT = '/api/v1/auth/password/forgot/'
RESET = '/api/v1/auth/password/reset/'


def extract_token(message):
    for line in message.body.splitlines():
        if '/reset-password?token=' in line:
            return parse_qs(urlparse(line.strip()).query)['token'][0]
    raise AssertionError('Reset link missing from email body')


@pytest.mark.django_db
def test_forgot_password_hides_account_existence_and_uses_local_mail_capture():
    user = User.objects.create_user(email='alice@reset.test', password='OldPassword!234')
    User.objects.create_user(email='inactive@reset.test', password='OldPassword!234', is_active=False)
    client = APIClient()

    unknown_res = client.post(FORGOT, {'email': 'nobody@reset.test'}, format='json')
    inactive_res = client.post(FORGOT, {'email': 'inactive@reset.test'}, format='json')
    assert len(mail.outbox) == 0

    known_res = client.post(FORGOT, {'email': 'ALICE@reset.test'}, format='json')
    assert unknown_res.status_code == inactive_res.status_code == known_res.status_code == 200
    assert unknown_res.json() == inactive_res.json() == known_res.json()
    assert 'no-store' in known_res['Cache-Control']
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [user.email]
    assert extract_token(mail.outbox[0])


@pytest.mark.django_db
def test_valid_single_use_link_resets_password_and_revokes_tokens():
    user = User.objects.create_user(email='bob@reset.test', password='OldPassword!234')
    refresh = RefreshToken.for_user(user)
    client = APIClient()

    client.post(FORGOT, {'email': user.email}, format='json')
    token = extract_token(mail.outbox[0])

    # Mismatched password confirmation fails without consuming the link.
    bad_confirm = client.post(RESET, {
        'token': token, 'new_password': 'NewPassword!567', 'new_password_confirm': 'Different!567',
    }, format='json')
    assert bad_confirm.status_code == 400

    # Valid use updates the password and blacklists outstanding refresh tokens.
    ok = client.post(RESET, {
        'token': token, 'new_password': 'NewPassword!567', 'new_password_confirm': 'NewPassword!567',
    }, format='json')
    assert ok.status_code == 200
    assert 'no-store' in ok['Cache-Control']
    user.refresh_from_db()
    assert not user.check_password('OldPassword!234')
    assert user.check_password('NewPassword!567')
    assert BlacklistedToken.objects.filter(token__jti=refresh['jti']).exists()

    # Reusing the same link fails cleanly.
    reuse = client.post(RESET, {
        'token': token, 'new_password': 'AnotherPassword!890', 'new_password_confirm': 'AnotherPassword!890',
    }, format='json')
    assert reuse.status_code == 400
    assert 'token' in reuse.json()['error']['details']
    user.refresh_from_db()
    assert user.check_password('NewPassword!567')


@pytest.mark.django_db
def test_invalid_tampered_and_expired_tokens_fail(settings):
    user = User.objects.create_user(email='cara@reset.test', password='OldPassword!234')
    client = APIClient()
    client.post(FORGOT, {'email': user.email}, format='json')
    token = extract_token(mail.outbox[0])

    for bad_token in ('not-a-token', 'a.b', token[:-1] + ('0' if token[-1] != '0' else '1')):
        res = client.post(RESET, {
            'token': bad_token, 'new_password': 'NewPassword!567', 'new_password_confirm': 'NewPassword!567',
        }, format='json')
        assert res.status_code == 400
        assert 'token' in res.json()['error']['details']

    # Expired token (timeout set to -1 seconds) is rejected.
    settings.PASSWORD_RESET_TIMEOUT = -1
    expired = client.post(RESET, {
        'token': token, 'new_password': 'NewPassword!567', 'new_password_confirm': 'NewPassword!567',
    }, format='json')
    assert expired.status_code == 400
    assert 'token' in expired.json()['error']['details']
    user.refresh_from_db()
    assert user.check_password('OldPassword!234')
