import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:workpulse_mobile/features/auth/session.dart';
import 'package:workpulse_mobile/features/admin/admin.dart';

Session account(
  List<String> permissions, {
  String role = 'BUSINESS_OWNER',
  bool root = false,
}) => Session({
  'user': {'role': role, 'email': 'owner@example.org', 'is_superuser': root},
  'roles': [role],
  'permissions': permissions,
  'active_business_id': 'a',
  'businesses': [
    {'id': 'a', 'name': 'Test'},
  ],
});

class AdminApi implements AuthRepository {
  final calls = <String>[];
  Json? sent;
  bool active = true;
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
    calls.add(path);
    if (body != null) {
      sent = body;
      if (path == 'businesses/b/toggle-status/') {
        active = false;
        return {'is_active': false};
      }
      return {};
    }
    if (path.endsWith('branches_only=true')) return {'branches': []};
    if (path.startsWith('reports/bank-details/')) {
      return {
        'results': [
          {
            'employee': 'Sample',
            'employee_code': 'E1',
            'bank_account_number': '987654321',
            'bank_name': 'Test Bank',
          },
        ],
      };
    }
    if (path.startsWith('reports/punches/')) {
      return {
        'count': 11,
        'results': [
          {'employee': 'Person', 'employee_code': 'E1', 'date': '2026-12-14'},
        ],
      };
    }
    if (path.startsWith('businesses/')) {
      return {
        'results': [
          {
            'id': 'b',
            'name': 'Sample tenant',
            'slug': 'sample',
            'is_active': active,
          },
        ],
      };
    }
    if (path == 'auth/member-grants/') {
      return {
        'results': [
          {'id': 'm', 'name': 'Member One', 'permissions': []},
        ],
      };
    }
    if (path.startsWith('auth/permissions/')) {
      return {
        'results': [
          {'id': 'a', 'code': 'role.view', 'name': 'View roles'},
          {'id': 'p', 'code': 'payroll.view', 'name': 'Payroll'},
        ],
      };
    }
    if (path.startsWith('auth/roles/')) return {'results': []};
    if (path == 'subscriptions/current/read-only/') {
      return {'status': 'No subscription'};
    }
    if (path == 'subscriptions/invoices/read-only/?page=1') {
      return {
        'count': 1,
        'results': [
          {
            'invoice_number': 'TEST-012',
            'plan_name': 'Basic',
            'status': 'Paid',
            'due_date': '2026-12-15',
            'total': '118.00',
            'tax': '18.00',
          },
        ],
      };
    }
    throw StateError(path);
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

void main() {
  test('company creation is for owners and superusers only', () {
    expect(account([]).canCreateCompany, isTrue);
    expect(
      account([], role: 'SUPER_ADMIN', root: true).canCreateCompany,
      isTrue,
    );
    for (final role in [
      'EMPLOYEE',
      'HR_MANAGER',
      'SUPPORT_ADMIN',
      'BILLING_ADMIN',
    ]) {
      final member = account(['role.view', 'role.create'], role: role);
      expect(member.canCreateCompany, isFalse);
      expect(member.canCreateRole, isFalse);
    }
    expect(account([]).canCreateRole, isFalse);
    expect(account(['role.view', 'role.create']).canCreateRole, isTrue);
  });
  late AdminApi api;
  setUp(() => api = AdminApi());
  Future<void> open(WidgetTester t, Session user) async {
    await t.pumpWidget(
      MaterialApp(
        home: AdminPage(
          api: api,
          user: user,
          expired: () => fail('expired'),
          changed: () {},
          onExit: () {},
        ),
      ),
    );
    await t.pumpAndSettle();
  }

  Future<void> tap(WidgetTester t, String label) async {
    final target = find.text(label).last;
    await t.ensureVisible(target);
    await t.pumpAndSettle();
    await t.tap(target);
    await t.pumpAndSettle();
  }

  test('permissions do not imply unrelated sections', () {
    expect(AdminSection.available(account(['report.view'])), [
      AdminSection.overview,
    ]);
    expect(
      AdminSection.available(
        account(['business.update', 'role.assign'], role: 'HR_MANAGER'),
      ),
      isEmpty,
    );
    expect(
      AdminSection.available(account(['report.view'], role: 'BILLING_ADMIN')),
      [AdminSection.tenants, AdminSection.billing],
    );
  });
  testWidgets('invoice history uses only read-only billing routes', (t) async {
    await open(t, account(['subscription.view']));
    await tap(t, AdminSection.subscription.label);
    await tap(t, 'Invoices');
    expect(find.text('TEST-012'), findsOneWidget);
    expect(find.textContaining('118.00'), findsOneWidget);
    expect(api.sent, isNull);
    expect(api.calls, [
      'subscriptions/current/read-only/',
      'subscriptions/invoices/read-only/?page=1',
    ]);
  });
  testWidgets('support has only tenant reads', (t) async {
    await open(
      t,
      account([
        'subscription.view',
        'employee.view_bank',
      ], role: 'SUPPORT_ADMIN'),
    );
    await tap(t, 'Sample tenant');
    expect(api.calls, ['businesses/?page=1']);
    expect(find.text('Suspend'), findsNothing);
    expect(find.text('Platform billing'), findsNothing);
  });
  testWidgets('tenant change requires confirmation and expected state', (
    t,
  ) async {
    await open(t, account([], role: 'SUPER_ADMIN', root: true));
    await tap(t, 'Sample tenant');
    await tap(t, 'Suspend');
    expect(api.sent, isNull);
    await tap(t, 'Confirm Suspend');
    expect(api.sent, {'expected_active': true});
    expect(find.textContaining('Suspended'), findsOneWidget);
  });
  testWidgets('bank data requires explicit opening and is initially masked', (
    t,
  ) async {
    await open(t, account(['employee.view_bank']));
    expect(api.calls, ['reports/bank-details/?branches_only=true']);
    await tap(t, 'Open confidential bank report');
    expect(find.textContaining('4321'), findsOneWidget);
    expect(find.text('987654321'), findsNothing);
    await tap(t, 'Sample · E1');
    expect(find.text('987654321'), findsOneWidget);
    await tap(t, 'Close bank report');
    expect(find.text('987654321'), findsNothing);
  });
  testWidgets('punch pagination uses count and does not request bank data', (
    t,
  ) async {
    await open(t, account(['attendance.view_reports']));
    await t.tap(find.byTooltip('Next page'));
    await t.pumpAndSettle();
    expect(api.calls, ['reports/punches/?page=1', 'reports/punches/?page=2']);
    expect(find.text('Download CSV'), findsOneWidget);
  });
  testWidgets('subscription opens without provisioning', (t) async {
    await open(t, account(['subscription.view']));
    expect(api.calls, ['subscriptions/current/read-only/']);
    expect(find.textContaining('No subscription'), findsOneWidget);
  });
  testWidgets('create custom role with allowed permission ids', (t) async {
    await open(t, account(['role.view', 'role.create']));
    await tap(t, 'Create role');
    expect(find.text('payroll.view'), findsNothing);
    await t.enterText(find.byType(TextFormField).first, 'Reviewer');
    await t.enterText(find.byType(TextFormField).last, 'reviewer');
    await tap(t, 'role.view');
    await tap(t, 'Review');
    expect(api.sent, isNull);
    await tap(t, 'Confirm');
    expect(api.sent, {
      'name': 'Reviewer',
      'code': 'REVIEWER',
      'permission_ids': ['a'],
    });
  });
  testWidgets('member permissions are reviewed and saved by code', (t) async {
    await open(t, account(['role.assign', 'employee.view']));
    await tap(t, 'Member One');
    await tap(t, 'employee.view');
    await tap(t, 'Review');
    await tap(t, 'Confirm');
    expect(api.sent, {
      'user_id': 'm',
      'permissions': ['employee.view'],
    });
  });
}
