from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Permission, Role, User, UserRole
from apps.businesses.models import Business, BusinessMembership
from apps.expenses.models import CashTransaction, ExpenseCategory

TX = '/api/v1/expenses/transactions/'
BALANCE = '/api/v1/expenses/balance/'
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
def cash_env(db):
    business = Business.objects.create(name='CashCo')
    category = ExpenseCategory.objects.create(business=business, name='General', code='GEN', type='EXPENSE')
    clerk = make_member(business, 'clerk@cash.test', 'ACCOUNTANT', ['expense.view', 'expense.create'])
    owner = make_member(business, 'owner@cash.test', 'BUSINESS_OWNER', [
        'expense.view', 'expense.create', 'expense.approve', 'report.view',
    ])
    client = APIClient()
    client.force_authenticate(owner)
    return client, business, category, clerk, owner


def test_backdated_entry_recomputes_chronological_balances_and_reports(cash_env):
    client, business, category, _, _ = cash_env

    # Record Nov 10 first (+1000), then Nov 15 (-200), then backdate Nov 05 (+500).
    t10 = client.post(TX, {
        'type': 'CASH_IN', 'amount': '1000.00', 'date': '2025-11-10',
        'description': 'Opening seed', 'category': str(category.pk), 'reference': 'REF-10',
    }, format='json').json()
    t15 = client.post(TX, {
        'type': 'CASH_OUT', 'amount': '200.00', 'date': '2025-11-15',
        'description': 'Supplies', 'category': str(category.pk), 'reference': 'REF-15',
    }, format='json').json()
    t05 = client.post(TX, {
        'type': 'CASH_IN', 'amount': '500.00', 'date': '2025-11-05',
        'description': 'Backdated deposit', 'category': str(category.pk), 'reference': 'REF-05',
    }, format='json').json()

    assert Decimal(t05['balance_after']) == Decimal('500.00')
    assert Decimal(CashTransaction.objects.get(pk=t10['id']).balance_after) == Decimal('1500.00')
    assert Decimal(CashTransaction.objects.get(pk=t15['id']).balance_after) == Decimal('1300.00')
    assert Decimal(client.get(BALANCE).json()['data']['current_balance']) == Decimal('1300.00')
    assert Decimal(str(client.get(LEDGER, {'month': '2025-11'}).json()['financials']['cash']['closing'])) == Decimal('1300.00')
    assert Decimal(str(client.get(OVERVIEW, {'month': '2025-11'}).json()['data']['financials']['cash']['closing'])) == Decimal('1300.00')


def test_duplicate_reference_retry_is_idempotent_and_mismatch_conflicts(cash_env):
    client, business, category, _, _ = cash_env
    payload = {
        'type': 'CASH_IN', 'amount': '750.00', 'date': '2025-11-10',
        'description': 'Deposit', 'category': str(category.pk), 'reference': 'VCH-100',
    }
    first = client.post(TX, payload, format='json')
    assert first.status_code == 201
    retry = client.post(TX, payload, format='json')
    assert retry.status_code == 201
    assert retry.json()['id'] == first.json()['id']
    assert CashTransaction.objects.filter(business=business).count() == 1
    assert Decimal(client.get(BALANCE).json()['data']['current_balance']) == Decimal('750.00')

    # Reusing the same reference with different financial terms returns 409.
    conflict = client.post(TX, {**payload, 'amount': '800.00'}, format='json')
    assert conflict.status_code == 409
    assert CashTransaction.objects.filter(business=business).count() == 1

    # Reserved REV: prefix rejected on normal creation.
    reserved = client.post(TX, {**payload, 'reference': 'REV:manual'}, format='json')
    assert reserved.status_code == 400
    assert 'reference' in reserved.json()['error']['details']


def test_edit_and_reversal_policy_preserves_ledger_and_balances(cash_env):
    client, business, category, clerk, owner = cash_env
    created = client.post(TX, {
        'type': 'CASH_OUT', 'amount': '300.00', 'date': '2025-11-10',
        'description': 'Vendor payment', 'category': str(category.pk), 'reference': 'PAY-1',
    }, format='json').json()
    tx_id = created['id']

    # Descriptive update (and sending unchanged amount) is allowed.
    assert client.patch(f'{TX}{tx_id}/', {
        'description': 'Vendor payment updated', 'amount': '300.00',
    }, format='json').status_code == 200

    # Changing financial terms or deleting is blocked with 409.
    for bad_patch in (
        {'amount': '350.00'}, {'type': 'CASH_IN'}, {'date': '2025-11-11'}, {'reference': 'PAY-2'},
    ):
        assert client.patch(f'{TX}{tx_id}/', bad_patch, format='json').status_code == 409
    assert client.delete(f'{TX}{tx_id}/').status_code == 409

    # Reversal requires expense.approve.
    client.force_authenticate(clerk)
    assert client.post(f'{TX}{tx_id}/reverse/', {'reason': 'Wrong entry'}, format='json').status_code == 403

    # Earlier reversal date rejected.
    client.force_authenticate(owner)
    assert client.post(f'{TX}{tx_id}/reverse/', {'date': '2025-11-09'}, format='json').status_code == 400

    # Reversal succeeds, keeps original row, and nets balance/ledger/reports to 0.00.
    rev = client.post(f'{TX}{tx_id}/reverse/', {'reason': 'Duplicate vendor bill'}, format='json')
    assert rev.status_code == 201
    rev_id = rev.json()['data']['id']
    assert rev.json()['data']['reference'] == f'REV:{tx_id}'
    assert rev.json()['data']['type'] == 'CASH_IN'
    assert Decimal(rev.json()['data']['balance_after']) == Decimal('0.00')
    assert Decimal(client.get(BALANCE).json()['data']['current_balance']) == Decimal('0.00')
    assert Decimal(str(client.get(LEDGER, {'month': '2025-11'}).json()['financials']['cash']['closing'])) == Decimal('0.00')
    assert CashTransaction.objects.filter(business=business).count() == 2

    # Double reversal and reversing a reversal are blocked with 409.
    assert client.post(f'{TX}{tx_id}/reverse/', {}, format='json').status_code == 409
    assert client.post(f'{TX}{rev_id}/reverse/', {}, format='json').status_code == 409
