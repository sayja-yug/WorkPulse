from rest_framework import serializers
from apps.branches.serializers import CompanyCodeSerializer
from .models import Shift, ShiftAssignment


class ShiftSerializer(CompanyCodeSerializer):
    is_night_shift = serializers.BooleanField(source='is_overnight', required=False)
    assigned_count = serializers.IntegerField(read_only=True, default=0)

    def validate(self, attrs):
        attrs = super().validate(attrs)

        def field(key):
            if key in attrs:
                return attrs[key]
            return getattr(self.instance, key) if self.instance else Shift._meta.get_field(key).get_default()

        start, end = field('start_time'), field('end_time')
        if start == end:
            raise serializers.ValidationError({'end_time': 'Start and end times must differ.'})
        if 'start_time' in attrs or 'end_time' in attrs or 'is_overnight' in attrs:
            attrs['is_overnight'] = end < start
        for key in ('break_duration_minutes', 'grace_period_minutes', 'overtime_threshold_minutes'):
            if field(key) < 0:
                raise serializers.ValidationError({key: 'Minutes cannot be negative.'})
        if not 0 < field('half_day_hours') <= field('full_day_hours') <= 24:
            raise serializers.ValidationError({'half_day_hours': 'Check the half-day and full-day thresholds.'})
        return attrs

    class Meta:
        model = Shift
        fields = '__all__'
        read_only_fields = ['id', 'business', 'created_at', 'updated_at']


class RosterEmployee(serializers.Serializer):
    employee_id = serializers.UUIDField()


class RosterAssignment(RosterEmployee):
    effective_from = serializers.DateField(required=False)


class ShiftAssignmentSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    shift_name = serializers.CharField(source='shift.name', read_only=True)

    class Meta:
        model = ShiftAssignment
        fields = '__all__'
        read_only_fields = ['id', 'assigned_by', 'created_at', 'updated_at']

