from collections import defaultdict
from datetime import date
from decimal import Decimal
from django.db import transaction
from django.db.models import Exists, OuterRef, Prefetch, Q, Subquery
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from apps.attendance.scope import business_zone
from apps.notifications.services import notify_employee
from apps.employees.models import Employee
from apps.attendance.models import AttendanceCorrection, AttendanceRecord
from apps.attendance.services import AttendanceService
from apps.advances.models import Advance
from apps.leaves.models import LeaveRequest
from .models import (
    PayrollRun,
    PayrollItem,
    PayrollItemComponent,
    EmployeeSalaryStructure,
    SalaryComponent,
    SalaryPayment,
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

    @classmethod
    @transaction.atomic
    def update_policy(cls, business, changes):
        current = type(business).objects.select_for_update().get(pk=business.pk)
        policy = {**cls.get_company_policy(current), **changes}
        current.settings = {**(current.settings or {}), 'payroll_policy': policy}
        current.save(update_fields=['settings', 'updated_at'])
        return policy

    @staticmethod
    @transaction.atomic
    def disburse(run, user, payment_mode, payment_date=None, reference_number=''):
        """Settle the approved run while the calling transaction holds its row lock."""
        if run.status not in (PayrollRun.Status.APPROVED, PayrollRun.Status.LOCKED) or run.pay_date:
            raise ValidationError('This payroll is not available for disbursement.')
        payment_date = payment_date or timezone.localdate(timezone=business_zone(run.business))
        items = list(run.items.select_related('employee__user', 'employee__business'))
        if not items:
            raise ValidationError('There are no salaries to disburse.')
        if any(item.employee.business_id != run.business_id for item in items):
            raise ValidationError('An employee does not belong to this business.')
        if SalaryPayment.objects.filter(payroll_item__payroll_run=run).exists():
            raise ValidationError('Payments already exist for this payroll. Review them before continuing.')

        SalaryPayment.objects.bulk_create([
            SalaryPayment(payroll_item=item, employee=item.employee, amount=item.net_salary, payment_mode=payment_mode,
                          payment_date=payment_date, reference_number=reference_number,
                          status=SalaryPayment.Status.COMPLETED, paid_by=user)
            for item in items
        ], batch_size=200)
        run.pay_date = payment_date
        run.status = PayrollRun.Status.LOCKED
        run.save(update_fields=['pay_date', 'status', 'updated_at'])
        for item in items:
            notify_employee(
                employee=item.employee, title='Salary Disbursed',
                message=f'Salary for {run.name} (Net: \u20b9{item.net_salary:,.2f}) has been disbursed via {payment_mode}.',
                notif_type='PAYROLL', data={'payroll_run_id': str(run.id), 'net_salary': str(item.net_salary)},
            )
        return len(items)

    @staticmethod
    def with_half_leave(records, business):
        return records.annotate(half_leave=Exists(LeaveRequest.objects.filter(
            business=business, employee_id=OuterRef('employee_id'), start_date=OuterRef('date'),
            leave_type__business=business, is_half_day=True, status=LeaveRequest.Status.APPROVED,
        )))

    @staticmethod
    def standard_hours(policy):
        standard = Decimal(str(policy['standard_daily_hours']))
        return standard if standard > 0 else Decimal('8')

    @staticmethod
    def daily_overtime(hours, status, standard, enabled):
        target = standard / 2 if status == 'HALF_DAY' else standard
        return max(Decimal('0'), hours - target) if enabled else Decimal('0')

    @classmethod
    def hourly_earnings(cls, records, rate, policy, half_dates=()):
        standard = cls.standard_hours(policy)
        regular = overtime = days = Decimal('0')
        assumed = incomplete = 0
        long_days = []
        for rec in records:
            if rec.status not in ('PRESENT', 'HALF_DAY', 'ON_DUTY'):
                continue
            excused = getattr(rec, 'half_leave', False) or (half_dates and rec.date in half_dates)
            fraction = Decimal('0.5') if rec.status == 'HALF_DAY' or excused else Decimal('1')
            days += fraction
            hours = AttendanceService.record_hours(rec)
            if hours <= 0:
                if rec.source == 'MANUAL' and not rec.check_in and not rec.check_out:
                    hours = standard * fraction
                    assumed += 1
                else:
                    incomplete += 1
                    continue
            if hours > 24:
                long_days.append({'date': rec.date, 'hours': hours})
            extra = cls.daily_overtime(hours, rec.status, standard, policy['enable_overtime'])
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
    def advance_schedule(business, employee_ids, *, lock=False):
        rows = Advance.objects.filter(
            business=business, employee_id__in=employee_ids, remaining_balance__gt=0,
            status__in=[Advance.Status.DISBURSED, Advance.Status.DEDUCTING],
        ).order_by('employee_id', 'requested_at', 'pk')
        if lock:
            rows = rows.select_for_update()
        schedule = defaultdict(list)
        zone = business_zone(business)
        for advance in rows:
            paid = timezone.localdate(advance.paid_at, zone) if advance.paid_at else date.min
            start = max(advance.deduction_start_month or date.min, paid)
            amount = min(advance.monthly_deduction or advance.remaining_balance, advance.remaining_balance)
            if amount > 0:
                schedule[advance.employee_id].append((start, amount, advance))
        return schedule

    @staticmethod
    def due_installments(entries, end):
        return sum((amount for start, amount, _ in entries if start <= end), Decimal('0.00'))

    @classmethod
    def advance_deductions(cls, business, employee_ids, end=None):
        end = end or timezone.localdate(timezone=business_zone(business))
        schedule = cls.advance_schedule(business, employee_ids)
        return {pk: cls.due_installments(entries, end) for pk, entries in schedule.items()}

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

    @staticmethod
    def effective_rate_subquery(business, period_start, period_end):
        """Latest salary structure effective within the period, ignoring is_current drift."""
        return EmployeeSalaryStructure.objects.filter(
            business=business,
            employee_id=OuterRef('pk'),
            effective_from__lte=period_end,
        ).filter(
            Q(effective_to__isnull=True) | Q(effective_to__gte=period_start),
        ).order_by('-effective_from', '-created_at', '-pk').values('base_salary')[:1]

    @staticmethod
    def effective_structure(business, employee_id, period_start, period_end=None):
        """Return the latest salary structure effective for the given date or period."""
        period_end = period_end or period_start
        return EmployeeSalaryStructure.objects.filter(
            business=business,
            employee_id=employee_id,
            effective_from__lte=period_end,
        ).filter(
            Q(effective_to__isnull=True) | Q(effective_to__gte=period_start),
        ).order_by('-effective_from', '-created_at', '-pk').first()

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

        # Resolve effective rates before deleting existing items so missing pay config
        # blocks cleanly without mutating the run.
        current_rate = cls.effective_rate_subquery(business, payroll_run.period_start, payroll_run.period_end)
        missing_staff = list(
            employees.exclude(salary_type='HOURLY').annotate(
                effective_rate=Subquery(current_rate)
            ).filter(
                Q(effective_rate__isnull=True) | Q(effective_rate__lte=0)
            ).order_by('employee_code', 'pk').values_list('employee_code', 'first_name', 'last_name')
        )
        if missing_staff:
            labels = [
                f"{code} ({(first + ' ' + last).strip()})" if (first or last).strip() else code
                for code, first, last in missing_staff
            ]
            raise ValidationError({
                'salary_structure': [f"Missing effective salary structure for: {', '.join(labels)}"]
            })

        # Clear existing items for re-calculation
        payroll_run.items.all().delete()

        # Total calendar days in period
        period_days = (payroll_run.period_end - payroll_run.period_start).days + 1
        total_days_in_period = Decimal(str(max(1, period_days)))

        # Half-day approval preserves the attendance row. Read the excused fraction separately.
        half_days = defaultdict(dict)
        approved_halves = LeaveRequest.objects.filter(
            business=business, leave_type__business=business, employee__business=business,
            status=LeaveRequest.Status.APPROVED, is_half_day=True,
            start_date__range=(payroll_run.period_start, payroll_run.period_end),
        ).order_by().values_list('employee_id', 'start_date', 'leave_type__is_paid')
        for employee_id, day, paid in approved_halves:
            half_days[employee_id][day] = paid

        advance_totals = cls.advance_deductions(business, employees.values('pk'), payroll_run.period_end)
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
            base_salary = emp.current_rate if emp.current_rate is not None else Decimal('0')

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
            halves = half_days.get(emp.pk, {})
            half = Decimal('0.5')
            total_overtime_hours = Decimal('0.00')
            total_shortfall_hours = Decimal('0.00')
            unpaid_leave_days = Decimal('0.00')
            present_days = Decimal('0.00')
            paid_leave_days = Decimal('0.00')

            if salary_type == 'HOURLY':
                wages = cls.hourly_earnings(att_records, hourly_rate, policy, halves)
                present_days = wages['days']
                total_overtime_hours = wages['overtime']
                paid_leave_days = sum(r.status == 'PAID_LEAVE' for r in att_records if r.date not in halves)
                unpaid_leave_days = sum(r.status in ('UNPAID_LEAVE', 'ABSENT') for r in att_records if r.date not in halves)
            elif att_records:
                for rec in att_records:
                    if rec.status == AttendanceRecord.Status.PRESENT:
                        present_days += half if rec.date in halves else Decimal('1.0')
                        hrs = AttendanceService.record_hours(rec)

                        if hrs > Decimal('0.00'):
                            if hrs > standard_daily_hours:
                                total_overtime_hours += (hrs - standard_daily_hours)
                            else:
                                target = standard_daily_hours * half if rec.date in halves else standard_daily_hours
                                total_shortfall_hours += max(Decimal(0), target - hrs)

                    elif rec.status == AttendanceRecord.Status.HALF_DAY:
                        present_days += Decimal('0.5')
                        hrs = AttendanceService.record_hours(rec)
                        target = (standard_daily_hours / Decimal('2.0')).quantize(Decimal('0.01'))
                        if hrs > target:
                            total_overtime_hours += (hrs - target)
                        elif hrs < target:
                            total_shortfall_hours += (target - hrs)

                    elif rec.date in halves:
                        continue
                    elif rec.status == AttendanceRecord.Status.PAID_LEAVE:
                        paid_leave_days += Decimal('1.0')

                    elif rec.status in [AttendanceRecord.Status.UNPAID_LEAVE, AttendanceRecord.Status.ABSENT]:
                        unpaid_leave_days += Decimal('1.0')

                total_overtime_hours = total_overtime_hours.quantize(Decimal('0.01'))
                total_shortfall_hours = total_shortfall_hours.quantize(Decimal('0.01'))
            else:
                # Fallback if no punch records exist for this period
                present_days = total_days_in_period - len(halves) * half

            paid_halves = sum(halves.values())
            paid_leave_days += half * paid_halves
            unpaid_halves = half * (len(halves) - paid_halves)
            unpaid_leave_days += unpaid_halves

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
                # Daily wages already use the worked fraction of a half-leave day.
                chargeable = unpaid_leave_days - unpaid_halves if salary_type == 'DAILY' else unpaid_leave_days
                unpaid_leave_deduction = (chargeable * daily_rate).quantize(Decimal('0.01'))

            # 5. Advance / Loan deduction
            payable = max(Decimal('0'), gross_salary - pf_deduction - tax_deduction
                          - shortfall_deduction - unpaid_leave_deduction)
            advance_deduction = min(advance_totals.get(emp.pk, Decimal('0.00')), payable)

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
        # The API holds the payroll row lock while checking the latest calculation.
        item_employees = payroll_run.items.values('employee_id')
        if (AttendanceCorrection.objects.filter(
            attendance__business_id=payroll_run.business_id,
            attendance__date__range=(payroll_run.period_start, payroll_run.period_end),
            attendance__employee_id__in=item_employees,
            status=AttendanceCorrection.Status.APPROVED, reviewed_at__gt=payroll_run.updated_at,
        ).exists() or AttendanceRecord.objects.filter(
            business_id=payroll_run.business_id,
            date__range=(payroll_run.period_start, payroll_run.period_end),
            employee_id__in=item_employees,
            updated_at__gt=payroll_run.updated_at,
        ).exists() or LeaveRequest.objects.filter(
            business_id=payroll_run.business_id,
            employee_id__in=item_employees,
            status=LeaveRequest.Status.APPROVED,
            start_date__lte=payroll_run.period_end,
            end_date__gte=payroll_run.period_start,
            updated_at__gt=payroll_run.updated_at,
        ).exists()):
            raise ValidationError({'attendance': ['Attendance or leave changed. Recalculate payroll before approval.']})
        payroll_run.status = PayrollRun.Status.APPROVED
        payroll_run.approved_by = approved_by
        payroll_run.locked_at = timezone.now()
        payroll_run.save(update_fields=['status', 'approved_by', 'locked_at', 'updated_at'])

        payroll_run.items.update(status=PayrollItem.Status.APPROVED)

        # Lock in a consistent order, then debit each installment at most once for this month.
        recoveries = payroll_run.items.filter(advance_deduction__gt=0)
        schedule = cls.advance_schedule(payroll_run.business, recoveries.values('employee_id'), lock=True)
        end = payroll_run.period_end
        updated = []
        for item in recoveries:
            remaining = item.advance_deduction
            for start, amount, advance in schedule[item.employee_id]:
                if start > end or remaining <= 0:
                    continue
                debit = min(remaining, amount)
                remaining -= debit
                advance.remaining_balance -= debit
                advance.status = Advance.Status.DEDUCTING if advance.remaining_balance else Advance.Status.COMPLETED
                advance.deduction_start_month = date(end.year + end.month // 12, end.month % 12 + 1, 1)
                advance.updated_at = timezone.now()
                updated.append(advance)
            if remaining:
                raise ValidationError('Advance balances have changed. Recalculate the payroll before approving.')
        Advance.objects.bulk_update(updated, ['remaining_balance', 'status', 'deduction_start_month', 'updated_at'],
                                    batch_size=200)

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
