import 'package:material_ui/material_ui.dart';

import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import '../../i18n/prism_i18n.dart';

/// Collapsed reasoning card shown above an assistant answer.
///
/// The transcript now renders every process through [ProcessSection], which
/// keeps this widget's exact keys, title and geometry for a reasoning-only
/// turn. This class remains as the standalone reasoning-block API (and the
/// source of the two title strings) so existing callers and tests do not
/// depend on the process model.
///
/// The geometry comes from `PrismReasoningSectionView` in
/// `PrismReasoningSection.swift:646–716`: a 7 pt card, 10 pt inset, 3.5%
/// accent fill and 13% accent border, a 9 pt semibold chevron in a 10 pt
/// frame, a 6 pt gap and a 10 pt semibold title. The expanded reasoning text
/// is 12 pt `muted`, the same `max(10, fontSize - 1)` rule the reference uses
/// for a reasoning event (`PrismReasoningSection.swift:781`).
///
/// The reference has one static section title because it groups reasoning with
/// commands and skills. A reasoning-only card has no such ambiguity, so the
/// title also carries the state: ["Размышляет…"] while deltas are still
/// arriving and ["Размышления"] once the turn settles. The block never exists
/// without text, and the collapsed/expanded choice lives in this state object,
/// which the transcript preserves for the lifetime of one message.
class ReasoningBlock extends StatefulWidget {
  const ReasoningBlock({
    super.key,
    required this.reasoning,
    required this.streaming,
    this.fontSize = 13,
  });

  /// The reasoning channel, never the answer channel.
  final String reasoning;

  /// True while the turn's `prism.execution.reasoning` deltas may still arrive.
  final bool streaming;

  /// `PrismReasoningSectionView.fontSize` (`PrismReasoningSection.swift:650`),
  /// inherited from the transcript setting. The reasoning body uses
  /// `max(10, fontSize - 1)`.
  final double fontSize;

  /// Header copy for the two visible states (`PrismReasoningSection.swift:653`,
  /// `PrismProcessSectionCopy`). Empty reasoning is handled by [MessageBubble]:
  /// no block is built at all.
  static String get streamingTitle => tr('reasoning.streaming');
  static String get completedTitle => tr('reasoning.completed');

  @override
  State<ReasoningBlock> createState() => _ReasoningBlockState();
}

class _ReasoningBlockState extends State<ReasoningBlock> {
  /// `PrismReasoningSectionState.isExpanded` starts false
  /// (`PrismReasoningSection.swift:575–577`).
  bool _expanded = false;

  String get _title => widget.streaming
      ? ReasoningBlock.streamingTitle
      : ReasoningBlock.completedTitle;

  void _toggle() {
    setState(() => _expanded = !_expanded);
  }

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final text = widget.reasoning.trim();
    final bodySize =
        widget.fontSize - 1 < PrismMetrics.processReasoningMinTextSize
        ? PrismMetrics.processReasoningMinTextSize
        : widget.fontSize - 1;
    if (text.isEmpty) {
      return const SizedBox.shrink();
    }
    return Container(
      key: const Key('reasoning_block'),
      padding: const EdgeInsets.all(PrismMetrics.processCardPadding),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: PrismMetrics.processCardFillOpacity),
        borderRadius: BorderRadius.circular(PrismMetrics.processCardRadius),
        border: Border.all(
          color: accent.withValues(
            alpha: PrismMetrics.processCardBorderOpacity,
          ),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Semantics(
            button: true,
            expanded: _expanded,
            label: _title,
            child: MouseRegion(
              cursor: SystemMouseCursors.click,
              child: GestureDetector(
                key: const Key('reasoning_toggle'),
                behavior: HitTestBehavior.opaque,
                onTap: _toggle,
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SizedBox(
                      width: PrismMetrics.processChevronFrameWidth,
                      child: Padding(
                        padding: const EdgeInsets.only(top: 1),
                        child: AnimatedRotation(
                          turns: _expanded ? 0.25 : 0,
                          duration: const Duration(milliseconds: 120),
                          child: Icon(
                            Icons.chevron_right_rounded,
                            key: const Key('reasoning_chevron'),
                            size: PrismMetrics.processChevronSize,
                            color: PrismColors.muted,
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(width: PrismMetrics.processHeaderSpacing),
                    Expanded(
                      child: PrismText(
                        _title,
                        key: const Key('reasoning_title'),
                        size: PrismMetrics.processTitleSize,
                        weight: FontWeight.w600,
                        color: PrismColors.text,
                        height: 1.2,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
          if (_expanded) ...[
            const SizedBox(height: PrismMetrics.processSectionSpacing),
            Padding(
              padding: const EdgeInsets.only(
                left: PrismMetrics.processReasoningIndent,
              ),
              child: ConstrainedBox(
                constraints: const BoxConstraints(
                  maxHeight: PrismMetrics.reasoningBodyMaxHeight,
                ),
                child: SingleChildScrollView(
                  key: const Key('reasoning_body_scroll'),
                  child: SelectableText(
                    text,
                    key: const Key('reasoning_body'),
                    style: prismTextStyle(
                      size: bodySize,
                      height: 1.45,
                      color: PrismColors.muted,
                    ),
                  ),
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }
}
