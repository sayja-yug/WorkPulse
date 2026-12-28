import logging
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest
from django.db import connection
from django.test import RequestFactory
from rest_framework.test import APIClient

from apps.attendance.models import AttendanceRecord
from apps.businesses.models import Business
from apps.employees.models import Employee
from apps.payroll.models import EmployeeSalaryStructure, PayrollItemComponent, PayrollRun
from apps.payroll.services import PayrollService
from common.performance import ApiTimingMiddleware, QueryMetrics


def test_development_blocks_remote_host_before_connection():
    env = dict(os.environ, USE_SQLITE='False', DATABASE_URL='postgresql://example.invalid/demo',
               DJANGO_SETTINGS_MODULE='config.settings.development')
    result = subprocess.run([sys.executable, '-c', 'from django.conf import settings; print(settings.DATABASES.keys())'],
                            env=env, cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
    assert result.returncode != 0 and 'Development refuses remote databases' in result.stderr


@pytest.mark.django_db
def test_request_timings_are_private_and_optional(settings):
    settings.API_TIMINGS = True
    settings.SLOW_QUERY_MS = 0
    settings.DEBUG = False
    client = APIClient()
    with patch('common.performance.logger.log') as log:
        response = client.get('/api/v1/health/?private=do-not-log')
    assert response.status_code == 200 and len(response['X-Request-ID']) == 32
    assert 'Server-Timing' not in response and 'X-Query-Count' not in response
    args = log.call_args.args
    assert args[0] == logging.WARNING
    message = args[1] % args[2:]
    assert 'slow_queries=1' in message and 'route=health-check-v1' in message
    assert 'slow_origin=common.views._check_database:' in message
    assert 'do-not-log' not in message and 'SELECT' not in message
    settings.DEBUG = True
    next_response = client.get('/api/v1/health/')
    assert next_response['X-Query-Count'] == '1'
    assert 'db;dur=' in next_response['Server-Timing']
    assert next_response['X-Request-ID'] != response['X-Request-ID']
    settings.API_TIMINGS = False
    assert 'X-Request-ID' not in client.get('/api/v1/health/')


def test_failed_queries_and_requests_release_timer(settings):
    settings.API_TIMINGS = True
    def fail(*args):
        raise ValueError('private')
    counts = QueryMetrics()
    with pytest.raises(ValueError):
        counts(fail, None, None, None, None)
    assert counts.count == 1
    wrappers = list(connection.execute_wrappers)
    with pytest.raises(ValueError):
        ApiTimingMiddleware(fail)(RequestFactory().get('/api/v1/failed/'))
    assert wrappers == connection.execute_wrappers


@pytest.mark.django_db
def test_calculation_crosses_batch_boundary_and_rolls_back(django_assert_max_num_queries):
    biz = Business.objects.create(name='Batch test')
    start = date(2025, 11, 1)
    staff = Employee.objects.bulk_create([
        Employee(business=biz, employee_code=f'W{i}', salary_type='HOURLY', joining_date=start)
        for i in range(201)
    ])
    EmployeeSalaryStructure.objects.bulk_create([
        EmployeeSalaryStructure(business=biz, employee=e, effective_from=start, base_salary=100 + i)
        for i, e in enumerate(staff)
    ])
    AttendanceRecord.objects.bulk_create([
        AttendanceRecord(business=biz, employee=e, date=start, working_hours=9) for e in staff
    ])
    run = PayrollRun.objects.create(business=biz, name='Batch run', period_start=start, period_end=start)
    with django_assert_max_num_queries(30):
        PayrollService.calculate_payroll_run(run)
    assert run.items.count() == 201
    assert run.total_gross == 201 * 200 * 9.5
    assert run.total_net == 201 * 200 * 814 // 100
    item = run.items.get(employee=staff[-1])
    assert sorted(item.components.values_list('amount', flat=True)) == [120, 288, 450, 2400]
    with patch.object(PayrollItemComponent.objects, 'bulk_create', side_effect=RuntimeError('test failure')):
        with pytest.raises(RuntimeError):
            PayrollService.calculate_payroll_run(run)
    assert run.items.count() == 201 and item.components.count() == 4
