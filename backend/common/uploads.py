"""Upload validation and expiring signed download helpers for private evidence files."""
import os
from pathlib import Path

from django.conf import settings
from django.core.signing import BadSignature, SignatureExpired, TimestampSigner
from rest_framework import serializers

DOC_SIGNER_SALT = 'workpulse-private-doc-download'
DEFAULT_DOWNLOAD_TTL = 300  # 5 minutes
SELFIE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
SELFIE_MAX_BYTES = 5 * 1024 * 1024  # 5 MB


def validate_uploaded_file(uploaded, *, allowed_extensions=None, max_bytes=None):
    """Validate extension, non-empty content, and size; strip path traversal chars."""
    if uploaded is None:
        return uploaded
    allowed = {
        ext.lower()
        for ext in (allowed_extensions or getattr(settings, 'ALLOWED_UPLOAD_EXTENSIONS', ()))
    }
    limit = int(max_bytes or getattr(settings, 'MAX_UPLOAD_SIZE', 10 * 1024 * 1024))

    raw_name = os.path.basename(str(getattr(uploaded, 'name', '')).replace('\\', '/')).strip()
    if not raw_name or raw_name in ('.', '..'):
        raise serializers.ValidationError('Invalid file name.')
    ext = Path(raw_name).suffix.lower()
    if allowed and ext not in allowed:
        raise serializers.ValidationError(
            f'Unsupported file type {ext or "(none)"}. Allowed: {", ".join(sorted(allowed))}.'
        )
    size = getattr(uploaded, 'size', 0) or 0
    if size <= 0:
        raise serializers.ValidationError('Uploaded file cannot be empty.')
    if size > limit:
        raise serializers.ValidationError(f'File exceeds maximum size of {limit // (1024 * 1024)} MB.')
    uploaded.name = raw_name
    return uploaded


def make_download_token(document_id, business_id):
    signer = TimestampSigner(salt=DOC_SIGNER_SALT)
    return signer.sign_object({'doc': str(document_id), 'biz': str(business_id)})


def verify_download_token(token, max_age=DEFAULT_DOWNLOAD_TTL):
    """Return `{'doc': ..., 'biz': ...}` or raise ValueError('expired' | 'invalid')."""
    if not token or not isinstance(token, str):
        raise ValueError('invalid')
    signer = TimestampSigner(salt=DOC_SIGNER_SALT)
    try:
        payload = signer.unsign_object(token, max_age=max_age)
    except SignatureExpired as exc:
        raise ValueError('expired') from exc
    except BadSignature as exc:
        raise ValueError('invalid') from exc
    if not isinstance(payload, dict) or not payload.get('doc') or not payload.get('biz'):
        raise ValueError('invalid')
    return payload
