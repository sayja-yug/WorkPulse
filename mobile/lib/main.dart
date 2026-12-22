import 'package:timezone/data/latest.dart' as tz;
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'features/auth/gate.dart';

void main() {
  tz.initializeTimeZones();
  runApp(const ProviderScope(child: ArborisApp()));
}

class ArborisApp extends StatelessWidget {
  const ArborisApp({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(
    title: 'WorkPulse',
    debugShowCheckedModeBanner: false,
    theme: ThemeData(
      colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xff163b2c))
          .copyWith(
            primary: const Color(0xff163b2c),
            surface: Colors.white,
            onSurface: const Color(0xff163b2c),
          ),
      scaffoldBackgroundColor: const Color(0xfff8f7f2),
      inputDecorationTheme: InputDecorationTheme(
        filled: true,
        fillColor: Colors.white,
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(16)),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(16),
          borderSide: const BorderSide(color: Color(0xffe1e5da)),
        ),
      ),
    ),
    home: const AuthGate(),
  );
}
