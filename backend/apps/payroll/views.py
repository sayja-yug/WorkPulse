from django.db import transaction
from rest_framework.exceptions import ValidationError
from common.permissions import HasPermission
from django.db.models import Count, Prefetch, prefetch_related_objects
from django.utils import timezone
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from common.mixins import TenantViewSetMixin
from apps.notifications.services import notify_employee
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
    PayrollItemSerializer,
    PayslipSerializer,
    SalaryPaymentSerializer
)
from .services import PayrollService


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


class EmployeeSalaryStructureViewSet(viewsets.ModelViewSet):
    serializer_class = EmployeeSalaryStructureSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['payroll.view'], 'write': ['payroll.calculate'], 'approve': ['payroll.approve'], 'disburse': ['payroll.approve']}

    def get_queryset(self):
        business = getattr(self.request, 'business', None)
        return EmployeeSalaryStructure.objects.filter(employee__business=business)

    def perform_create(self, serializer):
        business = getattr(self.request, 'business', None)
        serializer.save(business=business, created_by=self.request.user)


class PayrollRunViewSet(TenantViewSetMixin, viewsets.ModelViewSet):
    serializer_class = PayrollRunSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['payroll.view'], 'write': ['payroll.calculate'], 'approve': ['payroll.approve'], 'disburse': ['payroll.approve']}
    queryset = PayrollRun.objects.annotate(items_total=Count('items', distinct=True)).prefetch_related('items__components', 'items__employee').order_by('-period_start', 'pk')
    filterset_fields = ['status']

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
        prefetch_related_objects([payroll_run], Prefetch(
            'items', queryset=PayrollItem.objects.select_related('employee').prefetch_related('components')
        ))
        return Response({'success': True, 'data': PayrollRunSerializer(payroll_run).data})

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def approve(self, request, pk=None):
        payroll_run = self._locked_record('REVIEW')
        try:
            PayrollService.approve_and_lock(payroll_run, approved_by=request.user)
            return Response({'success': True, 'data': PayrollRunSerializer(payroll_run).data})
        except Exception as e:
            return Response(
                {'success': False, 'error': {'message': f'Approval failed: {str(e)}'}},
                status=status.HTTP_400_BAD_REQUEST
            )

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def disburse(self, request, pk=None):
        """Execute salary disbursement for an approved or locked payroll run."""
        payroll_run = self._locked_record('APPROVED', 'LOCKED')
        if payroll_run.status == PayrollRun.Status.LOCKED and payroll_run.pay_date:
            raise ValidationError('This payroll has already been disbursed.')
        if not payroll_run.items.exists():
            raise ValidationError('There are no salaries to disburse.')

        payment_mode = request.data.get('payment_mode', SalaryPayment.Mode.BANK_TRANSFER)
        payment_date = request.data.get('payment_date') or timezone.now().date()
        reference_number = request.data.get('reference_number', '')

        created_payments = []
        for item in payroll_run.items.all():
            payment, _ = SalaryPayment.objects.get_or_create(
                payroll_item=item,
                defaults={
                    'employee': item.employee,
                    'amount': item.net_salary,
                    'payment_mode': payment_mode,
                    'payment_date': payment_date,
                    'reference_number': reference_number,
                    'status': SalaryPayment.Status.COMPLETED,
                    'paid_by': request.user
                }
            )
            created_payments.append(payment)

        payroll_run.pay_date = payment_date
        payroll_run.status = PayrollRun.Status.LOCKED
        payroll_run.save(update_fields=['pay_date', 'status', 'updated_at'])

        # Notify all employees whose salary was disbursed
        for item in payroll_run.items.select_related('employee'):
            notify_employee(
                employee=item.employee,
                title="Salary Disbursed",
                message=f"Your salary for {payroll_run.name} (Net: ₹{item.net_salary:,.2f}) has been disbursed via {payment_mode}.",
                notif_type='PAYROLL',
                data={'payroll_run_id': str(payroll_run.id), 'net_salary': str(item.net_salary)}
            )

        return Response({
            'success': True,
            'data': {
                'payroll_run': PayrollRunSerializer(payroll_run).data,
                'disbursed_count': len(created_payments),
                'total_disbursed': str(payroll_run.total_net),
                'message': f'Successfully disbursed {len(created_payments)} employee salaries via {payment_mode}.'
            }
        })

    @action(detail=False, methods=['get', 'post'], url_path='policy')
    def policy(self, request):
        """Retrieve or update company payroll, work hours, overtime and deduction rules."""
        business = getattr(request, 'business', None)
        if not business:
            business_id = request.headers.get('X-Business-ID') or request.META.get('HTTP_X_BUSINESS_ID')
            if business_id:
                from apps.businesses.models import Business
                business = Business.objects.filter(id=business_id).first()
            elif getattr(request.user, 'active_business', None):
                business = request.user.active_business

        if not business:
            membership = request.user.business_memberships.first()
            if membership:
                business = membership.business

        if not business:
            return Response(
                {'success': False, 'error': {'message': 'No active business context found.'}},
                status=status.HTTP_400_BAD_REQUEST
            )

        settings = business.settings or {}
        policy_data = {
            'standard_daily_hours': 8.0,
            'standard_weekly_hours': 40.0,
            'enable_overtime': True,
            'overtime_multiplier': 1.5,
            'enable_shortfall_deduction': True,
            'enable_unpaid_leave_deduction': True,
        }
        if isinstance(settings.get('payroll_policy'), dict):
            policy_data.update(settings['payroll_policy'])

        if request.method == 'POST':
            data = request.data
            try:
                policy_data['standard_daily_hours'] = float(data.get('standard_daily_hours', policy_data['standard_daily_hours']))
                policy_data['standard_weekly_hours'] = float(data.get('standard_weekly_hours', policy_data['standard_weekly_hours']))
                policy_data['enable_overtime'] = bool(data.get('enable_overtime', policy_data['enable_overtime']))
                policy_data['overtime_multiplier'] = float(data.get('overtime_multiplier', policy_data['overtime_multiplier']))
                policy_data['enable_shortfall_deduction'] = bool(data.get('enable_shortfall_deduction', policy_data['enable_shortfall_deduction']))
                policy_data['enable_unpaid_leave_deduction'] = bool(data.get('enable_unpaid_leave_deduction', policy_data['enable_unpaid_leave_deduction']))

                settings['payroll_policy'] = policy_data
                business.settings = settings
                business.save(update_fields=['settings', 'updated_at'])
                return Response({
                    'success': True,
                    'data': policy_data,
                    'message': 'Company payroll & overtime policy saved successfully.'
                })
            except (ValueError, TypeError) as e:
                return Response(
                    {'success': False, 'error': {'message': f'Invalid policy configuration: {str(e)}'}},
                    status=status.HTTP_400_BAD_REQUEST
                )

        return Response({'success': True, 'data': policy_data})


class PayslipViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = PayslipSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': []}
    any_permissions = ['payroll.view', 'payroll.view_own']
    filterset_fields = ['employee']

    @action(detail=False, methods=['get'], url_path='provisional')
    def provisional(self, request):
        from apps.accounts.services import PermissionService
        from apps.attendance.models import AttendanceRecord
        from .statements import pending_periods, monthly_statements

        business = request.business
        records = AttendanceRecord.objects.filter(
            business=business, employee__business=business, employee__salary_type='HOURLY')
        if request.query_params.get('own') == 'true' or not PermissionService.has_permissions(
                request.user, business, ['payroll.view']):
            records = records.filter(employee__user=request.user)
        periods = pending_periods(records, business)
        page = self.paginate_queryset(periods)
        rows = monthly_statements(records, business, page if page is not None else periods)
        response = self.get_paginated_response(rows) if page is not None else Response({'results': rows})
        response['Cache-Control'] = 'private, no-store'
        return response

    @action(detail=False, methods=['get'], url_path='hourly-earnings')
    def hourly_earnings(self, request):
        from itertools import groupby
        from django.shortcuts import get_object_or_404
        from rest_framework.serializers import UUIDField
        from apps.accounts.services import PermissionService
        from apps.employees.models import Employee

        business = getattr(request, 'business', None) or request.user.active_business
        if not business:
            raise ValidationError('Select a business first.')
        employees = Employee.objects.filter(business=business)
        if not PermissionService.has_permissions(request.user, business, ['payroll.view']):
            employees = employees.filter(user=request.user)
        employee_id = UUIDField().run_validation(request.query_params.get('employee'))
        employee = get_object_or_404(employees, pk=employee_id)
        if employee.salary_type != 'HOURLY':
            return Response({'months': []})
        structure = employee.salary_structures.filter(is_current=True).first()
        if not structure or not structure.base_salary:
            return Response({'months': [], 'missing_rate': True})
        policy = PayrollService.get_company_policy(business)
        records = employee.attendance_records.filter(business=business).order_by('-date')
        months = []
        for month, rows in groupby(records, lambda r: r.date.strftime('%B %Y')):
            wages = PayrollService.hourly_earnings(rows, structure.base_salary, policy)
            months.append({'month': month, **wages})
        return Response({'months': months, 'rate': structure.base_salary})

    def get_queryset(self):
        business = getattr(self.request, 'business', None) or getattr(self.request.user, 'active_business', None)
        user = self.request.user
        qs = Payslip.objects.all()
        if business:
            qs = qs.filter(business=business)

        # Managers (Owner, HR, Accountant, Auditor, Admin) can view all company payslips
        from apps.accounts.services import PermissionService
        is_manager = PermissionService.has_permissions(user, business, ['payroll.view'])

        if not is_manager:
            qs = qs.filter(employee__user=user)

        return qs.select_related(
            'employee', 'employee__department', 'employee__designation', 'payroll_item'
        ).prefetch_related('payroll_item__components').order_by('-generated_at', 'pk')


class SalaryPaymentViewSet(viewsets.ModelViewSet):
    serializer_class = SalaryPaymentSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['payroll.view'], 'write': ['payroll.approve'], 'approve': ['payroll.approve'], 'disburse': ['payroll.approve']}

    def get_queryset(self):
        business = getattr(self.request, 'business', None)
        return SalaryPayment.objects.filter(payroll_item__payroll_run__business=business)

    def perform_create(self, serializer):
        serializer.save(paid_by=self.request.user)

