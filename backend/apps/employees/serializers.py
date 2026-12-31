from datetime import datetime

from django.utils import timezone
from rest_framework import serializers

from common.query import PageQuery
from .models import Employee, EmployeeDocument, EmploymentHistory
from .services import business_today, completed_tenure


class EmployeeSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True)
    designation_name = serializers.CharField(source='designation.name', read_only=True)
    age = serializers.SerializerMethodField()
    base_salary = serializers.SerializerMethodField()
    tenure = serializers.SerializerMethodField()

    def get_tenure(self, obj) -> str:
        return completed_tenure(obj.joining_date, obj.deactivated_on or business_today(obj.business))

    def validate(self, attrs):
        attrs = super().validate(attrs)
        request = self.context['request']
        business = request.business
        if 'employee_code' in attrs:
            code = attrs['employee_code']
            if self.instance and not code:
                raise serializers.ValidationError({'employee_code': 'Enter an employee ID.'})
            matches = Employee.objects.filter(business=business, employee_code__iexact=code)
            if self.instance:
                matches = matches.exclude(pk=self.instance.pk)
            if code and matches.exists():
                raise serializers.ValidationError({'employee_code': 'This ID is already used in this company.'})
        for field in ('branch', 'department', 'designation', 'reporting_manager'):
            obj = attrs.get(field)
            if obj and obj.business_id != business.id:
                raise serializers.ValidationError({field: 'Choose a record in the selected company.'})
        from apps.accounts.services import PermissionService
        if PermissionService.is_branch_scoped(request.user, business):
            branch_ids = PermissionService.get_accessible_branch_ids(request.user, business)
            if 'branch' not in attrs and not self.instance and branch_ids:
                from apps.branches.models import Branch
                attrs['branch'] = Branch.objects.get(pk=branch_ids[0], business=business)
            branch = attrs.get('branch', self.instance.branch if self.instance else None)
            manager = attrs.get('reporting_manager')
            if not branch or branch.pk not in branch_ids or (manager and manager.branch_id not in branch_ids):
                raise serializers.ValidationError({'branch': 'Choose an assigned branch.'})
        return attrs

    onboarding_progress = serializers.SerializerMethodField()
    bank_fields = ('bank_name', 'bank_account_number', 'bank_ifsc_code')

    def get_onboarding_progress(self, employee) -> dict[str, bool]:
        return {
            'phone': bool(employee.phone.strip()),
            'aadhaar': bool(employee.aadhaar_number.strip()),
            'bank': all(getattr(employee, key).strip() for key in self.bank_fields),
            'other': False,
        }

    def get_fields(self):
        from apps.accounts.services import PermissionService
        fields = super().get_fields()
        request = self.context.get('request')
        business = getattr(request, 'business', None)
        if not business or not PermissionService.has_permissions(request.user, business, ['employee.view_bank']):
            for key in self.bank_fields:
                fields.pop(key, None)
        return fields

    def to_internal_value(self, data):
        from rest_framework.exceptions import PermissionDenied
        if any(key in data and key not in self.fields for key in self.bank_fields):
            raise PermissionDenied('Bank details require permission to access employee banking information.')
        return super().to_internal_value(data)

    def get_base_salary(self, obj) -> float | None:
        struct = obj.salary_structures.filter(is_current=True).first()
        return float(struct.base_salary) if struct else None

    def get_age(self, obj) -> int | None:
        if obj.date_of_birth:
            today = timezone.now().date()
            dob = obj.date_of_birth
            return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
        return None

    def validate_date_of_birth(self, value):
        if value:
            today = timezone.now().date()
            if value > today:
                raise serializers.ValidationError("Date of birth cannot be in the future.")
            age = today.year - value.year - ((today.month, today.day) < (value.month, value.day))
            if age < 18:
                raise serializers.ValidationError(
                    f"Candidate is {age} years old. Employing workers under 18 years of age is illegal under labor laws."
                )
        return value

    is_branch_manager = serializers.SerializerMethodField()
    managed_branch_id = serializers.SerializerMethodField()
    managed_branch_name = serializers.SerializerMethodField()

    def get_is_branch_manager(self, obj) -> bool:
        if not obj.user:
            return False
        from apps.accounts.models import UserRole
        return UserRole.objects.filter(
            user=obj.user,
            business=obj.business,
            role__code='BRANCH_MANAGER'
        ).exists()

    def get_managed_branch_id(self, obj) -> str | None:
        if not obj.user:
            return None
        from apps.accounts.models import UserRole
        ur = UserRole.objects.filter(
            user=obj.user,
            business=obj.business,
            role__code='BRANCH_MANAGER',
            branch__isnull=False
        ).first()
        return str(ur.branch_id) if ur else None

    def get_managed_branch_name(self, obj) -> str | None:
        if not obj.user:
            return None
        from apps.accounts.models import UserRole
        ur = UserRole.objects.filter(
            user=obj.user,
            business=obj.business,
            role__code='BRANCH_MANAGER',
            branch__isnull=False
        ).select_related('branch').first()
        return ur.branch.name if ur and ur.branch else None

    class Meta:
        model = Employee
        fields = [
            'id', 'business', 'user', 'employee_code', 'first_name', 'last_name',
            'full_name', 'email', 'phone', 'branch', 'branch_name',
            'department', 'department_name', 'designation', 'designation_name',
            'employment_type', 'salary_type', 'base_salary', 'joining_date', 'probation_end_date',
            'reporting_manager', 'date_of_birth', 'age', 'gender', 'blood_group',
            'emergency_contact_name', 'emergency_contact_phone', 'address',
            'city', 'state', 'country', 'zip_code', 'bank_name',
            'bank_account_number', 'bank_ifsc_code', 'pan_number', 'onboarding_progress',
            'aadhaar_number', 'is_field_employee', 'status', 'created_at', 'updated_at',
            'is_branch_manager', 'managed_branch_id', 'managed_branch_name',
            'deactivated_on', 'deactivated_by_name', 'tenure',
        ]
        read_only_fields = ['id', 'business', 'user', 'age', 'base_salary', 'created_at', 'updated_at']
        extra_kwargs = {
            'employee_code': {'required': False, 'allow_blank': True},
        }


class EmployeeListQuery(PageQuery):
    status = serializers.CharField(required=False, allow_blank=True, max_length=32)
    branch = serializers.UUIDField(required=False)
    is_field_employee = serializers.BooleanField(required=False)

    def validate_status(self, value):
        value = value.upper()
        if value and value not in (*Employee.Status.values, 'INACTIVE_3_DAYS', 'DEACTIVATED', 'RESIGNED'):
            raise serializers.ValidationError('Unknown employee status.')
        return value


class EmployeeListSerializer(serializers.ModelSerializer):
    avatar = serializers.ImageField(source='user.avatar', read_only=True, allow_null=True)
    full_name = serializers.CharField(read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True)
    designation_name = serializers.CharField(source='designation.name', read_only=True)
    is_punched_in = serializers.SerializerMethodField()
    check_in_time = serializers.SerializerMethodField()
    duty_status = serializers.SerializerMethodField()
    last_punch_date = serializers.SerializerMethodField()
    unpunched_days = serializers.SerializerMethodField()
    age = serializers.SerializerMethodField()
    base_salary = serializers.SerializerMethodField()
    is_branch_manager = serializers.SerializerMethodField()
    managed_branch_id = serializers.SerializerMethodField()
    managed_branch_name = serializers.SerializerMethodField()

    def _manager_roles(self, obj):
        if not obj.user_id:
            return []
        if hasattr(obj.user, 'manager_roles'):
            return obj.user.manager_roles
        if not hasattr(obj, '_manager_roles'):
            obj._manager_roles = list(obj.user.user_roles.filter(
                business=obj.business, role__code='BRANCH_MANAGER').select_related('branch'))
        return obj._manager_roles

    def get_is_branch_manager(self, obj) -> bool:
        return bool(self._manager_roles(obj))

    def get_managed_branch_id(self, obj) -> str | None:
        return next((str(r.branch_id) for r in self._manager_roles(obj) if r.branch_id), None)

    def get_managed_branch_name(self, obj) -> str | None:
        return next((r.branch.name for r in self._manager_roles(obj) if r.branch_id), None)

    def get_base_salary(self, obj) -> float | None:
        if hasattr(obj, 'list_salary'):
            return float(obj.list_salary) if obj.list_salary is not None else None
        struct = obj.salary_structures.filter(is_current=True).first()
        return float(struct.base_salary) if struct else None

    def get_age(self, obj) -> int | None:
        if obj.date_of_birth:
            today = business_today(obj.business)
            dob = obj.date_of_birth
            return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
        return None

    def _get_today_record(self, obj):
        if hasattr(obj, 'today_punches'):
            return obj.today_punches[0] if obj.today_punches else None
        if not hasattr(obj, '_cached_today_record'):
            today = business_today(obj.business)
            from apps.attendance.models import AttendanceRecord
            obj._cached_today_record = AttendanceRecord.objects.filter(employee=obj, date=today).first()
        return obj._cached_today_record

    def get_is_punched_in(self, obj) -> bool:
        rec = self._get_today_record(obj)
        return bool(rec and rec.check_in and not rec.check_out)

    def get_check_in_time(self, obj) -> datetime | None:
        rec = self._get_today_record(obj)
        return rec.check_in if rec else None

    def get_duty_status(self, obj) -> str:
        if obj.status in ('INACTIVE', 'TERMINATED', 'RESIGNED', 'ABSCONDING'):
            return obj.status
        unpunched = self.get_unpunched_days(obj)
        if unpunched >= 3:
            return 'INACTIVE'
        return 'ACTIVE'

    def _get_last_punch_date(self, obj):
        if hasattr(obj, 'list_last_punch'):
            return str(obj.list_last_punch) if obj.list_last_punch else None
        if not hasattr(obj, '_cached_last_punch'):
            from apps.attendance.models import AttendanceRecord
            last_rec = AttendanceRecord.objects.filter(employee=obj, check_in__isnull=False, date__lte=business_today(obj.business)).order_by('-date').first()
            obj._cached_last_punch = str(last_rec.date) if last_rec else None
        return obj._cached_last_punch

    def get_last_punch_date(self, obj) -> str | None:
        return self._get_last_punch_date(obj)

    def get_unpunched_days(self, obj) -> int:
        from datetime import date
        today = business_today(obj.business)
        last_date = self._get_last_punch_date(obj)
        if last_date:
            try:
                d = date.fromisoformat(last_date)
                return max(0, (today - d).days)
            except Exception:
                pass
        if obj.joining_date:
            return max(0, (today - obj.joining_date).days)
        return 0

    class Meta:
        model = Employee
        fields = [
            'id', 'avatar', 'employee_code', 'first_name', 'last_name', 'full_name',
            'email', 'phone', 'branch', 'branch_name', 'department', 'department_name',
            'designation', 'designation_name', 'employment_type', 'salary_type', 'base_salary',
            'status', 'duty_status', 'is_punched_in', 'check_in_time',
            'last_punch_date', 'unpunched_days', 'date_of_birth', 'age',
            'joining_date', 'emergency_contact_name', 'emergency_contact_phone',
            'address', 'city', 'is_branch_manager', 'managed_branch_id', 'managed_branch_name',
            'deactivated_on', 'deactivated_by_name',
        ]


class EmployeeDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeDocument
        fields = '__all__'
        read_only_fields = ['id', 'uploaded_by', 'created_at', 'updated_at']

    def validate_file(self, value):
        from common.uploads import validate_uploaded_file
        return validate_uploaded_file(value)


class EmploymentHistorySerializer(serializers.ModelSerializer):
    changed_by_name = serializers.CharField(source='changed_by.full_name', read_only=True)

    class Meta:
        model = EmploymentHistory
        fields = '__all__'
        read_only_fields = ['id', 'created_at', 'updated_at']

