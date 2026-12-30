from itertools import groupby

from django.db import transaction
from django.db.models import Count, F, Prefetch, prefetch_related_objects
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import permissions, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.attendance.models import AttendanceRecord
from apps.attendance.scope import business_zone
from common.mixins import PrivateResponseMixin, TenantViewSetMixin
from common.permissions import HasPermission
from common.query import filter_month, validated_query
from common.schema import DAY, fields, obj, page, responses
from .scope import CompanyPayrollMixin, statement_employees
from .statements import pending_periods, monthly_statements
from .models import (
    SalaryComponent,
    SalaryTemplate,
    EmployeeSalaryStructure,
    PayrollRun,
    PayrollItem,
    Payslip,
    SalaryPayment
)
from .serializers import (
    SalaryComponentSerializer,
    SalaryTemplateSerializer,
    EmployeeSalaryStructureSerializer,
    PayrollRunSerializer,
    DisbursementSerializer, EarningsQuery, PayrollPolicySerializer, PayslipQuery, RunQuery,
    PayslipSerializer,
    SalaryPaymentSerializer
)
from .services import PayrollService


WAGES = obj(
    month={'type': 'string'}, **fields('number', 'hours regular overtime days basic overtime_pay gross'),
    **fields('integer', 'assumed incomplete'),
    long_days={'type': 'array', 'items': obj(date=DAY, hours={'type': 'number'})},
)
PROVISIONAL = page(obj(
    **WAGES['properties'], **fields('string', 'employee employee_name employee_code'),
    period=DAY, rate={'type': 'number', 'nullable': True}, current={'type': 'boolean'},
    **fields('number', 'multiplier pf tax advance net'),
))
EARNINGS = obj(months={'type': 'array', 'items': WAGES}, rate={'type': 'number'}, missing_rate={'type': 'boolean'})


def run_items():
    return Prefetch('items', queryset=PayrollItem.objects.select_related('employee').prefetch_related('components'))


class SalaryComponentViewSet(TenantViewSetMixin, viewsets.ModelViewSet):
    serializer_class = SalaryComponentSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['payroll.view'], 'write': ['payroll.calculate'], 'approve': ['payroll.approve'], 'disburse': ['payroll.approve']}
    queryset = SalaryComponent.objects.all()
    filterset_fields = ['type', 'is_active']


class SalaryTemplateViewSet(TenantViewSetMixin, viewsets.ModelViewSet):
    serializer_class = SalaryTemplateSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['payroll.view'], 'write': ['payroll.calculate'], 'approve': ['payroll.approve'], 'disburse': ['payroll.approve']}
    queryset = SalaryTemplate.objects.all()


class EmployeeSalaryStructureViewSet(PrivateResponseMixin, CompanyPayrollMixin, viewsets.ModelViewSet):
    serializer_class = EmployeeSalaryStructureSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['payroll.view'], 'write': ['payroll.calculate'], 'approve': ['payroll.approve'], 'disburse': ['payroll.approve']}

    def get_queryset(self):
        business = getattr(self.request, 'business', None)
        return EmployeeSalaryStructure.objects.filter(
            business=business, employee__business=business).select_related('employee').order_by('-effective_from', 'pk')

    def perform_create(self, serializer):
        business = getattr(self.request, 'business', None)
        serializer.save(business=business, created_by=self.request.user)


@extend_schema_view(list=extend_schema(parameters=[RunQuery]))
class PayrollRunViewSet(PrivateResponseMixin, CompanyPayrollMixin, TenantViewSetMixin, viewsets.ModelViewSet):
    serializer_class = PayrollRunSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['payroll.view'], 'write': ['payroll.calculate'], 'approve': ['payroll.approve'], 'disburse': ['payroll.approve']}
    queryset = PayrollRun.objects.order_by('-period_start', 'pk')
    filterset_fields = ['status']

    def get_queryset(self):
        rows = super().get_queryset()
        if self.action == 'list':
            query = validated_query(self.request, RunQuery)
            rows = filter_month(rows, 'period_start', query.get('month'))
        if self.action in ('list', 'retrieve'):
            rows = rows.annotate(items_total=Count('items')).prefetch_related(run_items())
        return rows

    @transaction.atomic
    def perform_update(self, serializer):
        serializer.instance = self._locked_record('DRAFT')
        serializer.save()

    @transaction.atomic
    def perform_destroy(self, instance):
        self._locked_record('DRAFT').delete()

    def _locked_record(self, *allowed):
        scoped = self.get_object()
        current = PayrollRun.objects.select_for_update().get(pk=scoped.pk, business_id=scoped.business_id)
        if current.status not in allowed:
            raise ValidationError('The status has changed. Refresh before continuing.')
        return current

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def calculate(self, request, pk=None):
        payroll_run = self._locked_record('DRAFT', 'REVIEW')
        PayrollService.calculate_payroll_run(payroll_run)
        prefetch_related_objects([payroll_run], run_items())
        return Response({'success': True, 'data': PayrollRunSerializer(payroll_run).data})

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def approve(self, request, pk=None):
        payroll_run = self._locked_record('REVIEW')
        PayrollService.approve_and_lock(payroll_run, approved_by=request.user)
        prefetch_related_objects([payroll_run], run_items())
        return Response({'success': True, 'data': PayrollRunSerializer(payroll_run).data})

    @extend_schema(request=DisbursementSerializer)
    @action(detail=True, methods=['post'])
    @transaction.atomic
    def disburse(self, request, pk=None):
        """Execute salary disbursement for an approved or locked payroll run."""
        payroll_run = self._locked_record('APPROVED', 'LOCKED')
        if payroll_run.status == PayrollRun.Status.LOCKED and payroll_run.pay_date:
            raise ValidationError('This payroll has already been disbursed.')
        form = DisbursementSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        count = PayrollService.disburse(payroll_run, request.user, **form.validated_data)
        prefetch_related_objects([payroll_run], run_items())
        return Response({
            'success': True,
            'data': {
                'payroll_run': PayrollRunSerializer(payroll_run).data,
                'disbursed_count': count,
                'total_disbursed': str(payroll_run.total_net),
                'message': f'Successfully disbursed {count} employee salaries via {form.validated_data["payment_mode"]}.'
            }
        })

    @extend_schema(methods=['POST'], request=PayrollPolicySerializer)
    @action(detail=False, methods=['get', 'post'], url_path='policy')
    def policy(self, request):
        if request.method == 'GET':
            return Response({'success': True, 'data': PayrollService.get_company_policy(request.business)})
        form = PayrollPolicySerializer(data=request.data)
        form.is_valid(raise_exception=True)
        policy = PayrollService.update_policy(request.business, form.validated_data)
        return Response({'success': True, 'data': policy,
                         'message': 'Company payroll & overtime policy saved successfully.'})


@extend_schema_view(list=extend_schema(parameters=[PayslipQuery]))
class PayslipViewSet(PrivateResponseMixin, viewsets.ReadOnlyModelViewSet):
    queryset = Payslip.objects.none()
    serializer_class = PayslipSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': []}
    any_permissions = ['payroll.view', 'payroll.view_own']

    @extend_schema(parameters=[PayslipQuery], filters=False, responses=responses(PROVISIONAL, paginated=True))
    @action(detail=False, methods=['get'], url_path='provisional')
    def provisional(self, request):
        query = validated_query(request, PayslipQuery)
        business = request.business
        employees = statement_employees(request, query).filter(salary_type='HOURLY')
        records = AttendanceRecord.objects.filter(business=business, employee__in=employees)
        records = filter_month(records, 'date', query.get('month'))
        page = self.paginate_queryset(pending_periods(records, business))
        return self.get_paginated_response(monthly_statements(records, business, page))

    MAX_EARNINGS_MONTHS = 12

    @extend_schema(parameters=[EarningsQuery], filters=False, responses=responses(EARNINGS, not_found=True))
    @action(detail=False, methods=['get'], url_path='hourly-earnings')
    def hourly_earnings(self, request):
        from calendar import monthrange
        query = validated_query(request, EarningsQuery)
        business = request.business
        employee = get_object_or_404(statement_employees(request, query), pk=query['employee'])
        if employee.salary_type != 'HOURLY':
            return Response({'months': []})
        today = timezone.localdate(timezone=business_zone(business))
        structures = list(
            EmployeeSalaryStructure.objects.filter(
                business=business, employee_id=employee.pk, effective_from__lte=today,
            ).order_by('-effective_from', '-created_at', '-pk').values_list(
                'base_salary', 'effective_from', 'effective_to',
            )
        )

        def rate_for(start, end):
            for salary, eff_from, eff_to in structures:
                if eff_from <= end and (eff_to is None or eff_to >= start):
                    return salary
            return None

        records = employee.attendance_records.filter(business=business, date__lte=today)
        records = PayrollService.with_half_leave(
            filter_month(records, 'date', query.get('month')), business
        ).order_by('-date').values_list(
            'employee_id', 'date', 'status', 'source', 'working_hours', 'check_in', 'check_out', 'half_leave',
            named=True,
        )
        months = []
        latest_rate = None
        missing_any = False
        truncated = False
        unbounded = 'month' not in query
        for month_start, rows in groupby(records.iterator(chunk_size=500), lambda r: r.date.replace(day=1)):
            if unbounded and len(months) >= self.MAX_EARNINGS_MONTHS:
                truncated = True
                break
            month_end = month_start.replace(day=monthrange(month_start.year, month_start.month)[1])
            rate = rate_for(month_start, month_end)
            if not rate or rate <= 0:
                missing_any = True
                continue
            if latest_rate is None:
                latest_rate = rate
            month_policy = PayrollService.get_company_policy(business, as_of=month_end)
            wages = PayrollService.hourly_earnings(rows, rate, month_policy)
            months.append({'month': month_start.strftime('%B %Y'), **wages})
        if not months:
            if query.get('month') or missing_any:
                return Response({'months': [], 'missing_rate': True})
            rate = rate_for(today, today)
            if not rate or rate <= 0:
                return Response({'months': [], 'missing_rate': True})
            latest_rate = rate
        payload = {'months': months, 'rate': latest_rate}
        if truncated:
            payload['truncated'] = True
        return Response(payload)

    def get_queryset(self):
        query = validated_query(self.request, PayslipQuery)
        employees = statement_employees(self.request, query)
        business = self.request.business
        slips = Payslip.objects.filter(
            business=business, employee__in=employees, employee_id=F('payroll_item__employee_id'),
            payroll_item__payroll_run__business=business,
        )
        return filter_month(slips, 'payroll_item__payroll_run__period_start', query.get('month')).select_related(
            'employee', 'employee__department', 'employee__designation', 'payroll_item'
        ).prefetch_related('payroll_item__components').order_by('-generated_at', 'pk')


class SalaryPaymentViewSet(PrivateResponseMixin, CompanyPayrollMixin, viewsets.ReadOnlyModelViewSet):
    """Read-only payment register. All settlements must use payroll run disbursement."""
    serializer_class = SalaryPaymentSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['payroll.view'], 'write': ['payroll.approve']}

    def get_queryset(self):
        business = getattr(self.request, 'business', None)
        return SalaryPayment.objects.filter(
            payroll_item__payroll_run__business=business, employee__business=business,
            employee_id=F('payroll_item__employee_id')).select_related('employee').order_by('-payment_date', 'pk')

