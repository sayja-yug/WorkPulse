"""Phase 3.02 representative PostgreSQL baseline benchmark.

Must run via run_disposable_pg_check.py against a temporary loopback
PostgreSQL database (never touches any existing database or remote server).
"""
import os
import platform
import statistics
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from math import ceil
from pathlib import Path
from time import perf_counter

LOOPBACK = {'127.0.0.1', 'localhost', '::1'}


def main():
    import django
    from django.conf import settings
    if settings.configured:
        raise RuntimeError('Start in a fresh Python process.')
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings.testing_postgres'
    django.setup()

    from django.core.management import call_command
    from django.db import connection, transaction
    from django.db.models import OuterRef, Q, Subquery
    from rest_framework.test import APIClient
    from rest_framework_simplejwt.tokens import AccessToken

    from apps.accounts.models import Role, User, UserRole
    from apps.attendance.models import AttendancePunch, AttendanceRecord
    from apps.branches.models import Branch, Department, Designation
    from apps.businesses.models import Business, BusinessMembership
    from apps.employees.models import Employee, EmploymentHistory
    from apps.expenses.models import CashTransaction, Expense, ExpenseCategory
    from apps.payroll.models import EmployeeSalaryStructure, PayrollRun

    if connection.vendor != 'postgresql' or connection.settings_dict.get('HOST') not in LOOPBACK:
        raise RuntimeError('Only a disposable loopback PostgreSQL database is allowed.')

    call_command('migrate', interactive=False, verbosity=0)
    call_command('init_system', verbosity=0)

    business = Business.objects.create(name='PG Benchmark', timezone='Asia/Kolkata')
    owner = User.objects.create_user(email='owner@pgbench.test', active_business=business)
    BusinessMembership.objects.create(user=owner, business=business, is_owner=True)
    UserRole.objects.create(business=business, user=owner, role=Role.objects.get(code='BUSINESS_OWNER'))

    branches = [
        Branch.objects.create(business=business, name=f'Branch {i}', code=f'BR{i}')
        for i in range(4)
    ]
    depts = [
        Department.objects.create(business=business, name=f'Dept {i}', code=f'DP{i}')
        for i in range(5)
    ]
    desigs = [
        Designation.objects.create(business=business, name=f'Role {i}')
        for i in range(5)
    ]

    start = date(2025, 11, 1)
    end = date(2025, 11, 30)
    staff = Employee.objects.bulk_create([
        Employee(
            business=business,
            employee_code=f'E{i:04d}',
            first_name=f'Worker{i}',
            branch=branches[i % len(branches)],
            department=depts[i % len(depts)],
            designation=desigs[i % len(desigs)],
            salary_type='HOURLY' if i < 150 else 'MONTHLY',
            joining_date=date(2024, 1, 1),
        )
        for i in range(200)
    ])
    EmployeeSalaryStructure.objects.bulk_create([
        EmployeeSalaryStructure(
            employee=e,
            business=business,
            effective_from=date(2024, 1, 1),
            base_salary=Decimal('100.00') if e.salary_type == 'HOURLY' else Decimal('30000.00'),
        )
        for e in staff
    ])
    att_rows = AttendanceRecord.objects.bulk_create([
        AttendanceRecord(
            employee=e,
            business=business,
            date=start + timedelta(days=d),
            status='PRESENT',
            source='MANUAL',
            check_in=datetime(2025, 11, 1 + d, 3, 30, tzinfo=timezone.utc),
            check_out=datetime(2025, 11, 1 + d, 12, 30, tzinfo=timezone.utc),
            working_hours=Decimal('9.00'),
        )
        for e in staff
        for d in range(30)
    ], batch_size=1000)
    AttendancePunch.objects.bulk_create([
        AttendancePunch(attendance=r, punch_type='CHECK_IN', timestamp=r.check_in)
        for r in att_rows[:1000]
    ], batch_size=1000)
    EmploymentHistory.objects.bulk_create([
        EmploymentHistory(employee=staff[0], change_type='PROMOTION',
                          effective_date=date(2024, 1, 1) + timedelta(days=i), notes=f'H{i}')
        for i in range(60)
    ])
    category = ExpenseCategory.objects.create(business=business, name='Ops', code='OPS', type='EXPENSE')
    CashTransaction.objects.bulk_create([
        CashTransaction(
            business=business,
            type='CASH_IN' if i % 2 == 0 else 'CASH_OUT',
            amount=Decimal('500.00'),
            category=category,
            description=f'Tx {i}',
            date=start + timedelta(days=i % 30),
            balance_after=Decimal('0.00'),
            created_by=owner,
        )
        for i in range(100)
    ])
    Expense.objects.bulk_create([
        Expense(
            business=business,
            category=category,
            amount=Decimal('250.00'),
            description=f'Exp {i}',
            date=start + timedelta(days=i % 30),
            created_by=owner,
            status='APPROVED',
        )
        for i in range(50)
    ])
    run = PayrollRun.objects.create(
        business=business, name='Nov 2025 Benchmark', period_start=start, period_end=end,
    )

    with connection.cursor() as cur:
        cur.execute('SELECT version()')
        pg_version = cur.fetchone()[0]
        cur.execute('ANALYZE')

    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION='Bearer ' + str(AccessToken.for_user(owner)),
        HTTP_X_BUSINESS_ID=str(business.pk),
    )

    def measure(name, path, method='GET'):
        samples, counts = [], []

        def counter(execute, sql, params, many, context):
            counts[-1] += 1
            return execute(sql, params, many, context)

        for _ in range(11):  # 1 warm-up + 10 measured
            counts.append(0)
            with transaction.atomic():
                with connection.execute_wrapper(counter):
                    t0 = perf_counter()
                    fn = client.post if method == 'POST' else client.get
                    res = fn('/api/v1/' + path)
                    samples.append(1000.0 * (perf_counter() - t0))
                if res.status_code not in (200, 201):
                    raise RuntimeError(f'{name} ({path}) returned {res.status_code}')
                transaction.set_rollback(True)
        warm = sorted(samples[1:])
        p50 = statistics.median(warm)
        p95 = warm[ceil(0.95 * len(warm)) - 1]
        return name, max(counts[1:]), p50, p95

    endpoints = [
        ('Dashboard punches', 'reports/punches/', 'GET'),
        ('Employee directory', 'employees/', 'GET'),
        ('Attendance register', 'attendance/register/?active=true&date=2025-11-15', 'GET'),
        ('Attendance history (emp)', f'attendance/history/?employee={staff[0].pk}', 'GET'),
        ('Reports overview', 'reports/overview/?month=2025-11', 'GET'),
        ('Monthly ledger', 'expenses/ledger/?month=2025-11', 'GET'),
        ('Provisional statements', 'payroll/payslips/provisional/', 'GET'),
        ('Employment history', f'employees/{staff[0].pk}/history/?page=1&page_size=20', 'GET'),
        ('Calculate payroll (200)', f'payroll/runs/{run.pk}/calculate/', 'POST'),
    ]

    results = []
    for name, path, method in endpoints:
        row = measure(name, path, method)
        results.append(row)
        print(f'{row[0]}: queries={row[1]} p50={row[2]:.2f}ms p95={row[3]:.2f}ms', flush=True)

    # Capture EXPLAIN (ANALYZE, BUFFERS) for representative queries.
    rate_sq = EmployeeSalaryStructure.objects.filter(
        business=business, employee_id=OuterRef('pk'), effective_from__lte=end,
    ).filter(
        Q(effective_to__isnull=True) | Q(effective_to__gte=start)
    ).order_by('-effective_from', '-created_at', '-pk').values('base_salary')[:1]

    plan_queries = [
        ('Attendance day lookup', AttendanceRecord.objects.filter(business=business, date=date(2025, 11, 15)).order_by()),
        ('Attendance employee/date range', AttendanceRecord.objects.filter(business=business, employee=staff[0], date__range=(start, end)).order_by('-date')),
        ('Payroll runs by month', PayrollRun.objects.filter(business=business, period_start__range=(start, end)).order_by()),
        ('Cashbook month range', CashTransaction.objects.filter(business=business, date__range=(start, end)).order_by('-date', '-created_at')),
        ('Approved expenses by month', Expense.objects.filter(business=business, status='APPROVED', date__range=(start, end)).order_by()),
        ('Effective salary rate subquery', Employee.objects.filter(business=business).annotate(rate=Subquery(rate_sq)).values('id', 'rate').order_by()),
    ]
    plans = []
    for label, qs in plan_queries:
        sql, params = qs.query.sql_with_params()
        with connection.cursor() as cur:
            cur.execute(f'EXPLAIN (ANALYZE, BUFFERS) {sql}', params)
            text = '\n'.join(row[0] for row in cur.fetchall())
        plans.append((label, text))

    out = Path(__file__).resolve().parent.parent / 'docs' / 'PHASE_3_PG_BASELINE.md'
    lines = [
        '# Phase 3.02 — Disposable PostgreSQL Baseline',
        '',
        'Measured against a fresh temporary local PostgreSQL cluster created by `run_disposable_pg_check.py` (no user or remote database touched).',
        '',
        '## Environment and Dataset',
        '',
        f'- **PostgreSQL:** `{pg_version}`',
        f'- **Host:** `{platform.system()} {platform.release()}` / Python `{platform.python_version()}`',
        '- **Dataset:** 1 business, 4 branches, 5 departments, 5 designations, **200 employees** (150 hourly, 50 monthly), 200 salary structures, **6,000 attendance records** (30 days × 200), 1,000 attendance punches, 60 employment history entries, 100 cash transactions, 50 approved expenses, 1 payroll run.',
        '- **Method:** 1 warm-up + 10 measured requests per endpoint via DRF `APIClient` with JWT auth inside rolled-back transactions.',
        '',
        '## Endpoint Baseline',
        '',
        '| Endpoint | Max SQL queries | Median ms | p95 ms |',
        '| --- | ---: | ---: | ---: |',
    ]
    for name, qcount, p50, p95 in results:
        lines.append(f'| {name} | {qcount} | {p50:.2f} | {p95:.2f} |')
    lines.extend(['', '## Execution Plans (`EXPLAIN ANALYZE, BUFFERS`)', ''])
    for label, text in plans:
        lines.extend([f'### {label}', '', '```text', text, '```', ''])
    lines.extend([
        '## Observations for Tasks 3.03–3.06',
        '',
        '- Compare these sequential in-process plans before adding any index migration (3.05).',
        '- Check approval/disbursement per-employee work at 1, 100, and 500 staff next in **3.03**.',
        '- Bound growing history/reporting reads and evaluate indexes for `payroll_runs`, `cash_transactions`, `expenses`, and `employee_salary_structures` using the measured plans above.',
        '',
    ])
    out.write_text('\n'.join(lines), encoding='utf-8')
    print(f'\nWrote baseline report to {out}', flush=True)


if __name__ == '__main__':
    main()
