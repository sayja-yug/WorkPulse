import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:workpulse_mobile/features/auth/session.dart';
import 'package:workpulse_mobile/features/people/people.dart';
import 'package:workpulse_mobile/features/people/access.dart';
import 'package:workpulse_mobile/features/people/editor.dart';

import 'attendance_test.dart' show user;

class StaffApi implements AuthRepository {
  final writes = <String>[];
  Json? payload;
  final row = <String, dynamic>{
    'id': 'e',
    'first_name': 'Sam',
    'full_name': 'Sam Hill',
    'employee_code': 'E01',
    'status': 'ACTIVE',
    'joining_date': '2024-03-01',
    'branch': 'b',
    'branch_name': 'Central',
    'email': 'test@example.org',
    'base_salary': 4567,
    'bank_account_number': '123456789',
    'bank_name': 'Example',
  };
  final meta = <String, dynamic>{
    'branches': [
      {'id': 'b', 'name': 'Central'},
      {'id': 'c', 'name': 'East'},
    ],
    'departments': [],
    'designations': [],
  };
  @override
  Future<Json> request(
    String path, {
    Json? body,
    bool logout = false,
    bool patch = false,
    bool delete = false,
    bool download = false,
    FormData Function()? upload,
    Map<String, String> headers = const {},
  }) async {
    if (body != null) {
      writes.add('${patch ? "PATCH" : "POST"} $path');
      payload = body;
      return {};
    }
    if (path == 'employees/metadata/') return meta;
    if (path == 'employees/e/') return row;
    if (path == 'employees/e/history/') {
      return {
        'results': [
          {'change_type': 'JOINED', 'effective_date': '2024-03-01'},
        ],
      };
    }
    if (path.startsWith('employees/?')) {
      return {
        'results': [row],
        'count': 1,
      };
    }
    throw StateError('Unexpected path $path');
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  test('section access and filter-safe export', () {
    expect(PeopleAccess(user([])).sections, isEmpty);
    expect(PeopleAccess(user(['employee.view'])).sections, [Section.employees]);
    final access = PeopleAccess(user(['business.view']));
    expect(access.sections, contains(Section.branches));
    expect(access.edit(Section.branches), isFalse);
    final export = Uri.parse(
      listPath(Section.employees, 4, {
        'search': ' Sam & Amy ',
        'status': 'ACTIVE',
        'branch': '',
      }, export: true),
    );
    expect(export.path, 'employees/export-excel/');
    expect(export.queryParameters, {'search': 'Sam & Amy', 'status': 'ACTIVE'});
  });

  for (final manager in [false, true]) {
    testWidgets('profile privacy and cancel actions manager=$manager', (
      tester,
    ) async {
      final api = StaffApi();
      await tester.pumpWidget(
        MaterialApp(
          home: People(
            api: api,
            user: user([
              'employee.view',
              if (manager) ...[
                'employee.deactivate',
                'employee.update',
                'employee.view_bank',
              ],
            ]),
            expired: () {},
            changed: () {},
          ),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.text('Sam Hill'));
      await tester.pumpAndSettle();
      expect(find.text('Employee profile'), findsOneWidget);
      expect(find.textContaining('123456789'), findsNothing);
      expect(find.textContaining('4567'), findsNothing);
      expect(
        find.textContaining('6789'),
        manager ? findsOneWidget : findsNothing,
      );
      expect(
        find.text('Edit employee'),
        manager ? findsOneWidget : findsNothing,
      );
      if (manager) {
        await tester.drag(find.byType(ListView), const Offset(0, -420));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Deactivate'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Cancel'));
        await tester.pumpAndSettle();
      }
      expect(api.writes, isEmpty);
    });
  }
  testWidgets('employee patch only includes changed fields', (tester) async {
    final api = StaffApi();
    await tester.pumpWidget(
      MaterialApp(
        home: Editor(
          section: Section.employees,
          api: api,
          access: PeopleAccess(user(['employee.update'])),
          record: api.row,
          meta: api.meta,
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Account number'), findsNothing);
    await tester.enterText(
      find.byKey(const ValueKey('first_name')),
      'Samantha',
    );
    tester.testTextInput.hide();
    await tester.pumpAndSettle();
    await tester.tap(find.text('Save changes'));
    await tester.pumpAndSettle();
    expect(api.writes, ['PATCH employees/e/']);
    expect(api.payload, {'first_name': 'Samantha'});
  });
  testWidgets('branch validates radius and paired coordinates before saving', (
    tester,
  ) async {
    final api = StaffApi();
    await tester.pumpWidget(
      MaterialApp(
        home: Editor(
          section: Section.branches,
          api: api,
          access: PeopleAccess(user(['business.update'])),
          record: const {
            'name': 'Main',
            'code': 'M',
            'id': 'b',
            'geofence_radius': 100,
          },
          meta: {},
        ),
      ),
    );
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const ValueKey('geofence_radius')), '0');
    tester.testTextInput.hide();
    await tester.pumpAndSettle();
    await tester.tap(find.text('Save changes'));
    await tester.pumpAndSettle();
    expect(find.text('Enter a positive whole number'), findsOneWidget);
    expect(api.writes, isEmpty);
  });

  testWidgets('department create uses POST and validates required fields', (
    tester,
  ) async {
    final api = StaffApi();
    await tester.pumpWidget(
      MaterialApp(
        home: Editor(
          section: Section.departments,
          api: api,
          access: PeopleAccess(user(['business.update'])),
          meta: {},
        ),
      ),
    );
    await tester.tap(find.text('Save changes'));
    await tester.pumpAndSettle();
    expect(api.writes, isEmpty);
    expect(find.text('Enter Code'), findsOneWidget);
    await tester.enterText(find.byKey(const ValueKey('name')), 'Operations');
    await tester.enterText(find.byKey(const ValueKey('code')), 'OPS');
    await tester.tap(find.text('Save changes'));
    await tester.pumpAndSettle();
    expect(api.writes, ['POST branches/departments/']);
    expect(api.payload, {'name': 'Operations', 'code': 'OPS'});
  });
  testWidgets('transfer only submits the changed destination', (tester) async {
    final api = StaffApi();
    await tester.pumpWidget(
      MaterialApp(
        home: Editor(
          section: Section.employees,
          api: api,
          access: PeopleAccess(user(['employee.transfer'])),
          transfer: true,
          record: api.row,
          meta: api.meta,
        ),
      ),
    );
    await tester.tap(find.text('Confirm transfer'));
    await tester.pumpAndSettle();
    expect(api.writes, isEmpty);
    await tester.tap(find.text('Central').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('East').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Confirm transfer'));
    await tester.pumpAndSettle();
    expect(api.writes, ['POST employees/e/transfer/']);
    expect(api.payload, {'branch_id': 'c'});
  });
}
