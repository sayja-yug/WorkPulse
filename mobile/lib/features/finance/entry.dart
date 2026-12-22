part of 'finance.dart';

const _rules = {
  'standard_daily_hours': 'Daily hours',
  'standard_weekly_hours': 'Weekly hours',
  'enable_overtime': 'Overtime',
  'overtime_multiplier': 'Overtime multiplier',
  'enable_shortfall_deduction': 'Deduct shortfall',
  'enable_unpaid_leave_deduction': 'Deduct unpaid leave',
};

int? _hundredths(String text) {
  if (!RegExp(r'^[0-9]{1,10}(\.[0-9]{1,2})?$').hasMatch(text)) return null;
  final parts = text.split('.');
  return int.parse(parts.first) * 100 +
      (parts.length == 1 ? 0 : int.parse(parts.last.padRight(2, '0')));
}

String _preview(Json data, String currency) {
  final multiplier = _hundredths('${data['overtime_multiplier']}');
  if (multiplier == null) return 'Check the overtime multiplier.';
  final overtime = data['enable_overtime'] == true ? 250 * multiplier : 0;
  final shortfall = data['enable_shortfall_deduction'] == true ? 25000 : 0;
  final leave = data['enable_unpaid_leave_deduction'] == true ? 100000 : 0;
  final net = 3000000 + overtime - shortfall - leave;
  String amount(int cents) =>
      "${cents ~/ 100}.${(cents % 100).toString().padLeft(2, '0')}";
  return 'Sample only · $currency 30000 over 30 × 8 hours\n2 h overtime +${amount(overtime)}\n2 h shortfall −${amount(shortfall)}\n1 unpaid day −${amount(leave)}\nEstimated net · $currency ${amount(net)}';
}

class _Entry extends StatefulWidget {
  const _Entry({
    required this.title,
    required this.path,
    required this.initial,
    required this.summary,
    required this.today,
    required this.api,
    required this.user,
  });
  final String title, path;
  final String? summary, today;
  final Json initial;
  final AuthRepository api;
  final Session user;
  @override
  State<_Entry> createState() => _EntryState();
}

class _EntryState extends State<_Entry> {
  final form = GlobalKey<FormState>();
  late final Json values = {...widget.initial};
  bool saving = false, review = false, searching = false;
  String? error;
  String query = '';
  int page = 1;
  Json choices = {};
  Json? selected;
  bool get grant => widget.path == 'advances/';
  bool get advance => grant || widget.path == 'advances/request/';
  bool get cash => widget.path == 'expenses/transactions/';
  bool get policy => widget.path == 'payroll/runs/policy/';
  bool get run => widget.path == 'payroll/runs/';
  bool get payout =>
      widget.path.startsWith('payroll/') && widget.path.endsWith('disburse/');
  @override
  void initState() {
    super.initState();
    review = widget.summary != null && !payout;
    if (run) {
      final now = DateTime.parse(widget.today!);
      values['period_start'] = dateOnly(DateTime(now.year, now.month));
      values['period_end'] = dateOnly(DateTime(now.year, now.month + 1, 0));
    }
    if (advance) values['repayment_months'] = '1';
    if (cash) {
      values.addAll({
        'date': widget.today,
        'type': 'CASH_OUT',
        'payment_mode': 'CASH',
      });
    }
    if (payout) {
      values.addAll({
        'payment_date': widget.today,
        'payment_mode': 'BANK_TRANSFER',
      });
    }
    if (grant) findEmployees();
  }

  String dateOnly(DateTime date) => date.toIso8601String().split('T').first;
  Future<void> findEmployees() async {
    setState(() {
      searching = true;
      error = null;
      choices = {};
    });
    try {
      choices = await widget.api.request(
        'employees/?status=ACTIVE&page=$page&search=${Uri.encodeQueryComponent(query)}',
      );
    } on SessionExpired {
      if (mounted) Navigator.pop(context, false);
    } catch (e) {
      error = problem(e);
    } finally {
      if (mounted) setState(() => searching = false);
    }
  }

  Future<void> submit() async {
    if (saving) return;
    if (!review) {
      if (!form.currentState!.validate()) return;
      setState(() {
        review = true;
        error = null;
      });
      return;
    }
    setState(() {
      saving = true;
      error = null;
    });
    try {
      await widget.api.request(widget.path, body: values);
      if (mounted) Navigator.pop(context, true);
    } on SessionExpired {
      if (mounted) Navigator.pop(context, false);
    } catch (e) {
      if (mounted) {
        setState(() {
          saving = false;
          error = problem(e);
        });
      }
    }
  }

  Widget field(String key, String label, {bool optional = false, int? max}) {
    final months = key == 'repayment_months';
    final decimal = key == 'amount' || policy;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: TextFormField(
        key: ValueKey(key),
        initialValue: values[key]?.toString() ?? '',
        maxLength: max,
        decoration: InputDecoration(labelText: label, counterText: ''),
        keyboardType: months || decimal
            ? TextInputType.numberWithOptions(decimal: decimal)
            : null,
        validator: (raw) {
          final text = raw!.trim();
          if (text.isEmpty && !optional) return 'Required';
          if (months && (!RegExp(r'^[1-9][0-9]{0,2}$').hasMatch(text))) {
            return 'Enter 1 to 999 months';
          }
          if (decimal) {
            final n = _hundredths(text);
            if (n == null || n <= 0) {
              return 'Enter a positive number with up to 2 decimals';
            }
            if (key == 'standard_daily_hours' && n > 2400) {
              return 'Maximum 24 hours';
            }
            if (key == 'standard_weekly_hours' && n > 16800) {
              return 'Maximum 168 hours';
            }
          }
          return null;
        },
        onChanged: (text) {
          values[key] = text.trim();
          if (policy) setState(() {});
        },
      ),
    );
  }

  Widget date(String key, String label) => ListTile(
    contentPadding: EdgeInsets.zero,
    title: Text(label),
    trailing: Text(values[key]),
    onTap: () async {
      final picked = await showDatePicker(
        context: context,
        initialDate: DateTime.parse(values[key]),
        firstDate: key == 'period_end'
            ? DateTime.parse(values['period_start'])
            : DateTime(1900),
        lastDate: DateTime(2100),
      );
      if (mounted && picked != null) {
        setState(() {
          values[key] = dateOnly(picked);
          if (key == 'period_start' &&
              picked.isAfter(DateTime.parse(values['period_end']))) {
            values['period_end'] = values[key];
          }
        });
      }
    },
  );
  Widget dropdown(String key, List<String> options) => DropdownButton<String>(
    value: values[key],
    isExpanded: true,
    items: [
      for (final option in options)
        DropdownMenuItem(value: option, child: Text(describe(option))),
    ],
    onChanged: (v) => setState(() => values[key] = v),
  );
  List<Widget> get employeePicker => [
    TextFormField(
      initialValue: query,
      decoration: const InputDecoration(labelText: 'Search active employees'),
      textInputAction: TextInputAction.search,
      onFieldSubmitted: searching
          ? null
          : (s) {
              query = s.trim();
              page = 1;
              findEmployees();
            },
    ),
    if (searching)
      const LinearProgressIndicator()
    else ...[
      if ((choices['results'] ?? []).isEmpty)
        TextButton(
          onPressed: findEmployees,
          child: const Text('No employees found · Retry'),
        ),
      for (final row in choices['results'] ?? [])
        ListTile(
          title: Text(row['full_name']),
          subtitle: Text(row['employee_code']),
          onTap: () => setState(() {
            selected = row;
            values['employee'] = row['id'];
          }),
        ),
      Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          IconButton(
            onPressed: page == 1
                ? null
                : () {
                    page--;
                    findEmployees();
                  },
            icon: const Icon(Icons.chevron_left),
          ),
          Text('Page $page'),
          IconButton(
            onPressed: choices['next'] == null
                ? null
                : () {
                    page++;
                    findEmployees();
                  },
            icon: const Icon(Icons.chevron_right),
          ),
        ],
      ),
    ],
  ];
  List<Widget> get fields => [
    if (run) ...[
      field('name', 'Payroll name', max: 150),
      date('period_start', 'Start'),
      date('period_end', 'End'),
      field('notes', 'Notes', optional: true),
    ],
    if (policy) ...[
      for (final rule in _rules.entries)
        if (rule.key.startsWith('enable_'))
          SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: Text(rule.value),
            value: values[rule.key] == true,
            onChanged: (b) => setState(() => values[rule.key] = b),
          )
        else
          field(rule.key, rule.value),
      Text(_preview(values, widget.user.currency)),
    ],
    if (advance || cash) ...[
      if (cash) dropdown('type', ['CASH_IN', 'CASH_OUT']),
      field('amount', 'Amount (${widget.user.currency})'),
      if (advance) ...[
        field('repayment_months', 'Repayment months'),
        field('reason', 'Reason'),
      ] else ...[
        date('date', 'Date'),
        field('description', 'Description'),
      ],
    ],
    if (payout) date('payment_date', 'Paid on'),
    if (payout || cash) ...[
      dropdown('payment_mode', ['BANK_TRANSFER', 'CASH', 'CHEQUE', 'UPI']),
      field(
        cash ? 'reference' : 'reference_number',
        'Reference',
        max: 100,
        optional: true,
      ),
    ],
  ];
  @override
  Widget build(BuildContext context) {
    final picking = grant && selected == null;
    return PopScope(
      canPop: !saving,
      child: AlertDialog(
        scrollable: true,
        title: Text(widget.title),
        content: SizedBox(
          width: 400,
          child: Form(
            key: form,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  widget.user.current!.name,
                  style: Theme.of(context).textTheme.titleMedium,
                ),
                if (widget.summary != null) Text(widget.summary!),
                if (selected != null)
                  Text(
                    "${selected!['full_name']} · ${selected!['employee_code']}",
                  ),
                if (widget.title == 'Disburse')
                  const Text(
                    'Confirm only after payment. This records payment and notifies staff. No funds are transferred by this app.',
                  ),
                if (widget.title == 'Calculate')
                  const Text(
                    'This replaces payroll calculations for this period.',
                  ),
                if (widget.title == 'Approve' &&
                    widget.path.startsWith('payroll/'))
                  const Text(
                    'Approval creates payslips and applies advance deductions.',
                  ),
                if (picking)
                  ...employeePicker
                else if (!review)
                  ...fields
                else ...[
                  for (final entry in values.entries)
                    if (entry.key != 'employee' && entry.value != '')
                      Text(
                        "${_rules[entry.key] ?? describe(entry.key)} · ${entry.key == 'amount' ? widget.user.currency : ''} ${describe(entry.value)}",
                      ),
                  if (grant) const Text('This grants an approved advance.'),
                  if (policy) const Text('Save these rules for the company?'),
                ],
                if (error != null)
                  Text(
                    error!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: saving ? null : () => Navigator.pop(context),
            child: const Text('Cancel'),
          ),
          if (review && fields.isNotEmpty && !saving)
            TextButton(
              onPressed: () => setState(() => review = false),
              child: const Text('Edit'),
            ),
          if (!picking)
            FilledButton(
              onPressed: saving || error != null ? null : submit,
              child: Text(
                saving
                    ? 'Saving…'
                    : review
                    ? 'Confirm'
                    : 'Review',
              ),
            ),
        ],
      ),
    );
  }
}
