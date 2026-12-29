from django.db import transaction
from django.db.models import Count, Prefetch, Q
from drf_spectacular.utils import extend_schema
from rest_framework import viewsets, permissions, serializers
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from apps.accounts.services import PermissionService
from common.mixins import PrivateListMixin, TenantViewSetMixin
from common.permissions import HasPermission
from common.query import PageQuery, validated_query
from common.schema import fields, obj, page, responses
from .models import Branch, Department, Designation
from .serializers import BranchSerializer, DepartmentSerializer, DesignationSerializer, manager_assignments


class OrganizationViewSet(PrivateListMixin, TenantViewSetMixin, viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': [], 'write': ['business.update']}

    def perform_destroy(self, instance):
        if instance.employees.exists() or (isinstance(instance, Branch) and instance.user_role_assignments.exists()):
            raise serializers.ValidationError({'detail': 'Reassign linked staff and roles or deactivate this record.'})
        super().perform_destroy(instance)

    @property
    def any_permissions(self):
        if self.request.method in permissions.SAFE_METHODS:
            return ('business.view', 'business.update', 'employee.view', 'employee.create',
                    'employee.update', 'attendance.view', 'attendance.mark', 'shift.view', 'shift.assign')
        return ()


class BranchViewSet(OrganizationViewSet):
    serializer_class = BranchSerializer
    permission_map = {**OrganizationViewSet.permission_map, 'manager_options': ['role.assign', 'business.update']}

    queryset = Branch.objects.all()
    filterset_fields = ['is_active', 'is_head_office', 'city']
    search_fields = ['name', 'code', 'city']

    def eligible_managers(self):
        from apps.businesses.models import BusinessMembership
        if PermissionService.is_branch_scoped(self.request.user, self.request.business):
            raise PermissionDenied('A company administrator must assign branch managers.')
        return BusinessMembership.objects.filter(
            business=self.request.business, is_active=True, is_owner=False,
            user__is_active=True, user__is_superuser=False,
        ).exclude(user=self.request.user)

    @extend_schema(parameters=[PageQuery], responses=responses(
        page(obj(**fields('string', 'id full_name email'))), paginated=True,
    ))
    @action(detail=False, methods=['get'], url_path='manager-options')
    def manager_options(self, request):
        validated_query(request, PageQuery)
        members = self.eligible_managers().select_related('user').order_by('user__first_name', 'user__email', 'pk')
        return self.get_paginated_response([{
            'id': str(m.user_id), 'full_name': m.user.full_name, 'email': m.user.email,
        } for m in self.paginate_queryset(members)])

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        business = getattr(self.request, 'business', None)
        if business and not user.is_superuser:
            if PermissionService.is_branch_scoped(user, business):
                branch_ids = PermissionService.get_accessible_branch_ids(user, business)
                qs = qs.filter(id__in=branch_ids)
        if not business:
            return qs.none()
        return qs.annotate(
            staff_count=Count('employees', filter=Q(employees__business=business))
        ).prefetch_related(
            Prefetch('user_role_assignments', queryset=manager_assignments(business.pk), to_attr='branch_managers')
        ).order_by('name', 'pk')

    @transaction.atomic
    def perform_create(self, serializer):
        business = self.request.business
        if PermissionService.is_branch_scoped(self.request.user, business):
            raise PermissionDenied('Your scope is limited to existing assigned branches.')
        manager_id = serializer.validated_data.pop('manager_id', None)
        super().perform_create(serializer)
        if manager_id:
            self._assign_branch_manager(serializer.instance, manager_id)

    @transaction.atomic
    def perform_update(self, serializer):
        branch = Branch.objects.select_for_update().get(pk=serializer.instance.pk)
        serializer.instance = branch
        if 'manager_id' in serializer.validated_data:
            self._assign_branch_manager(branch, serializer.validated_data.pop('manager_id'))
        super().perform_update(serializer)

    def _assign_branch_manager(self, branch, manager_id):
        from apps.accounts.models import Role, UserRole
        from apps.employees.models import Employee

        business = self.request.business
        actor = self.request.user
        role = Role.objects.filter(code='BRANCH_MANAGER', is_system=True, is_active=True).first()
        if not role or not PermissionService.has_permissions(actor, business, ['role.assign']) or not PermissionService.can_delegate_role(actor, business, role):
            raise PermissionDenied('Assigning a branch manager requires delegation of the branch manager role.')
        eligible = self.eligible_managers()
        assignments = UserRole.objects.filter(branch=branch, role=role, business=business)
        if not manager_id:
            assignments.delete()
            return
        member = eligible.filter(user_id=manager_id).first()
        if not member:
            employee = Employee.objects.filter(pk=manager_id, business=business).first()
            member = eligible.filter(user_id=employee.user_id).first() if employee and employee.user_id else None
        if not member:
            raise serializers.ValidationError({'manager_id': 'Select an active company member with a linked account.'})
        assignments.exclude(user_id=member.user_id).delete()
        UserRole.objects.update_or_create(user_id=member.user_id, business=business, role=role,
                                          defaults={'branch': branch})

    def perform_destroy(self, instance):
        user = self.request.user
        business = getattr(self.request, 'business', None)
        if business and not user.is_superuser and PermissionService.is_branch_scoped(user, business):
            raise PermissionDenied("Branch managers cannot delete branches.")
        super().perform_destroy(instance)


class DepartmentViewSet(OrganizationViewSet):
    serializer_class = DepartmentSerializer
    queryset = Department.objects.select_related('head').order_by('name', 'pk')
    filterset_fields = ['is_active']
    search_fields = ['name', 'code']


class DesignationViewSet(OrganizationViewSet):
    serializer_class = DesignationSerializer
    queryset = Designation.objects.order_by('level', 'name', 'pk')
    filterset_fields = ['is_active', 'level']
    search_fields = ['name']

