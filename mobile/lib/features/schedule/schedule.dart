import 'package:flutter/material.dart';

import '../auth/session.dart';
import '../people/access.dart' show problem, describe;
part 'forms.dart';

enum ScheduleArea {
  shifts('Shifts', Icons.schedule),
  leave('Leave', Icons.event_available);

  const ScheduleArea(this.label, this.icon);
  final String label;
  final IconData icon;
  static List<ScheduleArea> available(Session user) =>
      user.platform || user.current == null
      ? []
      : [
          if (user.permissions.contains('shift.view')) shifts,
          if (user.permissions.contains('leave.view') ||
              user.permissions.contains('leave.apply'))
            leave,
        ];
}

class SchedulePage extends StatefulWidget {
  const SchedulePage({
    super.key,
    required this.area,
    required this.user,
    required this.api,
    required this.onExit,
    required this.expired,
    required this.changed,
  });
  final ScheduleArea area;
  final Session user;
  final AuthRepository api;
  final VoidCallback onExit, expired, changed;
  @override
  State<SchedulePage> createState() => _SchedulePageState();
}

List<Json> _rows(Json data) => (data['results'] as List? ?? []).cast<Json>();
String _date(DateTime day) => day.toIso8601String().split('T').first;
String _time(dynamic value) => value.toString().substring(0, 5);
String _hours(Json row) =>
    "${_time(row['start_time'] ?? row['start'])} – ${_time(row['end_time'] ?? row['end'])}${(row['is_overnight'] ?? row['overnight']) == true ? ' (+1 day)' : ''}";

class _SchedulePageState extends State<SchedulePage> {
  bool can(String grant) => widget.user.supports(grant);
  bool get leave => widget.area == ScheduleArea.leave;
  Json? shift;
  bool picking = false, busy = true;
  String status = '', query = '';
  int page = 1;
  Json data = {}, me = {};
  String? error;
  String get base => "shifts/${shift?['id']}/";
  String get today => me['today'] ?? _date(DateTime.now());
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
      final search = Uri.encodeQueryComponent(query);
      final result = await Future.wait([
        if (shift == null) widget.api.request('reports/me/'),
        if (picking)
          widget.api.request(
            'employees/?status=ACTIVE&page=$page&search=$search',
          )
        else if (shift != null)
          widget.api.request('${base}roster/')
        else if (!leave)
          widget.api.request('shifts/?page=$page&search=$search')
        else if (can('leave.view'))
          widget.api.request(
            'leaves/?page=$page${status.isEmpty ? '' : '&status=$status'}',
          ),
      ]);
      if (!mounted) return;
      if (shift == null) me = result.first;
      data = leave && !can('leave.view') ? {} : result.last;
    } on SessionExpired {
      if (mounted) widget.expired();
    } catch (e) {
      error = problem(e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  void navigate(Json? target, {bool choose = false}) {
    shift = target;
    picking = choose;
    page = 1;
    query = '';
    load();
  }

  void back() {
    if (shift == null) {
      widget.onExit();
      return;
    }
    if (!busy) navigate(picking ? shift : null);
  }

  Future<void> edit(
    String action,
    String path,
    Json values, {
    String? warning,
    bool patch = false,
    bool delete = false,
  }) async {
    final saved = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (_) => _ScheduleForm(
        action: action,
        values: values,
        warning: warning,
        api: widget.api,
        path: path,
        patch: patch,
        delete: delete,
      ),
    );
    if (!mounted) return;
    if (saved == null) return;
    if (!saved) {
      widget.expired();
      return;
    }
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text('$action • Saved')));
    widget.changed();
    if (picking) {
      navigate(shift);
      return;
    }
    if (delete || action == 'Apply for leave' || action == 'New shift') {
      page = 1;
      query = '';
      status = '';
    }
    await load();
  }

  Widget shiftCard(Json row) {
    final path = "shifts/${row['id']}/";
    final count = row['assigned_count'] ?? 0;
    return Card(
      child: Column(
        children: [
          ListTile(
            title: Text("${row['name']} · ${row['code']}"),
            subtitle: Text(
              "${_hours(row)}\n${describe(row['type'])} · $count assigned${row['is_active'] == false ? ' · Inactive' : ''}",
            ),
          ),
          Wrap(
            children: [
              TextButton(
                onPressed: () => navigate(row),
                child: const Text('Roster'),
              ),
              if (can('shift.create')) ...[
                TextButton(
                  onPressed: () =>
                      edit('Edit shift', path, {...row}, patch: true),
                  child: const Text('Edit'),
                ),
                if (count == 0)
                  TextButton(
                    onPressed: () => edit(
                      'Delete shift',
                      path,
                      {},
                      delete: true,
                      warning:
                          "Permanently delete ${row['name']} and any assignments added since you loaded this list?",
                    ),
                    child: const Text('Delete'),
                  ),
              ],
            ],
          ),
        ],
      ),
    );
  }

  Widget employeeCard(Json row) {
    final name =
        "${row['full_name'] ?? row['employee_name']} · ${row['employee_code']}";
    return Card(
      child: ListTile(
        title: Text(name),
        subtitle: Text(
          picking
              ? describe(row['branch_name'])
              : "${row['branch']} · ${row['department']}\n${row['effective_from']} – ${row['effective_to'] ?? 'Ongoing'}",
        ),
        trailing: picking
            ? IconButton(
                tooltip: 'Assign',
                icon: const Icon(Icons.person_add_alt),
                onPressed: () => edit(
                  'Assign employee',
                  '${base}assign-employee/',
                  {'employee_id': row['id'], 'effective_from': today},
                  warning:
                      "Assign $name to ${shift!['name']}? This replaces any shift starting on the same date and notifies the employee.",
                ),
              )
            : can('shift.assign')
            ? IconButton(
                tooltip: 'Remove',
                icon: const Icon(Icons.person_remove_outlined),
                onPressed: () => edit(
                  'Remove employee',
                  '${base}remove-employee/',
                  {'employee_id': row['employee_id']},
                  warning:
                      "Remove $name from ${shift!['name']} for all dates, including past assignments?",
                ),
              )
            : null,
      ),
    );
  }

  Widget requestCard(Json row) {
    final summary =
        "${row['employee_name']} · ${row['employee_code']}\n${row['leave_type_name']} · ${row['days']} days\n${row['start_date']} – ${row['end_date']}";
    return Card(
      child: ExpansionTile(
        title: Text(summary),
        subtitle: Text(describe(row['status'])),
        expandedAlignment: Alignment.centerLeft,
        childrenPadding: const EdgeInsets.all(14),
        children: [
          Text(describe(row['reason'])),
          if ((row['emergency_contact'] ?? '') != '')
            Text("Emergency contact · ${row['emergency_contact']}"),
          for (final review in row['approvals'] ?? [])
            Text("${review['approver_name']} · ${review['comments']}"),
          if (row['status'] == 'PENDING')
            Wrap(
              children: [
                for (final action in ['Approve', 'Reject'])
                  if (can('leave.${action.toLowerCase()}'))
                    TextButton(
                      onPressed: () => edit(
                        action,
                        "leaves/${row['id']}/${action.toLowerCase()}/",
                        {},
                        warning:
                            '$summary\n${action == 'Approve' ? 'Approval updates leave balance and attendance.' : 'The employee will be notified.'}',
                      ),
                      child: Text(action),
                    ),
              ],
            ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final mine = me['shift'] as Json?;
    final rows = _rows(data);
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) back();
      },
      child: Scaffold(
        appBar: AppBar(
          leading: BackButton(onPressed: back),
          title: Text(
            picking
                ? 'Choose employee'
                : shift != null
                ? "${shift!['name']} roster"
                : widget.area.label,
          ),
          actions: [
            IconButton(
              onPressed: busy ? null : load,
              tooltip: 'Refresh',
              icon: const Icon(Icons.refresh),
            ),
          ],
        ),
        body: busy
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
                    if (leave) ...[
                      if ((me['leave'] ?? []).isNotEmpty) ...[
                        const Text('My available days'),
                        Wrap(
                          spacing: 6,
                          children: [
                            for (final item in me['leave'])
                              Chip(
                                label: Text(
                                  "${item['name']} · ${item['available']}",
                                ),
                              ),
                          ],
                        ),
                      ],
                      if (can('leave.apply'))
                        if (me['linked'] == true)
                          FilledButton(
                            onPressed: () =>
                                edit('Apply for leave', 'leaves/apply/', {
                                  'start_date': today,
                                  'end_date': today,
                                  'is_half_day': false,
                                }),
                            child: const Text('Apply for leave'),
                          )
                        else
                          const Text(
                            'Ask HR to link your employee profile to apply for leave.',
                          ),
                      if (can('leave.view'))
                        DropdownButton<String>(
                          value: status,
                          isExpanded: true,
                          items: [
                            for (final s in [
                              '',
                              'PENDING',
                              'APPROVED',
                              'REJECTED',
                              'CANCELLED',
                            ])
                              DropdownMenuItem(
                                value: s,
                                child: Text(
                                  s.isEmpty ? 'All requests' : describe(s),
                                ),
                              ),
                          ],
                          onChanged: (s) {
                            status = s!;
                            page = 1;
                            load();
                          },
                        ),
                    ] else ...[
                      if (shift == null) ...[
                        if (mine != null)
                          ListTile(
                            leading: const Icon(Icons.today),
                            title: Text("Today · ${mine['name']}"),
                            subtitle: Text(_hours(mine)),
                          ),
                        if (can('shift.create'))
                          FilledButton(
                            onPressed: () => edit('New shift', 'shifts/', {}),
                            child: const Text('New shift'),
                          ),
                      ] else if (!picking &&
                          can('shift.assign') &&
                          can('employee.view') &&
                          shift!['is_active'] != false)
                        FilledButton(
                          onPressed: () => navigate(shift, choose: true),
                          child: const Text('Assign employee'),
                        ),
                      if (picking || shift == null)
                        Padding(
                          padding: const EdgeInsets.symmetric(vertical: 12),
                          child: TextFormField(
                            initialValue: query,
                            textInputAction: TextInputAction.search,
                            decoration: InputDecoration(
                              prefixIcon: const Icon(Icons.search),
                              labelText: picking
                                  ? 'Search employees'
                                  : 'Search shifts',
                            ),
                            onFieldSubmitted: (s) {
                              query = s.trim();
                              page = 1;
                              load();
                            },
                          ),
                        ),
                    ],
                    if (rows.isEmpty && (!leave || can('leave.view')))
                      const Padding(
                        padding: EdgeInsets.all(20),
                        child: Text(
                          'No matching records',
                          textAlign: TextAlign.center,
                        ),
                      ),
                    for (final row in rows)
                      if (leave)
                        requestCard(row)
                      else if (shift != null)
                        employeeCard(row)
                      else
                        shiftCard(row),
                    if (page > 1 || data['next'] != null)
                      Row(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          IconButton(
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
                ),
              ),
      ),
    );
  }
}
