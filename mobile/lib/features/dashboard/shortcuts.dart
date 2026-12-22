import 'package:flutter/material.dart';

typedef ShortcutItem = ({String label, IconData icon, VoidCallback open});

class ShortcutsGrid extends StatelessWidget {
  const ShortcutsGrid({super.key, required this.items});
  final List<ShortcutItem> items;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, bounds) {
      final scale = MediaQuery.textScalerOf(context).scale(14) / 14;
      final columns = (bounds.maxWidth / (142 * scale)).floor().clamp(1, 3);
      final width = (bounds.maxWidth - 10 * (columns - 1)) / columns;
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Padding(
            padding: EdgeInsets.only(top: 4, bottom: 10),
            child: Text(
              'Quick actions',
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
            ),
          ),
          Wrap(
            spacing: 10,
            runSpacing: 10,
            children: [
              for (final (index, item) in items.indexed)
                SizedBox(
                  width: index == items.length - 1 && index % columns == 0
                      ? bounds.maxWidth
                      : width,
                  child: OutlinedButton(
                    onPressed: item.open,
                    style: OutlinedButton.styleFrom(
                      minimumSize: const Size(0, 74),
                      backgroundColor: Colors.white,
                      padding: const EdgeInsets.all(12),
                      side: const BorderSide(color: Color(0xffe1e5da)),
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(18),
                      ),
                    ),
                    child: Row(
                      children: [
                        Container(
                          padding: const EdgeInsets.all(9),
                          decoration: BoxDecoration(
                            color: switch (item.icon) {
                              Icons.account_balance_wallet_outlined =>
                                const Color(0xffffeed0),
                              Icons.insights_outlined => const Color(
                                0xffe6ecfa,
                              ),
                              _ => const Color(0xffe4f1e7),
                            },
                            borderRadius: BorderRadius.circular(12),
                          ),
                          child: Icon(item.icon, size: 21),
                        ),
                        const SizedBox(width: 9),
                        Expanded(
                          child: Text(
                            item.label,
                            style: const TextStyle(fontWeight: FontWeight.w600),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
            ],
          ),
        ],
      );
    },
  );
}
