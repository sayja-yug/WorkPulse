import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import 'package:timezone/timezone.dart' as tz;

import '../auth/session.dart';
import 'repository.dart';

class Summary extends StatelessWidget {
  const Summary({
    super.key,
    required this.user,
    required this.type,
    required this.data,
    this.attendanceButton,
    this.shortcuts,
  });
  final Session user;
  final HomeType type;
  final Json data;
  final Widget? attendanceButton, shortcuts;

  String clock(String? time) {
    if (time == null) return '—';
    final instant = DateTime.tryParse(time);
    if (instant == null) return time;
    final zone = tz.timeZoneDatabase.locations[data['timezone']];
    if (zone == null) return '${DateFormat.Hm().format(instant.toUtc())} UTC';
    return DateFormat.Hm().format(tz.TZDateTime.from(instant, zone));
  }

  String day(String date) =>
      DateFormat('EEE, d MMM').format(DateTime.parse(date));
  Widget row(String label, Object? value) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 7),
    child: Row(
      children: [
        Expanded(child: Text(label)),
        const SizedBox(width: 8),
        Flexible(
          child: Text(
            '${value ?? "—"}',
            textAlign: TextAlign.end,
            style: const TextStyle(fontWeight: FontWeight.w700),
          ),
        ),
      ],
    ),
  );
  Widget card(String title, List<Widget> children) => Container(
    width: double.infinity,
    padding: const EdgeInsets.all(18),
    decoration: BoxDecoration(
      color: Colors.white,
      borderRadius: BorderRadius.circular(20),
      border: Border.all(color: const Color(0xffe1e5da)),
    ),
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          title,
          style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 18),
        ),
        const SizedBox(height: 8),
        ...children,
      ],
    ),
  );

  List<Widget> personal() {
    if (data['linked'] != true) {
      return [
        card('My workspace', [
          const Text('No employee profile is linked to this account.'),
        ]),
      ];
    }
    final attendance = data['attendance'], shift = data['shift'];
    return [
      if (shift != null)
        card('My shift', [
          row(
            shift['name'],
            '${shift['start'].toString().substring(0, 5)} – ${shift['end'].toString().substring(0, 5)}',
          ),
          if (shift['overnight'] == true) const Text('Ends the following day'),
        ]),
      if (data['leave'] != null)
        card('Leave balance', [
          if (data['leave'].isEmpty) const Text('No balances available.'),
          for (final item in data['leave'])
            row(item['name'], '${item['available']} days'),
        ]),
      if (data['payslip'] != null)
        card('Latest payslip', [
          row(data['payslip']['period'], data['payslip']['number']),
        ]),
      if (attendance?['recent']?.isNotEmpty == true)
        card('Recent attendance', [
          for (final item in attendance['recent'])
            row(
              day(item['date']),
              '${clock(item['in'])} – ${clock(item['out'])}',
            ),
        ]),
    ];
  }

  List<Widget> team() {
    final trend = (data['trend'] as List? ?? []).cast<Json>();
    final max = trend.fold<int>(
      1,
      (m, d) => d['present'] > m ? d['present'] : m,
    );
    final finance = data['financials'] as Json? ?? {};
    String amount(Object value) => NumberFormat.simpleCurrency(
      locale: user.currency == 'INR' ? 'en_IN' : 'en_US',
      name: user.currency,
    ).format(num.parse('$value'));
    return [
      if (trend.isNotEmpty)
        card('Present over 7 days', [
          for (final point in trend)
            Padding(
              padding: const EdgeInsets.symmetric(vertical: 5),
              child: Row(
                children: [
                  SizedBox(
                    width: 64,
                    child: Text(
                      DateFormat('d MMM').format(DateTime.parse(point['date'])),
                    ),
                  ),
                  Expanded(
                    child: LinearProgressIndicator(
                      value: point['present'] / max,
                      minHeight: 9,
                      borderRadius: BorderRadius.circular(6),
                    ),
                  ),
                  const SizedBox(width: 12),
                  Text("${point['present']}"),
                ],
              ),
            ),
        ]),
      if (data['total_employees'] != null)
        card('Workforce', [
          row('Employees', data['total_employees']),
          row('Active', data['active_employees']),
          row('Branches', data['branches_count']),
          row('Departments', data['departments_count']),
        ]),
      if (finance.isNotEmpty)
        card('Financial summary', [
          if (user.permissions.contains('payroll.view') &&
              finance['monthly_payroll_total'] != null)
            row('Latest payroll', amount(finance['monthly_payroll_total'])),
          if (user.permissions.contains('expense.view') &&
              finance['monthly_expenses_total'] != null)
            row(
              'Expenses this month',
              amount(finance['monthly_expenses_total']),
            ),
        ]),
      if (data['results'] != null)
        card('Recent punches', [
          if (data['results'].isEmpty) const Text('No punches recorded.'),
          for (final item in data['results'])
            row(
              "${item['employee']}\n${day(item['date'])}",
              "${item['check_in'] ?? '—'} – ${item['check_out'] ?? '—'}",
            ),
        ]),
    ];
  }

  Widget? attendanceOverview() {
    final team = type == HomeType.team;
    final totals = data['totals'] ?? data['attendance_today'];
    final personal =
        type == HomeType.personal &&
        data['linked'] == true &&
        data['attendance'] != null;
    if (!personal && !(team && totals != null)) return null;
    final current = data['attendance']?['current'];
    final overnight =
        personal &&
        current?['in'] != null &&
        current?['out'] == null &&
        current?['date'] != null &&
        data['today'] != null &&
        current['date'] != data['today'];
    final metrics = <String, Object?>{
      if (team) ...{
        'Present': totals['present'],
        'Absent': totals['absent'],
        'On leave': totals['on_leave'],
      } else ...{
        'Check-in': clock(current?['in']),
        'Check-out': clock(current?['out']),
        if (current?['hours'] != null) 'Hours worked': current['hours'],
      },
    };
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Divider(height: 24, color: Colors.white24),
        Text(
          team ? 'Attendance today' : current?['status'] ?? 'No punch today',
          style: const TextStyle(
            color: Color(0xffebc276),
            fontWeight: FontWeight.bold,
          ),
        ),
        if (overnight)
          Text(
            'Started ${day(current['date'])}',
            style: const TextStyle(color: Colors.white),
          ),
        const SizedBox(height: 12),
        LayoutBuilder(
          builder: (context, constraints) {
            final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
            final stacked = constraints.maxWidth < metrics.length * 85 * scale;
            return Flex(
              direction: stacked ? Axis.vertical : Axis.horizontal,
              crossAxisAlignment: stacked
                  ? CrossAxisAlignment.stretch
                  : CrossAxisAlignment.start,
              spacing: 8,
              children: [
                for (final entry in metrics.entries)
                  if (stacked)
                    Row(
                      children: [
                        Expanded(child: metricLabel(entry.key)),
                        Flexible(child: metricValue(entry.value)),
                      ],
                    )
                  else
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          metricLabel(entry.key),
                          metricValue(entry.value),
                        ],
                      ),
                    ),
              ],
            );
          },
        ),
        if (personal && data['timezone'] != null)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: metricLabel(data['timezone']),
          ),
      ],
    );
  }

  Widget metricLabel(String label) => Text(
    label,
    style: const TextStyle(color: Color(0xffd8e7d9), fontSize: 13),
  );

  Widget metricValue(Object? value) => Text(
    '${value ?? "—"}',
    style: const TextStyle(
      color: Colors.white,
      fontSize: 21,
      fontWeight: FontWeight.w700,
    ),
  );

  @override
  Widget build(BuildContext context) {
    final subtitle = switch (type) {
      HomeType.team => 'Team overview',
      HomeType.platform => 'Platform overview',
      HomeType.personal => 'My workday',
      HomeType.unassigned => 'My account',
    };
    return Column(
      spacing: 14,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Container(
          padding: const EdgeInsets.all(22),
          decoration: BoxDecoration(
            color: const Color(0xff163b2c),
            borderRadius: BorderRadius.circular(22),
            image: const DecorationImage(
              image: AssetImage('assets/ash-branch.webp'),
              alignment: Alignment.centerRight,
              fit: BoxFit.cover,
              opacity: 0.13,
            ),
          ),
          child: Column(
            spacing: 8,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                subtitle,
                style: const TextStyle(
                  color: Color(0xffcfdfc5),
                  fontWeight: FontWeight.w600,
                ),
              ),
              Text(
                user.name.isEmpty ? user.email : user.name,
                style: const TextStyle(
                  fontWeight: FontWeight.bold,
                  fontSize: 26,
                  color: Colors.white,
                ),
              ),
              if (data['today'] != null)
                Text(
                  [
                    day(data['today']),
                    if ((data['branch'] ?? '') != '') data['branch'],
                  ].join('  ·  '),
                  style: const TextStyle(color: Colors.white),
                ),
              ?attendanceOverview(),
              if (attendanceButton != null) const SizedBox(height: 1),
              ?attendanceButton,
            ],
          ),
        ),
        ?shortcuts,
        ...switch (type) {
          HomeType.personal => personal(),
          HomeType.team => team(),
          HomeType.platform => [
            card('Companies', [
              row('Total', data['total_companies']),
              row('Active', data['active_companies']),
              row('Suspended', data['suspended_companies']),
              row('Employees', data['total_employees']),
            ]),
          ],
          HomeType.unassigned => [
            const Text(
              'No active company membership. Contact your administrator.',
            ),
          ],
        },
      ],
    );
  }
}
