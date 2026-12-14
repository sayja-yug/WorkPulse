"""Notification scope tests without database writes or a live account."""
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from django.db.models import Q
from django.test import SimpleTestCase
from rest_framework.exceptions import PermissionDenied

from apps.notifications.views import NotificationViewSet


class NotificationScopeTests(SimpleTestCase):
    def setUp(self):
        self.view = NotificationViewSet()
        self.request = SimpleNamespace(
            user=SimpleNamespace(is_authenticated=True, is_superuser=False, active_business_id=uuid4()),
            headers={'X-Business-ID': str(uuid4())},
        )
        self.view.request = self.request

    def test_unknown_membership_cannot_mark_all(self):
        self.request.headers['X-Business-ID'] = 'invalid'
        with self.assertRaises(PermissionDenied):
            self.view.mark_all_read(self.request)

    @patch('apps.notifications.views.Notification.objects.filter')
    @patch('apps.notifications.views.resolve_business')
    def test_selected_company_and_global_only(self, resolve, query):
        company = resolve.return_value
        qs = query.return_value
        selected = qs.filter.return_value.order_by.return_value
        selected.filter.return_value.update.return_value = 2
        result = self.view.mark_all_read(self.request)
        resolve.assert_called_once_with(self.request)
        query.assert_called_once_with(user=self.request.user)
        qs.filter.assert_called_once_with(Q(business=company) | Q(business__isnull=True))
        selected.filter.assert_called_once_with(is_read=False)
        self.assertEqual(result.data['data']['marked_read_count'], 2)

    @patch('apps.notifications.views.Notification.objects.filter')
    def test_no_company_only_global(self, query):
        self.request.headers = {}
        self.request.user.active_business_id = None
        self.view.get_queryset()
        query.return_value.filter.assert_called_once_with(business__isnull=True)
