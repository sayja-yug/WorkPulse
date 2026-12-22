import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:workpulse_mobile/features/attendance/attendance.dart';
import 'package:workpulse_mobile/features/attendance/punch.dart';
import 'package:workpulse_mobile/features/attendance/shift_clock.dart';
import 'package:timezone/data/latest.dart' as tz;
import 'package:workpulse_mobile/features/auth/session.dart';

import 'session_test.dart' show FakeServer;

class TestApi implements AuthRepository {
  int? radius;
  bool locked = false;
  String today = '2026-12-14';
  int writes = 0;
  bool checkedIn = false, done = false;
  final paths = <String>[];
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
    paths.add(path);
    if (path == 'reports/me/') {
      return {
        'today': today,
        'timezone': 'Asia/Kolkata',
        'linked': true,
        'can_punch': true,
        'geofence_radius': radius,
        'attendance': {
          'locked': locked,
          'version': 'v$writes',
          'current': checkedIn
              ? {
                  'date': '2026-12-14',
                  'in': '2026-12-14T01:00:00Z',
                  'out': done ? '2026-12-14T09:00:00Z' : null,
                  'hours': done ? '7.50' : null,
                }
              : null,
          'recent': [],
        },
      };
    }
    if (path.startsWith('attendance/register/')) {
      return {
        'date': '2026-12-14',
        'today': '2026-12-14',
        'timezone': 'Asia/Kolkata',
        'count': 1,
        'branches': [],
        'results': [
          {
            'id': 'e',
            'code': 'A1',
            'name': 'Staff One',
            'status': 'Unmarked',
            'date': '2026-12-14',
            'version': 'empty',
            'can_mark': true,
          },
        ],
      };
    }
    writes++;
    if (path == 'attendance/punch-employee/') {
      expect(body, {'employee_id': 'e', 'action': 'IN'});
    }
    expect(headers['X-Attendance-Day'], '2026-12-14');
    checkedIn = true;
    if (path == 'attendance/check-out/') {
      done = true;
      return {'check_out': '2026-12-14T09:00:00Z'};
    }
    return {'check_in': '2026-12-14T01:00:00Z'};
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Session user(List<String> grants) => Session({
  'user': {'email': 'test@example.org'},
  'businesses': [
    {'id': 'a', 'name': 'Test'},
  ],
  'active_business_id': 'a',
  'roles': ['HR_MANAGER'],
  'permissions': grants,
});

void main() {
  setUpAll(tz.initializeTimeZones);
  testWidgets('clock uses company time and elapsed duration across midnight', (
    t,
  ) async {
    var now = DateTime.utc(2026, 12, 14, 18, 29, 59);
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ShiftClock(
            zoneName: 'Asia/Kolkata',
            started: now.subtract(
              const Duration(hours: 1, minutes: 25, seconds: 59),
            ),
            now: () => now,
          ),
        ),
      ),
    );
    expect(find.text('23:59:59'), findsOneWidget);
    expect(find.text('01:25:59'), findsOneWidget);
    now = now.add(const Duration(seconds: 1));
    await t.pump(const Duration(seconds: 1));
    expect(find.text('00:00:00'), findsOneWidget);
    expect(find.text('01:26:00'), findsOneWidget);
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
    now = now.add(const Duration(minutes: 12));
    t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    await t.pump();
    expect(find.text('01:38:00'), findsOneWidget);
    await t.pumpWidget(const SizedBox());
  });
  for (final locked in [false, true]) {
    testWidgets(
      'compact overnight shift with GPS required and locked=$locked',
      (t) async {
        t.view.physicalSize = const Size(320, 640);
        t.view.devicePixelRatio = 1;
        addTearDown(t.view.reset);
        final api = TestApi()
          ..checkedIn = true
          ..radius = 150
          ..today = '2026-12-15'
          ..locked = locked;
        await t.pumpWidget(
          MaterialApp(
            home: MediaQuery(
              data: const MediaQueryData(textScaler: TextScaler.linear(1.5)),
              child: Attendance(
                api: api,
                user: user(['attendance.mark_own']),
                expired: () {},
                changed: () {},
              ),
            ),
          ),
        );
        await t.pumpAndSettle();
        expect(find.text('Time since check-in'), findsOneWidget);
        expect(find.text('Shift date · 2026-12-14'), findsOneWidget);
        if (locked) {
          expect(find.text('This record is locked.'), findsOneWidget);
          expect(find.text('Check out'), findsNothing);
        } else {
          await t.scrollUntilVisible(
            find.textContaining('GPS required (150 m radius)'),
            120,
            scrollable: find.byType(Scrollable).first,
          );
          await t.pumpAndSettle();
          expect(
            find.textContaining('GPS required (150 m radius)'),
            findsOneWidget,
          );
          await t.ensureVisible(find.text('Check out'));
          await t.pumpAndSettle();
          await t.tap(find.text('Check out'));
          await t.pumpAndSettle();
          expect(
            t
                .widget<FilledButton>(
                  find.widgetWithText(FilledButton, 'Confirm check out'),
                )
                .onPressed,
            isNull,
          );
        }
        expect(api.writes, 0);
        expect(t.takeException(), isNull);
      },
    );
  }
  test(
    'multipart rebuilt after 401 and outside-radius warning preserved',
    () async {
      final server = FakeServer();
      final api = server.repository;
      await api.login('test@example.org', 'test-only', 'a');
      final bodies = <FormData>[];
      server.api.interceptors.insert(
        0,
        InterceptorsWrapper(
          onRequest: (r, h) {
            if (!r.path.startsWith('attendance/')) return h.next(r);
            expect(r.headers['X-Attendance-Version'], 'v1');
            final data = r.data as FormData;
            bodies.add(data);
            expect(data.files.single.key, 'selfie');
            if (bodies.length == 1) {
              data.finalize();
              return h.reject(
                DioException(
                  requestOptions: r,
                  response: Response(requestOptions: r, statusCode: 401),
                ),
              );
            }
            h.resolve(
              Response(
                requestOptions: r,
                statusCode: 200,
                data: {
                  'data': {
                    'check_out': 'now',
                    'punches': [
                      {'is_valid': false},
                    ],
                  },
                },
              ),
            );
          },
        ),
      );
      final punch = Punch(day: '2026-12-14', version: 'v1', out: true);
      expect(
        await punch.send(api, photo: Uint8List.fromList([1, 2])),
        contains('outside'),
      );
      expect(bodies.length, 2);
      expect(identical(bodies.first, bodies.last), isFalse);
      expect(server.rotations, 1);
    },
  );
  test('missing GPS for a configured branch sends nothing', () async {
    final api = TestApi();
    await expectLater(
      Punch(
        day: '2026-12-14',
        version: 'empty',
        out: false,
        radius: 200,
      ).send(api),
      throwsStateError,
    );
    expect(api.writes, 0);
    expect(Attendance.allowed(user([])), isFalse);
  });
  for (final canMark in [true, false]) {
    testWidgets('team register and manager permission $canMark', (
      tester,
    ) async {
      final api = TestApi();
      await tester.pumpWidget(
        MaterialApp(
          home: Attendance(
            api: api,
            user: user(['attendance.view', if (canMark) 'attendance.mark']),
            expired: () {},
            changed: () {},
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text('Staff One'), findsOneWidget);
      expect(find.text('Check in'), canMark ? findsOneWidget : findsNothing);
      if (!canMark) return;
      await tester.drag(find.byType(ListView), const Offset(0, -280));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Check in'));
      await tester.pumpAndSettle();
      expect(api.writes, 0);
      await tester.tap(find.text('Confirm check in'));
      await tester.pumpAndSettle();
      expect(api.writes, 1);
    });
  }
  testWidgets('cancel personal punch leaves attendance unchanged', (
    tester,
  ) async {
    final api = TestApi();
    await tester.pumpWidget(
      MaterialApp(
        home: Attendance(
          api: api,
          user: user(['attendance.mark_own']),
          expired: () {},
          changed: () {},
        ),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('Check in'));
    await tester.pumpAndSettle();
    expect(find.text('Add selfie (optional)'), findsOneWidget);
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(api.writes, 0);
    for (final action in ['in', 'out']) {
      await tester.tap(find.text('Check $action'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Confirm check $action'));
      await tester.pumpAndSettle();
    }
    expect(api.writes, 2);
    expect(find.text('Shift completed'), findsOneWidget);
    expect(find.text('7.50 hours worked'), findsOneWidget);
    expect(find.text('Time since check-in'), findsNothing);
    expect(find.text('Check in'), findsNothing);
  });
}
