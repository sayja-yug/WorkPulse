import 'dart:async';
import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:workpulse_mobile/features/auth/session.dart';
import 'package:workpulse_mobile/features/companies/directory.dart';
import 'package:workpulse_mobile/main.dart';

class MemoryVault implements Vault {
  String? value;
  @override
  Future<String?> read() async => value;
  @override
  Future<void> save(String? next) async {
    value = next;
  }
}

class FakeServer {
  final vault = MemoryVault();
  final api = Dio();
  bool expired = false, offline = false, denied = false, rejectRefresh = false;
  int rotations = 0;
  final requests = <String>[];
  final seen = <String>{};
  Json? login, logout;
  AuthRepository get repository => AuthRepository(api, vault);
  FakeServer() {
    api.interceptors.add(
      InterceptorsWrapper(
        onRequest: (r, h) {
          void ok(Json data) => h.resolve(
            Response(
              requestOptions: r,
              statusCode: 200,
              data: {'success': true, 'data': data},
            ),
          );
          void error(int status) => h.reject(
            DioException(
              requestOptions: r,
              response: Response(requestOptions: r, statusCode: status),
            ),
          );
          if (offline) return error(503);
          if (r.path == 'auth/login/') {
            if (denied) return error(401);
            login = r.data;
            return ok({'access': 'first', 'refresh': 'original'});
          }
          if (r.path == 'auth/token/refresh/') {
            rotations++;
            if (rejectRefresh) return error(401);
            expect(r.data, {'refresh': 'original'});
            return h.resolve(
              Response(
                requestOptions: r,
                statusCode: 200,
                data: {'access': 'second', 'refresh': 'rotated'},
              ),
            );
          }
          if (expired && r.headers['Authorization'] == 'Bearer first') {
            return error(401);
          }
          final id = r.headers['X-Business-ID'] ?? 'a';
          if (r.path == 'auth/logout/') {
            logout = r.data;
            return ok({});
          }
          if (r.path == 'auth/me/switch-business/') {
            return ok({'business_id': r.data['business_id']});
          }
          requests.add(r.path);
          if (r.path == 'reports/me/') {
            return ok({
              'linked': true,
              'branch': id,
              'today': '2026-12-14',
              'attendance': {'current': null, 'recent': []},
              'leave': [
                {'name': 'Annual', 'available': 4},
              ],
            });
          }
          if (r.path == 'reports/overview/') {
            return ok({
              'total_employees': 24,
              'active_employees': 22,
              'branches_count': 3,
              'departments_count': 2,
            });
          }
          if (r.path == 'reports/punches/?page_size=5') {
            return ok({
              'totals': {'present': 20, 'absent': 1, 'on_leave': 1},
              'trend': [
                {'date': '2026-12-14', 'present': 20},
              ],
              'results': [],
            });
          }
          if (r.path == 'subscriptions/platform-overview/') {
            return ok({
              'metrics': {
                'total_companies': 8,
                'active_companies': 7,
                'suspended_companies': 1,
                'total_employees': 109,
              },
            });
          }
          if (r.path.startsWith('notifications/?')) {
            final first = r.path.endsWith('=1');
            return h.resolve(
              Response(
                requestOptions: r,
                statusCode: 200,
                data: {
                  'next': first ? 'next' : null,
                  'results': [
                    for (final key in first ? ['1', '2'] : ['3'])
                      {
                        'id': key,
                        'title': 'Message $key',
                        'message': 'Update',
                        'business': id,
                        'is_read': seen.contains(key),
                        'created_at': '2026-01-01T12:00:00Z',
                      },
                    {'business': 'other'},
                  ],
                },
              ),
            );
          }
          if (r.path == 'notifications/1/read/') {
            seen.add('1');
            return ok({});
          }
          if (r.path == 'notifications/mark-all-read/') {
            seen.addAll(['1', '2', '3']);
            return ok({});
          }
          expect(r.path, 'auth/me/?include=session');
          ok({
            'user': {'email': 'user@example.org', 'full_name': 'Test User'},
            'active_business_id': id,
            'businesses': [
              {'id': 'a', 'name': 'Pine'},
              {'id': 'b', 'name': 'Oak'},
            ],
            'roles': ['EMPLOYEE'],
            'permissions': ['view.$id'],
          });
        },
      ),
    );
  }
}

void main() {
  test('a late 401 never replays an approval in another company', () async {
    final server = FakeServer();
    final auth = server.repository;
    await auth.login('user@example.org', 'test-only', 'a');
    final pending = Completer<RequestInterceptorHandler>();
    final attempts = <RequestOptions>[];
    server.api.interceptors.insert(
      0,
      InterceptorsWrapper(
        onRequest: (r, h) {
          if (r.path != 'leaves/r/approve/') return h.next(r);
          attempts.add(r);
          if (!pending.isCompleted) return pending.complete(h);
          h.resolve(Response(requestOptions: r, data: <String, dynamic>{}));
        },
      ),
    );
    final result = expectLater(
      auth.request('leaves/r/approve/', body: {}),
      throwsA(isA<SessionExpired>()),
    );
    final handler = await pending.future;
    await auth.switchTo('b');
    final request = attempts.single;
    handler.reject(
      DioException(
        requestOptions: request,
        response: Response(requestOptions: request, statusCode: 401),
      ),
    );
    await result;
    expect(attempts.single.headers['X-Business-ID'], 'a');
    expect(server.rotations, 0);
    expect((await auth.profile()).permissions, {'view.b'});
  });
  test(
    'restore and switch replace tenant permissions, never store password',
    () async {
      final server = FakeServer();
      final auth = server.repository;
      await auth.login(' USER@example.org ', 'test-only', 'a');
      expect(server.login?['email'], 'user@example.org');
      expect(server.vault.value, isNot(contains('test-only')));
      final session = await auth.switchTo('b');
      expect(session.permissions, {'view.b'});
      expect((await server.repository.restore())!.current!.name, 'Oak');
    },
  );
  test(
    'parallel 401s share one refresh and logout revokes rotated token',
    () async {
      final server = FakeServer();
      final auth = server.repository;
      await auth.login('user@example.org', 'test-only', null);
      server.expired = true;
      await Future.wait([auth.profile(), auth.profile()]);
      expect(server.rotations, 1);
      expect(jsonDecode(server.vault.value!)['refresh'], 'rotated');
      await auth.logout();
      expect(server.logout, {'refresh': 'rotated'});
      expect(server.vault.value, isNull);
    },
  );
  test(
    'temporary outage preserves session, revoked refresh clears it',
    () async {
      final server = FakeServer();
      await server.repository.login('user@example.org', 'test-only', null);
      server.offline = true;
      await expectLater(
        server.repository.restore(),
        throwsA(isA<DioException>()),
      );
      expect(server.vault.value, isNotNull);
      server.offline = false;
      server.expired = true;
      server.rejectRefresh = true;
      await expectLater(
        server.repository.restore(),
        throwsA(isA<SessionExpired>()),
      );
      expect(server.vault.value, isNull);
    },
  );
  testWidgets('select company, validate, sign in, switch and sign out', (
    tester,
  ) async {
    final server = FakeServer();
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authProvider.overrideWithValue(server.repository),
          companiesProvider.overrideWith(
            (_) async => const [Company('a', 'Pine', '')],
          ),
        ],
        child: const ArborisApp(),
      ),
    );
    await tester.pumpAndSettle();
    Future<void> tap(String text) async {
      await tester.ensureVisible(find.text(text).last);
      await tester.tap(find.text(text).last);
      await tester.pumpAndSettle();
    }

    await tap('Pine');
    await tap('Continue to sign in');
    await tap('Sign in');
    expect(find.text('Enter your password.'), findsOneWidget);
    await tester.enterText(
      find.byType(TextFormField).first,
      'user@example.org',
    );
    await tester.enterText(find.byType(TextFormField).last, 'test-only');
    server.denied = true;
    await tap('Sign in');
    expect(find.textContaining('Check your email'), findsOneWidget);
    server.denied = false;
    await tap('Sign in');
    expect(server.login?['business_id'], 'a');
    expect(find.text('Test User'), findsOneWidget);
    expect(find.text('My workday'), findsOneWidget);
    expect(find.text('Annual'), findsOneWidget);
    expect(server.requests.contains('reports/overview/'), isFalse);
    await tap('Notifications');
    expect(find.text('Message 1'), findsOneWidget);
    await tap('Message 1');
    expect(server.seen, {'1'});
    await tap('Load more');
    expect(find.text('Message 3'), findsOneWidget);
    await tap('Mark all as read');
    expect(server.seen, {'1', '2', '3'});
    expect(find.byTooltip('Mark as read'), findsNothing);
    await tap('Account');
    await tap('Oak');
    expect(find.textContaining('·  b'), findsOneWidget);
    await tap('Account');
    expect(find.text('Oak'), findsNWidgets(2));
    await tap('Sign out');
    expect(find.text('Choose your company'), findsOneWidget);
  });
}
