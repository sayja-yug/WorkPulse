"""Phase 6.03 cross-process auth controls, revocation, rotation, and throttle tests.

Uses two separate Django OS subprocesses sharing a SQLite file and the ephemeral
loopback TCP RESP2 server from test_shared_redis_cache.py.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.test_shared_redis_cache import mini_redis_url  # noqa: F401

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _run_worker(redis_url, sqlite_path, code, shared_key):
    env = os.environ.copy()
    env.update(
        DJANGO_SETTINGS_MODULE='config.settings.testing_redis',
        LOCAL_REDIS_URL=redis_url,
        LOCAL_SQLITE_PATH=str(sqlite_path),
        LOCAL_TEST_SECRET_KEY=shared_key,
        LOCAL_TEST_JWT_KEY=shared_key,
    )
    res = subprocess.run(
        [sys.executable, '-c', code],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert res.returncode == 0, f'Worker failed:\nSTDOUT:{res.stdout}\nSTDERR:{res.stderr}'
    return json.loads(res.stdout.strip().splitlines()[-1])


def test_cross_process_logout_rotation_reset_revocation_and_throttles(tmp_path, mini_redis_url):
    import secrets
    db_file = tmp_path / 'auth_cross_proc.sqlite3'
    shared_key = secrets.token_urlsafe(40)

    # Process A: seed user, log in, rotate R1->R2, blacklist R2 via logout,
    # issue R3 and invalidate via password reset, and trigger 5/min recovery throttle.
    code_a = """
import json, django
django.setup()
from django.conf import settings
from django.core.management import call_command
from rest_framework.test import APIClient
from apps.accounts.models import User
from apps.accounts.recovery import make_reset_token

call_command('migrate', interactive=False, verbosity=0)
settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['auth_recovery'] = '5/minute'
settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['auth_login'] = '3/minute'
settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['auth_invite'] = '2/minute'

user = User.objects.create_user(email='authproc@workpulse.test', password='OldPassword123!')
client = APIClient()

# 1. Login session 1 -> rotate R1 -> R2
r_login1 = client.post('/api/v1/auth/login/', {'email': user.email, 'password': 'OldPassword123!'}, format='json')
assert r_login1.status_code == 200, r_login1.data
r1 = r_login1.data['data']['refresh']
r_rot = client.post('/api/v1/auth/token/refresh/', {'refresh': r1}, format='json')
assert r_rot.status_code == 200, r_rot.data
r2 = r_rot.data['refresh']
a2 = r_rot.data['access']

# 2. Logout session 1 (blacklists R2)
client.credentials(HTTP_AUTHORIZATION='Bearer ' + a2)
r_out = client.post('/api/v1/auth/logout/', {'refresh': r2}, format='json')
assert r_out.status_code == 200

# 3. Login session 2 -> R3, then reset password (must revoke R3 across processes)
client.credentials()
r_login2 = client.post('/api/v1/auth/login/', {'email': user.email, 'password': 'OldPassword123!'}, format='json')
assert r_login2.status_code == 200
r3 = r_login2.data['data']['refresh']
user.refresh_from_db()
tok = make_reset_token(user)
r_reset = client.post('/api/v1/auth/password/reset/', {'token': tok, 'new_password': 'NewPassword456!', 'new_password_confirm': 'NewPassword456!'}, format='json')
assert r_reset.status_code == 200, r_reset.data

# 4. Consume remaining login throttle (2 used above, 3rd hits limit) and 4 more recovery calls (reset used 1)
r_login3 = client.post('/api/v1/auth/login/', {'email': user.email, 'password': 'wrong'}, format='json')
rec_statuses = [
    client.post('/api/v1/auth/password/forgot/', {'email': 'nobody@test.local'}, format='json').status_code
    for _ in range(4)
]
# 5. Consume invite throttle (2/min)
inv_statuses = [
    client.post('/api/v1/auth/invitations/accept/', {'token': 'invalid', 'password': 'Password123!'}, format='json').status_code
    for _ in range(2)
]

print(json.dumps({
    'r1': r1, 'r2': r2, 'r3': r3,
    'login3_status': r_login3.status_code,
    'rec_statuses': rec_statuses,
    'inv_statuses': inv_statuses,
}))
"""
    out_a = _run_worker(mini_redis_url, db_file, code_a, shared_key)
    assert all(s == 200 for s in out_a['rec_statuses'])

    # Process B: completely separate OS worker sharing SQLite DB + Redis TCP server.
    code_b = f"""
import json, django
django.setup()
from django.conf import settings
from rest_framework.test import APIClient

settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['auth_recovery'] = '5/minute'
settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['auth_login'] = '3/minute'
settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['auth_invite'] = '2/minute'

client = APIClient()
s_r1 = client.post('/api/v1/auth/token/refresh/', {{'refresh': {out_a['r1']!r}}}, format='json').status_code
s_r2 = client.post('/api/v1/auth/token/refresh/', {{'refresh': {out_a['r2']!r}}}, format='json').status_code
s_r3 = client.post('/api/v1/auth/token/refresh/', {{'refresh': {out_a['r3']!r}}}, format='json').status_code

# Shared Redis throttles must reject Worker B immediately with 429!
s_login_429 = client.post('/api/v1/auth/login/', {{'email': 'authproc@workpulse.test', 'password': 'NewPassword456!'}}, format='json').status_code
s_rec_429 = client.post('/api/v1/auth/password/forgot/', {{'email': 'nobody@test.local'}}, format='json').status_code
s_inv_429 = client.post('/api/v1/auth/invitations/accept/', {{'token': 'invalid', 'password': 'Password123!'}}, format='json').status_code

print(json.dumps({{
    'r1_replay': s_r1,
    'r2_logged_out': s_r2,
    'r3_reset_revoked': s_r3,
    'login_throttled': s_login_429,
    'recovery_throttled': s_rec_429,
    'invite_throttled': s_inv_429,
}}))
"""
    out_b = _run_worker(mini_redis_url, db_file, code_b, shared_key)
    assert out_b == {
        'r1_replay': 401,
        'r2_logged_out': 401,
        'r3_reset_revoked': 401,
        'login_throttled': 429,
        'recovery_throttled': 429,
        'invite_throttled': 429,
    }
