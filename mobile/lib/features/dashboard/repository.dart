import '../auth/session.dart';

enum HomeType { personal, team, platform, unassigned }

class DashboardRepository {
  DashboardRepository(this.api, this.user);
  final AuthRepository api;
  final Session user;
  HomeType get type {
    if (user.platform) return HomeType.platform;
    if (user.current == null) return HomeType.unassigned;
    if (['EMPLOYEE', 'FIELD_EMPLOYEE'].contains(user.roles.firstOrNull)) {
      return HomeType.personal;
    }
    if (user.permissions.any(
      {'report.view', 'attendance.view_reports'}.contains,
    )) {
      return HomeType.team;
    }
    return HomeType.personal;
  }

  Future<Json> summary() async {
    switch (type) {
      case HomeType.unassigned:
        return {};
      case HomeType.platform:
        if (user.legacyServer && !user.billingAccess) return {};
        return (await api.request(
              'subscriptions/platform-overview/',
            ))['metrics']
            as Json;
      case HomeType.personal:
        return api.request('reports/me/');
      case HomeType.team:
        final sections = await Future.wait([
          if (user.permissions.contains('report.view'))
            api.request('reports/overview/'),
          if (user.permissions.contains('attendance.view_reports'))
            api.request('reports/punches/?page_size=5'),
        ]);
        return {for (final section in sections) ...section};
    }
  }

  Future<NoticePage> inbox(int page) async {
    final data = await api.request('notifications/?page=$page');
    final items = (data['results'] as List)
        .cast<Json>()
        .where((n) => n['business'] == null || n['business'] == user.businessId)
        .map(Notice.new)
        .toList();
    return NoticePage(items, data['next'] != null);
  }

  Future<void> read(String? id) async {
    await api.request(
      id == null
          ? 'notifications/mark-all-read/'
          : 'notifications/${Uri.encodeComponent(id)}/read/',
      body: {},
    );
  }
}

class NoticePage {
  NoticePage(this.items, this.more);
  final List<Notice> items;
  final bool more;
}

class Notice {
  Notice(Json data)
    : id = data['id'] as String,
      title = data['title'] as String,
      message = data['message'] as String,
      read = data['is_read'] == true,
      created = DateTime.parse(data['created_at'] as String).toLocal();
  final String id, title, message;
  final DateTime created;
  bool read;
}
