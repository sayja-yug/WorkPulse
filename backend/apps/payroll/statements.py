"""Read-only monthly estimates. Issuing a slip remains an explicit payroll approval."""
from calendar import monthrange
from collections import defaultdict
from decimal import Decimal

from django.db.models import Exists, OuterRef, Q, Subquery
from django.db.models.functions import TruncMonth
from django.utils import timezone

from apps.attendance.scope import business_zone
from apps.employees.models import Employee
from .models import EmployeeSalaryStructure, Payslip
from .services import PayrollService


def pending_periods(records, business):
    issued = Payslip.objects.filter(
        business=business, employee_id=OuterRef('employee_id'),
    ).annotate(issued_month=TruncMonth('payroll_item__payroll_run__period_start')).filter(
        issued_month=OuterRef('period'))
    today = timezone.localdate(timezone=business_zone(business))
    return (records.filter(date__lte=today).annotate(period=TruncMonth('date'))
            .filter(~Exists(issued)).values_list('employee_id', 'period')
            .distinct().order_by('-period', 'employee_id'))


def monthly_statements(records, business, periods):
    if not periods:
        return []
    policy = PayrollService.get_company_policy(business)
    today = timezone.localdate(timezone=business_zone(business))
    employee_ids = {pk for pk, month in periods}
    by_month = defaultdict(list)
    for pk, month in periods:
        by_month[month].append(pk)
    staff_qs = Employee.objects.filter(business=business, pk__in=employee_ids).only(
        'employee_code', 'first_name', 'last_name'
    )
    rates_by_period = {}
    if len(by_month) == 1:
        only_month = next(iter(by_month))
        only_end = only_month.replace(day=monthrange(only_month.year, only_month.month)[1])
        subquery = PayrollService.effective_rate_subquery(business, only_month, only_end)
        staff = staff_qs.annotate(rate=Subquery(subquery)).in_bulk()
        for pk, emp in staff.items():
            rates_by_period[pk, only_month] = emp.rate
    else:
        staff = staff_qs.in_bulk()
        for month, ids in by_month.items():
            end = month.replace(day=monthrange(month.year, month.month)[1])
            subquery = PayrollService.effective_rate_subquery(business, month, end)
            for pk, rate in Employee.objects.filter(business=business, pk__in=ids).annotate(
                effective_rate=Subquery(subquery),
            ).values_list('pk', 'effective_rate'):
                rates_by_period[pk, month] = rate
    advances = PayrollService.advance_schedule(business, employee_ids)
    selected = Q()
    for month, ids in by_month.items():
        end = month.replace(day=monthrange(month.year, month.month)[1])
        selected |= Q(employee_id__in=ids, date__range=(month, min(end, today)))
    grouped = defaultdict(list)
    # Monthly summaries are read-only. Avoid constructing a deferred model for every day.
    rows = PayrollService.with_half_leave(records.filter(selected), business).order_by('date').values_list(
        'employee_id', 'date', 'status', 'source', 'working_hours', 'check_in', 'check_out', 'half_leave',
        named=True,
    )
    for rec in rows.iterator(chunk_size=1000):
        grouped[rec.employee_id, rec.date.replace(day=1)].append(rec)

    results = []
    for pk, month in periods:
        employee = staff.get(pk)
        if not employee or not grouped[pk, month]:
            continue
        end = month.replace(day=monthrange(month.year, month.month)[1])
        month_policy = PayrollService.get_company_policy(business, as_of=end)
        rate = rates_by_period.get((pk, month))
        row = dict(employee=pk, employee_name=employee.full_name, employee_code=employee.employee_code,
                   period=month, month=month.strftime('%B %Y'), rate=rate,
                   current=month == today.replace(day=1), multiplier=month_policy['overtime_multiplier'])
        if rate and rate > 0:
            wages = PayrollService.hourly_earnings(grouped[pk, month], rate, month_policy)
            pf, tax = PayrollService.basic_deductions(wages['basic'], month_policy)
            due = PayrollService.due_installments(advances.get(pk, ()), end)
            advance = min(due, max(Decimal('0.00'), wages['gross'] - pf - tax))
            net = max(Decimal('0.00'), wages['gross'] - pf - tax - advance)
            row.update(wages, pf=pf, tax=tax, advance=advance, net=net)
        results.append(row)
    return results
