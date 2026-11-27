import 'package:material_ui/material_ui.dart';

import '../../i18n/prism_i18n.dart';
import '../../core/debug_log.dart';
import '../theme.dart';

/// In-app log used by the header's diagnostics button. Protocol-shape errors
/// and core failures both land here so the transcript can stay readable.
class DebugPanel extends StatelessWidget {
  const DebugPanel({super.key, required this.log, this.onClose});

  final DebugLog log;
  final VoidCallback? onClose;

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: log,
      builder: (context, child) {
        final entries = log.entries;
        return Container(
          decoration: BoxDecoration(
            color: PrismColors.surface,
            border: Border(top: BorderSide(color: PrismColors.line)),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(18, 10, 8, 8),
                child: Row(
                  children: [
                    Text(
                      tr('debug.title'),
                      style: prismTextStyle(
                        size: 12,
                        weight: FontWeight.w600,
                        color: PrismColors.textStrong,
                      ),
                    ),
                    const SizedBox(width: 8),
                    Text(
                      '${entries.length}',
                      style: prismTextStyle(size: 10, color: PrismColors.dim),
                    ),
                    const Spacer(),
                    TextButton(
                      onPressed: entries.isEmpty ? null : log.clear,
                      style: TextButton.styleFrom(
                        foregroundColor: PrismColors.muted,
                        textStyle: prismTextStyle(size: 10.5),
                      ),
                      child: Text(tr('debug.clear')),
                    ),
                    IconButton(
                      onPressed: onClose ?? () => Navigator.of(context).pop(),
                      tooltip: tr('common.close'),
                      iconSize: 15,
                      visualDensity: VisualDensity.compact,
                      color: PrismColors.muted,
                      icon: const Icon(Icons.close_rounded),
                    ),
                  ],
                ),
              ),
              const Divider(),
              Flexible(
                child: entries.isEmpty
                    ? Padding(
                        padding: const EdgeInsets.all(24),
                        child: Text(
                          tr('debug.empty'),
                          style: prismTextStyle(
                            size: 11,
                            color: PrismColors.dim,
                          ),
                        ),
                      )
                    : ListView.builder(
                        padding: const EdgeInsets.fromLTRB(18, 8, 18, 14),
                        itemCount: entries.length,
                        itemBuilder: (context, index) {
                          final entry = entries[index];
                          final color = switch (entry.level) {
                            DebugLevel.info => PrismColors.muted,
                            DebugLevel.warning => PrismColors.danger,
                            DebugLevel.error => PrismColors.danger,
                          };
                          return Padding(
                            padding: const EdgeInsets.only(bottom: 6),
                            child: SelectableText(
                              '${entry.formattedTime}  ${entry.message}',
                              style: prismMonoStyle(
                                fontSize: 10.5,
                                color: color,
                              ),
                            ),
                          );
                        },
                      ),
              ),
            ],
          ),
        );
      },
    );
  }
}

Future<void> showDebugPanel(BuildContext context, DebugLog log) {
  return showModalBottomSheet<void>(
    context: context,
    backgroundColor: PrismColors.surface,
    isScrollControlled: true,
    constraints: const BoxConstraints(maxWidth: 960, maxHeight: 320),
    builder: (sheetContext) =>
        DebugPanel(log: log, onClose: () => Navigator.of(sheetContext).pop()),
  );
}
