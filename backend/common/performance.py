"""Opt-in request timings. Never capture SQL, parameters, headers or request bodies."""
import logging
import sys
from time import perf_counter
from uuid import uuid4

from django.conf import settings
from django.db import connection

logger = logging.getLogger('apps.performance')


def query_origin():
    # Inspect code metadata only, never stack locals or statement contents.
    frame = sys._getframe(1)
    while frame:
        module = frame.f_globals.get('__name__', '')
        if module.startswith(('apps.', 'common.')) and module != __name__:
            return f'{module}.{frame.f_code.co_name}:{frame.f_lineno}'
        frame = frame.f_back
    return 'framework'


class QueryMetrics:
    def __init__(self):
        self.count = 0
        self.seconds = 0.0
        self.longest = 0.0
        self.slow = 0
        self.origin = '-'

    def __call__(self, execute, sql, params, many, context):
        start = perf_counter()
        try:
            return execute(sql, params, many, context)
        finally:
            elapsed = perf_counter() - start
            self.count += 1
            self.seconds += elapsed
            self.longest = max(self.longest, elapsed)
            if elapsed * 1000 >= settings.SLOW_QUERY_MS:
                self.slow += 1
                if elapsed == self.longest:
                    self.origin = query_origin()


class ApiTimingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not settings.API_TIMINGS or not request.path_info.startswith('/api/'):
            return self.get_response(request)

        request.request_id = uuid4().hex
        metrics = QueryMetrics()
        start = perf_counter()
        status = 500
        try:
            with connection.execute_wrapper(metrics):
                response = self.get_response(request)
            status = response.status_code
            response['X-Request-ID'] = request.request_id
            if settings.DEBUG:
                response['Server-Timing'] = (
                    f'db;dur={metrics.seconds * 1000:.2f}, app;dur={(perf_counter() - start) * 1000:.2f}'
                )
                response['X-Query-Count'] = str(metrics.count)
            return response
        finally:
            duration = (perf_counter() - start) * 1000
            route = getattr(request.resolver_match, 'view_name', None) or 'unmatched'
            slow = duration >= settings.SLOW_REQUEST_MS or metrics.slow or status >= 500
            logger.log(
                logging.WARNING if slow else logging.INFO,
                'api request_id=%s method=%s route=%s status=%d elapsed_ms=%.2f '
                'queries=%d db_ms=%.2f max_query_ms=%.2f slow_queries=%d slow_origin=%s',
                request.request_id, request.method, route, status, duration, metrics.count,
                metrics.seconds * 1000, metrics.longest * 1000, metrics.slow, metrics.origin,
            )
