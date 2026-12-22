import 'dart:typed_data';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import '../auth/session.dart';
import '../people/access.dart' show describe, problem;

part 'permissions.dart';

enum AdminSection {
  overview('Company overview', 'reports/overview/'),
  punches('Punch report', 'reports/punches/'),
  attendance('Attendance summary', 'reports/attendance/'),
  workforce('Workforce today', 'reports/workforce/'),
  bank('Bank details', 'reports/bank-details/'),
  payroll('Payroll report', 'reports/payroll/'),
  roles('Roles', 'auth/roles/'),
  permissions('Permissions', 'auth/permissions/'),
  members('Member access', 'auth/member-grants/'),
  subscription('Subscription', 'subscriptions/current/read-only/'),
  plans('Plans', 'subscriptions/plans/'),
  invoices('Invoices', 'subscriptions/invoices/read-only/'),
  health('System check', 'health/'),
  tenants('Tenants', 'businesses/'),
  billing('Platform billing', 'subscriptions/platform-overview/');

  const AdminSection(this.label, this.path);
  final String label, path;
  static List<AdminSection> available(Session user) {
    final can = user.supports;
    if (user.platform && user.legacyServer && !user.billingAccess) return [];
    if (user.platform) return [tenants, if (user.billingAccess) billing];
    if (user.current == null) return [];
    final owner = user.roles.contains('BUSINESS_OWNER');
    return [
      if (can('report.view')) overview,
      if (can('attendance.view_reports')) ...[punches, attendance, workforce],
      if (can('employee.view_bank')) bank,
      if (can('report.view') && can('payroll.view')) payroll,
      if (can('role.view')) ...[roles, permissions],
      if (owner && can('role.assign')) members,
      if (can('subscription.view')) ...[subscription, plans, invoices],
      if (owner && can('business.update')) health,
    ];
  }
}

class AdminPage extends StatefulWidget {
  const AdminPage({
    super.key,
    required this.user,
    required this.api,
    required this.expired,
    required this.changed,
    required this.onExit,
  });
  final Session user;
  final AuthRepository api;
  final VoidCallback expired, changed, onExit;
  @override
  State<AdminPage> createState() => _AdminPageState();
}

List<Json> _rows(Json data) => (data['results'] as List? ?? []).cast<Json>();
String _label(String name) {
  final s = name.replaceAll('_', ' ');
  return s.isEmpty ? '' : s[0].toUpperCase() + s.substring(1);
}

class _AdminPageState extends State<AdminPage> {
  late final sections = AdminSection.available(widget.user);
  late AdminSection section = sections.first;
  int page = 1;
  Json data = {};
  List<Json> branches = [];
  String branch = '', group = 'active';
  DateTimeRange? dates;
  bool busy = true, exporting = false, bankOpen = false;
  String? error;
  bool get punches => section == AdminSection.punches;
  bool get bank => section == AdminSection.bank;
  bool get attendance => section == AdminSection.attendance;
  bool get workforce => section == AdminSection.workforce;
  bool get blocked => busy || exporting;
  @override
  void initState() {
    super.initState();
    if (sections.isNotEmpty) load();
  }

  String day(DateTime d) => d.toIso8601String().split('T').first;
  String path({bool csv = false}) {
    final query = <String, String>{
      if (branch != '') 'branch': branch,
      if (workforce) 'group': group,
      if (dates != null) ...{
        'date_from': day(dates!.start),
        'date_to': day(dates!.end),
      },
      if (csv)
        'download': 'csv'
      else if (punches ||
          workforce ||
          bank ||
          [
            AdminSection.roles,
            AdminSection.permissions,
            AdminSection.plans,
            AdminSection.invoices,
            AdminSection.tenants,
          ].contains(section))
        'page': '$page',
    };
    return section.path +
        (query.isEmpty ? '' : '?${Uri(queryParameters: query).query}');
  }

  Future<void> load() async {
    setState(() {
      busy = true;
      error = null;
      data = {};
    });
    try {
      if (bank && !bankOpen) {
        data = await widget.api.request(
          'reports/bank-details/?branches_only=true',
        );
      } else {
        data = await widget.api.request(path());
      }
      if (data['branches'] is List) {
        branches = (data['branches'] as List).cast<Json>();
      }
    } on SessionExpired {
      if (mounted) widget.expired();
    } catch (e) {
      error = problem(e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void reset(AdminSection next) {
    section = next;
    page = 1;
    branch = '';
    dates = null;
    group = 'active';
    bankOpen = false;
    branches = [];
    load();
  }

  Future<void> range() async {
    final picked = await showDateRangePicker(
      context: context,
      firstDate: DateTime(1900),
      lastDate: DateTime(2100),
      initialDateRange: dates,
    );
    if (!mounted || picked == null) return;
    dates = picked;
    page = 1;
    load();
  }

  void message(String text) =>
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  Future<void> export() async {
    if (blocked || !punches) return;
    setState(() => exporting = true);
    try {
      final file = await widget.api.request(path(csv: true), download: true);
      if (!mounted) return;
      final saved = await FilePicker.saveFile(
        fileName: 'punch-report.csv',
        mimeType: 'text/csv',
        bytes: file['bytes'] as Uint8List,
      );
      if (mounted && saved != null) message('Punch report saved');
    } on SessionExpired {
      if (mounted) widget.expired();
    } catch (e) {
      if (mounted) message(problem(e));
    } finally {
      if (mounted) setState(() => exporting = false);
    }
  }

  Future<void> toggle(Json row) async {
    if (!widget.user.canToggleTenant ||
        section != AdminSection.tenants ||
        blocked) {
      return;
    }
    final active = row['is_active'] == true;
    final verb = active ? 'Suspend' : 'Activate';
    final yes = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text("$verb ${row['name']}?"),
        content: Text(
          "Company · ${row['slug']}\nThis changes access for the entire company.",
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(c),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(c, true),
            child: Text('Confirm $verb'),
          ),
        ],
      ),
    );
    if (!mounted || yes != true) return;
    setState(() => busy = true);
    try {
      final updated = await widget.api.request(
        "businesses/${row['id']}/toggle-status/",
        body: {'expected_active': active},
      );
      if (!mounted) return;
      if (updated['is_active'] != !active) throw const FormatException();
      widget.changed();
      message('Company status updated');
    } on SessionExpired {
      if (mounted) widget.expired();
      return;
    } catch (e) {
      if (mounted) message(problem(e));
    }
    if (mounted) await load();
  }

  Future<void> access({Json? member, Json? role}) async {
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _Permissions(
        api: widget.api,
        user: widget.user,
        member: member,
        role: role,
      ),
    );
    if (!mounted || saved == null) return;
    if (!saved) {
      widget.expired();
      return;
    }
    message('Changes saved');
    await load();
  }

  Widget entry(
    String title,
    String subtitle, {
    Widget? trailing,
    VoidCallback? tap,
  }) => Card(
    child: ListTile(
      title: Text(title),
      subtitle: Text(subtitle),
      trailing: trailing,
      onTap: tap,
    ),
  );
  Widget facts(Json map, List<String> keys) => Card(
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final key in keys)
            if (map[key] != null)
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 5),
                child: Text("${_label(key)} · ${describe(map[key])}"),
              ),
        ],
      ),
    ),
  );
  Widget record(Json row) {
    final person = "${row['employee']} · ${row['employee_code']}";
    final name = describe(row['name']);
    final currency = widget.user.currency;
    switch (section) {
      case AdminSection.punches:
        return entry(
          person,
          "${row['date']}\nIn ${row['check_in'] ?? 'Missing'} · Out ${row['check_out'] ?? 'Missing'}",
        );
      case AdminSection.workforce:
        return entry(person, describe(row['branch']));
      case AdminSection.bank:
        final account = (row['bank_account_number'] ?? '').toString();
        final last = account.length > 4
            ? account.substring(account.length - 4)
            : '';
        return Card(
          child: ExpansionTile(
            title: Text(person),
            subtitle: Text("${describe(row['bank_name'])} · ••••$last"),
            children: [
              ListTile(
                title: Text(describe(row['bank_account_number'])),
                subtitle: Text("IFSC · ${describe(row['bank_ifsc_code'])}"),
              ),
            ],
          ),
        );
      case AdminSection.payroll:
        return entry(
          name,
          "${row['period_start']} – ${row['period_end']}\n${row['status']} · ${row['employee_count']} employees\nGross $currency ${describe(row['gross'])}\nDeductions $currency ${describe(row['deductions'])}\nNet $currency ${describe(row['net'])}",
        );
      case AdminSection.roles:
        return entry(
          name,
          "${row['code']} · ${row['is_system'] == true ? 'System' : 'Custom'}",
          tap: () => access(role: row),
          trailing: const Icon(Icons.chevron_right),
        );
      case AdminSection.permissions:
        return entry(name, "${row['code']}\n${describe(row['description'])}");
      case AdminSection.members:
        return entry(
          name,
          describe(row['email']),
          tap: () => access(member: row),
          trailing: const Icon(Icons.tune),
        );
      case AdminSection.plans:
        return entry(
          name,
          "Monthly $currency ${row['monthly_price']} · Annual $currency ${row['annual_price']}\n${describe(row['description'])}\nEmployees ${row['max_employees']} · Branches ${row['max_branches']}",
        );
      case AdminSection.invoices:
        return entry(
          describe(row['invoice_number']),
          "${row['plan_name']} · ${row['status']}\nDue ${row['due_date']} · Total $currency ${row['total']}\nTax $currency ${row['tax']}",
        );
      case AdminSection.tenants:
        final active = row['is_active'] == true;
        return Card(
          child: ExpansionTile(
            title: Text(name),
            subtitle: Text(
              "${row['slug']} · ${active ? 'Active' : 'Suspended'}",
            ),
            children: [
              facts(row, [
                'city',
                'owner_name',
                'active_employees',
                'total_employees',
                if (widget.user.billingAccess) ...[
                  'plan_name',
                  'subscription_status',
                  'current_period_end',
                ],
              ]),
              if (widget.user.canToggleTenant)
                TextButton(
                  onPressed: () => toggle(row),
                  child: Text(active ? 'Suspend' : 'Activate'),
                ),
            ],
          ),
        );
      default:
        return const SizedBox.shrink();
    }
  }

  List<Widget> get contents {
    final rows = _rows(data);
    final more = punches
        ? page * 10 < (data['count'] ?? 0)
        : data['next'] != null;
    return [
      if (branches.isNotEmpty)
        DropdownButton<String>(
          isExpanded: true,
          value: branch,
          items: [
            const DropdownMenuItem(
              value: '',
              child: Text('All accessible branches'),
            ),
            for (final b in branches)
              DropdownMenuItem<String>(value: b['id'], child: Text(b['name'])),
          ],
          onChanged: blocked
              ? null
              : (v) {
                  branch = v!;
                  page = 1;
                  load();
                },
        ),
      if (punches || attendance)
        Wrap(
          children: [
            TextButton.icon(
              onPressed: exporting ? null : range,
              icon: const Icon(Icons.date_range),
              label: Text(
                dates == null
                    ? 'Choose date range'
                    : '${day(dates!.start)} – ${day(dates!.end)}',
              ),
            ),
            if (dates != null)
              TextButton(
                onPressed: blocked
                    ? null
                    : () {
                        dates = null;
                        page = 1;
                        load();
                      },
                child: const Text('Reset dates'),
              ),
            if (punches)
              TextButton.icon(
                onPressed: blocked ? null : export,
                icon: const Icon(Icons.download),
                label: const Text('Download CSV'),
              ),
          ],
        ),
      if (exporting) const LinearProgressIndicator(),
      if (punches)
        Text("${data['count']} punches · ${describe(data['timezone'])}"),
      if (workforce)
        DropdownButton<String>(
          isExpanded: true,
          value: group,
          items: [
            for (final key in ['active', 'present', 'absent', 'on_leave'])
              DropdownMenuItem(value: key, child: Text(_label(key))),
          ],
          onChanged: (v) {
            group = v!;
            page = 1;
            load();
          },
        ),
      if (bank)
        FilledButton(
          onPressed: () {
            bankOpen = !bankOpen;
            page = 1;
            load();
          },
          child: Text(
            bankOpen ? 'Close bank report' : 'Open confidential bank report',
          ),
        ),
      if (section == AdminSection.roles &&
          widget.user.roles.contains('BUSINESS_OWNER') &&
          widget.user.permissions.contains('role.create'))
        FilledButton(
          onPressed: () => access(),
          child: const Text('Create role'),
        ),
      if (section == AdminSection.overview) ...[
        facts(data, [
          'branches_count',
          'departments_count',
          'total_employees',
          'active_employees',
        ]),
        if (data['attendance_today'] != null)
          facts(data['attendance_today'], ['present', 'absent', 'on_leave']),
        if ((data['financials'] ?? {}).isNotEmpty) ...[
          Text(widget.user.currency),
          facts(data['financials'], [
            'monthly_payroll_total',
            'monthly_expenses_total',
          ]),
        ],
      ] else if (attendance) ...[
        Text("${data['period']['from']} – ${data['period']['to']}"),
        for (final item in data['summary'])
          entry(describe(item['status']), "${item['count']} records"),
        if (data['summary'].isEmpty) const Text('No attendance records'),
        for (final item in data['timeline'])
          Text(
            "${item['date']} · ${describe(item['status'])} · ${item['count']}",
          ),
      ] else if (section == AdminSection.subscription) ...[
        Text(widget.user.currency),
        facts(data, [
          'plan_name',
          'status',
          'billing_cycle',
          'current_period_start',
          'current_period_end',
          'max_employees',
          'max_branches',
          'monthly_price',
          'annual_price',
          'plan_description',
        ]),
      ] else if (section == AdminSection.health) ...[
        facts(data, [
          'status',
          'database',
          'database_engine',
          'database_check_ms',
          'version',
        ]),
        Text(widget.user.roles.join(' · ')),
        const Divider(),
        for (final code in (widget.user.permissions.toList()..sort()))
          Text(code),
      ] else if (section == AdminSection.billing) ...[
        facts(data['metrics'], [
          'total_companies',
          'active_companies',
          'total_employees',
          'mrr',
          'arr',
        ]),
        for (final plan in data['plans'] ?? [])
          Card(
            child: ExpansionTile(
              title: Text(plan['name']),
              subtitle: Text(
                "${plan['active_subscriptions']} subscriptions · MRR INR ${plan['mrr_contribution']}",
              ),
              children: [
                facts(plan, ['monthly_price', 'annual_price']),
                for (final c in plan['companies'])
                  ListTile(
                    title: Text(c['name']),
                    subtitle: Text(
                      "${c['billing_cycle']} · Ends ${c['period_end']}",
                    ),
                  ),
              ],
            ),
          ),
      ] else if (!bank || bankOpen) ...[
        if (rows.isEmpty) const Center(child: Text('No records found')),
        for (final row in rows) record(row),
        if (page > 1 || more)
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              IconButton(
                tooltip: 'Previous page',
                onPressed: blocked || page == 1
                    ? null
                    : () {
                        page--;
                        load();
                      },
                icon: const Icon(Icons.chevron_left),
              ),
              Text('Page $page'),
              IconButton(
                tooltip: 'Next page',
                onPressed: blocked || !more
                    ? null
                    : () {
                        page++;
                        load();
                      },
                icon: const Icon(Icons.chevron_right),
              ),
            ],
          ),
      ],
    ];
  }

  @override
  Widget build(BuildContext context) {
    if (sections.isEmpty) {
      return const Center(child: Text('Access unavailable'));
    }
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (p, _) {
        if (!p) widget.onExit();
      },
      child: Scaffold(
        appBar: AppBar(
          leading: BackButton(onPressed: widget.onExit),
          title: Text(widget.user.platform ? 'Platform' : 'Reports & admin'),
          actions: [
            IconButton(
              onPressed: blocked ? null : load,
              icon: const Icon(Icons.refresh),
              tooltip: 'Refresh',
            ),
          ],
        ),
        body: Column(
          children: [
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 18),
              child: DropdownButton<AdminSection>(
                isExpanded: true,
                value: section,
                items: [
                  for (final s in sections)
                    DropdownMenuItem(value: s, child: Text(s.label)),
                ],
                onChanged: blocked ? null : (v) => reset(v!),
              ),
            ),
            Expanded(
              child: busy
                  ? const Center(child: CircularProgressIndicator())
                  : error != null
                  ? Center(
                      child: TextButton(
                        onPressed: load,
                        child: Text('$error\nTry again'),
                      ),
                    )
                  : RefreshIndicator(
                      onRefresh: exporting ? () async {} : load,
                      child: ListView(
                        physics: const AlwaysScrollableScrollPhysics(),
                        padding: const EdgeInsets.all(16),
                        children: contents,
                      ),
                    ),
            ),
          ],
        ),
      ),
    );
  }
}
