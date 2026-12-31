from rest_framework import serializers

from common.query import PageQuery
from common.workforce import StaffQuery
from .corrections import WORK_STATUSES, can_review, request_correction
from .scope import business_zone
from .models import AttendanceRecord, AttendancePunch, AttendanceCorrection, Holiday, OvertimeRecord


class DailyQuery(serializers.Serializer):
    date = serializers.DateField(required=False)
    branch = serializers.UUIDField(required=False)
    own = serializers.BooleanField(required=False)


class AttendanceQuery(PageQuery, DailyQuery):
    employee = serializers.UUIDField(required=False)
    is_late = serializers.BooleanField(required=False)


class HistoryQuery(PageQuery):
    branch = serializers.UUIDField(required=False)
    own = serializers.BooleanField(required=False)
    employee = serializers.UUIDField(required=False)

    def validate(self, attrs):
        if attrs.get('own') and attrs.get('employee'):
            raise serializers.ValidationError({'employee': 'Choose own history or an employee, not both.'})
        return attrs


class RegisterQuery(PageQuery):
    active = serializers.BooleanField(required=False)
    branch = serializers.UUIDField(required=False)
    date = serializers.DateField(required=False)
    field = serializers.BooleanField(required=False)
    search = serializers.CharField(required=False, allow_blank=True)


class ManualEntrySerializer(serializers.Serializer):
    employee_id = serializers.UUIDField()
    date = serializers.DateField(required=False)
    status = serializers.ChoiceField(choices=AttendanceRecord.Status.choices, default=AttendanceRecord.Status.PRESENT)
    notes = serializers.CharField(required=False, allow_blank=True)


class EmployeePunchSerializer(serializers.Serializer):
    employee_id = serializers.UUIDField()
    action = serializers.CharField(default='IN')

    def validate_action(self, value):
        if value.upper() not in ('IN', 'OUT'):
            raise serializers.ValidationError('Choose IN or OUT.')
        return value.upper()


class AttendancePunchSerializer(serializers.ModelSerializer):
    class Meta:
        model = AttendancePunch
        fields = '__all__'


class AttendanceRecordSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    employee_code = serializers.CharField(source='employee.employee_code', read_only=True)
    punches = AttendancePunchSerializer(many=True, read_only=True)

    class Meta:
        model = AttendanceRecord
        fields = [
            'id', 'business', 'employee', 'employee_name', 'employee_code',
            'date', 'shift', 'status', 'check_in', 'check_out',
            'working_hours', 'overtime_hours', 'is_late', 'late_minutes',
            'is_early_departure', 'early_departure_minutes', 'notes',
            'source', 'marked_by', 'is_locked', 'punches', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'business', 'marked_by', 'is_locked', 'created_at', 'updated_at']


class CheckInPunchSerializer(serializers.Serializer):
    latitude = serializers.DecimalField(max_digits=10, decimal_places=7, required=False, allow_null=True)
    longitude = serializers.DecimalField(max_digits=10, decimal_places=7, required=False, allow_null=True)
    accuracy = serializers.DecimalField(max_digits=8, decimal_places=2, required=False, allow_null=True)
    selfie = serializers.ImageField(required=False, allow_null=True)
    device_info = serializers.JSONField(required=False, default=dict)

    def validate_selfie(self, value):
        from common.uploads import SELFIE_EXTENSIONS, SELFIE_MAX_BYTES, validate_uploaded_file
        return validate_uploaded_file(
            value, allowed_extensions=SELFIE_EXTENSIONS, max_bytes=SELFIE_MAX_BYTES,
        )

    def validate(self, attrs):
        lat = attrs.get('latitude')
        lon = attrs.get('longitude')
        acc = attrs.get('accuracy')
        if (lat is None) != (lon is None):
            raise serializers.ValidationError({'latitude': 'Provide both latitude and longitude together.'})
        if lat is not None and not (-90 <= lat <= 90):
            raise serializers.ValidationError({'latitude': 'Latitude must be between -90 and 90.'})
        if lon is not None and not (-180 <= lon <= 180):
            raise serializers.ValidationError({'longitude': 'Longitude must be between -180 and 180.'})
        if acc is not None and not (0 <= acc <= 5000):
            raise serializers.ValidationError({'accuracy': 'Accuracy must be between 0 and 5000 meters.'})
        return attrs


class CorrectionQuery(StaffQuery):
    status = serializers.ChoiceField(choices=AttendanceCorrection.Status.choices, required=False)


class CorrectionDecisionSerializer(serializers.Serializer):
    review_notes = serializers.CharField(required=False, allow_blank=True, max_length=2000, default='')


class AttendanceCorrectionSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='attendance.employee.full_name', read_only=True)
    date = serializers.DateField(source='attendance.date', read_only=True)
    corrected_status = serializers.ChoiceField(choices=WORK_STATUSES)
    expected_version = serializers.CharField(write_only=True, required=False, max_length=64)
    can_review = serializers.SerializerMethodField()

    class Meta:
        model = AttendanceCorrection
        fields = '__all__'
        read_only_fields = [
            'id', 'requested_by', 'status', 'reviewed_by', 'reviewed_at', 'review_notes', 'created_at',
            'updated_at', 'original_status', 'original_check_in', 'original_check_out',
        ]

    def get_can_review(self, obj) -> bool:
        return self.context.get('reviewer', False) and can_review(obj, self.context['request'].user)

    def get_fields(self):
        fields = super().get_fields()
        business = getattr(self.context.get('request'), 'business', None)
        if business:
            # Keep the original snapshot and the proposed values in the same
            # company timezone. Previously only corrected fields used the
            # business timezone while the read-only originals used the global
            # UTC default, so one instant could be rendered as two different
            # local times and fail a read/write round trip.
            for key in ('original_check_in', 'original_check_out',
                        'corrected_check_in', 'corrected_check_out'):
                fields[key].timezone = business_zone(business)
                # The project-wide format ends in ``Z`` and would relabel a
                # Kolkata or daylight-saving value as UTC. Corrections need
                # an explicit offset so clients can round-trip the instant.
                fields[key].format = 'iso-8601'
        return fields

    def create(self, validated_data):
        request = self.context['request']
        return request_correction(request.user, request.business, **validated_data)


class CorrectionResultSerializer(serializers.Serializer):
    success = serializers.BooleanField()
    data = AttendanceCorrectionSerializer()


class HolidayQuery(PageQuery):
    branch = serializers.UUIDField(required=False)
    type = serializers.ChoiceField(choices=Holiday.Type.choices, required=False)
    is_active = serializers.BooleanField(required=False)


class HolidaySerializer(serializers.ModelSerializer):
    class Meta:
        model = Holiday
        fields = '__all__'
        read_only_fields = ['id', 'business', 'created_at', 'updated_at']

    def validate_name(self, value):
        cleaned = (value or '').strip()
        if not cleaned:
            raise serializers.ValidationError('Enter a holiday name.')
        return cleaned

    def validate_branch(self, value):
        request = self.context.get('request')
        business = getattr(request, 'business', None)
        if value is not None and business is not None and value.business_id != business.pk:
            raise serializers.ValidationError('Choose a branch in your company.')
        return value

    def validate(self, attrs):
        request = self.context.get('request')
        business = getattr(request, 'business', None)
        if business is not None:
            name = attrs.get('name', getattr(self.instance, 'name', None))
            day = attrs.get('date', getattr(self.instance, 'date', None))
            if name and day:
                duplicates = Holiday.objects.filter(business=business, date=day, name__iexact=name)
                if self.instance is not None:
                    duplicates = duplicates.exclude(pk=self.instance.pk)
                if duplicates.exists():
                    raise serializers.ValidationError({'name': ['A holiday with this name already exists on this date.']})
        return attrs


class OvertimeQuery(StaffQuery):
    status = serializers.ChoiceField(choices=OvertimeRecord.Status.choices, required=False)


class OvertimeRecordSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)

    class Meta:
        model = OvertimeRecord
        fields = '__all__'
        read_only_fields = [
            'id', 'business', 'status', 'amount', 'approved_by', 'approved_at',
            'created_at', 'updated_at',
        ]

    def validate_hours(self, value):
        if value <= 0 or value > 24:
            raise serializers.ValidationError('Enter overtime hours greater than 0 and up to 24.')
        return value

    def validate_rate_multiplier(self, value):
        if value <= 0 or value > 5:
            raise serializers.ValidationError('Enter a rate multiplier greater than 0 and up to 5.')
        return value

    def validate_employee(self, value):
        request = self.context.get('request')
        business = getattr(request, 'business', None)
        if business is not None and value.business_id != business.pk:
            raise serializers.ValidationError('Choose an employee in your company.')
        if self.instance is not None and value.pk != self.instance.employee_id:
            raise serializers.ValidationError('An overtime entry cannot be reassigned to another employee.')
        return value

