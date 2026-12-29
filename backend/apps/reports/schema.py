"""Dashboard v1 responses. Keep the legacy envelopes used by web and mobile."""
from common.schema import DAY, fields, obj, page, responses, success


def array(row):
    return {'type': 'array', 'items': row}


BRANCHES = array(obj(**fields('string', 'id name')))
EMPLOYEE = fields('string', 'id employee employee_code')
WORKFORCE = page(obj(**EMPLOYEE, branch={'type': 'string'}))
BANK = {'anyOf': [
    obj(branches=BRANCHES),
    page(obj(**EMPLOYEE, **fields('string', 'bank_name bank_account_number bank_ifsc_code'))),
]}
CLOCK = {'type': 'string', 'nullable': True}
PUNCHES = obj(data=obj(
    results=array(obj(**EMPLOYEE, date=DAY, check_in=CLOCK, check_out=CLOCK)),
    count={'type': 'integer'}, branches=BRANCHES, today=DAY, timezone={'type': 'string'},
    totals=obj(**fields('integer', 'active present absent on_leave')),
    trend=array(obj(date=DAY, present={'type': 'integer'})),
))
PUNCH_RESPONSES = {
    **responses(PUNCHES, paginated=True),
    (200, 'text/csv'): {'type': 'string', 'format': 'binary'},
}
STATUS_COUNT = fields('string', 'status') | fields('integer', 'count')
ATTENDANCE = success(obj(
    period=obj(**{'from': DAY, 'to': DAY}),
    summary=array(obj(**STATUS_COUNT)), timeline=array(obj(date=DAY, **STATUS_COUNT)),
))
STAMP = {'type': 'string', 'format': 'date-time', 'nullable': True}
PUNCH = obj(date=DAY, status={'type': 'string'}, hours={'type': 'number', 'nullable': True},
            **{'in': STAMP, 'out': STAMP})
PERSONAL = obj(data=obj(
    **fields('boolean', 'linked can_punch'), **fields('string', 'timezone branch'), today=DAY,
    geofence_radius={'type': 'number'},
    attendance=obj(current={**PUNCH, 'nullable': True}, version={'type': 'string'},
                   locked={'type': 'boolean'}, recent=array(PUNCH)),
    shift={**obj(**fields('string', 'name start end type'), overnight={'type': 'boolean'}), 'nullable': True},
    leave=array(obj(name={'type': 'string'}, available={'type': 'number'})),
    provisional=array(obj(month={'type': 'string'}, current={'type': 'boolean'},
                          hours={'type': 'number', 'nullable': True}, gross={'type': 'number', 'nullable': True})),
    payslip={**obj(**fields('string', 'period number')), 'nullable': True},
))
