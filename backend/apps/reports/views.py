import csv
from io import StringIO

from django.db.models import Count
from django.http import StreamingHttpResponse
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, views
from rest_framework.response import Response

from apps.accounts.services import PermissionService
from apps.attendance.models import AttendanceRecord
from apps.attendance.scope import business_zone, workforce_scope
from apps.expenses.finance import company_grants, month_range, monthly_finance, payroll_month
from apps.expenses.schema import BRANCH, OVERVIEW, PAYROLL_REPORT, responses
from common.mixins import PrivateResponseMixin, SuccessResponseMixin
from common.query import MonthQuery, validated_query
from common.pagination import SmallResultsSetPagination
from common.permissions import HasPermission, IsBusinessMember

from .queries import BankQuery, DateRange, PunchQuery, WorkforceQuery
from .schema import ATTENDANCE, BANK, PUNCH_RESPONSES, WORKFORCE
from .selectors import attendance_trend, payroll_history, today_counts, today_groups, workforce_summary


def filter_dates(records, query):
    if 'date_from' in query:
        records = records.filter(date__gte=query['date_from'])
    if 'date_to' in query:
        records = records.filter(date__lte=query['date_to'])
    return records


def csv_download(filename, columns, rows):
    def chunks():
        buffer = StringIO()
        writer = csv.writer(buffer)
        writer.writerow(columns)
        for row in rows:
            # Keep employee-entered text from becoming spreadsheet formulas.
            writer.writerow(["'" + value if isinstance(value, str) and value.lstrip(' ').startswith(
                ('=', '+', '-', '@', '\t', '\r', '\n')) else value for value in row])
            if buffer.tell() >= 32768:
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate()
        if buffer.tell():
            yield buffer.getvalue()

    response = StreamingHttpResponse(chunks(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename}.csv"'
    return response


class ReportView(PrivateResponseMixin, views.APIView):
    permission_classes = [permissions.IsAuthenticated, IsBusinessMember, HasPermission]


class PunchReportView(ReportView):
    required_permissions = ['attendance.view_reports']

    @extend_schema(parameters=[PunchQuery], responses=PUNCH_RESPONSES)
    def get(self, request):
        query = validated_query(request, PunchQuery)
        business = request.business
        employees, branches = workforce_scope(request, business)
        all_records = AttendanceRecord.objects.filter(business=business, employee__in=employees)
        records = filter_dates(all_records, query).select_related('employee').only(
            'id', 'date', 'check_in', 'check_out', 'employee__first_name',
            'employee__last_name', 'employee__employee_code',
        ).order_by('-date', 'employee__first_name', 'employee__last_name', 'id')
        zone = business_zone(business)

        def row(record):
            def clock(stamp):
                return timezone.localtime(stamp, zone).strftime('%H:%M') if stamp else None
            return {
                'id': record.pk, 'employee': record.employee.full_name,
                'employee_code': record.employee.employee_code, 'date': record.date,
                'check_in': clock(record.check_in), 'check_out': clock(record.check_out),
            }

        if query.get('download') == 'csv':
            return csv_download('punch-report', ['Employee', 'Employee code', 'Attendance date', 'Punch in', 'Punch out'], (
                (item['employee'], item['employee_code'], item['date'], item['check_in'] or 'Missing punch', item['check_out'] or 'Missing punch')
                for item in map(row, records.iterator(chunk_size=500))
            ))

        paginator = SmallResultsSetPagination()
        page = paginator.paginate_queryset(records, request)
        today = timezone.localdate(timezone=zone)
        totals = employees.aggregate(**today_counts(business, today))
        trend = attendance_trend(all_records, today, totals['present'])
        return Response({'data': {
            'results': [row(record) for record in page], 'count': paginator.page.paginator.count,
            'branches': list(branches.values('id', 'name')), 'today': today, 'timezone': str(zone),
            'totals': totals, 'trend': trend,
        }})


class WorkforceReportView(ReportView):
    required_permissions = ['attendance.view_reports']

    @extend_schema(parameters=[WorkforceQuery], responses=responses(WORKFORCE, paginated=True))
    def get(self, request):
        query = validated_query(request, WorkforceQuery)
        business = request.business
        employees, _ = workforce_scope(request, business)
        groups = today_groups(business, timezone.localdate(timezone=business_zone(business)))
        employees = employees.filter(groups[query['group']]).select_related('branch').only(
            'id', 'employee_code', 'first_name', 'last_name', 'branch__name',
        ).order_by('first_name', 'last_name', 'pk')
        paginator = SmallResultsSetPagination()
        page = paginator.paginate_queryset(employees, request)
        return paginator.get_paginated_response([
            {'id': e.pk, 'employee': e.full_name, 'employee_code': e.employee_code, 'branch': e.branch.name if e.branch else ''}
            for e in page
        ])


class BankDetailsReportView(ReportView):
    required_permissions = ['employee.view_bank']

    @extend_schema(parameters=[BankQuery], responses=responses(BANK, paginated=True))
    def get(self, request):
        query = validated_query(request, BankQuery)
        employees, branches = workforce_scope(request, request.business)
        if query['branches_only']:
            return Response({'branches': list(branches.values('id', 'name'))})
        employees = employees.only(
            'id', 'first_name', 'last_name', 'employee_code', 'bank_name', 'bank_account_number', 'bank_ifsc_code',
        ).order_by('first_name', 'last_name', 'pk')
        paginator = SmallResultsSetPagination()
        page = paginator.paginate_queryset(employees, request)
        return paginator.get_paginated_response([{
            'id': e.pk, 'employee': e.full_name, 'employee_code': e.employee_code, 'bank_name': e.bank_name,
            'bank_account_number': e.bank_account_number, 'bank_ifsc_code': e.bank_ifsc_code,
        } for e in page])


class PrivateReportView(SuccessResponseMixin, ReportView):
    pass


class BusinessOverviewView(PrivateReportView):
    required_permissions = ['report.view']

    @extend_schema(parameters=[MonthQuery, BRANCH], responses=responses(OVERVIEW))
    def get(self, request):
        business = request.business
        query = validated_query(request, MonthQuery)
        period = month_range(business, query.get('month'))
        employees, branches = workforce_scope(request, business)
        show_attendance = PermissionService.has_permissions(request.user, business, ['attendance.view_reports'])
        data = workforce_summary(business, employees, branches, show_attendance)
        grants = set() if request.query_params.get('branch') else company_grants(request.user, business)
        data['financials'] = monthly_finance(business, period, grants) if grants else {}
        return Response(data)


class AttendanceReportView(PrivateReportView):
    required_permissions = ['attendance.view_reports']

    MAX_RANGE_DAYS = 366

    @extend_schema(parameters=[DateRange], responses=responses(ATTENDANCE))
    def get(self, request):
        from rest_framework.exceptions import ValidationError

        business = request.business
        today = timezone.localdate(timezone=business_zone(business))
        params = {'date_from': today.replace(day=1), 'date_to': today, **request.query_params.dict()}
        filters = DateRange(data=params)
        filters.is_valid(raise_exception=True)
        period = filters.validated_data
        if (period['date_to'] - period['date_from']).days + 1 > self.MAX_RANGE_DAYS:
            raise ValidationError({'date_to': [f'Select a range of at most {self.MAX_RANGE_DAYS} days.']})
        employees, _ = workforce_scope(request, business)
        records = filter_dates(AttendanceRecord.objects.filter(business=business, employee__in=employees), period)
        return Response({
            'period': {'from': period['date_from'], 'to': period['date_to']},
            'summary': list(records.values('status').annotate(count=Count('pk')).order_by('status')),
            'timeline': list(records.values('date', 'status').annotate(count=Count('pk')).order_by('date', 'status')),
        })


class PayrollReportView(PrivateReportView):
    required_permissions = ['payroll.view', 'report.view']

    @extend_schema(parameters=[MonthQuery, BRANCH], responses=responses(PAYROLL_REPORT))
    def get(self, request):
        business = request.business
        query = validated_query(request, MonthQuery)
        first = query.get('month')
        period = month_range(business, first) if first else None
        scoped = bool(request.query_params.get('branch')) or (
            not request.user.is_superuser and PermissionService.get_user_scope(request.user, business) != 'BUSINESS'
        )
        if period and not scoped:
            return Response(payroll_month(business, period))
        employees = workforce_scope(request, business)[0] if scoped else None
        return Response(payroll_history(business, employees, period))
