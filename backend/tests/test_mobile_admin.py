from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase
from django.urls import resolve

from apps.businesses.views import BusinessViewSet
from apps.subscriptions.views import (
    CurrentSubscriptionView, InvoiceViewSet, PlatformSubscriptionOverview,
    SubscriptionPlanViewSet,
)


class AdminTests(SimpleTestCase):
    def test_public_plans_omit_tenant_data(self):
        view = SubscriptionPlanViewSet()
        view.request, view.format_kwarg = None, None
        fields = view.get_serializer(many=True).child.fields
        self.assertIn('name', fields)
        self.assertNotIn('companies', fields)
        self.assertNotIn('companies_count', fields)

    @patch('apps.subscriptions.views.Subscription.objects')
    def test_missing_subscription_does_not_create_one(self, subscriptions):
        view = resolve('/api/v1/subscriptions/current/read-only/').func
        self.assertTrue(view.view_initkwargs['read_only'])
        subscriptions.select_related.return_value.filter.return_value.first.return_value = None
        response = CurrentSubscriptionView(read_only=True).get(Mock())
        self.assertEqual(response.data['data']['status'], 'No subscription')
        subscriptions.create.assert_not_called()

    @patch('apps.subscriptions.views.Invoice.objects')
    def test_invoices_are_read_only(self, invoices):
        view = resolve('/api/v1/subscriptions/invoices/read-only/').func
        self.assertTrue(view.initkwargs['read_only'])
        instance = InvoiceViewSet(read_only=True)
        instance.request = Mock()
        instance.get_queryset()
        invoices.filter.assert_called_once_with(business=instance.request.business, subscription__business=instance.request.business)
        invoices.get_or_create.assert_not_called()

    @patch('apps.businesses.models.Business.objects')
    @patch('apps.employees.models.Employee.objects')
    def test_support_overview_excludes_billing(self, employees, businesses):
        businesses.count.return_value = 4
        businesses.filter.return_value.count.return_value = 3
        employees.count.return_value = 20
        user = Mock(is_superuser=False)
        user.user_roles.filter.return_value.exists.side_effect = [True, False]
        response = PlatformSubscriptionOverview().get(SimpleNamespace(user=user))
        self.assertNotIn('plans', response.data['data'])
        self.assertNotIn('mrr', response.data['data']['metrics'])
        self.assertEqual(response.data['data']['metrics']['active_companies'], 3)

    @patch('apps.businesses.views.Business.objects.select_for_update')
    def test_stale_tenant_toggle_is_rejected(self, lock):
        view = BusinessViewSet()
        view.get_object = Mock(return_value=SimpleNamespace(pk=1))
        row = Mock(is_active=False)
        lock.return_value.get.return_value = row
        response = BusinessViewSet.toggle_status.__wrapped__(view, Mock(data={'expected_active': True}))
        self.assertEqual(response.status_code, 409)
        row.save.assert_not_called()

    def test_support_tenant_list_omits_billing(self):
        view = BusinessViewSet()
        view.action, view.format_kwarg = 'list', None
        user = Mock(is_superuser=False)
        user.user_roles.filter.return_value.values_list.return_value = ['SUPPORT_ADMIN']
        view.request = SimpleNamespace(user=user)
        fields = view.get_serializer(many=True).child.fields
        self.assertIn('is_active', fields)
        self.assertNotIn('plan_price', fields)
        self.assertNotIn('billing_cycle', fields)
