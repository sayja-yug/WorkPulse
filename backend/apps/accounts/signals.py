"""Commit-safe cache invalidation signals for WorkPulse.

All invalidations are scheduled via transaction.on_commit() so rolled-back
writes never evict or poison valid cached entries.
"""
from django.db.models.signals import m2m_changed, post_delete, post_save
from django.dispatch import receiver

from apps.accounts.models import Role, UserRole
from apps.branches.models import Branch, Department, Designation
from apps.businesses.models import Business, BusinessMembership
from apps.shifts.models import Shift
from common.cache import (
    bump_global_on_commit,
    bump_namespace_on_commit,
    delete_on_commit,
)


def _invalidate_user_perms(user_id, business_id):
    from apps.accounts.services import PermissionService
    if user_id and business_id:
        delete_on_commit(PermissionService.permissions_cache_key(user_id, business_id))


@receiver([post_save, post_delete], sender=BusinessMembership)
def invalidate_on_membership_change(sender, instance, **kwargs):
    _invalidate_user_perms(instance.user_id, instance.business_id)
    if instance.business_id:
        bump_namespace_on_commit('branches', instance.business_id)
        bump_namespace_on_commit('stats', instance.business_id)


@receiver([post_save, post_delete], sender=UserRole)
def invalidate_on_user_role_change(sender, instance, **kwargs):
    _invalidate_user_perms(instance.user_id, instance.business_id)
    if instance.business_id:
        bump_namespace_on_commit('branches', instance.business_id)
        bump_namespace_on_commit('stats', instance.business_id)


@receiver([post_save, post_delete], sender=Role)
def invalidate_on_role_change(sender, instance, **kwargs):
    if instance.business_id:
        bump_namespace_on_commit('perms', instance.business_id)
    else:
        bump_global_on_commit('perms_global')


@receiver(m2m_changed, sender=Role.permissions.through)
def invalidate_on_role_permissions_change(sender, instance, action, **kwargs):
    if action in ('post_add', 'post_remove', 'post_clear'):
        if instance.business_id:
            bump_namespace_on_commit('perms', instance.business_id)
        else:
            bump_global_on_commit('perms_global')


@receiver([post_save, post_delete], sender=Branch)
def invalidate_on_branch_change(sender, instance, **kwargs):
    if instance.business_id:
        for ns in ('branches', 'stats', 'shifts', 'holidays'):
            bump_namespace_on_commit(ns, instance.business_id)


@receiver([post_save, post_delete], sender=Department)
def invalidate_on_department_change(sender, instance, **kwargs):
    if instance.business_id:
        bump_namespace_on_commit('depts', instance.business_id)
        bump_namespace_on_commit('stats', instance.business_id)


@receiver([post_save, post_delete], sender=Designation)
def invalidate_on_designation_change(sender, instance, **kwargs):
    if instance.business_id:
        bump_namespace_on_commit('desigs', instance.business_id)
        bump_namespace_on_commit('stats', instance.business_id)


@receiver([post_save, post_delete], sender=Shift)
def invalidate_on_shift_change(sender, instance, **kwargs):
    if instance.business_id:
        bump_namespace_on_commit('shifts', instance.business_id)


@receiver([post_save, post_delete], sender=Business)
def invalidate_on_business_change(sender, instance, **kwargs):
    delete_on_commit('wp:public_businesses')
    bump_namespace_on_commit('settings', instance.pk)
    bump_namespace_on_commit('stats', instance.pk)
    bump_namespace_on_commit('perms', instance.pk)
