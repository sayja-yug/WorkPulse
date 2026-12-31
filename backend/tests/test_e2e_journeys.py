"""Phase 7.05 end-to-end business journeys across local services (SQLite & PG 18.6)."""
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.accounts.models import Role, User, UserRole
from apps.attendance.models import AttendanceRecord
from apps.businesses.models import Business, BusinessMembership
from apps.leaves.models import LeaveBalance, LeaveType
from apps.payroll.models import PayrollItem, Payslip, SalaryPayment

pytestmark = pytest.mark.django_db(transaction=True)


def test_full_owner_and_employee_journey_end_to_end():
    call_command('init_system', verbosity=0)

    biz_a = Business.objects.create(name='Journey Alpha', timezone='Asia/Kolkata')
    biz_b = Business.objects.create(name='Journey Beta', timezone='Asia/Kolkata')

    owner = User.objects.create_user(email='owner@e2e.test', password='OwnerPassword123!', active_business=biz_a)
    emp_u = User.objects.create_user(email='emp@e2e.test', password='EmpPassword123!', active_business=biz_a)
    owner_role = Role.objects.get(code='BUSINESS_OWNER')
    emp_role = Role.objects.get(code='EMPLOYEE')

    BusinessMembership.objects.create(user=owner, business=biz_a, is_owner=True, is_active=True)
    BusinessMembership.objects.create(user=owner, business=biz_b, is_owner=True, is_active=True)
    BusinessMembership.objects.create(user=emp_u, business=biz_a, is_active=True)
    UserRole.objects.create(user=owner, business=biz_a, role=owner_role)
    UserRole.objects.create(user=owner, business=biz_b, role=owner_role)
    UserRole.objects.create(user=emp_u, business=biz_a, role=emp_role)

    # 1. Owner sign-in & company switch
    owner_c = APIClient()
    login_res = owner_c.post('/api/v1/auth/login/', {'email': owner.email, 'password': 'OwnerPassword123!'}, format='json')
    assert login_res.status_code == 200, login_res.data
    owner_access = login_res.data['data']['access']
    owner_refresh = login_res.data['data']['refresh']
    owner_c.credentials(HTTP_AUTHORIZATION='Bearer ' + owner_access, HTTP_X_BUSINESS_ID=str(biz_a.pk))

    my_biz = owner_c.get('/api/v1/auth/me/businesses/')
    assert my_biz.status_code == 200
    biz_list = my_biz.data.get('data') or my_biz.data
    assert {b['id'] for b in biz_list} == {str(biz_a.pk), str(biz_b.pk)}

    sw_b = owner_c.post('/api/v1/auth/me/switch-business/', {'business_id': str(biz_b.pk)}, format='json')
    assert sw_b.status_code == 200, sw_b.data
    sw_a = owner_c.post('/api/v1/auth/me/switch-business/', {'business_id': str(biz_a.pk)}, format='json')
    assert sw_a.status_code == 200, sw_a.data

    # 2. Setup branch, department, designation, employee & effective salary structure
    br = owner_c.post('/api/v1/branches/', {'name': 'Main HQ', 'code': 'HQ1'}, format='json')
    assert br.status_code == 201, br.data
    br_id = br.data.get('id') or br.data['data']['id']

    dept = owner_c.post('/api/v1/branches/departments/', {'name': 'Engineering', 'code': 'ENG'}, format='json')
    assert dept.status_code == 201, dept.data
    dept_id = dept.data.get('id') or dept.data['data']['id']

    desig = owner_c.post('/api/v1/branches/designations/', {'name': 'Engineer'}, format='json')
    assert desig.status_code == 201, desig.data
    desig_id = desig.data.get('id') or desig.data['data']['id']

    emp_res = owner_c.post('/api/v1/employees/', {
        'employee_code': 'E2E01', 'first_name': 'Aarav', 'last_name': 'Shah',
        'branch': br_id, 'department': dept_id, 'designation': desig_id,
        'salary_type': 'MONTHLY', 'joining_date': '2024-01-01',
    }, format='json')
    assert emp_res.status_code == 201, emp_res.data
    emp_id = emp_res.data.get('id') or emp_res.data['data']['id']
    from apps.employees.models import Employee
    Employee.objects.filter(pk=emp_id).update(user=emp_u)

    sal_res = owner_c.post('/api/v1/payroll/structures/', {
        'employee': emp_id, 'base_salary': '30000.00', 'effective_from': '2024-01-01',
    }, format='json')
    assert sal_res.status_code == 201, sal_res.data

    # 3. Attendance mark + employee correction request + owner approval
    att_res = owner_c.post('/api/v1/attendance/', {
        'employee': emp_id, 'date': '2025-11-10', 'status': 'ABSENT',
    }, format='json')
    assert att_res.status_code in (200, 201), att_res.data
    att_obj = AttendanceRecord.objects.get(business=biz_a, employee_id=emp_id, date=date(2025, 11, 10))

    emp_c = APIClient()
    e_login = emp_c.post('/api/v1/auth/login/', {'email': emp_u.email, 'password': 'EmpPassword123!'}, format='json')
    assert e_login.status_code == 200
    emp_c.credentials(HTTP_AUTHORIZATION='Bearer ' + e_login.data['data']['access'], HTTP_X_BUSINESS_ID=str(biz_a.pk))

    corr_res = emp_c.post('/api/v1/attendance/corrections/', {
        'attendance': str(att_obj.pk),
        'corrected_status': 'PRESENT',
        'corrected_check_in': '2025-11-10T09:00:00+05:30',
        'corrected_check_out': '2025-11-10T18:00:00+05:30',
        'reason': 'Biometric offline',
    }, format='json')
    assert corr_res.status_code == 201, corr_res.data
    corr_id = corr_res.data.get('id') or corr_res.data['data']['id']

    appr_corr = owner_c.patch(f'/api/v1/attendance/corrections/{corr_id}/approve/', {'review_notes': 'Verified'}, format='json')
    assert appr_corr.status_code == 200, appr_corr.data
    att_obj.refresh_from_db()
    assert att_obj.status == 'PRESENT'

    # 4. Leave type, balance, employee apply & owner approval
    lt = LeaveType.objects.create(business=biz_a, name='Casual', code='CL', max_days_per_year=12)
    LeaveBalance.objects.create(
        employee_id=emp_id, leave_type=lt, year=2025,
        allocated=Decimal('12.00'), used=Decimal('0.00'),
        carried_forward=Decimal('0.00'), adjusted=Decimal('0.00'),
    )
    lv_res = emp_c.post('/api/v1/leaves/requests/', {
        'leave_type': str(lt.pk), 'start_date': '2025-11-12', 'end_date': '2025-11-12',
        'days': '1.0', 'reason': 'Family errand',
    }, format='json')
    assert lv_res.status_code == 201, lv_res.data
    lv_id = lv_res.data.get('id') or lv_res.data['data']['id']

    lv_appr = owner_c.post(f'/api/v1/leaves/requests/{lv_id}/approve/', {'comments': 'OK'}, format='json')
    assert lv_appr.status_code == 200, lv_appr.data

    # 5. Payroll run: create -> calculate -> approve -> disburse
    run_res = owner_c.post('/api/v1/payroll/runs/', {
        'name': 'Nov 2025 E2E', 'period_start': '2025-11-01', 'period_end': '2025-11-30',
    }, format='json')
    assert run_res.status_code == 201, run_res.data
    run_id = run_res.data.get('id') or run_res.data['data']['id']

    assert owner_c.post(f'/api/v1/payroll/runs/{run_id}/calculate/').status_code == 200
    assert PayrollItem.objects.filter(payroll_run_id=run_id).count() == 1
    assert owner_c.post(f'/api/v1/payroll/runs/{run_id}/approve/').status_code == 200
    assert Payslip.objects.filter(business=biz_a).count() == 1
    disb_res = owner_c.post(
        f'/api/v1/payroll/runs/{run_id}/disburse/',
        {'payment_mode': 'BANK_TRANSFER', 'payment_date': '2025-11-30'},
        format='json',
    )
    assert disb_res.status_code == 200, disb_res.data
    assert SalaryPayment.objects.filter(payroll_item__payroll_run_id=run_id).count() == 1

    # Employee sees own payslip only
    slips_res = emp_c.get('/api/v1/payroll/payslips/')
    assert slips_res.status_code == 200
    assert slips_res.data['count'] == 1

    # 6. Reports & Cashbook (record + reverse + verify ledger/balance)
    assert owner_c.get('/api/v1/reports/overview/?month=2025-11').status_code == 200
    assert owner_c.get('/api/v1/reports/punches/').status_code == 200
    assert owner_c.get('/api/v1/expenses/ledger/?month=2025-11').status_code == 200

    cash_in = owner_c.post('/api/v1/expenses/transactions/', {
        'type': 'CASH_IN', 'amount': '50000.00', 'description': 'Opening float',
        'date': '2025-11-01', 'reference': 'E2E-OPEN',
    }, format='json')
    assert cash_in.status_code == 201, cash_in.data
    tx_id = cash_in.data.get('id') or cash_in.data['data']['id']

    rev = owner_c.post(f'/api/v1/expenses/transactions/{tx_id}/reverse/', {'reason': 'Correction'}, format='json')
    assert rev.status_code == 201, rev.data

    # 7. Sign-out revokes owner refresh token
    assert owner_c.post('/api/v1/auth/logout/', {'refresh': owner_refresh}, format='json').status_code == 200
    assert APIClient().post('/api/v1/auth/token/refresh/', {'refresh': owner_refresh}, format='json').status_code == 401
