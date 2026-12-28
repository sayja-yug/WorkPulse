from decimal import Decimal
from django.db import transaction
from django.db.models import OuterRef, Prefetch, Subquery
from django.utils import timezone
from apps.employees.models import Employee
from apps.attendance.models import AttendanceRecord
from apps.advances.models import Advance
from .models import (
    PayrollRun,
    PayrollItem,
    PayrollItemComponent,
    EmployeeSalaryStructure,
    SalaryComponent,
    Payslip
)


class PayrollService:
    @staticmethod
    def get_company_policy(business):
        settings = getattr(business, 'settings', {}) or {}
        default_policy = {
            'standard_daily_hours': 8.0,
            'standard_weekly_hours': 40.0,
            'enable_overtime': True,
            'overtime_multiplier': 1.5,
            'enable_shortfall_deduction': True,
            'enable_unpaid_leave_deduction': True,
        }
        policy = dict(default_policy)
        if isinstance(settings, dict) and 'payroll_policy' in settings and isinstance(settings['payroll_policy'], dict):
            policy.update(settings['payroll_policy'])
        return policy

    @staticmethod
    def hourly_earnings(records, rate, policy):
        standard = Decimal(str(policy['standard_daily_hours']))
        if standard <= 0:
            standard = Decimal('8')
        regular = overtime = days = Decimal('0')
        assumed = incomplete = 0
        long_days = []
        for rec in records:
            if rec.status not in ('PRESENT', 'HALF_DAY', 'ON_DUTY'):
                continue
            fraction = Decimal('0.5') if rec.status == 'HALF_DAY' else Decimal('1')
            days += fraction
            target = standard * fraction
            hours = rec.working_hours or Decimal('0')
            if hours <= 0:
                if rec.check_in and rec.check_out and rec.check_out > rec.check_in:
                    seconds = (rec.check_out - rec.check_in).total_seconds()
                    hours = (Decimal(str(seconds)) / 3600).quantize(Decimal('0.01'))
                elif rec.source == 'MANUAL' and not rec.check_in and not rec.check_out:
                    hours = target
                    assumed += 1
                else:
                    incomplete += 1
                    continue
            if hours > 24:
                long_days.append({'date': rec.date, 'hours': hours})
            extra = max(Decimal('0'), hours - target) if policy['enable_overtime'] else Decimal('0')
            regular += hours - extra
            overtime += extra
        basic = (regular * rate).quantize(Decimal('0.01'))
        premium = (overtime * rate * Decimal(str(policy['overtime_multiplier']))).quantize(Decimal('0.01'))
        return dict(hours=regular + overtime, regular=regular, overtime=overtime,
                    days=days, assumed=assumed, incomplete=incomplete, basic=basic,
                    overtime_pay=premium, gross=basic + premium, long_days=long_days)

    @staticmethod
    def basic_deductions(basic):
        return ((basic * Decimal('0.12')).quantize(Decimal('0.01')),
                (basic * Decimal('0.05')).quantize(Decimal('0.01')))

    @staticmethod
    def advance_deductions(business, employee_ids):
        totals = {}
        advances = Advance.objects.filter(
            business=business, employee_id__in=employee_ids, remaining_balance__gt=0,
            status__in=[Advance.Status.APPROVED, Advance.Status.DISBURSED, Advance.Status.DEDUCTING],
        )
        for adv in advances:
            amount = adv.monthly_deduction or adv.remaining_balance
            if amount <= 0:
                amount = adv.remaining_balance
            totals[adv.employee_id] = totals.get(adv.employee_id, 0) + min(amount, adv.remaining_balance)
        return totals

    @classmethod
    def generate_unique_payslip_number(cls, business, payroll_run, employee, index):
        year_month = payroll_run.period_start.strftime('%Y%m')
        biz_slug = getattr(business, 'slug', '') or 'WP'
        biz_prefix = biz_slug.replace('-', '')[:4].upper()
        emp_code = (getattr(employee, 'employee_code', '') or f'{index:04d}').replace('-', '')
        run_hash = str(payroll_run.id).replace('-', '')[:4].upper()

        candidate = f'PS-{biz_prefix}-{year_month}-{emp_code}-{run_hash}'
        if not Payslip.objects.filter(payslip_number=candidate).exists():
            return candidate

        counter = 1
        while Payslip.objects.filter(payslip_number=f'{candidate}-{counter}').exists():
            counter += 1
        return f'{candidate}-{counter}'

    @classmethod
    def generate_payslip_number(cls, business, payroll_run, index):
        year_month = payroll_run.period_start.strftime('%Y%m')
        run_hash = str(payroll_run.id).replace('-', '')[:4].upper()
        return f'PS-{year_month}-{index:04d}-{run_hash}'

    @classmethod
    @transaction.atomic
    def calculate_payroll_run(cls, payroll_run):
        business = payroll_run.business
        policy = cls.get_company_policy(business)

        standard_daily_hours = Decimal(str(policy.get('standard_daily_hours', 8.0)))
        enable_overtime = bool(policy.get('enable_overtime', True))
        overtime_multiplier = Decimal(str(policy.get('overtime_multiplier', 1.5)))
        enable_shortfall_deduction = bool(policy.get('enable_shortfall_deduction', True))
        enable_unpaid_leave_deduction = bool(policy.get('enable_unpaid_leave_deduction', True))

        employees = Employee.objects.filter(business=business).exclude(status=Employee.Status.TERMINATED)

        total_gross = Decimal('0.00')
        total_deductions = Decimal('0.00')
        total_net = Decimal('0.00')

        # Clear existing items for re-calculation
        payroll_run.items.all().delete()

        # Total calendar days in period
        period_days = (payroll_run.period_end - payroll_run.period_start).days + 1
        total_days_in_period = Decimal(str(max(1, period_days)))

        advance_totals = cls.advance_deductions(business, employees.values('pk'))
        current_rate = EmployeeSalaryStructure.objects.filter(
            business=business, employee_id=OuterRef('pk'), is_current=True
        ).values('base_salary')[:1]
        period_records = AttendanceRecord.objects.filter(
            business=business, date__range=(payroll_run.period_start, payroll_run.period_end)
        ).only('employee_id', 'date', 'status', 'source', 'working_hours', 'check_in', 'check_out').order_by()
        staff = employees.only('salary_type').annotate(
            current_rate=Subquery(current_rate)
        ).prefetch_related(Prefetch('attendance_records', queryset=period_records, to_attr='period_records'))

        # Both models use UUIDs allocated before insertion. Insert parents before components
        # and keep the entire recalculation inside the existing transaction.
        items, components = [], []

        def add_component(**fields):
            components.append(PayrollItemComponent(**fields))

        def flush():
            if items:
                PayrollItem.objects.bulk_create(items, batch_size=200)
                PayrollItemComponent.objects.bulk_create(components, batch_size=500)
                items.clear()
                components.clear()

        for emp in staff.iterator(chunk_size=200):
            base_salary = emp.current_rate if emp.current_rate is not None else (
                Decimal('0') if emp.salary_type == 'HOURLY' else Decimal('30000.00')
            )

            effective_daily_hours = standard_daily_hours if standard_daily_hours > Decimal('0.00') else Decimal('8.0')
            salary_type = getattr(emp, 'salary_type', 'MONTHLY') or 'MONTHLY'

            if salary_type == 'HOURLY':
                hourly_rate = base_salary.quantize(Decimal('0.01'))
                daily_rate = (hourly_rate * effective_daily_hours).quantize(Decimal('0.01'))
            elif salary_type == 'DAILY':
                daily_rate = base_salary.quantize(Decimal('0.01'))
                hourly_rate = (daily_rate / effective_daily_hours).quantize(Decimal('0.01'))
            elif salary_type == 'WEEKLY':
                daily_rate = (base_salary / Decimal('7.0')).quantize(Decimal('0.01'))
                hourly_rate = (daily_rate / effective_daily_hours).quantize(Decimal('0.01'))
            else:
                # MONTHLY
                daily_rate = (base_salary / total_days_in_period).quantize(Decimal('0.01'))
                hourly_rate = (daily_rate / effective_daily_hours).quantize(Decimal('0.01'))

            att_records = emp.period_records
            total_overtime_hours = Decimal('0.00')
            total_shortfall_hours = Decimal('0.00')
            unpaid_leave_days = Decimal('0.00')
            present_days = Decimal('0.00')
            paid_leave_days = Decimal('0.00')

            if salary_type == 'HOURLY':
                wages = cls.hourly_earnings(att_records, hourly_rate, policy)
                present_days = wages['days']
                total_overtime_hours = wages['overtime']
                paid_leave_days = sum(r.status == 'PAID_LEAVE' for r in att_records)
                unpaid_leave_days = sum(r.status in ('UNPAID_LEAVE', 'ABSENT') for r in att_records)
            elif att_records:
                for rec in att_records:
                    if rec.status == AttendanceRecord.Status.PRESENT:
                        present_days += Decimal('1.0')
                        hrs = Decimal(str(rec.working_hours or 0.0))
                        if hrs == Decimal('0.00') and rec.check_in and rec.check_out:
                            diff = (rec.check_out - rec.check_in).total_seconds() / 3600.0
                            hrs = Decimal(str(round(diff, 2)))

                        if hrs > Decimal('0.00'):
                            if hrs > standard_daily_hours:
                                total_overtime_hours += (hrs - standard_daily_hours)
                            elif hrs < standard_daily_hours:
                                total_shortfall_hours += (standard_daily_hours - hrs)

                    elif rec.status == AttendanceRecord.Status.HALF_DAY:
                        present_days += Decimal('0.5')
                        hrs = Decimal(str(rec.working_hours or 0.0))
                        target = (standard_daily_hours / Decimal('2.0')).quantize(Decimal('0.01'))
                        if hrs > target:
                            total_overtime_hours += (hrs - target)
                        elif hrs < target:
                            total_shortfall_hours += (target - hrs)

                    elif rec.status == AttendanceRecord.Status.PAID_LEAVE:
                        paid_leave_days += Decimal('1.0')

                    elif rec.status in [AttendanceRecord.Status.UNPAID_LEAVE, AttendanceRecord.Status.ABSENT]:
                        unpaid_leave_days += Decimal('1.0')

                total_overtime_hours = total_overtime_hours.quantize(Decimal('0.01'))
                total_shortfall_hours = total_shortfall_hours.quantize(Decimal('0.01'))
            else:
                # Fallback if no punch records exist for this period
                present_days = total_days_in_period

            # EARNINGS
            if salary_type == 'HOURLY':
                effective_hours = wages['regular']
                basic_earning = wages['basic']
                basic_component_name = f'Hourly Wages ({effective_hours} hrs @ ₹{hourly_rate}/hr)'
            elif salary_type == 'DAILY':
                basic_earning = (present_days * daily_rate).quantize(Decimal('0.01'))
                basic_component_name = f'Daily Wages ({present_days} days @ ₹{daily_rate}/day)'
            elif salary_type == 'WEEKLY':
                basic_earning = (base_salary * (total_days_in_period / Decimal('7.0'))).quantize(Decimal('0.01'))
                basic_component_name = 'Weekly Wage Basic'
            else:
                basic_earning = base_salary
                basic_component_name = 'Basic Salary'

            # Overtime pay
            overtime_pay = Decimal('0.00')
            if salary_type == 'HOURLY':
                overtime_pay = wages['overtime_pay']
            elif enable_overtime and total_overtime_hours > Decimal('0.00'):
                overtime_pay = (total_overtime_hours * hourly_rate * overtime_multiplier).quantize(Decimal('0.01'))

            gross_salary = (basic_earning + overtime_pay).quantize(Decimal('0.01'))

            # DEDUCTIONS
            pf_deduction, tax_deduction = cls.basic_deductions(basic_earning)

            # 3. Shortfall Cut (Hours worked < standard required hours)
            shortfall_deduction = Decimal('0.00')
            if enable_shortfall_deduction and total_shortfall_hours > Decimal('0.00'):
                shortfall_deduction = (total_shortfall_hours * hourly_rate).quantize(Decimal('0.01'))

            # 4. Unpaid Leave / Absent Cut
            unpaid_leave_deduction = Decimal('0.00')
            if salary_type != "HOURLY" and enable_unpaid_leave_deduction and unpaid_leave_days > Decimal('0.00'):
                unpaid_leave_deduction = (unpaid_leave_days * daily_rate).quantize(Decimal('0.01'))

            # 5. Advance / Loan deduction
            advance_deduction = advance_totals.get(emp.pk, Decimal('0.00'))

            total_emp_deductions = (pf_deduction + tax_deduction + shortfall_deduction + unpaid_leave_deduction + advance_deduction).quantize(Decimal('0.01'))
            net_salary = max(Decimal('0.00'), (gross_salary - total_emp_deductions).quantize(Decimal('0.01')))

            item = PayrollItem(
                payroll_run=payroll_run,
                employee=emp,
                working_days=total_days_in_period,
                present_days=present_days,
                leave_days=paid_leave_days + unpaid_leave_days,
                overtime_hours=total_overtime_hours,
                gross_salary=gross_salary,
                total_deductions=total_emp_deductions,
                net_salary=net_salary,
                advance_deduction=advance_deduction,
                status=PayrollItem.Status.CALCULATED
            )

            items.append(item)

            # Record item components
            add_component(
                payroll_item=item,
                component_name=basic_component_name,
                component_type=SalaryComponent.Type.EARNING,
                amount=basic_earning,
                calculation_details={'base_salary': float(base_salary), 'salary_type': salary_type, 'days': float(total_days_in_period)}
            )

            if overtime_pay > Decimal('0.00'):
                add_component(
                    payroll_item=item,
                    component_name=f'Overtime Pay ({total_overtime_hours} hrs @ {overtime_multiplier}x)',
                    component_type=SalaryComponent.Type.EARNING,
                    amount=overtime_pay,
                    calculation_details={
                        'overtime_hours': float(total_overtime_hours),
                        'hourly_rate': float(hourly_rate),
                        'multiplier': float(overtime_multiplier)
                    }
                )

            add_component(
                payroll_item=item,
                component_name='Provident Fund (PF - 12%)',
                component_type=SalaryComponent.Type.DEDUCTION,
                amount=pf_deduction,
                calculation_details={'rate': 0.12}
            )

            add_component(
                payroll_item=item,
                component_name='Professional Tax & TDS (5%)',
                component_type=SalaryComponent.Type.DEDUCTION,
                amount=tax_deduction,
                calculation_details={'rate': 0.05}
            )

            if shortfall_deduction > Decimal('0.00'):
                add_component(
                    payroll_item=item,
                    component_name=f'Work Hour Shortfall Cut ({total_shortfall_hours} hrs deficit)',
                    component_type=SalaryComponent.Type.DEDUCTION,
                    amount=shortfall_deduction,
                    calculation_details={
                        'shortfall_hours': float(total_shortfall_hours),
                        'hourly_rate': float(hourly_rate)
                    }
                )

            if unpaid_leave_deduction > Decimal('0.00'):
                add_component(
                    payroll_item=item,
                    component_name=f'Unpaid Leave / Absent Cut ({unpaid_leave_days} days)',
                    component_type=SalaryComponent.Type.DEDUCTION,
                    amount=unpaid_leave_deduction,
                    calculation_details={
                        'unpaid_days': float(unpaid_leave_days),
                        'daily_rate': float(daily_rate)
                    }
                )

            if advance_deduction > Decimal('0.00'):
                add_component(
                    payroll_item=item,
                    component_name='Salary Advance Recovery',
                    component_type=SalaryComponent.Type.DEDUCTION,
                    amount=advance_deduction,
                    calculation_details={'advance_deduction': float(advance_deduction)}
                )

            total_gross += gross_salary
            total_deductions += total_emp_deductions
            total_net += net_salary
            if len(items) >= 200:
                flush()

        flush()

        payroll_run.total_gross = total_gross
        payroll_run.total_deductions = total_deductions
        payroll_run.total_net = total_net
        payroll_run.status = PayrollRun.Status.REVIEW
        payroll_run.save(update_fields=['total_gross', 'total_deductions', 'total_net', 'status', 'updated_at'])

        return payroll_run

    @classmethod
    @transaction.atomic
    def approve_and_lock(cls, payroll_run, approved_by):
        payroll_run.status = PayrollRun.Status.APPROVED
        payroll_run.approved_by = approved_by
        payroll_run.locked_at = timezone.now()
        payroll_run.save(update_fields=['status', 'approved_by', 'locked_at', 'updated_at'])

        payroll_run.items.update(status=PayrollItem.Status.APPROVED)

        # Apply advance recoveries towards employee balance
        for item in payroll_run.items.all():
            if item.advance_deduction > Decimal('0.00'):
                advances = Advance.objects.filter(
                    employee=item.employee,
                    status__in=[Advance.Status.APPROVED, Advance.Status.DISBURSED, Advance.Status.DEDUCTING],
                    remaining_balance__gt=Decimal('0.00')
                )
                rem = item.advance_deduction
                for adv in advances:
                    if rem <= Decimal('0.00'):
                        break
                    ded = min(rem, adv.remaining_balance)
                    adv.remaining_balance -= ded
                    rem -= ded
                    if adv.remaining_balance <= Decimal('0.00'):
                        adv.status = Advance.Status.COMPLETED
                    else:
                        adv.status = Advance.Status.DEDUCTING
                    adv.save(update_fields=['remaining_balance', 'status', 'updated_at'])

        # Generate Payslips for each item with collision-proof unique numbers
        idx = 1
        for item in payroll_run.items.all():
            period_str = payroll_run.period_start.strftime('%B %Y')
            existing_ps = Payslip.objects.filter(payroll_item=item).first()
            if not existing_ps:
                ps_num = cls.generate_unique_payslip_number(payroll_run.business, payroll_run, item.employee, idx)
                Payslip.objects.create(
                    payroll_item=item,
                    employee=item.employee,
                    business=payroll_run.business,
                    payslip_number=ps_num,
                    period_display=period_str
                )
            idx += 1

        return payroll_run
