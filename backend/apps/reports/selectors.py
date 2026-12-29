from datetime import timedelta

from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.attendance.models import AttendanceRecord
from apps.attendance.scope import business_zone
from apps.attendance.services import AttendanceService
from apps.employees.models import Employee
from apps.payroll.models import PayrollRun


Status = AttendanceRecord.Status
PRESENT = (Status.PRESENT, Status.HALF_DAY, Status.ON_DUTY)
LEAVE = AttendanceService.FULL_DAY_LEAVE
DAYS_OFF = (Status.WEEKLY_OFF, Status.HOLIDAY, Status.COMPENSATORY_OFF)


def today_groups(business, today):
    """Apply these predicates only to a scoped employee queryset."""
    marked = AttendanceRecord.objects.filter(business=business, date=today)

    def marked_as(statuses):
        return Q(pk__in=marked.filter(status__in=statuses).values('employee_id'))

    active = Q(status=Employee.Status.ACTIVE)
    return {
        'active': active,
        'present': active & marked_as(PRESENT),
        'on_leave': active & marked_as(LEAVE),
        'absent': active & ~marked_as(PRESENT + LEAVE + DAYS_OFF),
    }


def today_counts(business, today):
    return {key: Count('pk', filter=predicate) for key, predicate in today_groups(business, today).items()}


def attendance_trend(records, today, present_today):
    start = today - timedelta(days=6)
    # Former employees' historical punches remain valid. Today uses the active roster.
    daily = dict(records.filter(date__gte=start, date__lt=today, status__in=PRESENT)
                 .values('date').annotate(total=Count('pk')).values_list('date', 'total'))
    daily[today] = present_today
    return [{'date': day, 'present': daily.get(day, 0)}
            for day in (start + timedelta(days=i) for i in range(7))]


def workforce_summary(business, employees, branches, show_attendance):
    counts = {
        'departments_count': Count('department_id', distinct=True),
        'total_employees': Count('pk'),
    }
    if show_attendance:
        counts.update(today_counts(business, timezone.localdate(timezone=business_zone(business))))
    else:
        counts['active'] = Count('pk', filter=Q(status=Employee.Status.ACTIVE))
    data = employees.aggregate(**counts)
    data['active_employees'] = data.pop('active')
    data['branches_count'] = branches.count()
    if show_attendance:
        data['attendance_today'] = {key: data.pop(key) for key in ('present', 'on_leave', 'absent')}
    return data


def payroll_history(business, employees=None, period=None):
    runs = PayrollRun.objects.filter(business=business)
    if period:
        runs = runs.filter(period_start__range=period)
    scoped = employees is not None
    if scoped:
        # Filter items before aggregating so out-of-scope wages never enter totals.
        runs = runs.filter(items__employee__in=employees).annotate(
            gross=Sum('items__gross_salary'), deductions=Sum('items__total_deductions'),
            net=Sum('items__net_salary'),
        )
    runs = runs.annotate(headcount=Count('items'))
    return [{
        'id': str(run.id), 'name': run.name, 'period_start': run.period_start, 'period_end': run.period_end,
        'status': run.status, 'employee_count': run.headcount,
        'gross': run.gross if scoped else run.total_gross,
        'deductions': run.deductions if scoped else run.total_deductions,
        'net': run.net if scoped else run.total_net,
    } for run in runs.order_by('-period_start', '-pk')[:12]]
