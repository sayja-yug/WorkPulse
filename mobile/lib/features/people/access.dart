import 'package:dio/dio.dart';

import '../auth/session.dart';

enum Section {
  employees('Employees', 'employees/'),
  branches('Branches', 'branches/'),
  departments('Departments', 'branches/departments/'),
  designations('Designations', 'branches/designations/'),
  holidays('Holidays', 'attendance/holidays/'),
  company('Company settings', 'businesses/');

  const Section(this.title, this.path);
  final String title, path;
}

class PeopleAccess {
  PeopleAccess(this.user);
  final Session user;
  bool can(String permission) => user.supports(permission);
  List<Section> get sections => user.platform || user.current == null
      ? []
      : [
          if (can('employee.view')) Section.employees,
          if (can('business.view') || can('business.update')) ...[
            Section.branches,
            Section.departments,
            Section.designations,
            if (can('attendance.view')) Section.holidays,
            Section.company,
          ],
        ];
  bool create(Section section) => section == Section.holidays
      ? can('attendance.mark')
      : section == Section.employees
      ? can('employee.create')
      : section != Section.company &&
            can('business.update') &&
            !(section == Section.branches &&
                user.roles.firstOrNull == 'BRANCH_MANAGER');
  bool edit(Section section) => section == Section.holidays
      ? can('attendance.mark')
      : can(
          section == Section.employees ? 'employee.update' : 'business.update',
        );
}

String describe(Object? value) =>
    value == null || value.toString().trim().isEmpty
    ? '—'
    : value.toString().replaceAll('_', ' ');
String problem(Object e) {
  if (e is DioException) {
    final response = e.response;
    if (response?.statusCode == 403) {
      return 'You don’t have permission for this action.';
    }
    if (response?.statusCode == 400) {
      final data = response?.data;
      final error = data is Json ? data['error'] : null;
      if (error is Json) {
        final details = error['details'];
        if (details is Map && details.isNotEmpty) {
          return details.entries
              .map((f) => '${describe(f.key)}: ${f.value}')
              .join('\n');
        }
        if (details is List && details.isNotEmpty) return details.join('\n');
        if (error['message'] is String) return error['message'];
      }
      return 'Check the form and try again.';
    }
  }
  return 'Could not confirm the request. Refresh before retrying.';
}

String listPath(
  Section section,
  int page,
  Map<String, String> filters, {
  bool export = false,
}) {
  final params = {
    if (!export) 'page': '$page',
    for (final f in filters.entries)
      if (f.value.trim().isNotEmpty) f.key: f.value.trim(),
  };
  return '${section.path}${export ? "export-excel/" : ""}${params.isEmpty ? "" : "?${Uri(queryParameters: params).query}"}';
}
