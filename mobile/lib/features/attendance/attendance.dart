import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import 'package:timezone/timezone.dart' as tz;

import '../auth/session.dart';
import 'punch.dart';
import 'shift_clock.dart';

class Attendance extends StatefulWidget {
  const Attendance({
    super.key,
    required this.api,
    required this.user,
    required this.expired,
    required this.changed,
  });
  final AuthRepository api;
  final Session user;
  final VoidCallback expired, changed;
  static bool allowed(Session user) =>
      user.current != null &&
      !user.platform &&
      user.permissions.any({'attendance.view', 'attendance.mark_own'}.contains);
  @override
  State<Attendance> createState() => _AttendanceState();
}

class _AttendanceState extends State<Attendance> with WidgetsBindingObserver {
  bool get canView => widget.user.permissions.contains('attendance.view');
  bool get teamAllowed =>
      !widget.user.legacyServer &&
      canView &&
      !['EMPLOYEE', 'FIELD_EMPLOYEE'].contains(widget.user.roles.firstOrNull);
  late bool team =
      teamAllowed && !widget.user.permissions.contains('attendance.mark_own');
  bool loading = false, field = false, dialog = false;
  String? branch, date, error;
  String search = '';
  int page = 1;
  Json? data;
  Future<String>? gps;
  bool canPunch(Json d) =>
      d['linked'] == true &&
      d['can_punch'] == true &&
      widget.user.permissions.contains('attendance.mark_own') &&
      d['attendance']?['version'] != null &&
      d['attendance']?['locked'] != true &&
      d['attendance']?['current']?['out'] == null;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    load();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && !dialog && !loading) load();
  }

  Future<void> load() async {
    if (loading) return;
    setState(() {
      loading = true;
      error = null;
    });
    try {
      if (team) {
        final params = {
          'page': '$page',
          'branch': ?branch,
          'date': ?date,
          if (field) 'field': 'true',
          if (search.isNotEmpty) 'search': search,
        };
        data = await widget.api.request(
          'attendance/register/?${Uri(queryParameters: params).query}',
        );
      } else {
        final own = await widget.api.request('reports/me/');
        if (canView && own['linked'] == true) {
          final history = await widget.api.request(
            'attendance/?own=true&page=$page',
          );
          own['history'] = history;
        }
        data = own;
        gps = canPunch(own) ? gpsStatus() : null;
      }
    } on SessionExpired {
      if (mounted) widget.expired();
    } catch (_) {
      data = null;
      error = 'Attendance unavailable. Check your connection and access.';
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> confirm(Punch punch) async {
    if (dialog || loading) return;
    dialog = true;
    final result = await showDialog<Object>(
      context: context,
      barrierDismissible: false,
      builder: (_) => PunchDialog(punch: punch, api: widget.api),
    );
    dialog = false;
    if (!mounted) return;
    if (result == null) {
      if (punch.employee == null) {
        final updated = gpsStatus();
        setState(() {
          gps = updated;
        });
      }
      return;
    }
    if (result is SessionExpired) {
      widget.expired();
      return;
    }
    ScaffoldMessenger.of(context)
        .showSnackBar(SnackBar(content: Text(result.toString())));
    page = 1;
    widget.changed();
    await load();
  }

  String time(String? stamp) {
    if (stamp == null) return '—';
    final instant = DateTime.parse(stamp);
    final zone = tz.timeZoneDatabase.locations[data?['timezone']];
    if (zone == null) return '${DateFormat.Hm().format(instant.toUtc())} UTC';
    return DateFormat.Hm().format(tz.TZDateTime.from(instant, zone));
  }

  Widget block(List<Widget> children) => Card(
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
  Widget punchButton(Punch punch) => FilledButton.icon(
    style: punch.employee == null
        ? FilledButton.styleFrom(
            minimumSize: const Size.fromHeight(52),
            foregroundColor: const Color(0xff163b2c),
            backgroundColor: const Color(0xffebc276),
            textStyle: Theme.of(context).textTheme.labelLarge!
                .copyWith(fontSize: 17, fontWeight: FontWeight.bold),
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(15),
            ),
          )
        : null,
    onPressed: () => confirm(punch),
    icon: Icon(punch.out ? Icons.logout : Icons.login),
    label: Text(punch.label),
  );
  Widget pages(Json source) => Row(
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
        onPressed: source['next'] != null
            ? () {
                page++;
                load();
              }
            : null,
        icon: const Icon(Icons.chevron_right),
      ),
    ],
  );

  List<Widget> mine(Json d) {
    if (d['linked'] != true) {
      return [
        const Text(
          'No linked employee profile. Contact your company administrator.',
        ),
      ];
    }
    final a = d['attendance'] as Json?;
    final current = a?['current'];
    final working = current?['in'] != null && current?['out'] == null;
    final done = current?['out'] != null;
    final history = d['history'];
    final rows = history?['results'] ?? a?['recent'] ?? [];
    final started = DateTime.tryParse(current?['in'] ?? '');
    final overnight = current?['date'] != null && current['date'] != d['today'];
    return [
      Container(
        padding: const EdgeInsets.all(20),
        decoration: BoxDecoration(
          color: const Color(0xff163b2c),
          borderRadius: BorderRadius.circular(22),
          image: const DecorationImage(
            image: AssetImage('assets/ash-branch.webp'),
            fit: BoxFit.cover,
            opacity: 0.10,
          ),
        ),
        child: DefaultTextStyle.merge(
          style: const TextStyle(color: Colors.white, fontSize: 14),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 12,
            children: [
              Row(
                children: [
                  Icon(
                    done
                        ? Icons.check_circle_outline
                        : working
                        ? Icons.timelapse
                        : Icons.schedule,
                    color: const Color(0xffebc276),
                    size: 20,
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      done
                          ? 'Shift completed'
                          : working
                          ? 'Checked in'
                          : 'Not checked in',
                      style: const TextStyle(
                        fontWeight: FontWeight.w600,
                        color: Color(0xffebc276),
                      ),
                    ),
                  ),
                ],
              ),
              ShiftClock(
                zoneName: d['timezone'],
                started: working ? started : null,
              ),
              if ((d['branch'] ?? '') != '') Text(d['branch']),
              if (current != null) ...[
                const Divider(height: 1, color: Colors.white24),
                if (overnight) Text("Shift date · ${current['date']}"),
                Row(
                  children: [
                    for (final entry in {
                      'Check-in': current['in'],
                      'Check-out': current['out'],
                    }.entries)
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              entry.key,
                              style: const TextStyle(color: Color(0xffd8e7d9)),
                            ),
                            Text(
                              time(entry.value),
                              style: const TextStyle(
                                fontSize: 19,
                                fontWeight: FontWeight.bold,
                              ),
                            ),
                          ],
                        ),
                      ),
                  ],
                ),
              ],
              if (done && current['hours'] != null)
                Text("${current['hours']} hours worked"),
              if (d['can_punch'] == true && a?['version'] == null)
                const Text(
                  'Check-in and check-out need a server update. Your attendance history is available below.',
                )
              else if (a?['locked'] == true)
                const Text('This record is locked.')
              else if (canPunch(d))
                punchButton(
                  Punch(
                    day: d['today'],
                    version: a!['version'],
                    out: working,
                    radius: d['geofence_radius'],
                  ),
                ),
            ],
          ),
        ),
      ),
      if (canPunch(d))
        Padding(
          padding: const EdgeInsets.fromLTRB(6, 14, 6, 0),
          child: Row(
            children: [
              const Icon(Icons.location_on_outlined, size: 21),
              const SizedBox(width: 8),
              Expanded(
                child: FutureBuilder<String>(
                  future: gps,
                  builder: (context, snapshot) {
                    final radius = d['geofence_radius'];
                    final rule = radius == null
                        ? 'GPS optional'
                        : 'GPS required ($radius m radius)';
                    return Text(
                      '$rule · ${snapshot.data ?? "Checking status…"}',
                      style: Theme.of(context).textTheme.bodyMedium,
                    );
                  },
                ),
              ),
            ],
          ),
        ),
      const SizedBox(height: 22),
      Text('My history', style: Theme.of(context).textTheme.titleLarge),
      const SizedBox(height: 12),
      if (rows.isEmpty) const Text('No attendance recorded yet.'),
      for (final row in rows)
        block([
          Text(
            "${row['date']} · ${row['status']}",
            style: const TextStyle(fontWeight: FontWeight.bold),
          ),
          Text(
            "In  ${time(row['check_in'] ?? row['in'])}     Out  ${time(row['check_out'] ?? row['out'])}",
          ),
          if ((row['check_out'] ?? row['out']) != null &&
              (row['working_hours'] ?? row['hours']) != null)
            Text("${row['working_hours'] ?? row['hours']} hours worked"),
          if ((row['punches'] as List? ?? []).any(
            (item) => item['is_valid'] == false,
          ))
            const Text('Location flagged for review.'),
        ]),
      if (history != null && (page > 1 || history['next'] != null))
        pages(history),
    ];
  }

  void reset() {
    page = 1;
    load();
  }

  List<Widget> register(Json d) {
    final rows = d['results'] as List;
    return [
      block([
        TextField(
          key: ValueKey(search),
          controller: null,
          decoration: InputDecoration(
            prefixIcon: const Icon(Icons.search),
            hintText: search.isEmpty ? 'Name or employee code' : search,
            suffixIcon: search.isEmpty
                ? null
                : IconButton(
                    tooltip: 'Clear search',
                    onPressed: () {
                      search = '';
                      reset();
                    },
                    icon: const Icon(Icons.clear),
                  ),
          ),
          textInputAction: TextInputAction.search,
          onSubmitted: (value) {
            search = value.trim();
            reset();
          },
        ),
        DropdownButtonFormField<String>(
          initialValue: branch ?? '',
          isExpanded: true,
          items: [
            const DropdownMenuItem(value: '', child: Text('All branches')),
            for (final b in d['branches'])
              DropdownMenuItem<String>(value: b['id'], child: Text(b['name'])),
          ],
          onChanged: (v) {
            branch = v == '' ? null : v;
            reset();
          },
        ),
        Row(
          children: [
            Expanded(
              child: TextButton.icon(
                icon: const Icon(Icons.calendar_today_outlined),
                label: Text(d['date']),
                onPressed: () async {
                  final today = DateTime.parse(d['today']);
                  final picked = await showDatePicker(
                    context: context,
                    initialDate: DateTime.parse(d['date']),
                    firstDate: DateTime(2000),
                    lastDate: today,
                  );
                  if (mounted && picked != null) {
                    date = DateFormat('yyyy-MM-dd').format(picked);
                    reset();
                  }
                },
              ),
            ),
            TextButton(
              onPressed: () {
                date = null;
                reset();
              },
              child: const Text('Today'),
            ),
          ],
        ),
        SwitchListTile(
          contentPadding: EdgeInsets.zero,
          title: const Text('Field staff only'),
          value: field,
          onChanged: (v) {
            field = v;
            reset();
          },
        ),
        Text("${d['count']} staff · ${d['timezone']}"),
      ]),
      if (rows.isEmpty) const Text('No staff match these filters.'),
      for (final r in rows)
        block([
          Text(r['name'], style: Theme.of(context).textTheme.titleMedium),
          Text(
            [
              r['code'],
              r['branch'],
              if (r['field'] == true) 'Field',
            ].where((v) => v != null && v != '').join(' · '),
          ),
          Text("${r['date']} · ${r['status']}"),
          Text("In  ${time(r['in'])}     Out  ${time(r['out'])}"),
          if (widget.user.permissions.contains('attendance.mark') &&
              r['can_mark'] == true)
            punchButton(
              Punch(
                day: d['today'],
                version: r['version'],
                employee: r['id'],
                name: r['name'],
                out: r['in'] != null,
              ),
            ),
        ]),
      if (page > 1 || d['next'] != null) pages(d),
    ];
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      title: const Text('Attendance'),
      actions: [
        IconButton(
          tooltip: 'Refresh attendance',
          onPressed: loading ? null : load,
          icon: const Icon(Icons.refresh),
        ),
      ],
    ),
    body: SafeArea(
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 680),
          child: RefreshIndicator(
            onRefresh: load,
            child: ListView(
              physics: const AlwaysScrollableScrollPhysics(),
              padding: const EdgeInsets.all(16),
              children: [
                if (teamAllowed)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 14),
                    child: SegmentedButton<bool>(
                      segments: const [
                        ButtonSegment(value: false, label: Text('My records')),
                        ButtonSegment(value: true, label: Text('Team')),
                      ],
                      selected: {team},
                      onSelectionChanged: loading
                          ? null
                          : (v) {
                              team = v.single;
                              reset();
                            },
                    ),
                  ),
                if (loading)
                  const LinearProgressIndicator()
                else if (error != null) ...[
                  Text(error!),
                  OutlinedButton(
                    onPressed: () {
                      date = null;
                      branch = null;
                      search = '';
                      field = false;
                      reset();
                    },
                    child: const Text('Reset and retry'),
                  ),
                ] else if (data != null)
                  ...(team ? register(data!) : mine(data!)),
              ],
            ),
          ),
        ),
      ),
    ),
  );
}
