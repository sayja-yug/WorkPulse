"""Phase 3.06 connection budget, timeout, and route query-limit regression tests."""
import runpy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from django.db import OperationalError, connection, transaction
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.accounts.models import Role, User, UserRole
from apps.attendance.models import AttendancePunch, AttendanceRecord
from apps.branches.models import Branch, Department, Designation
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee, EmploymentHistory
from apps.expenses.models import CashTransaction, Expense, ExpenseCategory
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun
from config.settings.base import (
    DB_CONN_MAX_AGE,
    DB_IDLE_TX_TIMEOUT_MS,
    DB_LOCK_TIMEOUT_MS,
    DB_STATEMENT_TIMEOUT_MS,
    build_pg_options,
)

pytestmark = pytest.mark.django_db

# Enforced max SQL queries per route (derived from docs/PHASE_3_PG_BASELINE.md + small margin).
ROUTE_QUERY_BUDGETS = {
    'dashboard_punches': 12,
    'employee_directory': 10,
    'attendance_register': 13,
    'attendance_history': 14,
    'reports_overview': 24,
    'monthly_ledger': 20,
    'provisional_statements': 15,
    'employment_history': 9,
    'calculate_payroll': 28,
}


def test_build_pg_options_defaults_and_overrides():
    opts = build_pg_options()
    assert opts['connect_timeout'] > 0
    assert f'-c statement_timeout={DB_STATEMENT_TIMEOUT_MS}' in opts['options']
    assert f'-c lock_timeout={DB_LOCK_TIMEOUT_MS}' in opts['options']
    assert f'-c idle_in_transaction_session_timeout={DB_IDLE_TX_TIMEOUT_MS}' in opts['options']
    assert 'sslmode' not in opts

    ssl_opts = build_pg_options(connect_timeout=3, sslmode='require')
    assert ssl_opts['connect_timeout'] == 3
    assert ssl_opts['sslmode'] == 'require'

    # Zero omits startup options for PgBouncer transaction-pooling compatibility.
    bare = build_pg_options(statement_timeout_ms=0, lock_timeout_ms=0, idle_tx_timeout_ms=0)
    assert 'options' not in bare

    assert 0 <= DB_CONN_MAX_AGE <= 300


def test_gunicorn_budget_defaults(monkeypatch):
    for var in (
        'WEB_CONCURRENCY', 'GUNICORN_THREADS', 'GUNICORN_TIMEOUT',
        'GUNICORN_GRACEFUL_TIMEOUT', 'GUNICORN_KEEPALIVE',
        'GUNICORN_MAX_REQUESTS', 'GUNICORN_MAX_REQUESTS_JITTER',
    ):
        monkeypatch.delenv(var, raising=False)
    conf_path = Path(__file__).resolve().parent.parent / 'gunicorn.conf.py'
    cfg = runpy.run_path(str(conf_path))
    assert cfg['workers'] == 1
    assert cfg['threads'] == 4
    assert cfg['workers'] * cfg['threads'] <= 8
    assert 30 <= cfg['timeout'] <= 120
    assert cfg['graceful_timeout'] >= 15
    assert cfg['max_requests'] >= 500


@pytest.mark.skipif(connection.vendor != 'postgresql', reason='PostgreSQL-only session timeout check')
def test_postgres_enforces_configured_session_timeouts():
    with connection.cursor() as cur:
        cur.execute('SHOW statement_timeout')
        assert cur.fetchone()[0] == f'{DB_STATEMENT_TIMEOUT_MS // 1000}s'
        cur.execute('SHOW lock_timeout')
        assert cur.fetchone()[0] == f'{DB_LOCK_TIMEOUT_MS // 1000}s'
        cur.execute('SHOW idle_in_transaction_session_timeout')
        assert cur.fetchone()[0] == f'{DB_IDLE_TX_TIMEOUT_MS // 1000}s'

    # Verify statement_timeout actively cancels a slow query inside a rolled-back savepoint.
    with pytest.raises(OperationalError):
        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("SET LOCAL statement_timeout = '150ms'")
                cur.execute('SELECT pg_sleep(2)')


def _seed_budget_fixture():
    business = Business.objects.create(name='Budget Biz', timezone='Asia/Kolkata')
    owner = User.objects.create_user(email='owner@budget.test', active_business=business)
    BusinessMembership.objects.create(user=owner, business=business, is_owner=True)
    owner_role, _ = Role.objects.get_or_create(
        code='BUSINESS_OWNER',
        defaults={'name': 'Business Owner', 'is_system': True},
    )
    UserRole.objects.create(business=business, user=owner, role=owner_role)

    branch = Branch.objects.create(business=business, name='HQ', code='HQ')
    dept = Department.objects.create(business=business, name='Ops', code='OPS')
    desig = Designation.objects.create(business=business, name='Staff')

    start = date(2025, 11, 1)
    end = date(2025, 11, 30)
    staff = Employee.objects.bulk_create([
        Employee(
            business=business,
            employee_code=f'B{i:04d}',
            first_name=f'Staff{i}',
            branch=branch,
            department=dept,
            designation=desig,
            salary_type='HOURLY' if i < 35 else 'MONTHLY',
            joining_date=date(2024, 1, 1),
        )
        for i in range(50)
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
        for d in range(5)
    ])
    AttendancePunch.objects.bulk_create([
        AttendancePunch(attendance=r, punch_type='CHECK_IN', timestamp=r.check_in)
        for r in att_rows[:30]
    ])
    EmploymentHistory.objects.bulk_create([
        EmploymentHistory(
            employee=staff[0], change_type='PROMOTION',
            effective_date=date(2024, 1, 1) + timedelta(days=i), notes=f'H{i}',
        )
        for i in range(25)
    ])
    category = ExpenseCategory.objects.create(business=business, name='Ops', code='OPS', type='EXPENSE')
    CashTransaction.objects.bulk_create([
        CashTransaction(
            business=business, type='CASH_IN', amount=Decimal('500.00'),
            category=category, description=f'Tx {i}',
            date=start + timedelta(days=i % 20), balance_after=Decimal('0.00'), created_by=owner,
        )
        for i in range(25)
    ])
    Expense.objects.bulk_create([
        Expense(
            business=business, category=category, amount=Decimal('250.00'),
            description=f'Exp {i}', date=start + timedelta(days=i % 20),
            created_by=owner, status='APPROVED',
        )
        for i in range(15)
    ])
    run = PayrollRun.objects.create(
        business=business, name='Nov 2025 Budget', period_start=start, period_end=end,
    )
    client = APIClient()
    client.credentials(
        HTTP_AUTHORIZATION='Bearer ' + str(AccessToken.for_user(owner)),
        HTTP_X_BUSINESS_ID=str(business.pk),
    )
    return client, staff[0], run


def test_measured_routes_stay_within_query_budgets():
    from django.core.management import call_command
    call_command('init_system', verbosity=0)

    client, emp, run = _seed_budget_fixture()
    routes = [
        ('dashboard_punches', 'GET', 'reports/punches/'),
        ('employee_directory', 'GET', 'employees/'),
        ('attendance_register', 'GET', 'attendance/register/?active=true&date=2025-11-02'),
        ('attendance_history', 'GET', f'attendance/history/?employee={emp.pk}'),
        ('reports_overview', 'GET', 'reports/overview/?month=2025-11'),
        ('monthly_ledger', 'GET', 'expenses/ledger/?month=2025-11'),
        ('provisional_statements', 'GET', 'payroll/payslips/provisional/'),
        ('employment_history', 'GET', f'employees/{emp.pk}/history/?page=1&page_size=20'),
        ('calculate_payroll', 'POST', f'payroll/runs/{run.pk}/calculate/'),
    ]
    for key, method, path in routes:
        fn = client.post if method == 'POST' else client.get
        with CaptureQueriesContext(connection) as ctx:
            res = fn('/api/v1/' + path)
        assert res.status_code in (200, 201), f'{key} ({path}) returned {res.status_code}'
        limit = ROUTE_QUERY_BUDGETS[key]
        assert len(ctx) <= limit, f'{key} ran {len(ctx)} queries (budget <= {limit})'
