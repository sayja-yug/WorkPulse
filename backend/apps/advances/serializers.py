from decimal import Decimal, ROUND_UP
from rest_framework import serializers
from common.workforce import visible_staff
from .models import Advance, Loan, LoanRepayment, Reimbursement


class AdvanceApplicationSerializer(serializers.Serializer):
    employee = serializers.UUIDField(required=False)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal('0.01'))
    repayment_months = serializers.IntegerField(min_value=1, default=1)
    reason = serializers.CharField(allow_blank=True, default='')
    status = serializers.ChoiceField(choices=['PENDING', 'APPROVED'], required=False)

    def validate(self, attrs):
        amount, months = attrs['amount'], attrs['repayment_months']
        if months > amount * 100:
            raise serializers.ValidationError({'repayment_months': 'An installment must be at least 0.01.'})
        attrs['monthly_deduction'] = (amount / months).quantize(Decimal('0.01'), rounding=ROUND_UP)
        return attrs


class EmployeeRequestSerializer(serializers.ModelSerializer):
    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get('request')
        if getattr(request, 'business', None):
            employees = visible_staff(request, finance=True)
            from apps.accounts.services import PermissionService
            if not PermissionService.has_permissions(request.user, request.business, ['advance.approve']):
                employees = employees.filter(user=request.user)
            fields['employee'].queryset = employees
        return fields

    def validate(self, attrs):
        if self.initial_data.get('status', 'PENDING') != 'PENDING':
            raise serializers.ValidationError({'status': 'Use the approval action to change status.'})
        errors = {key: 'Enter a positive value.' for key in ('amount', 'emi_amount', 'tenure_months')
                  if key in attrs and attrs[key] <= 0}
        if attrs.get('interest_rate', 0) < 0:
            errors['interest_rate'] = 'Interest cannot be negative.'
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class AdvanceSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    employee_code = serializers.CharField(source='employee.employee_code', read_only=True)

    class Meta:
        model = Advance
        fields = '__all__'
        read_only_fields = ['id', 'business', 'status', 'requested_at', 'approved_by', 'approved_at', 'paid_at', 'created_at', 'updated_at']


class LoanRepaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = LoanRepayment
        fields = '__all__'


class LoanSerializer(EmployeeRequestSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    repayments = LoanRepaymentSerializer(many=True, read_only=True)

    class Meta:
        model = Loan
        fields = '__all__'
        read_only_fields = ['id', 'business', 'status', 'approved_by', 'disbursed_at', 'closed_at', 'created_at', 'updated_at']


class ReimbursementSerializer(EmployeeRequestSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)

    class Meta:
        model = Reimbursement
        fields = '__all__'
        read_only_fields = ['id', 'business', 'status', 'submitted_at', 'approved_by', 'paid_at', 'created_at', 'updated_at']

