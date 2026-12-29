import uuid

from rest_framework import serializers

from .models import ExpenseCategory, Expense, CashTransaction
from .services import CashbookService


class ExpenseCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = ExpenseCategory
        fields = '__all__'
        read_only_fields = ['id', 'business', 'created_at', 'updated_at']


class BusinessCategoryField(serializers.PrimaryKeyRelatedField):
    def get_queryset(self):
        business = getattr(self.context.get('request'), 'business', None)
        return ExpenseCategory.objects.filter(business=business) if business else ExpenseCategory.objects.none()


class CashCategoryField(BusinessCategoryField):
    def to_internal_value(self, data):
        try:
            category_id = uuid.UUID(str(data))
        except (ValueError, TypeError):
            if not isinstance(data, str):
                self.fail('incorrect_type', data_type=type(data).__name__)
            # Older clients send a category code or name instead of its UUID.
            categories = self.get_queryset()
            for lookup in ('code__iexact', 'name__iexact'):
                matches = list(categories.filter(**{lookup: data})[:2])
                if len(matches) > 1:
                    raise serializers.ValidationError('Multiple categories match. Use a category ID.')
                if matches:
                    return matches[0]
            raise serializers.ValidationError('Unknown expense category.')
        return super().to_internal_value(category_id)


class PositiveAmountSerializer(serializers.ModelSerializer):
    def validate_amount(self, amount):
        if amount <= 0:
            raise serializers.ValidationError('Enter a positive amount.')
        return amount


class ExpenseSerializer(PositiveAmountSerializer):
    category = BusinessCategoryField(pk_field=serializers.UUIDField())
    category_name = serializers.CharField(source='category.name', read_only=True)
    created_by_name = serializers.CharField(source='created_by.full_name', read_only=True)

    class Meta:
        model = Expense
        fields = '__all__'
        read_only_fields = ['id', 'business', 'status', 'created_by', 'approved_by', 'created_at', 'updated_at']


class CashReversalSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500, default='')
    date = serializers.DateField(required=False)


class CashTransactionSerializer(PositiveAmountSerializer):
    category_name = serializers.CharField(source='category.name', read_only=True)
    created_by_name = serializers.CharField(source='created_by.full_name', read_only=True)
    category = CashCategoryField(required=False, allow_null=True)

    def validate_reference(self, value):
        ref = (value or '').strip()
        if ref.startswith(CashbookService.REVERSAL_PREFIX):
            raise serializers.ValidationError('The REV: prefix is reserved for system reversals.')
        return ref

    def create(self, validated_data):
        return CashbookService.record_transaction(tx_type=validated_data.pop('type'), **validated_data)

    class Meta:
        model = CashTransaction
        fields = '__all__'
        read_only_fields = ['id', 'business', 'balance_after', 'created_by', 'created_at', 'updated_at']
