part of 'admin.dart';

Future<bool?> createRole(
  BuildContext context,
  AuthRepository api,
  Session user,
) => showDialog<bool>(
  context: context,
  barrierDismissible: false,
  builder: (_) => _Permissions(api: api, user: user),
);

class _Permissions extends StatefulWidget {
  const _Permissions({
    required this.api,
    required this.user,
    this.member,
    this.role,
  });
  final AuthRepository api;
  final Session user;
  final Json? member, role;
  @override
  State<_Permissions> createState() => _PermissionsState();
}

class _PermissionsState extends State<_Permissions> {
  final form = GlobalKey<FormState>();
  late final original = Set<String>.from(widget.member?['permissions'] ?? []);
  late final selected = {...original};
  final choices = <String, Json>{};
  bool busy = true, saving = false, review = false;
  String name = '', code = '', filter = '';
  String? error;
  bool get creating => widget.member == null && widget.role == null;
  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load() async {
    setState(() {
      busy = true;
      error = null;
      choices.clear();
    });
    try {
      if (widget.role != null) {
        final detail = await widget.api.request(
          "auth/roles/${widget.role!['id']}/",
        );
        for (final item in detail['permissions']) {
          choices[item['code']] = item;
        }
      } else if (widget.user.permissions.contains('role.view')) {
        int page = 1;
        while (mounted) {
          final result = await widget.api.request(
            'auth/permissions/?page=${page++}',
          );
          for (final item in _rows(result)) {
            if (widget.user.permissions.contains(item['code'])) {
              choices[item['code']] = item;
            }
          }
          if (result['next'] == null) break;
        }
      } else {
        for (final permission in widget.user.permissions) {
          choices[permission] = {'code': permission};
        }
      }
    } on SessionExpired {
      if (mounted) Navigator.pop(context, false);
    } catch (e) {
      choices.clear();
      error = problem(e);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> submit() async {
    if (saving || busy || widget.role != null) return;
    if (!review) {
      if (!form.currentState!.validate()) return;
      setState(() {
        review = true;
        filter = '';
        error = null;
      });
      return;
    }
    setState(() => saving = true);
    try {
      if (creating) {
        await widget.api.request(
          'auth/roles/create/',
          body: {
            'name': name,
            'code': code,
            'permission_ids': [for (final key in selected) choices[key]!['id']],
          },
        );
      } else {
        await widget.api.request(
          'auth/member-grants/',
          patch: true,
          body: {
            'user_id': widget.member!['id'],
            'permissions': selected.toList()..sort(),
          },
        );
      }
      if (mounted) Navigator.pop(context, true);
    } on SessionExpired {
      if (mounted) Navigator.pop(context, false);
    } catch (e) {
      if (mounted) {
        setState(() {
          error = problem(e);
          saving = false;
          review = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final keys =
        choices.keys
            .where(
              (key) => '$key ${choices[key]!['name']}'.toLowerCase().contains(
                filter,
              ),
            )
            .toList()
          ..sort();
    final add = selected.difference(original),
        remove = original.difference(selected);
    return PopScope(
      canPop: !saving,
      child: AlertDialog(
        scrollable: true,
        title: Text(
          widget.member?['name'] ?? widget.role?['name'] ?? 'Create role',
        ),
        content: SizedBox(
          width: 420,
          child: Form(
            key: form,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(widget.user.current!.name),
                if (busy)
                  const LinearProgressIndicator()
                else if (review) ...[
                  if (creating) Text('$name · $code'),
                  Text('${selected.length} permissions after saving'),
                  for (final item in add) Text('+ $item'),
                  for (final item in remove) Text('− $item'),
                ] else ...[
                  if (creating) ...[
                    TextFormField(
                      initialValue: name,
                      maxLength: 100,
                      decoration: const InputDecoration(labelText: 'Role name'),
                      validator: (v) => v!.trim().isEmpty ? 'Required' : null,
                      onChanged: (s) => name = s.trim(),
                    ),
                    TextFormField(
                      initialValue: code,
                      maxLength: 50,
                      decoration: const InputDecoration(labelText: 'Role code'),
                      validator: (v) =>
                          RegExp(r'^[a-zA-Z][a-zA-Z0-9_]*$').hasMatch(v!.trim())
                          ? null
                          : 'Start with a letter. Use letters, digits or underscores.',
                      onChanged: (s) => code = s.trim().toUpperCase(),
                    ),
                  ],
                  if (widget.role != null)
                    Text(describe(widget.role!['description'])),
                  if (choices.isNotEmpty)
                    TextField(
                      decoration: const InputDecoration(
                        labelText: 'Filter permissions',
                      ),
                      onChanged: (value) =>
                          setState(() => filter = value.trim().toLowerCase()),
                    ),
                  if (keys.isEmpty && error == null)
                    const Text('No matching permissions'),
                  for (final key in keys)
                    if (widget.role != null)
                      ListTile(
                        title: Text(key),
                        subtitle: Text(describe(choices[key]!['name'])),
                      )
                    else
                      CheckboxListTile(
                        contentPadding: EdgeInsets.zero,
                        title: Text(key),
                        subtitle: Text(describe(choices[key]!['name'])),
                        value: selected.contains(key),
                        onChanged: (v) => setState(() {
                          if (v == true) {
                            selected.add(key);
                          } else {
                            selected.remove(key);
                          }
                        }),
                      ),
                ],
                if (error != null)
                  Text(
                    error!,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(
            onPressed: saving ? null : () => Navigator.pop(context),
            child: const Text('Close'),
          ),
          if (review)
            TextButton(
              onPressed: saving
                  ? null
                  : () => setState(() {
                      review = false;
                      filter = '';
                    }),
              child: const Text('Edit'),
            ),
          if (error != null && choices.isEmpty)
            TextButton(onPressed: load, child: const Text('Retry'))
          else if (!busy && widget.role == null)
            FilledButton(
              onPressed:
                  saving ||
                      creating && selected.isEmpty ||
                      !creating && add.isEmpty && remove.isEmpty
                  ? null
                  : submit,
              child: Text(review ? 'Confirm' : 'Review'),
            ),
        ],
      ),
    );
  }
}
