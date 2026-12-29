"""Scoped attendance history and company-local, page-independent work hours."""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Exists, OuterRef, Prefetch

from apps.employees.models import Employee
from apps.payroll.models import PayrollItem
from .models import AttendanceCorrection, AttendancePunch, AttendanceRecord
from .services import AttendanceService


STAFF_FIELDS = ('id', 'first_name', 'last_name', 'employee_code', 'status', 'deactivated_on',
                'is_field_employee', 'branch__name', 'branch__business_id')
DAY_FIELDS = ('employee_id', 'date', 'check_in', 'check_out', 'working_hours', 'status', 'is_locked', 'updated_at')


def recorded_hours(record):
    """Only recorded work counts here. Estimated manual days belong to payroll."""
    if not record or record.status not in ('PRESENT', 'HALF_DAY', 'ON_DUTY'):
        return Decimal('0')
    if record.working_hours and record.working_hours > 0:
        return record.working_hours
    if record.check_in and record.check_out and record.check_out > record.check_in:
        seconds = (record.check_out - record.check_in).total_seconds()
        return (Decimal(str(seconds)) / 3600).quantize(Decimal('0.01'))
    return Decimal('0')


def roster_row(employee, record, day, today, can_mark, business):
    branch = employee.branch
    return {
        'id': employee.pk, 'name': employee.full_name, 'code': employee.employee_code,
        'branch': branch.name if branch and branch.business_id == business.pk else '',
        'field': employee.is_field_employee,
        'status': record.get_status_display() if record else 'Unmarked',
        'date': record.date if record else day,
        'in': record.check_in if record else None, 'out': record.check_out if record else None,
        'working_hours': recorded_hours(record) if record else None,
        'version': record.updated_at.isoformat() if record else 'empty',
        'can_mark': can_mark and day == today and employee.status == Employee.Status.ACTIVE
                    and AttendanceService.can_punch(employee, today, record),
    }


def hours_and_current(records, today):
    week = today - timedelta(days=today.weekday())
    month = today.replace(day=1)
    yesterday = today - timedelta(days=1)
    # One record per employee and day. Include an open overnight shift even on a Monday the 1st.
    rows = records.filter(date__range=(min(week, month, yesterday), today)).only(*DAY_FIELDS).order_by()
    days = {r.date: r for r in rows}
    current = days.get(today)
    prior = days.get(yesterday)
    if not current and prior and prior.check_in and not prior.check_out:
        current = prior
    hours = {day: recorded_hours(row) for day, row in days.items()}
    return {
        'week_start': week, 'month_start': month, 'today': hours.get(today, 0),
        'weekly': sum(value for day, value in hours.items() if day >= week),
        'monthly': sum(value for day, value in hours.items() if day >= month),
    }, current


def history_rows(records, include_punches):
    rows = records.select_related('employee').only(
        *DAY_FIELDS, 'employee__first_name', 'employee__last_name', 'employee__employee_code',
    ).order_by('-date', '-check_in', 'pk')
    pending = AttendanceCorrection.objects.filter(attendance_id=OuterRef('pk'), status='PENDING')
    finalized = PayrollItem.objects.filter(
        employee_id=OuterRef('employee_id'), payroll_run__business_id=OuterRef('business_id'),
        payroll_run__period_start__lte=OuterRef('date'), payroll_run__period_end__gte=OuterRef('date'),
        payroll_run__status__in=['APPROVED', 'LOCKED'],
    )
    rows = rows.annotate(pending_correction=Exists(pending), finalized=Exists(finalized))
    if include_punches:
        punches = AttendancePunch.objects.only('attendance_id', 'punch_type', 'timestamp').order_by('timestamp', 'pk')
        rows = rows.prefetch_related(Prefetch('punches', queryset=punches, to_attr='events'))
    return rows


def history_row(record):
    row = {
        'id': record.pk, 'date': record.date, 'employee': record.employee_id,
        'status_code': record.status, 'version': record.updated_at.isoformat(),
        'pending_correction': record.pending_correction,
        'protected': record.is_locked or record.finalized or record.status in AttendanceService.FULL_DAY_LEAVE,
        'employee_name': record.employee.full_name, 'employee_code': record.employee.employee_code,
        'status': record.get_status_display(), 'check_in': record.check_in,
        'check_out': record.check_out, 'working_hours': recorded_hours(record),
    }
    if hasattr(record, 'events'):
        row['punches'] = [{'punch_type': p.punch_type, 'timestamp': p.timestamp} for p in record.events]
    return row
