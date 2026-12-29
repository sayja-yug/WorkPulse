from decimal import Decimal
from django.db import transaction
from django.db.models import Sum
from rest_framework.exceptions import APIException, ValidationError
from .models import CashTransaction


class CashbookConflict(APIException):
    status_code = 409
    default_detail = 'This cashbook change conflicts with an existing ledger entry.'


class CashbookService:
    REVERSAL_PREFIX = 'REV:'

    @classmethod
    def get_current_balance(cls, business, include_payroll=True):
        """Calculates net cashbook balance: total CASH_IN minus total CASH_OUT."""
        cash_in = CashTransaction.objects.filter(
            business=business,
            type=CashTransaction.Type.CASH_IN
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

        cash_out = CashTransaction.objects.filter(
            business=business,
            type=CashTransaction.Type.CASH_OUT
        ).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')

        if include_payroll:
            from .finance import payments
            cash_out += payments(business).aggregate(total=Sum('amount', default=Decimal('0.00')))['total']
        return cash_in - cash_out

    @classmethod
    def recalculate_balances(cls, business):
        """Recompute stored running balances in chronological ledger order."""
        running = Decimal('0.00')
        changed = []
        rows = CashTransaction.objects.filter(business=business).only(
            'id', 'type', 'amount', 'balance_after',
        ).order_by('date', 'created_at', 'pk')
        for row in rows.iterator(chunk_size=500):
            if row.type == CashTransaction.Type.CASH_IN:
                running += row.amount
            else:
                running -= row.amount
            if row.balance_after != running:
                row.balance_after = running
                changed.append(row)
        if changed:
            CashTransaction.objects.bulk_update(changed, ['balance_after'], batch_size=200)
        return running

    @classmethod
    @transaction.atomic
    def record_transaction(cls, business, tx_type, amount, description, date, created_by, category=None, payment_mode='Cash', reference=''):
        # Lock the business row to serialize running-balance updates and duplicate checks.
        type(business).objects.select_for_update().get(pk=business.pk)
        dec_amount = Decimal(str(amount)).quantize(Decimal('0.01'))
        ref = (reference or '').strip()

        if ref:
            existing = CashTransaction.objects.filter(business=business, reference=ref).first()
            if existing:
                if (existing.type == tx_type and existing.amount == dec_amount and existing.date == date):
                    return existing
                raise CashbookConflict('This reference was already used for a different cash entry.')

        tx = CashTransaction.objects.create(
            business=business,
            type=tx_type,
            amount=dec_amount,
            category=category,
            description=description,
            payment_mode=payment_mode,
            reference=ref,
            date=date,
            balance_after=Decimal('0.00'),
            created_by=created_by
        )
        cls.recalculate_balances(business)
        tx.refresh_from_db(fields=['balance_after'])
        return tx

    @classmethod
    @transaction.atomic
    def reverse_transaction(cls, original, user, reason='', reversal_date=None):
        """Post an opposing reversal entry while keeping the original ledger row intact."""
        business = original.business
        type(business).objects.select_for_update().get(pk=business.pk)
        current = CashTransaction.objects.select_for_update().get(pk=original.pk, business=business)
        if current.reference.startswith(cls.REVERSAL_PREFIX):
            raise CashbookConflict('A reversal entry cannot be reversed again.')
        reversal_ref = f'{cls.REVERSAL_PREFIX}{current.pk}'
        if CashTransaction.objects.filter(business=business, reference=reversal_ref).exists():
            raise CashbookConflict('This cash entry has already been reversed.')
        note = (reason or '').strip()
        description = f'Reversal of: {current.description}'
        if note:
            description = f'{description} ({note})'
        opposite = (
            CashTransaction.Type.CASH_OUT
            if current.type == CashTransaction.Type.CASH_IN
            else CashTransaction.Type.CASH_IN
        )
        entry_date = reversal_date or current.date
        if entry_date < current.date:
            raise ValidationError({'date': ['Reversal date cannot be earlier than the original entry date.']})
        return cls.record_transaction(
            business=business,
            tx_type=opposite,
            amount=current.amount,
            description=description,
            date=entry_date,
            created_by=user,
            category=current.category,
            payment_mode=current.payment_mode,
            reference=reversal_ref,
        )

