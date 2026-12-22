import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:workpulse_mobile/features/auth/session.dart';
import 'package:workpulse_mobile/features/dashboard/home.dart';

import 'session_test.dart' show FakeServer;
import 'attendance_test.dart' show user;

void main() {
  testWidgets(
    'browse a company workspace without updating records or crossing tenants',
    (t) async {
      await t.binding.setSurfaceSize(const Size(412, 850));
      addTearDown(() => t.binding.setSurfaceSize(null));
      final server = FakeServer();
      final auth = server.repository;
      await t.runAsync(() => auth.login('test@example.org', 'test', 'a'));
      final calls = <RequestOptions>[];
      server.api.interceptors.insert(
        0,
        InterceptorsWrapper(
          onRequest: (r, h) {
            calls.add(r);
            final Json? data = switch (r.path) {
              'employees/metadata/' => {
                'branches': [],
                'departments': [],
                'designations': [],
              },
              'employees/?page=1' ||
              'shifts/?page=1&search=' ||
              'leaves/?page=1' ||
              'expenses/transactions/?page=1' => {'results': [], 'count': 0},
              'expenses/balance/' => {'current_balance': '12.30'},
              _ => null,
            };
            if (data == null) {
              h.next(r);
            } else {
              h.resolve(
                Response(requestOptions: r, statusCode: 200, data: data),
              );
            }
          },
        ),
      );
      final session = user([
        'employee.view',
        'report.view',
        'shift.view',
        'leave.view',
        'expense.view',
        'attendance.mark_own',
      ]);
      await t.pumpWidget(
        MaterialApp(
          home: Dashboard(
            session: session,
            auth: auth,
            account: const Text('My workspace'),
            onExpired: () => fail('Unexpected logout'),
          ),
        ),
      );
      await t.pumpAndSettle();
      Future<void> open(Finder target, String expected) async {
        if (target.hitTestable().evaluate().isEmpty) {
          await t.ensureVisible(target);
        }
        await t.pumpAndSettle();
        await t.tap(target);
        await t.pumpAndSettle();
        expect(t.takeException(), isNull);
        expect(
          find.text(expected),
          findsWidgets,
          reason: calls.map((r) => r.path).join(', '),
        );
      }

      for (final entry in {
        'Shifts': 'Search shifts',
        'Leave': 'All requests',
        'Finance': 'INR 12.30',
        'Reports & administration': 'Company overview',
      }.entries) {
        await open(find.text(entry.key), entry.value);
        await open(find.byType(BackButton), 'Open attendance');
      }
      await open(find.text('Open attendance'), 'My history');
      await open(find.byIcon(Icons.people_outline), 'No matching records.');
      await open(find.byIcon(Icons.notifications_none), 'Message 1');
      await open(find.byIcon(Icons.person_outline), 'My workspace');
      await open(find.byIcon(Icons.home_outlined), 'Open attendance');
      expect(calls.map((r) => r.method), everyElement('GET'));
      expect(calls.map((r) => r.headers['X-Business-ID']), everyElement('a'));
      expect(
        calls.any((r) => r.path.startsWith('reports/bank-details/')),
        isFalse,
      );
      expect(server.seen, isEmpty);
    },
  );
}
