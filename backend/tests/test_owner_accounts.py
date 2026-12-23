import secrets
from uuid import uuid4

from django.test import TestCase
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.branches.models import Branch
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee


class OwnerAccounts(TestCase):
    url = '/api/v1/auth/register/'

    def test_provisioning_and_boundaries(self):
        key = uuid4().hex
        company = Business.objects.create(name='Onboarding ' + key)
        other = Business.objects.create(name='Other ' + key)
        owner = User.objects.create_user(email=key+'@example.test', first_name='Owner')
        membership = BusinessMembership.objects.create(user=owner, business=company, is_owner=True)
        owner_role, _ = Role.objects.get_or_create(code='BUSINESS_OWNER', is_system=True, defaults={'name': 'Owner'})
        for code in ['employee.create', 'role.assign']:
            permission, _ = Permission.objects.get_or_create(code=code, defaults={'name': code, 'module': code.split('.')[0]})
            if not owner_role.permissions.filter(pk=permission.pk).exists():
                owner_role.permissions.add(permission)
        UserRole.objects.create(role=owner_role, business=company, user=owner)
        role, _ = Role.objects.get_or_create(code='BRANCH_MANAGER', is_system=True, defaults={'name': 'Branch manager'})
        branch = Branch.objects.create(business=company, name='HQ', code='HQ')
        foreign = Branch.objects.create(business=other, name='Other', code='OTHER')
        outsider = Role.objects.create(business=other, name='External', code='OTHER')
        custom = Role.objects.create(business=company, name='Reviewer', code='REVIEWER')
        client = APIClient(HTTP_X_BUSINESS_ID=str(company.pk))
        self.assertIn(client.post(self.url, {}, format='json').status_code, [401, 403])
        client.force_authenticate(owner)
        session = client.get('/api/v1/auth/me/?include=session')
        self.assertTrue(session.data['data']['businesses'][0]['is_owner'])
        options = client.get(self.url).data['data']
        choices = {r['id'] for r in options['roles']}
        self.assertIn(custom.pk, choices)
        self.assertNotIn(outsider.pk, choices)
        self.assertNotIn(owner_role.pk, choices)
        password = secrets.token_urlsafe(20)
        payload = dict(first_name='Tester', email='staff'+key+'@example.test', role_id=str(role.pk),
                       branch_id=str(branch.pk), password=password, password_confirm=password)
        for fields, status in [({'role_id': str(owner_role.pk)}, 403), ({'role_id': str(outsider.pk)}, 403),
                               ({'branch_id': str(foreign.pk)}, 400), ({'password_confirm': 'bad'}, 400)]:
            self.assertEqual(client.post(self.url, {**payload, **fields}, format='json').status_code, status)
        self.assertFalse(User.objects.filter(email=payload['email']).exists())
        response = client.post(self.url, payload, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertNotIn('tokens', response.data['data'])
        user = User.objects.get(email=payload['email'])
        self.assertTrue(user.check_password(password))
        self.assertFalse(user.is_superuser or user.is_staff)
        self.assertTrue(Employee.objects.filter(business=company, user=user, branch=branch).exists())
        self.assertTrue(UserRole.objects.filter(user=user, role=role, branch=branch, business=company).exists())
        self.assertFalse(user.business_memberships.get().is_owner)
        self.assertEqual(client.post(self.url, payload, format='json').status_code, 400)
        from apps.employees.services import business_today
        record = Employee.objects.create(business=company, employee_code='WP-102', first_name='Existing',
                                         branch=branch, joining_date=business_today(company))
        link = {**payload, 'email': 'link'+key+'@example.test', 'employee_id': str(record.pk),
                'role_id': str(custom.pk)}
        self.assertEqual(client.post(self.url, link, format='json').status_code, 201)
        record.refresh_from_db()
        self.assertTrue(UserRole.objects.filter(user=record.user, role=custom, business=company).exists())
        self.assertEqual(Employee.objects.filter(business=company).count(), 2)
        membership.is_owner = False
        membership.save(update_fields=['is_owner'])
        self.assertEqual(client.post(self.url, payload, format='json').status_code, 403)
        client.force_authenticate(user)
        self.assertEqual(client.get(self.url).status_code, 403)
