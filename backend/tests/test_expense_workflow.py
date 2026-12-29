from datetime import date
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.businesses.models import Business, BusinessMembership
from apps.expenses.models import Expense, ExpenseCategory

EXPENSES = '/api/v1/expenses/'
LEDGER = '/api/v1/expenses/ledger/'
OVERVIEW = '/api/v1/reports/overview/'


def make_member(business, email, role_code, grants):
    user = User.objects.create_user(email=email, active_business=business)
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'module': code.split('.')[0], 'name': code})
    BusinessMembership.objects.create(
        user=user, business=business, granted_permissions=grants, is_owner=role_code == 'BUSINESS_OWNER',
    )
    role, _ = Role.objects.get_or_create(code=role_code, is_system=True, defaults={'name': role_code})
    UserRole.objects.create(user=user, business=business, role=role)
    return user


@pytest.fixture
def exp_env(db):
    business = Business.objects.create(name='ExpenseCo')
    category = ExpenseCategory.objects.create(business=business, name='Supplies', code='SUP', type='EXPENSE')
    submitter = make_member(business, 'staff@exp.test', 'ACCOUNTANT', ['expense.view', 'expense.create'])
    reviewer = make_member(business, 'owner@exp.test', 'BUSINESS_OWNER', [
        'expense.view', 'expense.create', 'expense.approve', 'report.view',
    ])
    client = APIClient()
    return client, business, category, submitter, reviewer


def test_submitter_cannot_set_approval_and_approved_amount_is_immutable(exp_env):
    client, _, category, submitter, reviewer = exp_env

    client.force_authenticate(submitter)
    created = client.post(EXPENSES, {
        'category': str(category.pk), 'amount': '400.00', 'description': 'Printer ink',
        'date': '2025-11-10', 'status': 'APPROVED', 'approved_by': str(reviewer.pk),
    }, format='json')
    assert created.status_code == 201
    assert 'no-store' in created['Cache-Control']
    exp_id = created.json()['id']
    row = Expense.objects.get(pk=exp_id)
    assert row.status == 'PENDING' and row.approved_by is None and row.created_by == submitter

    # Pending expense can be edited, but status/approved_by remain ignored.
    edited = client.patch(f'{EXPENSES}{exp_id}/', {
        'amount': '500.00', 'status': 'APPROVED', 'approved_by': str(reviewer.pk),
    }, format='json')
    assert edited.status_code == 200
    row.refresh_from_db()
    assert row.amount == Decimal('500.00') and row.status == 'PENDING' and row.approved_by is None

    # Submitter without expense.approve cannot approve or reject.
    assert client.patch(f'{EXPENSES}{exp_id}/approve/', {}, format='json').status_code == 403
    assert client.patch(f'{EXPENSES}{exp_id}/reject/', {}, format='json').status_code == 403

    # Reviewer approves once -> amount appears in reports and ledger.
    client.force_authenticate(reviewer)
    approved = client.patch(f'{EXPENSES}{exp_id}/approve/', {}, format='json')
    assert approved.status_code == 200
    assert approved.json()['data']['status'] == 'APPROVED'
    assert approved.json()['data']['approved_by'] == str(reviewer.pk)

    assert Decimal(str(client.get(OVERVIEW, {'month': '2025-11'}).json()['data']['financials']['approved_expenses'])) == Decimal('500.00')
    assert Decimal(str(client.get(LEDGER, {'month': '2025-11'}).json()['financials']['approved_expenses'])) == Decimal('500.00')

    # Duplicate decisions, ordinary edits, and deletes are blocked with 409; reports stay at 500.00.
    assert client.patch(f'{EXPENSES}{exp_id}/approve/', {}, format='json').status_code == 409
    assert client.patch(f'{EXPENSES}{exp_id}/reject/', {}, format='json').status_code == 409
    assert client.patch(f'{EXPENSES}{exp_id}/', {'amount': '9999.00'}, format='json').status_code == 409
    assert client.delete(f'{EXPENSES}{exp_id}/').status_code == 409
    assert Decimal(str(client.get(OVERVIEW, {'month': '2025-11'}).json()['data']['financials']['approved_expenses'])) == Decimal('500.00')
    assert Decimal(str(client.get(LEDGER, {'month': '2025-11'}).json()['financials']['approved_expenses'])) == Decimal('500.00')


def test_self_review_and_rejected_expense_guards(exp_env):
    client, _, category, submitter, reviewer = exp_env

    # Reviewer cannot approve/reject their own submission.
    client.force_authenticate(reviewer)
    own = client.post(EXPENSES, {
        'category': str(category.pk), 'amount': '250.00', 'description': 'Own claim', 'date': '2025-11-11',
    }, format='json').json()
    assert client.patch(f'{EXPENSES}{own["id"]}/approve/', {}, format='json').status_code == 403
    assert client.patch(f'{EXPENSES}{own["id"]}/reject/', {}, format='json').status_code == 403

    # Submitter creates a second expense; reviewer rejects it -> excluded from reports and locked.
    client.force_authenticate(submitter)
    second = client.post(EXPENSES, {
        'category': str(category.pk), 'amount': '300.00', 'description': 'Denied claim', 'date': '2025-11-12',
    }, format='json').json()
    client.force_authenticate(reviewer)
    assert client.patch(f'{EXPENSES}{second["id"]}/reject/', {}, format='json').status_code == 200
    assert client.patch(f'{EXPENSES}{second["id"]}/approve/', {}, format='json').status_code == 409
    assert client.patch(f'{EXPENSES}{second["id"]}/', {'amount': '10.00'}, format='json').status_code == 409
    assert client.delete(f'{EXPENSES}{second["id"]}/').status_code == 409
    assert Decimal(str(client.get(OVERVIEW, {'month': '2025-11'}).json()['data']['financials']['approved_expenses'])) == Decimal('0.00')
