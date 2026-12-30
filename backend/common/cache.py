"""Tenant- and scope-isolated cache helpers with single-flight, metrics, and fail-open recovery."""
import hashlib
import logging
import threading
import time
from urllib.parse import urlparse

from django.core.cache import cache
from django.db import transaction

logger = logging.getLogger(__name__)

KEY_PREFIX = 'wp:v1'
DEFAULT_TTL = 60
RETRY_COOLDOWN_SECONDS = 5.0

_STATE_LOCK = threading.Lock()
_KEY_LOCKS = {}
_CIRCUIT_OPEN_UNTIL = 0.0
_METRICS = {
    'hits': 0,
    'misses': 0,
    'errors': 0,
    'coalesced': 0,
    'fallbacks': 0,
    'circuit_skips': 0,
}


def reset_cache_state():
    """Reset in-process metrics and circuit breaker state (for tests)."""
    global _CIRCUIT_OPEN_UNTIL
    with _STATE_LOCK:
        _CIRCUIT_OPEN_UNTIL = 0.0
        for k in _METRICS:
            _METRICS[k] = 0
        _KEY_LOCKS.clear()


def cache_metrics_snapshot():
    """Return a copy of cache counters plus computed hit rate."""
    with _STATE_LOCK:
        snap = dict(_METRICS)
    lookups = snap['hits'] + snap['misses']
    snap['lookups'] = lookups
    snap['hit_rate'] = (snap['hits'] / lookups) if lookups else 0.0
    return snap


def _inc(metric):
    with _STATE_LOCK:
        _METRICS[metric] += 1


def _circuit_is_open():
    with _STATE_LOCK:
        return time.monotonic() < _CIRCUIT_OPEN_UNTIL


def _trip_circuit(cooldown=None):
    global _CIRCUIT_OPEN_UNTIL
    wait = RETRY_COOLDOWN_SECONDS if cooldown is None else cooldown
    with _STATE_LOCK:
        _CIRCUIT_OPEN_UNTIL = time.monotonic() + max(0.0, float(wait))


def _close_circuit():
    global _CIRCUIT_OPEN_UNTIL
    with _STATE_LOCK:
        _CIRCUIT_OPEN_UNTIL = 0.0


def _lock_for_key(key):
    with _STATE_LOCK:
        lock = _KEY_LOCKS.get(key)
        if lock is None:
            if len(_KEY_LOCKS) > 512:
                _KEY_LOCKS.clear()
            lock = threading.Lock()
            _KEY_LOCKS[key] = lock
        return lock


def _digest(value):
    return hashlib.sha256(str(value).encode('utf-8')).hexdigest()[:16]


def build_cache_key(namespace, business_id=None, scope=None, **parts):
    """Build a deterministic, versioned, tenant-scoped cache key.

    Format: wp:v1:{namespace}:[b:{business_id}:][s:{scope_hash}:][k=v...]
    """
    tokens = [KEY_PREFIX, str(namespace)]
    if business_id is not None:
        tokens.append(f'b:{business_id}')
    if scope is not None:
        tokens.append(f's:{_digest(scope)}')
    for k in sorted(parts):
        tokens.append(f'{k}:{parts[k]}')
    return ':'.join(tokens)


def scope_fingerprint(user, business):
    """Encode a user's exact access boundary within a business.

    Prevents sharing cached payloads across companies, branches, roles, or users.
    """
    from apps.accounts.services import PermissionService

    if not user or not getattr(user, 'is_authenticated', False):
        return 'anon'
    if user.is_superuser:
        return f'super:{user.pk}:b:{business.pk if business else "none"}'
    if not business:
        return f'u:{user.pk}:nobiz'

    roles = sorted(set(PermissionService.get_user_roles(user, business)))
    branch_scoped = PermissionService.is_branch_scoped(user, business)
    if branch_scoped:
        branches = sorted(str(bid) for bid in PermissionService.get_accessible_branch_ids(user, business))
        branch_part = ','.join(branches) or 'none'
    else:
        branch_part = 'all'
    return f'b:{business.pk}|u:{user.pk}|r:{",".join(roles)}|br:{branch_part}'


def safe_cache_get(key, default=None):
    """Read from cache, failing open to `default` on backend outage."""
    if _circuit_is_open():
        _inc('circuit_skips')
        return default
    try:
        val = cache.get(key, default)
        _close_circuit()
        return val
    except Exception as exc:
        _inc('errors')
        _trip_circuit()
        logger.warning('Cache get failed (%s); falling back to DB.', exc.__class__.__name__)
        return default


def safe_cache_set(key, value, ttl=DEFAULT_TTL):
    """Write to cache with a mandatory positive TTL, failing open on outage."""
    if not ttl or int(ttl) <= 0:
        raise ValueError('Cache TTL must be a positive integer (no immortal entries).')
    if _circuit_is_open():
        _inc('circuit_skips')
        return False
    try:
        cache.set(key, value, timeout=int(ttl))
        _close_circuit()
        return True
    except Exception as exc:
        _inc('errors')
        _trip_circuit()
        logger.warning('Cache set failed (%s); continuing without cache.', exc.__class__.__name__)
        return False


def safe_cache_delete(*keys):
    """Delete one or more keys, failing open on backend outage."""
    if _circuit_is_open():
        _inc('circuit_skips')
        return
    for key in keys:
        try:
            cache.delete(key)
            _close_circuit()
        except Exception as exc:
            _inc('errors')
            _trip_circuit()
            logger.warning('Cache delete failed (%s).', exc.__class__.__name__)
            break


def delete_on_commit(*keys):
    """Schedule cache invalidation only after the surrounding DB transaction commits."""
    captured = tuple(keys)
    transaction.on_commit(lambda: safe_cache_delete(*captured))


def namespace_version_key(namespace, business_id):
    return build_cache_key('ver', business_id=business_id, ns=namespace)


def get_namespace_version(namespace, business_id):
    key = namespace_version_key(namespace, business_id)
    val = safe_cache_get(key, None)
    if val is None:
        val = 1
        safe_cache_set(key, val, ttl=86400)
    return int(val)


def bump_namespace_version(namespace, business_id):
    """O(1) per-business namespace invalidation without Redis KEYS/SCAN."""
    if _circuit_is_open():
        _inc('circuit_skips')
        return None
    key = namespace_version_key(namespace, business_id)
    try:
        try:
            val = cache.incr(key)
        except ValueError:
            cache.set(key, 2, timeout=86400)
            val = 2
        _close_circuit()
        return val
    except Exception as exc:
        _inc('errors')
        _trip_circuit()
        logger.warning('Cache version bump failed (%s).', exc.__class__.__name__)
        return None


def bump_namespace_on_commit(namespace, business_id):
    transaction.on_commit(lambda: bump_namespace_version(namespace, business_id))


def global_version_key(namespace):
    return build_cache_key('gver', ns=namespace)


def get_global_version(namespace):
    key = global_version_key(namespace)
    val = safe_cache_get(key, None)
    if val is None:
        val = 1
        safe_cache_set(key, val, ttl=86400)
    return int(val)


def bump_global_version(namespace):
    """O(1) global namespace invalidation (e.g., system-wide Role definitions)."""
    if _circuit_is_open():
        _inc('circuit_skips')
        return None
    key = global_version_key(namespace)
    try:
        try:
            val = cache.incr(key)
        except ValueError:
            cache.set(key, 2, timeout=86400)
            val = 2
        _close_circuit()
        return val
    except Exception as exc:
        _inc('errors')
        _trip_circuit()
        logger.warning('Global cache version bump failed (%s).', exc.__class__.__name__)
        return None


def bump_global_on_commit(namespace):
    transaction.on_commit(lambda: bump_global_version(namespace))


def get_or_set_cached(key, ttl, loader):
    """Return `(value, hit)` with single-flight miss coalescing, metrics, and fail-open fallback."""
    if not ttl or int(ttl) <= 0:
        raise ValueError('Cache TTL must be a positive integer (no immortal entries).')
    sentinel = object()
    cached = safe_cache_get(key, sentinel)
    if cached is not sentinel:
        _inc('hits')
        return cached, True

    # If the breaker opened, skip locking/re-probing and serve directly from loader.
    if _circuit_is_open():
        _inc('fallbacks')
        return loader(), False

    lock = _lock_for_key(key)
    with lock:
        # Re-check cache after acquiring per-key lock so concurrent misses coalesce to 1 DB load.
        if not _circuit_is_open():
            cached = safe_cache_get(key, sentinel)
            if cached is not sentinel:
                _inc('coalesced')
                _inc('hits')
                return cached, True
        _inc('misses')
        value = loader()
        if not safe_cache_set(key, value, ttl=ttl):
            _inc('fallbacks')
        return value, False


def validate_loopback_redis_url(url):
    """Ensure test/local Redis URLs never point at a remote server."""
    parsed = urlparse(url or '')
    host = (parsed.hostname or '').lower()
    if parsed.scheme not in ('redis', 'rediss') or host not in {'127.0.0.1', 'localhost', '::1'}:
        raise ValueError(
            f'Refusing non-loopback Redis URL host {host!r}; use 127.0.0.1, localhost, or ::1.'
        )
    return url
