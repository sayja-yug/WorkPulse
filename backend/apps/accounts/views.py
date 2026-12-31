"""Views for the accounts app."""
import logging
from datetime import timedelta

from django.contrib.auth import update_session_auth_hash
from django.db import models, transaction
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, OpenApiParameter
from rest_framework import generics, permissions, serializers, status, views
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.settings import api_settings
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from common.mixins import PrivateListMixin, PrivateResponseMixin
from common.pagination import optional_data_page
from common.query import PageQuery
from common.schema import data_page, fields, obj, responses, success
from common.permissions import HasPermission, IsBusinessMember, IsBusinessOwner, resolve_business

from .models import Invitation, Permission, Role, User, UserRole
from .serializers import (
    ChangePasswordSerializer,
    CustomTokenObtainPairSerializer,
    ForgotPasswordSerializer,
    InvitationAcceptSerializer,
    InvitationCreateSerializer,
    InvitationSerializer,
    PermissionSerializer,
    ResetPasswordSerializer,
    RoleListSerializer,
    RoleSerializer,
    SwitchBusinessSerializer,
    UserRoleAssignSerializer,
    UserRoleSerializer,
    UserSerializer,
    UserUpdateSerializer,
)
from .services import AuthService, PermissionService
from .session import company_directory, session_data, workspace_grants
from .provisioning import ActiveOwner, require_owner

logger = logging.getLogger(__name__)


# ─── Authentication Views ───────────────────────────────────────────────

SESSION_OPTION = OpenApiParameter(
    name='include', type=str, enum=['session'],
    description='Include the active company, memberships, roles, permissions and assigned branch.',
)
SESSION_BRANCH = {**obj(**fields('string', 'id name city')), 'nullable': True}
SESSION_USER = obj(
    **fields('string', 'id email first_name last_name full_name role'),
    active_business={'type': 'string', 'nullable': True}, assigned_branch=SESSION_BRANCH,
)
WORKSPACE_FIELDS = {
    'active_business_id': {'type': 'string', 'nullable': True},
    'user': SESSION_USER, 'assigned_branch': SESSION_BRANCH,
    'roles': {'type': 'array', 'items': {'type': 'string'}},
    'permissions': {'type': 'array', 'items': {'type': 'string'}},
}
SESSION_FIELDS = {
    **WORKSPACE_FIELDS, 'mobile_api_version': {'type': 'integer'},
    'businesses': {'type': 'array', 'items': obj(
        **fields('string', 'id name city slug currency timezone'), is_owner={'type': 'boolean'},
    )},
}


class LoginView(PrivateResponseMixin, TokenObtainPairView):
    """Login with email and password, returns JWT tokens."""
    serializer_class = CustomTokenObtainPairSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth_login'

    @extend_schema(parameters=[SESSION_OPTION], responses=responses(success(obj(
        **fields('string', 'access refresh'), **SESSION_FIELDS,
    ))))
    @transaction.atomic
    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        AuthService.create_session(serializer.user, request)
        return Response({'success': True, 'data': serializer.validated_data})


class LogoutView(PrivateResponseMixin, views.APIView):
    """Sign out the current session. Repeated sign-outs are safe."""

    @extend_schema(request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        refresh = request.data.get('refresh') if isinstance(request.data, dict) else None
        if isinstance(refresh, str) and refresh:
            try:
                token = RefreshToken(refresh)
                if str(token.get(api_settings.USER_ID_CLAIM)) == str(request.user.pk):
                    token.blacklist()
            except TokenError:
                pass  # Already expired or revoked.
        return Response({'success': True, 'data': {'message': 'Logged out.'}})


class SessionRefreshView(PrivateResponseMixin, TokenRefreshView):
    """Keep rotated credentials out of response caches."""
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth_refresh'


class ForgotPasswordView(PrivateResponseMixin, views.APIView):
    """Request a password reset email without revealing account existence."""
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth_recovery'

    @extend_schema(request=ForgotPasswordSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        from .recovery import send_password_reset_email

        serializer = ForgotPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data['email'].strip()

        # Always return the exact same response to prevent account enumeration.
        user = User.objects.filter(email__iexact=email, is_active=True).first()
        if user:
            send_password_reset_email(user)
            logger.info('Password reset email dispatched.')

        return Response(
            {
                'success': True,
                'data': {'message': 'If the email exists, a reset link has been sent.'},
            },
            status=status.HTTP_200_OK,
        )


class ResetPasswordView(PrivateResponseMixin, views.APIView):
    """Reset password using a single-use, expiring reset token."""
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth_recovery'

    @extend_schema(request=ResetPasswordSerializer, responses=OpenApiTypes.OBJECT)
    @transaction.atomic
    def post(self, request):
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
        from .recovery import resolve_reset_user

        serializer = ResetPasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = resolve_reset_user(serializer.validated_data['token'], lock=True)
        if not user:
            return Response(
                {
                    'success': False,
                    'error': {
                        'code': 'VALIDATION_ERROR',
                        'message': 'This password reset link is invalid or has expired.',
                        'details': {'token': ['This password reset link is invalid or has expired.']},
                    },
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        user.set_password(serializer.validated_data['new_password'])
        user.save(update_fields=['password'])
        outstanding = list(OutstandingToken.objects.filter(user=user).only('id'))
        if outstanding:
            BlacklistedToken.objects.bulk_create(
                [BlacklistedToken(token=tok) for tok in outstanding],
                ignore_conflicts=True,
            )
        return Response(
            {'success': True, 'data': {'message': 'Password has been reset.'}},
            status=status.HTTP_200_OK,
        )


class ChangePasswordView(views.APIView):
    """Change password for the authenticated user."""

    @extend_schema(request=ChangePasswordSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)
        user = request.user
        user.set_password(serializer.validated_data['new_password'])
        user.save()
        update_session_auth_hash(request, user)
        return Response(
            {'success': True, 'data': {'message': 'Password changed successfully.'}},
            status=status.HTTP_200_OK,
        )


# ─── Profile Views ──────────────────────────────────────────────────────

class ProfileView(PrivateResponseMixin, views.APIView):
    """Get or update the current user's profile."""

    @extend_schema(parameters=[SESSION_OPTION], responses=responses(success({
        'anyOf': [SESSION_USER, obj(**SESSION_FIELDS)],
    })))
    def get(self, request):
        session = session_data(request.user, request.headers.get('X-Business-ID'))
        data = session if request.query_params.get('include') == 'session' else session['user']
        return Response({'success': True, 'data': data})


class VerifyAccountView(PrivateResponseMixin, views.APIView):
    """Verify the authenticated user's email/phone during onboarding."""

    @extend_schema(request=UserUpdateSerializer, responses=OpenApiTypes.OBJECT)
    def patch(self, request):
        serializer = UserUpdateSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response({'success': True, 'data': session_data(request.user, request.headers.get('X-Business-ID'))['user']})


class ProfileAvatarView(PrivateResponseMixin, views.APIView):
    """Upload user avatar."""
    parser_classes = [MultiPartParser]

    @extend_schema(request=OpenApiTypes.BINARY, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        if 'avatar' not in request.FILES:
            return Response(
                {'success': False, 'error': {'code': 'VALIDATION_ERROR', 'message': 'No avatar file provided.'}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        request.user.avatar = request.FILES['avatar']
        request.user.save(update_fields=['avatar'])
        return Response({'success': True, 'data': session_data(request.user, request.headers.get('X-Business-ID'))['user']})


class UserBusinessesView(PrivateResponseMixin, views.APIView):
    """List businesses the current user belongs to."""

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response({'success': True, 'data': company_directory(request.user)})


class SwitchBusinessView(PrivateResponseMixin, views.APIView):
    """Switch only to an active membership and return the new workspace context."""

    @extend_schema(request=SwitchBusinessSerializer, responses=responses(success(obj(
        **fields('string', 'business_id business_name'), **WORKSPACE_FIELDS,
    )), not_found=True))
    @transaction.atomic
    def post(self, request):
        from django.shortcuts import get_object_or_404
        from apps.businesses.models import BusinessMembership

        serializer = SwitchBusinessSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = get_object_or_404(
            BusinessMembership.objects.select_related('business').select_for_update(),
            user=request.user, business_id=serializer.validated_data['business_id'],
            is_active=True, business__is_active=True,
        )
        business = membership.business
        if request.user.active_business_id != business.pk:
            request.user.active_business = business
            request.user.save(update_fields=['active_business'])
        request.audit_business = business
        return Response({'success': True, 'data': {
            'business_id': str(business.pk), 'business_name': business.name,
            **workspace_grants(request.user, business),
        }})


class RoleListView(PrivateListMixin, generics.ListAPIView):
    """List roles available in the business."""
    serializer_class = RoleListSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    required_permissions = ['role.view']

    def get_queryset(self):
        business = getattr(self.request, 'business', None)
        if business:
            return Role.objects.filter(
                models.Q(is_system=True) | models.Q(business=business),
                is_active=True,
            ).order_by('is_system', 'name', 'pk')
        return Role.objects.filter(is_system=True, is_active=True).order_by('name', 'pk')


class RoleDetailView(PrivateResponseMixin, generics.RetrieveAPIView):
    """Get role details with permissions."""
    serializer_class = RoleSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    required_permissions = ['role.view']

    def get_queryset(self):
        return Role.objects.filter(models.Q(is_system=True) | models.Q(business=self.request.business), is_active=True)


class RoleCreateView(PrivateResponseMixin, generics.CreateAPIView):
    """Create a custom role for the business."""
    serializer_class = RoleSerializer
    required_permissions = ['role.create']
    permission_classes = [permissions.IsAuthenticated, HasPermission, IsBusinessOwner]

    @transaction.atomic
    def perform_create(self, serializer):
        business = self.request.business
        codes = {code for code, _ in Role.RoleCode.choices}
        code = serializer.validated_data['code'].upper()
        if code in codes or Role.objects.filter(business=business, code__iexact=code).exists():
            raise serializers.ValidationError({'code': 'Choose a distinct custom role code.'})
        requested = set(serializer.validated_data.pop('permission_ids', []))
        allowed = PermissionService.tenant_permissions().filter(
            code__in=PermissionService.get_user_permissions(self.request.user, business), id__in=requested
        )
        if allowed.count() != len(requested):
            raise PermissionDenied('Only permissions held in this company can be delegated.')
        role = serializer.save(business=business, is_system=False, code=code)
        role.permissions.set(allowed)


def validate_assignment(user, business, role, branch_id):
    from apps.branches.models import Branch
    if not PermissionService.can_delegate_role(user, business, role):
        raise PermissionDenied('This role exceeds your delegation permissions.')
    if role.is_system and role.code == 'BRANCH_MANAGER' and not branch_id:
        raise serializers.ValidationError({'branch_id': 'Select a branch for the branch manager.'})
    if branch_id and not Branch.objects.filter(business=business, id=branch_id, is_active=True).exists():
        raise serializers.ValidationError({'branch_id': 'Choose a branch in this company.'})
    if not user.is_superuser and PermissionService.get_user_scope(user, business) != 'BUSINESS':
        if not branch_id or branch_id not in PermissionService.get_accessible_branch_ids(user, business):
            raise PermissionDenied('Choose an assigned branch.')
        if role.is_system and role.code not in ['BRANCH_MANAGER', 'EMPLOYEE', 'FIELD_EMPLOYEE']:
            raise PermissionDenied('Choose a role scoped to this branch.')


class MemberGrantInput(serializers.Serializer):
    user_id = serializers.UUIDField()
    permissions = serializers.ListField(child=serializers.CharField(max_length=100))


class MemberGrantsView(PrivateResponseMixin, views.APIView):
    permission_classes = [permissions.IsAuthenticated, HasPermission, IsBusinessOwner]
    required_permissions = ['role.assign']

    def members(self, request):
        from apps.businesses.models import BusinessMembership
        protected = UserRole.objects.filter(role__is_system=True, role__is_active=True).filter(
            models.Q(role__code__in=['SUPER_ADMIN', 'SUPPORT_ADMIN', 'BILLING_ADMIN']) |
            models.Q(business=request.business, role__code='BUSINESS_OWNER')
        )
        return BusinessMembership.objects.filter(
            business=request.business, is_active=True, is_owner=False, user__is_active=True,
            user__is_superuser=False,
        ).exclude(user=request.user).exclude(user_id__in=protected.values('user_id')).select_related(
            'user'
        ).order_by('user__first_name', 'user__email', 'pk')

    @extend_schema(parameters=[PageQuery], responses=responses(data_page(obj(
        **fields('string', 'id name email'), permissions={'type': 'array', 'items': {'type': 'string'}},
    )), paginated=True))
    def get(self, request):
        members, meta = optional_data_page(request, self.members(request))
        allowed = set(PermissionService.tenant_permissions().filter(
            code__in=PermissionService.get_user_permissions(request.user, request.business)
        ).values_list('code', flat=True))
        inherited = {m.user_id: set() for m in members if m.granted_permissions is None}
        grants = UserRole.objects.filter(
            business=request.business, user_id__in=inherited.keys(), role__is_active=True,
            role__permissions__code__in=allowed,
        ).values_list('user_id', 'role__permissions__code')
        for user_id, code in grants:
            inherited[user_id].add(code)
        return Response({**meta, 'data': [{
            'id': str(member.user_id), 'name': member.user.full_name or member.user.email,
            'email': member.user.email,
            'permissions': sorted(inherited[member.user_id] if member.granted_permissions is None
                                  else set(member.granted_permissions) & allowed),
        } for member in members]})

    @extend_schema(request=MemberGrantInput, responses=responses(obj(
        data=obj(permissions={'type': 'array', 'items': {'type': 'string'}})
    ), not_found=True))
    @transaction.atomic
    def patch(self, request):
        from django.shortcuts import get_object_or_404
        payload = MemberGrantInput(data=request.data)
        payload.is_valid(raise_exception=True)
        member = get_object_or_404(self.members(request).select_for_update(), user_id=payload.validated_data['user_id'])
        codes = payload.validated_data['permissions']
        allowed = set(PermissionService.tenant_permissions().filter(
            code__in=PermissionService.get_user_permissions(request.user, request.business)
        ).values_list('code', flat=True))
        if not set(codes) <= allowed:
            raise PermissionDenied('Only permissions held in this company can be delegated.')
        existing = PermissionService.get_user_permissions(member.user, request.business)
        member.granted_permissions = sorted((existing - allowed) | set(codes))
        member.save(update_fields=['granted_permissions', 'updated_at'])
        transaction.on_commit(lambda: PermissionService.invalidate_cache(member.user_id, member.business_id))
        return Response({'data': {'permissions': sorted(set(codes))}})


class UserRoleAssignView(PrivateResponseMixin, views.APIView):
    """Assign a role to a user in the current business."""
    permission_classes = [permissions.IsAuthenticated, HasPermission, ActiveOwner]
    required_permissions = ['role.assign']

    @extend_schema(request=UserRoleAssignSerializer, responses=OpenApiTypes.OBJECT)
    def post(self, request):
        serializer = UserRoleAssignSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        business = getattr(request, 'business', None)
        if not business:
            return Response(
                {'success': False, 'error': {'code': 'VALIDATION_ERROR', 'message': 'No business context.'}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user_id = serializer.validated_data['user_id']
        role_id = serializer.validated_data['role_id']
        branch_id = serializer.validated_data.get('branch_id')

        # Validate role exists and is accessible
        try:
            from django.db.models import Q
            role = Role.objects.get(
                Q(is_system=True) | Q(business=business),
                id=role_id,
                is_active=True,
            )
        except Role.DoesNotExist:
            return Response(
                {'success': False, 'error': {'code': 'NOT_FOUND', 'message': 'Role not found.'}},
                status=status.HTTP_404_NOT_FOUND,
            )

        validate_assignment(request.user, business, role, branch_id)

        # Validate user is a member of the business
        from apps.businesses.models import BusinessMembership
        if user_id == request.user.pk or not BusinessMembership.objects.filter(
            user_id=user_id, business=business, is_active=True, is_owner=False,
            user__is_active=True, user__is_superuser=False,
        ).exists():
            return Response(
                {'success': False, 'error': {'code': 'VALIDATION_ERROR', 'message': 'Select an active staff member in this company.'}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Create or update role assignment
        user_role, created = UserRole.objects.update_or_create(
            user_id=user_id,
            role=role,
            business=business,
            defaults={'branch_id': branch_id},
        )

        # Invalidate permission cache
        PermissionService.invalidate_cache(user_id, business.id)

        return Response(
            {
                'success': True,
                'data': UserRoleSerializer(user_role).data,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class PermissionListView(PrivateListMixin, generics.ListAPIView):
    """List all available permissions."""
    serializer_class = PermissionSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    required_permissions = ['role.view']

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False):
            return Permission.objects.none()
        return PermissionService.tenant_permissions().filter(
            code__in=PermissionService.get_user_permissions(self.request.user, self.request.business)
        ).order_by('module', 'code', 'pk')
    filterset_fields = ['module']
    search_fields = ['name', 'code']


class UserPermissionsView(PrivateResponseMixin, views.APIView):
    """Get the current user's permissions for the active business."""

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        business = resolve_business(request)
        if not business:
            return Response({'success': True, 'data': {'roles': [], 'permissions': []}})

        roles = PermissionService.get_user_roles(request.user, business)
        permissions_list = list(PermissionService.get_user_permissions(request.user, business))
        scope = PermissionService.get_user_scope(request.user, business)
        is_branch_scoped = PermissionService.is_branch_scoped(request.user, business)
        accessible_branch_ids = [str(bid) for bid in PermissionService.get_accessible_branch_ids(request.user, business)]

        return Response({
            'success': True,
            'data': {
                'roles': roles,
                'permissions': permissions_list,
                'scope': scope,
                'is_branch_scoped': is_branch_scoped,
                'accessible_branch_ids': accessible_branch_ids,
                'assigned_branch': PermissionService.get_assigned_branch(request.user, business),
            },
        })


# ─── Invitation Views ───────────────────────────────────────────────────

class InvitationCreateView(PrivateResponseMixin, views.APIView):
    """Create and send a business invitation."""
    permission_classes = [permissions.IsAuthenticated, HasPermission, ActiveOwner]
    required_permissions = ['employee.create', 'role.assign']

    @extend_schema(request=InvitationCreateSerializer, responses=OpenApiTypes.OBJECT)
    @transaction.atomic
    def post(self, request):
        from .recovery import send_invitation_email

        serializer = InvitationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        business = getattr(request, 'business', None)
        if not business:
            return Response(
                {'success': False, 'error': {'code': 'VALIDATION_ERROR', 'message': 'No business context.'}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        email = serializer.validated_data['email'].strip().lower()

        # Expire stale pending invitations so the email can be cleanly re-invited.
        existing = Invitation.objects.select_for_update().filter(
            business=business,
            email__iexact=email,
            status=Invitation.Status.PENDING,
        ).first()
        if existing:
            if existing.is_expired:
                existing.status = Invitation.Status.EXPIRED
                existing.save(update_fields=['status'])
            else:
                return Response(
                    {'success': False, 'error': {'code': 'VALIDATION_ERROR', 'message': 'An invitation is already pending for this email.'}},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # Validate role
        try:
            role = Role.objects.get(
                id=serializer.validated_data['role_id'],
                is_active=True,
            )
        except Role.DoesNotExist:
            return Response(
                {'success': False, 'error': {'code': 'NOT_FOUND', 'message': 'Role not found.'}},
                status=status.HTTP_404_NOT_FOUND,
            )

        validate_assignment(request.user, business, role, serializer.validated_data.get('branch_id'))
        department_id = serializer.validated_data.get('department_id')
        if department_id and not business.departments.filter(id=department_id).exists():
            raise serializers.ValidationError({'department_id': 'Choose a department in this company.'})

        token = AuthService.generate_invitation_token()
        invitation = Invitation.objects.create(
            business=business,
            email=email,
            phone=serializer.validated_data.get('phone', ''),
            first_name=serializer.validated_data.get('first_name', ''),
            last_name=serializer.validated_data.get('last_name', ''),
            role=role,
            branch_id=serializer.validated_data.get('branch_id'),
            department_id=serializer.validated_data.get('department_id'),
            invited_by=request.user,
            token=token,
            expires_at=timezone.now() + timedelta(days=7),
            message=serializer.validated_data.get('message', ''),
        )

        send_invitation_email(invitation)
        logger.info('Invitation email dispatched for business %s.', business.pk)

        return Response(
            {'success': True, 'data': InvitationSerializer(invitation).data},
            status=status.HTTP_201_CREATED,
        )


class InvitationListView(PrivateListMixin, generics.ListAPIView):
    """List invitations for the current business."""
    serializer_class = InvitationSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    required_permissions = ['role.assign']

    def get_queryset(self):
        business = getattr(self.request, 'business', None)
        if business:
            return Invitation.objects.filter(business=business).select_related(
                'invited_by', 'role', 'business'
            ).order_by('-created_at', 'pk')
        return Invitation.objects.none()


class InvitationAcceptView(PrivateResponseMixin, views.APIView):
    """Accept an invitation and join the business."""
    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth_invite'

    @extend_schema(request=InvitationAcceptSerializer, responses=OpenApiTypes.OBJECT)
    @transaction.atomic
    def post(self, request):
        serializer = InvitationAcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        token = serializer.validated_data['token']

        try:
            invitation = Invitation.objects.select_for_update().select_related('business', 'role', 'invited_by').get(
                token=token,
                status=Invitation.Status.PENDING,
            )
        except Invitation.DoesNotExist:
            return Response(
                {'success': False, 'error': {'code': 'NOT_FOUND', 'message': 'Invalid or expired invitation.'}},
                status=status.HTTP_404_NOT_FOUND,
            )

        if invitation.is_expired:
            invitation.status = Invitation.Status.EXPIRED
            invitation.save(update_fields=['status'])
            return Response(
                {'success': False, 'error': {'code': 'EXPIRED', 'message': 'This invitation has expired.'}},
                status=status.HTTP_410_GONE,
            )

        if not invitation.business.is_active:
            raise PermissionDenied('This company is no longer active.')

        if (
            not invitation.invited_by
            or not invitation.invited_by.is_active
            or not PermissionService.has_permissions(
                invitation.invited_by, invitation.business, ['role.assign', 'employee.create']
            )
        ):
            raise PermissionDenied('The inviter no longer has permission to assign this role.')
        require_owner(invitation.invited_by, invitation.business)
        validate_assignment(invitation.invited_by, invitation.business, invitation.role, invitation.branch_id)
        from apps.branches.models import Branch
        if invitation.branch_id and not Branch.objects.filter(
            pk=invitation.branch_id, business=invitation.business,
        ).exists():
            raise PermissionDenied('The invited branch is no longer available in this company.')

        # Create or get user
        user, created = User.objects.get_or_create(
            email=invitation.email,
            defaults={
                'first_name': serializer.validated_data.get('first_name', invitation.first_name),
                'last_name': serializer.validated_data.get('last_name', invitation.last_name),
                'phone': invitation.phone,
            },
        )

        if not created and not user.check_password(serializer.validated_data['password']):
            raise PermissionDenied('Use your existing account password to accept the invitation.')
        if created:
            user.set_password(serializer.validated_data['password'])
            user.save()

        # Create business membership
        from apps.businesses.models import BusinessMembership
        BusinessMembership.objects.get_or_create(
            user=user,
            business=invitation.business,
            defaults={'is_owner': False},
        )

        # Assign role
        UserRole.objects.get_or_create(
            user=user,
            role=invitation.role,
            business=invitation.business,
            defaults={'branch_id': invitation.branch_id},
        )

        # Set active business
        user.active_business = invitation.business
        user.save(update_fields=['active_business'])

        # Update invitation status
        invitation.status = Invitation.Status.ACCEPTED
        invitation.accepted_at = timezone.now()
        invitation.save(update_fields=['status', 'accepted_at'])

        # Generate tokens
        refresh = RefreshToken.for_user(user)

        return Response(
            {
                'success': True,
                'data': {
                    'user': UserSerializer(user).data,
                    'tokens': {
                        'access': str(refresh.access_token),
                        'refresh': str(refresh),
                    },
                    'business': {
                        'id': str(invitation.business.id),
                        'name': invitation.business.name,
                    },
                },
            },
            status=status.HTTP_200_OK,
        )
