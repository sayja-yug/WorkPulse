from django.db.models import Q
from django.utils import timezone
from rest_framework import permissions, viewsets
from rest_framework.exceptions import PermissionDenied
from rest_framework.decorators import action
from rest_framework.response import Response

from common.permissions import resolve_business
from .models import Notification, NotificationPreference
from .serializers import NotificationSerializer, NotificationPreferenceSerializer


class NotificationViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        # JWT authentication happens after Django's tenant middleware.
        business = resolve_business(self.request)
        if business is None and self.request.headers.get('X-Business-ID'):
            raise PermissionDenied()
        qs = Notification.objects.filter(user=user)
        if business is None:
            return qs.filter(business__isnull=True).order_by('-created_at')
        qs = qs.filter(Q(business=business) | Q(business__isnull=True))
        return qs.order_by('-created_at')

    @action(detail=True, methods=['patch', 'post'])
    def read(self, request, pk=None):
        notif = self.get_object()
        notif.is_read = True
        notif.read_at = timezone.now()
        notif.save(update_fields=['is_read', 'read_at', 'updated_at'])
        return Response({'success': True, 'data': NotificationSerializer(notif).data})

    @action(detail=False, methods=['post'], url_path='mark-all-read')
    def mark_all_read(self, request):
        qs = self.get_queryset().filter(is_read=False)
        updated = qs.update(is_read=True, read_at=timezone.now())
        return Response({'success': True, 'data': {'marked_read_count': updated}})


class NotificationPreferenceViewSet(viewsets.ModelViewSet):
    serializer_class = NotificationPreferenceSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return NotificationPreference.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        business = getattr(self.request, 'business', None)
        serializer.save(user=self.request.user, business=business)

