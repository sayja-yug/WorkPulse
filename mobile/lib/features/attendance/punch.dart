import 'dart:async';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:geolocator/geolocator.dart';
import 'package:image_picker/image_picker.dart';

import '../auth/session.dart';

class Punch {
  Punch({
    required this.day,
    required this.version,
    required this.out,
    this.employee,
    this.name,
    this.radius,
  });
  final String day, version;
  final bool out;
  final String? employee, name;
  final int? radius;
  String get label => out ? 'Check out' : 'Check in';
  Map<String, String> get headers => {
    'X-Attendance-Version': version,
    'X-Attendance-Day': day,
  };

  Future<String> send(
    AuthRepository api, {
    Position? position,
    Uint8List? photo,
  }) async {
    final Json result;
    if (employee != null) {
      result = await api.request(
        'attendance/punch-employee/',
        headers: headers,
        body: {'employee_id': employee, 'action': out ? 'OUT' : 'IN'},
      );
    } else {
      final fields = <String, dynamic>{
        if (position != null) ...{
          'latitude': position.latitude.toStringAsFixed(7),
          'longitude': position.longitude.toStringAsFixed(7),
          'accuracy': position.accuracy.toStringAsFixed(2),
        },
      };
      if (radius != null && position == null) {
        throw StateError('Location needed');
      }
      result = await api.request(
        'attendance/check-${out ? 'out' : 'in'}/',
        headers: headers,
        body: photo == null ? fields : null,
        upload: photo == null
            ? null
            : () => FormData.fromMap({
                ...fields,
                'selfie': MultipartFile.fromBytes(
                  photo,
                  filename: 'attendance.jpg',
                  contentType: DioMediaType('image', 'jpeg'),
                ),
              }),
      );
    }
    if (result[out ? 'check_out' : 'check_in'] == null) {
      throw const FormatException();
    }
    final latest = (result['punches'] as List?)?.lastOrNull;
    if (latest?['is_valid'] == false) {
      return 'Punch recorded outside the branch radius. Contact your manager for review.';
    }
    return out ? 'Check-out recorded.' : 'Check-in recorded.';
  }
}

class PunchDialog extends StatefulWidget {
  const PunchDialog({super.key, required this.punch, required this.api});
  final Punch punch;
  final AuthRepository api;
  @override
  State<PunchDialog> createState() => _PunchDialogState();
}

class _PunchDialogState extends State<PunchDialog> {
  Uint8List? photo;
  Position? position;
  String? problem;
  bool busy = false, settings = false, locationOff = false;
  Future<void> locate() async {
    setState(() {
      busy = true;
      problem = null;
      settings = false;
      locationOff = false;
      position = null;
    });
    try {
      if (!await Geolocator.isLocationServiceEnabled()) {
        locationOff = true;
        problem = 'Turn on location services, then try again.';
        return;
      }
      var permission = await Geolocator.checkPermission();
      if (permission == LocationPermission.denied) {
        permission = await Geolocator.requestPermission();
      }
      if (![
        LocationPermission.whileInUse,
        LocationPermission.always,
      ].contains(permission)) {
        settings = permission == LocationPermission.deniedForever;
        problem = 'Location access was denied. Allow it while using the app to attach GPS.';
        return;
      }
      final fix = await Geolocator.getCurrentPosition(
        locationSettings: const LocationSettings(
          accuracy: LocationAccuracy.high,
          timeLimit: Duration(seconds: 18),
        ),
      );
      if (fix.accuracy <= 0 || fix.accuracy > (widget.punch.radius ?? 200)) {
        problem =
            'GPS accuracy is low. Move near a window or outdoors and retry.';
        return;
      }
      position = fix;
    } catch (_) {
      problem = 'Could not get a GPS fix. Please retry.';
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> capture() async {
    setState(() {
      busy = true;
      problem = null;
    });
    try {
      final file = await ImagePicker().pickImage(
        source: ImageSource.camera,
        preferredCameraDevice: CameraDevice.front,
        maxWidth: 1024,
        maxHeight: 1024,
        imageQuality: 78,
        requestFullMetadata: false,
      );
      if (file != null) {
        try {
          photo = await file.readAsBytes();
        } finally {
          try {
            await File(file.path).delete();
          } on FileSystemException {
            /* Temporary camera cache may already be removed. */
          }
        }
      }
    } catch (_) {
      problem = 'Camera unavailable. Check camera access or continue without a selfie.';
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> submit() async {
    if (busy) return;
    if (position != null &&
        DateTime.now().difference(position!.timestamp) >
            const Duration(minutes: 2)) {
      setState(() {
        position = null;
        problem = 'Location expired. Refresh GPS before confirming.';
      });
      return;
    }
    setState(() => busy = true);
    Object result;
    try {
      result = await widget.punch.send(
        widget.api,
        position: position,
        photo: photo,
      );
    } on SessionExpired catch (e) {
      result = e;
    } on DioException catch (e) {
      result = switch (e.response?.statusCode) {
        409 =>
          'Attendance changed. Check the refreshed status before trying again.',
        400 || 403 || 404 => 'Punch declined. Check your company, permissions and attendance details.',
        _ => 'Could not confirm the punch. Check the refreshed record before retrying.',
      };
    } catch (_) {
      result = 'Unable to confirm the punch. Review your attendance before retrying.';
    }
    if (mounted) Navigator.pop(context, result);
  }

  @override
  Widget build(BuildContext context) {
    final p = widget.punch;
    return PopScope(
      canPop: !busy,
      child: AlertDialog(
        scrollable: true,
        title: Text(p.label),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          spacing: 10,
          children: [
            if (p.employee != null)
              Text('Record this punch for ${p.name}?')
            else ...[
              Text(
                p.radius == null
                    ? 'You can attach your current location and a selfie.'
                    : 'This branch has a ${p.radius} m radius. Attach your location for verification.',
              ),
              OutlinedButton.icon(
                onPressed: busy ? null : locate,
                icon: const Icon(Icons.my_location),
                label: Text(
                  position == null
                      ? 'Get location'
                      : 'Refresh · ±${position!.accuracy.ceil()} m',
                ),
              ),
              if (settings || locationOff)
                TextButton(
                  onPressed: busy
                      ? null
                      : () {
                          if (locationOff) {
                            Geolocator.openLocationSettings();
                          } else {
                            Geolocator.openAppSettings();
                          }
                        },
                  child: const Text('Open settings'),
                ),
              if (position != null && p.radius == null)
                TextButton(
                  onPressed: busy
                      ? null
                      : () => setState(() => position = null),
                  child: const Text('Remove location'),
                ),
              if (photo != null) ...[
                Image.memory(photo!, height: 112, fit: BoxFit.contain),
                TextButton(
                  onPressed: busy ? null : () => setState(() => photo = null),
                  child: const Text('Remove selfie'),
                ),
              ],
              OutlinedButton.icon(
                onPressed: busy ? null : capture,
                icon: const Icon(Icons.camera_alt_outlined),
                label: Text(
                  photo == null ? 'Add selfie (optional)' : 'Retake selfie',
                ),
              ),
              const Text(
                'Only the attached details will be sent with this punch.',
              ),
            ],
            if (problem != null)
              Text(
                problem!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            if (busy) const LinearProgressIndicator(),
          ],
        ),
        actions: [
          TextButton(
            onPressed: busy ? null : () => Navigator.pop(context),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: busy || (p.radius != null && position == null)
                ? null
                : submit,
            child: Text('Confirm ${p.label.toLowerCase()}'),
          ),
        ],
      ),
    );
  }
}
