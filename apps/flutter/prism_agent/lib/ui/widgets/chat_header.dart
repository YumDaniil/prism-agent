import 'package:material_ui/material_ui.dart';

import '../../core/chat_controller.dart';
import '../../i18n/prism_i18n.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_stack.dart';
import '../swiftui/prism_text.dart';
import 'prism_controls.dart';
import 'mode_picker.dart';

/// Workspace header: sidebar toggle, current chat + mode chip, honest core/key
/// statuses and the three chrome icons.
///
/// Mirrors `WorkspaceView` in `Views.swift:965–1084`: 72 pt tall, 22 pt side
/// insets, 11 pt between the leading controls and 1 pt line at the bottom.
class PrismChatHeader extends StatelessWidget {
  const PrismChatHeader({
    super.key,
    required this.controller,
    required this.onToggleSidebar,
    required this.onOpenDebug,
    required this.onOpenSettings,
    required this.onSearch,
    required this.sidebarVisible,
  });

  /// Views.swift:1082
  static const double height = PrismMetrics.headerHeight;

  final ChatController controller;
  final VoidCallback onToggleSidebar;
  final VoidCallback onOpenDebug;
  final VoidCallback onOpenSettings;
  final VoidCallback onSearch;
  final bool sidebarVisible;

  @override
  Widget build(BuildContext context) {
    final session = controller.activeSession;
    final (coreLabel, coreColor, coreDot) = switch (controller.coreStatus) {
      CoreStatus.connected => (
        tr('header.core_connected'),
        PrismColors.muted,
        PrismColors.success,
      ),
      CoreStatus.connecting => (
        tr('header.connecting'),
        PrismColors.muted,
        PrismColors.dim,
      ),
      CoreStatus.disconnected => (
        tr('header.core_disconnected'),
        PrismColors.danger,
        PrismColors.danger,
      ),
    };

    final modelCount = controller.modelCount;
    final (
      keyLabel,
      keyColor,
      keyTooltip,
    ) = switch (controller.providerAuthenticated) {
      true => (
        modelCount == null
            ? tr('header.key_present')
            : modelCount == 0
            ? tr('header.key_present_no_models')
            : tr('header.key_present_models', args: {'count': modelCount}),
        PrismColors.muted,
        tr('header.key_present_tooltip'),
      ),
      false => (
        tr('header.key_missing'),
        PrismColors.danger,
        controller.providerWarning ?? tr('header.key_missing_hint'),
      ),
      null => (
        tr('header.key_unchecked'),
        PrismColors.dim,
        controller.providerWarning ?? tr('header.key_unchecked_hint'),
      ),
    };

    return Container(
      height: height,
      decoration: BoxDecoration(
        color: PrismColors.background,
        border: Border(
          bottom: BorderSide(
            color: PrismColors.line,
            width: PrismMetrics.headerBorderWidth,
          ),
        ),
      ),
      padding: const EdgeInsets.symmetric(
        horizontal: PrismMetrics.headerHorizontalPadding,
      ),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final wide = constraints.maxWidth >= 820;
          final medium = constraints.maxWidth >= 650;
          return Row(
            spacing: PrismMetrics.headerSpacing,
            children: [
              PrismIconButton(
                key: const Key('sidebar_toggle'),
                icon: Icons.menu_rounded,
                iconSize: PrismMetrics.headerToggleIconSize,
                size: PrismMetrics.headerToggleSize,
                tooltip: sidebarVisible
                    ? tr('header.hide_sidebar')
                    : tr('header.show_sidebar'),
                onPressed: onToggleSidebar,
                active: !sidebarVisible,
                activeColor: PrismColors.muted,
              ),
              Expanded(
                child: PrismVStack(
                  alignment: PrismHorizontalAlignment.leading,
                  spacing: PrismMetrics.headerTitleSpacing,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    PrismText(
                      session.displayTitle,
                      key: const Key('chat_title'),
                      size: PrismMetrics.headerTitleSize,
                      weight: FontWeight.w600,
                      color: PrismColors.textStrong,
                      letterSpacing: PrismMetrics.headerTitleTracking,
                      height: 1.15,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                    PrismModeChip(controller: controller),
                    if (controller.modelLabel?.trim().isNotEmpty == true)
                      PrismText(
                        '${controller.providerLabel ?? '—'} · '
                        '${controller.modelLabel}',
                        key: const Key('header_model_route'),
                        size: 9,
                        weight: FontWeight.w500,
                        color: PrismColors.muted,
                        height: 1.1,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                  ],
                ),
              ),
              if (wide || medium) ...[
                if (wide)
                  Tooltip(
                    message: keyTooltip,
                    child: Semantics(
                      label: tr(
                        'header.key_status_semantics',
                        args: {'status': keyLabel},
                      ),
                      child: _StatusChip(
                        child: PrismText(
                          keyLabel,
                          key: const Key('key_status'),
                          size: PrismMetrics.headerStatusChipTextSize,
                          color: keyColor,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                    ),
                  ),
                Tooltip(
                  message: coreLabel,
                  child: Semantics(
                    label: tr(
                      'header.core_status_semantics',
                      args: {'status': coreLabel},
                    ),
                    child: _StatusChip(
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        spacing: 6,
                        children: [
                          Container(
                            key: const Key('core_status_dot'),
                            width: PrismMetrics.headerStatusDotSize,
                            height: PrismMetrics.headerStatusDotSize,
                            decoration: BoxDecoration(
                              color: coreDot,
                              shape: BoxShape.circle,
                            ),
                          ),
                          if (wide)
                            PrismText(
                              coreLabel,
                              size: PrismMetrics.headerStatusChipTextSize,
                              color: coreColor,
                              maxLines: 1,
                            ),
                        ],
                      ),
                    ),
                  ),
                ),
              ],
              PrismIconButton(
                key: const Key('header_search'),
                icon: Icons.search_rounded,
                iconSize: PrismMetrics.headerSearchIconSize,
                width: PrismMetrics.headerIconButtonWidth,
                height: PrismMetrics.headerIconButtonHeight,
                tooltip: tr('header.search_tooltip'),
                onPressed: onSearch,
              ),
              PrismIconButton(
                key: const Key('debug_button'),
                icon: Icons.tune_rounded,
                iconSize: PrismMetrics.headerSearchIconSize,
                width: PrismMetrics.headerIconButtonWidth,
                height: PrismMetrics.headerIconButtonHeight,
                tooltip: tr('header.debug_tooltip'),
                onPressed: onOpenDebug,
              ),
              PrismIconButton(
                key: const Key('header_settings'),
                icon: Icons.settings_outlined,
                iconSize: PrismMetrics.headerSettingsIconSize,
                size: PrismMetrics.headerToggleSize,
                tooltip: tr('header.settings_tooltip'),
                onPressed: onOpenSettings,
              ),
            ],
          );
        },
      ),
    );
  }
}

/// Views.swift:1007–1017 — white 3.5% fill, white 8.5% stroke, 27 pt tall.
class _StatusChip extends StatelessWidget {
  const _StatusChip({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Container(
      height: PrismMetrics.headerStatusChipHeight,
      padding: const EdgeInsets.symmetric(
        horizontal: PrismMetrics.headerStatusChipHorizontalPadding,
      ),
      decoration: BoxDecoration(
        color: PrismColors.ink(alpha: PrismMetrics.headerStatusChipFillOpacity),
        borderRadius: BorderRadius.circular(6),
        border: Border.all(
          color: PrismColors.ink(
            alpha: PrismMetrics.headerStatusChipStrokeOpacity,
          ),
        ),
      ),
      child: Center(widthFactor: 1, heightFactor: 1, child: child),
    );
  }
}
