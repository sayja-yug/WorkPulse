"""Phase 4.02 shared Redis behavior and cross-boundary isolation tests.

Spins up an ephemeral loopback RESP2 TCP server and runs two separate Django
OS processes using django.core.cache.backends.redis.RedisCache (redis-py) to
prove authorized lookup reuse without leaking data across company, branch,
role, or user boundaries. No remote or installed Redis service is touched.
"""
import json
import os
import socketserver
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from django.core.cache import cache

from apps.accounts.models import Permission, Role, RolePermission, User, UserRole
from apps.accounts.services import PermissionService
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership
from common.cache import (
    build_cache_key,
    bump_namespace_version,
    get_namespace_version,
    safe_cache_get,
    safe_cache_set,
    scope_fingerprint,
    validate_loopback_redis_url,
)

pytestmark = pytest.mark.django_db
BACKEND_DIR = Path(__file__).resolve().parent.parent


class _MiniRespServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address):
        super().__init__(server_address, _RespHandler)
        self.lock = threading.Lock()
        self.store = {}  # key(bytes) -> (val(bytes), expires_at or None)

    def _purge_expired(self, key):
        entry = self.store.get(key)
        if entry and entry[1] is not None and entry[1] <= time.monotonic():
            del self.store[key]
            return None
        return entry


class _RespHandler(socketserver.StreamRequestHandler):
    def _read_resp(self):
        line = self.rfile.readline()
        if not line:
            return None
        if line.startswith(b'*'):
            count = int(line[1:].strip())
            parts = []
            for _ in range(count):
                hdr = self.rfile.readline()
                size = int(hdr[1:].strip())
                data = self.rfile.read(size)
                self.rfile.read(2)  # CRLF
                parts.append(data)
            return parts
        return line.strip().split()

    def _write_bulk(self, data):
        if data is None:
            self.wfile.write(b'$-1\r\n')
        else:
            self.wfile.write(b'$' + str(len(data)).encode() + b'\r\n' + data + b'\r\n')

    def handle(self):
        while True:
            cmd = self._read_resp()
            if cmd is None:
                return
            op = cmd[0].upper()
            if op == b'PING':
                self.wfile.write(b'+PONG\r\n')
            elif op in (b'SELECT', b'CLIENT'):
                self.wfile.write(b'+OK\r\n')
            elif op == b'HELLO':
                self.wfile.write(b'-ERR unknown command HELLO\r\n')
            elif op == b'QUIT':
                self.wfile.write(b'+OK\r\n')
                self.wfile.flush()
                return
            elif op == b'FLUSHDB':
                with self.server.lock:
                    self.server.store.clear()
                self.wfile.write(b'+OK\r\n')
            elif op == b'GET':
                key = cmd[1]
                with self.server.lock:
                    entry = self.server._purge_expired(key)
                    self._write_bulk(entry[0] if entry else None)
            elif op == b'SET':
                key, val = cmd[1], cmd[2]
                opts = [o.upper() for o in cmd[3:]]
                exp = None
                nx = False
                xx = False
                i = 0
                while i < len(opts):
                    if opts[i] == b'EX':
                        exp = time.monotonic() + float(opts[i + 1])
                        i += 2
                    elif opts[i] == b'PX':
                        exp = time.monotonic() + float(opts[i + 1]) / 1000.0
                        i += 2
                    elif opts[i] == b'NX':
                        nx = True
                        i += 1
                    elif opts[i] == b'XX':
                        xx = True
                        i += 1
                    else:
                        i += 1
                with self.server.lock:
                    existing = self.server._purge_expired(key)
                    if (nx and existing is not None) or (xx and existing is None):
                        self._write_bulk(None)
                    else:
                        self.server.store[key] = (val, exp)
                        self.wfile.write(b'+OK\r\n')
            elif op == b'DEL':
                removed = 0
                with self.server.lock:
                    for k in cmd[1:]:
                        if self.server._purge_expired(k) is not None:
                            del self.server.store[k]
                            removed += 1
                self.wfile.write(f':{removed}\r\n'.encode())
            elif op == b'EXISTS':
                count = 0
                with self.server.lock:
                    for k in cmd[1:]:
                        if self.server._purge_expired(k) is not None:
                            count += 1
                self.wfile.write(f':{count}\r\n'.encode())
            elif op == b'INCR':
                key = cmd[1]
                with self.server.lock:
                    entry = self.server._purge_expired(key)
                    if entry is None:
                        val = 1
                        exp = None
                    else:
                        val = int(entry[0]) + 1
                        exp = entry[1]
                    self.server.store[key] = (str(val).encode(), exp)
                self.wfile.write(f':{val}\r\n'.encode())
            elif op == b'INCRBY':
                key = cmd[1]
                delta = int(cmd[2])
                with self.server.lock:
                    entry = self.server._purge_expired(key)
                    if entry is None:
                        val = delta
                        exp = None
                    else:
                        val = int(entry[0]) + delta
                        exp = entry[1]
                    self.server.store[key] = (str(val).encode(), exp)
                self.wfile.write(f':{val}\r\n'.encode())
            else:
                self.wfile.write(b'-ERR unsupported command\r\n')
            self.wfile.flush()


@pytest.fixture
def mini_redis_url():
    srv = _MiniRespServer(('127.0.0.1', 0))
    port = srv.server_address[1]
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'redis://127.0.0.1:{port}/1'
    finally:
        srv.shutdown()
        srv.server_close()


def _run_redis_worker(redis_url, sqlite_path, code):
    env = os.environ.copy()
    env.update(
        DJANGO_SETTINGS_MODULE='config.settings.testing_redis',
        LOCAL_REDIS_URL=redis_url,
        LOCAL_SQLITE_PATH=str(sqlite_path),
    )
    res = subprocess.run(
        [sys.executable, '-c', code],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert res.returncode == 0, f'Worker failed:\nSTDOUT:{res.stdout}\nSTDERR:{res.stderr}'
    return json.loads(res.stdout.strip().splitlines()[-1])


def test_validate_loopback_redis_url_rejects_remote():
    for bad in ('', 'http://127.0.0.1:6379/0', 'redis://redis.render.com:6379/0', 'rediss://10.0.0.1:6379/0'):
        with pytest.raises(ValueError):
            validate_loopback_redis_url(bad)
    for good in ('redis://127.0.0.1:6379/1', 'redis://localhost:6379/0', 'redis://[::1]:6379/0'):
        assert validate_loopback_redis_url(good) == good


def test_safe_cache_fail_open_and_ttl_guard(monkeypatch):
    from common.cache import reset_cache_state

    def boom(*args, **kwargs):
        raise ConnectionError('redis://secret@internal:6379 down')

    monkeypatch.setattr(cache, 'get', boom)
    monkeypatch.setattr(cache, 'set', boom)
    try:
        assert safe_cache_get('wp:v1:test', default='fallback') == 'fallback'
        assert safe_cache_set('wp:v1:test', {'ok': True}, ttl=30) is False

        with pytest.raises(ValueError):
            safe_cache_set('wp:v1:immortal', 'nope', ttl=0)
        with pytest.raises(ValueError):
            safe_cache_set('wp:v1:immortal', 'nope', ttl=None)
    finally:
        reset_cache_state()


def test_scope_fingerprint_and_namespace_version_isolation():
    biz_a = Business.objects.create(name='Alpha Co')
    biz_b = Business.objects.create(name='Beta Co')
    br1 = Branch.objects.create(business=biz_a, name='North', code='N1')
    br2 = Branch.objects.create(business=biz_a, name='South', code='S1')
    role_mgr = Role.objects.create(code='BRANCH_MANAGER', name='Branch Manager', is_system=True)
    role_hr = Role.objects.create(code='HR_MANAGER', name='HR Manager', is_system=True)

    u_b1 = User.objects.create_user(email='m1@alpha.test', active_business=biz_a)
    u_b2 = User.objects.create_user(email='m2@alpha.test', active_business=biz_a)
    u_hr = User.objects.create_user(email='hr@alpha.test', active_business=biz_a)
    u_beta = User.objects.create_user(email='hr@beta.test', active_business=biz_b)

    for u, biz in ((u_b1, biz_a), (u_b2, biz_a), (u_hr, biz_a), (u_beta, biz_b)):
        BusinessMembership.objects.create(user=u, business=biz, is_active=True)
    UserRole.objects.create(user=u_b1, business=biz_a, role=role_mgr, branch=br1)
    UserRole.objects.create(user=u_b2, business=biz_a, role=role_mgr, branch=br2)
    UserRole.objects.create(user=u_hr, business=biz_a, role=role_hr)
    UserRole.objects.create(user=u_beta, business=biz_b, role=role_hr)

    fps = {
        scope_fingerprint(u_b1, biz_a),
        scope_fingerprint(u_b2, biz_a),
        scope_fingerprint(u_hr, biz_a),
        scope_fingerprint(u_beta, biz_b),
    }
    assert len(fps) == 4

    # Bumping version for Alpha leaves Beta untouched.
    cache.clear()
    va0 = get_namespace_version('branches', biz_a.pk)
    vb0 = get_namespace_version('branches', biz_b.pk)
    bump_namespace_version('branches', biz_a.pk)
    assert get_namespace_version('branches', biz_a.pk) == va0 + 1
    assert get_namespace_version('branches', biz_b.pk) == vb0


def test_two_processes_share_redis_without_cross_boundary_leaks(tmp_path, mini_redis_url):
    db_file = tmp_path / 'shared_redis_test.sqlite3'

    setup_code = """
import json, django
django.setup()
from django.core.management import call_command
from apps.accounts.models import Permission, Role, RolePermission, User, UserRole
from apps.accounts.services import PermissionService
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership
from common.cache import build_cache_key, get_or_set_cached, scope_fingerprint

call_command('migrate', interactive=False, verbosity=0)

p_view = Permission.objects.create(code='employee.view', name='View Emp', module='employees', scope_type='BUSINESS')
p_edit = Permission.objects.create(code='employee.update', name='Edit Emp', module='employees', scope_type='BUSINESS')
r_mgr = Role.objects.create(code='BRANCH_MANAGER', name='Branch Manager', is_system=True)
r_hr = Role.objects.create(code='HR_MANAGER', name='HR Manager', is_system=True)
RolePermission.objects.create(role=r_mgr, permission=p_view)
RolePermission.objects.create(role=r_hr, permission=p_view)
RolePermission.objects.create(role=r_hr, permission=p_edit)

biz_a = Business.objects.create(name='Alpha')
biz_b = Business.objects.create(name='Beta')
br1 = Branch.objects.create(business=biz_a, name='Alpha-North', code='AN')
br2 = Branch.objects.create(business=biz_a, name='Alpha-South', code='AS')
br_b = Branch.objects.create(business=biz_b, name='Beta-HQ', code='BH')

u1 = User.objects.create_user(email='u1@alpha.test', active_business=biz_a)
u2 = User.objects.create_user(email='u2@alpha.test', active_business=biz_a)
u_hr = User.objects.create_user(email='hr@alpha.test', active_business=biz_a)
BusinessMembership.objects.create(user=u1, business=biz_a, is_active=True)
BusinessMembership.objects.create(user=u2, business=biz_a, is_active=True)
BusinessMembership.objects.create(user=u_hr, business=biz_a, is_active=True)
BusinessMembership.objects.create(user=u_hr, business=biz_b, is_active=True)

UserRole.objects.create(user=u1, business=biz_a, role=r_mgr, branch=br1)
UserRole.objects.create(user=u2, business=biz_a, role=r_mgr, branch=br2)
UserRole.objects.create(user=u_hr, business=biz_a, role=r_hr)
UserRole.objects.create(user=u_hr, business=biz_b, role=r_mgr, branch=br_b)

# Process A warms Redis (expects cold misses).
perms_u1, hit_u1 = PermissionService.get_cached_permissions(u1, biz_a)
perms_hr_a, hit_hr_a = PermissionService.get_cached_permissions(u_hr, biz_a)
perms_hr_b, hit_hr_b = PermissionService.get_cached_permissions(u_hr, biz_b)

k_u1 = build_cache_key('branches', business_id=biz_a.pk, scope=scope_fingerprint(u1, biz_a))
k_u2 = build_cache_key('branches', business_id=biz_a.pk, scope=scope_fingerprint(u2, biz_a))
k_b = build_cache_key('branches', business_id=biz_b.pk, scope=scope_fingerprint(u_hr, biz_b))
br_u1, bh1 = get_or_set_cached(k_u1, 60, lambda: ['Alpha-North'])
br_u2, bh2 = get_or_set_cached(k_u2, 60, lambda: ['Alpha-South'])
br_beta, bhb = get_or_set_cached(k_b, 60, lambda: ['Beta-HQ'])

print(json.dumps({
    'hits': [hit_u1, hit_hr_a, hit_hr_b, bh1, bh2, bhb],
    'perms_u1': sorted(perms_u1),
    'perms_hr_a': sorted(perms_hr_a),
    'perms_hr_b': sorted(perms_hr_b),
    'branches': {'u1': br_u1, 'u2': br_u2, 'b': br_beta},
    'ids': {'u1': str(u1.pk), 'u2': str(u2.pk), 'hr': str(u_hr.pk), 'a': str(biz_a.pk), 'b': str(biz_b.pk)},
}))
"""
    proc_a = _run_redis_worker(mini_redis_url, db_file, setup_code)
    assert proc_a['hits'] == [False, False, False, False, False, False]
    assert proc_a['perms_u1'] == ['employee.view']
    assert proc_a['perms_hr_a'] == ['employee.update', 'employee.view']
    assert proc_a['perms_hr_b'] == ['employee.view']

    # Process B is a completely separate OS process connected to the same Redis TCP server.
    read_code = f"""
import json, django
django.setup()
from django.db import connection
from django.test.utils import CaptureQueriesContext
from apps.accounts.models import User
from apps.accounts.services import PermissionService
from apps.businesses.models import Business
from common.cache import build_cache_key, get_or_set_cached, scope_fingerprint

ids = {proc_a['ids']!r}
u1 = User.objects.get(pk=ids['u1'])
u2 = User.objects.get(pk=ids['u2'])
u_hr = User.objects.get(pk=ids['hr'])
biz_a = Business.objects.get(pk=ids['a'])
biz_b = Business.objects.get(pk=ids['b'])

# Authorized permission reads must hit Redis with ZERO SQL queries in Process B.
with CaptureQueriesContext(connection) as ctx:
    p_u1, h1 = PermissionService.get_cached_permissions(u1, biz_a)
    p_hr_a, ha = PermissionService.get_cached_permissions(u_hr, biz_a)
    p_hr_b, hb = PermissionService.get_cached_permissions(u_hr, biz_b)

k_u1 = build_cache_key('branches', business_id=biz_a.pk, scope=scope_fingerprint(u1, biz_a))
k_u2 = build_cache_key('branches', business_id=biz_a.pk, scope=scope_fingerprint(u2, biz_a))
k_b = build_cache_key('branches', business_id=biz_b.pk, scope=scope_fingerprint(u_hr, biz_b))
br_u1, bh1 = get_or_set_cached(k_u1, 60, lambda: ['WRONG'])
br_u2, bh2 = get_or_set_cached(k_u2, 60, lambda: ['WRONG'])
br_beta, bhb = get_or_set_cached(k_b, 60, lambda: ['WRONG'])

print(json.dumps({{
    'perm_sql_queries': len(ctx),
    'hits': [h1, ha, hb, bh1, bh2, bhb],
    'perms_u1': sorted(p_u1),
    'perms_hr_a': sorted(p_hr_a),
    'perms_hr_b': sorted(p_hr_b),
    'branches': {{'u1': br_u1, 'u2': br_u2, 'b': br_beta}},
    'distinct_keys': len({{k_u1, k_u2, k_b}}),
}}))
"""
    proc_b = _run_redis_worker(mini_redis_url, db_file, read_code)
    assert proc_b['perm_sql_queries'] == 0
    assert proc_b['hits'] == [True, True, True, True, True, True]
    assert proc_b['perms_u1'] == ['employee.view']
    assert proc_b['perms_hr_a'] == ['employee.update', 'employee.view']
    assert proc_b['perms_hr_b'] == ['employee.view']
    assert proc_b['branches'] == {'u1': ['Alpha-North'], 'u2': ['Alpha-South'], 'b': ['Beta-HQ']}
    assert proc_b['distinct_keys'] == 3
