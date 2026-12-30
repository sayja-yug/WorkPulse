from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from django.test import SimpleTestCase
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.accounts.views import RoleCreateView
from apps.businesses.views import BusinessViewSet


class CompanySetupTests(SimpleTestCase):
    def setUp(self):
        self.user = SimpleNamespace(is_authenticated=True, is_superuser=False, active_business_id=None)
        self.request = SimpleNamespace(user=self.user, headers={}, business=object())

    def allowed(self, action='create'):
        view = BusinessViewSet()
        view.action = action
        return all(p.has_permission(self.request, view) for p in view.get_permissions())

    def test_platform_superuser_needs_no_membership(self):
        self.assertFalse(self.allowed())
        self.user.is_superuser = True
        self.assertTrue(self.allowed())
        self.user.is_authenticated = False
        self.assertFalse(self.allowed())

    @patch('apps.businesses.models.BusinessMembership.objects.filter')
    def test_only_active_owner_can_create_and_cannot_toggle(self, memberships):
        company = uuid4()
        self.request.headers['X-Business-ID'] = str(company)
        query = memberships.return_value.select_related.return_value
        query.first.return_value = None
        self.assertFalse(self.allowed())
        member = SimpleNamespace(is_owner=False, business=object())
        query.first.return_value = member
        self.assertFalse(self.allowed())
        member.is_owner = True
        self.assertTrue(self.allowed())
        memberships.assert_called_with(user=self.user, business_id=company, is_active=True, business__is_active=True)
        self.assertFalse(self.allowed('toggle_status'))

    @patch('apps.businesses.views.transaction.on_commit', side_effect=lambda fn: fn())
    @patch('apps.businesses.views.cache.delete')
    @patch('apps.businesses.views.BusinessSerializer')
    @patch('apps.businesses.views.BusinessService.create_business_with_owner')
    def test_creator_owns_company_and_directory_refreshes(self, create, output, invalidate, on_commit):
        self.request.data = {'name': 'Operations'}
        view = BusinessViewSet()
        view.get_serializer = Mock(return_value=Mock(validated_data=self.request.data))
        output.return_value.data = {'id': 'new'}
        response = view.create.__wrapped__(view, self.request)
        create.assert_called_once_with(user=self.user, validated_data=self.request.data)
        on_commit.assert_called_once()
        invalidate.assert_called_once_with('wp:public_businesses')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['data']['id'], 'new')

    @patch('apps.accounts.views.PermissionService')
    @patch('apps.accounts.views.Role.objects.filter')
    def test_role_scope_and_permission_limits(self, roles, service):
        view = RoleCreateView()
        view.request = self.request
        roles.return_value.exists.return_value = False
        allowed = service.tenant_permissions.return_value.filter.return_value
        permission = uuid4()
        for count in (0, 1):
            allowed.count.return_value = count
            serializer = Mock(validated_data={'code': 'review', 'permission_ids': [permission]})
            if count == 0:
                with self.assertRaises(PermissionDenied):
                    RoleCreateView.perform_create.__wrapped__(view, serializer)
                serializer.save.assert_not_called()
            else:
                RoleCreateView.perform_create.__wrapped__(view, serializer)
                service.get_user_permissions.assert_called_with(self.user, self.request.business)
                serializer.save.assert_called_once_with(business=self.request.business, is_system=False, code='REVIEW')
                serializer.save.return_value.permissions.set.assert_called_once_with(allowed)
        with self.assertRaises(ValidationError):
            RoleCreateView.perform_create.__wrapped__(view, Mock(validated_data={'code': 'business_owner'}))
