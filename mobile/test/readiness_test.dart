import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:workpulse_mobile/features/auth/session.dart';
import 'package:workpulse_mobile/features/dashboard/home.dart';

import 'session_test.dart' show FakeServer;

void main() {
  test(
    'late profile cannot restore an earlier business after switching',
    () async {
      final server = FakeServer();
      final auth = server.repository;
      await auth.login('user@example.org', 'test', 'a');
      final pending = Completer<void>();
      final release = Completer<void>();
      server.api.interceptors.insert(
        0,
        InterceptorsWrapper(
          onRequest: (r, h) async {
            if (r.path == 'auth/me/?include=session' && !pending.isCompleted) {
              pending.complete();
              await release.future;
            }
            h.next(r);
          },
        ),
      );
      final old = auth.profile();
      await pending.future;
      expect((await auth.switchTo('b')).businessId, 'b');
      final rejected = expectLater(old, throwsA(isA<SessionExpired>()));
      release.complete();
      await rejected;
      expect((await auth.profile()).businessId, 'b');
      expect((await server.repository.restore())?.businessId, 'b');
    },
  );
  for (final size in [
    const Size(320, 640),
    const Size(412, 892),
    const Size(1024, 600),
  ]) {
    testWidgets('dashboard and switcher at $size', (t) async {
      await t.binding.setSurfaceSize(size);
      addTearDown(() => t.binding.setSurfaceSize(null));
      final server = FakeServer();
      final auth = server.repository;
      await t.runAsync(() => auth.login('test@example.org', 'test', 'a'));
      server.requests.clear();
      final session = Session({
        'user': {'email': 'test@example.org'},
        'roles': ['HR_MANAGER'],
        'active_business_id': 'a',
        'businesses': [
          {'id': 'a', 'name': 'Very long company name for wrapping tests'},
          {'id': 'b', 'name': 'Other company'},
        ],
        'permissions': [
          'employee.view',
          'attendance.mark_own',
          'attendance.view_reports',
          'report.view',
          'shift.view',
          'leave.view',
          'expense.view',
        ],
      });
      await t.pumpWidget(
        MaterialApp(
          home: MediaQuery(
            data: MediaQueryData(
              size: size,
              textScaler: TextScaler.linear(size.width == 320 ? 1.5 : 1),
            ),
            child: Dashboard(
              session: session,
              auth: auth,
              account: const Text('Choose workspace'),
              onExpired: () => fail('expired'),
            ),
          ),
        ),
      );
      await t.pumpAndSettle();
      expect(t.takeException(), isNull);
      expect(
        find.byType(size.width >= 720 ? NavigationRail : NavigationBar),
        findsOneWidget,
      );
      expect(find.text('Open attendance'), findsOneWidget);
      expect(find.text('Finance'), findsOneWidget);
      expect(find.text('Reports & administration'), findsOneWidget);
      expect(
        t.getTopLeft(find.text('Open attendance')).dy,
        lessThan(t.getTopLeft(find.text('Finance')).dy),
      );
      final before = server.requests.length;
      expect(before, 3);
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await t.pumpAndSettle();
      expect(server.requests.length, before);
      await t.tap(find.byTooltip('Switch company'));
      await t.pumpAndSettle();
      expect(find.text('Choose workspace'), findsOneWidget);
    });
  }
}
