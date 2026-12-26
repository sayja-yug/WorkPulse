from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from common.permissions import IsSuperAdmin, IsBusinessOwner, IsBusinessMember
from apps.accounts.services import PermissionService
from rest_framework.exceptions import PermissionDenied
from .models import Business, BusinessMembership
from .serializers import (
    BusinessSerializer,
    BusinessListSerializer,
    BusinessCreateSerializer,
    BusinessMembershipSerializer
)
from .services import BusinessService


class BusinessViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]

    http_method_names = ['get', 'post', 'put', 'patch', 'head', 'options']

    def get_permissions(self):
        if self.action == 'create':
            return [permissions.IsAuthenticated(), (IsSuperAdmin | IsBusinessOwner)()]
        if self.action == 'toggle_status':
            return [permissions.IsAuthenticated(), IsSuperAdmin()]
        return super().get_permissions()

    def get_queryset(self):
        user = self.request.user
        owner_prefetch = Prefetch(
            'memberships',
            queryset=BusinessMembership.objects.filter(is_owner=True).select_related('user'),
            to_attr='owner_memberships',
        )
        base_qs = Business.objects.select_related('subscription__plan').annotate(
            total_emp_count=Count('employees', distinct=True),
            active_emp_count=Count('employees', filter=Q(employees__status='ACTIVE'), distinct=True),
        ).prefetch_related(owner_prefetch).order_by('-created_at', 'pk')

        if user.is_superuser or user.user_roles.filter(role__is_system=True, role__is_active=True,
            role__code__in=['SUPER_ADMIN', 'SUPPORT_ADMIN', 'BILLING_ADMIN']
        ).exists():
            return base_qs
        return base_qs.filter(memberships__user=user, memberships__is_active=True).distinct()

    def get_serializer(self, *args, **kwargs):
        result = super().get_serializer(*args, **kwargs)
        user = self.request.user
        if self.action in ('list', 'retrieve') and not user.is_superuser:
            platform_roles = set(user.user_roles.filter(
                role__is_system=True, role__is_active=True,
                role__code__in=['SUPER_ADMIN', 'SUPPORT_ADMIN', 'BILLING_ADMIN'],
            ).values_list('role__code', flat=True))
            if platform_roles == {'SUPPORT_ADMIN'}:
                serializer = getattr(result, 'child', result)
                for field in ('subscription', 'plan_price', 'billing_cycle', 'current_period_end',
                              'subscription_status', 'plan_name', 'plan_code'):
                    serializer.fields.pop(field, None)
        return result

    def get_serializer_class(self):
        if self.action == 'list':
            return BusinessListSerializer
        if self.action == 'create':
            return BusinessCreateSerializer
        return BusinessSerializer

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        business = BusinessService.create_business_with_owner(
            user=request.user,
            validated_data=serializer.validated_data
        )
        cache.delete('wp:public_businesses')
        return Response(
            {'success': True, 'data': BusinessSerializer(business).data},
            status=status.HTTP_201_CREATED
        )

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        return Response({'success': True, 'data': BusinessSerializer(instance).data})

    @action(detail=True, methods=['patch'], url_path='employee-prefix')
    @transaction.atomic
    def employee_prefix(self, request, pk=None):
        business = self.get_object()
        if not PermissionService.has_permissions(request.user, business, ['business.update']):
            raise PermissionDenied('Company settings require the business update permission.')
        prefix = request.data.get('prefix')
        if not isinstance(prefix, str) or not (prefix.isascii() and prefix.isalnum() and len(prefix) <= 12):
            return Response({'detail': 'Use 1–12 letters or digits.'}, status=400)
        business = Business.objects.select_for_update().get(pk=business.pk)
        business.settings = {**(business.settings or {}), 'employee_code_prefix': prefix.upper()}
        business.save(update_fields=['settings'])
        return Response({'prefix': prefix.upper()})

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        if not PermissionService.has_permissions(request.user, instance, ['business.update']):
            raise PermissionDenied('Company settings require the business update permission.')
        serializer = BusinessSerializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response({'success': True, 'data': serializer.data})

    @action(detail=True, methods=['get', 'patch'], permission_classes=[permissions.IsAuthenticated, IsBusinessOwner], url_path='settings')
    def business_settings(self, request, pk=None):
        business = self.get_object()
        if not PermissionService.has_permissions(request.user, business, ['business.update']):
            raise PermissionDenied('Company settings require the business update permission.')
        if request.method == 'GET':
            return Response({'success': True, 'data': business.settings})
        business.settings = request.data
        business.save(update_fields=['settings'])
        return Response({'success': True, 'data': business.settings})

    @action(detail=True, methods=['get'], permission_classes=[permissions.IsAuthenticated, IsBusinessMember])
    def stats(self, request, pk=None):
        business = self.get_object()
        if not request.user.is_superuser:
            from apps.accounts.services import PermissionService
            if PermissionService.is_branch_scoped(request.user, business):
                branch_ids = PermissionService.get_accessible_branch_ids(request.user, business)
                stats = {
                    'branches_count': len(branch_ids),
                    'departments_count': business.departments.count(),
                    'employees_count': business.employees.filter(branch_id__in=branch_ids, status='ACTIVE').count(),
                    'total_employees': business.employees.filter(branch_id__in=branch_ids).count()
                }
                return Response({'success': True, 'data': stats})

        stats = {
            'branches_count': business.branches.count(),
            'departments_count': business.departments.count(),
            'employees_count': business.employees.filter(status='ACTIVE').count(),
            'total_employees': business.employees.count()
        }
        return Response({'success': True, 'data': stats})

    @action(detail=True, methods=['post'], url_path='toggle-status')
    @transaction.atomic
    def toggle_status(self, request, pk=None):
        if not (request.user.is_superuser or request.user.user_roles.filter(role__code='SUPER_ADMIN').exists()):
            return Response({'success': False, 'error': {'message': 'Only Super Admin can suspend or activate tenants.'}}, status=status.HTTP_403_FORBIDDEN)
        business = Business.objects.select_for_update().get(pk=self.get_object().pk)
        if 'expected_active' in request.data and request.data['expected_active'] is not business.is_active:
            return Response({'error': {'message': 'Tenant status changed. Refresh before continuing.'}}, status=409)
        business.is_active = not business.is_active
        business.save(update_fields=['is_active', 'updated_at'])
        return Response({'success': True, 'data': BusinessSerializer(business).data})

    @action(detail=False, methods=['get'], permission_classes=[permissions.AllowAny], authentication_classes=[], url_path='public-list')
    def public_list(self, request):
        """Returns list of active registered companies for login company selector dropdown."""
        cached = cache.get('wp:public_businesses')
        if cached is not None:
            return Response({'success': True, 'data': cached})
        businesses = list(Business.objects.filter(is_active=True).values('id', 'name', 'slug', 'city').order_by('name'))
        cache.set('wp:public_businesses', businesses, 30)
        return Response({'success': True, 'data': businesses})

    @action(detail=False, methods=['post'], permission_classes=[permissions.AllowAny], authentication_classes=[], url_path='lookup-by-email')
    def lookup_by_email(self, request):
        """Finds the registered company for a given employee/user work email."""
        email = request.data.get('email', '').strip().lower()
        if not email:
            return Response({'success': True, 'data': None})

        from apps.accounts.models import User
        from apps.employees.models import Employee

        # Check existing user account
        user = User.objects.filter(email__iexact=email).first()
        if user:
            # 1. Check memberships
            membership = user.business_memberships.filter(is_active=True, business__is_active=True).select_related('business').first()
            if membership:
                return Response({
                    'success': True,
                    'data': {
                        'id': str(membership.business.id),
                        'name': membership.business.name,
                        'slug': membership.business.slug,
                        'city': membership.business.city
                    }
                })
            # 2. Check employee profiles
            emp = user.employee_profiles.filter(status='ACTIVE', business__is_active=True).select_related('business').first()
            if emp:
                return Response({
                    'success': True,
                    'data': {
                        'id': str(emp.business.id),
                        'name': emp.business.name,
                        'slug': emp.business.slug,
                        'city': emp.business.city
                    }
                })

        # Check Employee table by email directly
        emp = Employee.objects.filter(email__iexact=email, status='ACTIVE', business__is_active=True).select_related('business').first()
        if emp:
            return Response({
                'success': True,
                'data': {
                    'id': str(emp.business.id),
                    'name': emp.business.name,
                    'slug': emp.business.slug,
                    'city': emp.business.city
                }
            })

        return Response({'success': True, 'data': None})

