import 'dart:io';
import 'dart:ui' as ui;

import 'package:dio/dio.dart';
import 'package:timezone/data/latest.dart' as tz;
import 'package:timezone/timezone.dart' as tzdb;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:workpulse_mobile/main.dart' show ArborisApp;
import 'package:workpulse_mobile/features/dashboard/home.dart';
import 'package:workpulse_mobile/features/auth/session.dart';

import '../test/session_test.dart' show FakeServer;

// Run with flutter test tool/dashboard_preview.dart from the mobile directory.
void main() {
  testWidgets('dashboard preview with synthetic data', (t) async {
    t.view.devicePixelRatio = 1;
    t.view.physicalSize = const Size(390, 844);
    addTearDown(t.view.reset);
    final auth = FakeServer().repository;
    await t.runAsync(() async {
      final sdk = Platform.environment['FLUTTER_ROOT']!;
      Future<ByteData> font(String file) async => ByteData.sublistView(
        await File('$sdk/bin/cache/artifacts/material_fonts/$file')
            .readAsBytes(),
      );
      await (FontLoader('Roboto')
            ..addFont(font('roboto-regular.ttf'))
            ..addFont(font('roboto-bold.ttf')))
          .load();
      await (FontLoader(
        'MaterialIcons',
      )..addFont(font('materialicons-regular.otf'))).load();
      await auth.login('demo@example.org', 'test-only', 'a');
    });
    final key = GlobalKey();
    await t.pumpWidget(
      Builder(
        builder: (context) => RepaintBoundary(
          key: key,
          child: MaterialApp(
            debugShowCheckedModeBanner: false,
            theme: (const ArborisApp().build(context) as MaterialApp).theme,
            home: Dashboard(
              session: Session({
                'user': {
                  'email': 'demo@example.org',
                  'full_name': 'Anaya Shah',
                },
                'roles': ['HR_MANAGER'],
                'active_business_id': 'a',
                'businesses': [
                  {'id': 'a', 'name': 'Arboris Group'},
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
              }),
              auth: auth,
              account: const SizedBox(),
              onExpired: () => fail('expired'),
            ),
          ),
        ),
      ),
    );
    await t.pumpAndSettle();
    expect(find.byType(NavigationBar), findsOneWidget);
    final context = t.element(find.byType(Dashboard));
    await t.runAsync(() async {
      await Future.wait([
        precacheImage(const AssetImage('assets/workpulse.png'), context),
        precacheImage(const AssetImage('assets/ash-branch.webp'), context),
      ]);
    });
    await t.pumpAndSettle();
    Future<void> capture(String name) async {
      final boundary =
          key.currentContext!.findRenderObject() as RenderRepaintBoundary;
      final image = await boundary.toImage();
      final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
      await File('build/$name-preview.png')
          .writeAsBytes(bytes!.buffer.asUint8List());
      image.dispose();
    }

    await t.runAsync(() => capture('dashboard'));
    t.binding.defaultBinaryMessenger.setMockMethodCallHandler(
      const MethodChannel('flutter.baseflow.com/geolocator'),
      (call) async => switch (call.method) {
        'isLocationServiceEnabled' => true,
        'checkPermission' => 2,
        _ => throw StateError(call.method),
      },
    );
    tz.initializeTimeZones();
    final now = tzdb.TZDateTime.now(tzdb.getLocation('Asia/Kolkata'));
    final started = now.subtract(const Duration(hours: 3, minutes: 18));
    auth.api.interceptors.insert(
      0,
      InterceptorsWrapper(
        onRequest: (r, h) {
          if (r.path != 'reports/me/') return h.next(r);
          final current = {
            'date': started.toString().split(' ').first,
            'in': started.toUtc().toIso8601String(),
            'status': 'Present',
          };
          h.resolve(
            Response(
              requestOptions: r,
              statusCode: 200,
              data: <String, dynamic>{
                'linked': true,
                'can_punch': true,
                'branch': 'Pune',
                'today': now.toString().split(' ').first,
                'timezone': 'Asia/Kolkata',
                'attendance': {
                  'version': 'preview',
                  'current': current,
                  'recent': [current],
                },
              },
            ),
          );
        },
      ),
    );
    await t.tap(find.text('Open attendance'));
    await t.pumpAndSettle();
    await t.pump(const Duration(milliseconds: 100));
    expect(find.text('Time since check-in'), findsOneWidget);
    await t.runAsync(() => capture('attendance'));
    await t.pumpWidget(const SizedBox());
  });
}
