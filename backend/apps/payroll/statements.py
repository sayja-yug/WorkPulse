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
    rates = EmployeeSalaryStructure.objects.filter(
        business=business, employee_id=OuterRef('pk'), is_current=True)
    staff = Employee.objects.filter(business=business, pk__in=employee_ids).only(
        'employee_code', 'first_name', 'last_name'
    ).annotate(
        rate=Subquery(rates.values('base_salary')[:1])).in_bulk()
    advances = PayrollService.advance_schedule(business, employee_ids)
    by_month = defaultdict(list)
    for pk, month in periods:
        by_month[month].append(pk)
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
        row = dict(employee=pk, employee_name=employee.full_name, employee_code=employee.employee_code,
                   period=month, month=month.strftime('%B %Y'), rate=employee.rate,
                   current=month == today.replace(day=1), multiplier=policy['overtime_multiplier'])
        if employee.rate and employee.rate > 0:
            wages = PayrollService.hourly_earnings(grouped[pk, month], employee.rate, policy)
            pf, tax = PayrollService.basic_deductions(wages['basic'])
            end = month.replace(day=monthrange(month.year, month.month)[1])
            due = PayrollService.due_installments(advances.get(pk, ()), end)
            advance = min(due, max(Decimal('0.00'), wages['gross'] - pf - tax))
            net = max(Decimal('0.00'), wages['gross'] - pf - tax - advance)
            row.update(wages, pf=pf, tax=tax, advance=advance, net=net)
        results.append(row)
    return results
