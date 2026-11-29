import 'package:material_ui/material_ui.dart';

import '../../core/chat_controller.dart';
import '../../i18n/prism_i18n.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import 'prism_controls.dart';

/// The open-chat tabs above the transcript.
///
/// Minimal by design: one chip per chat that is open in the workspace, click
/// to switch, «×» to close (the last tab stays), «+» for a new tab — the same
/// action as ⌘/Ctrl+T. The strip hides itself while a single tab is open, so
/// the normal single-chat screen looks exactly as before.
class PrismTabStrip extends StatelessWidget {
  const PrismTabStrip({
    super.key,
    required this.controller,
    required this.onNewTab,
    this.onFocusComposer,
  });

  final ChatController controller;
  final VoidCallback onNewTab;

  /// Called after a click switches tab, so the caret lands where typing goes.
  final VoidCallback? onFocusComposer;

  static const double height = 30;

  @override
  Widget build(BuildContext context) {
    final ids = controller.openTabIds;
    if (ids.length < 2) {
      // Single chat: keep the slot but draw nothing, so the header and the
      // transcript keep their usual geometry.
      return const SizedBox.shrink();
    }
    final accent = Theme.of(context).colorScheme.primary;
    return Container(
      key: const Key('tab_strip'),
      height: height,
      width: double.infinity,
      decoration: BoxDecoration(
        color: PrismColors.composerSurface,
        border: Border(bottom: BorderSide(color: PrismColors.line)),
      ),
      padding: const EdgeInsets.symmetric(horizontal: 6),
      child: Row(
        children: [
          Expanded(
            child: ListView.builder(
              scrollDirection: Axis.horizontal,
              itemCount: ids.length,
              itemBuilder: (context, index) {
                final id = ids[index];
                final active = id == controller.activeTabId;
                return _TabChip(
                  key: Key('chat_tab_$id'),
                  label: controller.tabTitleFor(id),
                  // «Новый чат» on a blank draft is a placeholder, drawn as
                  // such rather than as the name of a chat (0.1.11.7).
                  placeholder: controller.isBlankDraftTab(id),
                  active: active,
                  accent: accent,
                  canClose: ids.length > 1,
                  onTap: () {
                    controller.selectTab(id);
                    onFocusComposer?.call();
                  },
                  onClose: () => controller.closeTab(id),
                );
              },
            ),
          ),
          const SizedBox(width: 4),
          Semantics(
            button: true,
            label: tr('tabs.new_tab'),
            child: Tooltip(
              message: tr('tabs.new_tab'),
              child: PrismPressable(
                key: const Key('tab_strip_new'),
                onPressed: onNewTab,
                builder: (context, hovered, focused) => Container(
                  width: 22,
                  height: 22,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: hovered
                        ? PrismColors.ink(
                            alpha: PrismMetrics.rowHoverFillOpacity,
                          )
                        : Colors.transparent,
                    borderRadius: BorderRadius.circular(5),
                  ),
                  child: Icon(
                    Icons.add,
                    size: 13,
                    color: focused ? accent : PrismColors.muted,
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _TabChip extends StatelessWidget {
  const _TabChip({
    super.key,
    required this.label,
    this.placeholder = false,
    required this.active,
    required this.accent,
    required this.canClose,
    required this.onTap,
    required this.onClose,
  });

  final String label;

  /// The tab is the blank «Новый чат» draft: the label is a placeholder and is
  /// drawn as one.
  final bool placeholder;
  final bool active;
  final Color accent;
  final bool canClose;
  final VoidCallback onTap;
  final VoidCallback onClose;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(right: 4, top: 3, bottom: 3),
      child: Semantics(
        selected: active,
        button: true,
        label: label,
        child: PrismPressable(
          onPressed: onTap,
          builder: (context, hovered, focused) => AnimatedContainer(
            duration: PrismMetrics.fastTransition,
            curve: Curves.easeOut,
            constraints: const BoxConstraints(maxWidth: 190, minWidth: 90),
            padding: const EdgeInsets.only(left: 10, right: 4),
            decoration: BoxDecoration(
              color: active
                  ? accent.withValues(alpha: 0.14)
                  : hovered
                  ? PrismColors.ink(alpha: PrismMetrics.rowHoverFillOpacity)
                  : Colors.transparent,
              borderRadius: BorderRadius.circular(6),
              border: Border.all(
                color: active
                    ? accent.withValues(alpha: 0.45)
                    : PrismColors.line,
              ),
            ),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Flexible(
                  child: Text(
                    label,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: prismTextStyle(
                      size: 9.5,
                      weight: active ? FontWeight.w600 : FontWeight.w400,
                      color: active
                          ? PrismColors.text
                          : placeholder
                          ? PrismColors.dim
                          : PrismColors.muted,
                      // A draft's «Новый чат» is a hint, not a title.
                      fontStyle: placeholder ? FontStyle.italic : null,
                    ),
                  ),
                ),
                if (canClose)
                  Semantics(
                    button: true,
                    label: tr('tabs.close'),
                    child: GestureDetector(
                      // The close glyph must not also switch to the tab it
                      // closes.
                      behavior: HitTestBehavior.opaque,
                      onTap: onClose,
                      child: Container(
                        key: Key('${label}_close'),
                        width: 18,
                        height: 18,
                        margin: const EdgeInsets.only(left: 4),
                        alignment: Alignment.center,
                        child: Icon(
                          Icons.close,
                          size: 11,
                          color: hovered ? PrismColors.text : PrismColors.dim,
                        ),
                      ),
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
