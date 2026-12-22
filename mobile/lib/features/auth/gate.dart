import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../brand.dart';
import '../admin/admin.dart';
import '../companies/create.dart';
import '../companies/directory.dart';
import '../companies/picker.dart';
import 'session.dart';
import '../dashboard/home.dart';

class AuthGate extends ConsumerStatefulWidget {
  const AuthGate({super.key});
  @override
  ConsumerState<AuthGate> createState() => _AuthGateState();
}

class _AuthGateState extends ConsumerState<AuthGate> {
  late final auth = ref.read(authProvider);
  Session? session;
  Company? company;
  String? problem;
  bool busy = false, form = false, recover = false;

  @override
  void initState() {
    super.initState();
    run(auth.restore, restoring: true);
  }

  Future<void> run(
    Future<Session?> Function() task, {
    bool restoring = false,
  }) async {
    if (busy) return;
    FocusManager.instance.primaryFocus?.unfocus();
    setState(() {
      busy = true;
      problem = null;
    });
    try {
      session = await task();
      recover = false;
      form = false;
      company = null;
    } on SessionExpired {
      session = null;
      form = true;
      recover = false;
      problem = 'Your session expired. Please sign in again.';
    } catch (e) {
      final code = e is DioException ? e.response?.statusCode : null;
      recover = restoring || auth.signedIn || session != null;
      if (recover) session = null;
      problem = switch (code) {
        400 || 401 || 403 => 'Check your email, password and company access.',
        429 => 'Too many attempts. Please wait before trying again.',
        _ => 'Could not connect to your workspace. Check your connection and try again.',
      };
    } finally {
      if (mounted) {
        setState(() {
          busy = false;
        });
      }
    }
  }

  Future<void> addRole(Session user) async {
    final saved = await createRole(context, auth, user);
    if (!mounted) return;
    if (saved == false) {
      await run(auth.restore, restoring: true);
    } else if (saved == true) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Role created for ${user.current!.name}')),
      );
      await run(auth.restore, restoring: true);
    }
  }

  Future<void> addCompany() async {
    final id = await showDialog<String>(
      context: context,
      barrierDismissible: false,
      builder: (_) => CompanyDialog(api: auth),
    );
    if (!mounted || id == null) return;
    if (id.isEmpty) return run(auth.restore, restoring: true);
    ref.invalidate(companiesProvider);
    await run(() => auth.switchTo(id));
    final user = session;
    if (mounted &&
        user != null &&
        user.businessId == id &&
        user.canCreateRole) {
      await addRole(user);
    }
  }

  void logout() => run(() async {
    await auth.logout();
    if (mounted) ref.invalidate(companiesProvider);
    return null;
  });

  @override
  Widget build(BuildContext context) {
    final user = session;
    if (form && !recover && user == null) {
      return SignIn(
        company: company,
        busy: busy,
        error: problem,
        back: () => setState(() {
          form = false;
          problem = null;
        }),
        submit: (email, password) =>
            run(() => auth.login(email, password, company?.id)),
      );
    }
    if (busy) return const WorkspaceLoading();
    if (recover) {
      return WorkspaceFrame(
        children: [
          Text(problem!),
          FilledButton(
            onPressed: () => run(auth.restore, restoring: true),
            child: const Text('Retry session'),
          ),
          TextButton(onPressed: logout, child: const Text('Sign out')),
        ],
      );
    }
    if (user == null) {
      return CompanyPicker(
        onContinue: (choice) => setState(() {
          company = choice;
          form = true;
        }),
      );
    }
    return Dashboard(
      key: ObjectKey(user),
      session: user,
      auth: auth,
      onExpired: () => run(auth.restore, restoring: true),
      account: WorkspaceFrame(
        children: [
          const Text(
            'SIGNED IN',
            style: TextStyle(
              fontSize: 12,
              letterSpacing: 2,
              fontWeight: FontWeight.bold,
            ),
          ),
          Text(
            user.name.isEmpty ? user.email : user.name,
            style: Theme.of(context).textTheme.headlineMedium,
          ),
          if (user.name.isNotEmpty) Text(user.email),
          Text(
            'Server · ${Uri.parse(auth.api.options.baseUrl).host}',
            style: Theme.of(context).textTheme.bodySmall,
          ),
          if (user.platform) const Text('Platform administration'),
          if (user.canCreateCompany)
            FilledButton.icon(
              onPressed: addCompany,
              icon: const Icon(Icons.add_business),
              label: const Text('Create company'),
            ),
          if (!user.platform && user.current == null)
            const Text(
              'No active company membership. Contact your administrator.',
            ),
          if (user.current != null) ...[
            Text(
              user.current!.name,
              style: Theme.of(context).textTheme.titleLarge,
            ),
            if (user.roles.isNotEmpty)
              Text(
                user.roles.map((role) => role.replaceAll('_', ' ')).join(' · '),
              ),
            if (user.canCreateRole)
              OutlinedButton.icon(
                onPressed: () => addRole(user),
                icon: const Icon(Icons.admin_panel_settings_outlined),
                label: const Text('Create role'),
              ),
            if (user.companies.length > 1) ...[
              const Divider(),
              const Text('Switch company'),
              for (final c in user.companies)
                ListTile(
                  key: ValueKey(c.id),
                  title: Text(c.name),
                  subtitle: c.city.isEmpty ? null : Text(c.city),
                  trailing: Icon(
                    c.id == user.businessId
                        ? Icons.check_circle
                        : Icons.chevron_right,
                  ),
                  onTap: c.id == user.businessId
                      ? null
                      : () => run(() => auth.switchTo(c.id)),
                ),
            ],
          ],
          OutlinedButton.icon(
            onPressed: logout,
            icon: const Icon(Icons.logout),
            label: const Text('Sign out'),
          ),
        ],
      ),
    );
  }
}

class WorkspaceFrame extends StatelessWidget {
  const WorkspaceFrame({super.key, required this.children});
  final List<Widget> children;
  @override
  Widget build(BuildContext context) => Scaffold(
    body: SafeArea(
      child: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(24),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 440),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              spacing: 16,
              children: [
                const BrandHeader(),
                const SizedBox(height: 6),
                ...children,
              ],
            ),
          ),
        ),
      ),
    ),
  );
}

class SignIn extends StatefulWidget {
  const SignIn({
    super.key,
    required this.company,
    required this.busy,
    required this.error,
    required this.submit,
    required this.back,
  });
  final Company? company;
  final bool busy;
  final String? error;
  final void Function(String, String) submit;
  final VoidCallback back;
  @override
  State<SignIn> createState() => _SignInState();
}

class _SignInState extends State<SignIn> {
  final key = GlobalKey<FormState>();
  final email = TextEditingController(), password = TextEditingController();
  bool hidden = true;
  @override
  void dispose() {
    email.dispose();
    password.dispose();
    super.dispose();
  }

  void send() {
    if (!widget.busy && key.currentState!.validate()) {
      widget.submit(email.text, password.text);
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: false,
    onPopInvokedWithResult: (popped, result) {
      if (!popped && !widget.busy) widget.back();
    },
    child: WorkspaceFrame(
      children: [
        const Text(
          'Sign in',
          style: TextStyle(
            fontSize: 34,
            fontWeight: FontWeight.bold,
            letterSpacing: -1,
          ),
        ),
        Text(
          widget.company?.name ?? 'Use your work email to find your workspace.',
          style: Theme.of(context).textTheme.titleMedium,
        ),
        Form(
          key: key,
          child: AutofillGroup(
            child: Column(
              spacing: 18,
              children: [
                TextFormField(
                  controller: email,
                  enabled: !widget.busy,
                  keyboardType: TextInputType.emailAddress,
                  autocorrect: false,
                  autofillHints: const [AutofillHints.username],
                  textInputAction: TextInputAction.next,
                  decoration: const InputDecoration(
                    labelText: 'Work email',
                    prefixIcon: Icon(Icons.mail_outline),
                  ),
                  validator: (v) =>
                      RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(v!.trim())
                      ? null
                      : 'Enter a valid email address.',
                ),
                TextFormField(
                  controller: password,
                  enabled: !widget.busy,
                  obscureText: hidden,
                  enableSuggestions: false,
                  autocorrect: false,
                  autofillHints: const [AutofillHints.password],
                  onFieldSubmitted: (_) => send(),
                  decoration: InputDecoration(
                    labelText: 'Password',
                    prefixIcon: const Icon(Icons.lock_outline),
                    suffixIcon: IconButton(
                      tooltip: hidden ? 'Show password' : 'Hide password',
                      onPressed: () => setState(() => hidden = !hidden),
                      icon: Icon(
                        hidden
                            ? Icons.visibility_outlined
                            : Icons.visibility_off_outlined,
                      ),
                    ),
                  ),
                  validator: (v) => v!.isEmpty ? 'Enter your password.' : null,
                ),
              ],
            ),
          ),
        ),
        if (widget.error != null)
          Semantics(
            liveRegion: true,
            child: Text(
              widget.error!,
              style: TextStyle(color: Theme.of(context).colorScheme.error),
            ),
          ),
        FilledButton(
          style: FilledButton.styleFrom(minimumSize: const Size(0, 52)),
          onPressed: widget.busy ? null : send,
          child: Text(widget.busy ? 'Signing in…' : 'Sign in'),
        ),
        TextButton(
          onPressed: widget.busy ? null : widget.back,
          child: const Text('Back to companies'),
        ),
      ],
    ),
  );
}
