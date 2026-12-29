"""Shared validation and employee boundaries for employee-owned records."""
from rest_framework import serializers

from apps.accounts.services import PermissionService
from apps.attendance.scope import workforce_scope
from apps.employees.models import Employee
from common.mixins import PrivateResponseMixin
from common.query import PageQuery, validated_query


class StaffQuery(PageQuery):
    employee = serializers.UUIDField(required=False)
    branch = serializers.UUIDField(required=False)
    own = serializers.BooleanField(required=False)


def linked_employee(request):
    matches = list(Employee.objects.filter(business=request.business, user=request.user).select_related('business')[:2])
    if len(matches) != 1:
        raise serializers.ValidationError({'employee': ['Ask your administrator to link one employee profile.']})
    return matches[0]


def visible_staff(request, *, finance=False):
    business = request.business
    owner = getattr(getattr(request, 'business_membership', None), 'is_owner', False)
    if request.user.is_superuser or owner:
        staff = Employee.objects.filter(business=business)
        if request.query_params.get('branch'):
            branch = serializers.UUIDField().run_validation(request.query_params['branch'])
            staff = staff.filter(branch_id=branch)
    else:
        staff, _ = workforce_scope(request, business)
        # Supervisors can review team leave, but do not inherit team financial access.
        roles = set(PermissionService.get_user_roles(request.user, business))
        managers = {'BUSINESS_OWNER', 'HR_MANAGER', 'BRANCH_MANAGER', 'SUPER_ADMIN'}
        managers.add('ACCOUNTANT' if finance else 'SUPERVISOR')
        if not roles.intersection(managers):
            staff = staff.filter(user=request.user)
    return staff


class StaffRecordMixin(PrivateResponseMixin):
    finance = False

    def get_queryset(self):
        rows = super().get_queryset()
        if getattr(self, 'swagger_fake_view', False):
            return rows.none()
        query = validated_query(self.request, StaffQuery)
        employees = visible_staff(self.request, finance=self.finance)
        if query.get('own'):
            employees = employees.filter(user=self.request.user)
        if query.get('employee'):
            employees = employees.filter(pk=query['employee'])
        return rows.filter(employee__in=employees)
