from common.pagination import StandardResultsSetPagination
from common.schema import fields, obj
from django.db.models import Count, Prefetch, Q
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import mixins
from common.query import PageQuery, validated_query
from common.workforce import StaffQuery, StaffRecordMixin, linked_employee
from common.mixins import PrivateResponseMixin
from apps.employees.services import business_today
from common.permissions import HasPermission
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from common.mixins import TenantViewSetMixin
from apps.notifications.services import notify_employee, notify_business_managers
from .models import LeaveType, LeaveBalance, LeaveRequest, LeaveTransaction, LeaveApproval
from .serializers import (
    LeaveTypeSerializer, LeaveApplicationSerializer, DecisionSerializer,
    LeaveBalanceSerializer,
    LeaveRequestSerializer,
    LeaveTransactionSerializer
)
from .services import LeaveService


class LeaveTypeViewSet(PrivateResponseMixin, TenantViewSetMixin, viewsets.ModelViewSet):
    def list(self, request, *args, **kwargs):
        validated_query(request, PageQuery)
        return super().list(request, *args, **kwargs)

    serializer_class = LeaveTypeSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'list': [], 'read': ['leave.view'], 'write': ['business.update'], 'reject': ['leave.reject']}
    @property
    def any_permissions(self):
        if self.action == 'list':
            return ('leave.view', 'leave.apply')
        return ()

    queryset = LeaveType.objects.order_by('name', 'pk')
    filterset_fields = ['is_active', 'is_paid']


@extend_schema_view(list=extend_schema(parameters=[StaffQuery]))
class LeaveBalanceViewSet(StaffRecordMixin, viewsets.ModelViewSet):
    serializer_class = LeaveBalanceSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['leave.view'], 'write': ['business.update']}
    filterset_fields = ['year', 'leave_type']
    queryset = LeaveBalance.objects.select_related('employee', 'leave_type').order_by('-year', 'pk')

    def get_queryset(self):
        return super().get_queryset().filter(leave_type__business=getattr(self.request, 'business', None))


class LeaveRequestPagination(StandardResultsSetPagination):
    extra_properties = {
        'summary': obj(**fields('integer', 'pending approved')),
        'balances': {'type': 'array', 'items': obj(
            **fields('string', 'id employee leave_type leave_type_name leave_type_code allocated used carried_forward adjusted available created_at updated_at'),
            year={'type': 'integer'})},
    }


@extend_schema_view(list=extend_schema(parameters=[StaffQuery]))
class LeaveRequestViewSet(StaffRecordMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    pagination_class = LeaveRequestPagination
    serializer_class = LeaveRequestSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['leave.view'], 'approve': ['leave.approve'], 'reject': ['leave.reject'],
                      'create': ['leave.apply']}
    filterset_fields = ['leave_type', 'status']
    queryset = LeaveRequest.objects.select_related('employee', 'leave_type').prefetch_related(
        Prefetch('approvals', queryset=LeaveApproval.objects.select_related('approver'))
    ).order_by('-applied_at', 'pk')

    def get_queryset(self):
        business = getattr(self.request, 'business', None)
        return super().get_queryset().filter(business=business, leave_type__business=business)

    def list(self, request, *args, **kwargs):
        rows = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(rows)
        response = self.get_paginated_response(self.get_serializer(page, many=True).data)
        response.data['summary'] = rows.aggregate(
            approved=Count('pk', filter=Q(status='APPROVED')), pending=Count('pk', filter=Q(status='PENDING')))
        year = business_today(request.business).year
        balances = LeaveBalance.objects.filter(employee__business=request.business, employee__user=request.user,
                                               leave_type__business=request.business, year=year).select_related('leave_type')
        response.data['balances'] = LeaveBalanceSerializer(balances.order_by('leave_type__name', 'pk'), many=True).data
        return response

    @extend_schema(request=LeaveApplicationSerializer)
    def create(self, request, *args, **kwargs):
        business = request.business
        form = LeaveApplicationSerializer(data=request.data, context={'request': request})
        form.is_valid(raise_exception=True)
        employee = linked_employee(request)
        leave_req = LeaveService.apply_leave(employee=employee, **form.validated_data)
        days, leave_type = leave_req.days, leave_req.leave_type
        start_date, end_date = leave_req.start_date, leave_req.end_date

        # Notify business managers about new leave application
        notify_business_managers(
            business=business,
            title="New Leave Request",
            message=f"{employee.full_name} applied for {days} day(s) {leave_type.name} ({start_date} to {end_date}).",
            notif_type='LEAVE',
            exclude_user=request.user, employee=employee,
            data={'leave_request_id': str(leave_req.id), 'employee_id': str(employee.id)}
        )
        notify_employee(
            employee=employee,
            title="Leave Application Submitted",
            message=f"Your {leave_type.name} application for {days} day(s) has been submitted for approval.",
            notif_type='LEAVE',
            data={'leave_request_id': str(leave_req.id)}
        )

        return Response({
            'success': True,
            'data': LeaveRequestSerializer(leave_req).data
        }, status=status.HTTP_201_CREATED)

    @extend_schema(request=DecisionSerializer)
    @action(detail=True, methods=['patch', 'post'])
    def approve(self, request, pk=None):
        req = self.get_object()
        form = DecisionSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        comments = form.validated_data.get('comments', '')
        req = LeaveService.approve_leave(req, approver=request.user, comments=comments)

        notify_employee(
            employee=req.employee,
            title="Leave Request Approved",
            message=f"Your {req.leave_type.name} request ({req.start_date} to {req.end_date}) was approved by {request.user.full_name}." + (f" Note: {comments}" if comments else ""),
            notif_type='LEAVE',
            data={'leave_request_id': str(req.id), 'status': 'APPROVED'}
        )

        return Response({'success': True, 'data': LeaveRequestSerializer(req).data})

    @extend_schema(request=DecisionSerializer)
    @action(detail=True, methods=['patch', 'post'])
    def reject(self, request, pk=None):
        req = self.get_object()
        form = DecisionSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        comments = form.validated_data.get('comments', form.validated_data.get('rejection_reason', ''))
        req = LeaveService.reject_leave(req, approver=request.user, comments=comments)

        notify_employee(
            employee=req.employee,
            title="Leave Request Declined",
            message=f"Your {req.leave_type.name} request ({req.start_date} to {req.end_date}) was declined by management." + (f" Reason: {comments}" if comments else ""),
            notif_type='LEAVE',
            data={'leave_request_id': str(req.id), 'status': 'REJECTED'}
        )

        return Response({'success': True, 'data': LeaveRequestSerializer(req).data})


@extend_schema_view(list=extend_schema(parameters=[StaffQuery]))
class LeaveTransactionViewSet(StaffRecordMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = LeaveTransactionSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['leave.view']}
    queryset = LeaveTransaction.objects.order_by('-created_at', 'pk')

    def get_queryset(self):
        return super().get_queryset().filter(leave_type__business=getattr(self.request, 'business', None))
