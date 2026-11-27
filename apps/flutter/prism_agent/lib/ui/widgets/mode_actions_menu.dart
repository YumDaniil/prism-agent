import 'package:material_ui/material_ui.dart';

import '../../core/mode_catalog.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import 'prism_controls.dart';
import 'prism_keyboard.dart';
import 'prism_popover.dart';
import '../../i18n/prism_i18n.dart';

/// The composer's mode-action picker.
///
/// The reference keeps the actions inside the "+" menu
/// (`PrismCompactAttachmentMenu.swift:126–205`): a section titled «Действия
/// режима», one button per action Core returned, the selected one marked with a
/// checkmark. The Flutter "+" already owns attachments, so the actions get
/// their own trigger next to it; the rows and the honest empty/failure states
/// are the reference's.
class PrismModeActionsButton extends StatelessWidget {
  const PrismModeActionsButton({
    super.key,
    required this.modeLabel,
    required this.actions,
    required this.selectedActionId,
    required this.failure,
    required this.isLoading,
    required this.enabled,
    required this.onSelect,
    required this.onRetry,
  });

  final String modeLabel;
  final List<PrismModeAction> actions;
  final String? selectedActionId;
  final PrismActionCatalogFailure? failure;
  final bool isLoading;
  final bool enabled;
  final ValueChanged<PrismModeAction> onSelect;
  final VoidCallback onRetry;

  String get _label {
    if (selectedActionId != null) {
      for (final action in actions) {
        if (action.id == selectedActionId) {
          return action.title;
        }
      }
    }
    return tr('mode.action_fallback');
  }

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final hasSelection = selectedActionId != null;
    return PrismPopoverAnchor(
      popoverWidth: PrismMetrics.modeActionsPopoverWidth,
      triggerBuilder: (context, isOpen, toggle) {
        return Tooltip(
          message: hasSelection
              ? tr('mode.action_tooltip', args: {'label': _label})
              : tr('mode.actions_tooltip'),
          child: Semantics(
            button: true,
            enabled: enabled,
            label: tr('mode.actions_label'),
            value: hasSelection ? _label : null,
            child: PrismPressable(
              key: const Key('composer_actions_chip'),
              onPressed: enabled ? toggle : null,
              builder: (context, hovered, focused) {
                return Opacity(
                  opacity: enabled ? 1 : 0.5,
                  child: AnimatedContainer(
                    duration: PrismMetrics.fastTransition,
                    height: PrismMetrics.modeActionsTriggerSize,
                    padding: const EdgeInsets.symmetric(
                      horizontal:
                          PrismMetrics.composerActionChipHorizontalPadding,
                    ),
                    decoration: BoxDecoration(
                      color: hasSelection
                          ? accent.withValues(alpha: 0.16)
                          : PrismColors.ink(
                              alpha:
                                  PrismMetrics.reasoningChipFillOpacity +
                                  (hovered || isOpen ? 0.02 : 0),
                            ),
                      borderRadius: BorderRadius.circular(
                        PrismMetrics.modeActionsTriggerSize / 2,
                      ),
                      border: Border.all(
                        color: focused
                            ? accent.withValues(alpha: 0.9)
                            : hasSelection
                            ? accent.withValues(alpha: 0.55)
                            : PrismColors.ink(
                                alpha: PrismMetrics.reasoningChipStrokeOpacity,
                              ),
                        width: focused ? 1.2 : 1,
                      ),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      spacing: 5,
                      children: [
                        Icon(
                          Icons.auto_awesome_outlined,
                          size: 10,
                          color: hasSelection ? accent : PrismColors.muted,
                        ),
                        ConstrainedBox(
                          constraints: const BoxConstraints(maxWidth: 120),
                          child: Text(
                            _label,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: prismTextStyle(
                              size: PrismMetrics.composerActionChipTextSize,
                              weight: FontWeight.w500,
                              color: hasSelection ? accent : PrismColors.muted,
                            ),
                          ),
                        ),
                        Icon(
                          Icons.keyboard_arrow_down_rounded,
                          size: 10,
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
      popoverBuilder: (context, close) => PrismModeActionsPanel(
        modeLabel: modeLabel,
        actions: actions,
        selectedActionId: selectedActionId,
        failure: failure,
        isLoading: isLoading,
        onSelect: (action) {
          onSelect(action);
          close();
        },
        onRetry: onRetry,
      ),
    );
  }
}

/// Popover body: the core's actions for the open mode, or the reason there are
/// none. Never invents a row.
class PrismModeActionsPanel extends StatefulWidget {
  const PrismModeActionsPanel({
    super.key,
    required this.modeLabel,
    required this.actions,
    required this.selectedActionId,
    required this.failure,
    required this.isLoading,
    required this.onSelect,
    required this.onRetry,
  });

  final String modeLabel;
  final List<PrismModeAction> actions;
  final String? selectedActionId;
  final PrismActionCatalogFailure? failure;
  final bool isLoading;
  final ValueChanged<PrismModeAction> onSelect;
  final VoidCallback onRetry;

  @override
  State<PrismModeActionsPanel> createState() => _PrismModeActionsPanelState();
}

class _PrismModeActionsPanelState extends State<PrismModeActionsPanel> {
  final PrismKeyboardListController _list = PrismKeyboardListController(
    debugLabel: 'mode-actions',
  );

  @override
  void dispose() {
    _list.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final actions = widget.actions;
    _list.sync(actions.length);
    return Container(
      key: const Key('mode_actions_panel'),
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
            tr('mode.actions_header', args: {'mode': widget.modeLabel}),
            style: prismTextStyle(
              size: PrismMetrics.modePanelHeadingSize,
              weight: FontWeight.w700,
              letterSpacing: PrismMetrics.modePanelHeadingTracking,
              color: PrismColors.muted,
            ),
          ),
          Text(
            tr('mode.actions_note'),
            style: prismTextStyle(
              size: PrismMetrics.modeRowHintSize,
              height: 1.35,
              color: PrismColors.dim,
            ),
          ),
          if (widget.isLoading && actions.isEmpty)
            _ActionsState(
              key: const Key('mode_actions_loading'),
              text: tr('mode.actions_loading'),
              progress: true,
            )
          else if (actions.isEmpty && widget.failure != null)
            _ActionsState(
              key: const Key('mode_actions_unavailable'),
              text: prismActionFailureMessage(widget.failure!),
              danger: true,
              action: TextButton(
                key: const Key('mode_actions_retry'),
                onPressed: widget.isLoading ? null : widget.onRetry,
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
          else if (actions.isEmpty)
            _ActionsState(
              key: const Key('mode_actions_empty'),
              text: tr('mode.actions_empty', args: {'mode': widget.modeLabel}),
            )
          else ...[
            ConstrainedBox(
              constraints: const BoxConstraints(
                maxHeight: PrismMetrics.modeActionsPanelMaxHeight,
              ),
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  spacing: PrismMetrics.actionRowSpacing,
                  children: <Widget>[
                    for (var index = 0; index < actions.length; index++)
                      Focus(
                        onKeyEvent: (node, event) =>
                            _list.handleKeyEvent(index, event),
                        child: _ActionRow(
                          action: actions[index],
                          selected:
                              actions[index].id == widget.selectedActionId,
                          accent: accent,
                          focusNode: _list.nodeAt(index),
                          onTap: () => widget.onSelect(actions[index]),
                        ),
                      ),
                  ],
                ),
              ),
            ),
            if (widget.failure != null) ...<Widget>[
              Text(
                tr('mode.actions_stale'),
                key: const Key('mode_actions_stale'),
                style: prismTextStyle(
                  size: PrismMetrics.modeRowHintSize,
                  height: 1.3,
                  color: PrismColors.danger,
                ),
              ),
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton(
                  key: const Key('mode_actions_retry'),
                  onPressed: widget.isLoading ? null : widget.onRetry,
                  style: TextButton.styleFrom(
                    minimumSize: const Size(0, 24),
                    padding: const EdgeInsets.symmetric(horizontal: 4),
                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                  ),
                  child: Text(
                    tr('common.retry'),
                    style: prismTextStyle(size: 9.5, color: PrismColors.muted),
                  ),
                ),
              ),
            ],
          ],
        ],
      ),
    );
  }
}

class _ActionRow extends StatelessWidget {
  const _ActionRow({
    required this.action,
    required this.selected,
    required this.accent,
    required this.onTap,
    this.focusNode,
  });

  final PrismModeAction action;
  final bool selected;
  final Color accent;
  final VoidCallback onTap;
  final FocusNode? focusNode;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      selected: selected,
      label: action.title,
      child: PrismPressable(
        key: Key('mode_action_option_${action.id}'),
        focusNode: focusNode,
        onPressed: onTap,
        builder: (context, hovered, focused) => AnimatedContainer(
          duration: PrismMetrics.fastTransition,
          constraints: const BoxConstraints(
            minHeight: PrismMetrics.actionRowMinHeight,
          ),
          padding: const EdgeInsets.all(PrismMetrics.actionRowPadding),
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
            spacing: 8,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  spacing: 2,
                  children: [
                    Text(
                      action.title,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: prismTextStyle(
                        size: PrismMetrics.actionRowTitleSize,
                        weight: FontWeight.w600,
                        color: selected ? accent : PrismColors.text,
                      ),
                    ),
                    if (action.hint.isNotEmpty)
                      Text(
                        action.hint,
                        maxLines: 2,
                        style: prismTextStyle(
                          size: PrismMetrics.actionRowHintSize,
                          height: 1.3,
                          color: PrismColors.muted,
                        ),
                      ),
                  ],
                ),
              ),
              if (selected) Icon(Icons.check_rounded, size: 13, color: accent),
            ],
          ),
        ),
      ),
    );
  }
}

class _ActionsState extends StatelessWidget {
  const _ActionsState({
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

/// The one-shot label above the composer input: the picked action and its
/// clear button (`PrismComposerActionChip`, `Views.swift:2912–2938`).
class PrismComposerActionChip extends StatelessWidget {
  const PrismComposerActionChip({
    super.key,
    required this.title,
    required this.hint,
    required this.onClear,
  });

  final String title;
  final String hint;
  final VoidCallback onClear;

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: hint.isEmpty ? tr('mode.action_fallback_hint') : hint,
      child: Container(
        key: const Key('composer_action_chip'),
        padding: const EdgeInsets.symmetric(
          horizontal: PrismMetrics.composerActionChipHorizontalPadding,
          vertical: PrismMetrics.composerActionChipVerticalPadding,
        ),
        decoration: BoxDecoration(
          color: PrismColors.ink(alpha: 0.06),
          borderRadius: BorderRadius.circular(
            PrismMetrics.composerActionChipRadius,
          ),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          spacing: 5,
          children: [
            Icon(
              Icons.auto_awesome_outlined,
              size: 9,
              color: PrismColors.muted,
            ),
            ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 160),
              child: Text(
                title,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: prismTextStyle(
                  size: PrismMetrics.composerActionChipTextSize,
                  color: PrismColors.text,
                ),
              ),
            ),
            Semantics(
              button: true,
              label: tr('mode.clear_action'),
              child: PrismPressable(
                key: const Key('composer_action_clear'),
                onPressed: onClear,
                builder: (context, hovered, focused) => Container(
                  padding: const EdgeInsets.all(1),
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    border: focused
                        ? Border.all(
                            color: Theme.of(context).colorScheme.primary
                                .withValues(alpha: 0.9),
                            width: 1.2,
                          )
                        : null,
                  ),
                  child: Icon(
                    Icons.cancel_rounded,
                    size: 10,
                    color: hovered ? PrismColors.text : PrismColors.muted,
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
