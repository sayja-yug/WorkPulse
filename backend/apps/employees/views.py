import io
import csv
import logging
from decimal import Decimal, InvalidOperation
from django.db import transaction
from django.db.models import Case, IntegerField, Q, Value, When
from rest_framework.exceptions import PermissionDenied, ValidationError
from apps.accounts.services import PermissionService
from apps.attendance.scope import workforce_scope
from datetime import datetime, timedelta
from drf_spectacular.utils import extend_schema, extend_schema_view
from common.query import validated_query
from django.http import HttpResponse
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from rest_framework import viewsets, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from common.mixins import PrivateListMixin, PrivateResponseMixin, TenantViewSetMixin
from common.permissions import HasPermission, IsBusinessMember
from apps.notifications.services import notify_employee, notify_business_managers
from .models import Employee, EmployeeDocument, EmploymentHistory
from .serializers import (
    EmployeeSerializer,
    EmployeeListSerializer,
    EmployeeListQuery,
    EmployeeDocumentSerializer,
    EmploymentHistorySerializer
)
from .services import EmployeeService, business_today

logger = logging.getLogger(__name__)


@extend_schema_view(list=extend_schema(parameters=[EmployeeListQuery]))
class EmployeeViewSet(PrivateResponseMixin, TenantViewSetMixin, viewsets.ModelViewSet):
    serializer_class = EmployeeSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    http_method_names = ['get', 'post', 'patch', 'put', 'head', 'options']
    permission_map = {
        'list': ['employee.view'], 'retrieve': ['employee.view'], 'history': ['employee.view'],
        'metadata': ['employee.view'], 'destroy': ['employee.deactivate'],
        'create': ['employee.create'], 'import_excel': ['employee.create'], 'sample_template': ['employee.create'],
        'update': ['employee.update'], 'partial_update': ['employee.update'],
        'activate': ['employee.deactivate'], 'deactivate': ['employee.deactivate'],
        'terminate': ['employee.deactivate'], 'transfer': ['employee.transfer'], 'export_excel': ['employee.view'],
    }
    queryset = Employee.objects.select_related('business', 'branch', 'department', 'designation', 'user')
    filterset_fields = ['branch', 'department', 'designation', 'employment_type', 'is_field_employee']
    search_fields = ['first_name', 'last_name', 'employee_code', 'email', 'phone']

    def get_permissions(self):
        if self.action in ('retrieve', 'history'):
            return [permissions.IsAuthenticated(), IsBusinessMember()]
        return super().get_permissions()

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return self.queryset.none()
        business = self.request.business
        filters = validated_query(self.request, EmployeeListQuery) if self.action in ('list', 'export_excel') else {}
        today = business_today(business)
        employees, _ = workforce_scope(self.request, business)
        qs = employees.select_related('business', 'branch', 'department', 'designation', 'user').order_by(
            Case(When(status__in=['INACTIVE', 'TERMINATED', 'ABSCONDING'], then=Value(1)),
                 default=Value(0), output_field=IntegerField()),
            '-created_at', 'pk',
        )

        if self.action == 'list':
            from django.db.models import OuterRef, Prefetch, Subquery
            from apps.accounts.models import UserRole
            from apps.attendance.models import AttendanceRecord
            from apps.payroll.models import EmployeeSalaryStructure

            punches = AttendanceRecord.objects.filter(business=business, check_in__isnull=False, date__lte=today)
            salaries = EmployeeSalaryStructure.objects.filter(business=business, is_current=True)
            managers = UserRole.objects.filter(business=business, role__code='BRANCH_MANAGER')
            qs = qs.annotate(
                list_last_punch=Subquery(punches.filter(employee_id=OuterRef('pk'))
                                         .order_by('-date').values('date')[:1]),
                list_salary=Subquery(salaries.filter(employee_id=OuterRef('pk'))
                                     .values('base_salary')[:1]),
            ).prefetch_related(
                Prefetch('attendance_records', to_attr='today_punches',
                         queryset=punches.filter(date=today)
                         .only('employee_id', 'check_in', 'check_out')),
                Prefetch('user__user_roles', to_attr='manager_roles',
                         queryset=managers.select_related('branch')),
            )

        if self.action in ('retrieve', 'history') and not PermissionService.has_permissions(self.request.user, business, ['employee.view']):
            return qs.filter(user=self.request.user)

        status_param = filters.get('status')
        if status_param == 'INACTIVE_3_DAYS':
            from apps.attendance.models import AttendanceRecord

            cutoff = today - timedelta(days=3)
            # A last punch exactly three days ago already counts as inactive.
            recent = AttendanceRecord.objects.filter(
                business=business, check_in__isnull=False, date__gt=cutoff, date__lte=today,
            ).values('employee_id')
            return qs.filter(status=Employee.Status.ACTIVE, joining_date__lte=cutoff).exclude(pk__in=recent)
        if status_param == 'DEACTIVATED':
            return qs.filter(deactivated_on__isnull=False)
        return qs.filter(status=status_param) if status_param else qs

    def get_serializer_class(self):
        if self.action == 'list':
            return EmployeeListSerializer
        return EmployeeSerializer

    def perform_create(self, serializer):
        business = getattr(self.request, 'business', None)
        if not business:
            raise ValidationError('Select a company before adding employees.')
        if self.request.data.get('shift_id'):
            if not PermissionService.has_permissions(self.request.user, business, ['shift.assign']):
                raise PermissionDenied('Shift assignment permission is required.')
            from apps.shifts.models import Shift
            from rest_framework.serializers import UUIDField
            shift_id = UUIDField().run_validation(self.request.data['shift_id'])
            if not Shift.objects.filter(pk=shift_id, business=business).exists():
                raise ValidationError({'shift_id': 'Choose a shift in the selected company.'})

        serializer.instance = EmployeeService.create_employee(
            business=business,
            validated_data=serializer.validated_data,
            created_by=self.request.user,
            base_salary=self.request.data.get('base_salary'),
            shift_id=self.request.data.get('shift_id'),
            send_invite=self.request.data.get('send_invite', False),
        )
        if serializer.instance and business:
            notify_business_managers(
                business=business,
                title="New Employee Added",
                message=f"{serializer.instance.full_name} ({serializer.instance.employee_code}) was onboarded into the system.",
                exclude_user=self.request.user
            )

    @transaction.atomic
    def perform_update(self, serializer):
        employee = Employee.objects.select_for_update().get(pk=serializer.instance.pk)
        new_status = serializer.validated_data.pop('status', employee.status)
        if new_status != employee.status:
            if not PermissionService.has_permissions(self.request.user, employee.business, ['employee.deactivate']):
                raise PermissionDenied('Permission to change employee status is required.')
            employee = EmployeeService.change_status(employee, new_status, self.request.user)

        serializer.instance = employee
        employee = serializer.save()
        base_salary = self.request.data.get('base_salary')
        if base_salary is not None and str(base_salary).strip():
            from apps.payroll.models import EmployeeSalaryStructure
            try:
                amount = Decimal(str(base_salary))
                if not amount.is_finite() or amount < 0:
                    raise InvalidOperation
            except InvalidOperation:
                raise ValidationError({'base_salary': 'Enter a valid non-negative amount.'})
            structure = employee.salary_structures.filter(is_current=True).first()
            if structure:
                structure.base_salary = amount
                structure.save(update_fields=['base_salary', 'updated_at'])
            else:
                EmployeeSalaryStructure.objects.create(employee=employee, business=employee.business,
                    base_salary=amount, effective_from=business_today(employee.business), is_current=True)

    def _change_status(self, request, new_status):
        employee = EmployeeService.change_status(self.get_object(), new_status, request.user)
        return Response({'success': True, 'data': self.get_serializer(employee).data})

    @action(detail=True, methods=['post'])
    def activate(self, request, pk=None):
        return self._change_status(request, Employee.Status.ACTIVE)

    @action(detail=True, methods=['post'])
    def deactivate(self, request, pk=None):
        return self._change_status(request, Employee.Status.INACTIVE)

    @action(detail=True, methods=['post'])
    def terminate(self, request, pk=None):
        return self._change_status(request, Employee.Status.TERMINATED)

    @action(detail=True, methods=['post'])
    def transfer(self, request, pk=None):
        employee = self.get_object()
        new_branch_id = request.data.get('branch_id')
        new_dept_id = request.data.get('department_id')
        transfer_data = {key: value for key, value in (
            ('branch', new_branch_id), ('department', new_dept_id)
        ) if value is not None}
        self.get_serializer(employee, data=transfer_data, partial=True).is_valid(raise_exception=True)
        notes = request.data.get('notes', '')
        EmployeeService.transfer_employee(
            employee=employee,
            new_branch_id=new_branch_id,
            new_dept_id=new_dept_id,
            changed_by=request.user,
            notes=notes
        )
        employee.refresh_from_db()
        dept_name = employee.department.name if employee.department else 'General'
        branch_name = employee.branch.name if employee.branch else 'Headquarters'
        notify_employee(
            employee=employee,
            title="Department / Branch Transfer",
            message=f"You have been transferred to Branch: {branch_name}, Department: {dept_name}."
        )
        return Response({'success': True, 'data': self.get_serializer(employee).data})

    @action(detail=True, methods=['get'])
    def history(self, request, pk=None):
        from common.pagination import optional_data_page

        employee = self.get_object()
        rows = employee.history.order_by('-effective_date', '-created_at', 'pk')
        page, extra = optional_data_page(request, rows)
        return Response({'success': True, 'data': EmploymentHistorySerializer(page, many=True).data, **extra})

    @action(detail=False, methods=['get'], url_path='metadata')
    def metadata(self, request):
        """Consolidated workspace reference data for Employee screens (1 HTTP call instead of 4)."""
        from apps.branches.models import Department, Designation
        from apps.shifts.models import Shift

        business = request.business
        _, branches_qs = workforce_scope(request, business)
        shifts = Shift.objects.none()
        if PermissionService.has_any_permission(request.user, business, ['shift.view', 'shift.assign']):
            shifts = Shift.objects.filter(business=business).order_by('name', 'pk')

        data = {
            'branches': [
                {'id': str(b.id), 'name': b.name, 'code': b.code, 'city': b.city, 'is_active': b.is_active}
                for b in branches_qs
            ],
            'departments': [
                {'id': str(d.id), 'name': d.name, 'code': d.code, 'is_active': d.is_active}
                for d in Department.objects.filter(business=business).order_by('name', 'pk')
            ],
            'designations': [
                {'id': str(g.id), 'name': g.name, 'level': g.level, 'is_active': g.is_active}
                for g in Designation.objects.filter(business=business).order_by('level', 'name', 'pk')
            ],
            'shifts': [
                {
                    'id': str(s.id), 'name': s.name, 'code': s.code,
                    'start_time': s.start_time.strftime('%H:%M:%S') if s.start_time else None,
                    'end_time': s.end_time.strftime('%H:%M:%S') if s.end_time else None,
                    'is_active': s.is_active,
                }
                for s in shifts
            ],
        }
        return Response({'success': True, 'data': data})

    EXPORT_MAX_ROWS = 10000

    @action(detail=False, methods=['get'], url_path='export-excel')
    def export_excel(self, request):
        """Export employees to a memory-bounded Excel (.xlsx) file respecting active filters."""
        queryset = self.filter_queryset(self.get_queryset())
        if queryset.count() > self.EXPORT_MAX_ROWS:
            raise ValidationError({
                'export': [f'Too many employees to export at once (limit: {self.EXPORT_MAX_ROWS}). Narrow your filters.']
            })

        def safe_cell(val):
            text = str(val) if val is not None else ''
            if text.lstrip(' ').startswith(('=', '+', '-', '@', '\t', '\r', '\n')):
                return "'" + text
            return text

        emp_types = dict(Employee.EmploymentType.choices)
        sal_types = dict(Employee.SalaryType.choices)
        statuses = dict(Employee.Status.choices)

        wb = openpyxl.Workbook(write_only=True)
        ws = wb.create_sheet(title="Employees")

        headers = [
            "Employee ID", "First Name", "Last Name", "Email", "Phone",
            "Branch", "Department", "Designation", "Employment Type",
            "Salary Type", "Joining Date", "Status"
        ]
        header_fill = PatternFill(start_color="4F46E5", end_color="4F46E5", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        center_align = Alignment(horizontal="center", vertical="center")
        from openpyxl.cell import WriteOnlyCell
        header_row = []
        for title in headers:
            cell = WriteOnlyCell(ws, value=title)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = center_align
            header_row.append(cell)
        ws.append(header_row)

        rows = queryset.order_by('employee_code', 'pk').values_list(
            'employee_code', 'first_name', 'last_name', 'email', 'phone',
            'branch__name', 'department__name', 'designation__name',
            'employment_type', 'salary_type', 'joining_date', 'status',
        )
        for row in rows.iterator(chunk_size=500):
            ws.append([
                safe_cell(row[0]), safe_cell(row[1]), safe_cell(row[2]),
                safe_cell(row[3]), safe_cell(row[4]), safe_cell(row[5]),
                safe_cell(row[6]), safe_cell(row[7]),
                emp_types.get(row[8], row[8] or ''),
                sal_types.get(row[9], row[9] or ''),
                str(row[10]) if row[10] else '',
                statuses.get(row[11], row[11] or ''),
            ])

        stream = io.BytesIO()
        wb.save(stream)
        stream.seek(0)

        filename = f"employees_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        response = HttpResponse(
            stream.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        response['Access-Control-Expose-Headers'] = 'Content-Disposition'
        response['Cache-Control'] = 'private, no-store'
        response['X-Content-Type-Options'] = 'nosniff'
        return response

    @action(detail=False, methods=['get'], url_path='sample-template')
    def sample_template(self, request):
        """Download a sample Excel template for employee batch import."""
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Employee Template"

        headers = [
            "First Name", "Last Name", "Email", "Phone",
            "Branch", "Department", "Designation", "Joining Date", "Base Salary"
        ]
        ws.append(headers)

        header_fill = PatternFill(start_color="4F46E5", end_color="4F46E5", fill_type="solid")
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        center_align = Alignment(horizontal="center", vertical="center")

        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = center_align

        ws.append(["Rahul", "Sharma", "rahul.sharma@example.com", "+91 9876543210", "Corporate Campus (HQ)", "Engineering & Technology", "Full-Stack Engineer", "2026-01-15", 75000])
        ws.append(["Pooja", "Mehta", "pooja.mehta@example.com", "+91 9876543211", "Corporate Campus (HQ)", "Human Resources", "HR Generalist", "2026-02-01", 60000])

        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            col_letter = get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 4, 15)

        stream = io.BytesIO()
        wb.save(stream)
        stream.seek(0)

        response = HttpResponse(
            stream.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response['Content-Disposition'] = 'attachment; filename="arboris_group_employee_template.xlsx"'
        response['Access-Control-Expose-Headers'] = 'Content-Disposition'
        return response

    @action(detail=False, methods=['post'], url_path='import-excel')
    def import_excel(self, request):
        """Batch import employees from Excel (.xlsx/.xls) or CSV file."""
        uploaded_file = request.FILES.get('file')
        if not uploaded_file:
            return Response({'success': False, 'error': {'message': 'No file uploaded.'}}, status=status.HTTP_400_BAD_REQUEST)

        filename = uploaded_file.name.lower()
        rows_data = []

        if filename.endswith('.xlsx') or filename.endswith('.xls'):
            try:
                wb = openpyxl.load_workbook(uploaded_file, data_only=True)
                ws = wb.active
                raw_rows = list(ws.iter_rows(values_only=True))
                if not raw_rows:
                    return Response({'success': False, 'error': {'message': 'The uploaded Excel file is empty.'}}, status=status.HTTP_400_BAD_REQUEST)
                header = [str(c).strip().lower() if c else '' for c in raw_rows[0]]
                for r in raw_rows[1:]:
                    if any(r):
                        row_dict = {header[i]: (r[i] if i < len(r) else None) for i in range(len(header)) if header[i]}
                        rows_data.append(row_dict)
            except Exception as e:
                return Response({'success': False, 'error': {'message': f'Failed to parse Excel file: {str(e)}'}}, status=status.HTTP_400_BAD_REQUEST)
        elif filename.endswith('.csv'):
            try:
                decoded = uploaded_file.read().decode('utf-8-sig', errors='replace').splitlines()
                reader = csv.DictReader(decoded)
                for r in reader:
                    normalized = {k.strip().lower(): v.strip() for k, v in r.items() if k}
                    rows_data.append(normalized)
            except Exception as e:
                return Response({'success': False, 'error': {'message': f'Failed to parse CSV file: {str(e)}'}}, status=status.HTTP_400_BAD_REQUEST)
        else:
            return Response({'success': False, 'error': {'message': 'Unsupported file type. Please upload an .xlsx, .xls, or .csv file.'}}, status=status.HTTP_400_BAD_REQUEST)

        # Resolve Business
        business = getattr(request, 'business', None)
        if not business:
            business_id = request.headers.get('X-Business-ID') or request.META.get('HTTP_X_BUSINESS_ID')
            if business_id:
                from apps.businesses.models import Business
                business = Business.objects.filter(id=business_id).first()
            elif getattr(request.user, 'active_business', None):
                business = request.user.active_business

        if not business:
            return Response({'success': False, 'error': {'message': 'Active business organization not identified.'}}, status=status.HTTP_400_BAD_REQUEST)

        from apps.branches.models import Branch, Department, Designation
        branches_map = {b.name.lower(): b for b in Branch.objects.filter(business=business)}
        depts_map = {d.name.lower(): d for d in Department.objects.filter(business=business)}
        desigs_map = {g.name.lower(): g for g in Designation.objects.filter(business=business)}
        default_branch = Branch.objects.filter(business=business).first()
        is_branch_scoped = False
        manager_branch = None
        if not request.user.is_superuser:
            from apps.accounts.services import PermissionService
            if PermissionService.is_branch_scoped(request.user, business):
                is_branch_scoped = True
                bids = PermissionService.get_accessible_branch_ids(request.user, business)
                if not bids:
                    raise PermissionDenied('No assigned branch is available.')
                manager_branch = Branch.objects.filter(id__in=bids).first()

        created_count = 0
        skipped_errors = []

        for idx, row in enumerate(rows_data, start=2):
            first_name = row.get('first name') or row.get('first_name') or row.get('name') or row.get('firstname') or ''
            last_name = row.get('last name') or row.get('last_name') or row.get('lastname') or ''
            email = row.get('email') or row.get('email address') or row.get('email_address') or ''
            phone = str(row.get('phone') or row.get('contact') or row.get('mobile') or '').strip()

            if not first_name:
                continue

            if not email:
                email = f"{str(first_name).lower().replace(' ', '')}.{idx}@workpulse.local"

            branch_name = str(row.get('branch') or row.get('branch name') or '').strip().lower()
            dept_name = str(row.get('department') or row.get('department name') or '').strip().lower()
            desig_name = str(row.get('designation') or row.get('designation name') or row.get('role') or '').strip().lower()

            branch_obj = manager_branch if (is_branch_scoped and manager_branch) else branches_map.get(branch_name, default_branch)
            dept_obj = depts_map.get(dept_name)
            desig_obj = desigs_map.get(desig_name)

            joining_val = row.get('joining date') or row.get('joining_date') or row.get('joining') or row.get('doj')
            if hasattr(joining_val, 'date'):
                joining_date = joining_val.date()
            elif isinstance(joining_val, str) and joining_val.strip():
                try:
                    joining_date = datetime.strptime(joining_val.strip(), '%Y-%m-%d').date()
                except ValueError:
                    joining_date = datetime.now().date()
            else:
                joining_date = datetime.now().date()

            validated_data = {
                'first_name': str(first_name).strip(),
                'last_name': str(last_name).strip(),
                'email': str(email).strip(),
                'phone': phone,
                'branch': branch_obj,
                'department': dept_obj,
                'designation': desig_obj,
                'joining_date': joining_date,
                'status': Employee.Status.ACTIVE,
            }

            base_sal = row.get('base salary') or row.get('base_salary') or row.get('salary')

            try:
                EmployeeService.create_employee(
                    business=business,
                    validated_data=validated_data,
                    created_by=request.user,
                    base_salary=base_sal,
                    send_invite=False,
                )
                created_count += 1
            except Exception as err:
                skipped_errors.append(f"Row {idx} ({first_name}): {str(err)}")

        return Response({
            'success': True,
            'data': {
                'imported': created_count,
                'errors': skipped_errors,
                'message': f'Successfully imported {created_count} employee(s).' + (f' Skipped {len(skipped_errors)} rows.' if skipped_errors else '')
            }
        })


class EmployeeDocumentViewSet(PrivateListMixin, viewsets.ModelViewSet):
    serializer_class = EmployeeDocumentSerializer
    permission_classes = [permissions.IsAuthenticated, IsBusinessMember, HasPermission]
    permission_map = {
        'list': ['employee.view'], 'retrieve': ['employee.view'], 'create': ['employee.update'],
        'update': ['employee.update'], 'partial_update': ['employee.update'], 'destroy': ['employee.update'],
        'download_link': ['employee.view'],
    }

    def _employees(self):
        employees, _ = workforce_scope(self.request, self.request.business)
        return employees

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return EmployeeDocument.objects.none()
        qs = EmployeeDocument.objects.filter(employee__in=self._employees()).order_by('-created_at', 'pk')
        business = getattr(self.request, 'business', None)
        if not business or not PermissionService.has_permissions(self.request.user, business, ['employee.view_bank']):
            qs = qs.exclude(document_type=EmployeeDocument.DocType.BANK_STATEMENT)
        return qs

    def get_serializer(self, *args, **kwargs):
        serializer = super().get_serializer(*args, **kwargs)
        if not getattr(self, 'swagger_fake_view', False):
            target = getattr(serializer, 'child', serializer)
            if 'employee' in target.fields:
                target.fields['employee'].queryset = self._employees()
        return serializer

    def perform_create(self, serializer):
        self._check_bank_document(serializer)
        serializer.save(uploaded_by=self.request.user)

    def perform_update(self, serializer):
        self._check_bank_document(serializer)
        serializer.save()

    def _check_bank_document(self, serializer):
        if serializer.validated_data.get('document_type') == EmployeeDocument.DocType.BANK_STATEMENT:
            if not PermissionService.has_permissions(self.request.user, self.request.business, ['employee.view_bank']):
                raise PermissionDenied('Bank details permission is required.')

    @extend_schema(responses={200: {'type': 'object'}})
    @action(detail=True, methods=['get'], url_path='download-link')
    def download_link(self, request, pk=None):
        """Issue a short-lived signed download URL for an authorized employee document."""
        from common.uploads import DEFAULT_DOWNLOAD_TTL, make_download_token
        doc = self.get_object()
        token = make_download_token(doc.pk, request.business.pk)
        return Response({
            'download_url': f'/api/v1/employees/documents/download/?token={token}',
            'expires_in_seconds': DEFAULT_DOWNLOAD_TTL,
            'file_name': doc.file_name,
        })

    @extend_schema(responses={200: {'type': 'string', 'format': 'binary'}})
    @action(
        detail=False, methods=['get'], url_path='download',
        permission_classes=[permissions.AllowAny], authentication_classes=[],
    )
    def download(self, request):
        """Stream a private document using a valid, unexpired signed token."""
        import os
        from django.http import FileResponse
        from common.uploads import DEFAULT_DOWNLOAD_TTL, verify_download_token

        token = request.query_params.get('token', '')
        try:
            payload = verify_download_token(token, max_age=DEFAULT_DOWNLOAD_TTL)
        except ValueError as exc:
            msg = 'Download link has expired.' if str(exc) == 'expired' else 'Invalid download link.'
            return Response({'error': {'message': msg}}, status=status.HTTP_403_FORBIDDEN)

        doc = EmployeeDocument.objects.filter(
            pk=payload['doc'], employee__business_id=payload['biz'],
        ).first()
        if not doc or not doc.file:
            return Response({'error': {'message': 'Document not found.'}}, status=status.HTTP_404_NOT_FOUND)
        safe_name = os.path.basename(doc.file_name or doc.file.name).replace('"', '')
        response = FileResponse(doc.file.open('rb'), as_attachment=True, filename=safe_name)
        response['Cache-Control'] = 'private, no-store'
        response['X-Content-Type-Options'] = 'nosniff'
        return response
