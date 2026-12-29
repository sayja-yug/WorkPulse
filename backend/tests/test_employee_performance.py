from datetime import date
from types import SimpleNamespace

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import User
from apps.attendance.models import AttendanceRecord
from apps.businesses.models import Business
from apps.employees.models import Employee
from apps.employees.serializers import EmployeeListSerializer
from apps.employees.views import EmployeeViewSet
from apps.employees.services import business_today
from apps.payroll.models import EmployeeSalaryStructure


@pytest.mark.django_db
def test_employee_list_query_budget():
    business = Business.objects.create(name='Example', slug='example')
    view = EmployeeViewSet()
    view.action = 'list'
    view.request = SimpleNamespace(business=business, user=SimpleNamespace(is_superuser=True), query_params={})
    today = business_today(business)
    for i in range(20):
        user = User.objects.create(email=f'e{i}@example.com')
        emp = Employee.objects.create(business=business, user=user, employee_code=f'E{i}',
                                      first_name='Example', joining_date=date(2025, 1, 1))
        AttendanceRecord.objects.create(business=business, employee=emp, date=today, check_in=timezone.now())
        EmployeeSalaryStructure.objects.create(business=business, employee=emp, base_salary=100+i,
                                               effective_from=today, is_current=True)
    for size in (1, 20):
        with CaptureQueriesContext(connection) as queries:
            rows = EmployeeListSerializer(view.get_queryset()[:size], many=True).data
        assert len(queries) <= 3
        assert len(rows) == size
        for row in rows:
            assert row['is_punched_in'] and row['last_punch_date'] == str(today)
            assert row['base_salary'] == 100 + int(row['employee_code'][1:])
