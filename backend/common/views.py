"""Health check view."""
import logging
from time import perf_counter

from django.conf import settings
from django.db import DatabaseError, connection
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from common.mixins import PrivateResponseMixin
from common.permissions import IsSuperAdmin
from common.tasks import worker_health_snapshot

logger = logging.getLogger(__name__)


class HealthCheckView(APIView):
    """System health check endpoint."""
    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        started = perf_counter()
        db_status = self._check_database()
        db_conf = settings.DATABASES.get('default', {})
        engine = db_conf.get('ENGINE', '')
        engine_name = 'PostgreSQL' if 'postgresql' in engine else ('SQLite' if 'sqlite' in engine else 'Unknown')

        health = {
            'status': 'healthy' if db_status == 'connected' else 'degraded',
            'database': db_status,
            'database_engine': engine_name,
            'database_check_ms': round((perf_counter() - started) * 1000, 1),
            'version': '1.0.0',
        }

        if health['database'] != 'connected':
            return Response(health, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        return Response(health, status=status.HTTP_200_OK)

    @staticmethod
    def _check_database():
        try:
            with connection.cursor() as cursor:
                cursor.execute('SELECT 1')
                cursor.fetchone()
            return 'connected'
        except DatabaseError:
            logger.warning('Database readiness check failed', exc_info=True)
            return 'disconnected'


class WorkerHealthView(PrivateResponseMixin, APIView):
    """Super-admin worker and queue backlog readiness view."""
    permission_classes = [IsSuperAdmin]

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        data = worker_health_snapshot()
        http_status = status.HTTP_200_OK if data['status'] == 'healthy' else status.HTTP_503_SERVICE_UNAVAILABLE
        return Response(data, status=http_status)


class OperationalMetricsView(PrivateResponseMixin, APIView):
    """Super-admin operational snapshot covering timing, errors, slow queries, cache, delivery, audit, and alerts."""
    permission_classes = [IsSuperAdmin]

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        from common.monitoring import operational_snapshot
        db_status = HealthCheckView._check_database()
        inspect_workers = request.query_params.get('inspect_workers') in ('1', 'true', 'yes')
        data = operational_snapshot(db_status=db_status, include_worker_inspect=inspect_workers)
        return Response(data, status=status.HTTP_200_OK)

