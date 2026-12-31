"""Tenant and Audit middleware for WorkPulse."""
import logging
import threading

from uuid import UUID

logger = logging.getLogger(__name__)

# Thread-local storage for current business context
_thread_locals = threading.local()


def get_current_business():
    """Get the current business from thread-local storage."""
    return getattr(_thread_locals, 'business', None)


def get_current_user():
    """Get the current user from thread-local storage."""
    return getattr(_thread_locals, 'user', None)


class TenantMiddleware:
    """Middleware that extracts business context from the request.

    Sets the active business in thread-local storage based on the
    X-Business-ID header or the user's active business.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        _thread_locals.business = None
        _thread_locals.user = None

        if hasattr(request, 'user') and request.user.is_authenticated:
            _thread_locals.user = request.user
            business_id = request.headers.get('X-Business-ID')
            from apps.businesses.models import BusinessMembership
            if business_id:
                try:
                    membership = BusinessMembership.objects.select_related('business').get(
                        user=request.user,
                        business_id=business_id,
                        is_active=True,
                    )
                    _thread_locals.business = membership.business
                    request.business = membership.business
                    request.business_membership = membership
                except BusinessMembership.DoesNotExist:
                    pass
            elif getattr(request.user, 'active_business', None):
                _thread_locals.business = request.user.active_business
                request.business = request.user.active_business

        response = self.get_response(request)

        # Clean up
        _thread_locals.business = None
        _thread_locals.user = None

        return response


class AuditMiddleware:
    """Middleware that logs mutating API writes and reviews with actor, tenant, target, outcome, and masking."""

    AUDITED_METHODS = {'POST', 'PUT', 'PATCH', 'DELETE'}
    SENSITIVE_KEY_PARTS = (
        'password', 'token', 'secret', 'refresh', 'access', 'authorization',
        'bank_account', 'account_number', 'ifsc', 'pan', 'aadhaar', 'upi', 'api_key', 'otp', 'cvv',
    )
    _LOCK = threading.Lock()
    _METRICS = {'recorded': 0, 'failures': 0}

    @classmethod
    def reset_metrics(cls):
        with cls._LOCK:
            cls._METRICS['recorded'] = 0
            cls._METRICS['failures'] = 0

    @classmethod
    def metrics_snapshot(cls):
        with cls._LOCK:
            return dict(cls._METRICS)

    @classmethod
    def mask_sensitive_data(cls, value, _depth=0):
        """Recursively mask sensitive fields before storing audit payloads."""
        if _depth > 4:
            return '[TRUNCATED]'
        if isinstance(value, dict):
            masked = {}
            for k, v in list(value.items())[:50]:
                key_l = str(k).lower()
                if any(part in key_l for part in cls.SENSITIVE_KEY_PARTS):
                    masked[str(k)] = '[MASKED]'
                else:
                    masked[str(k)] = cls.mask_sensitive_data(v, _depth + 1)
            return masked
        if isinstance(value, (list, tuple)):
            return [cls.mask_sensitive_data(item, _depth + 1) for item in value[:20]]
        if isinstance(value, str) and len(value) > 200:
            return value[:200] + '…'
        if isinstance(value, (type(None), bool, int, float, str)):
            return value
        return f'<{value.__class__.__name__}>'

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        context = getattr(response, 'renderer_context', None) or {}
        api_request = context.get('request', request)
        actor = getattr(api_request, 'user', None) or getattr(request, 'user', None)

        if (
            request.method in self.AUDITED_METHODS
            and actor is not None
            and getattr(actor, 'is_authenticated', False)
            and request.path.startswith('/api/')
        ):
            self._create_audit_log(request, api_request, actor, response)

        return response

    def _create_audit_log(self, request, api_request, actor, response):
        """Record actor, authorized company, target, outcome, and masked metadata."""
        try:
            from apps.audit_logs.models import AuditLog

            business = getattr(api_request, 'audit_business', getattr(api_request, 'business', None))
            status_code = response.status_code
            outcome = 'success' if status_code < 400 else ('denied' if status_code in (401, 403) else 'failed')

            raw_data = getattr(api_request, 'data', None)
            masked_payload = self.mask_sensitive_data(dict(raw_data)) if isinstance(raw_data, dict) else None
            metadata = {
                'outcome': outcome,
                'status_code': status_code,
                'path': request.path[:255],
            }
            if masked_payload is not None:
                metadata['payload'] = masked_payload

            AuditLog.objects.create(
                user=actor,
                business=business,
                action=request.method,
                resource_type=self._get_resource_type(request.path),
                resource_id=self._get_resource_id(request.path),
                ip_address=self._get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', '')[:500],
                metadata=metadata,
            )
            with self._LOCK:
                self._METRICS['recorded'] += 1
        except Exception as exc:
            with self._LOCK:
                self._METRICS['failures'] += 1
            logger.error('Failed to create audit log (%s) for %s %s', exc.__class__.__name__, request.method, request.path)

    @staticmethod
    def _get_resource_type(path):
        """Extract resource type from URL path."""
        parts = path.strip('/').split('/')
        # /api/v1/{resource}/...
        if len(parts) >= 3:
            return parts[2]
        return 'unknown'

    @staticmethod
    def _get_resource_id(path):
        """Extract resource ID from URL path."""
        for segment in path.strip('/').split('/')[3:]:
            try:
                return UUID(segment)
            except ValueError:
                continue
        return None

    @staticmethod
    def _get_client_ip(request):
        """Get the client IP address from the request."""
        x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
        if x_forwarded_for:
            return x_forwarded_for.split(',')[0].strip()
        return request.META.get('REMOTE_ADDR', '')

