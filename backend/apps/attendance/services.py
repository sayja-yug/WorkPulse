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
    PUNCH_TIE_ORDER = {
        AttendancePunch.PunchType.CHECK_OUT: 0,
        AttendancePunch.PunchType.BREAK_END: 1,
        AttendancePunch.PunchType.BREAK_START: 2,
        AttendancePunch.PunchType.CHECK_IN: 3,
    }

    @classmethod
    def calculate_punch_hours(cls, punches):
        """Aggregate completed work intervals excluding breaks and repeated punches.

        Open sessions and unclosed breaks contribute no speculative time.
        """
        ordered = sorted(
            punches,
            key=lambda p: (
                p.timestamp,
                cls.PUNCH_TIE_ORDER.get(p.punch_type, 99),
                str(getattr(p, 'pk', '')),
            ),
        )
        in_session = False
        on_break = False
        active_start = None
        total_us = 0

        def add_segment(end_ts):
            nonlocal total_us
            if active_start is not None and end_ts > active_start:
                delta = end_ts - active_start
                total_us += (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds

        for punch in ordered:
            kind = punch.punch_type
            ts = punch.timestamp
            if kind == AttendancePunch.PunchType.CHECK_IN:
                if not in_session:
                    in_session = True
                    on_break = False
                    active_start = ts
            elif kind == AttendancePunch.PunchType.BREAK_START:
                if in_session and not on_break:
                    add_segment(ts)
                    on_break = True
                    active_start = None
            elif kind == AttendancePunch.PunchType.BREAK_END:
                if in_session and on_break:
                    on_break = False
                    active_start = ts
            elif kind == AttendancePunch.PunchType.CHECK_OUT:
                if in_session:
                    if not on_break:
                        add_segment(ts)
                    in_session = False
                    on_break = False
                    active_start = None

        if total_us <= 0:
            return Decimal('0.00')
        return (Decimal(total_us) / Decimal('3600000000')).quantize(Decimal('0.01'))

    @staticmethod
    def span_hours(start, end):
        if start and end and end > start:
            delta = end - start
            total_us = (delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds
            return (Decimal(total_us) / Decimal('3600000000')).quantize(Decimal('0.01'))
        return Decimal('0.00')

    @classmethod
    def record_hours(cls, record):
        """Canonical completed work hours for history, payroll and reports."""
        if not record or record.status not in ('PRESENT', 'HALF_DAY', 'ON_DUTY'):
            return Decimal('0.00')
        if record.working_hours and record.working_hours > 0:
            return record.working_hours
        events = getattr(record, 'events', None)
        if events:
            return cls.calculate_punch_hours(events)
        return cls.span_hours(record.check_in, record.check_out)

    @classmethod
    def _create_punch(cls, record, employee, punch_type, ts, latitude=None, longitude=None,
                      accuracy=None, selfie=None, ip_address=None, device_info=None,
                      is_valid=True, validation_notes=''):
        return AttendancePunch.objects.create(
            attendance=record,
            punch_type=punch_type,
            timestamp=ts,
            latitude=latitude,
            longitude=longitude,
            accuracy=accuracy,
            selfie=selfie,
            device_info=device_info or {},
            ip_address=ip_address,
            is_valid=is_valid,
            validation_notes=validation_notes,
        )

    @classmethod
    def _recalculate_record_hours(cls, record, fallback_start=None, fallback_end=None):
        punches = list(record.punches.only('punch_type', 'timestamp', 'id').order_by('timestamp', 'pk'))
        has_check_in = any(p.punch_type == AttendancePunch.PunchType.CHECK_IN for p in punches)
        if has_check_in:
            return cls.calculate_punch_hours(punches)
        return cls.span_hours(fallback_start, fallback_end)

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

    @classmethod
    def ensure_period_range_open(cls, business_id, employee_id, start_date, end_date, *, field='date',
                                 message='Approved payroll covers this attendance date.'):
        """Lock overlapping payroll runs and block changes to finalized employee periods."""
        from apps.payroll.models import PayrollRun

        runs = PayrollRun.objects.select_for_update().filter(
            business_id=business_id,
            period_start__lte=end_date,
            period_end__gte=start_date,
        ).order_by('pk')
        finalized = [run.pk for run in runs.only('status') if run.status in ('APPROVED', 'LOCKED')]
        if finalized and PayrollRun.objects.filter(
            pk__in=finalized, items__employee_id=employee_id,
        ).exists():
            raise ValidationError({field: [message]})

    @classmethod
    def ensure_period_open(cls, business_id, employee_id, day, *, field='date',
                           message='Approved payroll covers this attendance date.'):
        cls.ensure_period_range_open(business_id, employee_id, day, day, field=field, message=message)

    @staticmethod
    def require_recalculation(business_id, employee_id, start_date, end_date=None):
        """Move any reviewed (not yet finalized) payroll run back to DRAFT after a material change."""
        from apps.payroll.models import PayrollRun

        end_date = end_date or start_date
        PayrollRun.objects.filter(
            business_id=business_id,
            status=PayrollRun.Status.REVIEW,
            period_start__lte=end_date,
            period_end__gte=start_date,
            items__employee_id=employee_id,
        ).update(status=PayrollRun.Status.DRAFT, updated_at=timezone.now())

    @classmethod
    def ensure_editable(cls, record):
        if record.is_locked:
            raise ValidationError({'date': ['Attendance is locked for this day.']})
        cls.ensure_period_open(record.business_id, record.employee_id, record.date)

    @classmethod
    @transaction.atomic
    def mark_manual(cls, employee, user, day, status, notes=None):
        if employee.deactivated_on and day >= employee.deactivated_on:
            raise ValidationError({'date': ['This employee has been deactivated.']})
        cls.ensure_period_open(employee.business_id, employee.pk, day)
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
        cls.require_recalculation(employee.business_id, employee.pk, day)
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
        cls.ensure_period_open(business.pk, employee.pk, today)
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
                # Already punched in; prevent duplicate CHECK_IN punches.
                return record
            if record.check_out and ts <= record.check_out:
                # Repeated or out-of-order CHECK_IN for an already closed session.
                return record
            record.check_in = ts
            record.check_out = None
            record.status = AttendanceRecord.Status.PRESENT
            record.source = source
            record.save(update_fields=['check_in', 'check_out', 'status', 'source', 'updated_at'])

        # Create check-in punch
        cls._create_punch(
            record, employee, AttendancePunch.PunchType.CHECK_IN, ts,
            latitude=latitude, longitude=longitude, accuracy=accuracy,
            selfie=selfie, ip_address=ip_address, device_info=device_info,
            is_valid=is_valid, validation_notes=notes,
        )
        cls.require_recalculation(business.pk, employee.pk, record.date)
        return record

    @classmethod
    @transaction.atomic
    def start_break(cls, employee, timestamp=None, latitude=None, longitude=None, accuracy=None, selfie=None, ip_address=None, device_info=None):
        ts = timestamp or timezone.now()
        business = employee.business
        today = timezone.localdate(ts, business_zone(business))
        if employee.deactivated_on and employee.deactivated_on <= today:
            raise ValidationError('This employee has been deactivated.')

        record = AttendanceRecord.objects.select_for_update().filter(employee=employee, date=today).first()
        if not record:
            yesterday = today - timezone.timedelta(days=1)
            record = AttendanceRecord.objects.select_for_update().filter(
                employee=employee, date=yesterday, check_in__isnull=False, check_out__isnull=True,
            ).first()
        if not record or not record.check_in or record.check_out:
            raise ValidationError({'punch': ['Check in before starting a break.']})
        cls.ensure_punchable(record)

        last_punch = record.punches.order_by('-timestamp', '-created_at', '-pk').first()
        if last_punch and last_punch.punch_type == AttendancePunch.PunchType.BREAK_START:
            return record
        if ts < record.check_in:
            raise ValidationError({'timestamp': ['Break start cannot be earlier than check-in.']})

        is_valid = True
        notes = ''
        if employee.branch and latitude is not None and longitude is not None:
            is_valid, notes = cls.validate_geofence(latitude, longitude, employee.branch)

        cls._create_punch(
            record, employee, AttendancePunch.PunchType.BREAK_START, ts,
            latitude=latitude, longitude=longitude, accuracy=accuracy,
            selfie=selfie, ip_address=ip_address, device_info=device_info,
            is_valid=is_valid, validation_notes=notes,
        )
        record.working_hours = cls._recalculate_record_hours(record)
        record.save(update_fields=['working_hours', 'updated_at'])
        cls.require_recalculation(business.pk, employee.pk, record.date)
        return record

    @classmethod
    @transaction.atomic
    def end_break(cls, employee, timestamp=None, latitude=None, longitude=None, accuracy=None, selfie=None, ip_address=None, device_info=None):
        ts = timestamp or timezone.now()
        business = employee.business
        today = timezone.localdate(ts, business_zone(business))
        if employee.deactivated_on and employee.deactivated_on <= today:
            raise ValidationError('This employee has been deactivated.')

        record = AttendanceRecord.objects.select_for_update().filter(employee=employee, date=today).first()
        if not record:
            yesterday = today - timezone.timedelta(days=1)
            record = AttendanceRecord.objects.select_for_update().filter(
                employee=employee, date=yesterday, check_in__isnull=False, check_out__isnull=True,
            ).first()
        if not record or not record.check_in or record.check_out:
            raise ValidationError({'punch': ['No active break to end.']})
        cls.ensure_punchable(record)

        last_punch = record.punches.order_by('-timestamp', '-created_at', '-pk').first()
        if not last_punch or last_punch.punch_type != AttendancePunch.PunchType.BREAK_START:
            return record
        if ts < last_punch.timestamp:
            raise ValidationError({'timestamp': ['Break end cannot be earlier than break start.']})

        is_valid = True
        notes = ''
        if employee.branch and latitude is not None and longitude is not None:
            is_valid, notes = cls.validate_geofence(latitude, longitude, employee.branch)

        cls._create_punch(
            record, employee, AttendancePunch.PunchType.BREAK_END, ts,
            latitude=latitude, longitude=longitude, accuracy=accuracy,
            selfie=selfie, ip_address=ip_address, device_info=device_info,
            is_valid=is_valid, validation_notes=notes,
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
            cls.ensure_period_open(business.pk, employee.pk, today)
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
        if record.check_out is not None:
            # Already checked out; ignore repeated CHECK_OUT punches.
            return record
        if record.check_in and ts < record.check_in:
            raise ValidationError({'timestamp': ['Check-out cannot be earlier than check-in.']})

        record.check_out = ts

        # Create punch first so interval aggregation includes it.
        is_valid = True
        notes = ''
        if employee.branch and latitude is not None and longitude is not None:
            is_valid, notes = cls.validate_geofence(latitude, longitude, employee.branch)

        cls._create_punch(
            record, employee, AttendancePunch.PunchType.CHECK_OUT, ts,
            latitude=latitude, longitude=longitude, accuracy=accuracy,
            selfie=selfie, ip_address=ip_address, device_info=device_info,
            is_valid=is_valid, validation_notes=notes,
        )

        # Aggregate all completed intervals across the day excluding breaks.
        if record.check_in:
            record.working_hours = cls._recalculate_record_hours(record, record.check_in, ts)
        record.save(update_fields=['check_out', 'working_hours', 'updated_at'])
        cls.require_recalculation(business.pk, employee.pk, record.date)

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
