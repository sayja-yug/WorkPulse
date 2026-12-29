"""Serializers for the accounts app."""
from django.contrib.auth.models import update_last_login
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainSerializer
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken

from .models import Invitation, Permission, Role, RolePermission, User, UserRole


class UserSerializer(serializers.ModelSerializer):
    """Serializer for user details."""
    full_name = serializers.ReadOnlyField()
    role = serializers.SerializerMethodField()
    branch_id = serializers.CharField(read_only=True, allow_null=True)
    branch_name = serializers.CharField(read_only=True, allow_null=True)
    assigned_branch = serializers.SerializerMethodField()

    def get_role(self, obj):
        from .services import PermissionService
        if obj.is_superuser:
            return 'SUPER_ADMIN'
        if 'roles' in self.context:
            return next(iter(self.context['roles']), 'EMPLOYEE')
        if obj.active_business_id:
            roles = PermissionService.get_user_roles(obj, obj.active_business)
            if roles:
                return roles[0]
        return 'EMPLOYEE'

    def get_assigned_branch(self, obj):
        from .services import PermissionService
        if 'assigned_branch' in self.context:
            return self.context['assigned_branch']
        if not obj.active_business_id:
            return None
        return PermissionService.get_assigned_branch(obj, obj.active_business)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if 'active_business_id' in self.context:
            data['active_business'] = self.context['active_business_id']
        branch = data['assigned_branch']
        data['branch_id'] = branch['id'] if branch else None
        data['branch_name'] = branch['name'] if branch else None
        return data

    class Meta:
        model = User
        fields = [
            'id', 'email', 'phone', 'first_name', 'last_name', 'full_name',
            'avatar', 'is_active', 'is_superuser', 'email_verified', 'phone_verified',
            'active_business', 'date_joined', 'last_login', 'role',
            'branch_id', 'branch_name', 'assigned_branch',
        ]
        read_only_fields = ['id', 'email', 'is_active', 'is_superuser', 'email_verified', 'phone_verified', 'date_joined', 'last_login', 'role', 'branch_id', 'branch_name', 'assigned_branch']


class UserUpdateSerializer(serializers.ModelSerializer):
    """Serializer for profile updates."""

    class Meta:
        model = User
        fields = ['first_name', 'last_name', 'phone', 'avatar']


class ChangePasswordSerializer(serializers.Serializer):
    """Serializer for password change."""
    old_password = serializers.CharField(required=True)
    new_password = serializers.CharField(required=True, min_length=8, validators=[validate_password])
    new_password_confirm = serializers.CharField(required=True)

    def validate(self, data):
        if data['new_password'] != data['new_password_confirm']:
            raise serializers.ValidationError({'new_password_confirm': 'Passwords do not match.'})
        return data

    def validate_old_password(self, value):
        user = self.context['request'].user
        if not user.check_password(value):
            raise serializers.ValidationError('Current password is incorrect.')
        return value


class ForgotPasswordSerializer(serializers.Serializer):
    """Serializer for forgot password request."""
    email = serializers.EmailField()


class ResetPasswordSerializer(serializers.Serializer):
    """Serializer for password reset."""
    token = serializers.CharField()
    new_password = serializers.CharField(min_length=8, validators=[validate_password])
    new_password_confirm = serializers.CharField()

    def validate(self, data):
        if data['new_password'] != data['new_password_confirm']:
            raise serializers.ValidationError({'new_password_confirm': 'Passwords do not match.'})
        return data


class CustomTokenObtainPairSerializer(TokenObtainSerializer):
    """Custom JWT token serializer that validates company tenancy and attaches user info."""
    token_class = RefreshToken
    business_id = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        # Add custom claims
        token['email'] = user.email
        token['first_name'] = user.first_name
        token['last_name'] = user.last_name
        token['is_superuser'] = user.is_superuser
        if user.active_business_id:
            token['active_business_id'] = str(user.active_business_id)
        return token

    def validate_business_id(self, value):
        if not value or value == 'PLATFORM_ADMIN':
            return value
        return serializers.UUIDField().run_validation(value)

    def validate(self, attrs):
        from .session import session_data

        business_id = attrs.pop('business_id', None)
        # Use Simple JWT authentication, but issue credentials only after
        # validating the requested company and resolving its current grants.
        super().validate(attrs)
        user = self.user
        session = session_data(user, business_id, login=True)
        if user.active_business_id != session['active_business_id']:
            user.active_business_id = session['active_business_id']
            user.save(update_fields=['active_business'])
        refresh = self.get_token(user)
        if api_settings.UPDATE_LAST_LOGIN:
            update_last_login(None, user)
            session['user']['last_login'] = user.last_login

        data = {'refresh': str(refresh), 'access': str(refresh.access_token), 'user': session['user']}
        if user.active_business_id:
            data['active_business_id'] = str(user.active_business_id)
        request = self.context.get('request')
        if request and request.query_params.get('include') == 'session':
            data.update(session)
        return data


class PermissionSerializer(serializers.ModelSerializer):
    """Serializer for permission details."""

    class Meta:
        model = Permission
        fields = ['id', 'name', 'code', 'module', 'description', 'scope_type']
        read_only_fields = ['id']


class RoleSerializer(serializers.ModelSerializer):
    """Serializer for role details."""
    permissions = PermissionSerializer(many=True, read_only=True)
    permission_ids = serializers.ListField(
        child=serializers.UUIDField(),
        write_only=True,
        required=False,
    )

    class Meta:
        model = Role
        fields = [
            'id', 'name', 'code', 'description', 'business',
            'is_system', 'is_active', 'permissions', 'permission_ids',
        ]
        read_only_fields = ['id', 'is_system', 'business']


class RoleListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for role lists."""

    class Meta:
        model = Role
        fields = ['id', 'name', 'code', 'description', 'is_system', 'is_active']


class UserRoleSerializer(serializers.ModelSerializer):
    """Serializer for user role assignments."""
    role_name = serializers.CharField(source='role.name', read_only=True)
    role_code = serializers.CharField(source='role.code', read_only=True)
    business_name = serializers.CharField(source='business.name', read_only=True)

    class Meta:
        model = UserRole
        fields = [
            'id', 'user', 'role', 'role_name', 'role_code',
            'business', 'business_name', 'branch',
        ]
        read_only_fields = ['id']


class UserRoleAssignSerializer(serializers.Serializer):
    """Serializer for assigning a role to a user."""
    user_id = serializers.UUIDField()
    role_id = serializers.UUIDField()
    branch_id = serializers.UUIDField(required=False, allow_null=True)


class InvitationSerializer(serializers.ModelSerializer):
    """Serializer for business invitations."""
    invited_by_name = serializers.CharField(source='invited_by.full_name', read_only=True)
    business_name = serializers.CharField(source='business.name', read_only=True)
    role_name = serializers.CharField(source='role.name', read_only=True)

    class Meta:
        model = Invitation
        fields = [
            'id', 'business', 'business_name', 'email', 'phone',
            'first_name', 'last_name', 'role', 'role_name',
            'branch', 'department', 'invited_by', 'invited_by_name',
            'status', 'expires_at', 'accepted_at', 'message', 'created_at',
        ]
        read_only_fields = [
            'id', 'invited_by', 'token', 'status', 'expires_at',
            'accepted_at', 'created_at',
        ]


class InvitationCreateSerializer(serializers.Serializer):
    """Serializer for creating invitations."""
    email = serializers.EmailField()
    phone = serializers.CharField(required=False, allow_blank=True, default='')
    first_name = serializers.CharField(required=False, allow_blank=True, default='')
    last_name = serializers.CharField(required=False, allow_blank=True, default='')
    role_id = serializers.UUIDField()
    branch_id = serializers.UUIDField(required=False, allow_null=True)
    department_id = serializers.UUIDField(required=False, allow_null=True)
    message = serializers.CharField(required=False, allow_blank=True, default='')


class InvitationAcceptSerializer(serializers.Serializer):
    """Serializer for accepting an invitation."""
    token = serializers.CharField()
    password = serializers.CharField(min_length=8, validators=[validate_password])
    password_confirm = serializers.CharField()
    first_name = serializers.CharField(required=False)
    last_name = serializers.CharField(required=False, allow_blank=True)

    def validate(self, data):
        if data['password'] != data['password_confirm']:
            raise serializers.ValidationError({'password_confirm': 'Passwords do not match.'})
        return data


class SwitchBusinessSerializer(serializers.Serializer):
    """Serializer for switching active business."""
    business_id = serializers.UUIDField()

