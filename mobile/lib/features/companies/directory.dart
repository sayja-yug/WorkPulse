import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

const configuredUrl = String.fromEnvironment('API_BASE_URL');

String apiBase(String value) {
  final uri = Uri.tryParse(value.trim());
  if (uri == null ||
      uri.host.isEmpty ||
      uri.userInfo.isNotEmpty ||
      uri.hasQuery ||
      uri.hasFragment ||
      !(uri.scheme == 'https' ||
          (kDebugMode &&
              uri.scheme == 'http' &&
              const {
                '127.0.0.1',
                'localhost',
                '::1',
                '10.0.2.2',
              }.contains(uri.host))) ||
      !['', '/', '/api/v1', '/api/v1/'].contains(uri.path)) {
    throw const FormatException('Invalid API_BASE_URL');
  }
  return uri.replace(path: '/api/v1/').toString();
}

class Company {
  const Company(this.id, this.name, this.city);
  final String id, name, city;

  static List<Company> parse(Object? body) {
    if (body case {'success': true, 'data': List rows}) {
      return rows.map((row) {
        if (row case {'id': String id, 'name': String name}
            when id.isNotEmpty && name.trim().isNotEmpty) {
          return Company(
            id,
            name.trim(),
            (row['city'] as String? ?? '').trim(),
          );
        }
        throw const FormatException('Invalid company');
      }).toList();
    }
    throw const FormatException('Invalid directory');
  }
}

Dio newApiClient() {
  final base = apiBase(
    configuredUrl.isEmpty && kDebugMode
        ? 'http://127.0.0.1:8000'
        : configuredUrl,
  );
  return Dio(
    BaseOptions(
      baseUrl: base,
      followRedirects: false,
      connectTimeout: const Duration(seconds: 10),
      // A sleeping Render service can take longer than a normal request.
      receiveTimeout: Duration(
        seconds: Uri.parse(base).host.endsWith('.onrender.com') ? 90 : 15,
      ),
    ),
  );
}

final companiesProvider = FutureProvider<List<Company>>((ref) async {
  final client = newApiClient();
  ref.onDispose(() => client.close(force: true));
  final response = await client.get<Object?>('businesses/public-list/');
  return Company.parse(response.data);
}, retry: (_, _) => null);
