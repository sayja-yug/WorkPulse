from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
from rest_framework.exceptions import ValidationError

from apps.accounts.models import User
from apps.advances.models import Advance, Loan, LoanRepayment
from apps.businesses.models import Business
from apps.employees.models import Employee
from apps.payroll.models import EmployeeSalaryStructure, PayrollRun, Payslip
from apps.payroll.services import PayrollService


@pytest.fixture
def loan_env(db):
    business = Business.objects.create(name='LoanCo', timezone='Asia/Kolkata')
    owner = User.objects.create_user(email='owner@loan.test', active_business=business)
    emp = Employee.objects.create(
        business=business, first_name='Kiran', employee_code='L1',
        salary_type='MONTHLY', joining_date=date(2025, 1, 1),
    )
    EmployeeSalaryStructure.objects.create(
        business=business, employee=emp, base_salary=Decimal('10000.00'),
        effective_from=date(2025, 1, 1), is_current=True,
    )
    advance = Advance.objects.create(
        business=business, employee=emp, amount=Decimal('500.00'),
        remaining_balance=Decimal('500.00'), monthly_deduction=Decimal('200.00'),
        status=Advance.Status.DISBURSED, paid_at=datetime(2025, 1, 10, tzinfo=timezone.utc),
    )
    loan = Loan.objects.create(
        business=business, employee=emp, amount=Decimal('1000.00'),
        tenure_months=3, emi_amount=Decimal('400.00'), reason='Medical',
        status=Loan.Status.ACTIVE, disbursed_at=datetime(2025, 1, 15, tzinfo=timezone.utc),
    )
    return business, owner, emp, advance, loan


def test_scheduled_partial_installment_repeat_calc_and_failed_approval(loan_env):
    business, owner, emp, advance, loan = loan_env

    # Month 1 (May): repeat calculation never writes repayments or alters balances.
    may = PayrollRun.objects.create(
        business=business, name='May 2025', period_start=date(2025, 5, 1), period_end=date(2025, 5, 31),
    )
    for _ in range(3):
        PayrollService.calculate_payroll_run(may)
    item = may.items.get(employee=emp)
    assert item.advance_deduction == Decimal('200.00')
    assert item.loan_deduction == Decimal('400.00')
    assert item.components.filter(component_name='Salary Advance Recovery', amount=Decimal('200.00')).exists()
    assert item.components.filter(component_name='Loan EMI Repayment', amount=Decimal('400.00')).exists()
    assert not LoanRepayment.objects.exists()

    # Failed approval rolls back cleanly without deducting the loan or advance.
    with patch.object(Payslip.objects, 'bulk_create', side_effect=RuntimeError('boom')):
        with pytest.raises(RuntimeError):
            PayrollService.approve_and_lock(may, owner)
    assert not LoanRepayment.objects.exists()
    advance.refresh_from_db()
    loan.refresh_from_db()
    assert advance.remaining_balance == Decimal('500.00')
    assert loan.status == Loan.Status.ACTIVE

    # Successful approval of May records one repayment of 400 (balance 600).
    may.refresh_from_db()
    PayrollService.approve_and_lock(may, owner)
    repayments = list(loan.repayments.all())
    assert len(repayments) == 1
    assert repayments[0].amount == Decimal('400.00')
    assert repayments[0].remaining_balance == Decimal('600.00')
    assert repayments[0].is_from_salary is True

    # A second run for the exact same May period cannot deduct the loan installment twice.
    may_dup = PayrollRun.objects.create(
        business=business, name='May Dup', period_start=date(2025, 5, 1), period_end=date(2025, 5, 31),
    )
    PayrollService.calculate_payroll_run(may_dup)
    assert may_dup.items.get(employee=emp).loan_deduction == Decimal('0.00')

    # Month 2 (June): 400 deducted -> balance 200.
    june = PayrollRun.objects.create(
        business=business, name='June 2025', period_start=date(2025, 6, 1), period_end=date(2025, 6, 30),
    )
    PayrollService.calculate_payroll_run(june)
    assert june.items.get(employee=emp).loan_deduction == Decimal('400.00')
    PayrollService.approve_and_lock(june, owner)
    assert loan.repayments.order_by('-payment_date', '-created_at').first().remaining_balance == Decimal('200.00')
    loan.refresh_from_db()
    assert loan.status == Loan.Status.ACTIVE

    # Month 3 (July): final partial installment of 200 closes the loan cleanly.
    july = PayrollRun.objects.create(
        business=business, name='July 2025', period_start=date(2025, 7, 1), period_end=date(2025, 7, 31),
    )
    PayrollService.calculate_payroll_run(july)
    j_item = july.items.get(employee=emp)
    assert j_item.loan_deduction == Decimal('200.00')
    assert j_item.advance_deduction == Decimal('100.00')  # remaining advance balance
    PayrollService.approve_and_lock(july, owner)
    loan.refresh_from_db()
    assert loan.status == Loan.Status.CLOSED and loan.closed_at is not None
    assert sum(loan.repayments.values_list('principal', flat=True)) == Decimal('1000.00')

    # Month 4 (August): closed loan deducts 0.
    aug = PayrollRun.objects.create(
        business=business, name='August 2025', period_start=date(2025, 8, 1), period_end=date(2025, 8, 31),
    )
    PayrollService.calculate_payroll_run(aug)
    assert aug.items.get(employee=emp).loan_deduction == Decimal('0.00')


def test_changed_loan_balance_blocks_stale_approval(loan_env):
    business, owner, emp, _, loan = loan_env
    may = PayrollRun.objects.create(
        business=business, name='May 2025', period_start=date(2025, 5, 1), period_end=date(2025, 5, 31),
    )
    PayrollService.calculate_payroll_run(may)
    assert may.items.get(employee=emp).loan_deduction == Decimal('400.00')

    # External cash repayment reduces balance below calculated EMI before approval.
    LoanRepayment.objects.create(
        loan=loan, amount=Decimal('900.00'), payment_date=date(2025, 5, 15),
        payment_mode='Cash', principal=Decimal('900.00'), interest=Decimal('0.00'),
        remaining_balance=Decimal('100.00'), is_from_salary=False,
    )
    with pytest.raises(ValidationError):
        PayrollService.approve_and_lock(may, owner)
    assert loan.repayments.count() == 1
    assert loan.status == Loan.Status.ACTIVE

    # Recalculating adjusts to the remaining 100 and succeeds.
    PayrollService.calculate_payroll_run(may)
    assert may.items.get(employee=emp).loan_deduction == Decimal('100.00')
    PayrollService.approve_and_lock(may, owner)
    loan.refresh_from_db()
    assert loan.status == Loan.Status.CLOSED
