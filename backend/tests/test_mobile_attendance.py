"""Exercise conditional punches without creating database rows."""
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.test import SimpleTestCase
from django.urls import resolve
from django.utils import timezone

from apps.attendance.services import AttendanceService
from apps.attendance.views import AttendanceChanged, check_snapshot


class MobileAttendanceTests(SimpleTestCase):
    def setUp(self):
        self.staff = SimpleNamespace(pk=uuid4(), business=SimpleNamespace(timezone='UTC'))
        self.now = timezone.now()
        self.request = SimpleNamespace(headers={
            'X-Attendance-Day': self.now.date().isoformat(),
            'X-Attendance-Version': 'empty',
        })
        self.record = SimpleNamespace(updated_at=self.now, check_in=self.now,
                                      check_out=None, is_locked=False)

    def test_register_route(self):
        self.assertEqual(resolve('/api/v1/attendance/register/').func.actions['get'], 'register')

    def test_geofence_inside_and_outside(self):
        branch = SimpleNamespace(latitude=0, longitude=0, geofence_radius=200)
        self.assertTrue(AttendanceService.validate_geofence(0, 0.001, branch)[0])
        self.assertFalse(AttendanceService.validate_geofence(0, 0.01, branch)[0])

    @patch('apps.attendance.views.Employee.objects.select_for_update')
    @patch('apps.attendance.views.AttendanceRecord.objects.select_for_update')
    def test_duplicate_and_locked_punch(self, records, lock):
        records.return_value.filter.return_value.filter.return_value.first.return_value = self.record
        with self.assertRaises(AttendanceChanged):
            check_snapshot(self.request, self.staff, 'IN')
        self.request.headers['X-Attendance-Version'] = self.now.isoformat()
        check_snapshot(self.request, self.staff, 'OUT')
        self.record.is_locked = True
        with self.assertRaises(AttendanceChanged):
            check_snapshot(self.request, self.staff, 'OUT')

    @patch('apps.attendance.views.Employee.objects.select_for_update')
    @patch('apps.attendance.views.AttendanceRecord.objects.select_for_update')
    def test_overnight_and_no_open_shift(self, records, lock):
        records.return_value.filter.return_value.filter.return_value.first.side_effect = [None, self.record, None, None]
        self.request.headers['X-Attendance-Version'] = self.now.isoformat()
        check_snapshot(self.request, self.staff, 'OUT')
        self.request.headers['X-Attendance-Version'] = 'empty'
        with self.assertRaises(AttendanceChanged):
            check_snapshot(self.request, self.staff, 'OUT')
