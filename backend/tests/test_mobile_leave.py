from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError

from apps.leaves.models import LeaveRequest
from apps.leaves.services import LeaveService


class LeaveDecisionTests(SimpleTestCase):
    @patch('apps.leaves.services.LeaveRequest.objects.select_for_update')
    def test_uses_locked_row(self, lock):
        pending = SimpleNamespace(pk=1, status=LeaveRequest.Status.PENDING)
        lock.return_value.get.return_value = pending
        self.assertIs(LeaveService._lock_pending(SimpleNamespace(pk=1)), pending)
        lock.return_value.get.assert_called_once_with(pk=1)

    @patch('apps.leaves.services.LeaveRequest.objects.select_for_update')
    def test_stale_pending_copy_cannot_be_decided_again(self, lock):
        for status in ('APPROVED', 'REJECTED', 'CANCELLED'):
            lock.return_value.get.return_value = SimpleNamespace(status=status)
            for decide in (LeaveService.approve_leave, LeaveService.reject_leave):
                with self.subTest(status=status, decision=decide.__name__):
                    stale = SimpleNamespace(pk=1, status='PENDING')
                    # Skip transaction setup to keep this test database-free.
                    with self.assertRaises(ValidationError):
                        decide.__wrapped__(LeaveService, stale, None)
