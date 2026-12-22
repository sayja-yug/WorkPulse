import 'package:flutter/material.dart';

import '../auth/session.dart';
import '../people/access.dart' show describe, problem;

part 'entry.dart';

enum FinanceSection {
  runs('Payroll', 'payroll/runs/'),
  policy('Payroll policy', 'payroll/runs/policy/'),
  slips('Payslips', 'payroll/payslips/'),
  advances('Advances', 'advances/'),
  cash('Cashbook', 'expenses/transactions/');

  const FinanceSection(this.label, this.path);
  final String label, path;
  static List<FinanceSection> available(Session user) {
    final can = user.permissions.contains;
    if (user.platform || user.current == null) return [];
    return [
      if (can('payroll.view')) ...[runs, policy],
      if (can('payroll.view_own') || can('payroll.view')) slips,
      if (can('advance.request') || can('advance.view')) advances,
      if (can('expense.view') || can('expense.create')) cash,
    ];
  }
}

class FinancePage extends StatefulWidget {
  const FinancePage({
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
  State<FinancePage> createState() => _FinancePageState();
}

class _FinancePageState extends State<FinancePage> {
  late final sections = FinanceSection.available(widget.user);
  late FinanceSection section = sections.first;
  bool busy = true;
  int page = 1;
  String? error;
  Json data = {}, me = {}, balance = {};
  bool can(String grant) => widget.user.supports(grant);
  bool get cash => section == FinanceSection.cash;
  bool get advances => section == FinanceSection.advances;
  bool get runs => section == FinanceSection.runs;
  bool get policy => section == FinanceSection.policy;
  bool get readable => cash
      ? can('expense.view')
      : advances
      ? can('advance.view')
      : true;
  String money(dynamic value) =>
      value == null ? '—' : '${widget.user.currency} $value';
  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load() async {
    setState(() {
      busy = true;
      error = null;
    });
    try {
      final result = await Future.wait([
        if (readable)
          widget.api.request(section.path + (policy ? '' : '?page=$page')),
        if (cash && readable) widget.api.request('expenses/balance/'),
        if (cash || advances || runs) widget.api.request('reports/me/'),
      ]);
      if (!mounted) return;
      data = readable ? result.first : {};
      if (cash && readable) balance = result[1];
      if (cash || advances || runs) me = result.last;
    } on SessionExpired {
      if (mounted) widget.expired();
    } catch (e) {
      error = problem(e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> open(
    String title,
    String path, {
    String? summary,
    Json? initial,
  }) async {
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _Entry(
        title: title,
        path: path,
        initial: initial ?? {},
        summary: summary,
        today: me['today'],
        api: widget.api,
        user: widget.user,
      ),
    );
    if (!mounted || saved == null) return;
    if (!saved) {
      widget.expired();
      return;
    }
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text('$title • Saved')));
    widget.changed();
    if (summary == null) page = 1;
    await load();
  }

  Widget action(String title, Json row, String summary) => TextButton(
    onPressed: () => open(
      title,
      "${section.path}${row['id']}/${title.toLowerCase()}/",
      summary: summary,
    ),
    child: Text(title),
  );
  Widget record(Json row) {
    final status = row['status'];
    final paid =
        row['is_disbursed'] == true ||
        status == 'LOCKED' && row['pay_date'] != null;
    final person = "${row['employee_name']} · ${row['employee_code']}";
    final period = "${row['period_start']} – ${row['period_end']}";
    final amount = money(
      row[runs
          ? 'total_net'
          : cash || advances
          ? 'amount'
          : 'net_salary'],
    );
    final summary = runs
        ? "${row['name']}\n$period\n${row['items_count']} employees · $amount"
        : "$person\n$amount";
    final title = runs
        ? row['name']
        : cash
        ? row['description']
        : person;
    final detail = runs
        ? "$period\n${paid ? 'DISBURSED' : status} · $amount"
        : cash
        ? "${row['date']} · ${describe(row['type'])}\n$amount"
        : advances
        ? "$status · $amount"
        : "${row['period'] ?? row['period_display']} · $amount";
    return Card(
      child: ExpansionTile(
        title: Text(title),
        subtitle: Text(detail),
        childrenPadding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
        expandedCrossAxisAlignment: CrossAxisAlignment.start,
        expandedAlignment: Alignment.centerLeft,
        children: [
          if (cash) ...[
            Text("${row['payment_mode']} · ${describe(row['reference'])}"),
            Text("Balance after entry · ${money(row['balance_after'])}"),
          ] else if (advances) ...[
            Text(describe(row['reason'])),
            Text(
              "Monthly deduction · ${money(row['monthly_deduction'])}\nRemaining · ${money(row['remaining_balance'])}",
            ),
            if (can('advance.approve'))
              Wrap(
                children: [
                  if (status == 'PENDING') ...[
                    action('Approve', row, summary),
                    action('Reject', row, summary),
                  ],
                  if (status == 'APPROVED') action('Disburse', row, summary),
                ],
              ),
          ] else ...[
            Text(
              "Gross · ${money(row[runs ? 'total_gross' : 'gross_salary'])}\nDeductions · ${money(row['total_deductions'])}\nNet · $amount",
            ),
            if (runs) ...[
              Text("${row['items_count']} employees"),
              if (paid) Text("Payment date · ${row['pay_date']}"),
              Wrap(
                children: [
                  if (can('payroll.calculate') &&
                      ['DRAFT', 'REVIEW'].contains(status))
                    action('Calculate', row, summary),
                  if (can('payroll.approve') &&
                      (row['items_count'] ?? 0) > 0) ...[
                    if (status == 'REVIEW') action('Approve', row, summary),
                    if (['APPROVED', 'LOCKED'].contains(status) && !paid)
                      action('Disburse', row, summary),
                  ],
                ],
              ),
              for (final item in row['items'] ?? [])
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text(
                    "${item['employee_name']} · ${item['employee_code']}",
                  ),
                  subtitle: Text(
                    "Gross ${money(item['gross_salary'])} · Deductions ${money(item['total_deductions'])}\nNet ${money(item['net_salary'])}",
                  ),
                ),
            ] else ...[
              Text("Overtime · ${row['overtime_hours']} h"),
              for (final component in row['components'] ?? [])
                Text(
                  "${component['component_name']} · ${money(component['amount'])}",
                ),
            ],
          ],
        ],
      ),
    );
  }

  Widget create(String label, String path, {Json? initial}) => FilledButton(
    onPressed: () => open(label, path, initial: initial),
    child: Text(label),
  );
  @override
  Widget build(BuildContext context) {
    final rows = (data['results'] as List? ?? []).cast<Json>();
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (p, _) {
        if (!p) widget.onExit();
      },
      child: Scaffold(
        appBar: AppBar(
          leading: BackButton(onPressed: widget.onExit),
          title: const Text('Finance'),
          actions: [
            IconButton(
              onPressed: busy ? null : load,
              tooltip: 'Refresh',
              icon: const Icon(Icons.refresh),
            ),
          ],
        ),
        body: Column(
          children: [
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 18),
              child: DropdownButton<FinanceSection>(
                isExpanded: true,
                value: section,
                items: [
                  for (final s in sections)
                    DropdownMenuItem(value: s, child: Text(s.label)),
                ],
                onChanged: busy
                    ? null
                    : (s) {
                        section = s!;
                        page = 1;
                        data = {};
                        load();
                      },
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
                      onRefresh: load,
                      child: ListView(
                        physics: const AlwaysScrollableScrollPhysics(),
                        padding: const EdgeInsets.all(16),
                        children: [
                          Text(
                            widget.user.current!.name,
                            style: Theme.of(context).textTheme.titleMedium,
                          ),
                          const SizedBox(height: 12),
                          if (policy) ...[
                            for (final field in _rules.entries)
                              ListTile(
                                title: Text(field.value),
                                subtitle: Text(describe(data[field.key])),
                              ),
                            Text(_preview(data, widget.user.currency)),
                            if (can('payroll.calculate'))
                              create(
                                'Edit policy',
                                section.path,
                                initial: {...data},
                              ),
                          ] else ...[
                            if (runs && can('payroll.calculate'))
                              create('New payroll', section.path),
                            if (cash) ...[
                              if (readable)
                                ListTile(
                                  contentPadding: EdgeInsets.zero,
                                  title: const Text('Current balance'),
                                  subtitle: Text(
                                    money(balance['current_balance']),
                                    style: Theme.of(context)
                                        .textTheme
                                        .headlineSmall,
                                  ),
                                ),
                              if (can('expense.create'))
                                create('Add transaction', section.path),
                            ],
                            if (advances && can('advance.request')) ...[
                              if (me['linked'] == true)
                                create('Request advance', 'advances/request/')
                              else
                                const Text(
                                  'Link your employee profile to request an advance.',
                                ),
                              if (can('advance.approve') &&
                                  can('employee.view') &&
                                  widget.user.roles.any(
                                    [
                                      'BUSINESS_OWNER',
                                      'HR_MANAGER',
                                      'ACCOUNTANT',
                                    ].contains,
                                  ))
                                create(
                                  'Grant advance',
                                  'advances/',
                                  initial: {'status': 'APPROVED'},
                                ),
                            ],
                            if (rows.isEmpty && readable)
                              const Center(
                                child: Padding(
                                  padding: EdgeInsets.all(24),
                                  child: Text('No records yet'),
                                ),
                              ),
                            for (final row in rows) record(row),
                            if (page > 1 || data['next'] != null)
                              Row(
                                mainAxisAlignment: MainAxisAlignment.center,
                                children: [
                                  IconButton(
                                    tooltip: 'Previous page',
                                    onPressed: page == 1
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
                                    onPressed: data['next'] == null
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
                        ],
                      ),
                    ),
            ),
          ],
        ),
      ),
    );
  }
}
