import 'dart:async';

import 'package:flutter/material.dart';
import 'package:geolocator/geolocator.dart';
import 'package:intl/intl.dart';
import 'package:timezone/timezone.dart' as tz;

// Read service and authorization status only. A fix requires a user action
// inside the punch dialog.
Future<String> gpsStatus() async {
  try {
    if (!await Geolocator.isLocationServiceEnabled()) return 'Location off';
    return switch (await Geolocator.checkPermission()) {
      LocationPermission.always ||
      LocationPermission.whileInUse => 'Location enabled',
      LocationPermission.deniedForever => 'Access blocked in settings',
      LocationPermission.denied => 'Access needed to attach',
      _ => 'Status unavailable',
    };
  } catch (_) {
    return 'Status unavailable';
  }
}

class ShiftClock extends StatefulWidget {
  const ShiftClock({super.key, required this.zoneName, this.started, this.now});
  final String? zoneName;
  final DateTime? started;
  final DateTime Function()? now;

  @override
  State<ShiftClock> createState() => _ShiftClockState();
}

class _ShiftClockState extends State<ShiftClock> with WidgetsBindingObserver {
  Timer? ticker;
  final clock = DateFormat.Hms();
  final date = DateFormat('EEE, d MMM');
  final digits = NumberFormat('00');

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    start();
  }

  void start() {
    ticker?.cancel();
    ticker = Timer.periodic(const Duration(seconds: 1), (_) => setState(() {}));
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) {
      start();
      setState(() {});
    } else {
      ticker?.cancel();
    }
  }

  @override
  void dispose() {
    ticker?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  String elapsed(Duration duration) {
    if (duration.isNegative) return 'Check device time';
    return [
      duration.inHours,
      duration.inMinutes % 60,
      duration.inSeconds % 60,
    ].map(digits.format).join(':');
  }

  @override
  Widget build(BuildContext context) {
    final now = (widget.now ?? DateTime.now)().toUtc();
    final zone = tz.timeZoneDatabase.locations[widget.zoneName];
    final local = zone == null ? now : tz.TZDateTime.from(now, zone);
    final started = widget.started;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        FittedBox(
          fit: BoxFit.scaleDown,
          child: Text(
            clock.format(local),
            style: const TextStyle(
              fontSize: 44,
              height: 1.18,
              fontWeight: FontWeight.bold,
              fontFeatures: [FontFeature.tabularFigures()],
              color: Colors.white,
            ),
          ),
        ),
        Text(
          '${date.format(local)}  ·  ${zone?.name ?? "UTC"}',
          style: const TextStyle(color: Color(0xffd8e7d9)),
        ),
        if (started != null)
          Padding(
            padding: const EdgeInsets.only(top: 12),
            child: Wrap(
              spacing: 10,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                const Text(
                  'Time since check-in',
                  style: TextStyle(color: Colors.white),
                ),
                Text(
                  elapsed(now.difference(started)),
                  style: const TextStyle(
                    fontSize: 18,
                    fontWeight: FontWeight.bold,
                    fontFeatures: [FontFeature.tabularFigures()],
                    color: Color(0xffebc276),
                  ),
                ),
              ],
            ),
          ),
      ],
    );
  }
}
