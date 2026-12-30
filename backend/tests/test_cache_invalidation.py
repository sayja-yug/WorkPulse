"""Phase 4.03 commit-safe cache invalidation tests.

Verifies that membership, role, branch, department, designation, shift, and
business/settings writes invalidate the right server cache entries ONLY after
commit, while rolled-back transactions retain valid cached entries.
"""
import pytest
from django.core.cache import cache
from django.db import transaction

from apps.accounts.models import Permission, Role, RolePermission, User, UserRole
from apps.accounts.services import PermissionService
from apps.branches.models import Branch, Department, Designation
from apps.businesses.models import Business, BusinessMembership
from apps.shifts.models import Shift
from common.cache import get_global_version, get_namespace_version

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()
    yield
    cache.clear()


def _seed_context():
    p_view = Permission.objects.create(code='employee.view', name='View', module='employees', scope_type='BUSINESS')
    p_edit = Permission.objects.create(code='employee.update', name='Edit', module='employees', scope_type='BUSINESS')
    r_sys = Role.objects.create(code='HR_MANAGER', name='HR Manager', is_system=True)
    RolePermission.objects.create(role=r_sys, permission=p_view)

    biz_a = Business.objects.create(name='Alpha')
    biz_b = Business.objects.create(name='Beta')
    user = User.objects.create_user(email='hr@alpha.test', active_business=biz_a)
    membership = BusinessMembership.objects.create(user=user, business=biz_a, is_active=True)
    assignment = UserRole.objects.create(user=user, business=biz_a, role=r_sys)
    return {
        'p_view': p_view, 'p_edit': p_edit, 'r_sys': r_sys,
        'biz_a': biz_a, 'biz_b': biz_b, 'user': user,
        'membership': membership, 'assignment': assignment,
    }


def test_membership_commit_vs_rollback_invalidation():
    ctx = _seed_context()
    user, biz_a, biz_b, membership = ctx['user'], ctx['biz_a'], ctx['biz_b'], ctx['membership']

    perms, hit = PermissionService.get_cached_permissions(user, biz_a)
    assert hit is False and perms == {'employee.view'}
    assert PermissionService.get_cached_permissions(user, biz_a)[1] is True

    vb_before = get_namespace_version('branches', biz_b.pk)

    # Rolled-back write must keep valid cached permissions.
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            membership.granted_permissions = ['employee.update']
            membership.save(update_fields=['granted_permissions'])
            raise RuntimeError('rollback')
    perms_after_rb, hit_rb = PermissionService.get_cached_permissions(user, biz_a)
    assert hit_rb is True and perms_after_rb == {'employee.view'}

    # Committed write must invalidate user permissions & Alpha's branch/stats namespaces only.
    va_before = get_namespace_version('branches', biz_a.pk)
    with transaction.atomic():
        membership.granted_permissions = ['employee.update']
        membership.save(update_fields=['granted_permissions'])
    perms_after, hit_after = PermissionService.get_cached_permissions(user, biz_a)
    assert hit_after is False and perms_after == {'employee.update'}
    assert get_namespace_version('branches', biz_a.pk) > va_before
    assert get_namespace_version('branches', biz_b.pk) == vb_before


def test_user_role_commit_vs_rollback_invalidation():
    ctx = _seed_context()
    user, biz_a, assignment = ctx['user'], ctx['biz_a'], ctx['assignment']
    r_extra = Role.objects.create(code='EXTRA_CUSTOM', name='Extra', business=biz_a, is_system=False)
    RolePermission.objects.create(role=r_extra, permission=ctx['p_edit'])

    assert PermissionService.get_cached_permissions(user, biz_a) == ({'employee.view'}, False)
    assert PermissionService.get_cached_permissions(user, biz_a)[1] is True

    # Rollback preserves cache.
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            UserRole.objects.create(user=user, business=biz_a, role=r_extra)
            raise RuntimeError('rollback')
    assert PermissionService.get_cached_permissions(user, biz_a) == ({'employee.view'}, True)

    # Commit refreshes cache.
    with transaction.atomic():
        UserRole.objects.create(user=user, business=biz_a, role=r_extra)
    assert PermissionService.get_cached_permissions(user, biz_a) == ({'employee.view', 'employee.update'}, False)

    # Removing role invalidates on commit.
    with transaction.atomic():
        assignment.delete()
    assert PermissionService.get_cached_permissions(user, biz_a) == ({'employee.update'}, False)


def test_role_permissions_m2m_commit_vs_rollback():
    ctx = _seed_context()
    user, biz_a, r_sys, p_edit = ctx['user'], ctx['biz_a'], ctx['r_sys'], ctx['p_edit']

    assert PermissionService.get_cached_permissions(user, biz_a) == ({'employee.view'}, False)
    gv_before = get_global_version('perms_global')

    with pytest.raises(RuntimeError):
        with transaction.atomic():
            r_sys.permissions.add(p_edit)
            raise RuntimeError('rollback')
    assert get_global_version('perms_global') == gv_before
    assert PermissionService.get_cached_permissions(user, biz_a) == ({'employee.view'}, True)

    with transaction.atomic():
        r_sys.permissions.add(p_edit)
    assert get_global_version('perms_global') > gv_before
    assert PermissionService.get_cached_permissions(user, biz_a) == ({'employee.view', 'employee.update'}, False)


def test_branch_department_designation_shift_and_settings_invalidation():
    ctx = _seed_context()
    biz_a, biz_b = ctx['biz_a'], ctx['biz_b']

    # Baseline versions
    a_br = get_namespace_version('branches', biz_a.pk)
    b_br = get_namespace_version('branches', biz_b.pk)
    a_st = get_namespace_version('stats', biz_a.pk)
    a_sh = get_namespace_version('shifts', biz_a.pk)
    b_sh = get_namespace_version('shifts', biz_b.pk)
    a_dp = get_namespace_version('depts', biz_a.pk)
    a_dg = get_namespace_version('desigs', biz_a.pk)
    a_cfg = get_namespace_version('settings', biz_a.pk)
    cache.set('wp:public_businesses', [{'id': str(biz_a.pk)}], timeout=30)

    # Rolled-back branch/shift/settings writes retain valid entries.
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            Branch.objects.create(business=biz_a, name='Temp', code='TMP')
            Shift.objects.create(business=biz_a, name='Temp Shift', code='TS1', start_time='09:00', end_time='17:00')
            biz_a.settings = {'employee_code_prefix': 'ZZ'}
            biz_a.save(update_fields=['settings'])
            raise RuntimeError('rollback')
    assert get_namespace_version('branches', biz_a.pk) == a_br
    assert get_namespace_version('shifts', biz_a.pk) == a_sh
    assert get_namespace_version('settings', biz_a.pk) == a_cfg
    assert cache.get('wp:public_businesses') is not None

    # Committed writes invalidate only Alpha's namespaces + public business list.
    with transaction.atomic():
        Branch.objects.create(business=biz_a, name='Main', code='MN')
        Department.objects.create(business=biz_a, name='Ops', code='OPS')
        Designation.objects.create(business=biz_a, name='Lead')
        Shift.objects.create(business=biz_a, name='Day', code='DAY', start_time='09:00', end_time='17:00')
        biz_a.settings = {'employee_code_prefix': 'AA'}
        biz_a.save(update_fields=['settings'])

    assert get_namespace_version('branches', biz_a.pk) > a_br
    assert get_namespace_version('stats', biz_a.pk) > a_st
    assert get_namespace_version('depts', biz_a.pk) > a_dp
    assert get_namespace_version('desigs', biz_a.pk) > a_dg
    assert get_namespace_version('shifts', biz_a.pk) > a_sh
    assert get_namespace_version('settings', biz_a.pk) > a_cfg
    assert cache.get('wp:public_businesses') is None
    # Beta remains completely untouched.
    assert get_namespace_version('branches', biz_b.pk) == b_br
    assert get_namespace_version('shifts', biz_b.pk) == b_sh
