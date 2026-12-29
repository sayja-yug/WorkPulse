from common.pagination import StandardResultsSetPagination
from django.db.models import Q
from django.utils import timezone
from rest_framework import permissions, serializers, viewsets
from drf_spectacular.utils import extend_schema
from common.query import PageQuery, validated_query
from common.mixins import PrivateResponseMixin
from rest_framework.exceptions import PermissionDenied
from rest_framework.decorators import action
from rest_framework.response import Response

from common.permissions import resolve_business
from .models import Notification, NotificationPreference
from .serializers import NotificationSerializer, NotificationPreferenceSerializer


class InboxQuery(PageQuery):
    is_read = serializers.BooleanField(required=False)
    type = serializers.ChoiceField(choices=Notification.Type.choices, required=False)


def notification_business(request):
    business = resolve_business(request)
    if business is None and request.headers.get('X-Business-ID'):
        raise PermissionDenied()
    return business


class NotificationPagination(StandardResultsSetPagination):
    extra_properties = {'unread_count': {'type': 'integer', 'description': 'All unread items in this workspace and global inbox.'}}


class NotificationViewSet(PrivateResponseMixin, viewsets.ReadOnlyModelViewSet):
    pagination_class = NotificationPagination
    queryset = Notification.objects.none()
    serializer_class = NotificationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        # JWT authentication happens after Django's tenant middleware.
        business = notification_business(self.request)
        qs = Notification.objects.filter(user=user)
        if business is None:
            return qs.filter(business__isnull=True).order_by('-created_at', 'pk')
        qs = qs.filter(Q(business=business) | Q(business__isnull=True))
        return qs.order_by('-created_at', 'pk')

    @extend_schema(parameters=[InboxQuery])
    def list(self, request, *args, **kwargs):
        query = validated_query(request, InboxQuery)
        inbox = self.get_queryset()
        filtered = inbox.filter(**{key: query[key] for key in ('is_read', 'type') if key in query})
        page = self.paginate_queryset(filtered)
        response = self.get_paginated_response(self.get_serializer(page, many=True).data)
        response.data['unread_count'] = inbox.filter(is_read=False).count()
        return response

    @action(detail=True, methods=['patch', 'post'])
    def read(self, request, pk=None):
        notif = self.get_object()
        if not notif.is_read:
            now = timezone.now()
            Notification.objects.filter(pk=notif.pk, user=request.user, is_read=False).update(
                is_read=True, read_at=now, updated_at=now)
            notif.refresh_from_db()
        return Response({'success': True, 'data': NotificationSerializer(notif).data})

    @action(detail=False, methods=['post'], url_path='mark-all-read')
    def mark_all_read(self, request):
        qs = self.get_queryset().filter(is_read=False)
        now = timezone.now()
        updated = qs.update(is_read=True, read_at=now, updated_at=now)
        return Response({'success': True, 'data': {'marked_read_count': updated}})


class NotificationPreferenceViewSet(PrivateResponseMixin, viewsets.ModelViewSet):
    queryset = NotificationPreference.objects.none()
    serializer_class = NotificationPreferenceSerializer
    permission_classes = [permissions.IsAuthenticated]

    def check_permissions(self, request):
        super().check_permissions(request)
        request.business = notification_business(request)

    @extend_schema(parameters=[PageQuery])
    def list(self, request, *args, **kwargs):
        validated_query(request, PageQuery)
        return super().list(request, *args, **kwargs)

    def get_queryset(self):
        return NotificationPreference.objects.filter(
            user=self.request.user, business=self.request.business).order_by('channel', 'event_type', 'pk')

    def perform_create(self, serializer):
        serializer.save(user=self.request.user, business=self.request.business)
