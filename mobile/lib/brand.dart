import 'package:flutter/material.dart';

class BrandHeader extends StatelessWidget {
  const BrandHeader({super.key, this.action});
  final Widget? action;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      ClipRRect(
        borderRadius: BorderRadius.circular(14),
        child: Image.asset(
          'assets/workpulse.png',
          width: 48,
          height: 48,
          excludeFromSemantics: true,
        ),
      ),
      const SizedBox(width: 12),
      const Expanded(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'WorkPulse',
              style: TextStyle(
                fontSize: 22,
                fontWeight: FontWeight.w800,
                letterSpacing: -0.7,
                height: 1.15,
              ),
            ),
            SizedBox(height: 3),
            Text(
              'Arboris Group',
              style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w600,
                letterSpacing: 0.8,
                color: Color(0xff53685b),
              ),
            ),
          ],
        ),
      ),
      ?action,
    ],
  );
}

class WorkspaceLoading extends StatelessWidget {
  const WorkspaceLoading({super.key});

  @override
  Widget build(BuildContext context) => Scaffold(
    backgroundColor: const Color(0xff163b2c),
    body: Center(
      child: Stack(
        alignment: Alignment.center,
        children: [
          Image.asset(
            'assets/workpulse.png',
            width: 164,
            height: 164,
            semanticLabel: 'WorkPulse',
          ),
          const Positioned(
            bottom: 8,
            child: SizedBox(
              width: 80,
              child: LinearProgressIndicator(
                semanticsLabel: 'Loading workspace',
                color: Color(0xffebc276),
                backgroundColor: Colors.white24,
                minHeight: 3,
              ),
            ),
          ),
        ],
      ),
    ),
  );
}
