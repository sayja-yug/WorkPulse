import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import '../auth/session.dart';
import 'access.dart';
import 'editor.dart';
export 'access.dart' show PeopleAccess;

class People extends StatefulWidget {
  const People({
    super.key,
    required this.api,
    required this.user,
    required this.expired,
    required this.changed,
  });
  final AuthRepository api;
  final Session user;
  final VoidCallback expired, changed;
  @override
  State<People> createState() => _PeopleState();
}

class _PeopleState extends State<People> {
  late final access = PeopleAccess(widget.user);
  late Section section = access.sections.first;
  bool get staff => section == Section.employees;
  final filters = <String, String>{};
  final search = TextEditingController();
  Json data = {}, meta = {};
  List<Json> history = [];
  String? profileId, error;
  int page = 1;
  bool busy = false;
  @override
  void initState() {
    super.initState();
    load();
  }

  @override
  void dispose() {
    search.dispose();
    super.dispose();
  }

  Future<void> load({bool metadata = false}) async {
    if (busy) return;
    setState(() {
      busy = true;
      error = null;
    });
    try {
      if (profileId != null) {
        final results = await Future.wait([
          widget.api.request('employees/$profileId/'),
          widget.api.request('employees/$profileId/history/'),
        ]);
        data = results.first;
        history = (results.last['results'] as List).cast<Json>();
      } else if (section == Section.company) {
        data = await widget.api.request(
          'businesses/${widget.user.businessId}/',
        );
      } else {
        final results = await Future.wait([
          widget.api.request(listPath(section, page, filters)),
          if (staff && !widget.user.legacyServer && (meta.isEmpty || metadata))
            widget.api.request('employees/metadata/'),
        ]);
        data = results.first;
        if (results.length > 1) meta = results.last;
      }
    } on SessionExpired {
      if (mounted) widget.expired();
    } catch (e) {
      error = problem(e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void reset(Section next) {
    filters.clear();
    search.clear();
    page = 1;
    section = next;
    profileId = null;
    load(metadata: true);
  }

  void message(String text) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
  }

  Future<bool> confirm(String title, String description) async =>
      await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text(title),
          content: Text(description),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Confirm'),
            ),
          ],
        ),
      ) ??
      false;

  Future<void> edit([Json? row, bool transfer = false]) async {
    final result = await Navigator.push<Object>(
      context,
      MaterialPageRoute(
        builder: (_) => Editor(
          api: widget.api,
          access: access,
          section: section,
          meta: meta,
          record: row,
          transfer: transfer,
        ),
      ),
    );
    if (!mounted) return;
    if (result is SessionExpired) {
      widget.expired();
      return;
    }
    if (result == true) {
      message('Changes saved.');
      widget.changed();
      if (!staff) meta = {};
      if (row == null || transfer) {
        reset(section);
      } else {
        await load();
      }
    }
  }

  Future<void> assignManager() async {
    final ok = await confirm(
      'Assign branch manager?',
      "Make ${data['full_name']} the manager of ${data['branch_name']}? This replaces any existing manager and changes role access.",
    );
    if (!mounted || !ok) return;
    setState(() => busy = true);
    try {
      await widget.api.request(
        "branches/${data['branch']}/",
        patch: true,
        body: {'manager_id': data['user']},
      );
      if (mounted) message('Manager assigned.');
    } on SessionExpired {
      if (mounted) widget.expired();
      return;
    } catch (e) {
      if (mounted) message(problem(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
    if (mounted) await load();
  }

  Future<void> status(String action) async {
    final ok = await confirm(
      '${action[0].toUpperCase()}${action.substring(1)} employee?',
      "This changes ${data['full_name']}’s employment status in ${widget.user.current!.name}. The employee will be notified.",
    );
    if (!mounted || !ok) return;
    setState(() => busy = true);
    try {
      await widget.api.request('employees/$profileId/$action/', body: {});
      if (mounted) {
        widget.changed();
        message('Employment status updated.');
      }
    } on SessionExpired {
      if (mounted) widget.expired();
      return;
    } catch (e) {
      if (mounted) message(problem(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
    if (mounted) await load();
  }

  Future<void> spreadsheet(String operation) async {
    if (busy) return;
    setState(() => busy = true);
    bool imported = false;
    try {
      if (operation == 'import') {
        final file = await FilePicker.pickFile(
          type: FileType.custom,
          allowedExtensions: ['xlsx', 'csv'],
        );
        if (!mounted || file == null) return;
        final ok = await confirm(
          'Import employees?',
          'Add records from ${file.name} to ${widget.user.current!.name}? Valid rows are saved even if others are skipped.',
        );
        if (!mounted || !ok) return;
        final bytes = await file.readAsBytes();
        if (!mounted) return;
        final result = await widget.api.request(
          'employees/import-excel/',
          upload: () => FormData.fromMap({
            'file': MultipartFile.fromBytes(bytes, filename: file.name),
          }),
        );
        imported = true;
        if (mounted) {
          await showDialog<void>(
            context: context,
            builder: (ctx) => AlertDialog(
              scrollable: true,
              title: Text("${result['imported']} employees imported"),
              content: Text(
                [result['message'], ...result['errors'] ?? []].join('\n'),
              ),
              actions: [
                TextButton(
                  onPressed: () => Navigator.pop(ctx),
                  child: const Text('Close'),
                ),
              ],
            ),
          );
        }
      } else {
        final template = operation == 'template';
        final response = await widget.api.request(
          template
              ? 'employees/sample-template/'
              : listPath(section, page, filters, export: true),
          download: true,
        );
        if (!mounted) return;
        final uri = await FilePicker.saveFile(
          fileName: template ? 'employee-template.xlsx' : 'employees.xlsx',
          mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
          bytes: response['bytes'] as Uint8List,
        );
        if (mounted && uri != null) message('Spreadsheet saved.');
      }
    } on SessionExpired {
      if (mounted) widget.expired();
    } catch (e) {
      if (mounted) message(problem(e));
    } finally {
      if (mounted) setState(() => busy = false);
    }
    if (imported && mounted) {
      widget.changed();
      reset(section);
    }
  }

  Widget panel(List<Widget> children) => Card(
    elevation: 0,
    margin: const EdgeInsets.only(bottom: 12),
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 10,
        children: children,
      ),
    ),
  );
  Widget heading(String text) => Text(
    text,
    style: Theme.of(context).textTheme.titleLarge
        ?.copyWith(fontWeight: FontWeight.bold),
  );
  Widget info(String label, Object? value) => Row(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Expanded(
        flex: 2,
        child: Text(label, style: const TextStyle(color: Color(0xff53685b))),
      ),
      Expanded(
        flex: 3,
        child: Text(
          describe(value),
          textAlign: TextAlign.end,
          style: const TextStyle(fontWeight: FontWeight.w600),
        ),
      ),
    ],
  );

  List<Widget> profile() {
    final active = data['status'] == 'ACTIVE';
    final number = data['bank_account_number']?.toString() ?? '';
    return [
      panel([
        heading(data['full_name']),
        Text("${data['employee_code']} · ${describe(data['status'])}"),
        info('Phone', data['phone']),
        info('Email', data['email']),
        info('Branch', data['branch_name']),
        info('Department', data['department_name']),
        info('Designation', data['designation_name']),
        info('Joined', data['joining_date']),
        info('Employment', data['employment_type']),
        info('Field staff', data['is_field_employee'] == true ? 'Yes' : 'No'),
        if (access.can('payroll.view') && data['base_salary'] != null)
          info('Base salary', "${widget.user.currency} ${data['base_salary']}"),
        if (access.can('employee.view_bank') && number.isNotEmpty)
          info(
            'Bank account',
            "${data['bank_name']} •••• ${number.length > 4 ? number.substring(number.length - 4) : ''}",
          ),
        if (access.edit(section))
          FilledButton.icon(
            onPressed: () => edit(data),
            icon: const Icon(Icons.edit_outlined),
            label: const Text('Edit employee'),
          ),
        if (access.can('role.assign') &&
            access.can('business.update') &&
            data['user'] != null &&
            data['branch'] != null &&
            active &&
            data['is_branch_manager'] != true)
          OutlinedButton(
            onPressed: assignManager,
            child: const Text('Assign as branch manager'),
          ),
        if (access.can('employee.transfer'))
          OutlinedButton(
            onPressed: () => edit(data, true),
            child: const Text('Transfer employee'),
          ),
        if (access.can('employee.deactivate'))
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            children: [
              TextButton(
                onPressed: () => status(active ? 'deactivate' : 'activate'),
                child: Text(active ? 'Deactivate' : 'Activate'),
              ),
              if (data['status'] != 'TERMINATED')
                TextButton(
                  onPressed: () => status('terminate'),
                  child: const Text(
                    'Terminate',
                    style: TextStyle(color: Color(0xff932b22)),
                  ),
                ),
            ],
          ),
      ]),
      panel([
        heading('Employment history'),
        if (history.isEmpty) const Text('No history yet.'),
        for (final h in history)
          info(describe(h['effective_date']), describe(h['change_type'])),
      ]),
    ];
  }

  Widget filter(String key, String label, Map<String, String> options) {
    final current = filters[key];
    return DropdownButtonFormField<String>(
      key: ValueKey('$key-$current'),
      initialValue: options.containsKey(current) ? current : '',
      isExpanded: true,
      decoration: InputDecoration(labelText: label),
      items: [
        const DropdownMenuItem(value: '', child: Text('All')),
        for (final e in options.entries)
          DropdownMenuItem(
            value: e.key,
            child: Text(e.value, overflow: TextOverflow.ellipsis),
          ),
      ],
      onChanged: (value) {
        filters[key] = value ?? '';
        page = 1;
        load();
      },
    );
  }

  List<Widget> directory() {
    final rows = (data['results'] as List).cast<Json>();
    final count = data['count'] ?? rows.length;
    return [
      if (staff) ...[
        TextField(
          controller: search,
          textInputAction: TextInputAction.search,
          decoration: InputDecoration(
            hintText: 'Name, code, phone or email',
            prefixIcon: const Icon(Icons.search),
            suffixIcon: IconButton(
              tooltip: 'Search',
              icon: const Icon(Icons.arrow_forward),
              onPressed: () {
                filters['search'] = search.text;
                page = 1;
                load();
              },
            ),
          ),
          onSubmitted: (v) {
            filters['search'] = v;
            page = 1;
            load();
          },
        ),
        ExpansionTile(
          title: Text(
            filters.values.any((v) => v.isNotEmpty)
                ? 'Filters applied'
                : 'Filters',
          ),
          children: [
            filter('status', 'Status', {
              for (final status in [
                'ACTIVE',
                'INACTIVE',
                'ON_NOTICE',
                'TERMINATED',
                'ABSCONDING',
                'INACTIVE_3_DAYS',
              ])
                status: describe(status),
            }),
            if (!widget.user.legacyServer)
              for (final e in {
                'branch': 'branches',
                'department': 'departments',
                'designation': 'designations',
              }.entries)
                Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: filter(e.key, e.value, {
                    for (final v in meta[e.value] ?? [])
                      v['id'] as String: v['name'] as String,
                  }),
                ),
            TextButton(
              onPressed: () => reset(section),
              child: const Text('Clear filters'),
            ),
          ],
        ),
      ],
      Padding(
        padding: const EdgeInsets.symmetric(vertical: 12),
        child: Text(
          '$count records',
          style: const TextStyle(fontWeight: FontWeight.w600),
        ),
      ),
      if (rows.isEmpty) const Text('No matching records.'),
      for (final r in rows)
        if (staff)
          Card(
            elevation: 0,
            child: ListTile(
              leading: const CircleAvatar(child: Icon(Icons.person_outline)),
              title: Text(
                r['full_name'],
                style: const TextStyle(fontWeight: FontWeight.w600),
              ),
              subtitle: Text(
                [
                  r['employee_code'],
                  r['branch_name'],
                  r['designation_name'],
                  describe(r['status']),
                ].where((v) => v != null && v != '').join(' · '),
              ),
              trailing: const Icon(Icons.chevron_right),
              onTap: () {
                profileId = r['id'];
                load();
              },
            ),
          )
        else
          panel([
            Row(
              children: [
                Expanded(child: heading(r['name'])),
                if (access.edit(section))
                  IconButton(
                    tooltip: 'Edit',
                    onPressed: () => edit(r),
                    icon: const Icon(Icons.edit_outlined),
                  ),
              ],
            ),
            if (r['code'] != null) info('Code', r['code']),
            info('Status', r['is_active'] == true ? 'Active' : 'Inactive'),
            if (section == Section.holidays) ...[
              info('Date', r['date']),
              info('Type', r['type']),
            ],
            if (section == Section.branches) ...[
              info('City', r['city']),
              info('Manager', r['manager_name']),
              info('Employees', r['employee_count']),
              info(
                'Geofence',
                r['latitude'] == null || r['longitude'] == null
                    ? 'Not configured'
                    : "${r['geofence_radius']} m",
              ),
            ],
            if (r['description'] != null && r['description'] != '')
              Text(r['description']),
            if (r['level'] != null) info('Level', r['level']),
            if (r['head_name'] != null) info('Head', r['head_name']),
          ]),
      if (page > 1 || data['next'] != null)
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            IconButton(
              tooltip: 'Previous page',
              onPressed: page > 1
                  ? () {
                      page--;
                      load();
                    }
                  : null,
              icon: const Icon(Icons.chevron_left),
            ),
            Text('Page $page'),
            IconButton(
              tooltip: 'Next page',
              onPressed: data['next'] != null
                  ? () {
                      page++;
                      load();
                    }
                  : null,
              icon: const Icon(Icons.chevron_right),
            ),
          ],
        ),
    ];
  }

  void back() {
    profileId = null;
    load();
  }

  @override
  Widget build(BuildContext context) {
    final detail = profileId != null;
    return PopScope(
      canPop: !detail,
      onPopInvokedWithResult: (popped, _) {
        if (!popped && detail && !busy) back();
      },
      child: Scaffold(
        appBar: AppBar(
          automaticallyImplyLeading: false,
          leading: detail ? BackButton(onPressed: busy ? null : back) : null,
          title: Text(detail ? 'Employee profile' : 'People'),
          actions: [
            if (staff && !detail)
              PopupMenuButton<String>(
                enabled: !busy,
                tooltip: 'Spreadsheets',
                onSelected: spreadsheet,
                itemBuilder: (_) => [
                  const PopupMenuItem(
                    value: 'export',
                    child: Text('Export filtered employees'),
                  ),
                  if (access.create(section)) ...[
                    const PopupMenuItem(
                      value: 'template',
                      child: Text('Download template'),
                    ),
                    const PopupMenuItem(
                      value: 'import',
                      child: Text('Import spreadsheet'),
                    ),
                  ],
                ],
              ),
            if (!detail && access.create(section))
              IconButton(
                tooltip: 'Add record',
                onPressed: busy ? null : () => edit(),
                icon: const Icon(Icons.add_circle_outline),
              ),
            IconButton(
              tooltip: 'Refresh people',
              onPressed: busy ? null : () => load(metadata: true),
              icon: const Icon(Icons.refresh),
            ),
          ],
        ),
        body: SafeArea(
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 680),
              child: RefreshIndicator(
                onRefresh: () => load(metadata: true),
                child: ListView(
                  key: ValueKey('${section.name}-$profileId-$page'),
                  physics: const AlwaysScrollableScrollPhysics(),
                  padding: const EdgeInsets.all(16),
                  children: [
                    if (!detail)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 16),
                        child: DropdownButtonFormField<Section>(
                          initialValue: section,
                          decoration: const InputDecoration(
                            labelText: 'Directory',
                          ),
                          isExpanded: true,
                          items: [
                            for (final s in access.sections)
                              DropdownMenuItem(value: s, child: Text(s.title)),
                          ],
                          onChanged: busy ? null : (v) => reset(v!),
                        ),
                      ),
                    if (busy)
                      const LinearProgressIndicator()
                    else if (error != null) ...[
                      Text(error!),
                      OutlinedButton(
                        onPressed: () => load(metadata: true),
                        child: const Text('Try again'),
                      ),
                    ] else if (detail)
                      ...profile()
                    else if (section == Section.company)
                      panel([
                        heading(data['name']),
                        info('Phone', data['phone']),
                        info('Email', data['email']),
                        info('Address', data['address']),
                        info('City', data['city']),
                        info('Currency', data['currency']),
                        info('Time zone', data['timezone']),
                        info(
                          'Working days',
                          (data['working_days'] ?? []).join(', '),
                        ),
                        if (access.edit(section))
                          FilledButton(
                            onPressed: () => edit(data),
                            child: const Text('Edit company'),
                          ),
                      ])
                    else
                      ...directory(),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
