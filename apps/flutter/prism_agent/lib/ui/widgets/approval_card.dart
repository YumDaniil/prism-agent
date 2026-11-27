import 'package:material_ui/material_ui.dart';

import '../../core/approval.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import '../../i18n/prism_i18n.dart';

/// The confirmation card in the transcript.
///
/// Mirrors `ApprovalCard` (`Views.swift:2038–2113`): a 9 pt accent card with a
/// shield, «Prism Core запросил подтверждение», the reason, a scrollable
/// monospaced preview of the exact action, the tool name and one button per
/// choice the core offered. Unlike the reference — which removes the card and
/// appends a notice after a timeout — this card stays in place and changes its
/// status, so the transcript never grows a second, duplicated message.
class PrismApprovalCard extends StatelessWidget {
  const PrismApprovalCard({
    super.key,
    required this.request,
    required this.onChoice,
    required this.onDismiss,
    this.accent,
  });

  final PrismApprovalRequest request;
  final ValueChanged<PrismApprovalChoice> onChoice;
  final VoidCallback onDismiss;

  /// The app accent; tests and goldens may pass the theme's primary directly.
  final Color? accent;

  @override
  Widget build(BuildContext context) {
    final accent = this.accent ?? Theme.of(context).colorScheme.primary;
    final statusColor = _statusColor(accent);
    return Semantics(
      container: true,
      label: tr(
        'approval.card_semantics',
        args: {
          'tool': request.toolName ?? tr('approval.unknown_tool'),
          'description': request.description,
        },
      ),
      child: Container(
        key: Key('approval_card_${request.requestId}'),
        padding: const EdgeInsets.all(PrismMetrics.approvalCardPadding),
        decoration: BoxDecoration(
          color: accent.withValues(alpha: PrismMetrics.approvalCardFillOpacity),
          borderRadius: BorderRadius.circular(PrismMetrics.approvalCardRadius),
          border: Border.all(
            color: accent.withValues(
              alpha: PrismMetrics.approvalCardBorderOpacity,
            ),
          ),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: const EdgeInsets.only(top: 1),
              child: Icon(
                Icons.verified_user_outlined,
                size: 14,
                color: accent,
              ),
            ),
            const SizedBox(width: PrismMetrics.approvalCardSpacing),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                mainAxisSize: MainAxisSize.min,
                spacing: PrismMetrics.approvalCardHeaderSpacing,
                children: [
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(
                        child: PrismText(
                          tr('approval.requested'),
                          size: PrismMetrics.approvalTitleSize,
                          weight: FontWeight.w600,
                          height: 1.2,
                        ),
                      ),
                      const SizedBox(width: 8),
                      _ApprovalStatusPill(
                        label: request.statusLabel,
                        color: statusColor,
                        requestId: request.requestId,
                      ),
                    ],
                  ),
                  Padding(
                    padding: const EdgeInsets.only(
                      top: PrismMetrics.approvalCardTopPadding,
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      mainAxisSize: MainAxisSize.min,
                      spacing: PrismMetrics.approvalCardRequestSpacing,
                      children: [
                        if (request.description.isNotEmpty)
                          SelectableText(
                            request.description,
                            key: Key(
                              'approval_description_${request.requestId}',
                            ),
                            style: prismTextStyle(
                              size: PrismMetrics.approvalBodySize,
                              height: 1.35,
                              color: PrismColors.text,
                            ),
                          ),
                        if (request.command.isNotEmpty)
                          _ApprovalCommandPreview(
                            command: request.command,
                            requestId: request.requestId,
                          ),
                        if (request.toolName != null)
                          PrismText(
                            request.toolName!,
                            key: Key('approval_tool_${request.requestId}'),
                            size: PrismMetrics.approvalToolSize,
                            color: PrismColors.muted,
                          ),
                        if (request.replayed)
                          PrismText(
                            tr('approval.replayed'),
                            size: PrismMetrics.approvalToolSize,
                            color: PrismColors.muted,
                          ),
                        if (request.error != null)
                          PrismText(
                            tr(
                              'approval.send_failed',
                              args: {'error': request.error},
                            ),
                            key: Key('approval_error_${request.requestId}'),
                            size: PrismMetrics.approvalNoteSize,
                            color: PrismColors.danger,
                            height: 1.35,
                          ),
                        if (request.isAwaiting)
                          _ApprovalButtons(request: request, onChoice: onChoice)
                        else
                          _SettledFooter(
                            request: request,
                            onDismiss: onDismiss,
                          ),
                        if (request.isAwaiting)
                          PrismText(
                            tr('approval.keyboard_hint'),
                            size: PrismMetrics.approvalNoteSize,
                            color: PrismColors.muted,
                            height: 1.35,
                          ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Color _statusColor(Color accent) {
    switch (request.status) {
      case PrismApprovalStatus.pending:
      case PrismApprovalStatus.sending:
        return accent;
      case PrismApprovalStatus.approved:
        return PrismColors.success;
      case PrismApprovalStatus.denied:
        return PrismColors.danger;
      case PrismApprovalStatus.expired:
      case PrismApprovalStatus.withdrawn:
        return PrismColors.muted;
    }
  }
}

class _ApprovalStatusPill extends StatelessWidget {
  const _ApprovalStatusPill({
    required this.label,
    required this.color,
    required this.requestId,
  });

  final String label;
  final Color color;
  final String requestId;

  @override
  Widget build(BuildContext context) {
    return Container(
      key: Key('approval_status_$requestId'),
      padding: const EdgeInsets.symmetric(
        horizontal: PrismMetrics.approvalStatusPaddingHorizontal,
        vertical: PrismMetrics.approvalStatusPaddingVertical,
      ),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.10),
        borderRadius: BorderRadius.circular(PrismMetrics.approvalStatusRadius),
        border: Border.all(color: color.withValues(alpha: 0.28)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Container(
            width: PrismMetrics.approvalStatusDotSize,
            height: PrismMetrics.approvalStatusDotSize,
            decoration: BoxDecoration(color: color, shape: BoxShape.circle),
          ),
          const SizedBox(width: 4),
          Text(
            label,
            style: prismTextStyle(
              size: PrismMetrics.approvalStatusSize,
              weight: FontWeight.w600,
              color: color,
            ),
          ),
        ],
      ),
    );
  }
}

/// The exact action, kept scrollable so a skill/connector preview cannot push
/// the buttons out of the window (`Views.swift:2067–2084`).
class _ApprovalCommandPreview extends StatelessWidget {
  const _ApprovalCommandPreview({
    required this.command,
    required this.requestId,
  });

  final String command;
  final String requestId;

  @override
  Widget build(BuildContext context) {
    return ConstrainedBox(
      constraints: const BoxConstraints(
        maxHeight: PrismMetrics.approvalCommandMaxHeight,
      ),
      child: Container(
        padding: const EdgeInsets.all(PrismMetrics.approvalCommandPadding),
        decoration: BoxDecoration(
          color: PrismColors.surfaceRaised.withValues(alpha: 0.6),
          borderRadius: BorderRadius.circular(
            PrismMetrics.approvalCommandRadius,
          ),
        ),
        child: SingleChildScrollView(
          child: SelectableText(
            command,
            key: Key('approval_command_$requestId'),
            style: prismMonoStyle(
              fontSize: PrismMetrics.approvalBodySize,
              color: PrismColors.text,
            ),
          ),
        ),
      ),
    );
  }
}

class _ApprovalButtons extends StatelessWidget {
  const _ApprovalButtons({required this.request, required this.onChoice});

  final PrismApprovalRequest request;
  final ValueChanged<PrismApprovalChoice> onChoice;

  bool get _enabled => request.status == PrismApprovalStatus.pending;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final allow = request.allowChoices;
    return Wrap(
      spacing: PrismMetrics.approvalButtonSpacing,
      runSpacing: PrismMetrics.approvalButtonSpacing,
      children: [
        for (var index = 0; index < allow.length; index++)
          _button(
            context: context,
            key: Key(
              'approval_choice_${allow[index].wireValue}_${request.requestId}',
            ),
            label: allow[index].label,
            semanticLabel: tr('approval.allow_semantics'),
            onPressed: _enabled ? () => onChoice(allow[index]) : null,
            filled: index == 0,
            accent: accent,
          ),
        if (request.canDeny)
          _button(
            context: context,
            key: Key('approval_choice_deny_${request.requestId}'),
            label: PrismApprovalChoice.deny.label,
            semanticLabel: tr('approval.deny_semantics'),
            onPressed: _enabled
                ? () => onChoice(PrismApprovalChoice.deny)
                : null,
            filled: false,
            accent: PrismColors.danger,
          ),
      ],
    );
  }

  Widget _button({
    required BuildContext context,
    required Key key,
    required String label,
    required String semanticLabel,
    required VoidCallback? onPressed,
    required bool filled,
    required Color accent,
  }) {
    // A ButtonStyle.textStyle without a family becomes the button's
    // DefaultTextStyle, replacing the ambient SF Pro with the engine default
    // (which the golden bundle does not ship). Inherit the ambient family so
    // the label uses the same font as the rest of the card.
    final family = DefaultTextStyle.of(context).style.fontFamily;
    final textStyle = prismTextStyle(
      size: PrismMetrics.approvalButtonTextSize,
      weight: FontWeight.w600,
      color: filled ? Theme.of(context).colorScheme.onPrimary : accent,
    ).copyWith(fontFamily: family);
    final padding = const EdgeInsets.symmetric(
      horizontal: PrismMetrics.approvalButtonHorizontalPadding,
    );
    final shape = RoundedRectangleBorder(
      borderRadius: BorderRadius.circular(PrismMetrics.approvalButtonRadius),
    );
    final minimumSize = const Size(0, PrismMetrics.approvalButtonHeight);
    if (filled) {
      final button = FilledButton(
        key: key,
        onPressed: onPressed,
        style: FilledButton.styleFrom(
          backgroundColor: accent,
          foregroundColor: Theme.of(context).colorScheme.onPrimary,
          disabledBackgroundColor: accent.withValues(alpha: 0.35),
          disabledForegroundColor: Theme.of(context).colorScheme.onPrimary
              .withValues(alpha: 0.6),
          padding: padding,
          minimumSize: minimumSize,
          tapTargetSize: MaterialTapTargetSize.shrinkWrap,
          shape: shape,
          textStyle: textStyle,
        ),
        child: Text(label, style: textStyle),
      );
      return Semantics(
        button: true,
        enabled: onPressed != null,
        label: semanticLabel,
        onTap: onPressed,
        child: ExcludeSemantics(child: button),
      );
    }
    final button = OutlinedButton(
      key: key,
      onPressed: onPressed,
      style: OutlinedButton.styleFrom(
        foregroundColor: accent,
        disabledForegroundColor: accent.withValues(alpha: 0.45),
        side: BorderSide(color: accent.withValues(alpha: 0.55)),
        padding: padding,
        minimumSize: minimumSize,
        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
        shape: shape,
        textStyle: textStyle,
      ),
      child: Text(label, style: textStyle),
    );
    return Semantics(
      button: true,
      enabled: onPressed != null,
      label: semanticLabel,
      onTap: onPressed,
      child: ExcludeSemantics(child: button),
    );
  }
}

class _SettledFooter extends StatelessWidget {
  const _SettledFooter({required this.request, required this.onDismiss});

  final PrismApprovalRequest request;
  final VoidCallback onDismiss;

  @override
  Widget build(BuildContext context) {
    final note = request.settlementNote;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (note != null)
          Expanded(
            child: PrismText(
              note,
              key: Key('approval_note_${request.requestId}'),
              size: PrismMetrics.approvalNoteSize,
              color: PrismColors.muted,
              height: 1.35,
            ),
          )
        else
          const Spacer(),
        const SizedBox(width: 8),
        TextButton(
          key: Key('approval_dismiss_${request.requestId}'),
          onPressed: onDismiss,
          style: TextButton.styleFrom(
            foregroundColor: PrismColors.muted,
            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3),
            minimumSize: const Size(0, 22),
            tapTargetSize: MaterialTapTargetSize.shrinkWrap,
          ),
          child: Text(
            tr('approval.hide'),
            style: prismTextStyle(
              size: PrismMetrics.approvalNoteSize,
              color: PrismColors.muted,
            ),
          ),
        ),
      ],
    );
  }
}
