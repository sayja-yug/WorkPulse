from datetime import timedelta

from django.db.models import OuterRef, Q, Subquery
from rest_framework.exceptions import ValidationError

from .models import ShiftAssignment


DAY = timedelta(days=1)


def active_on(day):
    return Q(effective_from__lte=day) & (Q(effective_to__isnull=True) | Q(effective_to__gte=day))


def current_assignments(business, employees, day):
    # Legacy overlapping rows resolve to the latest start, once per employee.
    latest = ShiftAssignment.objects.filter(
        active_on(day), employee_id=OuterRef('pk'), shift__business=business, shift__is_active=True,
    ).order_by('-effective_from', '-created_at', '-pk').values('pk')[:1]
    ids = employees.filter(status='ACTIVE').order_by().annotate(current_id=Subquery(latest)).values('current_id')
    return ShiftAssignment.objects.filter(pk__in=ids)


def set_shift(employee, shift, start, actor):
    """Caller holds the employee row lock. Preserve later scheduled changes."""
    if not shift.is_active or employee.status != 'ACTIVE':
        raise ValidationError({'employee_id': 'Choose an active shift and employee.'})
    rows = ShiftAssignment.objects.filter(employee=employee, shift__business=shift.business_id)
    same_date = rows.filter(effective_from=start).order_by('-created_at', '-pk')
    current = same_date.first()
    if current and same_date.exclude(pk=current.pk).exists():
        raise ValidationError({'effective_from': 'Resolve duplicate assignments for this date first.'})
    following = rows.filter(effective_from__gt=start).order_by('effective_from').first()
    end = following.effective_from - DAY if following else None
    if current and current.effective_to:
        end = min(end, current.effective_to) if end else current.effective_to
    rows.filter(active_on(start), effective_from__lt=start).update(effective_to=start - DAY)
    if current:
        if current.shift_id == shift.pk and current.effective_to == end:
            return False
        current.shift, current.assigned_by, current.effective_to = shift, actor, end
        current.save()
    else:
        rows.create(employee=employee, shift=shift, effective_from=start, effective_to=end, assigned_by=actor)
    return True


def end_assignment(rows, today):
    # A same-day start has no past days to retain.
    rows.filter(effective_from=today).delete()
    rows.filter(active_on(today), effective_from__lt=today).update(effective_to=today - DAY)


def save_interval(serializer, actor):
    """Explicit interval edits must not silently displace other schedules."""
    instance = serializer.instance
    data = serializer.validated_data

    def field(name):
        return data.get(name, getattr(instance, name, None))

    employee, shift = field('employee'), field('shift')
    if instance and instance.employee_id != employee.pk:
        raise ValidationError({'employee': 'Create a separate assignment for another employee.'})
    if employee.status != 'ACTIVE' or not shift.is_active:
        raise ValidationError({'employee': 'Choose an active shift and employee.'})
    start, end = field('effective_from'), field('effective_to')
    if end and start > end:
        raise ValidationError({'effective_to': 'End date cannot precede the start date.'})
    rows = ShiftAssignment.objects.filter(employee=employee).filter(
        Q(effective_to__isnull=True) | Q(effective_to__gte=start)
    )
    if end:
        rows = rows.filter(effective_from__lte=end)
    if instance:
        rows = rows.exclude(pk=instance.pk)
    if rows.exists():
        raise ValidationError({'effective_from': 'This employee has an overlapping assignment.'})
    serializer.save(assigned_by=actor)
