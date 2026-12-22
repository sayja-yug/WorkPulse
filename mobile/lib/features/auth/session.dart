import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../companies/directory.dart';

typedef Json = Map<String, dynamic>;

class Session {
  Session(Json data, {this.legacyServer = false})
    : superuser = data['user']['is_superuser'] == true,
      primaryRole = data['user']['role'] as String? ?? '',
      currency =
          (data['businesses'] as List)
                  .where((b) => b['id'] == data['active_business_id'])
                  .firstOrNull?['currency']
              as String? ??
          'INR',
      email = data['user']['email'] as String,
      name = data['user']['full_name'] as String? ?? '',
      companies = Company.parse({'success': true, 'data': data['businesses']}),
      businessId = data['active_business_id'] as String?,
      roles = List<String>.from(data['roles']),
      permissions = Set<String>.from(data['permissions']),
      platform =
          data['user']['is_superuser'] == true ||
          const [
            'SUPER_ADMIN',
            'SUPPORT_ADMIN',
            'BILLING_ADMIN',
          ].contains(data['user']['role']);
  final String email, name, currency;
  final String? businessId;
  final List<Company> companies;
  final List<String> roles;
  final Set<String> permissions;
  final bool platform, superuser, legacyServer;
  bool get canCreateCompany =>
      superuser || (current != null && roles.contains('BUSINESS_OWNER'));
  bool get canCreateRole =>
      current != null &&
      canCreateCompany &&
      supports('role.create') &&
      supports('role.view');
  bool get canToggleTenant => superuser && !legacyServer;
  // Preserve the server's actual grants. Hide only actions that rely on newer APIs.
  bool supports(String grant) =>
      permissions.contains(grant) &&
      (!legacyServer ||
          !const {
            'subscription.view',
            'employee.create',
            'employee.update',
            'employee.transfer',
            'employee.deactivate',
            'leave.approve',
            'leave.reject',
            'advance.approve',
            'payroll.approve',
            'payroll.calculate',
            'role.assign',
          }.contains(grant));
  final String primaryRole;
  bool get billingAccess =>
      platform &&
      (superuser || ['SUPER_ADMIN', 'BILLING_ADMIN'].contains(primaryRole));
  Company? get current =>
      companies.where((c) => c.id == businessId).firstOrNull;
}

class Credentials {
  Credentials(Json json, this.business)
    : access = json['access'] as String,
      refresh = json['refresh'] as String {
    if (access.isEmpty || refresh.isEmpty) throw const FormatException();
  }
  final String access, refresh;
  final String? business;
  Json get json => {'access': access, 'refresh': refresh, 'business': business};
}

abstract interface class Vault {
  Future<String?> read();
  Future<void> save(String? value);
}

class SecureVault implements Vault {
  SecureVault(this.key);
  final String key;
  static const storage = FlutterSecureStorage();
  @override
  Future<String?> read() => storage.read(key: key);
  @override
  Future<void> save(String? value) => value == null
      ? storage.delete(key: key)
      : storage.write(key: key, value: value);
}

final authProvider = Provider((ref) {
  final api = newApiClient();
  ref.onDispose(() => api.close(force: true));
  return AuthRepository(api, SecureVault('session.v1.${api.options.baseUrl}'));
});

class SessionExpired implements Exception {}

class AuthRepository {
  AuthRepository(this.api, this.vault);
  final Dio api;
  final Vault vault;
  Credentials? _tokens;
  // A token rotation keeps the workspace. Sign-in, logout and company changes do not.
  int _workspace = 0;
  Future<void>? _refreshing;
  bool get signedIn => _tokens != null;

  Future<void> _store(Credentials? next, {bool rotation = false}) async {
    if (!rotation) _workspace++;
    await vault.save(next == null ? null : jsonEncode(next.json));
    _tokens = next;
  }

  Future<Session?> restore() async {
    final saved = await vault.read();
    if (saved == null) return null;
    try {
      final json = jsonDecode(saved) as Json;
      _tokens = Credentials(json, json['business'] as String?);
    } catch (_) {
      await _store(null);
      throw SessionExpired();
    }
    return profile();
  }

  Future<Session> login(String email, String password, String? business) async {
    final result = await api.post(
      'auth/login/',
      data: {
        'email': email.trim().toLowerCase(),
        'password': password,
        'business_id': ?business,
      },
    );
    final data = result.data['data'] as Json;
    await _store(
      Credentials(data, business ?? data['active_business_id'] as String?),
    );
    return profile();
  }

  Future<void> _rotate(Credentials old) async {
    try {
      final response = await api.post(
        'auth/token/refresh/',
        data: {'refresh': old.refresh},
      );
      if (_tokens != old) throw SessionExpired();
      await _store(
        Credentials(response.data as Json, old.business),
        rotation: true,
      );
    } on DioException catch (e) {
      if (![400, 401, 403].contains(e.response?.statusCode)) rethrow;
      if (_tokens == old) await _store(null);
      throw SessionExpired();
    }
  }

  // Share refresh and retry only requests explicitly rejected as unauthorized.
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
    final workspace = _workspace;
    final initial = _tokens;
    if (initial == null) throw SessionExpired();
    for (var attempt = 0; attempt < 2; attempt++) {
      final current = _tokens;
      if (_workspace != workspace ||
          current == null ||
          current.business != initial.business) {
        throw SessionExpired();
      }
      try {
        final response = await api.request(
          path,
          data: logout ? {'refresh': current.refresh} : upload?.call() ?? body,
          options: Options(
            responseType: download ? ResponseType.bytes : ResponseType.json,
            method: delete
                ? 'DELETE'
                : patch
                ? 'PATCH'
                : body == null && upload == null && !logout
                ? 'GET'
                : 'POST',
            headers: {
              ...headers,
              'Authorization': 'Bearer ${current.access}',
              if (current.business != null) 'X-Business-ID': current.business,
            },
          ),
        );
        if (_workspace != workspace) throw SessionExpired();
        if (delete && response.statusCode == 204) return {};
        final result = response.data;
        if (download) return {'bytes': result};
        if (result is List) return {'results': result};
        if (result is! Json) throw const FormatException();
        final data = result['data'] ?? result;
        return data is List ? {'results': data} : data as Json;
      } on DioException catch (e) {
        if (_workspace != workspace) throw SessionExpired();
        if (e.response?.statusCode != 401) rethrow;
        if (attempt == 1) {
          if (_tokens == current) await _store(null);
          throw SessionExpired();
        }
        if (_tokens == current) {
          await (_refreshing ??= _rotate(current).whenComplete(() {
            _refreshing = null;
          }));
        }
      }
    }
    throw SessionExpired();
  }

  Future<Session> profile() async {
    final response = await request('auth/me/?include=session');
    final data = Session(
      response,
      legacyServer: (response['mobile_api_version'] as int? ?? 0) < 1,
    );
    final current = _tokens!;
    if (data.businessId != current.business) {
      await _store(Credentials(current.json, data.businessId));
    }
    return data;
  }

  Future<Session> switchTo(String id) async {
    final data = await request(
      'auth/me/switch-business/',
      body: {'business_id': id},
    );
    if (data['business_id'] != id) throw const FormatException();
    await _store(Credentials(_tokens!.json, id));
    return profile();
  }

  Future<void> logout() async {
    try {
      if (signedIn) await request('auth/logout/', logout: true);
    } on DioException {
      // Local sign-out must work without a network connection.
    } on SessionExpired {
      // Invalidated refresh token already cleared.
    } finally {
      await _store(null);
    }
  }
}
