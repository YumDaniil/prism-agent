import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import 'prism_controls.dart';
import 'prism_keyboard.dart';
import 'prism_popover.dart';
import '../../i18n/prism_i18n.dart';

/// Levels the client can apply. The core accepts `ultra` only as an alias of
/// `max` (`prism_core/contracts.py:21–25`), so it is not offered as a separate
/// checkable state; the panel says so instead of drawing a dead row.
const List<String> prismReasoningLevels = <String>[
  'low',
  'medium',
  'high',
  'xhigh',
  'max',
];

String prismReasoningShortTitle(String level) {
  return level == 'medium' ? 'med' : level;
}

/// The composer's level chip and its popover.
///
/// Mirrors `PrismReasoningControl` / `PrismReasoningPanel` in
/// `Views.swift:2947–3132`: 30 pt chip, 6 pt radius, 5.5 % fill, 14 % stroke,
/// 10 pt medium text; a 248 pt panel with a switch row, then the level list.
class PrismReasoningChip extends StatelessWidget {
  const PrismReasoningChip({
    super.key,
    required this.level,
    required this.enabled,
    required this.onSelected,
  });

  /// The effective level from `config.get`, e.g. `medium`.
  final String? level;
  final bool enabled;
  final Future<bool> Function(String level) onSelected;

  bool get _isOn {
    final value = level?.trim().toLowerCase();
    return value != null && value.isNotEmpty && value != 'off';
  }

  String get _label {
    final value = level?.trim().toLowerCase();
    if (value == null || value.isEmpty) {
      return tr('reasoning.level_fallback');
    }
    return prismReasoningShortTitle(value);
  }

  @override
  Widget build(BuildContext context) {
    return PrismPopoverAnchor(
      popoverWidth: PrismMetrics.reasoningPopoverWidth,
      triggerBuilder: (context, isOpen, toggle) {
        return Semantics(
          button: true,
          label: tr('reasoning.level_label'),
          value: _label,
          child: PrismPressable(
            key: const Key('composer_level_chip'),
            onPressed: enabled ? toggle : null,
            builder: (context, hovered, focused) {
              return AnimatedContainer(
                duration: PrismMetrics.fastTransition,
                height: PrismMetrics.reasoningChipHeight,
                padding: const EdgeInsets.symmetric(
                  horizontal: PrismMetrics.reasoningChipHorizontalPadding,
                ),
                decoration: BoxDecoration(
                  color: PrismColors.ink(
                    alpha:
                        PrismMetrics.reasoningChipFillOpacity +
                        (hovered && enabled ? 0.02 : 0),
                  ),
                  borderRadius: BorderRadius.circular(
                    PrismMetrics.modelChipRadius,
                  ),
                  border: Border.all(
                    color: focused
                        ? Theme.of(context).colorScheme.primary
                              .withValues(alpha: PrismMetrics.focusRingOpacity)
                        : PrismColors.ink(
                            alpha: PrismMetrics.reasoningChipStrokeOpacity,
                          ),
                    width: focused ? 1.2 : 1,
                  ),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Text(
                      _label,
                      maxLines: 1,
                      style: prismTextStyle(
                        size: PrismMetrics.reasoningChipTextSize,
                        weight: FontWeight.w500,
                        color: _isOn ? PrismColors.brandInk : PrismColors.dim,
                      ),
                    ),
                    const SizedBox(width: PrismMetrics.reasoningChipSpacing),
                    Icon(
                      Icons.keyboard_arrow_down_rounded,
                      size: PrismMetrics.reasoningChipChevronSize,
                      color: PrismColors.muted,
                    ),
                  ],
                ),
              );
            },
          ),
        );
      },
      popoverBuilder: (context, close) => PrismReasoningPanel(
        level: level,
        onSelected: (value) {
          unawaited(onSelected(value));
          close();
        },
        onToggled: (enabled) {
          unawaited(onSelected(enabled ? 'medium' : 'off'));
        },
      ),
    );
  }
}

/// Popover body: the switch first, the level list after it.
class PrismReasoningPanel extends StatefulWidget {
  const PrismReasoningPanel({
    super.key,
    required this.level,
    required this.onSelected,
    required this.onToggled,
  });

  final String? level;
  final ValueChanged<String> onSelected;
  final ValueChanged<bool> onToggled;

  @override
  State<PrismReasoningPanel> createState() => _PrismReasoningPanelState();
}

class _PrismReasoningPanelState extends State<PrismReasoningPanel> {
  final PrismKeyboardListController _list = PrismKeyboardListController(
    debugLabel: 'reasoning-levels',
  );

  @override
  void dispose() {
    _list.dispose();
    super.dispose();
  }

  String get _effective {
    final value = widget.level?.trim().toLowerCase();
    if (value == null || value.isEmpty) {
      return 'off';
    }
    return value == 'ultra' ? 'max' : value;
  }

  bool get _isOn => _effective != 'off';

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    _list.sync(prismReasoningLevels.length);
    return Container(
      key: const Key('reasoning_panel'),
      padding: const EdgeInsets.all(PrismMetrics.reasoningPanelPadding),
      decoration: BoxDecoration(
        color: PrismColors.surface,
        borderRadius: BorderRadius.circular(PrismMetrics.modelPopoverRadius),
        border: Border.all(color: PrismColors.line),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: PrismMetrics.reasoningPanelSpacing,
        children: [
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: PrismMetrics.reasoningHeadingSpacing,
            children: [
              Text(
                tr('reasoning.depth'),
                style: prismTextStyle(
                  size: PrismMetrics.reasoningHeadingTextSize,
                  weight: FontWeight.w700,
                  letterSpacing: PrismMetrics.reasoningHeadingTracking,
                  color: PrismColors.muted,
                ),
              ),
              Text(
                tr('reasoning.current_model_note'),
                style: prismTextStyle(
                  size: PrismMetrics.reasoningHintTextSize,
                  color: PrismColors.dim,
                ),
              ),
            ],
          ),
          Container(
            padding: const EdgeInsets.symmetric(
              horizontal: PrismMetrics.reasoningToggleHorizontalPadding,
              vertical: PrismMetrics.reasoningToggleVerticalPadding,
            ),
            decoration: BoxDecoration(
              color: PrismColors.ink(
                alpha: PrismMetrics.reasoningToggleFillOpacity,
              ),
              borderRadius: BorderRadius.circular(
                PrismMetrics.reasoningToggleRadius,
              ),
            ),
            child: Row(
              spacing: PrismMetrics.reasoningToggleSpacing,
              children: [
                Expanded(
                  child: Text(
                    tr('reasoning.title'),
                    maxLines: 1,
                    style: prismTextStyle(
                      size: PrismMetrics.reasoningToggleTextSize,
                      color: PrismColors.muted,
                    ),
                  ),
                ),
                _PrismMiniSwitch(
                  value: _isOn,
                  label: tr('reasoning.title'),
                  onChanged: widget.onToggled,
                ),
              ],
            ),
          ),
          for (var index = 0; index < prismReasoningLevels.length; index++)
            Focus(
              onKeyEvent: (node, event) => _list.handleKeyEvent(index, event),
              child: _LevelRow(
                level: prismReasoningLevels[index],
                isSelected: _isOn && _effective == prismReasoningLevels[index],
                isActive: _isOn,
                accent: accent,
                focusNode: _list.nodeAt(index),
                onTap: () => widget.onSelected(prismReasoningLevels[index]),
              ),
            ),
          Text(
            tr('reasoning.ultra_note'),
            style: prismTextStyle(
              size: PrismMetrics.reasoningHintTextSize,
              height: 1.35,
              color: PrismColors.dim,
            ),
          ),
        ],
      ),
    );
  }
}

class _LevelRow extends StatelessWidget {
  const _LevelRow({
    required this.level,
    required this.isSelected,
    required this.isActive,
    required this.accent,
    required this.onTap,
    this.focusNode,
  });

  final String level;
  final bool isSelected;
  final bool isActive;
  final Color accent;
  final VoidCallback onTap;
  final FocusNode? focusNode;

  @override
  Widget build(BuildContext context) {
    return Opacity(
      opacity: isActive ? 1 : PrismMetrics.reasoningInactiveOpacity,
      child: Semantics(
        button: true,
        selected: isSelected,
        enabled: isActive,
        label: level,
        child: PrismPressable(
          key: Key('reasoning_level_$level'),
          focusNode: focusNode,
          onPressed: isActive ? onTap : null,
          builder: (context, hovered, focused) => AnimatedContainer(
            duration: PrismMetrics.fastTransition,
            padding: const EdgeInsets.symmetric(
              horizontal: PrismMetrics.reasoningLevelHorizontalPadding,
              vertical: PrismMetrics.reasoningLevelVerticalPadding,
            ),
            decoration: BoxDecoration(
              color: isSelected
                  ? PrismColors.ink(
                      alpha: PrismMetrics.reasoningLevelSelectedFillOpacity,
                    )
                  : hovered
                  ? PrismColors.ink(alpha: 0.05)
                  : Colors.transparent,
              borderRadius: BorderRadius.circular(
                PrismMetrics.reasoningLevelRadius,
              ),
              border: focused
                  ? Border.all(color: accent.withValues(alpha: 0.9), width: 1.2)
                  : null,
            ),
            child: Row(
              spacing: PrismMetrics.reasoningLevelSpacing,
              children: [
                Expanded(
                  child: Text(
                    prismReasoningShortTitle(level),
                    style: prismTextStyle(
                      size: PrismMetrics.reasoningLevelTextSize,
                      weight: isSelected ? FontWeight.w600 : FontWeight.w400,
                      color: PrismColors.text,
                    ),
                  ),
                ),
                if (isSelected)
                  Icon(
                    Icons.check_rounded,
                    size: PrismMetrics.reasoningLevelCheckSize,
                    color: accent,
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Compact on/off control in place of SwiftUI's `.controlSize(.mini)` toggle.
/// SwiftUI leaves the switch geometry to the system, so these are the only
/// control-local numbers in this port and are not presented as Swift values.
class _PrismMiniSwitch extends StatelessWidget {
  const _PrismMiniSwitch({
    required this.value,
    required this.onChanged,
    required this.label,
  });

  static const double _width = 26;
  static const double _height = 15;
  static const double _knob = 11;

  final bool value;
  final ValueChanged<bool> onChanged;
  final String label;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return Semantics(
      toggled: value,
      label: label,
      child: PrismPressable(
        key: const Key('reasoning_toggle'),
        onPressed: () => onChanged(!value),
        builder: (context, hovered, focused) => AnimatedContainer(
          duration: const Duration(milliseconds: 120),
          width: _width,
          height: _height,
          padding: const EdgeInsets.all(2),
          decoration: BoxDecoration(
            color: value ? accent : PrismColors.ink(alpha: 0.12),
            borderRadius: BorderRadius.circular(_height / 2),
            border: focused
                ? Border.all(color: accent.withValues(alpha: 0.9), width: 1.2)
                : null,
          ),
          child: AnimatedAlign(
            duration: const Duration(milliseconds: 120),
            alignment: value ? Alignment.centerRight : Alignment.centerLeft,
            child: Container(
              width: _knob,
              height: _knob,
              decoration: BoxDecoration(
                color: PrismColors.text,
                shape: BoxShape.circle,
              ),
            ),
          ),
        ),
      ),
    );
  }
}
