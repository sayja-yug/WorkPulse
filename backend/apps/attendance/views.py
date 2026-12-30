from django.shortcuts import get_object_or_404
from django.db import transaction
from django.db.models import Exists, OuterRef, Q, Subquery
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError
from django.utils import timezone
from rest_framework import mixins, viewsets, permissions, status, views
from rest_framework.decorators import action
from rest_framework.response import Response
from common.mixins import PrivateResponseMixin, TenantViewSetMixin
from common.permissions import HasPermission, IsBusinessMember
from common.query import validated_query
from common.schema import DAY, fields, obj, page, responses, success
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view
from .scope import workforce_scope, business_zone
from apps.accounts.services import PermissionService
from apps.employees.models import Employee
from .corrections import review_correction
from .history import DAY_FIELDS, STAFF_FIELDS, history_row, history_rows, hours_and_current, roster_row
from .models import AttendancePunch, AttendanceRecord, AttendanceCorrection, Holiday, OvertimeRecord
from .serializers import (
    AttendanceRecordSerializer, AttendanceQuery, DailyQuery, HistoryQuery, RegisterQuery,
    EmployeePunchSerializer, ManualEntrySerializer,
    CheckInPunchSerializer,
    AttendanceCorrectionSerializer, CorrectionQuery, CorrectionDecisionSerializer, CorrectionResultSerializer,
    HolidayQuery,
    HolidaySerializer,
    OvertimeQuery,
    OvertimeRecordSerializer
)
from .services import AttendanceService


DAILY = success(obj(date=DAY, **fields('integer', 'present absent half_day leave total_marked')))
STAMP = {'type': 'string', 'format': 'date-time', 'nullable': True}
BRANCHES = {'type': 'array', 'items': obj(**fields('string', 'id name code'))}
ROSTER_ROW = obj(
    date=DAY, **fields('string', 'id name code branch status version'), **fields('boolean', 'field can_mark'),
    **{'in': STAMP, 'out': STAMP}, working_hours={'type': 'number', 'nullable': True},
)
REGISTER = page(ROSTER_ROW, today=DAY, date=DAY, timezone={'type': 'string'}, branches=BRANCHES)
HISTORY = page(
    obj(date=DAY, **fields('string', 'id employee employee_name employee_code status status_code version'),
        **fields('boolean', 'protected pending_correction'),
        check_in=STAMP, check_out=STAMP, working_hours={'type': 'number'},
        punches={'type': 'array', 'items': obj(punch_type={'type': 'string'}, timestamp=STAMP)}),
    today=DAY, timezone={'type': 'string'}, branches=BRANCHES, current=ROSTER_ROW,
    summary=obj(week_start=DAY, month_start=DAY, **fields('number', 'today weekly monthly')),
)


def get_or_link_employee(user, business):
    employees = Employee.objects.filter(business=business)
    employee = employees.filter(user=user).first()
    if not employee and user.email:
        employee = employees.filter(email__iexact=user.email, user__isnull=True).first()
        if employee:
            employee.user = user
            employee.save(update_fields=['user', 'updated_at'])
    return employee


class AttendanceChanged(APIException):
    status_code = 409
    default_detail = 'Attendance changed. Refresh before punching again.'


def check_snapshot(request, employee, action):
    """Serialize conditional punches and compare the record the user reviewed."""
    expected = request.headers.get('X-Attendance-Version')
    if expected is None:
        return  # Preserve older clients without conditional writes.
    Employee.objects.select_for_update().only('pk').get(pk=employee.pk)
    today = timezone.localdate(timezone=business_zone(employee.business))
    records = AttendanceRecord.objects.select_for_update().filter(employee=employee, business=employee.business)
    record = records.filter(date=today).first()
    if not record:
        record = records.filter(date=today - timezone.timedelta(days=1),
                                check_in__isnull=False, check_out__isnull=True).first()
    version = record.updated_at.isoformat() if record else 'empty'
    working = bool(record and record.check_in and not record.check_out)
    if (version != expected or request.headers.get('X-Attendance-Day') != today.isoformat()
            or (action == 'OUT') != working or (record and (record.check_out or record.is_locked))):
        raise AttendanceChanged()


@extend_schema_view(list=extend_schema(parameters=[AttendanceQuery]))
class AttendanceViewSet(PrivateResponseMixin, TenantViewSetMixin, viewsets.ModelViewSet):
    serializer_class = AttendanceRecordSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {
        'read': ['attendance.view'], 'write': ['attendance.mark'], 'daily_summary': ['attendance.view_reports'],
    }
    queryset = AttendanceRecord.objects.select_related('employee', 'shift').prefetch_related('punches').all().order_by('-date', '-check_in')
    filterset_fields = ['employee', 'date', 'status', 'is_late', 'source']
    search_fields = ['employee__first_name', 'employee__last_name', 'employee__employee_code']

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return self.queryset.none()
        query = validated_query(self.request, AttendanceQuery if self.action == 'list' else DailyQuery)
        return self._visible_records(query)

    def _visible_records(self, query):
        employees, _ = workforce_scope(self.request, self.request.business)
        if query.get('own'):
            employees = employees.filter(user=self.request.user)
        return super().get_queryset().filter(employee__in=employees).order_by('-date', '-check_in', 'pk')

    @transaction.atomic
    def perform_create(self, serializer):
        data = serializer.validated_data
        employee = data['employee']
        day = data['date']
        AttendanceService.ensure_period_open(self.request.business.pk, employee.pk, day)
        record = serializer.save(business=self.request.business, marked_by=self.request.user)
        AttendanceService.require_recalculation(record.business_id, record.employee_id, record.date)

    @transaction.atomic
    def perform_update(self, serializer):
        record = AttendanceRecord.objects.select_for_update().get(pk=serializer.instance.pk)
        AttendanceService.ensure_editable(record)
        changes = serializer.validated_data
        new_employee = changes.get('employee', record.employee)
        new_date = changes.get('date', record.date)
        moving = (new_employee.pk != record.employee_id or new_date != record.date)
        if moving and record.corrections.exists():
            raise ValidationError({'attendance': 'An attendance record with corrections cannot be reassigned.'})
        if moving:
            AttendanceService.ensure_period_open(record.business_id, new_employee.pk, new_date)
        old_employee_id, old_date = record.employee_id, record.date
        serializer.instance = record
        saved = serializer.save(marked_by=self.request.user)
        AttendanceService.require_recalculation(saved.business_id, old_employee_id, old_date)
        if moving:
            AttendanceService.require_recalculation(saved.business_id, saved.employee_id, saved.date)

    @extend_schema(parameters=[AttendanceQuery], responses=responses(page(obj(
        date=DAY, **fields('string', 'id employee_name source location_status'),
        **{key: {'type': 'string', 'format': 'date-time', 'nullable': True} for key in ('check_in', 'check_out')},
    ), gps_count={'type': 'integer'}), paginated=True))
    @action(detail=False, methods=['get'], url_path='field-logs')
    def field_logs(self, request):
        from common.workforce import visible_staff
        query = validated_query(request, AttendanceQuery)
        staff = visible_staff(request).filter(is_field_employee=True)
        if query.get('own'):
            staff = staff.filter(user=request.user)
        records = self.filter_queryset(AttendanceRecord.objects.filter(
            business=request.business, employee__in=staff, check_in__isnull=False,
        )).order_by('-date', '-check_in', 'pk')
        # Use the punch matching the displayed check-in. An earlier punch on
        # the same day must not give a later manual check-in GPS evidence.
        gps = AttendancePunch.objects.filter(
            attendance_id=OuterRef('pk'), timestamp=OuterRef('check_in'), punch_type='CHECK_IN',
            latitude__isnull=False, longitude__isnull=False,
        ).order_by('-created_at', '-pk')
        records = records.select_related('employee').annotate(
            gps_valid=Subquery(gps.values('is_valid')[:1]),
            gps_notes=Subquery(gps.values('validation_notes')[:1]),
        )
        rows = []
        for record in self.paginate_queryset(records):
            if record.gps_valid is None:
                location = 'No coordinates'
            elif not record.gps_valid:
                location = 'Outside radius' if record.gps_notes.startswith('Distance:') else 'Check failed'
            elif record.gps_notes and record.gps_notes.startswith('Distance:'):
                location = 'Within radius'
            else:
                location = 'Coordinates recorded'
            rows.append({
                'id': str(record.pk), 'employee_name': record.employee.full_name, 'date': record.date,
                'check_in': record.check_in, 'check_out': record.check_out, 'source': record.source,
                'location_status': location,
            })
        response = self.get_paginated_response(rows)
        response.data['gps_count'] = records.filter(Exists(gps)).count()
        return response

    @transaction.atomic
    def perform_destroy(self, instance):
        record = AttendanceRecord.objects.select_for_update().get(pk=instance.pk)
        AttendanceService.ensure_editable(record)
        if record.corrections.exists():
            raise ValidationError({'attendance': 'Deleting this attendance would remove its correction history.'})
        AttendanceService.require_recalculation(record.business_id, record.employee_id, record.date)
        record.delete()

    def _selected_employee(self, request, employee_id):
        employees, _ = workforce_scope(request, request.business)
        return get_object_or_404(employees.select_related('business'), pk=employee_id)

    def get_serializer(self, *args, **kwargs):
        serializer = super().get_serializer(*args, **kwargs)
        if getattr(self, 'swagger_fake_view', False):
            return serializer
        if not kwargs.get('many') and self.request.method not in permissions.SAFE_METHODS:
            employees, _ = workforce_scope(self.request, self.request.business)
            serializer.fields['employee'].queryset = employees
            serializer.fields['shift'].queryset = serializer.fields['shift'].queryset.filter(business=self.request.business)
        return serializer

    @extend_schema(request=ManualEntrySerializer)
    @action(detail=False, methods=['post'], url_path='mark-manual')
    def mark_manual(self, request):
        form = ManualEntrySerializer(data=request.data)
        form.is_valid(raise_exception=True)
        fields = form.validated_data
        employee = self._selected_employee(request, fields['employee_id'])
        day = fields.get('date') or timezone.localdate(timezone=business_zone(request.business))
        record = AttendanceService.mark_manual(employee, request.user, day, fields['status'], fields.get('notes'))
        return Response({'success': True, 'data': AttendanceRecordSerializer(record).data})

    @extend_schema(parameters=[HistoryQuery], filters=False, responses=responses(HISTORY, paginated=True))
    @action(detail=False, methods=['get'])
    def history(self, request):
        """Paged logs. Employee and own history include full period totals independent of pagination."""
        query = validated_query(request, HistoryQuery)
        business = request.business
        employees, branches = workforce_scope(request, business)
        zone = business_zone(business)
        today = timezone.localdate(timezone=zone)
        extra = {'today': today, 'timezone': str(zone)}
        profile = 'employee' in query
        records = AttendanceRecord.objects.filter(business=business)
        if profile or query.get('own'):
            if profile:
                employee = get_object_or_404(employees.select_related('branch').only(*STAFF_FIELDS),
                                             pk=query['employee'])
                records = records.filter(employee=employee)
            else:
                records = records.filter(employee__in=employees.filter(user=request.user))
            summary, current = hours_and_current(records, today)
            extra['summary'] = summary
            if profile:
                can_mark = PermissionService.has_permissions(request.user, business, ['attendance.mark'])
                extra['current'] = roster_row(employee, current, today, today, can_mark, business)
        else:
            records = records.filter(employee__in=employees)
            extra['branches'] = list(branches.values('id', 'name', 'code'))
        rows = self.paginate_queryset(history_rows(records, include_punches=profile))
        result = self.get_paginated_response([history_row(record) for record in rows])
        result.data.update(extra)
        return result

    @extend_schema(parameters=[RegisterQuery], filters=False, responses=responses(REGISTER, paginated=True))
    @action(detail=False, methods=['get'], url_path='register')
    def register(self, request):
        """Scoped daily roster including employees without punches."""
        query = validated_query(request, RegisterQuery)
        business = request.business
        employees, branches = workforce_scope(request, business)
        today = timezone.localdate(timezone=business_zone(business))
        day = query.get('date', today)
        if query.get('active'):
            employees = employees.filter(status=Employee.Status.ACTIVE)
        if query.get('field'):
            employees = employees.filter(is_field_employee=True)
        term = query.get('search')
        if term:
            employees = employees.filter(Q(first_name__icontains=term) | Q(last_name__icontains=term)
                                         | Q(employee_code__icontains=term))
        page = self.paginate_queryset(
            employees.select_related('branch').only(*STAFF_FIELDS).order_by('first_name', 'pk')
        )
        days = Q(date=day)
        if day == today:
            days |= Q(date=day - timezone.timedelta(days=1), check_in__isnull=False, check_out__isnull=True)
        records = {r.employee_id: r for r in AttendanceRecord.objects.filter(
            days, business=business, employee__in=page).only(*DAY_FIELDS).order_by('date')}
        can_mark = PermissionService.has_permissions(request.user, business, ['attendance.mark'])
        rows = [roster_row(emp, records.get(emp.pk), day, today, can_mark, business) for emp in page]
        result = self.get_paginated_response(rows)
        result.data.update({'today': today, 'date': day, 'timezone': str(business_zone(business)),
                            'branches': list(branches.values('id', 'name', 'code'))})
        return result

    @extend_schema(request=EmployeePunchSerializer)
    @action(detail=False, methods=['post'], url_path='punch-employee')
    @transaction.atomic
    def punch_employee(self, request):
        """Allows HR/Manager to punch in (IN) or punch out (OUT) for any employee."""
        form = EmployeePunchSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        employee = self._selected_employee(request, form.validated_data['employee_id'])
        if employee.status != Employee.Status.ACTIVE:
            raise ValidationError({'employee_id': ['Only active employees can be punched in or out.']})
        punch_action = form.validated_data['action']
        check_snapshot(request, employee, punch_action)
        if punch_action == 'OUT':
            record = AttendanceService.check_out(
                employee=employee,
                ip_address=request.META.get('REMOTE_ADDR'),
            )
        else:
            record = AttendanceService.check_in(
                employee=employee,
                ip_address=request.META.get('REMOTE_ADDR'),
            )
        return Response({'success': True, 'data': AttendanceRecordSerializer(record).data})

    @extend_schema(parameters=[DailyQuery], filters=False, responses=responses(DAILY))
    @action(detail=False, methods=['get'], url_path='daily')
    def daily_summary(self, request):
        query = validated_query(request, DailyQuery)
        day = query.get('date') or timezone.localdate(timezone=business_zone(request.business))
        summary = AttendanceService.get_daily_summary(request.business, day, records=self._visible_records(query))
        return Response({'success': True, 'data': summary})


class CheckInView(views.APIView):
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    required_permissions = ['attendance.mark_own']

    @extend_schema(request=CheckInPunchSerializer, responses=OpenApiTypes.OBJECT)
    @transaction.atomic
    def post(self, request):
        serializer = CheckInPunchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        business = request.business
        employee = get_or_link_employee(request.user, business)
        if not employee:
            return Response(
                {'success': False, 'error': {'code': 'NOT_FOUND', 'message': 'No employee profile linked to user.'}},
                status=status.HTTP_404_NOT_FOUND
            )

        check_snapshot(request, employee, 'IN')
        record = AttendanceService.check_in(
            employee=employee,
            latitude=serializer.validated_data.get('latitude'),
            longitude=serializer.validated_data.get('longitude'),
            accuracy=serializer.validated_data.get('accuracy'),
            selfie=serializer.validated_data.get('selfie'),
            device_info=serializer.validated_data.get('device_info'),
            ip_address=request.META.get('REMOTE_ADDR')
        )
        return Response({'success': True, 'data': AttendanceRecordSerializer(record).data}, status=status.HTTP_201_CREATED)


class CheckOutView(views.APIView):
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    required_permissions = ['attendance.mark_own']

    @extend_schema(request=CheckInPunchSerializer, responses=OpenApiTypes.OBJECT)
    @transaction.atomic
    def post(self, request):
        serializer = CheckInPunchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        business = request.business
        employee = get_or_link_employee(request.user, business)
        if not employee:
            return Response(
                {'success': False, 'error': {'code': 'NOT_FOUND', 'message': 'No employee profile linked to user.'}},
                status=status.HTTP_404_NOT_FOUND
            )

        check_snapshot(request, employee, 'OUT')
        record = AttendanceService.check_out(
            employee=employee,
            latitude=serializer.validated_data.get('latitude'),
            longitude=serializer.validated_data.get('longitude'),
            accuracy=serializer.validated_data.get('accuracy'),
            selfie=serializer.validated_data.get('selfie'),
            device_info=serializer.validated_data.get('device_info'),
            ip_address=request.META.get('REMOTE_ADDR')
        )
        return Response({'success': True, 'data': AttendanceRecordSerializer(record).data}, status=status.HTTP_200_OK)


CORRECTION_ERRORS = responses({}, not_found=True)
CORRECTION_ERRORS.pop(200)
CORRECTION_ERRORS[409] = CORRECTION_ERRORS[400]
REVIEW_RESPONSES = {200: CorrectionResultSerializer, **CORRECTION_ERRORS}


@extend_schema_view(
    list=extend_schema(parameters=[CorrectionQuery], filters=False),
    create=extend_schema(responses={201: AttendanceCorrectionSerializer, **CORRECTION_ERRORS}),
)
class AttendanceCorrectionViewSet(PrivateResponseMixin, mixins.CreateModelMixin, mixins.ListModelMixin,
                                  mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = AttendanceCorrectionSerializer
    permission_classes = [permissions.IsAuthenticated, IsBusinessMember, HasPermission]
    permission_map = {
        'read': ['attendance.view'], 'create': ['attendance.correct'],
        'approve': ['attendance.approve'], 'reject': ['attendance.approve'], 'write': ['attendance.approve'],
    }

    def _records(self):
        query = validated_query(self.request, CorrectionQuery)
        employees, _ = workforce_scope(self.request, self.request.business)
        if query.get('own'):
            employees = employees.filter(user=self.request.user)
        if query.get('employee'):
            employees = employees.filter(pk=query['employee'])
        return AttendanceRecord.objects.filter(business=self.request.business, employee__in=employees)

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return AttendanceCorrection.objects.none()
        rows = AttendanceCorrection.objects.filter(attendance__in=self._records())
        if self.action == 'list' and self.request.query_params.get('status'):
            rows = rows.filter(status=self.request.query_params['status'])
        return rows.select_related('attendance__employee').only(
            *[field.name for field in AttendanceCorrection._meta.fields],
            'attendance__date', 'attendance__employee__first_name', 'attendance__employee__last_name',
            'attendance__employee__user_id',
        ).order_by('-created_at', '-pk')

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if self.action in ('list', 'retrieve') and not getattr(self, 'swagger_fake_view', False):
            context['reviewer'] = PermissionService.has_permissions(
                self.request.user, self.request.business, ['attendance.approve'])
        return context

    def get_serializer(self, *args, **kwargs):
        serializer = super().get_serializer(*args, **kwargs)
        if self.action == 'create' and not getattr(self, 'swagger_fake_view', False):
            serializer.fields['attendance'].queryset = self._records()
        return serializer

    def _decide(self, request, approve):
        form = CorrectionDecisionSerializer(data=request.data)
        form.is_valid(raise_exception=True)
        result = review_correction(self.get_object(), request.user, request.business, approve,
                                   form.validated_data['review_notes'])
        return Response({'success': True, 'data': self.get_serializer(result).data})

    @extend_schema(request=CorrectionDecisionSerializer, responses=REVIEW_RESPONSES)
    @action(detail=True, methods=['patch'])
    def approve(self, request, pk=None):
        return self._decide(request, True)

    @extend_schema(request=CorrectionDecisionSerializer, responses=REVIEW_RESPONSES)
    @action(detail=True, methods=['patch'])
    def reject(self, request, pk=None):
        return self._decide(request, False)


@extend_schema_view(list=extend_schema(parameters=[HolidayQuery], filters=False))
class HolidayViewSet(PrivateResponseMixin, TenantViewSetMixin, viewsets.ModelViewSet):
    serializer_class = HolidaySerializer
    permission_classes = [permissions.IsAuthenticated, IsBusinessMember, HasPermission]
    permission_map = {'read': ['attendance.view'], 'write': ['attendance.mark']}
    queryset = Holiday.objects.select_related('branch').order_by('date', 'pk')

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return Holiday.objects.none()
        query = validated_query(self.request, HolidayQuery)
        _, branches = workforce_scope(self.request, self.request.business)
        rows = Holiday.objects.filter(
            business=self.request.business,
        ).filter(
            Q(branch__isnull=True) | Q(branch__in=branches)
        ).select_related('branch').order_by('date', 'pk')
        if 'branch' in query:
            rows = rows.filter(Q(branch__isnull=True) | Q(branch_id=query['branch']))
        if 'type' in query:
            rows = rows.filter(type=query['type'])
        if 'is_active' in query:
            rows = rows.filter(is_active=query['is_active'])
        return rows

    def _ensure_branch_write_allowed(self, branch):
        user = self.request.user
        business = self.request.business
        if user.is_superuser:
            return
        scope = PermissionService.get_user_scope(user, business)
        if scope == 'BUSINESS':
            return
        if branch is None:
            raise PermissionDenied('Only company-wide managers can manage company-wide holidays.')
        if scope == 'BRANCH':
            allowed = set(PermissionService.get_accessible_branch_ids(user, business))
            if branch.pk in allowed:
                return
        raise PermissionDenied('You can only manage holidays for your assigned branch.')

    def perform_create(self, serializer):
        self._ensure_branch_write_allowed(serializer.validated_data.get('branch'))
        serializer.save(business=self.request.business)

    def perform_update(self, serializer):
        self._ensure_branch_write_allowed(serializer.instance.branch)
        if 'branch' in serializer.validated_data:
            self._ensure_branch_write_allowed(serializer.validated_data['branch'])
        serializer.save()

    def perform_destroy(self, instance):
        self._ensure_branch_write_allowed(instance.branch)
        instance.delete()


class OvertimeConflict(APIException):
    status_code = 409
    default_detail = 'This overtime entry has already been reviewed.'


def _compute_overtime_amount(record, business):
    from calendar import monthrange
    from decimal import Decimal
    from apps.payroll.services import PayrollService

    structure = PayrollService.effective_structure(business, record.employee_id, record.date)
    if not structure or structure.base_salary <= 0:
        return None
    policy = PayrollService.get_company_policy(business)
    standard = PayrollService.standard_hours(policy)
    base = structure.base_salary
    salary_type = record.employee.salary_type or 'MONTHLY'
    if salary_type == 'HOURLY':
        hourly_rate = base
    elif salary_type == 'DAILY':
        hourly_rate = base / standard
    elif salary_type == 'WEEKLY':
        hourly_rate = (base / Decimal('7')) / standard
    else:
        days_in_month = Decimal(str(monthrange(record.date.year, record.date.month)[1]))
        hourly_rate = (base / days_in_month) / standard
    return (record.hours * hourly_rate * record.rate_multiplier).quantize(Decimal('0.01'))


@extend_schema_view(list=extend_schema(parameters=[OvertimeQuery], filters=False))
class OvertimeRecordViewSet(PrivateResponseMixin, TenantViewSetMixin, viewsets.ModelViewSet):
    serializer_class = OvertimeRecordSerializer
    permission_classes = [permissions.IsAuthenticated, IsBusinessMember, HasPermission]
    permission_map = {
        'read': ['attendance.view'], 'write': ['attendance.approve'],
        'approve': ['attendance.approve'], 'reject': ['attendance.approve'],
    }
    queryset = OvertimeRecord.objects.select_related('employee').order_by('-date', '-created_at', 'pk')

    def _scoped_employees(self):
        query = validated_query(self.request, OvertimeQuery)
        employees, _ = workforce_scope(self.request, self.request.business)
        if query.get('own'):
            employees = employees.filter(user=self.request.user)
        if query.get('employee'):
            employees = employees.filter(pk=query['employee'])
        return employees, query

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return OvertimeRecord.objects.none()
        employees, query = self._scoped_employees()
        rows = OvertimeRecord.objects.filter(
            business=self.request.business, employee__in=employees,
        ).select_related('employee').order_by('-date', '-created_at', 'pk')
        if self.action == 'list' and query.get('status'):
            rows = rows.filter(status=query['status'])
        return rows

    def get_serializer(self, *args, **kwargs):
        serializer = super().get_serializer(*args, **kwargs)
        if self.action in ('create', 'update', 'partial_update') and not getattr(self, 'swagger_fake_view', False):
            employees, _ = workforce_scope(self.request, self.request.business)
            serializer.fields['employee'].queryset = employees
        return serializer

    @transaction.atomic
    def perform_create(self, serializer):
        employee = serializer.validated_data['employee']
        day = serializer.validated_data['date']
        AttendanceService.ensure_period_open(self.request.business.pk, employee.pk, day)
        serializer.save(
            business=self.request.business,
            status=OvertimeRecord.Status.PENDING,
            amount=None,
            approved_by=None,
            approved_at=None,
        )

    @transaction.atomic
    def perform_update(self, serializer):
        record = OvertimeRecord.objects.select_for_update().get(pk=serializer.instance.pk)
        if record.status != OvertimeRecord.Status.PENDING:
            raise OvertimeConflict()
        new_date = serializer.validated_data.get('date', record.date)
        AttendanceService.ensure_period_open(record.business_id, record.employee_id, record.date)
        if new_date != record.date:
            AttendanceService.ensure_period_open(record.business_id, record.employee_id, new_date)
        serializer.instance = record
        serializer.save(status=OvertimeRecord.Status.PENDING, amount=None, approved_by=None, approved_at=None)

    @transaction.atomic
    def perform_destroy(self, instance):
        record = OvertimeRecord.objects.select_for_update().get(pk=instance.pk)
        if record.status != OvertimeRecord.Status.PENDING:
            raise OvertimeConflict()
        record.delete()

    @transaction.atomic
    def _decide(self, request, approve):
        scoped = self.get_object()
        record = OvertimeRecord.objects.select_for_update().select_related('employee').get(
            pk=scoped.pk, business=request.business,
        )
        if record.status != OvertimeRecord.Status.PENDING:
            raise OvertimeConflict()
        if record.employee.user_id and record.employee.user_id == request.user.pk:
            raise PermissionDenied('Another authorized reviewer must decide your overtime entry.')
        if approve:
            AttendanceService.ensure_period_open(request.business.pk, record.employee_id, record.date)
            record.amount = _compute_overtime_amount(record, request.business)
            record.status = OvertimeRecord.Status.APPROVED
        else:
            record.amount = None
            record.status = OvertimeRecord.Status.REJECTED
        record.approved_by = request.user
        record.approved_at = timezone.now()
        record.save(update_fields=['status', 'amount', 'approved_by', 'approved_at', 'updated_at'])
        if approve:
            AttendanceService.require_recalculation(request.business.pk, record.employee_id, record.date)
        return Response({'success': True, 'data': self.get_serializer(record).data})

    @action(detail=True, methods=['patch', 'post'])
    def approve(self, request, pk=None):
        return self._decide(request, True)

    @action(detail=True, methods=['patch', 'post'])
    def reject(self, request, pk=None):
        return self._decide(request, False)

