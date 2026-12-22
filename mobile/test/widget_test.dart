import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:workpulse_mobile/features/companies/picker.dart';
import 'package:workpulse_mobile/features/companies/directory.dart';

void main() {
  test('base URL and Django company response', () {
    expect(
      apiBase('https://example.org/api/v1/'),
      'https://example.org/api/v1/',
    );
    expect(apiBase('https://example.org'), 'https://example.org/api/v1/');
    expect(() => apiBase('/api/v1'), throwsFormatException);
    expect(() => Company.parse({'success': false}), throwsFormatException);
    expect(
      Company.parse({
        'success': true,
        'data': [
          {'id': 'a', 'name': 'Fir', 'city': null},
        ],
      }).single.city,
      '',
    );
  });

  testWidgets('search by city, select and clear on small screens', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(320, 640);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          companiesProvider.overrideWith(
            (_) async => const [
              Company('1', 'Pine', 'Pune'),
              Company('2', 'Oak', 'Delhi'),
            ],
          ),
        ],
        child: MaterialApp(home: CompanyPicker(onContinue: (_) {})),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('WorkPulse'), findsOneWidget);
    expect(find.text('Arboris Group'), findsOneWidget);
    await tester.enterText(find.byType(TextField), 'xyz');
    await tester.pump();
    expect(find.textContaining('No matches'), findsOneWidget);
    await tester.enterText(find.byType(TextField), 'pUnE');
    await tester.pump();
    expect(find.text('Oak'), findsNothing);
    await tester.tap(find.text('Pine'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Selected company'), findsOneWidget);
    await tester.tap(find.byTooltip('Clear selection'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Selected company'), findsNothing);
  });

  testWidgets('retry after a failed request and show empty state', (
    tester,
  ) async {
    var calls = 0;
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          companiesProvider.overrideWith((_) async {
            if (++calls == 1) throw Exception('offline');
            return <Company>[];
          }),
        ],
        child: MaterialApp(home: CompanyPicker(onContinue: (_) {})),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.textContaining('Could not load'), findsOneWidget);
    await tester.tap(find.text('Try again'));
    await tester.pumpAndSettle();
    expect(find.textContaining('No active'), findsOneWidget);
  });
}
