"""Single-use, expiring password recovery helpers using Django mail backend."""
import logging
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from common.delivery import redact_sensitive
from .models import User

logger = logging.getLogger(__name__)


def make_reset_token(user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    sig = default_token_generator.make_token(user)
    return f'{uid}.{sig}'


def parse_reset_token(token):
    if not isinstance(token, str) or '.' not in token:
        return None, None
    uid, sig = token.split('.', 1)
    if not uid or not sig:
        return None, None
    try:
        user_id = force_str(urlsafe_base64_decode(uid))
    except (TypeError, ValueError, OverflowError):
        return None, None
    return user_id, sig


def resolve_reset_user(token, *, lock=False):
    user_id, sig = parse_reset_token(token)
    if not user_id:
        return None
    qs = User.objects.filter(pk=user_id, is_active=True)
    if lock:
        qs = qs.select_for_update()
    try:
        user = qs.first()
    except (TypeError, ValueError):
        return None
    if not user or not default_token_generator.check_token(user, sig):
        return None
    return user


def send_password_reset_email(user):
    token = make_reset_token(user)
    base_url = getattr(settings, 'FRONTEND_URL', 'http://localhost:5173').rstrip('/')
    link = f'{base_url}/reset-password?token={quote(token, safe=".")}'
    send_mail(
        subject='Reset your WorkPulse password',
        message=(
            'A password reset was requested for your WorkPulse account.\n\n'
            f'Use this single-use link to set a new password:\n{link}\n\n'
            'If you did not request this, you can safely ignore this email.'
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )
    return token


def send_invitation_email(invitation):
    base_url = getattr(settings, 'FRONTEND_URL', 'http://localhost:5173').rstrip('/')
    link = f'{base_url}/accept-invitation?token={quote(invitation.token, safe="")}'
    role_name = invitation.role.name if invitation.role_id else 'Team member'
    send_mail(
        subject=f'You are invited to join {invitation.business.name} on WorkPulse',
        message=(
            f'You have been invited to join {invitation.business.name} as {role_name}.\n\n'
            f'Accept your invitation using this link (expires {invitation.expires_at.date().isoformat()}):\n'
            f'{link}\n'
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[invitation.email],
        fail_silently=False,
    )
