from uuid import UUID
from common.workforce import visible_staff
from rest_framework import serializers
from .models import LeaveType, LeaveBalance, LeaveRequest, LeaveApproval, LeaveTransaction


class LeaveTypeSerializer(serializers.ModelSerializer):
    max_days_per_year = serializers.IntegerField(min_value=0, max_value=999, required=False)

    class Meta:
        model = LeaveType
        fields = '__all__'
        read_only_fields = ['id', 'business', 'created_at', 'updated_at']


class LeaveBalanceSerializer(serializers.ModelSerializer):
    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get('request')
        if getattr(request, 'business', None):
            fields['employee'].queryset = visible_staff(request)
            fields['leave_type'].queryset = LeaveType.objects.filter(business=request.business)
        return fields

    def validate(self, attrs):
        if self.instance and any(attrs.get(field, getattr(self.instance, field)) != getattr(self.instance, field)
                                 for field in ('employee', 'leave_type', 'year')):
            raise serializers.ValidationError('Cannot move leave balances between employees, types or years.')
        return attrs

    leave_type_name = serializers.CharField(source='leave_type.name', read_only=True)
    leave_type_code = serializers.CharField(source='leave_type.code', read_only=True)
    available = serializers.DecimalField(max_digits=5, decimal_places=2, read_only=True)

    class Meta:
        model = LeaveBalance
        fields = [
            'id', 'employee', 'leave_type', 'leave_type_name', 'leave_type_code',
            'year', 'allocated', 'used', 'carried_forward', 'adjusted',
            'available', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'used', 'created_at', 'updated_at']


class LeaveApprovalSerializer(serializers.ModelSerializer):
    approver_name = serializers.CharField(source='approver.full_name', read_only=True)

    class Meta:
        model = LeaveApproval
        fields = '__all__'


class LeaveRequestSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    employee_code = serializers.CharField(source='employee.employee_code', read_only=True)
    leave_type_name = serializers.CharField(source='leave_type.name', read_only=True)
    approvals = LeaveApprovalSerializer(many=True, read_only=True)

    class Meta:
        model = LeaveRequest
        fields = [
            'id', 'business', 'employee', 'employee_name', 'employee_code',
            'leave_type', 'leave_type_name', 'start_date', 'end_date', 'days',
            'is_half_day', 'reason', 'status', 'emergency_contact',
            'approvals', 'applied_at', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'business', 'status', 'applied_at', 'created_at', 'updated_at']


class LeaveTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = LeaveTransaction
        fields = '__all__'



class LeaveApplicationSerializer(serializers.Serializer):
    leave_type = serializers.CharField(max_length=36)
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    reason = serializers.CharField(required=False, allow_blank=True, default='')
    is_half_day = serializers.BooleanField(default=False)
    emergency_contact = serializers.CharField(max_length=20, required=False, allow_blank=True)

    def validate_leave_type(self, value):
        active = LeaveType.objects.filter(business=self.context['request'].business, is_active=True)
        try:
            match = active.filter(pk=UUID(value))
        except ValueError:
            match = active.filter(code__iexact=value)
        choices = list(match[:2])
        if len(choices) != 1:
            raise serializers.ValidationError('Choose an active leave type for this company.')
        return choices[0]


class DecisionSerializer(serializers.Serializer):
    comments = serializers.CharField(required=False, allow_blank=True)
    rejection_reason = serializers.CharField(required=False, allow_blank=True)
