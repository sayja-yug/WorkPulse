import math
from decimal import Decimal
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from .models import AttendanceRecord, AttendancePunch
from .scope import business_zone


class AttendanceService:
    FULL_DAY_LEAVE = (AttendanceRecord.Status.PAID_LEAVE, AttendanceRecord.Status.UNPAID_LEAVE)

    @classmethod
    def can_punch(cls, employee, today, record):
        if employee.deactivated_on and employee.deactivated_on <= today:
            return False
        return not record or not (record.is_locked or record.check_out or record.status in cls.FULL_DAY_LEAVE)

    @classmethod
    def ensure_punchable(cls, record):
        cls.ensure_editable(record)
        if record.status in cls.FULL_DAY_LEAVE:
            raise ValidationError({'date': ['Review full-day leave before recording a punch.']})

    @staticmethod
    def ensure_editable(record):
        if record.is_locked:
            raise ValidationError({'date': ['Attendance is locked for this day.']})

    @classmethod
    @transaction.atomic
    def mark_manual(cls, employee, user, day, status, notes=None):
        if employee.deactivated_on and day >= employee.deactivated_on:
            raise ValidationError({'date': ['This employee has been deactivated.']})
        record, _ = AttendanceRecord.objects.select_for_update().get_or_create(
            employee=employee, business=employee.business, date=day,
        )
        cls.ensure_editable(record)
        record.status = status
        record.source = AttendanceRecord.Source.MANUAL
        record.marked_by = user
        if notes is not None:
            record.notes = notes
        record.save(update_fields=['status', 'source', 'marked_by', 'notes', 'updated_at'])
        return record

    @staticmethod
    def haversine_distance(lat1, lon1, lat2, lon2):
        """Calculates distance between two GPS points in meters."""
        R = 6371000  # Earth radius in meters
        phi1 = math.radians(float(lat1))
        phi2 = math.radians(float(lat2))
        delta_phi = math.radians(float(lat2) - float(lat1))
        delta_lambda = math.radians(float(lon2) - float(lon1))

        a = math.sin(delta_phi / 2.0) ** 2 + \
            math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
        c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        return R * c

    @classmethod
    def validate_geofence(cls, latitude, longitude, branch):
        """Verifies if given coordinates fall within branch radius."""
        if not branch or branch.latitude is None or branch.longitude is None:
            return True, "No geofence configured for branch"
        if latitude is None or longitude is None:
            return False, "Missing coordinates for geofence verification"

        dist = cls.haversine_distance(latitude, longitude, branch.latitude, branch.longitude)
        allowed = branch.geofence_radius or 200
        is_valid = dist <= allowed
        msg = f"Distance: {dist:.1f}m (Allowed: {allowed}m)"
        return is_valid, msg

    @classmethod
    @transaction.atomic
    def check_in(cls, employee, timestamp=None, latitude=None, longitude=None, accuracy=None, selfie=None, ip_address=None, device_info=None):
        ts = timestamp or timezone.now()
        business = employee.business
        today = timezone.localdate(ts, business_zone(business))
        if employee.deactivated_on and employee.deactivated_on <= today:
            raise ValidationError('This employee has been deactivated.')

        has_coordinates = latitude is not None and longitude is not None
        source = AttendanceRecord.Source.GPS if has_coordinates else AttendanceRecord.Source.SELF
        is_valid = True
        notes = ''
        if employee.branch and has_coordinates:
            is_valid, notes = cls.validate_geofence(latitude, longitude, employee.branch)

        # Retrieve or create today's record
        record, created = AttendanceRecord.objects.select_for_update().get_or_create(
            employee=employee,
            date=today,
            defaults={
                'business': business,
                'status': AttendanceRecord.Status.PRESENT,
                'check_in': ts,
                'source': source,
            }
        )
        if not created:
            cls.ensure_punchable(record)
            if record.check_in and not record.check_out:
                # Already punched in; prevent duplicate PI punches
                return record
            record.check_in = ts
            record.check_out = None
            record.status = AttendanceRecord.Status.PRESENT
            record.source = source
            record.save(update_fields=['check_in', 'check_out', 'status', 'source', 'updated_at'])

        # Create check-in punch
        AttendancePunch.objects.create(
            attendance=record,
            punch_type=AttendancePunch.PunchType.CHECK_IN,
            timestamp=ts,
            latitude=latitude,
            longitude=longitude,
            accuracy=accuracy,
            selfie=selfie,
            device_info=device_info or {},
            ip_address=ip_address,
            is_valid=is_valid,
            validation_notes=notes
        )

        return record

    @classmethod
    @transaction.atomic
    def check_out(cls, employee, timestamp=None, latitude=None, longitude=None, accuracy=None, selfie=None, ip_address=None, device_info=None):
        ts = timestamp or timezone.now()
        business = employee.business
        today = timezone.localdate(ts, business_zone(business))
        if employee.deactivated_on and employee.deactivated_on <= today:
            raise ValidationError('This employee has been deactivated.')

        # Find today's attendance record
        record = AttendanceRecord.objects.select_for_update().filter(employee=employee, date=today).first()
        if not record:
            # Check overnight shift (yesterday's record without checkout)
            yesterday = today - timezone.timedelta(days=1)
            record = AttendanceRecord.objects.select_for_update().filter(employee=employee, date=yesterday, check_in__isnull=False, check_out__isnull=True).first()

        if not record:
            record = AttendanceRecord.objects.create(
                employee=employee,
                business=business,
                date=today,
                status=AttendanceRecord.Status.PRESENT,
                check_out=ts,
                working_hours=Decimal('0.00'),
                source=AttendanceRecord.Source.SELF
            )

        cls.ensure_punchable(record)
        record.check_out = ts

        # Compute working hours
        if record.check_in:
            diff_seconds = (ts - record.check_in).total_seconds()
            hours = Decimal(diff_seconds / 3600.0).quantize(Decimal('0.01'))
            record.working_hours = hours
        record.save(update_fields=['check_out', 'working_hours', 'updated_at'])

        # Create punch
        is_valid = True
        notes = ''
        if employee.branch and latitude is not None and longitude is not None:
            is_valid, notes = cls.validate_geofence(latitude, longitude, employee.branch)

        AttendancePunch.objects.create(
            attendance=record,
            punch_type=AttendancePunch.PunchType.CHECK_OUT,
            timestamp=ts,
            latitude=latitude,
            longitude=longitude,
            accuracy=accuracy,
            selfie=selfie,
            device_info=device_info or {},
            ip_address=ip_address,
            is_valid=is_valid,
            validation_notes=notes
        )

        return record

    @staticmethod
    def get_daily_summary(business, date_val, *, records=None):
        if records is None:
            records = AttendanceRecord.objects.all()
        statuses = AttendanceRecord.Status
        counts = records.filter(business=business, date=date_val).aggregate(
            present=Count('pk', filter=Q(status=statuses.PRESENT)),
            absent=Count('pk', filter=Q(status=statuses.ABSENT)),
            half_day=Count('pk', filter=Q(status=statuses.HALF_DAY)),
            leave=Count('pk', filter=Q(status__in=[statuses.PAID_LEAVE, statuses.UNPAID_LEAVE])),
            total_marked=Count('pk'),
        )
        return {'date': str(date_val), **counts}
