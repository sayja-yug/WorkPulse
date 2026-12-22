import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import 'package:timezone/timezone.dart' as tz;

import '../auth/session.dart';
import 'access.dart';

class Editor extends StatefulWidget {
  const Editor({
    super.key,
    required this.section,
    required this.access,
    required this.api,
    required this.meta,
    this.record,
    this.transfer = false,
  });
  final Section section;
  final PeopleAccess access;
  final AuthRepository api;
  final Json meta;
  final Json? record;
  final bool transfer;
  @override
  State<Editor> createState() => _EditorState();
}

class _EditorState extends State<Editor> {
  final form = GlobalKey<FormState>();
  late final Json values = {...?widget.record};
  final changes = <String, dynamic>{};
  bool saving = false;
  String? error;
  bool get creating => widget.record == null;
  bool get transfer => widget.transfer;
  Section get section => widget.section;
  void change(String key, dynamic value) {
    values[key] = value;
    if (value == widget.record?[key]) {
      changes.remove(key);
    } else {
      changes[key] = value;
    }
  }

  Widget field(
    String key,
    String label, {
    bool required = false,
    bool number = false,
    bool sensitive = false,
  }) => TextFormField(
    key: ValueKey(key),
    initialValue: values[key]?.toString() ?? '',
    obscureText: sensitive,
    keyboardType: number
        ? const TextInputType.numberWithOptions(decimal: true, signed: true)
        : key == 'email'
        ? TextInputType.emailAddress
        : key == 'phone'
        ? TextInputType.phone
        : TextInputType.text,
    decoration: InputDecoration(labelText: label),
    validator: (v) {
      final text = v!.trim();
      if (text.isEmpty) return required ? 'Enter $label' : null;
      if (key == 'email' &&
          !RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(text)) {
        return 'Enter a valid email';
      }
      if (key == 'timezone' &&
          !tz.timeZoneDatabase.locations.containsKey(text)) {
        return 'Enter an IANA time zone';
      }
      if (key == 'currency' && !RegExp(r'^[A-Z]{3}$').hasMatch(text)) {
        return 'Use a three-letter currency code';
      }
      if (number) {
        final n = double.tryParse(text);
        if (n == null || !n.isFinite) return 'Enter a number';
        if (key == 'latitude' && n.abs() > 90 ||
            key == 'longitude' && n.abs() > 180) {
          return 'Coordinate out of range';
        }
        if (['geofence_radius', 'level'].contains(key) &&
            (int.tryParse(text) == null || n < 1)) {
          return 'Enter a positive whole number';
        }
        if (key == 'base_salary' && n < 0) return 'Enter a non-negative salary';
      }
      return null;
    },
    onChanged: (v) => change(key, number && v.trim().isEmpty ? null : v.trim()),
  );

  Widget toggle(String key, String label, {bool initial = false}) =>
      SwitchListTile(
        contentPadding: EdgeInsets.zero,
        title: Text(label),
        value: values[key] ?? initial,
        onChanged: (v) => setState(() => change(key, v)),
      );

  Widget choice(
    String key,
    String label,
    Map<String, String> options, {
    String? fallback,
  }) {
    final selected = values[key] ?? fallback ?? '';
    return DropdownButtonFormField<String>(
      key: ValueKey(key),
      initialValue: options.containsKey(selected) ? selected : '',
      isExpanded: true,
      decoration: InputDecoration(labelText: label),
      items: [
        if (fallback == null)
          const DropdownMenuItem(value: '', child: Text('Not assigned')),
        for (final e in options.entries)
          DropdownMenuItem(
            value: e.key,
            child: Text(e.value, overflow: TextOverflow.ellipsis),
          ),
      ],
      onChanged: (v) => change(key, v == '' ? null : v),
    );
  }

  Widget reference(String key, String label, String list) =>
      choice(key, label, {
        for (final item in widget.meta[list] ?? [])
          if (item['is_active'] != false || item['id'] == values[key])
            item['id'] as String: item['name'] as String,
      });
  Widget date([String key = 'joining_date', String label = 'Joining date']) =>
      FormField<String>(
        initialValue: values[key],
        validator: (v) => v == null ? 'Choose a date' : null,
        builder: (state) => InkWell(
          onTap: () async {
            final d = await showDatePicker(
              context: context,
              initialDate:
                  DateTime.tryParse(state.value ?? '') ?? DateTime.now(),
              firstDate: DateTime(1900),
              lastDate: DateTime(2100),
            );
            if (d != null && mounted) {
              final value = DateFormat('yyyy-MM-dd').format(d);
              state.didChange(value);
              change(key, value);
            }
          },
          child: InputDecorator(
            decoration: InputDecoration(
              labelText: label,
              errorText: state.errorText,
              suffixIcon: const Icon(Icons.calendar_month),
            ),
            child: Text(state.value ?? 'Select date'),
          ),
        ),
      );

  List<Widget> fields() {
    if (section == Section.holidays) {
      return [
        field('name', 'Holiday name', required: true),
        date('date', 'Holiday date'),
        choice('type', 'Type', const {
          'PUBLIC': 'Public',
          'OPTIONAL': 'Optional',
          'COMPANY': 'Company',
        }, fallback: 'PUBLIC'),
        toggle('is_active', 'Active', initial: true),
      ];
    }
    if (transfer) {
      return [
        Text(
          widget.record!['full_name'],
          style: Theme.of(context).textTheme.titleLarge,
        ),
        reference('branch', 'Branch', 'branches'),
        reference('department', 'Department', 'departments'),
        field('notes', 'Transfer notes'),
        const Text('The employee will be notified of this transfer.'),
      ];
    }
    if (section == Section.employees) {
      return [
        field('first_name', 'First name', required: true),
        field('last_name', 'Last name'),
        if (creating) field('employee_code', 'Employee code (auto if blank)'),
        field('phone', 'Phone'),
        field('email', 'Work email'),
        date(),
        if (creating) ...[
          reference('branch', 'Branch', 'branches'),
          reference('department', 'Department', 'departments'),
        ],
        reference('designation', 'Designation', 'designations'),
        choice('employment_type', 'Employment type', {
          for (final v in [
            'FULL_TIME',
            'PART_TIME',
            'CONTRACT',
            'INTERN',
            'TEMPORARY',
          ])
            v: describe(v),
        }, fallback: 'FULL_TIME'),
        if (creating && widget.access.can('shift.assign'))
          reference('shift_id', 'Shift', 'shifts'),
        toggle('is_field_employee', 'Field employee'),
        field('address', 'Address'),
        field('city', 'City'),
        field('state', 'State'),
        field('emergency_contact_name', 'Emergency contact'),
        field('emergency_contact_phone', 'Emergency phone'),
        if (widget.access.can('payroll.view')) ...[
          choice('salary_type', 'Salary basis', {
            for (final v in ['MONTHLY', 'WEEKLY', 'DAILY', 'HOURLY']) v: v,
          }, fallback: 'MONTHLY'),
          field('base_salary', 'Base salary', number: true),
        ],
        if (widget.access.can('employee.view_bank')) ...[
          field('bank_name', 'Bank name'),
          field('bank_account_number', 'Account number', sensitive: true),
          field('bank_ifsc_code', 'IFSC'),
        ],
        if (creating && widget.access.can('role.assign'))
          toggle('send_invite', 'Email a sign-in invitation'),
      ];
    }
    return [
      field('name', 'Name', required: true),
      if ([Section.branches, Section.departments].contains(section))
        field('code', 'Code', required: true),
      if ([Section.branches, Section.company].contains(section)) ...[
        field('address', 'Address'),
        field('city', 'City'),
        field('state', 'State'),
        field('country', 'Country'),
      ] else
        field('description', 'Description'),
      if (section == Section.branches) ...[
        field('latitude', 'Latitude', number: true),
        field('longitude', 'Longitude', number: true),
        field(
          'geofence_radius',
          'Geofence radius (metres)',
          number: true,
          required: !creating,
        ),
        toggle('is_head_office', 'Head office'),
      ],
      if (section == Section.designations)
        field('level', 'Seniority level', number: true, required: !creating),
      if (section != Section.company)
        toggle('is_active', 'Active', initial: true),
      if (section == Section.company) ...[
        field('zip_code', 'Postal code'),
        field('phone', 'Phone'),
        field('email', 'Company email'),
        field('website', 'Website'),
        field('timezone', 'Time zone', required: true),
        field('currency', 'Currency', required: true),
        const Text('Working days'),
        Wrap(
          spacing: 6,
          children: [
            for (final day in ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'])
              FilterChip(
                label: Text(day),
                selected: (values['working_days'] ?? []).contains(day),
                onSelected: (on) {
                  final days = List<String>.from(values['working_days'] ?? []);
                  if (on) {
                    days.add(day);
                  } else {
                    days.remove(day);
                  }
                  setState(() => change('working_days', days));
                },
              ),
          ],
        ),
      ],
    ];
  }

  Future<void> save() async {
    if (saving || !form.currentState!.validate()) return;
    if (changes.containsKey('type') && section == Section.holidays) {
      changes['is_optional'] = changes['type'] == 'OPTIONAL';
    }
    if (changes.isEmpty) {
      setState(() => error = 'No changes to save.');
      return;
    }
    if ((values['latitude'] == null) != (values['longitude'] == null)) {
      setState(() => error = 'Enter both coordinates or clear both.');
      return;
    }
    if (values['send_invite'] == true && (values['email'] ?? '').isEmpty) {
      setState(() => error = 'Enter an email for the invitation.');
      return;
    }
    if (section == Section.company && (values['working_days'] ?? []).isEmpty) {
      setState(() => error = 'Select at least one working day.');
      return;
    }
    if (transfer &&
        changes.entries.any(
          (e) => ['branch', 'department'].contains(e.key) && e.value == null,
        )) {
      setState(() => error = 'Transfer requires a destination.');
      return;
    }
    if (transfer &&
        !['branch', 'department'].any((key) => changes[key] != null)) {
      setState(() => error = 'Choose a new branch or department.');
      return;
    }
    setState(() {
      saving = true;
      error = null;
    });
    final path = creating
        ? section.path
        : '${section.path}${widget.record!['id']}/';
    try {
      if (transfer) {
        await widget.api.request(
          '${path}transfer/',
          body: {
            'branch_id': ?changes['branch'],
            'department_id': ?changes['department'],
            'notes': ?changes['notes'],
          },
        );
      } else {
        await widget.api.request(path, body: changes, patch: !creating);
      }
      if (mounted) Navigator.pop(context, true);
    } on SessionExpired catch (e) {
      if (mounted) Navigator.pop(context, e);
    } catch (e) {
      if (mounted) {
        setState(() {
          saving = false;
          error = problem(e);
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final label = switch (section) {
      Section.employees => 'employee',
      Section.branches => 'branch',
      Section.departments => 'department',
      Section.designations => 'designation',
      Section.holidays => 'holiday',
      Section.company => 'company',
    };
    return PopScope(
      canPop: !saving,
      child: Scaffold(
        appBar: AppBar(
          title: Text(
            transfer
                ? 'Transfer employee'
                : '${creating ? "Add" : "Edit"} $label',
          ),
        ),
        bottomNavigationBar: SafeArea(
          minimum: const EdgeInsets.all(14),
          child: SizedBox(
            height: 50,
            child: FilledButton(
              onPressed: saving ? null : save,
              child: Text(
                saving
                    ? 'Saving…'
                    : transfer
                    ? 'Confirm transfer'
                    : 'Save changes',
              ),
            ),
          ),
        ),
        body: SafeArea(
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 600),
              child: AbsorbPointer(
                absorbing: saving,
                child: Form(
                  key: form,
                  child: SingleChildScrollView(
                    padding: const EdgeInsets.all(20),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      spacing: 16,
                      children: [
                        ...fields(),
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
            ),
          ),
        ),
      ),
    );
  }
}
