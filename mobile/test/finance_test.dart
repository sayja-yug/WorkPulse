import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:workpulse_mobile/features/auth/session.dart';
import 'package:workpulse_mobile/features/finance/finance.dart';

import 'attendance_test.dart' show user;

class FinanceApi implements AuthRepository {
  final writes = <String>[];
  final reads = <String>[];
  Json? payload;
  String status = 'REVIEW';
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
      writes.add(path);
      payload = body;
      status = 'APPROVED';
      return {};
    }
    reads.add(path);
    if (path == 'reports/me/') return {'linked': true, 'today': '2026-12-14'};
    if (path == 'expenses/balance/') return {'current_balance': '98.30'};
    if (path == 'expenses/transactions/?page=1') return {'results': []};
    if (path == 'payroll/runs/policy/') {
      return {
        'standard_daily_hours': 8,
        'standard_weekly_hours': 40,
        'overtime_multiplier': 1.5,
        'enable_overtime': true,
        'enable_shortfall_deduction': true,
        'enable_unpaid_leave_deduction': true,
      };
    }
    if (path == 'payroll/runs/?page=1') {
      return {
        'results': [
          {
            'name': 'December',
            'id': 'r',
            'period_start': '2026-12-01',
            'period_end': '2026-12-31',
            'status': status,
            'total_net': '345.67',
            'items_count': 2,
            'is_disbursed': status == 'LOCKED',
          },
        ],
      };
    }
    if (path == 'payroll/payslips/?page=1' || path == 'advances/?page=1') {
      return {
        'results': [
          {
            'id': 'a',
            'employee_name': 'Person One',
            'employee_code': 'X',
            'status': status,
            'net_salary': '456.78',
            'amount': '12.34',
            'period': 'December',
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
  late FinanceApi api;
  setUp(() => api = FinanceApi());
  Future<void> open(WidgetTester t, List<String> grants) async {
    await t.pumpWidget(
      MaterialApp(
        home: FinancePage(
          user: user(grants),
          api: api,
          expired: () => fail('expired'),
          changed: () {},
          onExit: () {},
        ),
      ),
    );
    await t.pumpAndSettle();
  }

  Future<void> tap(WidgetTester t, String text) async {
    final target = find.text(text).last;
    await t.ensureVisible(target);
    await t.pumpAndSettle();
    await t.tap(target);
    await t.pumpAndSettle();
  }

  test('no financial access by default', () {
    expect(FinanceSection.available(user([])), isEmpty);
  });
  testWidgets('own payslips never load company runs', (t) async {
    await open(t, ['payroll.view_own']);
    expect(api.reads, ['payroll/payslips/?page=1']);
    expect(find.textContaining('456.78'), findsOneWidget);
  });
  testWidgets('approval requires confirmation and reloads server state', (
    t,
  ) async {
    await open(t, ['payroll.view', 'payroll.approve']);
    await tap(t, 'December');
    await tap(t, 'Approve');
    expect(api.writes, isEmpty);
    await tap(t, 'Confirm');
    expect(api.writes, ['payroll/runs/r/approve/']);
    expect(find.textContaining('APPROVED'), findsOneWidget);
  });
  testWidgets('paid salaries cannot be disbursed again', (t) async {
    api.status = 'LOCKED';
    await open(t, ['payroll.view', 'payroll.approve', 'payroll.calculate']);
    await tap(t, 'December');
    expect(find.text('Disburse'), findsNothing);
    expect(find.text('Calculate'), findsNothing);
  });
  testWidgets('policy preview is separate from saved data', (t) async {
    await open(t, ['payroll.view', 'payroll.calculate']);
    await tap(t, 'Payroll');
    await tap(t, 'Payroll policy');
    expect(find.textContaining('29125.00'), findsOneWidget);
    await t.drag(find.byType(ListView), const Offset(0, -400));
    await t.pumpAndSettle();
    await tap(t, 'Edit policy');
    await t.enterText(find.byKey(const ValueKey('overtime_multiplier')), '2');
    await t.pumpAndSettle();
    expect(find.textContaining('29250.00'), findsOneWidget);
    expect(api.writes, isEmpty);
  });
  testWidgets('cash uses exact decimal strings and business date', (t) async {
    await open(t, ['expense.view', 'expense.create']);
    expect(find.text('INR 98.30'), findsOneWidget);
    await tap(t, 'Add transaction');
    final amount = find.byKey(const ValueKey('amount'));
    await t.enterText(amount, '1.234');
    await tap(t, 'Review');
    expect(find.textContaining('up to 2 decimals'), findsOneWidget);
    await t.enterText(amount, '10.20');
    await t.enterText(find.byKey(const ValueKey('description')), 'Travel');
    await tap(t, 'Review');
    expect(api.writes, isEmpty);
    await tap(t, 'Confirm');
    expect(api.writes, ['expenses/transactions/']);
    expect(api.payload!['amount'], '10.20');
    expect(api.payload!['date'], '2026-12-14');
  });
  testWidgets('pending advance can be rejected but not disbursed', (t) async {
    api.status = 'PENDING';
    await open(t, ['advance.view', 'advance.approve']);
    await tap(t, 'Person One · X');
    expect(find.text('Disburse'), findsNothing);
    await tap(t, 'Reject');
    await tap(t, 'Confirm');
    expect(api.writes, ['advances/a/reject/']);
  });

  testWidgets('payment review does not write before final confirmation', (
    t,
  ) async {
    api.status = 'APPROVED';
    await open(t, ['payroll.view', 'payroll.approve']);
    await tap(t, 'December');
    await tap(t, 'Disburse');
    await tap(t, 'Review');
    expect(api.writes, isEmpty);
    await tap(t, 'Confirm');
    expect(api.writes, ['payroll/runs/r/disburse/']);
    expect(api.payload!['payment_mode'], 'BANK_TRANSFER');
    expect(api.payload!['payment_date'], '2026-12-14');
  });
}
