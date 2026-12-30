"""Owner-only onboarding. The caller's session always stays with the owner."""
from django.contrib.auth.password_validation import validate_password
from django.db import IntegrityError, transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from django.db.models import Q
from rest_framework import permissions, serializers, views
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.branches.models import Branch
from apps.businesses.models import BusinessMembership
from apps.employees.models import Employee
from apps.employees.services import EmployeeService, business_today
from common.permissions import HasPermission, resolve_business
from .models import Role, User, UserRole
from .services import PermissionService


def require_owner(user, business, *, lock=False):
    owners = BusinessMembership.objects.filter(
        business=business, business__is_active=True, user=user, user__is_active=True,
        is_active=True, is_owner=True,
    )
    if lock:
        owners = owners.select_for_update()
    if not owners.exists():
        raise PermissionDenied('Only the active company owner can create accounts.')


class ActiveOwner(permissions.BasePermission):
    def has_permission(self, request, view):
        business = getattr(request, 'business', None) or resolve_business(request)
        if not business:
            return False
        require_owner(request.user, business)
        return True


def staff_roles(business):
    return Role.objects.filter(
        Q(is_system=True, business__isnull=True) | Q(is_system=False, business=business),
        is_active=True,
    ).exclude(code__in=['SUPER_ADMIN', 'SUPPORT_ADMIN', 'BILLING_ADMIN', 'BUSINESS_OWNER'])


def unlinked(business):
    return Employee.objects.filter(business=business, user__isnull=True, status=Employee.Status.ACTIVE)


class StaffInput(serializers.Serializer):
    employee_id = serializers.UUIDField(required=False)
    first_name = serializers.CharField(max_length=150)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True, default='')
    email = serializers.EmailField(max_length=254)
    role_id = serializers.UUIDField()
    branch_id = serializers.UUIDField()
    password = serializers.CharField(write_only=True, min_length=12, max_length=128, trim_whitespace=False)
    password_confirm = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, data):
        if data['password'] != data.pop('password_confirm'):
            raise serializers.ValidationError({'password_confirm': 'Passwords must match.'})
        data['email'] = data['email'].lower()
        validate_password(data['password'], User(email=data['email'], first_name=data['first_name'],
                                                 last_name=data['last_name']))
        return data


@transaction.atomic
def provision(actor, business, data):
    require_owner(actor, business, lock=True)
    role = staff_roles(business).filter(pk=data['role_id']).first()
    if not role or not PermissionService.can_delegate_role(actor, business, role):
        raise PermissionDenied('Choose a staff role available in this company.')
    branch = Branch.objects.filter(business=business, pk=data['branch_id'], is_active=True).first()
    if not branch:
        raise serializers.ValidationError({'branch_id': 'Select an active company branch.'})
    email = data['email']
    if User.objects.filter(email__iexact=email).exists():
        raise serializers.ValidationError({'email': 'This email is already in use.'})
    profile = None
    if data.get('employee_id'):
        profile = unlinked(business).select_for_update().filter(pk=data['employee_id']).first()
        if not profile or (profile.branch_id and profile.branch_id != branch.pk) or (
            profile.email and profile.email.lower() != email
        ):
            raise serializers.ValidationError('Employee details changed. Refresh and select the employee again.')
    elif Employee.objects.filter(business=business, email__iexact=email).exists():
        raise serializers.ValidationError({'email': 'Select the existing employee for this email.'})
    user = User.objects.create_user(
        email=email, password=data['password'], active_business=business,
        first_name=profile.first_name if profile else data['first_name'],
        last_name=profile.last_name if profile else data['last_name'],
    )
    BusinessMembership.objects.create(user=user, business=business, is_owner=False)
    UserRole.objects.create(user=user, role=role, business=business,
                            branch=None if role.code in ('HR_MANAGER', 'ACCOUNTANT', 'AUDITOR') else branch)
    if profile:
        profile.user, profile.email, profile.branch = user, email, branch
        profile.save(update_fields=['user', 'email', 'branch', 'updated_at'])
    else:
        profile = EmployeeService.create_employee(business, {
            'user': user, 'email': email, 'first_name': user.first_name, 'last_name': user.last_name,
            'branch': branch, 'joining_date': business_today(business),
            'is_field_employee': role.code == 'FIELD_EMPLOYEE',
        }, created_by=actor, send_invite=False)
    from apps.audit_logs.models import AuditLog
    AuditLog.objects.create(user=actor, business=business, action='CREATE_ACCOUNT',
                            resource_type='user', resource_id=user.pk,
                            metadata={'role': role.code, 'branch_id': str(branch.pk)})
    return {'email': email, 'employee_code': profile.employee_code, 'role': role.name, 'branch': branch.name}


class RegisterView(views.APIView):
    permission_classes = [permissions.IsAuthenticated, HasPermission, ActiveOwner]
    required_permissions = ['employee.create', 'role.assign']

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        business = request.business
        held = PermissionService.get_user_permissions(request.user, business)
        roles = staff_roles(business).prefetch_related('permissions').order_by('name')
        return Response({'success': True, 'data': {
            'roles': [{'id': r.pk, 'code': r.code, 'name': r.name, 'custom': not r.is_system}
                      for r in roles if all(p.code in held for p in r.permissions.all())],
            'branches': list(Branch.objects.filter(business=business, is_active=True)
                             .order_by('name').values('id', 'name')),
            'employees': list(unlinked(business).order_by('first_name').values(
                'id', 'employee_code', 'first_name', 'last_name', 'email', 'branch_id')),
        }})

    @extend_schema(request=StaffInput, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        form = StaffInput(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            result = provision(request.user, request.business, form.validated_data)
        except IntegrityError:
            raise serializers.ValidationError('Account details conflict with another record. Refresh and retry.')
        return Response({'success': True, 'data': result}, status=201)
