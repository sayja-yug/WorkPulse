from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from rest_framework import serializers
from .models import Business, BusinessMembership


def employee_prefix(value):
    if not isinstance(value, str) or not (value.isascii() and value.isalnum() and len(value) <= 12):
        raise serializers.ValidationError('Use 1-12 letters or digits.')
    return value.upper()


def merge_settings(current, patch):
    if not isinstance(patch, dict):
        raise serializers.ValidationError('Provide a settings object.')
    result = current.copy() if isinstance(current, dict) else {}
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            value = merge_settings(result[key], value)
        result[key] = value
    return result


class CompanyFields(serializers.ModelSerializer):
    def validate_timezone(self, value):
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise serializers.ValidationError('Choose a valid time zone such as Asia/Kolkata.')
        return value

    def validate_working_days(self, value):
        days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
        valid = days + [day[:3] for day in days]
        if not isinstance(value, list) or not value or any(day not in valid for day in value):
            raise serializers.ValidationError('Select one or more weekdays.')
        codes = [day[:3] for day in value]
        if len(codes) != len(set(codes)):
            raise serializers.ValidationError('Select each weekday once.')
        return codes


class BusinessSerializer(CompanyFields):
    def validate_settings(self, value):
        current = self.instance.settings if self.instance and isinstance(self.instance.settings, dict) else {}
        if isinstance(value, dict) and 'payroll_policy' in value and (
            'payroll_policy' not in current or value['payroll_policy'] != current['payroll_policy']
        ):
            raise serializers.ValidationError('Use the payroll policy endpoint to change payroll rules.')
        merged = merge_settings(current, value)
        if 'employee_code_prefix' in value:
            merged['employee_code_prefix'] = employee_prefix(value['employee_code_prefix'])
        return merged

    subscription = serializers.SerializerMethodField()
    total_employees = serializers.SerializerMethodField()
    active_employees = serializers.SerializerMethodField()
    owner_name = serializers.SerializerMethodField()
    owner_email = serializers.SerializerMethodField()

    class Meta:
        model = Business
        fields = [
            'id', 'name', 'slug', 'logo', 'address', 'city', 'state',
            'country', 'zip_code', 'phone', 'email', 'website',
            'timezone', 'currency', 'working_days', 'settings',
            'is_active', 'created_at', 'updated_at',
            'subscription', 'total_employees', 'active_employees',
            'owner_name', 'owner_email'
        ]
        read_only_fields = ['id', 'slug', 'is_active', 'created_at', 'updated_at']

    def get_subscription(self, obj) -> dict | None:
        sub = getattr(obj, 'subscription', None)
        if not sub or not sub.plan:
            return None
        return {
            'plan_name': sub.plan.name,
            'plan_code': sub.plan.code,
            'status': sub.status,
            'billing_cycle': sub.billing_cycle,
            'current_period_end': sub.current_period_end,
            'monthly_price': float(sub.plan.monthly_price),
        }

    def get_total_employees(self, obj) -> int:
        if hasattr(obj, 'total_emp_count'):
            return obj.total_emp_count
        return obj.employees.count()

    def get_active_employees(self, obj) -> int:
        if hasattr(obj, 'active_emp_count'):
            return obj.active_emp_count
        return obj.employees.filter(status='ACTIVE').count()

    def _get_owner_membership(self, obj):
        prefetched = getattr(obj, 'owner_memberships', None)
        if prefetched is not None:
            return prefetched[0] if prefetched else None
        return obj.memberships.filter(is_owner=True).select_related('user').first()

    def get_owner_name(self, obj) -> str | None:
        owner_membership = self._get_owner_membership(obj)
        return owner_membership.user.full_name if owner_membership and owner_membership.user else ''

    def get_owner_email(self, obj) -> str | None:
        owner_membership = self._get_owner_membership(obj)
        return owner_membership.user.email if owner_membership and owner_membership.user else ''


class BusinessListSerializer(serializers.ModelSerializer):
    plan_name = serializers.SerializerMethodField()
    plan_code = serializers.SerializerMethodField()
    plan_price = serializers.SerializerMethodField()
    subscription_status = serializers.SerializerMethodField()
    billing_cycle = serializers.SerializerMethodField()
    current_period_end = serializers.SerializerMethodField()
    total_employees = serializers.SerializerMethodField()
    active_employees = serializers.SerializerMethodField()
    owner_name = serializers.SerializerMethodField()
    owner_email = serializers.SerializerMethodField()

    class Meta:
        model = Business
        fields = [
            'id', 'name', 'slug', 'logo', 'city', 'state', 'country', 'currency', 'timezone',
            'is_active', 'created_at', 'plan_name', 'plan_code', 'plan_price',
            'subscription_status', 'billing_cycle', 'current_period_end',
            'total_employees', 'active_employees', 'owner_name', 'owner_email'
        ]

    def get_plan_name(self, obj) -> str | None:
        sub = getattr(obj, 'subscription', None)
        return sub.plan.name if sub and sub.plan else None

    def get_plan_code(self, obj) -> str | None:
        sub = getattr(obj, 'subscription', None)
        return sub.plan.code if sub and sub.plan else None

    def get_plan_price(self, obj) -> float | None:
        sub = getattr(obj, 'subscription', None)
        if not sub:
            return None
        if sub.billing_cycle == 'ANNUAL':
            return float(sub.plan.annual_price or sub.plan.monthly_price * 12)
        return float(sub.plan.monthly_price)

    def get_subscription_status(self, obj) -> str | None:
        sub = getattr(obj, 'subscription', None)
        return sub.status if sub else None

    def get_billing_cycle(self, obj) -> str | None:
        sub = getattr(obj, 'subscription', None)
        return sub.billing_cycle if sub else None

    def get_current_period_end(self, obj) -> str | None:
        sub = getattr(obj, 'subscription', None)
        return sub.current_period_end if sub else None

    def get_total_employees(self, obj) -> int:
        if hasattr(obj, 'total_emp_count'):
            return obj.total_emp_count
        return obj.employees.count()

    def get_active_employees(self, obj) -> int:
        if hasattr(obj, 'active_emp_count'):
            return obj.active_emp_count
        return obj.employees.filter(status='ACTIVE').count()

    def _get_owner_membership(self, obj):
        prefetched = getattr(obj, 'owner_memberships', None)
        if prefetched is not None:
            return prefetched[0] if prefetched else None
        return obj.memberships.filter(is_owner=True).select_related('user').first()

    def get_owner_name(self, obj) -> str | None:
        owner_membership = self._get_owner_membership(obj)
        return owner_membership.user.full_name if owner_membership and owner_membership.user else ''

    def get_owner_email(self, obj) -> str | None:
        owner_membership = self._get_owner_membership(obj)
        return owner_membership.user.email if owner_membership and owner_membership.user else ''


class BusinessCreateSerializer(CompanyFields):
    class Meta:
        model = Business
        fields = [
            'name', 'address', 'city', 'state', 'country', 'zip_code',
            'phone', 'email', 'website', 'timezone', 'currency', 'working_days'
        ]


class BusinessMembershipSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source='user.email', read_only=True)
    user_name = serializers.CharField(source='user.full_name', read_only=True)

    class Meta:
        model = BusinessMembership
        fields = ['id', 'user', 'user_email', 'user_name', 'business', 'is_owner', 'is_active', 'joined_at']
        read_only_fields = ['id', 'joined_at']

