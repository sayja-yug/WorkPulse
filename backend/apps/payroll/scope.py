"""Pay records must stay inside both the active business and the reader's workforce."""
from rest_framework.exceptions import PermissionDenied

from apps.accounts.services import PermissionService
from apps.attendance.scope import workforce_scope
from apps.employees.models import Employee


def is_company_manager(request):
    membership = getattr(request, 'business_membership', None)
    return (request.user.is_superuser or bool(membership and membership.is_owner)
            or PermissionService.get_user_scope(request.user, request.business) == 'BUSINESS')


class CompanyPayrollMixin:
    """A payroll run and its totals apply to the entire company."""

    def check_permissions(self, request):
        super().check_permissions(request)
        if not is_company_manager(request):
            raise PermissionDenied('Company-wide access is required for payroll management.')


def statement_employees(request, query):
    business = request.business
    if is_company_manager(request):
        employees = Employee.objects.filter(business=business)
        if query.get('branch'):
            employees = employees.filter(branch_id=query['branch'])
    else:
        employees, _ = workforce_scope(request, business)
    if query.get('own') or not PermissionService.has_permissions(request.user, business, ['payroll.view']):
        employees = employees.filter(user=request.user)
    if query.get('employee'):
        employees = employees.filter(pk=query['employee'])
    return employees
