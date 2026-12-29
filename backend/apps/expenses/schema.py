"""OpenAPI contracts for the shared monthly finance read model and v1 responses."""
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes


from common.schema import DAY, fields, obj, page, responses, success


BRANCH = OpenApiParameter('branch', OpenApiTypes.UUID, description='Restrict to an accessible branch.')
PAYROLL = obj(
    **fields('number', 'gross net issued review provisional'),
    **fields('integer', 'entries missing_rates flagged_days incomplete assumed'),
)
CASH = obj(**fields('number', 'opening deposits withdrawals outflow closing'),
           payroll_paid={'type': 'number', 'nullable': True})
FINANCIALS = obj(
    month={'type': 'string'}, payroll=PAYROLL, cash=CASH,
    **fields('number', 'monthly_payroll_total monthly_expenses_total approved_expenses'),
)
FINANCIALS['description'] = 'Sections depend on company-wide payroll and expense permissions.'
OVERVIEW = success(obj(
    **fields('integer', 'departments_count total_employees active_employees branches_count'),
    attendance_today=obj(**fields('integer', 'present on_leave absent')), financials=FINANCIALS,
))
RUN = obj(
    **fields('string', 'id name status'), period_start=DAY, period_end=DAY,
    employee_count={'type': 'integer'}, **fields('number', 'gross deductions net'),
)
PAYROLL_REPORT = success({
    'description': 'Company month totals when month is supplied without scope restrictions. '
                   'Otherwise up to 12 runs within the permitted scope and selected period.',
    'oneOf': [PAYROLL, {'type': 'array', 'items': RUN}],
})
ENTRY = obj(
    **fields('string', 'id payment_mode direction narration source'),
    entry_date=DAY, created_at={'type': 'string', 'format': 'date-time'}, amount={'type': 'number'},
)
LEDGER = page(ENTRY, financials=FINANCIALS)
