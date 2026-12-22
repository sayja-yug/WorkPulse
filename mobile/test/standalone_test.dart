import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:workpulse_mobile/features/admin/admin.dart';
import 'package:workpulse_mobile/features/auth/session.dart';
import 'package:workpulse_mobile/features/companies/directory.dart';
import 'package:workpulse_mobile/features/dashboard/repository.dart';

import 'session_test.dart' show FakeServer;

void main() {
  test('Render build has one public HTTPS setting and no secrets', () {
    final config =
        jsonDecode(File('config/render.json').readAsStringSync()) as Json;
    expect(config.keys, ['API_BASE_URL']);
    expect(
      apiBase(config['API_BASE_URL']),
      'https://workpulse-api-5jxb.onrender.com/api/v1/',
    );
    if (configuredUrl == config['API_BASE_URL']) {
      final client = newApiClient();
      expect(client.options.followRedirects, isFalse);
      expect(client.options.receiveTimeout, const Duration(seconds: 90));
      client.close();
    }
  });
  test('external cleartext URLs and embedded credentials are rejected', () {
    for (final url in [
      'http://example.org',
      'http://127.0.0.1.example.org',
      'https://user:password@example.org',
      'https://example.org/api/v1?token=x',
    ]) {
      expect(() => apiBase(url), throwsFormatException);
    }
    expect(apiBase('http://127.0.0.1:8000'), 'http://127.0.0.1:8000/api/v1/');
  });
  test('unversioned profile activates compatibility mode', () async {
    final server = FakeServer();
    final session = await server.repository.login(
      'employee@example.org',
      'test',
      'a',
    );
    expect(session.legacyServer, isTrue);
  });
  test('older servers retain reads and skip unsupported actions', () {
    final data = {
      'user': {'email': 'owner@example.org'},
      'roles': ['BUSINESS_OWNER'],
      'permissions': [
        'subscription.view',
        'payroll.view',
        'payroll.approve',
        'role.assign',
        'report.view',
      ],
      'businesses': [
        {'id': 'a', 'name': 'Test'},
      ],
      'active_business_id': 'a',
    };
    final legacy = Session(data, legacyServer: true);
    expect(legacy.supports('payroll.view'), isTrue);
    expect(legacy.supports('payroll.approve'), isFalse);
    expect(AdminSection.available(legacy), [
      AdminSection.overview,
      AdminSection.payroll,
    ]);
    expect(
      AdminSection.available(Session(data)),
      contains(AdminSection.invoices),
    );
  });
  test('legacy support account never requests billing data', () async {
    final server = FakeServer();
    final support = Session({
      'user': {'role': 'SUPPORT_ADMIN', 'email': 'test@example.org'},
      'roles': ['SUPPORT_ADMIN'],
      'permissions': [],
      'businesses': [],
    }, legacyServer: true);
    expect(AdminSection.available(support), isEmpty);
    expect(
      await DashboardRepository(server.repository, support).summary(),
      isEmpty,
    );
    expect(server.requests, isEmpty);
  });
}
