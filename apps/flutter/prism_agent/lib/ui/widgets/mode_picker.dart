import 'package:material_ui/material_ui.dart';

import '../../core/chat_controller.dart';
import '../../core/mode_catalog.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import 'prism_controls.dart';
import 'prism_keyboard.dart';
import 'prism_popover.dart';
import '../../i18n/prism_i18n.dart';

/// The header mode chip and its picker.
///
/// The chip is the reference's `Views.swift:984–996`: 30 pt tall, 6 pt radius,
/// white 5.5 % fill and 14 % stroke, accent label followed by `· Prism Core`
/// and a 9 pt chevron. The picker lists what `prism.capabilities.list` returned
/// for this running core — the reference draws the same rows in a 900 × 790
/// overlay (`Views.swift:3134–3210`); a desktop popover keeps them next to the
/// chip instead of covering the transcript.
class PrismModeChip extends StatelessWidget {
  const PrismModeChip({super.key, required this.controller});

  final ChatController controller;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    // The reference disables the chip while a new session cannot start
    // (`Views.swift:997`): switching a mode mid-answer would not change the
    // turn already running, only make the chip lie about it.
    final enabled = !controller.isSending;
    return PrismPopoverAnchor(
      popoverWidth: PrismMetrics.modePickerWidth,
      triggerBuilder: (context, isOpen, toggle) {
        return Tooltip(
          message: enabled
              ? tr('mode.select_tooltip')
              : tr('mode.locked_tooltip'),
          child: Semantics(
            button: true,
            enabled: enabled,
            label: tr('mode.chip_label'),
            value: controller.selectedModeLabel,
            child: PrismPressable(
              key: const Key('mode_chip'),
              onPressed: enabled ? toggle : null,
              builder: (context, hovered, focused) {
                return Opacity(
                  opacity: enabled ? 1 : 0.55,
                  child: AnimatedContainer(
                    duration: PrismMetrics.fastTransition,
                    height: PrismMetrics.headerModeChipHeight,
                    padding: const EdgeInsets.symmetric(
                      horizontal: PrismMetrics.headerModeChipHorizontalPadding,
                    ),
                    decoration: BoxDecoration(
                      color: PrismColors.ink(
                        alpha:
                            PrismMetrics.headerModeChipFillOpacity +
                            (hovered || isOpen ? 0.02 : 0),
                      ),
                      borderRadius: BorderRadius.circular(6),
                      border: Border.all(
                        color: focused
                            ? accent.withValues(
                                alpha: PrismMetrics.focusRingOpacity,
                              )
                            : PrismColors.ink(
                                alpha: PrismMetrics.headerModeChipStrokeOpacity,
                              ),
                      ),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      spacing: PrismMetrics.headerModeChipSpacing,
                      children: [
                        Flexible(
                          child: PrismText(
                            controller.selectedModeLabel,
                            size: PrismMetrics.headerModeChipTextSize,
                            weight: FontWeight.w500,
                            color: accent,
                            height: 1.1,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                          ),
                        ),
                        PrismText(
                          ' · Prism Core',
                          size: PrismMetrics.headerModeChipTextSize,
                          weight: FontWeight.w500,
                          color: PrismColors.dim,
                          height: 1.1,
                        ),
                        Icon(
                          Icons.keyboard_arrow_down_rounded,
                          size: PrismMetrics.headerModeChevronSize,
                          color: PrismColors.muted,
                        ),
                      ],
                    ),
                  ),
                );
              },
            ),
          ),
        );
      },
      popoverBuilder: (context, close) => PrismModePickerPanel(
        modes: controller.modes,
        selectedId: controller.selectedModeId,
        loading: controller.modesLoading,
        error: controller.modesError,
        onSelect: (modeId) {
          controller.selectMode(modeId);
          close();
        },
        onRetry: () {
          controller.loadModes(force: true);
        },
      ),
    );
  }
}

/// Popover body: heading, one row per mode the core reported, honest states.
class PrismModePickerPanel extends StatefulWidget {
  const PrismModePickerPanel({
    super.key,
    required this.modes,
    required this.selectedId,
    required this.loading,
    required this.error,
    required this.onSelect,
    required this.onRetry,
  });

  final List<PrismCoreMode> modes;
  final String selectedId;
  final bool loading;
  final String? error;
  final ValueChanged<String> onSelect;
  final VoidCallback onRetry;

  @override
  State<PrismModePickerPanel> createState() => _PrismModePickerPanelState();
}

class _PrismModePickerPanelState extends State<PrismModePickerPanel> {
  final PrismKeyboardListController _list = PrismKeyboardListController(
    debugLabel: 'mode-list',
  );

  @override
  void dispose() {
    _list.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final modes = widget.modes;
    _list.sync(modes.length);
    return Container(
      key: const Key('mode_picker_panel'),
      padding: const EdgeInsets.all(PrismMetrics.modePanelPadding),
      decoration: BoxDecoration(
        color: PrismColors.sidebar,
        borderRadius: BorderRadius.circular(PrismMetrics.modelPopoverRadius),
        border: Border.all(color: PrismColors.line),
        boxShadow: const <BoxShadow>[
          BoxShadow(
            color: Color(0x66000000),
            blurRadius: 24,
            offset: Offset(0, 10),
          ),
        ],
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: PrismMetrics.modePanelSpacing,
        children: [
          Text(
            tr('mode.header'),
            style: prismTextStyle(
              size: PrismMetrics.modePanelHeadingSize,
              weight: FontWeight.w700,
              letterSpacing: PrismMetrics.modePanelHeadingTracking,
              color: PrismColors.muted,
            ),
          ),
          Text(
            tr('mode.note'),
            style: prismTextStyle(
              size: PrismMetrics.modeRowHintSize,
              height: 1.35,
              color: PrismColors.dim,
            ),
          ),
          if (widget.loading && modes.isEmpty)
            _PanelState(
              key: const Key('mode_picker_loading'),
              text: tr('mode.loading'),
              progress: true,
            )
          else if (modes.isEmpty && widget.error != null)
            _PanelState(
              key: const Key('mode_picker_unavailable'),
              text: widget.error!,
              danger: true,
              action: TextButton(
                key: const Key('mode_picker_retry'),
                onPressed: widget.loading ? null : widget.onRetry,
                style: TextButton.styleFrom(
                  minimumSize: const Size(0, 24),
                  padding: const EdgeInsets.symmetric(horizontal: 6),
                  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                ),
                child: Text(
                  tr('common.retry'),
                  style: prismTextStyle(size: 9.5, color: PrismColors.danger),
                ),
              ),
            )
          else if (modes.isEmpty)
            _PanelState(
              key: const Key('mode_picker_empty'),
              text: tr('mode.empty'),
            )
          else ...[
            ConstrainedBox(
              constraints: const BoxConstraints(
                maxHeight: PrismMetrics.modePickerMaxHeight,
              ),
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  spacing: PrismMetrics.modeRowSpacing,
                  children: <Widget>[
                    for (var index = 0; index < modes.length; index++)
                      Focus(
                        onKeyEvent: (node, event) =>
                            _list.handleKeyEvent(index, event),
                        child: _ModeRow(
                          mode: modes[index],
                          selected: modes[index].id == widget.selectedId,
                          accent: accent,
                          focusNode: _list.nodeAt(index),
                          onTap: () => widget.onSelect(modes[index].id),
                        ),
                      ),
                  ],
                ),
              ),
            ),
            if (widget.error != null)
              Text(
                tr('mode.stale'),
                key: const Key('mode_picker_stale'),
                style: prismTextStyle(
                  size: PrismMetrics.modeRowHintSize,
                  height: 1.3,
                  color: PrismColors.danger,
                ),
              ),
          ],
        ],
      ),
    );
  }
}

class _ModeRow extends StatelessWidget {
  const _ModeRow({
    required this.mode,
    required this.selected,
    required this.accent,
    required this.onTap,
    this.focusNode,
  });

  final PrismCoreMode mode;
  final bool selected;
  final Color accent;
  final VoidCallback onTap;
  final FocusNode? focusNode;

  @override
  Widget build(BuildContext context) {
    final description = prismModeDescription(mode.id);
    return PrismPressable(
      key: Key('mode_option_${mode.id}'),
      focusNode: focusNode,
      onPressed: onTap,
      builder: (context, hovered, focused) => AnimatedContainer(
        duration: PrismMetrics.fastTransition,
        constraints: const BoxConstraints(
          minHeight: PrismMetrics.modeRowMinHeight,
        ),
        padding: const EdgeInsets.all(PrismMetrics.modeRowPadding),
        decoration: BoxDecoration(
          color: selected
              ? accent.withValues(alpha: 0.11)
              : hovered
              ? PrismColors.ink(alpha: 0.05)
              : PrismColors.surface,
          borderRadius: BorderRadius.circular(PrismMetrics.modeRowRadius),
          border: Border.all(
            color: focused
                ? accent
                : selected
                ? accent
                : PrismColors.line,
            width: focused ? 1.2 : 1,
          ),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: 10,
          children: [
            Container(
              width: PrismMetrics.modeRowBadgeSize,
              height: PrismMetrics.modeRowBadgeSize,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                color: accent.withValues(alpha: 0.10),
                borderRadius: BorderRadius.circular(
                  PrismMetrics.modeRowBadgeRadius,
                ),
              ),
              child: Text(
                mode.label.isEmpty
                    ? '?'
                    : prismModeDisplayLabel(
                        mode.id,
                        mode.label,
                      ).substring(0, 1).toUpperCase(),
                style: prismTextStyle(
                  size: 11,
                  weight: FontWeight.w600,
                  color: accent,
                ),
              ),
            ),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                spacing: 3,
                children: [
                  Text(
                    prismModeDisplayLabel(mode.id, mode.label),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: prismTextStyle(
                      size: PrismMetrics.modeRowTitleSize,
                      weight: FontWeight.w600,
                      color: selected ? accent : PrismColors.text,
                    ),
                  ),
                  if (description != null)
                    Text(
                      description,
                      maxLines: 2,
                      style: prismTextStyle(
                        size: PrismMetrics.modeRowHintSize,
                        height: 1.3,
                        color: PrismColors.muted,
                      ),
                    ),
                  Text(
                    mode.id,
                    maxLines: 1,
                    style: prismTextStyle(size: 8.5, color: PrismColors.dim),
                  ),
                ],
              ),
            ),
            if (selected)
              Icon(Icons.check_circle_rounded, size: 14, color: accent),
          ],
        ),
      ),
    );
  }
}

class _PanelState extends StatelessWidget {
  const _PanelState({
    super.key,
    required this.text,
    this.danger = false,
    this.progress = false,
    this.action,
  });

  final String text;
  final bool danger;
  final bool progress;
  final Widget? action;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 10),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 8,
        children: [
          if (progress)
            const Padding(
              padding: EdgeInsets.only(top: 1),
              child: SizedBox(
                width: 12,
                height: 12,
                child: CircularProgressIndicator(strokeWidth: 1.4),
              ),
            ),
          Expanded(
            child: Text(
              text,
              style: prismTextStyle(
                size: PrismMetrics.modeRowHintSize,
                height: 1.35,
                color: danger ? PrismColors.danger : PrismColors.muted,
              ),
            ),
          ),
          ?action,
        ],
      ),
    );
  }
}
