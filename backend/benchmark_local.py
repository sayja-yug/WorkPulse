"""Repeatable Phase 1 benchmark. Only runs in a new in-memory SQLite database."""
import os
import sqlite3
import statistics
from datetime import date, timedelta
from math import ceil
from time import perf_counter


def benchmark():
    import django
    from django.conf import settings
    if settings.configured:
        raise RuntimeError('Start in a fresh Python process.')
    os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings.testing'
    django.setup()
    from django.core.management import call_command
    from django.db import connection, transaction
    from rest_framework.test import APIClient
    from rest_framework_simplejwt.tokens import AccessToken
    from apps.accounts.models import Role, User, UserRole
    from apps.attendance.models import AttendanceRecord
    from apps.businesses.models import Business, BusinessMembership
    from apps.employees.models import Employee
    from apps.payroll.models import EmployeeSalaryStructure, PayrollRun

    if connection.vendor != 'sqlite' or connection.settings_dict['NAME'] != ':memory:':
        raise RuntimeError('Only an isolated SQLite database is allowed.')
    call_command('migrate', interactive=False, verbosity=0)
    call_command('init_system', verbosity=0)
    business = Business.objects.create(name='Benchmark')
    user = User.objects.create_user(email='owner@example.test', active_business=business)
    BusinessMembership.objects.create(user=user, business=business, is_owner=True)
    UserRole.objects.create(business=business, user=user, role=Role.objects.get(code='BUSINESS_OWNER'))
    start = date(2025, 11, 1)
    staff = Employee.objects.bulk_create([
        Employee(business=business, employee_code=f'B{i}', first_name=f'Worker{i}',
                 salary_type='HOURLY', joining_date=start) for i in range(100)
    ])
    EmployeeSalaryStructure.objects.bulk_create([
        EmployeeSalaryStructure(employee=e, business=business, effective_from=start, base_salary=100)
        for e in staff
    ])
    AttendanceRecord.objects.bulk_create([
        AttendanceRecord(employee=e, business=business, date=start + timedelta(days=d),
                         source='MANUAL', working_hours=9) for e in staff for d in range(30)
    ])
    run = PayrollRun.objects.create(business=business, name='Benchmark', period_start=start,
                                    period_end=start + timedelta(days=29))
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION='Bearer ' + str(AccessToken.for_user(user)),
                       HTTP_X_BUSINESS_ID=str(business.pk))

    def measure(name, path, post=False):
        samples, counts = [], []
        def count(execute, sql, params, many, context):
            counts[-1] += 1
            return execute(sql, params, many, context)
        for _ in range(21):
            counts.append(0)
            with transaction.atomic():
                with connection.execute_wrapper(count):
                    begin = perf_counter()
                    response = (client.post if post else client.get)('/api/v1/' + path)
                    samples.append(1000 * (perf_counter() - begin))
                if response.status_code != 200:
                    raise RuntimeError(f'{name} returned {response.status_code}')
                if post and str(response.data['data']['total_net']) != '2442000.00':
                    raise RuntimeError('Unexpected net payroll')
                transaction.set_rollback(True)
        warm = sorted(samples[1:])
        print(f'{name}: queries={max(counts[1:])} p50={statistics.median(warm):.2f}ms '
              f'p95={warm[ceil(.95 * len(warm))-1]:.2f}ms', flush=True)

    for name, path in [
        ('Employees', 'employees/'), ('Attendance', 'attendance/'),
        ('Dashboard', 'reports/punches/'), ('Reports', 'reports/overview/?month=2025-11'),
        ('Ledger', 'expenses/ledger/?month=2025-11'), ('Statements', 'payroll/payslips/provisional/'),
    ]:
        measure(name, path)
    measure('Calculate', f'payroll/runs/{run.pk}/calculate/', post=True)
    print('Attendance plan:', AttendanceRecord.objects.filter(
        business=business, date=start).order_by().explain())
    print('Run plan:', PayrollRun.objects.filter(
        business=business, period_start__range=(start, run.period_end)).order_by().explain())
    # Restore a separate snapshot and verify both integrity and the synthetic relationships.
    snapshot, restored = sqlite3.connect(':memory:'), sqlite3.connect(':memory:')
    try:
        connection.connection.backup(snapshot)
        snapshot.backup(restored)
        if (restored.execute('PRAGMA integrity_check').fetchall() != [('ok',)]
                or restored.execute('PRAGMA foreign_key_check').fetchall()
                or restored.execute('SELECT COUNT(*) FROM attendance_records a JOIN employees e '
                                    'ON e.id=a.employee_id AND a.business_id=e.business_id').fetchone() != (3000,)):
            raise RuntimeError('Restore verification failed')
        print('Local restore passed: 3000 attendance records, integrity and foreign keys verified.')
    finally:
        snapshot.close()
        restored.close()


if __name__ == '__main__':
    benchmark()
