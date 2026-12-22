import 'package:flutter/material.dart';

import '../auth/session.dart';
import '../people/access.dart' show problem;

class CompanyDialog extends StatefulWidget {
  const CompanyDialog({super.key, required this.api});
  final AuthRepository api;
  @override
  State<CompanyDialog> createState() => _CompanyDialogState();
}

class _CompanyDialogState extends State<CompanyDialog> {
  final form = GlobalKey<FormState>();
  String name = '', email = '', city = '';
  String? error;
  bool saving = false;

  Future<void> submit() async {
    if (saving || !form.currentState!.validate()) return;
    setState(() {
      saving = true;
      error = null;
    });
    try {
      final result = await widget.api.request(
        'businesses/',
        body: {'name': name, 'email': email, 'city': city, 'currency': 'INR'},
      );
      final id = result['id'] as String;
      if (id.isEmpty) throw const FormatException();
      if (mounted) Navigator.pop(context, id);
    } on SessionExpired {
      if (mounted) Navigator.pop(context, '');
    } catch (e) {
      if (mounted) {
        setState(() {
          saving = false;
          error = problem(e);
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !saving,
    child: AlertDialog(
      scrollable: true,
      title: const Text('Create company'),
      content: Form(
        key: form,
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text(
              'You will be the owner. Next, choose permissions for your first custom role.',
            ),
            TextFormField(
              enabled: !saving,
              maxLength: 255,
              decoration: const InputDecoration(labelText: 'Company name'),
              onChanged: (v) => name = v.trim(),
              validator: (v) => name.isEmpty ? 'Enter a company name' : null,
            ),
            TextFormField(
              enabled: !saving,
              keyboardType: TextInputType.emailAddress,
              maxLength: 254,
              decoration: const InputDecoration(labelText: 'Email (optional)'),
              onChanged: (v) => email = v.trim(),
              validator: (v) =>
                  email.isEmpty ||
                      RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(email)
                  ? null
                  : 'Check the email address',
            ),
            TextFormField(
              enabled: !saving,
              maxLength: 100,
              decoration: const InputDecoration(labelText: 'City (optional)'),
              onChanged: (v) => city = v.trim(),
            ),
            if (error != null)
              Text(
                error!,
                style: TextStyle(color: Theme.of(context).colorScheme.error),
              ),
            if (saving) const LinearProgressIndicator(),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: saving ? null : () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        FilledButton(
          onPressed: saving ? null : submit,
          child: const Text('Create & set up roles'),
        ),
      ],
    ),
  );
}
