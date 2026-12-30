from math import isfinite

from rest_framework import serializers

from common.query import MonthQuery, PageQuery
from .models import (
    SalaryComponent,
    SalaryTemplate,
    EmployeeSalaryStructure,
    PayrollRun,
    PayrollItem,
    PayrollItemComponent,
    Payslip,
    SalaryPayment
)


class RunQuery(MonthQuery, PageQuery):
    pass


class PayslipQuery(RunQuery):
    employee = serializers.UUIDField(required=False)
    branch = serializers.UUIDField(required=False)
    own = serializers.BooleanField(required=False)


class EarningsQuery(MonthQuery):
    employee = serializers.UUIDField()
    branch = serializers.UUIDField(required=False)
    own = serializers.BooleanField(required=False)


class DisbursementSerializer(serializers.Serializer):
    payment_mode = serializers.ChoiceField(choices=SalaryPayment.Mode.choices, default=SalaryPayment.Mode.BANK_TRANSFER)
    payment_date = serializers.DateField(required=False)
    reference_number = serializers.CharField(max_length=100, allow_blank=True, default='')


class PayrollPolicySerializer(serializers.Serializer):
    standard_daily_hours = serializers.FloatField(required=False, max_value=24)
    standard_weekly_hours = serializers.FloatField(required=False, max_value=168)
    overtime_multiplier = serializers.FloatField(required=False)
    enable_overtime = serializers.BooleanField(required=False)
    enable_shortfall_deduction = serializers.BooleanField(required=False)
    enable_unpaid_leave_deduction = serializers.BooleanField(required=False)
    pf_rate = serializers.FloatField(required=False, min_value=0.0, max_value=1.0)
    tax_rate = serializers.FloatField(required=False, min_value=0.0, max_value=1.0)
    rounding_mode = serializers.ChoiceField(choices=[('ROUND_HALF_UP', 'ROUND_HALF_UP')], required=False)
    effective_from = serializers.DateField(required=False)

    def validate(self, attrs):
        errors = {}
        for key, value in attrs.items():
            if not isinstance(value, float):
                continue
            if not isfinite(value):
                errors[key] = ['Enter a finite number.']
            elif key in ('pf_rate', 'tax_rate'):
                if value < 0 or value > 1:
                    errors[key] = ['Enter a rate between 0 and 1.']
            elif value <= 0:
                errors[key] = ['Enter a positive, finite number.']
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class SalaryComponentSerializer(serializers.ModelSerializer):
    class Meta:
        model = SalaryComponent
        fields = '__all__'
        read_only_fields = ['id', 'business', 'created_at', 'updated_at']


class SalaryTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = SalaryTemplate
        fields = '__all__'
        read_only_fields = ['id', 'business', 'created_at', 'updated_at']


class EmployeeSalaryStructureSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)

    def get_fields(self):
        fields = super().get_fields()
        business = getattr(self.context.get('request'), 'business', None)
        for field in ('employee', 'template'):
            fields[field].queryset = fields[field].queryset.filter(business=business)
        return fields

    class Meta:
        model = EmployeeSalaryStructure
        fields = '__all__'
        read_only_fields = ['id', 'business', 'created_by', 'created_at', 'updated_at']

    def validate_base_salary(self, value):
        if value <= 0:
            raise serializers.ValidationError('Enter a positive salary amount.')
        return value

    def validate(self, attrs):
        start = attrs.get('effective_from', getattr(self.instance, 'effective_from', None))
        end = attrs.get('effective_to', getattr(self.instance, 'effective_to', None))
        if start and end and end < start:
            raise serializers.ValidationError({'effective_to': ['The end date must be on or after the start date.']})
        return attrs


class PayrollItemComponentSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollItemComponent
        fields = '__all__'


class PayrollItemSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    employee_code = serializers.CharField(source='employee.employee_code', read_only=True)
    components = PayrollItemComponentSerializer(many=True, read_only=True)

    class Meta:
        model = PayrollItem
        fields = '__all__'


class PayrollRunSerializer(serializers.ModelSerializer):
    items = PayrollItemSerializer(many=True, read_only=True)
    items_count = serializers.SerializerMethodField()
    is_disbursed = serializers.SerializerMethodField()

    def validate(self, attrs):
        managed = ('total_gross', 'total_net', 'total_deductions', 'processed_by', 'approved_by',
                   'locked_at', 'pay_date', 'items')
        errors = {field: ['This field is calculated by payroll.']
                  for field in managed if field in self.initial_data}
        if self.initial_data.get('status', 'DRAFT') != 'DRAFT':
            errors['status'] = ['Use payroll actions to change the status.']
        first = attrs.get('period_start', getattr(self.instance, 'period_start', None))
        last = attrs.get('period_end', getattr(self.instance, 'period_end', None))
        if first and last and first > last:
            errors['period_end'] = ['The end date must be on or after the start date.']
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def get_items_count(self, obj) -> int:
        if hasattr(obj, 'items_total'):
            return obj.items_total
        return len(obj.items.all())

    def get_is_disbursed(self, obj) -> bool:
        return obj.status == PayrollRun.Status.LOCKED and obj.pay_date is not None

    class Meta:
        model = PayrollRun
        fields = [
            'id', 'business', 'name', 'period_start', 'period_end', 'pay_date',
            'status', 'total_gross', 'total_deductions', 'total_net',
            'processed_by', 'approved_by', 'locked_at', 'notes',
            'items_count', 'items', 'is_disbursed', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'business', 'status', 'pay_date', 'total_gross', 'total_deductions',
                            'total_net', 'processed_by', 'approved_by', 'locked_at', 'created_at', 'updated_at']


class PayslipSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    employee_code = serializers.CharField(source='employee.employee_code', read_only=True)
    department_name = serializers.CharField(source='employee.department.name', read_only=True)
    designation_name = serializers.CharField(source='employee.designation.name', read_only=True)
    gross_salary = serializers.DecimalField(source='payroll_item.gross_salary', max_digits=12, decimal_places=2, read_only=True)
    total_deductions = serializers.DecimalField(source='payroll_item.total_deductions', max_digits=12, decimal_places=2, read_only=True)
    net_salary = serializers.DecimalField(source='payroll_item.net_salary', max_digits=12, decimal_places=2, read_only=True)
    overtime_hours = serializers.DecimalField(source='payroll_item.overtime_hours', max_digits=5, decimal_places=2, read_only=True)
    components = PayrollItemComponentSerializer(source='payroll_item.components', many=True, read_only=True)
    period = serializers.CharField(source='period_display', read_only=True)

    class Meta:
        model = Payslip
        fields = '__all__'
        read_only_fields = ['id', 'business', 'generated_at', 'created_at', 'updated_at']


class SalaryPaymentSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)

    def get_fields(self):
        fields = super().get_fields()
        business = getattr(self.context.get('request'), 'business', None)
        fields['employee'].queryset = fields['employee'].queryset.filter(business=business)
        fields['payroll_item'].queryset = PayrollItem.objects.filter(
            payroll_run__business=business, employee__business=business)
        return fields

    def validate(self, attrs):
        item = attrs.get('payroll_item', getattr(self.instance, 'payroll_item', None))
        employee = attrs.get('employee', getattr(self.instance, 'employee', None))
        if item and employee and item.employee_id != employee.pk:
            raise serializers.ValidationError({'employee': 'Select the employee on the payroll item.'})
        if item and self.instance is None:
            if item.payroll_run.status != PayrollRun.Status.APPROVED:
                raise serializers.ValidationError({'payroll_item': 'Approve the payroll run before recording payment.'})
            if SalaryPayment.objects.filter(payroll_item=item).exists():
                raise serializers.ValidationError({'payroll_item': 'A payment already exists for this payroll item.'})
        return attrs

    class Meta:
        model = SalaryPayment
        fields = '__all__'
        read_only_fields = ['id', 'amount', 'status', 'paid_by', 'created_at', 'updated_at']

