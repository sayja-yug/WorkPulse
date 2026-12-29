"""Resolve the verified workspace once for profile, login and company switching."""
from uuid import UUID

from django.db.models import Count, F, Prefetch, Q
from rest_framework.exceptions import ValidationError

from apps.businesses.models import Business, BusinessMembership
from apps.businesses.serializers import BusinessListSerializer
from .models import UserRole
from .services import PermissionService


def active_companies(user):
    return Business.objects.filter(
        memberships__user=user, memberships__is_active=True, is_active=True,
    ).annotate(owner_member=F('memberships__is_owner')).order_by('memberships__joined_at', 'pk')


def company_directory(user):
    companies = active_companies(user).select_related('subscription__plan').annotate(
        total_emp_count=Count('employees', distinct=True),
        active_emp_count=Count('employees', filter=Q(employees__status='ACTIVE'), distinct=True),
    ).prefetch_related(
        Prefetch('memberships', queryset=BusinessMembership.objects.filter(
            is_owner=True, is_active=True,
        ).select_related('user'), to_attr='owner_memberships'),
        Prefetch('user_role_assignments', queryset=UserRole.objects.filter(
            user=user, role__is_active=True,
        ).select_related('role').order_by('role__code'), to_attr='my_roles'),
    )
    data = BusinessListSerializer(companies, many=True).data
    for row, company in zip(data, companies):
        row['is_owner'] = company.owner_member
        row['roles'] = [
            {'id': str(r.role_id), 'name': r.role.name, 'code': r.role.code} for r in company.my_roles
        ]
    return data


def session_data(user, requested_id=None, *, login=False):
    companies = list(active_companies(user).only('name', 'slug', 'city', 'currency', 'timezone'))
    by_id = {str(c.pk): c for c in companies}
    selected = str(requested_id or user.active_business_id or '')
    active = by_id.get(selected.lower())
    if not active and user.is_superuser and selected and selected != 'PLATFORM_ADMIN':
        try:
            active = Business.objects.filter(pk=UUID(selected), is_active=True).first()
        except ValueError:
            active = None
        if active:
            active.owner_member = False
            companies.append(active)

    if login and requested_id and requested_id != 'PLATFORM_ADMIN' and not active:
        raise ValidationError({'business_id': 'Select an active company available to this account.'})
    if not active:
        active = by_id.get(str(user.active_business_id)) or next(iter(companies), None)

    if login and requested_id == 'PLATFORM_ADMIN' and not user.is_superuser:
        platform_ids = set(user.user_roles.filter(
            role__is_active=True, role__is_system=True,
            role__code__in=['SUPER_ADMIN', 'SUPPORT_ADMIN', 'BILLING_ADMIN'],
        ).values_list('business_id', flat=True))
        active = next((c for c in companies if c.pk in platform_ids), None)
        if not active:
            raise ValidationError({'business_id': 'This account does not have platform access.'})

    grants = workspace_grants(user, active)
    return {
        **grants, 'mobile_api_version': 1,
        'businesses': [
            {'id': c.pk, 'name': c.name, 'slug': c.slug, 'city': c.city,
             'currency': c.currency, 'timezone': c.timezone, 'is_owner': c.owner_member}
            for c in companies
        ],
    }


def workspace_grants(user, business):
    from .serializers import UserSerializer

    roles = PermissionService.get_user_roles(user, business) if business else []
    branch = PermissionService.get_assigned_branch(user, business) if business else None
    company_id = business.pk if business else None
    return {
        'active_business_id': company_id, 'roles': roles,
        'permissions': sorted(PermissionService.get_user_permissions(user, business)) if business else [],
        'assigned_branch': branch,
        'user': UserSerializer(user, context={
            'roles': roles, 'assigned_branch': branch, 'active_business_id': company_id,
        }).data,
    }
