from rest_framework import permissions, viewsets

from common.mixins import PrivateListMixin
from common.permissions import HasPermission
from .models import AuditLog
from .serializers import AuditLogSerializer


class AuditLogViewSet(PrivateListMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = AuditLogSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    required_permissions = ['audit.view']
    queryset = AuditLog.objects.select_related('user').order_by('-created_at', 'pk')

    def get_queryset(self):
        business = getattr(self.request, 'business', None)
        return self.queryset.filter(business=business) if business else self.queryset.none()
