import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:timezone/data/latest.dart' as tz;
import 'package:workpulse_mobile/features/auth/session.dart';
import 'package:workpulse_mobile/features/dashboard/repository.dart';
import 'package:workpulse_mobile/features/dashboard/summary.dart';

import 'session_test.dart' show FakeServer;

void main() {
  testWidgets(
    'overnight shift shows the start day and local time at large text sizes',
    (tester) async {
      tz.initializeTimeZones();
      final user = Session({
        'user': {'email': 'person@example.org'},
        'businesses': [
          {'id': 'a', 'name': 'Pine'},
        ],
        'active_business_id': 'a',
        'roles': ['EMPLOYEE'],
        'permissions': ['attendance.mark_own'],
      });
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: MediaQuery(
              data: const MediaQueryData(textScaler: TextScaler.linear(1.6)),
              child: SingleChildScrollView(
                child: SizedBox(
                  width: 284,
                  child: Summary(
                    user: user,
                    type: HomeType.personal,
                    data: {
                      'today': '2026-12-15',
                      'timezone': 'Asia/Kolkata',
                      'linked': true,
                      'attendance': {
                        'current': {
                          'date': '2026-12-14',
                          'status': 'Present',
                          'in': '2026-12-14T16:30:00Z',
                        },
                        'recent': [],
                      },
                    },
                  ),
                ),
              ),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(find.text('Started Mon, 14 Dec'), findsOneWidget);
      expect(find.text('22:00'), findsOneWidget);
      expect(find.text('—'), findsOneWidget);
      expect(find.text('Hours worked'), findsNothing);
    },
  );
  for (final role in [
    'HR_MANAGER',
    'SUPPORT_ADMIN',
    'FIELD_EMPLOYEE',
    'SUPERVISOR',
    'NONE',
  ]) {
    testWidgets('dashboard scope for $role', (tester) async {
      final server = FakeServer();
      final auth = server.repository;
      await tester.runAsync(
        () => auth.login('user@example.org', 'unit-test', 'a'),
      );
      server.requests.clear();
      final user = Session({
        'user': {'role': role, 'email': 'user@example.org'},
        'businesses': role == 'NONE'
            ? []
            : [
                {'id': 'a', 'name': 'Pine'},
              ],
        'active_business_id': role == 'NONE' ? null : 'a',
        'roles': [role],
        'permissions': [
          'attendance.view_reports',
          if (role != 'SUPERVISOR') 'report.view',
        ],
      });
      final repo = DashboardRepository(auth, user);
      final data = (await tester.runAsync(repo.summary))!;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: Summary(user: user, type: repo.type, data: data),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      final paths = switch (role) {
        'HR_MANAGER' => ['reports/overview/', 'reports/punches/?page_size=5'],
        'SUPPORT_ADMIN' => ['subscriptions/platform-overview/'],
        'SUPERVISOR' => ['reports/punches/?page_size=5'],
        'FIELD_EMPLOYEE' => ['reports/me/'],
        _ => <String>[],
      };
      expect(server.requests, unorderedEquals(paths));
      if (repo.type == HomeType.team) {
        expect(find.text('Attendance today'), findsOneWidget);
        expect(find.text('On leave'), findsOneWidget);
        expect(find.text('Check-in'), findsNothing);
      } else if (repo.type == HomeType.personal) {
        expect(find.text('No punch today'), findsOneWidget);
        expect(find.text('Attendance today'), findsNothing);
      }
      expect(
        find.text(switch (role) {
          'SUPPORT_ADMIN' => 'Companies',
          'FIELD_EMPLOYEE' => 'Leave balance',
          'NONE' => 'My account',
          _ => 'Present over 7 days',
        }),
        findsOneWidget,
      );
    });
  }
}
