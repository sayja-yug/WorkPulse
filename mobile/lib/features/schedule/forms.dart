part of 'schedule.dart';

class _ScheduleForm extends StatefulWidget {
  const _ScheduleForm({
    required this.action,
    required this.values,
    required this.warning,
    required this.api,
    required this.path,
    required this.patch,
    required this.delete,
  });
  final String action, path;
  final Json values;
  final String? warning;
  final AuthRepository api;
  final bool patch, delete;
  @override
  State<_ScheduleForm> createState() => _ScheduleFormState();
}

class _ScheduleFormState extends State<_ScheduleForm> {
  final key = GlobalKey<FormState>();
  late final Json values = {...widget.values};
  final types = <Json>[];
  bool loading = false, saving = false;
  String? error;
  bool get applying => widget.path == 'leaves/apply/';
  bool get editing => widget.patch || widget.path == 'shifts/';
  @override
  void initState() {
    super.initState();
    if (applying) loadTypes();
    if (editing) {
      for (final entry in {
        'name': '',
        'code': '',
        'type': 'FIXED',
        'start_time': '09:00:00',
        'end_time': '18:00:00',
        'is_overnight': false,
        'is_active': true,
        'break_duration_minutes': 0,
        'grace_period_minutes': 15,
        'half_day_hours': 4,
        'full_day_hours': 8,
        'overtime_threshold_minutes': 0,
        'color': '#3B82F6',
      }.entries) {
        values[entry.key] ??= entry.value;
      }
      values.removeWhere(
        (k, v) => const [
          'id',
          'created_at',
          'updated_at',
          'business',
          'assigned_count',
          'is_night_shift',
        ].contains(k),
      );
    }
  }

  Future<void> loadTypes() async {
    setState(() {
      loading = true;
      error = null;
      types.clear();
    });
    try {
      int page = 1;
      while (mounted) {
        final data = await widget.api.request(
          'leaves/types/?is_active=true&page=${page++}',
        );
        types.addAll(_rows(data));
        if (data['next'] == null) break;
      }
      if (types.isEmpty) error = 'Ask HR to configure active leave types.';
    } on SessionExpired {
      if (mounted) Navigator.pop(context, false);
    } catch (e) {
      types.clear();
      error = problem(e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> save() async {
    if (saving || !key.currentState!.validate()) return;
    if (editing) {
      if (num.parse('${values['half_day_hours']}') >
          num.parse('${values['full_day_hours']}')) {
        setState(() => error = 'Half-day hours cannot exceed full-day hours.');
        return;
      }
      final overnight =
          values['end_time'].toString().compareTo(values['start_time']) <= 0;
      if (overnight != values['is_overnight']) {
        setState(() => error = 'Check the shift times and overnight setting.');
        return;
      }
    }
    setState(() {
      saving = true;
      error = null;
    });
    try {
      final payload = {...values};
      if (widget.patch) {
        payload.removeWhere((k, v) => '$v' == '${widget.values[k]}');
      }
      if (!widget.patch || payload.isNotEmpty) {
        await widget.api.request(
          widget.path,
          body: widget.delete ? null : payload,
          patch: widget.patch,
          delete: widget.delete,
        );
      }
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

  Widget field(
    String name,
    String label, {
    bool optional = false,
    bool numeric = false,
    int? limit,
  }) {
    final hours = name.endsWith('_hours');
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: TextFormField(
        initialValue: values[name]?.toString() ?? '',
        maxLength: limit,
        decoration: InputDecoration(labelText: label, counterText: ''),
        keyboardType: numeric
            ? TextInputType.numberWithOptions(decimal: hours)
            : null,
        validator: (raw) {
          final text = raw!.trim();
          if (text.isEmpty && !optional) return 'Required';
          if (name == 'color' && !RegExp(r'^#[0-9A-Fa-f]{6}$').hasMatch(text)) {
            return 'Use #RRGGBB';
          }
          if (numeric) {
            final value = hours ? double.tryParse(text) : int.tryParse(text);
            if (value == null ||
                !value.isFinite ||
                value < 0 ||
                hours && value > 24) {
              return hours ? 'Use 0 to 24 hours' : 'Use whole minutes';
            }
          }
          return null;
        },
        onChanged: (s) => values[name] = s.trim(),
      ),
    );
  }

  Widget toggle(String name, String label) => SwitchListTile(
    contentPadding: EdgeInsets.zero,
    title: Text(label),
    value: values[name] == true,
    onChanged: (b) => setState(() {
      values[name] = b;
      if (name == 'is_half_day' && b) values['end_date'] = values['start_date'];
    }),
  );
  Widget date(String name, String label) => ListTile(
    contentPadding: EdgeInsets.zero,
    title: Text(label),
    trailing: Text(values[name]),
    onTap: () async {
      final picked = await showDatePicker(
        context: context,
        initialDate: DateTime.parse(values[name]),
        firstDate: name == 'end_date'
            ? DateTime.parse(values['start_date'])
            : DateTime(1900),
        lastDate: DateTime(2100),
      );
      if (picked != null && mounted) {
        setState(() {
          values[name] = _date(picked);
          if (name == 'start_date' &&
              (values['is_half_day'] == true ||
                  picked.isAfter(DateTime.parse(values['end_date'])))) {
            values['end_date'] = values[name];
          }
        });
      }
    },
  );
  Widget time(String name, String label) => TextButton(
    onPressed: () async {
      final picked = await showTimePicker(
        context: context,
        initialTime: TimeOfDay.fromDateTime(
          DateTime.parse('2000-01-01T${values[name]}'),
        ),
      );
      if (mounted && picked != null) {
        setState(
          () => values[name] =
              '${picked.hour.toString().padLeft(2, '0')}:${picked.minute.toString().padLeft(2, '0')}:00',
        );
      }
    },
    child: Text('$label ${_time(values[name])}'),
  );
  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !saving,
    child: AlertDialog(
      scrollable: true,
      title: Text(widget.action),
      content: SizedBox(
        width: 400,
        child: AbsorbPointer(
          absorbing: saving,
          child: Form(
            key: key,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (widget.warning != null) Text(widget.warning!),
                if (loading)
                  const LinearProgressIndicator()
                else if (editing) ...[
                  field('name', 'Shift name', limit: 100),
                  field('code', 'Code', limit: 50),
                  DropdownButtonFormField<String>(
                    initialValue: values['type'],
                    items: [
                      for (final t in [
                        'FIXED',
                        'ROTATIONAL',
                        'NIGHT',
                        'FLEXIBLE',
                      ])
                        DropdownMenuItem(value: t, child: Text(t)),
                    ],
                    onChanged: (s) => values['type'] = s,
                  ),
                  Wrap(
                    children: [
                      time('start_time', 'Start'),
                      time('end_time', 'End'),
                    ],
                  ),
                  toggle('is_overnight', 'Overnight'),
                  toggle('is_active', 'Active'),
                  field(
                    'break_duration_minutes',
                    'Break minutes',
                    numeric: true,
                  ),
                  field('grace_period_minutes', 'Grace minutes', numeric: true),
                  field('half_day_hours', 'Half-day hours', numeric: true),
                  field('full_day_hours', 'Full-day hours', numeric: true),
                  field(
                    'overtime_threshold_minutes',
                    'Overtime threshold (min)',
                    numeric: true,
                  ),
                  field('color', 'Color', limit: 7),
                ] else if (applying && types.isNotEmpty) ...[
                  DropdownButtonFormField<String>(
                    isExpanded: true,
                    decoration: const InputDecoration(labelText: 'Leave type'),
                    items: [
                      for (final type in types)
                        DropdownMenuItem<String>(
                          value: type['id'],
                          child: Text(
                            type['name'],
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                    ],
                    validator: (s) => s == null ? 'Choose a leave type' : null,
                    onChanged: (s) => values['leave_type'] = s,
                  ),
                  date('start_date', 'Start'),
                  toggle('is_half_day', 'Half day'),
                  if (values['is_half_day'] != true) date('end_date', 'End'),
                  field('reason', 'Reason'),
                  field(
                    'emergency_contact',
                    'Emergency contact',
                    optional: true,
                    limit: 20,
                  ),
                ] else if (values.containsKey('effective_from'))
                  date('effective_from', 'Starts')
                else if (widget.path.startsWith('leaves/') && !applying)
                  field('comments', 'Comments', optional: true),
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
      ),
      actions: [
        TextButton(
          onPressed: saving ? null : () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        if (applying && types.isEmpty && !loading)
          TextButton(onPressed: loadTypes, child: const Text('Retry'))
        else
          FilledButton(
            onPressed: saving || loading ? null : save,
            child: Text(
              saving
                  ? 'Saving…'
                  : editing
                  ? 'Save'
                  : 'Confirm',
            ),
          ),
      ],
    ),
  );
}
