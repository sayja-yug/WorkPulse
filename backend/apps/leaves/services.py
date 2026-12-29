from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.attendance.models import AttendanceRecord
from apps.attendance.services import AttendanceService
from apps.employees.models import Employee
from .models import LeaveBalance, LeaveRequest, LeaveApproval, LeaveTransaction


class LeaveService:
    @staticmethod
    def _lock_pending(request):
        current = LeaveRequest.objects.select_for_update().get(pk=request.pk)
        if current.status != LeaveRequest.Status.PENDING:
            raise ValidationError('This request has already been decided. Refresh the leave list.')
        return current

    @staticmethod
    def _validate(employee, leave_type, start, end, half, *, approving=False):
        Employee.objects.select_for_update().get(pk=employee.pk, business_id=employee.business_id)
        if not leave_type.is_active or leave_type.business_id != employee.business_id:
            raise ValidationError({'leave_type': ['Choose an active leave type for this company.']})
        count = (end - start).days + 1
        if not 1 <= count <= 999 or (half and count != 1):
            raise ValidationError({'end_date': ['Choose 1 to 999 days. Half days must use one date.']})
        statuses = [LeaveRequest.Status.APPROVED]
        if not approving:
            statuses.append(LeaveRequest.Status.PENDING)
        if LeaveRequest.objects.filter(employee=employee, status__in=statuses,
                                       start_date__lte=end, end_date__gte=start).exists():
            raise ValidationError({'start_date': ['This period overlaps an existing leave request.']})
        return Decimal('0.5') if half else Decimal(count)

    @classmethod
    @transaction.atomic
    def apply_leave(cls, employee, leave_type, start_date, end_date, reason, is_half_day=False, emergency_contact=''):
        days = cls._validate(employee, leave_type, start_date, end_date, is_half_day)
        AttendanceService.ensure_period_range_open(
            employee.business_id, employee.pk, start_date, end_date,
            field='start_date', message='Approved payroll covers part of this leave period.',
        )
        return LeaveRequest.objects.create(
            business=employee.business, employee=employee, leave_type=leave_type,
            start_date=start_date, end_date=end_date, days=days, is_half_day=is_half_day,
            reason=reason, emergency_contact=emergency_contact,
        )

    @staticmethod
    def _charge_years(req):
        kind = req.leave_type
        for year in range(req.start_date.year, req.end_date.year + 1):
            first = max(req.start_date, date(year, 1, 1))
            last = min(req.end_date, date(year, 12, 31))
            days = Decimal('0.5') if req.is_half_day else Decimal((last - first).days + 1)
            balance, _ = LeaveBalance.objects.select_for_update().get_or_create(
                employee=req.employee, leave_type=kind, year=year,
                defaults={'allocated': Decimal(kind.max_days_per_year), 'used': Decimal(0),
                          'carried_forward': Decimal(0), 'adjusted': Decimal(0)},
            )
            if kind.is_paid and days > balance.available:
                raise ValidationError({'days': [f'Insufficient paid leave balance for {year}.']})
            balance.used += days
            balance.save(update_fields=['used', 'updated_at'])
            LeaveTransaction.objects.create(
                employee=req.employee, leave_type=kind, transaction_type=LeaveTransaction.TxType.USED,
                days=days, balance_after=balance.available, reference_id=req.pk,
                notes=f'Leave request approved for {year}',
            )

    @staticmethod
    def _sync_attendance(req):
        existing = AttendanceRecord.objects.select_for_update().filter(
            employee=req.employee, date__range=(req.start_date, req.end_date))
        by_day = {row.date: row for row in existing}
        for row in by_day.values():
            worked = row.check_in or row.check_out or row.working_hours or row.overtime_hours
            if (row.business_id != req.business_id or row.is_locked
                    or (req.is_half_day and row.status not in ('HALF_DAY', 'PRESENT', 'ON_DUTY'))
                    or (not req.is_half_day and (worked or row.status != AttendanceRecord.Status.ABSENT))):
                raise ValidationError({'start_date': [f'Review conflicting attendance on {row.date} first.']})
        # The attendance model has only whole-day leave codes. Preserve actual work for half days.
        if req.is_half_day:
            return
        status = AttendanceRecord.Status.PAID_LEAVE if req.leave_type.is_paid else AttendanceRecord.Status.UNPAID_LEAVE
        for row in by_day.values():
            row.status = status
            row.updated_at = timezone.now()
        if by_day:
            AttendanceRecord.objects.bulk_update(list(by_day.values()), ['status', 'updated_at'], batch_size=200)
        days = (req.start_date + timedelta(days=i) for i in range(int(req.days)))
        AttendanceRecord.objects.bulk_create([
            AttendanceRecord(business_id=req.business_id, employee_id=req.employee_id, date=day,
                             status=status, source=AttendanceRecord.Source.SYSTEM, notes=f'Leave: {req.leave_type.name}')
            for day in days if day not in by_day
        ], batch_size=200)

    @classmethod
    @transaction.atomic
    def approve_leave(cls, leave_request, approver, comments=''):
        req = cls._lock_pending(leave_request)
        days = cls._validate(req.employee, req.leave_type, req.start_date, req.end_date,
                             req.is_half_day, approving=True)
        if days != req.days or req.employee.business_id != req.business_id:
            raise ValidationError('The request details have changed. Review the request before approval.')
        AttendanceService.ensure_period_range_open(
            req.business_id, req.employee_id, req.start_date, req.end_date,
            field='start_date', message='Approved payroll covers part of this leave period.',
        )
        cls._sync_attendance(req)
        cls._charge_years(req)
        req.status = LeaveRequest.Status.APPROVED
        req.save(update_fields=['status', 'updated_at'])
        LeaveApproval.objects.create(request=req, approver=approver, action=LeaveApproval.Action.APPROVED,
                                     comments=comments)
        AttendanceService.require_recalculation(req.business_id, req.employee_id, req.start_date, req.end_date)
        return req

    @classmethod
    @transaction.atomic
    def reject_leave(cls, leave_request, approver, comments=''):
        req = cls._lock_pending(leave_request)
        req.status = LeaveRequest.Status.REJECTED
        req.save(update_fields=['status', 'updated_at'])
        LeaveApproval.objects.create(request=req, approver=approver, action=LeaveApproval.Action.REJECTED,
                                     comments=comments)
        return req
