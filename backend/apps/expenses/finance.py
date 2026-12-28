"""Company finance read model. Earned wages use the work month, cash uses the payment date."""
from calendar import monthrange
from datetime import date
from decimal import Decimal
from itertools import islice

from django.db.models import Count, F, Q, Sum, Value
from django.utils import timezone
from rest_framework import serializers

from apps.accounts.services import PermissionService
from apps.attendance.models import AttendanceRecord
from apps.attendance.scope import business_zone
from apps.payroll.models import PayrollItem, PayrollRun, SalaryPayment
from apps.payroll.statements import monthly_statements
from .models import CashTransaction, Expense

ZERO = Decimal('0.00')


def month_range(request, business):
    raw = request.query_params.get('month')
    if raw is None:
        first = timezone.localdate(timezone=business_zone(business)).replace(day=1)
    else:
        try:
            first = date.fromisoformat(raw + '-01')
            if first.isoformat()[:7] != raw:
                raise ValueError
        except ValueError:
            raise serializers.ValidationError({'month': 'Use a valid month in YYYY-MM format.'})
    return first, first.replace(day=monthrange(first.year, first.month)[1])


def company_grants(user, business):
    if user.is_superuser:
        return {'expense.view', 'payroll.view'}
    if PermissionService.get_user_scope(user, business) != 'BUSINESS':
        return set()
    return PermissionService.get_user_permissions(user, business)


def payroll_month(business, period):
    first = period[0]
    items = PayrollItem.objects.filter(
        payroll_run__business=business, employee__business=business,
        payroll_run__period_start__range=period,
    )
    issued = items.filter(payroll_run__status__in=[PayrollRun.Status.APPROVED, PayrollRun.Status.LOCKED])
    review = items.filter(payroll_run__status=PayrollRun.Status.REVIEW).exclude(
        employee_id__in=issued.values('employee_id'))
    # An issued or calculated item replaces the same employee's live estimate.
    records = AttendanceRecord.objects.filter(
        business=business, employee__business=business, employee__salary_type='HOURLY',
        date__range=period, date__lte=timezone.localdate(timezone=business_zone(business)),
    ).exclude(employee_id__in=items.filter(payroll_run__status__in=[
        PayrollRun.Status.REVIEW, PayrollRun.Status.APPROVED, PayrollRun.Status.LOCKED
    ]).values('employee_id'))
    totals = dict(gross=ZERO, net=ZERO, issued=ZERO, review=ZERO, provisional=ZERO,
                  missing_rates=0, flagged_days=0, incomplete=0, assumed=0, entries=0)
    for status, rows in [('issued', issued), ('review', review)]:
        values = rows.aggregate(gross=Sum('gross_salary'), net=Sum('net_salary'), count=Count('pk'))
        if values['net'] is not None:
            totals[status] = values['net']
            totals['gross'] += values['gross']
            totals['net'] += values['net']
            totals['entries'] += values['count']
    ids = records.order_by('employee_id').values_list('employee_id', flat=True).distinct().iterator(chunk_size=200)
    while batch := list(islice(ids, 200)):
        for row in monthly_statements(records, business, [(pk, first) for pk in batch]):
            if 'net' not in row:
                totals['missing_rates'] += 1
                continue
            totals['entries'] += 1
            totals['provisional'] += row['net']
            totals['net'] += row['net']
            totals['gross'] += row['gross']
            totals['flagged_days'] += len(row['long_days'])
            totals['incomplete'] += row['incomplete']
            totals['assumed'] += row['assumed']
    return totals


def payments(business):
    return SalaryPayment.objects.filter(
        payroll_item__payroll_run__business=business, employee__business=business,
        employee_id=F('payroll_item__employee_id'), status=SalaryPayment.Status.COMPLETED,
    )


def cash_totals(business, period, include_payroll):
    first, last = period
    entries = CashTransaction.objects.filter(business=business, date__lte=last)
    incoming = Q(type=CashTransaction.Type.CASH_IN)
    outgoing = Q(type=CashTransaction.Type.CASH_OUT)
    before = Q(date__lt=first)
    cash = entries.aggregate(
        opening_in=Sum('amount', filter=incoming & before, default=ZERO),
        opening_out=Sum('amount', filter=outgoing & before, default=ZERO),
        deposits=Sum('amount', filter=incoming & ~before, default=ZERO),
        withdrawals=Sum('amount', filter=outgoing & ~before, default=ZERO),
    )
    opening = cash['opening_in'] - cash['opening_out']
    paid = ZERO
    if include_payroll:
        salaries = payments(business).filter(payment_date__lte=last).aggregate(
            prior=Sum('amount', filter=Q(payment_date__lt=first), default=ZERO),
            paid=Sum('amount', filter=Q(payment_date__gte=first), default=ZERO),
        )
        opening -= salaries['prior']
        paid = salaries['paid']
    outflow = cash['withdrawals'] + paid
    return dict(opening=opening, deposits=cash['deposits'], withdrawals=cash['withdrawals'],
                payroll_paid=paid if include_payroll else None, outflow=outflow,
                closing=opening + cash['deposits'] - outflow)


def monthly_finance(business, period, grants):
    result = {'month': period[0].isoformat()[:7]}
    include_payroll = 'payroll.view' in grants
    gross = ZERO
    if include_payroll:
        payroll = payroll_month(business, period)
        result.update(payroll=payroll, monthly_payroll_total=payroll['net'])
        gross = payroll['gross']
    if 'expense.view' in grants:
        cash = cash_totals(business, period, include_payroll)
        approved = Expense.objects.filter(
            business=business, status=Expense.Status.APPROVED, date__range=period,
            category__type='EXPENSE', category__business=business,
        ).aggregate(total=Sum('amount', default=ZERO))['total']
        # Salary payments settle the wage cost. Adding them here would double count it.
        result.update(cash=cash, approved_expenses=approved,
                      monthly_expenses_total=approved + cash['withdrawals'] + gross)
    return result


def ledger_entries(business, period, include_payroll):
    # Identical annotated columns keep UNION order consistent on Django 5.1.
    def project(query, day, kind, text, source):
        return query.order_by().values(
            'id', 'created_at', 'amount', 'payment_mode', entry_date=day,
            direction=kind, narration=text, source=Value(source),
        )

    rows = project(CashTransaction.objects.filter(business=business, date__range=period),
                   F('date'), F('type'), F('description'), 'Manual')
    if include_payroll:
        salaries = project(payments(business).filter(payment_date__range=period),
                           F('payment_date'), Value('CASH_OUT'), F('payroll_item__payroll_run__name'), 'Payroll')
        rows = rows.union(salaries, all=True)
    return rows.order_by('-entry_date', '-created_at', 'source', 'id')
