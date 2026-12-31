"""Lightweight in-process operational monitoring and alert evaluation."""
import threading

SLOW_QUERY_THRESHOLD_MS = 500.0
HIGH_BACKLOG_THRESHOLD = 50
HIGH_5XX_RATIO_THRESHOLD = 0.01

_LOCK = threading.Lock()
_STATE = {
    'requests': 0,
    'errors_4xx': 0,
    'errors_5xx': 0,
    'total_ms': 0.0,
    'max_ms': 0.0,
    'slow_queries': 0,
}


def reset_request_metrics():
    with _LOCK:
        _STATE.update(requests=0, errors_4xx=0, errors_5xx=0, total_ms=0.0, max_ms=0.0, slow_queries=0)


def record_request(status_code, duration_ms):
    with _LOCK:
        _STATE['requests'] += 1
        ms = max(0.0, float(duration_ms))
        _STATE['total_ms'] += ms
        if ms > _STATE['max_ms']:
            _STATE['max_ms'] = ms
        if 400 <= status_code < 500:
            _STATE['errors_4xx'] += 1
        elif status_code >= 500:
            _STATE['errors_5xx'] += 1


def record_slow_query(duration_ms):
    if float(duration_ms) >= SLOW_QUERY_THRESHOLD_MS:
        with _LOCK:
            _STATE['slow_queries'] += 1


def request_metrics_snapshot():
    with _LOCK:
        s = dict(_STATE)
    reqs = s['requests']
    s['avg_ms'] = round(s['total_ms'] / reqs, 2) if reqs else 0.0
    s['max_ms'] = round(s['max_ms'], 2)
    s['error_5xx_rate'] = round(s['errors_5xx'] / reqs, 4) if reqs else 0.0
    del s['total_ms']
    return s


def evaluate_alerts(snapshot):
    """Evaluate operational thresholds and return structured active alerts."""
    alerts = []
    if snapshot.get('database') != 'connected':
        alerts.append({'code': 'db_down', 'severity': 'critical', 'route': 'pager'})

    req = snapshot.get('requests', {})
    if req.get('requests', 0) >= 10 and req.get('error_5xx_rate', 0.0) > HIGH_5XX_RATIO_THRESHOLD:
        alerts.append({'code': 'high_5xx_rate', 'severity': 'critical', 'route': 'pager'})
    if req.get('slow_queries', 0) > 0:
        alerts.append({'code': 'slow_queries', 'severity': 'warning', 'route': 'ops-channel'})

    audit = snapshot.get('audit', {})
    if audit.get('failures', 0) > 0:
        alerts.append({'code': 'audit_failures', 'severity': 'critical', 'route': 'pager'})

    cache = snapshot.get('cache', {})
    if cache.get('errors', 0) > 0 or cache.get('circuit_skips', 0) > 0:
        alerts.append({'code': 'cache_failures', 'severity': 'warning', 'route': 'ops-channel'})

    delivery = snapshot.get('delivery', {})
    if delivery.get('failed', 0) > 0:
        alerts.append({'code': 'delivery_failures', 'severity': 'warning', 'route': 'ops-channel'})

    queue = snapshot.get('queue', {})
    if queue.get('queue_backlog', 0) > HIGH_BACKLOG_THRESHOLD:
        alerts.append({'code': 'worker_backlog_high', 'severity': 'warning', 'route': 'ops-channel'})

    return alerts


def operational_snapshot(*, db_status='connected', include_worker_inspect=False):
    """Collect unified, secret-free health metrics across DB, requests, cache, delivery, audit, and queue."""
    from common.cache import cache_metrics_snapshot
    from common.delivery import delivery_metrics_snapshot
    from common.middleware import AuditMiddleware
    from common.tasks import queue_metrics_snapshot, worker_health_snapshot

    queue = (
        worker_health_snapshot()
        if include_worker_inspect
        else {'status': 'not_inspected', 'queue_backlog': 0, 'metrics': queue_metrics_snapshot()}
    )
    snap = {
        'database': db_status,
        'requests': request_metrics_snapshot(),
        'cache': cache_metrics_snapshot(),
        'delivery': delivery_metrics_snapshot(),
        'audit': AuditMiddleware.metrics_snapshot(),
        'queue': queue,
    }
    snap['alerts'] = evaluate_alerts(snap)
    snap['overall_status'] = (
        'critical'
        if any(a['severity'] == 'critical' for a in snap['alerts'])
        else ('warning' if snap['alerts'] else 'healthy')
    )
    return snap
