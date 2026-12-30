from datetime import date
from decimal import Decimal

import pytest
from rest_framework.test import APIClient, APIRequestFactory

from apps.accounts.models import Permission, Role, User, UserRole
from apps.businesses.models import Business, BusinessMembership
from apps.employees.models import Employee
from apps.expenses.models import CashTransaction
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun, SalaryPayment
from apps.payroll.serializers import SalaryPaymentSerializer
from apps.payroll.services import PayrollService

RUNS = '/api/v1/payroll/runs/'
PAYMENTS = '/api/v1/payroll/payments/'
BALANCE = '/api/v1/expenses/balance/'
LEDGER = '/api/v1/expenses/ledger/'


def make_owner(business):
    grants = ['payroll.view', 'payroll.calculate', 'payroll.approve', 'expense.view', 'expense.create']
    user = User.objects.create_user(email='owner@pay.test', active_business=business)
    for code in grants:
        Permission.objects.get_or_create(code=code, defaults={'module': code.split('.')[0], 'name': code})
    BusinessMembership.objects.create(user=user, business=business, granted_permissions=grants, is_owner=True)
    role, _ = Role.objects.get_or_create(code='BUSINESS_OWNER', is_system=True, defaults={'name': 'BUSINESS_OWNER'})
    UserRole.objects.create(user=user, business=business, role=role)
    return user


@pytest.fixture
def pay_env(db):
    business = Business.objects.create(name='PayLifeCo', timezone='Asia/Kolkata')
    owner = make_owner(business)
    emp = Employee.objects.create(
        business=business, first_name='Meera', employee_code='P1',
        salary_type='MONTHLY', joining_date=date(2025, 1, 1),
    )
    EmployeeSalaryStructure.objects.create(
        business=business, employee=emp, base_salary=Decimal('10000.00'),
        effective_from=date(2025, 1, 1), is_current=True,
    )
    CashTransaction.objects.create(
        business=business, type='CASH_IN', amount=Decimal('20000.00'),
        description='Opening cash', date=date(2025, 5, 1),
        balance_after=Decimal('20000.00'), created_by=owner,
    )
    run = PayrollRun.objects.create(
        business=business, name='May 2025', period_start=date(2025, 5, 1), period_end=date(2025, 5, 31),
    )
    client = APIClient()
    client.force_authenticate(owner)
    return client, business, owner, emp, run


def test_single_payment_lifecycle_and_cashbook_reconciliation(pay_env):
    client, business, owner, emp, run = pay_env

    # Cannot disburse DRAFT or REVIEW runs.
    assert client.post(f'{RUNS}{run.pk}/disburse/', {'payment_date': '2025-05-31'}, format='json').status_code == 400
    assert client.post(f'{RUNS}{run.pk}/calculate/').status_code == 200
    assert client.post(f'{RUNS}{run.pk}/disburse/', {'payment_date': '2025-05-31'}, format='json').status_code == 400

    # Direct POST to payments endpoint is blocked even for approved runs.
    assert client.post(f'{RUNS}{run.pk}/approve/').status_code == 200
    item = run.items.get(employee=emp)
    assert client.post(PAYMENTS, {
        'payroll_item': str(item.pk), 'employee': str(emp.pk),
        'amount': '1.00', 'payment_date': '2025-05-31', 'status': 'COMPLETED',
    }, format='json').status_code == 405

    # Disburse once -> exact net_salary payment created, cashbook and ledger match.
    res = client.post(f'{RUNS}{run.pk}/disburse/', {
        'payment_mode': 'BANK_TRANSFER', 'payment_date': '2025-05-31', 'reference_number': 'UTR-1',
    }, format='json')
    assert res.status_code == 200
    payment = SalaryPayment.objects.get(payroll_item=item)
    assert payment.amount == item.net_salary == Decimal('8300.00')
    assert payment.status == SalaryPayment.Status.COMPLETED
    assert Decimal(client.get(BALANCE).json()['data']['current_balance']) == Decimal('11700.00')
    assert Decimal(str(client.get(LEDGER, {'month': '2025-05'}).json()['financials']['cash']['payroll_paid'])) == Decimal('8300.00')
    assert Decimal(str(client.get(LEDGER, {'month': '2025-05'}).json()['financials']['cash']['closing'])) == Decimal('11700.00')

    # List/retrieve remain available (read-only), while direct edit/delete and retry disbursement are blocked.
    assert client.get(PAYMENTS).status_code == 200
    assert client.get(f'{PAYMENTS}{payment.pk}/').status_code == 200
    assert client.patch(f'{PAYMENTS}{payment.pk}/', {'amount': '1.00'}, format='json').status_code == 405
    assert client.put(f'{PAYMENTS}{payment.pk}/', {'amount': '1.00'}, format='json').status_code == 405
    assert client.delete(f'{PAYMENTS}{payment.pk}/').status_code == 405
    assert client.post(f'{RUNS}{run.pk}/disburse/', {'payment_date': '2025-05-31'}, format='json').status_code == 400
    assert SalaryPayment.objects.filter(payroll_item=item).count() == 1
    assert Decimal(client.get(BALANCE).json()['data']['current_balance']) == Decimal('11700.00')


def test_serializer_rejects_unapproved_duplicate_and_spoofed_fields(pay_env):
    _, business, _, emp, run = pay_env
    PayrollService.calculate_payroll_run(run)
    item = run.items.get(employee=emp)
    request = APIRequestFactory().post(PAYMENTS)
    request.business = business

    # Unapproved run rejected.
    form = SalaryPaymentSerializer(
        data={'payroll_item': str(item.pk), 'employee': str(emp.pk), 'payment_date': '2025-05-31',
              'amount': '1.00', 'status': 'FAILED'},
        context={'request': request},
    )
    assert not form.is_valid()
    assert 'payroll_item' in form.errors
    assert 'amount' not in form.validated_data
    assert 'status' not in form.validated_data
