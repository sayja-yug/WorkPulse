from django.db.models import Prefetch
from rest_framework import serializers
from .models import Branch, Department, Designation


class CompanyCodeSerializer(serializers.ModelSerializer):
    def validate(self, attrs):
        field = 'code' if 'code' in self.fields else 'name'
        if field in attrs:
            rows = self.Meta.model.objects.filter(business=self.context['request'].business)
            if self.instance:
                rows = rows.exclude(pk=self.instance.pk)
            if rows.filter(**{field + '__iexact': attrs[field]}).exists():
                raise serializers.ValidationError({field: f'This {field} is already used in this company.'})
        return attrs


def manager_assignments(business_id):
    from apps.accounts.models import UserRole
    from apps.employees.models import Employee
    profiles = Employee.objects.filter(business_id=business_id).select_related('designation').order_by('pk')
    return UserRole.objects.filter(
        business_id=business_id, role__code='BRANCH_MANAGER', role__is_active=True, user__is_active=True,
    ).select_related('user').prefetch_related(
        Prefetch('user__employee_profiles', queryset=profiles, to_attr='company_profiles')
    ).order_by('pk')


class BranchSerializer(CompanyCodeSerializer):
    def validate(self, attrs):
        attrs = super().validate(attrs)
        if 'latitude' in attrs or 'longitude' in attrs:
            lat = attrs.get('latitude', getattr(self.instance, 'latitude', None))
            lon = attrs.get('longitude', getattr(self.instance, 'longitude', None))
            if (lat is None) != (lon is None):
                raise serializers.ValidationError({'latitude': 'Provide or clear both coordinates together.'})
            if lat is not None and not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise serializers.ValidationError({'latitude': 'Use latitude within +/-90 and longitude within +/-180.'})
        return attrs

    geofence_radius = serializers.IntegerField(min_value=1, max_value=2147483647, required=False)
    manager = serializers.SerializerMethodField()
    manager_name = serializers.SerializerMethodField()
    manager_email = serializers.SerializerMethodField()
    manager_id = serializers.UUIDField(write_only=True, required=False, allow_null=True)
    employee_count = serializers.SerializerMethodField()

    def get_manager(self, obj) -> dict | None:
        if not hasattr(obj, 'branch_managers'):
            obj.branch_managers = list(manager_assignments(obj.business_id).filter(branch=obj)[:1])
        if not obj.branch_managers:
            return None
        ur = obj.branch_managers[0]
        profiles = ur.user.company_profiles
        emp = profiles[0] if profiles else None
        return {
            'user_id': str(ur.user.id),
            'employee_id': str(emp.id) if emp else None,
            'employee_code': emp.employee_code if emp else None,
            'name': ur.user.full_name or ur.user.email,
            'email': ur.user.email,
            'phone': ur.user.phone or (emp.phone if emp else ''),
            'designation': emp.designation.name if (emp and emp.designation) else 'Branch Manager',
        }

    def get_manager_name(self, obj) -> str | None:
        mgr = self.get_manager(obj)
        return mgr['name'] if mgr else 'Unassigned'

    def get_manager_email(self, obj) -> str | None:
        mgr = self.get_manager(obj)
        return mgr['email'] if mgr else ''

    def get_employee_count(self, obj) -> int:
        if hasattr(obj, 'staff_count'):
            return obj.staff_count
        return obj.employees.filter(business_id=obj.business_id).count()

    class Meta:
        model = Branch
        fields = [
            'id', 'business', 'name', 'code', 'address', 'city', 'state',
            'country', 'latitude', 'longitude', 'geofence_radius',
            'is_head_office', 'is_active', 'created_at', 'updated_at',
            'manager', 'manager_id', 'manager_name', 'manager_email', 'employee_count',
        ]
        read_only_fields = ['id', 'business', 'created_at', 'updated_at', 'manager', 'manager_name', 'manager_email', 'employee_count']


class DepartmentSerializer(CompanyCodeSerializer):
    head_name = serializers.CharField(source='head.full_name', read_only=True)

    def validate_head(self, user):
        if user and (not user.is_active or not user.business_memberships.filter(
            business=self.context['request'].business, is_active=True
        ).exists()):
            raise serializers.ValidationError('Select a member of this company.')
        return user

    class Meta:
        model = Department
        fields = [
            'id', 'business', 'name', 'code', 'description', 'head',
            'head_name', 'is_active', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'business', 'created_at', 'updated_at']


class DesignationSerializer(CompanyCodeSerializer):
    level = serializers.IntegerField(min_value=1, max_value=2147483647, required=False)

    class Meta:
        model = Designation
        fields = [
            'id', 'business', 'name', 'level', 'description',
            'is_active', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'business', 'created_at', 'updated_at']

