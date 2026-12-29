"""Attendance regularization. Only a successful review changes recorded hours."""
from datetime import timedelta, timezone as tz
from decimal import Decimal

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

from apps.payroll.models import PayrollRun
from apps.payroll.services import PayrollService
from .models import AttendanceCorrection, AttendanceRecord
from .scope import business_zone
from .services import AttendanceService


class CorrectionConflict(APIException):
    status_code = 409
    default_detail = 'This correction has already been reviewed. Refresh the list.'


WORK_STATUSES = ('PRESENT', 'HALF_DAY', 'ON_DUTY')


def can_review(correction, user):
    return (correction.status == AttendanceCorrection.Status.PENDING
            and user.pk not in (correction.requested_by_id, correction.attendance.employee.user_id))


def check_editable(row):
    AttendanceService.ensure_editable(row)
    if row.status in AttendanceService.FULL_DAY_LEAVE:
        raise ValidationError({'attendance': 'Review full-day leave through Leave Management.'})
    # Payroll calculation and approval lock the run first. Wait for any in-flight
    # calculation before checking whether the employee belongs to a finalized run.
    runs = PayrollRun.objects.select_for_update().filter(
        business_id=row.business_id, period_start__lte=row.date, period_end__gte=row.date,
    ).order_by('pk')
    finalized = [run.pk for run in runs.only('status') if run.status in ('APPROVED', 'LOCKED')]
    if finalized and row.employee.payroll_items.filter(payroll_run_id__in=finalized).exists():
        raise ValidationError({'attendance': 'Approved payroll covers this attendance date.'})


def proposed_hours(row, status, start, end, business):
    if status not in WORK_STATUSES:
        raise ValidationError({'corrected_status': 'Choose a working attendance status.'})
    if not start or not end:
        raise ValidationError({'corrected_check_in' if not start else 'corrected_check_out':
                               'Both punch times are needed to calculate recorded hours.'})
    zone = business_zone(business)
    if timezone.localdate(start, zone) != row.date:
        raise ValidationError({'corrected_check_in': 'The start must be on the attendance date in company time.'})
    duration = end.astimezone(tz.utc) - start.astimezone(tz.utc)
    if duration <= timedelta(0) or duration > timedelta(days=1):
        raise ValidationError({'corrected_check_out': 'End after the start and within 24 hours.'})
    if end > timezone.now():
        raise ValidationError({'corrected_check_out': 'A punch cannot be in the future.'})
    if (status, start, end) == (row.status, row.check_in, row.check_out):
        raise ValidationError({'attendance': 'Change a punch time or attendance status before submitting.'})
    return (Decimal(str(duration.total_seconds())) / 3600).quantize(Decimal('0.01'))


@transaction.atomic
def request_correction(user, business, attendance, corrected_status, reason, corrected_check_in=None,
                       corrected_check_out=None, expected_version=None):
    row = get_object_or_404(AttendanceRecord.objects.select_for_update(), pk=attendance.pk, business=business,
                            employee_id=attendance.employee_id, date=attendance.date)
    check_editable(row)
    if expected_version and expected_version != row.updated_at.isoformat():
        raise CorrectionConflict('Attendance changed. Refresh the record before submitting.')
    if row.corrections.filter(status=AttendanceCorrection.Status.PENDING).exists():
        raise CorrectionConflict('A correction for this date is already awaiting review.')
    start = corrected_check_in or row.check_in
    end = corrected_check_out or row.check_out
    proposed_hours(row, corrected_status, start, end, business)
    return AttendanceCorrection.objects.create(
        attendance=row, requested_by=user, original_status=row.status,
        original_check_in=row.check_in, original_check_out=row.check_out,
        corrected_status=corrected_status, corrected_check_in=start, corrected_check_out=end, reason=reason,
    )


@transaction.atomic
def review_correction(correction, reviewer, business, approve, notes):
    row = get_object_or_404(AttendanceRecord.objects.select_for_update(),
                            pk=correction.attendance_id, business=business,
                            employee_id=correction.attendance.employee_id)
    current = get_object_or_404(AttendanceCorrection.objects.select_for_update(), pk=correction.pk, attendance=row)
    if current.status != AttendanceCorrection.Status.PENDING:
        raise CorrectionConflict()
    current.attendance = row
    if not can_review(current, reviewer):
        raise PermissionDenied('Another authorized reviewer must decide this request.')
    if approve:
        check_editable(row)
        original = (current.original_status, current.original_check_in, current.original_check_out)
        if row.updated_at > current.created_at or original != (row.status, row.check_in, row.check_out):
            raise CorrectionConflict('Attendance changed after submission. Reject this request and request a new one.')
        start = current.corrected_check_in or row.check_in
        end = current.corrected_check_out or row.check_out
        hours = proposed_hours(row, current.corrected_status, start, end, business)
        row.status, row.check_in, row.check_out = current.corrected_status, start, end
        row.working_hours = hours
        policy = PayrollService.get_company_policy(business)
        row.overtime_hours = PayrollService.daily_overtime(
            hours, row.status, PayrollService.standard_hours(policy), policy['enable_overtime'],
        )
        row.save(update_fields=['status', 'check_in', 'check_out', 'working_hours', 'overtime_hours', 'updated_at'])
    current.status = AttendanceCorrection.Status.APPROVED if approve else AttendanceCorrection.Status.REJECTED
    current.reviewed_by = reviewer
    current.reviewed_at = timezone.now()
    current.review_notes = notes
    current.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'review_notes', 'updated_at'])
    return current
