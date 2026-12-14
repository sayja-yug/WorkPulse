from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError

from apps.advances.views import AdvanceViewSet, Advance
from apps.payroll.views import PayrollRunViewSet, PayrollRun


class FinanceTransitionTests(SimpleTestCase):
    def test_repeated_decisions_are_rejected_before_writes(self):
        for model, view, action, status in [
            (Advance, AdvanceViewSet, 'approve', 'APPROVED'),
            (Advance, AdvanceViewSet, 'reject', 'DISBURSED'),
            (Advance, AdvanceViewSet, 'disburse', 'PENDING'),
            (Advance, AdvanceViewSet, 'disburse', 'DISBURSED'),
            (PayrollRun, PayrollRunViewSet, 'calculate', 'APPROVED'),
            (PayrollRun, PayrollRunViewSet, 'approve', 'DRAFT'),
            (PayrollRun, PayrollRunViewSet, 'approve', 'APPROVED'),
            (PayrollRun, PayrollRunViewSet, 'disburse', 'REVIEW'),
            (PayrollRun, PayrollRunViewSet, 'disburse', 'LOCKED'),
        ]:
            with self.subTest(model=model, action=action, status=status):
                instance = view()
                instance.get_object = Mock(return_value=SimpleNamespace(pk=1, business_id=2))
                with patch.object(model.objects, 'select_for_update') as lock:
                    lock.return_value.get.return_value = SimpleNamespace(status=status, pay_date='2026-12-14')
                    with self.assertRaises(ValidationError):
                        # Exercise the action without opening the database transaction.
                        getattr(view, action).__wrapped__(instance, None)
                    lock.return_value.get.assert_called_once_with(pk=1, business_id=2)

    def test_pending_advance_can_be_approved_once(self):
        view = AdvanceViewSet()
        view.get_object = Mock(return_value=SimpleNamespace(pk=1, business_id=2))
        row = Mock(status='PENDING')
        with patch.object(Advance.objects, 'select_for_update') as lock, patch(
            'apps.advances.views.notify_employee'
        ) as notify, patch('apps.advances.views.AdvanceSerializer'):
            lock.return_value.get.return_value = row
            row.amount = 100
            AdvanceViewSet.approve.__wrapped__(view, Mock())
            self.assertEqual(row.status, 'APPROVED')
            with self.assertRaises(ValidationError):
                AdvanceViewSet.approve.__wrapped__(view, Mock())
            notify.assert_called_once()
            row.save.assert_called_once()
