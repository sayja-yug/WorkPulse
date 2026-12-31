from django.core.cache import cache
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import viewsets, permissions, serializers, status
from rest_framework.decorators import action
from rest_framework.response import Response
from common.mixins import PrivateListMixin
from common.query import PageQuery, validated_query
from common.schema import responses, success
from common.permissions import IsSuperAdmin, IsBusinessOwner, IsBusinessMember
from apps.accounts.services import PermissionService
from rest_framework.exceptions import PermissionDenied
from .models import Business, BusinessMembership
from .serializers import (
    BusinessSerializer,
    employee_prefix as validate_prefix,
    BusinessListSerializer,
    BusinessCreateSerializer,
    BusinessMembershipSerializer
)
from .services import BusinessService


class CompanyQuery(PageQuery):
    search = serializers.CharField(max_length=150, required=False, allow_blank=True)
    plan = serializers.CharField(max_length=50, required=False)
    state = serializers.ChoiceField(choices=['ACTIVE', 'SUSPENDED'], required=False)


@extend_schema_view(list=extend_schema(parameters=[CompanyQuery]))
class BusinessViewSet(PrivateListMixin, viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]

    http_method_names = ['get', 'post', 'put', 'patch', 'head', 'options']

    def get_permissions(self):
        if self.action == 'create':
            return [permissions.IsAuthenticated(), (IsSuperAdmin | IsBusinessOwner)()]
        if self.action == 'toggle_status':
            return [permissions.IsAuthenticated(), IsSuperAdmin()]
        return super().get_permissions()

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return Business.objects.none()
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

        platform = user.is_superuser or user.user_roles.filter(
            role__is_system=True, role__is_active=True,
            role__code__in=['SUPER_ADMIN', 'SUPPORT_ADMIN', 'BILLING_ADMIN'],
        ).exists()
        if not platform:
            base_qs = base_qs.filter(memberships__user=user, memberships__is_active=True).distinct()
        if self.action == 'list':
            query = validated_query(self.request, CompanyQuery)
            if query.get('state'):
                base_qs = base_qs.filter(is_active=query['state'] == 'ACTIVE')
            if query.get('plan'):
                if not user.is_superuser and not user.user_roles.filter(
                    role__is_system=True, role__is_active=True, role__code__in=['SUPER_ADMIN', 'BILLING_ADMIN'],
                ).exists():
                    raise PermissionDenied('Plan filters require billing access.')
                base_qs = base_qs.filter(subscription__plan__code__iexact=query['plan'])
            term = query.get('search')
            if term:
                owners = BusinessMembership.objects.filter(
                    Q(user__first_name__icontains=term) | Q(user__last_name__icontains=term) |
                    Q(user__email__icontains=term), is_owner=True, is_active=True,
                ).values('business_id')
                base_qs = base_qs.filter(Q(name__icontains=term) | Q(slug__icontains=term) |
                                         Q(city__icontains=term) | Q(pk__in=owners))
        return base_qs

    def get_serializer(self, *args, **kwargs):
        result = super().get_serializer(*args, **kwargs)
        if getattr(self, 'swagger_fake_view', False):
            return result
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

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        business = BusinessService.create_business_with_owner(
            user=request.user,
            validated_data=serializer.validated_data
        )
        request.audit_business = business
        transaction.on_commit(lambda: cache.delete('wp:public_businesses'))
        return Response(
            {'success': True, 'data': BusinessSerializer(business).data},
            status=status.HTTP_201_CREATED
        )

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        return Response({'success': True, 'data': self.get_serializer(instance).data})

    @action(detail=True, methods=['patch'], url_path='employee-prefix')
    @transaction.atomic
    def employee_prefix(self, request, pk=None):
        business = self.get_object()
        if not PermissionService.has_permissions(request.user, business, ['business.update']):
            raise PermissionDenied('Company settings require the business update permission.')
        prefix = validate_prefix(request.data.get('prefix') if isinstance(request.data, dict) else None)
        business = Business.objects.select_for_update().get(pk=business.pk)
        business.settings = self.get_serializer(business).validate_settings({'employee_code_prefix': prefix})
        business.save(update_fields=['settings', 'updated_at'])
        request.audit_business = business
        return Response({'prefix': prefix})

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        if not PermissionService.has_permissions(request.user, instance, ['business.update']):
            raise PermissionDenied('Company settings require the business update permission.')
        instance = Business.objects.select_for_update().get(pk=instance.pk)
        serializer = self.get_serializer(instance, data=request.data, partial=kwargs.get('partial', False))
        serializer.is_valid(raise_exception=True)
        if 'settings' in serializer.validated_data and serializer.validated_data['settings'] != instance.settings:
            if not IsBusinessOwner().has_permission(request, self) or request.business.pk != instance.pk:
                raise PermissionDenied('Only the selected company owner can change these settings.')
        serializer.save()
        request.audit_business = instance
        transaction.on_commit(lambda: cache.delete('wp:public_businesses'))
        return Response({'success': True, 'data': serializer.data})

    @extend_schema(request={'type': 'object'}, responses=responses(success({'type': 'object'}), not_found=True))
    @action(detail=True, methods=['get', 'patch'], permission_classes=[permissions.IsAuthenticated, IsBusinessOwner], url_path='settings')
    @transaction.atomic
    def business_settings(self, request, pk=None):
        business = self.get_object()
        if business.pk != request.business.pk:
            raise PermissionDenied('Select this company before editing its settings.')
        if not PermissionService.has_permissions(request.user, business, ['business.update']):
            raise PermissionDenied('Company settings require the business update permission.')
        if request.method == 'GET':
            return Response({'success': True, 'data': business.settings})
        business = Business.objects.select_for_update().get(pk=business.pk)
        serializer = self.get_serializer(business, data={'settings': request.data}, partial=True)
        serializer.is_valid(raise_exception=True)
        business.settings = serializer.validated_data['settings']
        business.save(update_fields=['settings', 'updated_at'])
        request.audit_business = business
        return Response({'success': True, 'data': business.settings})

    @action(detail=True, methods=['get'], permission_classes=[permissions.IsAuthenticated, IsBusinessMember])
    def stats(self, request, pk=None):
        from apps.branches.models import Branch, Department
        from apps.employees.models import Employee

        business = self.get_object()
        branches = Branch.objects.filter(business=business)
        departments = Department.objects.filter(business=business)
        employees = Employee.objects.filter(business=business)

        if not request.user.is_superuser:
            from apps.accounts.services import PermissionService
            if PermissionService.is_branch_scoped(request.user, business):
                branch_ids = PermissionService.get_accessible_branch_ids(request.user, business)
                stats = {
                    'branches_count': len(branch_ids),
                    'departments_count': departments.count(),
                    'employees_count': employees.filter(branch_id__in=branch_ids, status='ACTIVE').count(),
                    'total_employees': employees.filter(branch_id__in=branch_ids).count()
                }
                return Response({'success': True, 'data': stats})

        stats = {
            'branches_count': branches.count(),
            'departments_count': departments.count(),
            'employees_count': employees.filter(status='ACTIVE').count(),
            'total_employees': employees.count()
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
        request.audit_business = business
        transaction.on_commit(lambda: cache.delete('wp:public_businesses'))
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

