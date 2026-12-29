import pytest
from decimal import Decimal
from django.utils import timezone
from apps.accounts.models import User
from apps.businesses.models import Business, BusinessMembership
from apps.branches.models import Branch
from apps.employees.models import Employee
from datetime import datetime, timedelta, timezone as dt_timezone
from apps.accounts.models import Permission, Role, User, UserRole
from apps.attendance.models import AttendancePunch, AttendanceRecord
from apps.attendance.services import AttendanceService
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun
from apps.payroll.services import PayrollService
from apps.payroll.statements import monthly_statements
from rest_framework.test import APIClient


@pytest.mark.django_db
class TestAttendanceAndGeofencing:
    def setup_method(self):
        self.user = User.objects.create_user(
            email='tech_emp@apexglobal.com',
            password='TestPassword123!',
            first_name='Tech',
            last_name='Emp'
        )
        self.biz = Business.objects.create(name='Apex Test', slug='apex-test')
        BusinessMembership.objects.create(user=self.user, business=self.biz)

        # Branch with Geofence around Delhi/NCR
        self.branch = Branch.objects.create(
            business=self.biz,
            name='Delhi Office',
            code='DEL-01',
            latitude=Decimal('28.6139000'),
            longitude=Decimal('77.2090000'),
            geofence_radius=200
        )

        self.employee = Employee.objects.create(
            business=self.biz,
            user=self.user,
            employee_code='WP-9901',
            first_name='Tech',
            last_name='Emp',
            branch=self.branch,
            joining_date='2025-01-01'
        )

    def test_geofence_inside_radius_is_valid(self):
        """Clock-in within ~50 meters should be valid."""
        # 28.6142, 77.2092 is roughly 40m away
        is_valid, msg = AttendanceService.validate_geofence(
            latitude=Decimal('28.6142000'),
            longitude=Decimal('77.2092000'),
            branch=self.branch
        )
        assert is_valid is True

    def test_geofence_outside_radius_is_invalid(self):
        """Clock-in several kilometers away must be marked invalid."""
        # Connaught Place to Gurgaon is > 20 km
        is_valid, msg = AttendanceService.validate_geofence(
            latitude=Decimal('28.4595000'),
            longitude=Decimal('77.0266000'),
            branch=self.branch
        )
        assert is_valid is False

    def test_check_in_and_check_out_flow(self):
        """Verify check-in creates record, and check-out calculates net working hours."""
        t1 = timezone.now()
        record = AttendanceService.check_in(
            employee=self.employee,
            timestamp=t1,
            latitude=Decimal('28.6139000'),
            longitude=Decimal('77.2090000')
        )
        assert record.check_in is not None
        assert record.status == AttendanceRecord.Status.PRESENT

        t2 = t1 + timezone.timedelta(hours=8, minutes=30)
        updated_record = AttendanceService.check_out(
            employee=self.employee,
            timestamp=t2,
            latitude=Decimal('28.6139000'),
            longitude=Decimal('77.2090000')
        )
        assert updated_record.check_out == t2
        assert updated_record.working_hours == Decimal('8.50')

    def test_multiple_sessions_break_open_session_and_repeats_stay_consistent(self):
        """Two completed sessions, a break, an open session and repeated punches agree everywhere."""
        day = datetime(2025, 4, 30, 3, 30, tzinfo=dt_timezone.utc)  # 09:00 IST
        work_date = day.date()
        self.biz.timezone = 'Asia/Kolkata'
        self.biz.save(update_fields=['timezone', 'updated_at'])
        self.employee.salary_type = 'HOURLY'
        self.employee.save(update_fields=['salary_type', 'updated_at'])
        EmployeeSalaryStructure.objects.create(
            business=self.biz, employee=self.employee, base_salary=Decimal('100.00'),
            effective_from=work_date, is_current=True,
        )

        # Session 1: 09:00-11:00 (2h), break 11:00-11:30 (0.5h excluded), 11:30-13:00 (1.5h) => 3.50h
        AttendanceService.check_in(self.employee, timestamp=day)
        AttendanceService.check_in(self.employee, timestamp=day + timedelta(minutes=5))  # repeated CHECK_IN
        AttendanceService.start_break(self.employee, timestamp=day + timedelta(hours=2))
        AttendanceService.start_break(self.employee, timestamp=day + timedelta(hours=2, minutes=5))  # repeated BREAK_START
        AttendanceService.end_break(self.employee, timestamp=day + timedelta(hours=2, minutes=30))
        AttendanceService.end_break(self.employee, timestamp=day + timedelta(hours=2, minutes=35))  # repeated BREAK_END
        record = AttendanceService.check_out(self.employee, timestamp=day + timedelta(hours=4))
        assert record.working_hours == Decimal('3.50')

        # Repeated CHECK_OUT and retried earlier CHECK_IN are ignored.
        AttendanceService.check_out(self.employee, timestamp=day + timedelta(hours=4, minutes=10))
        AttendanceService.check_in(self.employee, timestamp=day + timedelta(hours=1))
        record.refresh_from_db()
        assert record.working_hours == Decimal('3.50')
        assert record.punches.count() == 4

        # Session 2: 14:00-18:00 (4.00h) => cumulative 7.50h
        AttendanceService.check_in(self.employee, timestamp=day + timedelta(hours=5))
        record = AttendanceService.check_out(self.employee, timestamp=day + timedelta(hours=9))
        assert record.working_hours == Decimal('7.50')
        assert record.punches.count() == 6

        # Session 3 (open): 19:00 with duplicate 19:05 => completed total remains 7.50h
        AttendanceService.check_in(self.employee, timestamp=day + timedelta(hours=10))
        AttendanceService.check_in(self.employee, timestamp=day + timedelta(hours=10, minutes=5))
        record.refresh_from_db()
        assert record.working_hours == Decimal('7.50')
        assert record.punches.count() == 7

        # Verify history, personal overview report, payroll run, and provisional statements all report 7.50h.
        grants = ['attendance.view', 'attendance.mark_own', 'payroll.view_own']
        for code in grants:
            Permission.objects.get_or_create(code=code, defaults={'module': code.split('.')[0], 'name': code})
        membership = BusinessMembership.objects.get(user=self.user, business=self.biz)
        membership.granted_permissions = grants
        membership.save(update_fields=['granted_permissions'])
        role, _ = Role.objects.get_or_create(code='EMPLOYEE', is_system=True, defaults={'name': 'EMPLOYEE'})
        UserRole.objects.create(user=self.user, business=self.biz, role=role)

        self.user.active_business = self.biz
        self.user.save(update_fields=['active_business'])
        client = APIClient()
        client.force_authenticate(self.user)
        history = client.get('/api/v1/attendance/history/', {'own': 'true'}).json()
        assert history['results'][0]['working_hours'] == 7.5

        from unittest.mock import patch
        with patch('django.utils.timezone.now', return_value=day + timedelta(hours=11)):
            personal = client.get('/api/v1/reports/me/').json()['data']
        assert Decimal(str(personal['attendance']['current']['hours'])) == Decimal('7.50')

        policy = PayrollService.get_company_policy(self.biz)
        wages = PayrollService.hourly_earnings([record], Decimal('100.00'), policy)
        assert wages['hours'] == Decimal('7.50')
        assert wages['gross'] == Decimal('750.00')

        run = PayrollRun.objects.create(business=self.biz, name='April', period_start=work_date, period_end=work_date)
        PayrollService.calculate_payroll_run(run)
        assert run.items.get().gross_salary == Decimal('750.00')

        statements = monthly_statements(AttendanceRecord.objects.filter(pk=record.pk), self.biz, [(self.employee.pk, work_date.replace(day=1))])
        assert statements[0]['hours'] == Decimal('7.50')
        assert statements[0]['gross'] == Decimal('750.00')

    def test_calculate_punch_hours_edge_cases(self):
        """Pure interval calculator handles duplicate punches, unclosed break, and same-timestamp handoff."""
        base = datetime(2025, 4, 30, 4, 0, tzinfo=dt_timezone.utc)
        def p(kind, minutes):
            return AttendancePunch(punch_type=kind, timestamp=base + timedelta(minutes=minutes), created_at=base + timedelta(minutes=minutes))

        # Back-to-back sessions with exact same boundary timestamp + duplicate checkout + trailing open session
        assert AttendanceService.calculate_punch_hours([
            p('CHECK_IN', 0), p('CHECK_OUT', 120), p('CHECK_OUT', 120),
            p('CHECK_IN', 120), p('CHECK_OUT', 240), p('CHECK_OUT', 250), p('CHECK_IN', 300),
        ]) == Decimal('4.00')

        # Unclosed break before checkout excludes the break interval
        assert AttendanceService.calculate_punch_hours([
            p('CHECK_IN', 0), p('BREAK_START', 90), p('CHECK_OUT', 180),
        ]) == Decimal('1.50')

        # Break without session and checkout without checkin yield 0
        assert AttendanceService.calculate_punch_hours([
            p('BREAK_START', 0), p('BREAK_END', 30), p('CHECK_OUT', 60),
        ]) == Decimal('0.00')

