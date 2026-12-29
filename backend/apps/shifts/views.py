from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.employees.services import business_today
from apps.notifications.services import notify_employee
from common.mixins import PrivateListMixin, TenantViewSetMixin
from common.pagination import optional_data_page
from common.permissions import HasPermission
from common.query import PageQuery, validated_query
from common.schema import DAY, data_page, fields, obj, page, responses, success
from common.workforce import visible_staff
from .models import Shift, ShiftAssignment
from .serializers import RosterAssignment, RosterEmployee, ShiftAssignmentSerializer, ShiftSerializer
from .services import current_assignments, end_assignment, save_interval, set_shift


def lock_employee(request, employee_id):
    return get_object_or_404(visible_staff(request).select_for_update(of=('self',)), pk=employee_id)


class ShiftViewSet(PrivateListMixin, TenantViewSetMixin, viewsets.ModelViewSet):
    serializer_class = ShiftSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {
        'read': ['shift.view'], 'write': ['shift.create'], 'assign_employee': ['shift.assign'],
        'remove_employee': ['shift.assign'], 'staff': ['shift.assign'],
    }
    queryset = Shift.objects.order_by('name', 'pk')
    filterset_fields = ['type', 'is_active', 'is_overnight']
    search_fields = ['name', 'code']

    def current(self):
        business = self.request.business
        return current_assignments(business, visible_staff(self.request), business_today(business))

    def get_queryset(self):
        qs = super().get_queryset()
        if getattr(self.request, 'business', None) and self.action in ('list', 'retrieve', 'update', 'partial_update'):
            qs = qs.annotate(assigned_count=Count('assignments', filter=Q(assignments__in=self.current())))
        return qs

    def perform_update(self, serializer):
        serializer.save()
        # Activation changes which assignment wins for each employee.
        if 'is_active' in serializer.validated_data:
            serializer.instance.assigned_count = self.current().filter(shift=serializer.instance).count()

    def perform_destroy(self, instance):
        if instance.assignments.exists():
            raise serializers.ValidationError({'detail': 'Deactivate this shift to preserve assignment history.'})
        super().perform_destroy(instance)

    @extend_schema(parameters=[PageQuery], responses=responses(
        page(obj(**fields('string', 'id employee_code first_name last_name department_name'))), paginated=True,
    ))
    @action(detail=False, methods=['get'])
    def staff(self, request):
        employees = visible_staff(request).filter(status='ACTIVE').select_related('department').order_by('first_name', 'pk')
        validated_query(request, PageQuery)
        page = self.paginate_queryset(employees)
        return self.get_paginated_response([{
            'id': str(emp.pk), 'employee_code': emp.employee_code, 'first_name': emp.first_name,
            'last_name': emp.last_name, 'department_name': emp.department.name if emp.department else '',
        } for emp in page])

    @extend_schema(parameters=[PageQuery], responses=responses(data_page(obj(
        **fields('string', 'id employee_id employee_code employee_name department branch'),
        effective_from=DAY, effective_to={**DAY, 'nullable': True},
    ), success={'type': 'boolean'}), paginated=True))
    @action(detail=True, methods=['get'])
    def roster(self, request, pk=None):
        shift = self.get_object()
        assignments, meta = optional_data_page(request, self.current().filter(shift=shift).select_related(
            'employee', 'employee__branch', 'employee__department'
        ).order_by('-effective_from', 'pk'))

        data = [
            {
                'id': str(a.id),
                'employee_id': str(a.employee.id),
                'employee_code': a.employee.employee_code,
                'employee_name': a.employee.full_name,
                'department': a.employee.department.name if a.employee.department else 'General Operations',
                'branch': a.employee.branch.name if a.employee.branch else 'Headquarters',
                'effective_from': a.effective_from,
                'effective_to': a.effective_to,
            }
            for a in assignments
        ]
        return Response({'success': True, 'data': data, **meta})

    @extend_schema(request=RosterAssignment, responses=responses(success(obj(message={'type': 'string'})), not_found=True))
    @action(detail=True, methods=['post'], url_path='assign-employee')
    @transaction.atomic
    def assign_employee(self, request, pk=None):
        shift = self.get_object()
        payload = RosterAssignment(data=request.data)
        payload.is_valid(raise_exception=True)
        emp = lock_employee(request, payload.validated_data['employee_id'])
        start = payload.validated_data.get('effective_from') or business_today(request.business)
        if set_shift(emp, shift, start, request.user):
            times = f'{shift.start_time:%I:%M %p} - {shift.end_time:%I:%M %p}'
            notify_employee(
                employee=emp, title='Shift Assignment Updated',
                message=f'You have been assigned to {shift.name} ({times}) starting {start}.',
                notif_type='ATTENDANCE', data={'shift_id': str(shift.id), 'shift_name': shift.name},
            )
        return Response({'success': True, 'data': {'message': 'Employee assigned to shift successfully.'}})

    @extend_schema(request=RosterEmployee, responses=responses(success(obj(message={'type': 'string'})), not_found=True))
    @action(detail=True, methods=['post'], url_path='remove-employee')
    @transaction.atomic
    def remove_employee(self, request, pk=None):
        shift = self.get_object()
        payload = RosterEmployee(data=request.data)
        payload.is_valid(raise_exception=True)
        emp = lock_employee(request, payload.validated_data['employee_id'])
        end_assignment(shift.assignments.filter(employee=emp), business_today(request.business))
        return Response({'success': True, 'data': {'message': 'Employee unassigned from shift.'}})


class ShiftAssignmentViewSet(PrivateListMixin, viewsets.ModelViewSet):
    serializer_class = ShiftAssignmentSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['shift.view'], 'write': ['shift.assign']}
    filterset_fields = ['employee', 'shift']

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return ShiftAssignment.objects.none()
        return ShiftAssignment.objects.filter(
            employee__in=visible_staff(self.request), shift__business=self.request.business,
        ).select_related('employee', 'shift').order_by('-effective_from', 'pk')

    def get_serializer(self, *args, **kwargs):
        serializer = super().get_serializer(*args, **kwargs)
        if not kwargs.get('many', False) and not getattr(self, 'swagger_fake_view', False):
            serializer.fields['employee'].queryset = visible_staff(self.request)
            serializer.fields['shift'].queryset = Shift.objects.filter(business=self.request.business)
        return serializer

    @transaction.atomic
    def perform_create(self, serializer):
        employee = lock_employee(self.request, serializer.validated_data['employee'].pk)
        serializer.validated_data['employee'] = employee
        save_interval(serializer, self.request.user)

    @transaction.atomic
    def perform_update(self, serializer):
        lock_employee(self.request, serializer.instance.employee_id)
        serializer.instance = self.get_object()
        save_interval(serializer, self.request.user)

    @transaction.atomic
    def perform_destroy(self, instance):
        lock_employee(self.request, instance.employee_id)
        instance = self.get_object()
        today = business_today(self.request.business)
        if instance.effective_from > today:
            instance.delete()
        elif instance.effective_to and instance.effective_to < today:
            raise serializers.ValidationError({'detail': 'Past assignments are retained for history.'})
        else:
            end_assignment(ShiftAssignment.objects.filter(pk=instance.pk), today)
