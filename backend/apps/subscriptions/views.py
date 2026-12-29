from decimal import Decimal

from django.db.models import Count, Prefetch, Q
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers, status, views, viewsets
from rest_framework.response import Response

from common.mixins import PrivateListMixin, PrivateResponseMixin
from common.permissions import HasPermission
from common.query import validated_query
from common.schema import fields, obj, responses, success
from .models import Invoice, Subscription, SubscriptionPlan
from .serializers import InvoiceSerializer, SubscriptionPlanSerializer, SubscriptionSerializer


class SubscriptionPlanViewSet(PrivateListMixin, viewsets.ReadOnlyModelViewSet):
    serializer_class = SubscriptionPlanSerializer
    permission_classes = [permissions.AllowAny]
    queryset = SubscriptionPlan.objects.filter(is_active=True).order_by('monthly_price', 'pk')


class CurrentSubscriptionView(PrivateResponseMixin, views.APIView):
    read_only = True
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    required_permissions = ['subscription.view']

    @extend_schema(responses=responses(success(obj(
        **fields('string', 'status plan_name plan_code billing_cycle current_period_end monthly_price annual_price'),
        **fields('integer', 'max_employees max_branches'),
    ))))
    def get(self, request):
        sub = Subscription.objects.select_related('business', 'plan').filter(business=request.business).first()
        data = SubscriptionSerializer(sub).data if sub else {'status': 'No subscription'}
        return Response({'success': True, 'data': data})


class InvoiceViewSet(PrivateListMixin, viewsets.ReadOnlyModelViewSet):
    read_only = True
    serializer_class = InvoiceSerializer
    permission_classes = [permissions.IsAuthenticated, HasPermission]
    required_permissions = ['subscription.view']

    def get_queryset(self):
        business = getattr(self.request, 'business', None)
        if not business:
            return Invoice.objects.none()
        return Invoice.objects.filter(
            business=business, subscription__business=business,
        ).select_related('business', 'subscription__plan').order_by('-created_at', 'pk')


class OverviewQuery(serializers.Serializer):
    preview = serializers.BooleanField(default=False, required=False)


class PlatformSubscriptionOverview(PrivateResponseMixin, views.APIView):
    """Platform-level subscription and company telemetry for Super Admin, Support, and Billing Admin."""
    permission_classes = [permissions.IsAuthenticated]

    @extend_schema(parameters=[OverviewQuery], responses=responses(success(obj(
        metrics=obj(**fields('integer', 'total_companies active_companies suspended_companies total_employees paid_companies'),
                    **fields('number', 'mrr arr')), plans={'type': 'array', 'items': {'type': 'object'}},
    ))))
    def get(self, request):
        user = request.user
        if not (user.is_superuser or user.user_roles.filter(role__is_system=True, role__is_active=True, role__code__in=['SUPER_ADMIN', 'SUPPORT_ADMIN', 'BILLING_ADMIN']).exists()):
            return Response({'success': False, 'error': {'message': 'Restricted to Platform Administrators.'}}, status=status.HTTP_403_FORBIDDEN)

        from apps.businesses.models import Business
        from apps.employees.models import Employee

        total_companies = Business.objects.count()
        active_companies = Business.objects.filter(is_active=True).count()
        suspended_companies = total_companies - active_companies
        total_employees = Employee.objects.count()

        if not user.is_superuser and not user.user_roles.filter(
            role__is_active=True, role__is_system=True, role__code__in=['SUPER_ADMIN', 'BILLING_ADMIN']
        ).exists():
            return Response({'success': True, 'data': {'metrics': {
                'total_companies': total_companies, 'active_companies': active_companies,
                'suspended_companies': suspended_companies, 'total_employees': total_employees,
            }}})

        preview = validated_query(request, OverviewQuery)['preview']
        eligible = Q(subscriptions__status='ACTIVE', subscriptions__business__is_active=True)
        subscriptions = Subscription.objects.filter(
            status='ACTIVE', business__is_active=True,
        ).select_related('business').order_by('business__name', 'pk')
        plans = SubscriptionPlan.objects.filter(is_active=True).annotate(
            monthly=Count('subscriptions', filter=eligible & Q(subscriptions__billing_cycle='MONTHLY')),
            annual=Count('subscriptions', filter=eligible & Q(subscriptions__billing_cycle='ANNUAL')),
        ).prefetch_related(Prefetch(
            'subscriptions', queryset=subscriptions[:2] if preview else subscriptions, to_attr='enrolled',
        )).order_by('display_order', 'pk')

        breakdown = []
        arr = Decimal('0')
        paid = 0
        for plan in plans:
            annual_price = plan.annual_price or plan.monthly_price * 12
            annualized = plan.monthly * plan.monthly_price * 12 + plan.annual * annual_price
            arr += annualized
            if plan.monthly_price > 0:
                paid += plan.monthly
            if annual_price > 0:
                paid += plan.annual
            breakdown.append({
                **SubscriptionPlanSerializer(plan).data,
                'active_subscriptions': plan.monthly + plan.annual,
                'mrr_contribution': float(round(annualized / 12, 2)),
                'companies': [{
                    'id': str(sub.business_id), 'name': sub.business.name, 'slug': sub.business.slug,
                    'status': sub.status, 'billing_cycle': sub.billing_cycle,
                    'period_end': str(sub.current_period_end),
                } for sub in plan.enrolled],
            })

        return Response({'success': True, 'data': {
            'metrics': {
                'total_companies': total_companies, 'active_companies': active_companies,
                'suspended_companies': suspended_companies, 'total_employees': total_employees,
                'paid_companies': paid, 'mrr': float(round(arr / 12, 2)), 'arr': float(arr),
            },
            'plans': breakdown,
        }})
