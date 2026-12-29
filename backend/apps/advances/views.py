from common.pagination import StandardResultsSetPagination
from common.schema import fields, obj
from django.db import transaction
from rest_framework.exceptions import ValidationError
from common.permissions import HasPermission
from django.db.models import Count, Q, Sum
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import mixins
from common.workforce import StaffQuery, StaffRecordMixin, linked_employee, visible_staff
from apps.accounts.services import PermissionService
from django.utils import timezone
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from apps.notifications.services import notify_employee, notify_business_managers
from .models import Advance, Loan, Reimbursement
from .serializers import (
    AdvanceSerializer,
    LoanSerializer,
    AdvanceApplicationSerializer,
    ReimbursementSerializer
)


class FinanceRequestViewSet(StaffRecordMixin, mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    finance = True
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['advance.view'], 'write': ['advance.approve'],
                      'create': ['advance.request'], 'request_advance': ['advance.request']}
    filterset_fields = ['status']

    def get_queryset(self):
        return super().get_queryset().filter(business=getattr(self.request, 'business', None))

    def perform_create(self, serializer):
        serializer.save(business=self.request.business)

    def _pending(self):
        scoped = self.get_object()
        current = type(scoped).objects.select_for_update().get(pk=scoped.pk, business=scoped.business)
        if current.status != 'PENDING':
            raise ValidationError('This request has already been decided.')
        return current


class AdvancePagination(StandardResultsSetPagination):
    extra_properties = {'summary': obj(**fields('integer', 'pending active'), outstanding={'type': 'number'})}


@extend_schema_view(list=extend_schema(parameters=[StaffQuery]))
class AdvanceViewSet(FinanceRequestViewSet):
    pagination_class = AdvancePagination
    serializer_class = AdvanceSerializer
    queryset = Advance.objects.select_related('employee').order_by('-requested_at', 'pk')

    def list(self, request, *args, **kwargs):
        rows = self.filter_queryset(self.get_queryset())
        response = self.get_paginated_response(self.get_serializer(self.paginate_queryset(rows), many=True).data)
        response.data['summary'] = rows.aggregate(
            pending=Count('pk', filter=Q(status='PENDING')),
            active=Count('pk', filter=Q(status__in=['APPROVED', 'DISBURSED', 'DEDUCTING'])),
            outstanding=Sum('remaining_balance', filter=Q(status__in=['DISBURSED', 'DEDUCTING']), default=0),
        )
        return response

    @extend_schema(request=AdvanceApplicationSerializer)
    def create(self, request, *args, **kwargs):
        return self._create_advance(request)

    def _locked_record(self, *allowed):
        scoped = self.get_object()
        current = Advance.objects.select_for_update().get(pk=scoped.pk, business_id=scoped.business_id)
        if current.status not in allowed:
            raise ValidationError('The status has changed. Refresh before continuing.')
        return current

    @extend_schema(request=AdvanceApplicationSerializer)
    @action(detail=False, methods=['post'], url_path='request')
    def request_advance(self, request):
        return self._create_advance(request)

    def _create_advance(self, request):
        business = request.business
        form = AdvanceApplicationSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        fields = form.validated_data
        employee_id = fields.get('employee')
        is_manager = bool(employee_id and self.action == 'create' and
                          PermissionService.has_permissions(request.user, business, ['advance.approve']))
        if is_manager:
            employee = visible_staff(request, finance=True).filter(pk=employee_id).first()
            if not employee:
                raise ValidationError({'employee': ['Select an employee in your workspace.']})
            initial_status = fields.get('status', Advance.Status.APPROVED)
        else:
            employee = linked_employee(request)
            if employee_id and employee_id != employee.pk:
                raise ValidationError({'employee': ['You can only request your own advance.']})
            if fields.get('status', 'PENDING') != 'PENDING':
                raise ValidationError({'status': ['Approval permission is required.']})
            initial_status = Advance.Status.PENDING
        amount = fields['amount']
        adv = Advance.objects.create(
            business=business, employee=employee, amount=amount, remaining_balance=amount,
            monthly_deduction=fields['monthly_deduction'], reason=fields['reason'], status=initial_status,
            approved_by=request.user if initial_status == Advance.Status.APPROVED else None,
            approved_at=timezone.now() if initial_status == Advance.Status.APPROVED else None,
        )

        # Send Notifications
        if employee_id and is_manager:
            status_verb = "approved and recorded" if adv.status == Advance.Status.APPROVED else "entered"
            notify_employee(
                employee=employee,
                title="Salary Advance Granted",
                message=f"A salary advance of ₹{amount:,.2f} has been {status_verb} for you by management.",
                notif_type='PAYROLL',
                data={'advance_id': str(adv.id), 'amount': str(adv.amount), 'status': adv.status}
            )
        else:
            notify_business_managers(
                business=business,
                title="New Advance Request",
                message=f"{employee.full_name} has requested a salary advance of ₹{amount:,.2f}.",
                notif_type='PAYROLL',
                exclude_user=request.user, employee=employee,
                data={'advance_id': str(adv.id), 'employee_id': str(employee.id), 'amount': str(adv.amount)}
            )
            notify_employee(
                employee=employee,
                title="Advance Request Submitted",
                message=f"Your advance request for ₹{amount:,.2f} has been submitted to management for review.",
                notif_type='PAYROLL',
                data={'advance_id': str(adv.id), 'amount': str(adv.amount), 'status': adv.status}
            )

        return Response({
            'success': True,
            'data': AdvanceSerializer(adv).data
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch', 'post'])
    @transaction.atomic
    def approve(self, request, pk=None):
        adv = self._locked_record('PENDING')
        adv.status = Advance.Status.APPROVED
        adv.approved_by = request.user
        adv.approved_at = timezone.now()
        adv.save(update_fields=['status', 'approved_by', 'approved_at', 'updated_at'])

        notify_employee(
            employee=adv.employee,
            title="Salary Advance Approved",
            message=f"Your salary advance request of ₹{adv.amount:,.2f} has been approved by management.",
            notif_type='PAYROLL',
            data={'advance_id': str(adv.id), 'amount': str(adv.amount), 'status': adv.status}
        )

        return Response({'success': True, 'data': AdvanceSerializer(adv).data})

    @action(detail=True, methods=['patch', 'post'])
    @transaction.atomic
    def reject(self, request, pk=None):
        adv = self._locked_record('PENDING')
        adv.status = Advance.Status.REJECTED
        adv.save(update_fields=['status', 'updated_at'])

        notify_employee(
            employee=adv.employee,
            title="Salary Advance Declined",
            message=f"Your salary advance request of ₹{adv.amount:,.2f} was declined by management.",
            notif_type='PAYROLL',
            data={'advance_id': str(adv.id), 'amount': str(adv.amount), 'status': adv.status}
        )

        return Response({'success': True, 'data': AdvanceSerializer(adv).data})

    @action(detail=True, methods=['patch', 'post'])
    @transaction.atomic
    def disburse(self, request, pk=None):
        adv = self._locked_record('APPROVED')
        adv.status = Advance.Status.DISBURSED
        adv.paid_at = timezone.now()
        adv.save(update_fields=['status', 'paid_at', 'updated_at'])

        notify_employee(
            employee=adv.employee,
            title="Salary Advance Disbursed",
            message=f"Your salary advance of ₹{adv.amount:,.2f} has been paid and disbursed to your account.",
            notif_type='PAYROLL',
            data={'advance_id': str(adv.id), 'amount': str(adv.amount), 'status': adv.status}
        )

        return Response({'success': True, 'data': AdvanceSerializer(adv).data})


@extend_schema_view(list=extend_schema(parameters=[StaffQuery]))
class LoanViewSet(FinanceRequestViewSet):
    serializer_class = LoanSerializer
    queryset = Loan.objects.select_related('employee').prefetch_related('repayments').order_by('-created_at', 'pk')

    @action(detail=True, methods=['patch', 'post'])
    @transaction.atomic
    def approve(self, request, pk=None):
        loan = self._pending()
        loan.status = Loan.Status.ACTIVE
        loan.approved_by = request.user
        loan.disbursed_at = timezone.now()
        loan.save(update_fields=['status', 'approved_by', 'disbursed_at', 'updated_at'])
        return Response({'success': True, 'data': LoanSerializer(loan).data})


@extend_schema_view(list=extend_schema(parameters=[StaffQuery]))
class ReimbursementViewSet(FinanceRequestViewSet):
    serializer_class = ReimbursementSerializer
    queryset = Reimbursement.objects.select_related('employee').order_by('-submitted_at', 'pk')

    @action(detail=True, methods=['patch', 'post'])
    @transaction.atomic
    def approve(self, request, pk=None):
        rb = self._pending()
        rb.status = Reimbursement.Status.APPROVED
        rb.approved_by = request.user
        rb.save(update_fields=['status', 'approved_by', 'updated_at'])
        return Response({'success': True, 'data': ReimbursementSerializer(rb).data})
