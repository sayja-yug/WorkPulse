import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:workpulse_mobile/features/auth/session.dart';
import 'package:workpulse_mobile/features/schedule/schedule.dart';

import 'attendance_test.dart' show user;

class ScheduleApi implements AuthRepository {
  final writes = <String>[];
  Json? payload;
  bool linked = true;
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
    if (body != null || delete) {
      writes.add(path);
      payload = body;
      return {};
    }
    if (path == 'reports/me/') return {'linked': linked, 'today': '2026-12-14'};
    if (path.startsWith('leaves/types/')) {
      return {
        'results': [
          {'id': 't', 'name': 'Annual'},
        ],
      };
    }
    if (path.startsWith('leaves/?')) {
      return {
        'results': [
          {
            'id': 'r',
            'employee_name': 'Employee One',
            'employee_code': 'E1',
            'leave_type_name': 'Annual',
            'start_date': '2026-12-14',
            'end_date': '2026-12-14',
            'days': 1,
            'reason': 'Travel',
            'status': 'PENDING',
          },
        ],
      };
    }
    if (path.startsWith('shifts/?')) {
      return {
        'results': [
          {
            'id': 's',
            'code': 'A',
            'name': 'Morning',
            'start_time': '09:00:00',
            'end_time': '18:00:00',
            'assigned_count': 1,
          },
        ],
      };
    }
    if (path == 'shifts/s/roster/') {
      return {
        'results': [
          {
            'employee_id': 'e',
            'employee_name': 'Employee One',
            'employee_code': 'E1',
          },
        ],
      };
    }
    if (path.startsWith('employees/?')) {
      return {
        'results': [
          {'id': 'e', 'full_name': 'Employee One', 'employee_code': 'E1'},
        ],
      };
    }
    throw StateError(path);
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  late ScheduleApi api;
  setUp(() => api = ScheduleApi());
  Future<void> open(WidgetTester tester, List<String> grants) async {
    final session = user(grants);
    await tester.pumpWidget(
      MaterialApp(
        home: SchedulePage(
          area: ScheduleArea.available(session).single,
          user: session,
          api: api,
          onExit: () {},
          changed: () {},
          expired: () => fail('unexpected expiry'),
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  Future<void> tap(WidgetTester t, Finder f) async {
    await t.ensureVisible(f);
    await t.pumpAndSettle();
    await t.tap(f);
    await t.pumpAndSettle();
  }

  test('no schedule actions without permissions', () {
    expect(ScheduleArea.available(user([])), isEmpty);
  });
  testWidgets('read-only roster hides assignment controls', (t) async {
    await open(t, ['shift.view']);
    expect(find.text('New shift'), findsNothing);
    await tap(t, find.text('Roster'));
    expect(find.textContaining('Employee One'), findsOneWidget);
    expect(find.byTooltip('Remove'), findsNothing);
  });
  testWidgets('assignment needs confirmation and a date', (t) async {
    await open(t, ['shift.view', 'shift.assign', 'employee.view']);
    await tap(t, find.text('Roster'));
    await tap(t, find.text('Assign employee'));
    await tap(t, find.byTooltip('Assign'));
    expect(api.writes, isEmpty);
    await tap(t, find.text('Confirm'));
    expect(api.writes, ['shifts/s/assign-employee/']);
    expect(api.payload, {'employee_id': 'e', 'effective_from': '2026-12-14'});
  });
  testWidgets('only pending decisions with granted actions', (t) async {
    await open(t, ['leave.view', 'leave.approve']);
    await tap(t, find.textContaining('Employee One'));
    expect(find.text('Reject'), findsNothing);
    await tap(t, find.text('Approve'));
    expect(api.writes, isEmpty);
    await tap(t, find.text('Confirm'));
    expect(api.writes, ['leaves/r/approve/']);
  });
  testWidgets('application needs linked profile', (t) async {
    api.linked = false;
    await open(t, ['leave.apply']);
    expect(find.text('Apply for leave'), findsNothing);
    expect(find.textContaining('link your employee'), findsOneWidget);
  });
  testWidgets('half-day application uses active type and same date', (t) async {
    await open(t, ['leave.apply']);
    await tap(t, find.text('Apply for leave'));
    await tap(t, find.byType(DropdownButtonFormField<String>));
    await tap(t, find.text('Annual').last);
    await tap(t, find.text('Half day'));
    await t.enterText(find.byType(TextFormField).first, 'Travel');
    await tap(t, find.text('Confirm'));
    expect(api.writes, ['leaves/apply/']);
    expect(api.payload!['leave_type'], 't');
    expect(api.payload!['is_half_day'], true);
    expect(api.payload!['start_date'], api.payload!['end_date']);
  });

  testWidgets('shift creation validates and submits schedule defaults', (
    t,
  ) async {
    await open(t, ['shift.view', 'shift.create']);
    expect(find.text('Delete'), findsNothing);
    await tap(t, find.text('New shift'));
    await tap(t, find.text('Save'));
    expect(api.writes, isEmpty);
    final fields = find.descendant(
      of: find.byType(AlertDialog),
      matching: find.byType(TextFormField),
    );
    await t.enterText(fields.first, 'Weekend');
    await t.enterText(fields.at(1), 'WK');
    await tap(t, find.text('Save'));
    expect(api.writes, ['shifts/']);
    expect(api.payload!['name'], 'Weekend');
    expect(api.payload!['start_time'], '09:00:00');
    expect(api.payload!['is_overnight'], false);
  });
}
