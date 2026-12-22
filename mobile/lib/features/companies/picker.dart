import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../brand.dart';
import 'directory.dart';

class CompanyPicker extends ConsumerStatefulWidget {
  const CompanyPicker({super.key, required this.onContinue});
  final ValueChanged<Company?> onContinue;
  @override
  ConsumerState<CompanyPicker> createState() => _CompanyPickerState();
}

class _CompanyPickerState extends ConsumerState<CompanyPicker> {
  final search = TextEditingController();
  String? selectedId;

  @override
  void dispose() {
    search.dispose();
    super.dispose();
  }

  void reload() => ref.invalidate(companiesProvider);

  Widget message(String text) => Padding(
    padding: const EdgeInsets.symmetric(vertical: 32),
    child: Column(
      children: [
        Text(text, textAlign: TextAlign.center),
        const SizedBox(height: 12),
        OutlinedButton.icon(
          onPressed: reload,
          icon: const Icon(Icons.refresh),
          label: const Text('Try again'),
        ),
      ],
    ),
  );

  @override
  Widget build(BuildContext context) {
    final directory = ref.watch(companiesProvider);
    final query = search.text.trim().toLowerCase();
    final entries = directory.value ?? const <Company>[];
    final selected = entries.where((item) => item.id == selectedId).firstOrNull;
    final matches = entries
        .where(
          (item) => '${item.name} ${item.city}'.toLowerCase().contains(query),
        )
        .toList();
    return Scaffold(
      bottomNavigationBar: SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(22, 6, 22, 12),
          child: FilledButton(
            style: FilledButton.styleFrom(minimumSize: const Size(0, 52)),
            onPressed: () => widget.onContinue(selected),
            child: Text(
              selected == null ? 'Sign in with email' : 'Continue to sign in',
            ),
          ),
        ),
      ),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 580),
            child: CustomScrollView(
              keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
              slivers: [
                SliverPadding(
                  padding: const EdgeInsets.fromLTRB(22, 24, 22, 12),
                  sliver: SliverList.list(
                    children: [
                      BrandHeader(
                        action: IconButton.filledTonal(
                          tooltip: 'Refresh companies',
                          onPressed: directory.isLoading ? null : reload,
                          icon: const Icon(Icons.refresh),
                        ),
                      ),
                      const SizedBox(height: 30),
                      const Text(
                        'Choose your company',
                        style: TextStyle(
                          fontSize: 32,
                          height: 1.1,
                          letterSpacing: -1,
                          fontWeight: FontWeight.bold,
                        ),
                      ),
                      const SizedBox(height: 10),
                      const Text(
                        'Find your workplace by name or city.',
                        style: TextStyle(
                          fontSize: 16,
                          color: Color(0xff53685b),
                        ),
                      ),
                      const SizedBox(height: 22),
                      TextField(
                        controller: search,
                        onChanged: (_) => setState(() {}),
                        decoration: InputDecoration(
                          hintText: 'Search companies',
                          prefixIcon: const Icon(Icons.search),
                          suffixIcon: search.text.isEmpty
                              ? null
                              : IconButton(
                                  tooltip: 'Clear search',
                                  icon: const Icon(Icons.close),
                                  onPressed: () => setState(search.clear),
                                ),
                        ),
                      ),
                      const SizedBox(height: 18),
                      if (directory.isLoading)
                        const LinearProgressIndicator()
                      else if (directory.hasError)
                        message(
                          'Could not load companies. Check your connection or API address.',
                        )
                      else if (entries.isEmpty)
                        message('No active companies are available.')
                      else ...[
                        if (selected != null)
                          Container(
                            padding: const EdgeInsets.all(16),
                            margin: const EdgeInsets.only(bottom: 16),
                            decoration: BoxDecoration(
                              color: Theme.of(context).colorScheme.primary,
                              borderRadius: BorderRadius.circular(16),
                            ),
                            child: Row(
                              children: [
                                const Icon(
                                  Icons.check_circle_outline,
                                  color: Colors.white,
                                ),
                                const SizedBox(width: 12),
                                Expanded(
                                  child: Text(
                                    'Selected company\n${selected.name}',
                                    style: const TextStyle(
                                      color: Colors.white,
                                      fontWeight: FontWeight.w600,
                                    ),
                                  ),
                                ),
                                IconButton(
                                  tooltip: 'Clear selection',
                                  color: Colors.white,
                                  onPressed: () =>
                                      setState(() => selectedId = null),
                                  icon: const Icon(Icons.close),
                                ),
                              ],
                            ),
                          ),
                        if (matches.isEmpty)
                          const Text('No matches. Try another name or city.')
                        else
                          const Text(
                            'COMPANIES',
                            style: TextStyle(
                              fontSize: 12,
                              letterSpacing: 1.5,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                      ],
                    ],
                  ),
                ),
                if (!directory.isLoading && !directory.hasError)
                  SliverPadding(
                    padding: const EdgeInsets.fromLTRB(22, 0, 22, 24),
                    sliver: SliverList.builder(
                      itemCount: matches.length,
                      itemBuilder: (context, index) {
                        final company = matches[index];
                        final active = selectedId == company.id;
                        return Card(
                          margin: const EdgeInsets.only(bottom: 10),
                          elevation: 0,
                          color: Colors.white,
                          clipBehavior: Clip.antiAlias,
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(16),
                            side: BorderSide(
                              color: active
                                  ? const Color(0xff163b2c)
                                  : const Color(0xffe1e5da),
                            ),
                          ),
                          child: ListTile(
                            contentPadding: const EdgeInsets.symmetric(
                              horizontal: 14,
                              vertical: 6,
                            ),
                            leading: const CircleAvatar(
                              backgroundColor: Color(0xffedf1e8),
                              child: Icon(Icons.apartment_rounded),
                            ),
                            title: Text(
                              company.name,
                              style: const TextStyle(
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                            subtitle: company.city.isEmpty
                                ? null
                                : Text(company.city),
                            selected: active,
                            trailing: Icon(
                              active
                                  ? Icons.check_circle
                                  : Icons.radio_button_unchecked,
                            ),
                            onTap: () {
                              FocusScope.of(context).unfocus();
                              setState(() => selectedId = company.id);
                            },
                          ),
                        );
                      },
                    ),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
