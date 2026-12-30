"""Retry-safe idempotent delivery helpers with secret/token log redaction."""
import hashlib
import logging
import re
import threading
import time

from django.core.cache import cache

logger = logging.getLogger(__name__)

DEFAULT_DEDUPE_TTL = 3600
_SENSITIVE_PATTERNS = (
    re.compile(r'([?&]token=)[^&\s]+', re.IGNORECASE),
    re.compile(r'(Bearer\s+)[A-Za-z0-9._\-]+', re.IGNORECASE),
    re.compile(r'(/reset-password\?)[^\s]+', re.IGNORECASE),
    re.compile(r'(/accept-invitation\?)[^\s]+', re.IGNORECASE),
)

_LOCK = threading.Lock()
_METRICS = {
    'delivered': 0,
    'duplicates_skipped': 0,
    'retries': 0,
    'failed': 0,
}


def reset_delivery_metrics():
    with _LOCK:
        for k in _METRICS:
            _METRICS[k] = 0


def delivery_metrics_snapshot():
    with _LOCK:
        return dict(_METRICS)


def _inc(name):
    with _LOCK:
        _METRICS[name] += 1


def redact_sensitive(value):
    """Scrub tokens, reset/invite links, and bearer credentials before logging."""
    text = str(value)
    for pattern in _SENSITIVE_PATTERNS:
        text = pattern.sub(r'\1[REDACTED]', text)
    return text


def make_delivery_key(channel, target_id, event_id):
    raw = f'{channel}:{target_id}:{event_id}'
    digest = hashlib.sha256(raw.encode('utf-8')).hexdigest()[:24]
    return f'wp:v1:dlv:{channel}:{digest}'


def claim_delivery(key, ttl=DEFAULT_DEDUPE_TTL):
    """Return `'acquired'`, `'sent'`, or `'in_flight'` atomically."""
    try:
        current = cache.get(key)
        if current == 'sent':
            return 'sent'
        if cache.add(key, 'pending', timeout=ttl):
            return 'acquired'
        return 'sent' if cache.get(key) == 'sent' else 'in_flight'
    except Exception as exc:
        logger.warning('Delivery dedupe check unavailable (%s).', exc.__class__.__name__)
        return 'acquired'


def mark_delivered(key, ttl=DEFAULT_DEDUPE_TTL):
    try:
        cache.set(key, 'sent', timeout=ttl)
    except Exception as exc:
        logger.warning('Delivery mark failed (%s).', exc.__class__.__name__)


def release_delivery(key):
    try:
        cache.delete(key)
    except Exception as exc:
        logger.warning('Delivery release failed (%s).', exc.__class__.__name__)


def execute_once_with_retries(
    fn,
    *,
    idempotency_key,
    label,
    max_retries=3,
    backoff_base=0.05,
    ttl=DEFAULT_DEDUPE_TTL,
):
    """Run `fn()` at most once per `idempotency_key`, retrying transient errors.

    Redacts any exception message before logging so tokens/links never leak.
    """
    state = claim_delivery(idempotency_key, ttl=ttl)
    if state in ('sent', 'in_flight'):
        _inc('duplicates_skipped')
        logger.info('Skipped duplicate delivery for %s (state=%s).', redact_sensitive(label), state)
        return {'status': 'duplicate_skipped', 'state': state}

    last_exc = None
    for attempt in range(max_retries + 1):
        try:
            result = fn()
            mark_delivered(idempotency_key, ttl=ttl)
            _inc('delivered')
            return {'status': 'delivered', 'attempts': attempt + 1, 'result': result}
        except Exception as exc:
            last_exc = exc
            if attempt < max_retries:
                _inc('retries')
                logger.warning(
                    'Transient delivery failure for %s (attempt %d/%d, error=%s).',
                    redact_sensitive(label),
                    attempt + 1,
                    max_retries + 1,
                    redact_sensitive(exc.__class__.__name__),
                )
                if backoff_base > 0:
                    time.sleep(backoff_base * (2 ** attempt))
            else:
                release_delivery(idempotency_key)
                _inc('failed')
                logger.error(
                    'Delivery exhausted retries for %s (error=%s).',
                    redact_sensitive(label),
                    redact_sensitive(exc.__class__.__name__),
                )
                raise last_exc
