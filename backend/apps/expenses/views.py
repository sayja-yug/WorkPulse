from collections.abc import Mapping

from drf_spectacular.utils import extend_schema
from rest_framework import permissions, status, views, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from common.mixins import TenantViewSetMixin
from common.pagination import StandardResultsSetPagination
from common.permissions import HasPermission
from common.query import LedgerQuery, validated_query

from .finance import company_grants, ledger_entries, month_range, monthly_finance
from .schema import LEDGER, responses
from .models import ExpenseCategory, Expense, CashTransaction
from .serializers import (
    ExpenseCategorySerializer,
    ExpenseSerializer,
    CashTransactionSerializer
)
from .services import CashbookService


class ExpenseCategoryViewSet(TenantViewSetMixin, viewsets.ModelViewSet):
    serializer_class = ExpenseCategorySerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['expense.view'], 'write': ['expense.create'], 'approve': ['expense.approve']}
    queryset = ExpenseCategory.objects.all()
    filterset_fields = ['type', 'is_active']


class ExpenseViewSet(TenantViewSetMixin, viewsets.ModelViewSet):
    serializer_class = ExpenseSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['expense.view'], 'write': ['expense.create'], 'approve': ['expense.approve']}
    queryset = Expense.objects.select_related('category', 'created_by').all()
    filterset_fields = ['category', 'status', 'payment_mode', 'date']

    def create(self, request, *args, **kwargs):
        # Gracefully handle cash transactions posted to /api/v1/expenses/
        if isinstance(request.data, Mapping) and request.data.get('type') in ['CASH_IN', 'CASH_OUT']:
            form = CashTransactionSerializer(data=request.data, context=self.get_serializer_context())
            form.is_valid(raise_exception=True)
            self.perform_create(form)
            return Response({'success': True, 'data': form.data}, status=status.HTTP_201_CREATED)

        return super().create(request, *args, **kwargs)

    def perform_create(self, serializer):
        serializer.save(business=self.request.business, created_by=self.request.user)

    @action(detail=True, methods=['patch'])
    def approve(self, request, pk=None):
        expense = self.get_object()
        expense.status = Expense.Status.APPROVED
        expense.approved_by = request.user
        expense.save(update_fields=['status', 'approved_by', 'updated_at'])
        return Response({'success': True, 'data': ExpenseSerializer(expense).data})


class CashTransactionViewSet(TenantViewSetMixin, viewsets.ModelViewSet):
    serializer_class = CashTransactionSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['expense.view'], 'write': ['expense.create'], 'approve': ['expense.approve']}
    queryset = CashTransaction.objects.select_related('category', 'created_by').all()
    filterset_fields = ['type', 'category', 'date']

    def perform_create(self, serializer):
        serializer.save(business=self.request.business, created_by=self.request.user)


class CashbookBalanceView(views.APIView):
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    permission_map = {'read': ['expense.view'], 'write': ['expense.create'], 'approve': ['expense.approve']}

    def get(self, request):
        business = request.business
        grants = company_grants(request.user, business)
        balance = CashbookService.get_current_balance(business, include_payroll='payroll.view' in grants)
        return Response({'success': True, 'data': {'current_balance': str(balance)}},
                        headers={'Cache-Control': 'private, no-store'})


class MonthlyLedgerView(views.APIView):
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    required_permissions = ['expense.view']

    @extend_schema(parameters=[LedgerQuery], responses=responses(LEDGER, paginated=True))
    def get(self, request):
        business = request.business
        grants = company_grants(request.user, business)
        if 'expense.view' not in grants:
            raise PermissionDenied('Company-wide expense access is required.')
        query = validated_query(request, LedgerQuery)
        period = month_range(business, query.get('month'))
        paginator = StandardResultsSetPagination()
        rows = ledger_entries(business, period, 'payroll.view' in grants)
        page = paginator.paginate_queryset(rows, request)
        response = paginator.get_paginated_response(page)
        response.data['financials'] = monthly_finance(business, period, grants)
        response['Cache-Control'] = 'private, no-store'
        return response
