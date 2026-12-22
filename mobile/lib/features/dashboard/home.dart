import '../schedule/schedule.dart';
import '../finance/finance.dart';
import '../admin/admin.dart';
import '../people/people.dart';
import '../attendance/attendance.dart';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import '../auth/session.dart';
import 'repository.dart';
import 'summary.dart';
import 'shortcuts.dart';

class Dashboard extends StatefulWidget {
  const Dashboard({
    super.key,
    required this.session,
    required this.auth,
    required this.account,
    required this.onExpired,
  });
  final Session session;
  final AuthRepository auth;
  final Widget account;
  final VoidCallback onExpired;
  @override
  State<Dashboard> createState() => _DashboardState();
}

class _DashboardState extends State<Dashboard> with WidgetsBindingObserver {
  late final repo = DashboardRepository(widget.auth, widget.session);
  int tab = 0, page = 0;
  ScheduleArea? area;
  bool finance = false, admin = false;
  Json? data;
  String? error, inboxError;
  bool loading = false, fetching = false, more = false, expired = false;
  final notices = <Notice>[];
  final sinceRefresh = Stopwatch();

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    refresh();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed &&
        (error != null ||
            inboxError != null ||
            sinceRefresh.elapsed >= const Duration(seconds: 30))) {
      refresh();
    }
  }

  String failure(Object e) {
    if (e is SessionExpired && !expired) {
      expired = true;
      widget.onExpired();
    }
    if (e is DioException && e.response?.statusCode == 403) {
      return 'You don’t have access to this information.';
    }
    return 'Could not load the latest information. Check your connection.';
  }

  Future<void> refresh() async {
    sinceRefresh
      ..reset()
      ..start();
    await Future.wait([loadHome(), loadInbox()]);
  }

  Future<void> loadHome() async {
    if (loading) return;
    setState(() {
      loading = true;
      error = null;
    });
    try {
      data = await repo.summary();
    } catch (e) {
      if (mounted) {
        data = null;
        error = failure(e);
      }
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> loadInbox({bool append = false}) async {
    if (fetching) return;
    setState(() {
      fetching = true;
      inboxError = null;
    });
    try {
      final next = append ? page + 1 : 1;
      final result = await repo.inbox(next);
      if (!mounted) return;
      if (!append) notices.clear();
      final ids = notices.map((n) => n.id).toSet();
      notices.addAll(result.items.where((n) => ids.add(n.id)));
      page = next;
      more = result.more;
    } catch (e) {
      if (mounted) inboxError = failure(e);
    } finally {
      if (mounted) setState(() => fetching = false);
    }
  }

  Future<void> mark(Notice? notice) async {
    if (fetching || notice?.read == true) return;
    setState(() => fetching = true);
    try {
      await repo.read(notice?.id);
      for (final n in notices) {
        if (notice == null || n.id == notice.id) n.read = true;
      }
    } catch (e) {
      if (mounted) {
        if (e is SessionExpired) {
          failure(e);
        } else {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(
              content: Text('Could not update notifications. Try again.'),
            ),
          );
        }
      }
    } finally {
      if (mounted) setState(() => fetching = false);
    }
  }

  Widget retry(String text, VoidCallback action) => Column(
    children: [
      Text(text),
      OutlinedButton(onPressed: action, child: const Text('Try again')),
    ],
  );
  @override
  Widget build(BuildContext context) {
    final unread = notices.where((n) => !n.read).length;
    final user = widget.session;
    final showAttendance = Attendance.allowed(user);
    final showPeople = PeopleAccess(user).sections.isNotEmpty;
    final peopleTab = showAttendance ? 2 : 1;
    final inboxTab = peopleTab + (showPeople ? 1 : 0);
    final inbox = tab == inboxTab;
    final compact = MediaQuery.sizeOf(context).width < 720;
    final icons = [
      const Icon(Icons.home_outlined),
      if (showAttendance) const Icon(Icons.calendar_month_outlined),
      if (showPeople) const Icon(Icons.people_outline),
      Badge(
        isLabelVisible: unread > 0,
        label: Text('$unread${more ? "+" : ""}'),
        child: const Icon(Icons.notifications_none),
      ),
      const Icon(Icons.person_outline),
    ];
    final names = [
      'Home',
      if (showAttendance) 'Attendance',
      if (showPeople) 'People',
      'Notifications',
      'Account',
    ];
    void select(int i) {
      setState(() {
        tab = i;
        area = null;
        finance = false;
        admin = false;
      });
      if (i == inboxTab && page == 0) loadInbox();
    }

    final actions = <ShortcutItem>[
      for (final entry in ScheduleArea.available(user))
        (
          label: entry.label,
          icon: entry.icon,
          open: () => setState(() => area = entry),
        ),
      if (FinanceSection.available(user).isNotEmpty)
        (
          label: 'Finance',
          icon: Icons.account_balance_wallet_outlined,
          open: () => setState(() => finance = true),
        ),
      if (AdminSection.available(user).isNotEmpty)
        (
          label: user.platform
              ? 'Platform administration'
              : 'Reports & administration',
          icon: Icons.insights_outlined,
          open: () => setState(() => admin = true),
        ),
    ];
    final shortcuts = actions.isEmpty ? null : ShortcutsGrid(items: actions);
    final attendanceButton = showAttendance
        ? FilledButton.icon(
            style: FilledButton.styleFrom(
              minimumSize: const Size(0, 48),
              foregroundColor: const Color(0xff163b2c),
              backgroundColor: const Color(0xffebc276),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(14),
              ),
            ),
            onPressed: () => select(1),
            icon: const Icon(Icons.access_time),
            label: const Text('Open attendance', textAlign: TextAlign.center),
          )
        : null;
    final content = admin
        ? AdminPage(
            api: widget.auth,
            user: user,
            onExit: () => select(0),
            expired: widget.onExpired,
            changed: refresh,
          )
        : finance
        ? FinancePage(
            api: widget.auth,
            user: user,
            onExit: () => select(0),
            expired: widget.onExpired,
            changed: refresh,
          )
        : area != null
        ? SchedulePage(
            area: area!,
            api: widget.auth,
            user: user,
            onExit: () => select(0),
            expired: widget.onExpired,
            changed: refresh,
          )
        : showPeople && tab == peopleTab
        ? People(
            api: widget.auth,
            user: user,
            expired: widget.onExpired,
            changed: refresh,
          )
        : showAttendance && tab == 1
        ? Attendance(
            api: widget.auth,
            user: user,
            expired: widget.onExpired,
            changed: loadHome,
          )
        : tab == names.length - 1
        ? widget.account
        : Scaffold(
            appBar: AppBar(
              backgroundColor: Theme.of(context).scaffoldBackgroundColor,
              leading: Padding(
                padding: const EdgeInsets.all(10),
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(11),
                  child: Image.asset('assets/workpulse.png'),
                ),
              ),
              titleSpacing: 0,
              title: Text(
                inbox
                    ? 'Notifications'
                    : user.platform
                    ? 'Platform'
                    : user.current?.name ?? 'WorkPulse',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  fontWeight: FontWeight.w700,
                  fontSize: 18,
                ),
              ),
              actions: [
                if (!inbox && !user.platform && user.companies.length > 1)
                  IconButton(
                    tooltip: 'Switch company',
                    onPressed: () => select(names.length - 1),
                    icon: const Icon(Icons.swap_horiz),
                  ),
                IconButton(
                  tooltip: 'Refresh',
                  onPressed: inbox ? () => loadInbox() : refresh,
                  icon: const Icon(Icons.refresh),
                ),
              ],
            ),
            body: SafeArea(
              child: Center(
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 720),
                  child: RefreshIndicator(
                    onRefresh: inbox ? () => loadInbox() : refresh,
                    child: ListView(
                      key: PageStorageKey(tab),
                      physics: const AlwaysScrollableScrollPhysics(),
                      padding: const EdgeInsets.fromLTRB(18, 8, 18, 28),
                      children: inbox
                          ? [
                              if (unread > 0 || more)
                                Align(
                                  alignment: Alignment.centerRight,
                                  child: TextButton.icon(
                                    onPressed: fetching
                                        ? null
                                        : () => mark(null),
                                    icon: const Icon(Icons.done_all),
                                    label: const Text('Mark all as read'),
                                  ),
                                ),
                              if (inboxError != null)
                                retry(inboxError!, () => loadInbox()),
                              if (notices.isEmpty &&
                                  !fetching &&
                                  inboxError == null)
                                const Padding(
                                  padding: EdgeInsets.all(36),
                                  child: Text(
                                    'No notifications yet.',
                                    textAlign: TextAlign.center,
                                  ),
                                ),
                              for (final n in notices)
                                Card(
                                  elevation: 0,
                                  color: n.read
                                      ? Colors.white
                                      : const Color(0xffe5efdf),
                                  child: ListTile(
                                    contentPadding: const EdgeInsets.all(14),
                                    title: Text(
                                      n.title,
                                      style: TextStyle(
                                        fontWeight: n.read
                                            ? FontWeight.w500
                                            : FontWeight.bold,
                                      ),
                                    ),
                                    subtitle: Text(
                                      '${n.message}\n\n${DateFormat('d MMM y · h:mm a').format(n.created)}',
                                    ),
                                    trailing: n.read
                                        ? null
                                        : IconButton(
                                            tooltip: 'Mark as read',
                                            onPressed: fetching
                                                ? null
                                                : () => mark(n),
                                            icon: const Icon(
                                              Icons.mark_email_read_outlined,
                                            ),
                                          ),
                                    onTap: n.read || fetching
                                        ? null
                                        : () => mark(n),
                                  ),
                                ),
                              if (fetching)
                                const LinearProgressIndicator()
                              else if (more)
                                OutlinedButton(
                                  onPressed: () => loadInbox(append: true),
                                  child: const Text('Load more'),
                                ),
                            ]
                          : [
                              if (loading) const LinearProgressIndicator(),
                              if (error != null) retry(error!, loadHome),
                              if (user.legacyServer &&
                                  (user.platform ||
                                      user.permissions.any(
                                        const {
                                          'attendance.view',
                                          'subscription.view',
                                          'payroll.approve',
                                          'employee.create',
                                          'leave.approve',
                                          'advance.approve',
                                        }.contains,
                                      )))
                                const Padding(
                                  padding: EdgeInsets.only(bottom: 12),
                                  child: Text(
                                    'Some tools require a newer server version.',
                                  ),
                                ),
                              if (data != null &&
                                  !(user.legacyServer &&
                                      user.platform &&
                                      !user.billingAccess))
                                Summary(
                                  user: user,
                                  type: repo.type,
                                  data: data!,
                                  attendanceButton: attendanceButton,
                                  shortcuts: shortcuts,
                                )
                              else ...[
                                ?attendanceButton,
                                ?shortcuts,
                              ],
                            ],
                    ),
                  ),
                ),
              ),
            ),
          );
    return Scaffold(
      body: Row(
        children: [
          if (!compact)
            NavigationRail(
              scrollable: true,
              selectedIndex: tab,
              onDestinationSelected: select,
              labelType: NavigationRailLabelType.all,
              destinations: [
                for (int i = 0; i < names.length; i++)
                  NavigationRailDestination(
                    icon: icons[i],
                    label: Text(names[i]),
                  ),
              ],
            ),
          Expanded(child: content),
        ],
      ),
      bottomNavigationBar: compact
          ? NavigationBar(
              height: 70,
              backgroundColor: Colors.white,
              indicatorColor: const Color(0xffdcebdc),
              elevation: 0,
              labelTextStyle: WidgetStateProperty.resolveWith(
                (states) => TextStyle(
                  color: const Color(0xff163b2c),
                  fontSize: 11,
                  fontWeight: states.contains(WidgetState.selected)
                      ? FontWeight.bold
                      : FontWeight.w500,
                ),
              ),
              selectedIndex: tab,
              onDestinationSelected: select,
              destinations: [
                for (int i = 0; i < names.length; i++)
                  NavigationDestination(
                    icon: icons[i],
                    tooltip: names[i],
                    label: switch (names[i]) {
                      'Notifications' when names.length > 3 => 'Inbox',
                      'Attendance' => 'Time',
                      _ => names[i],
                    },
                  ),
              ],
            )
          : null,
    );
  }
}
