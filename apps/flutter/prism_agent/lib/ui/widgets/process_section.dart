import 'package:material_ui/material_ui.dart';

import '../../core/process_timeline.dart';
import '../../core/tool_activity.dart';
import '../../i18n/prism_i18n.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import 'prism_controls.dart';
import 'reasoning_block.dart';

/// The unified process block at the top of one assistant answer.
///
/// Mirrors `PrismReasoningSectionView`
/// (`apps/macos/Sources/PrismMacOS/PrismReasoningSection.swift:646–716`):
/// a 7 pt card, 10 pt inset, 3.5% accent fill and 13% accent border around a
/// chronology of reasoning fragments, commands and skills. The section starts
/// collapsed and every event keeps its own collapsed state, exactly like
/// `PrismReasoningSectionState` (`PrismReasoningSection.swift:575–594`).
class ProcessSection extends StatefulWidget {
  const ProcessSection({
    super.key,
    required this.timeline,
    required this.streaming,
    this.fontSize = 13,
  });

  /// The reference's static section title
  /// (`PrismProcessSectionCopy`, `PrismReasoningSection.swift:633–640`).
  static String get title => tr('process.tooltip');

  final ProcessTimeline timeline;

  /// True while the turn can still add reasoning deltas or tool events. The
  /// section itself has no spinner: a running tool carries its own state.
  final bool streaming;

  /// `PrismReasoningSectionView.fontSize` (`PrismReasoningSection.swift:650`).
  final double fontSize;

  @override
  State<ProcessSection> createState() => _ProcessSectionState();
}

class _ProcessSectionState extends State<ProcessSection> {
  bool _expanded = false;
  final Set<String> _expandedEvents = <String>{};

  void _toggleSection() {
    setState(() => _expanded = !_expanded);
  }

  void _toggleEvent(String eventId) {
    setState(() {
      if (!_expandedEvents.remove(eventId)) {
        _expandedEvents.add(eventId);
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    if (widget.timeline.isEmpty) {
      return const SizedBox.shrink();
    }
    final accent = Theme.of(context).colorScheme.primary;
    final events = widget.timeline.events;
    // A turn without tools is still one process block; it simply contains a
    // single reasoning fragment. This branch keeps the established
    // reasoning-card keys and title for that shape, while the chronology
    // below handles every turn that actually produced commands/skills.
    final reasoningOnly =
        !widget.timeline.hasActivities &&
        events.length == 1 &&
        events.single.kind == ProcessEventKind.reasoning;
    final title = reasoningOnly
        ? (widget.streaming
              ? ReasoningBlock.streamingTitle
              : ReasoningBlock.completedTitle)
        : ProcessSection.title;
    final card = Container(
      key: Key(reasoningOnly ? 'reasoning_block' : 'process_section'),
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
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          Semantics(
            button: true,
            expanded: _expanded,
            label: title,
            child: PrismPressable(
              key: Key(
                reasoningOnly ? 'reasoning_toggle' : 'process_section_toggle',
              ),
              onPressed: _toggleSection,
              builder: (context, hovered, focused) => Container(
                foregroundDecoration: focused
                    ? BoxDecoration(
                        borderRadius: BorderRadius.circular(4),
                        border: Border.all(
                          color: accent.withValues(alpha: 0.9),
                          width: 1.2,
                        ),
                      )
                    : null,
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
                            key: reasoningOnly
                                ? const Key('reasoning_chevron')
                                : null,
                            size: PrismMetrics.processChevronSize,
                            color: PrismColors.muted,
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(width: PrismMetrics.processHeaderSpacing),
                    Expanded(
                      child: PrismText(
                        title,
                        key: Key(
                          reasoningOnly
                              ? 'reasoning_title'
                              : 'process_section_title',
                        ),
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
            if (reasoningOnly)
              Padding(
                padding: const EdgeInsets.only(
                  left: PrismMetrics.processReasoningIndent,
                ),
                child: _ReasoningBody(
                  event: events.single,
                  fontSize: widget.fontSize,
                ),
              )
            else
              Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                mainAxisSize: MainAxisSize.min,
                spacing: PrismMetrics.processEventListSpacing,
                children: [
                  for (final event in events)
                    _ProcessEventTile(
                      key: ValueKey<String>(event.id),
                      event: event,
                      expanded: _expandedEvents.contains(event.id),
                      onToggle: () => _toggleEvent(event.id),
                      accent: accent,
                      fontSize: widget.fontSize,
                    ),
                ],
              ),
          ],
        ],
      ),
    );
    // The unified block answers to both names: `process_section` describes the
    // feature, `reasoning_block` keeps the established transcript contract.
    return reasoningOnly
        ? KeyedSubtree(key: const Key('process_section'), child: card)
        : card;
  }
}

/// The expanded reasoning body. The 420 pt viewport is this client's own
/// bound (the reference lets the transcript scroll); it keeps one enormous
/// fragment from making the answer unusable without hiding any text.
class _ReasoningBody extends StatelessWidget {
  const _ReasoningBody({required this.event, required this.fontSize});

  final ProcessEvent event;
  final double fontSize;

  @override
  Widget build(BuildContext context) {
    final bodySize = fontSize - 1 < PrismMetrics.processReasoningMinTextSize
        ? PrismMetrics.processReasoningMinTextSize
        : fontSize - 1;
    return ConstrainedBox(
      constraints: const BoxConstraints(
        maxHeight: PrismMetrics.reasoningBodyMaxHeight,
      ),
      child: SingleChildScrollView(
        key: const Key('reasoning_body_scroll'),
        child: SelectableText(
          event.text,
          key: const Key('reasoning_body'),
          style: prismTextStyle(
            size: bodySize,
            height: 1.45,
            color: PrismColors.muted,
          ),
        ),
      ),
    );
  }
}

/// One step of the chronology: its own header, type and collapsed body
/// (`PrismProcessEventView`, `PrismReasoningSection.swift:719–840`).
class _ProcessEventTile extends StatelessWidget {
  const _ProcessEventTile({
    super.key,
    required this.event,
    required this.expanded,
    required this.onToggle,
    required this.accent,
    required this.fontSize,
  });

  final ProcessEvent event;
  final bool expanded;
  final VoidCallback onToggle;
  final Color accent;
  final double fontSize;

  @override
  Widget build(BuildContext context) {
    return Container(
      key: Key('process_event_${event.id}'),
      padding: const EdgeInsets.symmetric(
        vertical: PrismMetrics.processEventPaddingVertical,
        horizontal: PrismMetrics.processEventPaddingHorizontal,
      ),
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
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          Semantics(
            button: true,
            expanded: expanded,
            label: '${event.typeTitle}: ${event.title}',
            child: PrismPressable(
              key: Key('process_event_toggle_${event.id}'),
              onPressed: onToggle,
              builder: (context, hovered, focused) => Container(
                foregroundDecoration: focused
                    ? BoxDecoration(
                        borderRadius: BorderRadius.circular(4),
                        border: Border.all(
                          color: accent.withValues(alpha: 0.9),
                          width: 1.2,
                        ),
                      )
                    : null,
                child: _EventHeader(event: event),
              ),
            ),
          ),
          if (expanded) ...[
            const SizedBox(height: PrismMetrics.processEventListSpacing),
            Padding(
              padding: const EdgeInsets.only(
                left: PrismMetrics.processReasoningIndent,
              ),
              child: _EventBody(event: event, fontSize: fontSize),
            ),
          ],
        ],
      ),
    );
  }
}

class _EventHeader extends StatelessWidget {
  const _EventHeader({required this.event});

  final ProcessEvent event;

  @override
  Widget build(BuildContext context) {
    final activity = event.activity;
    return Row(
      spacing: PrismMetrics.processEventHeaderSpacing,
      children: [
        SizedBox(
          width: PrismMetrics.processEventChevronFrameWidth,
          child: Icon(
            Icons.chevron_right_rounded,
            size: PrismMetrics.processEventChevronSize,
            color: PrismColors.dim,
          ),
        ),
        Icon(
          _iconFor(event),
          size: PrismMetrics.processEventIconSize,
          color: PrismColors.muted,
        ),
        Expanded(
          child: PrismText(
            event.title,
            size: PrismMetrics.processEventTitleSize,
            weight: FontWeight.w500,
            color: PrismColors.muted,
            height: 1.15,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
        ),
        if (activity != null)
          _StatusBadge(activity: activity, eventId: event.id),
        if (activity?.duration != null)
          PrismText(
            formatToolDuration(activity!.duration!),
            key: Key('tool_duration_${event.id}'),
            size: PrismMetrics.processDurationSize,
            monospaced: true,
            color: PrismColors.dim,
            height: 1.0,
          ),
        _TypeBadge(event: event),
      ],
    );
  }
}

class _EventBody extends StatelessWidget {
  const _EventBody({required this.event, required this.fontSize});

  final ProcessEvent event;
  final double fontSize;

  @override
  Widget build(BuildContext context) {
    switch (event.kind) {
      case ProcessEventKind.reasoning:
        final bodySize = fontSize - 1 < PrismMetrics.processReasoningMinTextSize
            ? PrismMetrics.processReasoningMinTextSize
            : fontSize - 1;
        return ConstrainedBox(
          constraints: const BoxConstraints(
            maxHeight: PrismMetrics.reasoningBodyMaxHeight,
          ),
          child: SingleChildScrollView(
            key: Key('process_reasoning_scroll_${event.id}'),
            child: SelectableText(
              event.text,
              key: Key('process_reasoning_body_${event.id}'),
              style: prismTextStyle(
                size: bodySize,
                height: 1.45,
                color: PrismColors.muted,
              ),
            ),
          ),
        );
      case ProcessEventKind.command:
      case ProcessEventKind.skill:
        final activity = event.activity;
        if (activity == null) {
          return const SizedBox.shrink();
        }
        return ToolActivityCard(activity: activity, fontSize: fontSize);
    }
  }
}

/// One executed command inside the process section.
///
/// Keeps the reference card's hierarchy (`PrismToolActivityCard`,
/// `PrismReasoningSection.swift:846–906`): a monospaced argument/command
/// surface, then an optional bounded output block, inside an 8 pt card with a
/// 6 pt radius. The status, duration and error row are this client's addition
/// for the requested live card state; the error is local to the card so the
/// answer bubble never turns red because one tool failed.
class ToolActivityCard extends StatelessWidget {
  const ToolActivityCard({
    super.key,
    required this.activity,
    this.fontSize = 13,
  });

  final ToolActivity activity;
  final double fontSize;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final bodySize = fontSize - 1 < PrismMetrics.processReasoningMinTextSize
        ? PrismMetrics.processReasoningMinTextSize
        : fontSize - 1;
    final error = activity.error?.trim();
    final result = activity.visibleResult;
    final code = activity.command?.trim().isNotEmpty == true
        ? activity.command!
        : activity.arguments;
    final statusLabel = switch (activity.status) {
      ToolActivityStatus.running => tr('process.running'),
      ToolActivityStatus.success => tr('process.done'),
      ToolActivityStatus.error => tr('process.error'),
    };
    return Semantics(
      container: true,
      label: tr(
        'process.tool_semantics',
        args: {'name': activity.name, 'status': statusLabel},
      ),
      child: Container(
        key: Key('tool_card_${activity.key}'),
        padding: const EdgeInsets.all(PrismMetrics.processToolCardPadding),
        decoration: BoxDecoration(
          color: Colors.black.withValues(
            alpha: PrismMetrics.processToolCardFillOpacity,
          ),
          borderRadius: BorderRadius.circular(
            PrismMetrics.processToolCardRadius,
          ),
          border: Border.all(
            color: accent.withValues(
              alpha: PrismMetrics.processToolCardBorderOpacity,
            ),
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          spacing: PrismMetrics.processEventListSpacing,
          children: [
            if (code.trim().isNotEmpty)
              _MonoSurface(
                text: code,
                textKey: Key(
                  activity.command?.trim().isNotEmpty == true
                      ? 'tool_command_${activity.key}'
                      : 'tool_arguments_${activity.key}',
                ),
                bodySize: bodySize,
                fillOpacity: PrismMetrics.processCodeBlockFillOpacity,
                horizontal: true,
              ),
            if (error != null && error.isNotEmpty) ...[
              _CardLabel(text: tr('process.error'), color: PrismColors.danger),
              _BoundedSurface(
                scrollKey: Key('tool_error_scroll_${activity.key}'),
                text: error,
                textKey: Key('tool_error_${activity.key}'),
                bodySize: bodySize,
                maxHeight: PrismMetrics.processToolErrorMaxHeight,
                fillOpacity: PrismMetrics.processToolErrorFillOpacity,
                borderColor: PrismColors.danger.withValues(
                  alpha: PrismMetrics.processToolErrorBorderOpacity,
                ),
                color: PrismColors.danger,
              ),
            ],
            if (result != null && result.isNotEmpty) ...[
              _CardLabel(text: tr('process.result')),
              _BoundedSurface(
                scrollKey: Key('tool_result_scroll_${activity.key}'),
                text: result,
                textKey: Key('tool_result_${activity.key}'),
                bodySize: bodySize,
                maxHeight: PrismMetrics.processResultMaxHeight,
                fillOpacity: PrismMetrics.processResultFillOpacity,
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _CardLabel extends StatelessWidget {
  const _CardLabel({required this.text, this.color});

  final String text;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    return PrismText(
      text,
      size: PrismMetrics.processResultLabelSize,
      weight: FontWeight.w600,
      color: color ?? PrismColors.muted,
      height: 1.1,
    );
  }
}

/// Horizontal, selectable monospaced surface for a command or arguments.
class _MonoSurface extends StatelessWidget {
  const _MonoSurface({
    required this.text,
    required this.textKey,
    required this.bodySize,
    required this.fillOpacity,
    required this.horizontal,
  });

  final String text;
  final Key textKey;
  final double bodySize;
  final double fillOpacity;
  final bool horizontal;

  @override
  Widget build(BuildContext context) {
    final child = Padding(
      padding: const EdgeInsets.all(PrismMetrics.processCodeBlockPadding),
      child: SelectableText(
        text,
        key: textKey,
        style: prismMonoStyle(fontSize: bodySize, color: PrismColors.text),
      ),
    );
    return Container(
      width: double.infinity,
      decoration: BoxDecoration(
        color: Colors.black.withValues(alpha: fillOpacity),
        borderRadius: BorderRadius.circular(
          PrismMetrics.processCodeBlockRadius,
        ),
      ),
      child: horizontal
          ? SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: child,
            )
          : child,
    );
  }
}

/// Vertical viewport for a result or an error. Long output scrolls inside the
/// card instead of stretching the message; the full text stays selectable.
class _BoundedSurface extends StatelessWidget {
  const _BoundedSurface({
    required this.scrollKey,
    required this.text,
    required this.textKey,
    required this.bodySize,
    required this.maxHeight,
    required this.fillOpacity,
    this.borderColor,
    this.color,
  });

  final Key scrollKey;
  final Key textKey;
  final String text;
  final double bodySize;
  final double maxHeight;
  final double fillOpacity;
  final Color? borderColor;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      decoration: BoxDecoration(
        color: Colors.black.withValues(alpha: fillOpacity),
        borderRadius: BorderRadius.circular(
          PrismMetrics.processCodeBlockRadius,
        ),
        border: borderColor == null ? null : Border.all(color: borderColor!),
      ),
      child: ConstrainedBox(
        constraints: BoxConstraints(maxHeight: maxHeight),
        child: Scrollbar(
          child: SingleChildScrollView(
            key: scrollKey,
            child: Padding(
              padding: const EdgeInsets.all(
                PrismMetrics.processCodeBlockPadding,
              ),
              child: SelectableText(
                text,
                key: textKey,
                style: prismMonoStyle(
                  fontSize: bodySize,
                  color: color ?? PrismColors.text,
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _StatusBadge extends StatelessWidget {
  const _StatusBadge({required this.activity, required this.eventId});

  final ToolActivity activity;
  final String eventId;

  @override
  Widget build(BuildContext context) {
    if (activity.historical) {
      return Container(
        key: Key('tool_status_$eventId'),
        padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
        decoration: BoxDecoration(
          color: PrismColors.muted.withValues(alpha: 0.10),
          borderRadius: BorderRadius.circular(999),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          spacing: 3,
          children: [
            Icon(
              Icons.history_rounded,
              size: PrismMetrics.processStatusBadgeSize,
              color: PrismColors.muted,
            ),
            PrismText(
              tr('process.from_history'),
              size: PrismMetrics.processStatusBadgeSize,
              weight: FontWeight.w600,
              color: PrismColors.muted,
              height: 1.0,
            ),
          ],
        ),
      );
    }
    final color = switch (activity.status) {
      ToolActivityStatus.running => Theme.of(context).colorScheme.primary,
      ToolActivityStatus.success => PrismColors.success,
      ToolActivityStatus.error => PrismColors.danger,
    };
    final icon = switch (activity.status) {
      ToolActivityStatus.running => Icons.sync_rounded,
      ToolActivityStatus.success => Icons.check_rounded,
      ToolActivityStatus.error => Icons.error_outline_rounded,
    };
    final label = switch (activity.status) {
      ToolActivityStatus.running => tr('process.running'),
      ToolActivityStatus.success => tr('process.done'),
      ToolActivityStatus.error => tr('process.error'),
    };
    return Container(
      key: Key('tool_status_$eventId'),
      padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.10),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        spacing: 3,
        children: [
          Icon(icon, size: PrismMetrics.processStatusBadgeSize, color: color),
          PrismText(
            label,
            size: PrismMetrics.processStatusBadgeSize,
            weight: FontWeight.w600,
            color: color,
            height: 1.0,
          ),
        ],
      ),
    );
  }
}

class _TypeBadge extends StatelessWidget {
  const _TypeBadge({required this.event});

  final ProcessEvent event;

  @override
  Widget build(BuildContext context) {
    return Container(
      key: Key('process_event_type_${event.id}'),
      padding: const EdgeInsets.symmetric(
        horizontal: PrismMetrics.processEventBadgeHorizontalPadding,
        vertical: PrismMetrics.processEventBadgeVerticalPadding,
      ),
      decoration: BoxDecoration(
        color: PrismColors.subtleFill,
        borderRadius: BorderRadius.circular(999),
      ),
      child: PrismText(
        event.typeTitle,
        size: PrismMetrics.processEventBadgeSize,
        weight: FontWeight.w600,
        color: PrismColors.dim,
        height: 1.1,
      ),
    );
  }
}

/// Russian display of a tool duration. Milliseconds below one second, one
/// decimal above it, and whole minutes for long calls.
String formatToolDuration(Duration duration) {
  final milliseconds = duration.inMilliseconds;
  if (milliseconds < 1000) {
    return tr('process.ms', args: {'value': milliseconds});
  }
  if (milliseconds < 60000) {
    final seconds = milliseconds / 1000;
    final text = seconds >= 10
        ? seconds.toStringAsFixed(0)
        : seconds.toStringAsFixed(1);
    return tr('process.seconds', args: {'value': text.replaceAll('.', ',')});
  }
  final minutes = duration.inMinutes;
  final seconds = duration.inSeconds % 60;
  return tr(
    'process.minutes_seconds',
    args: {'minutes': minutes, 'seconds': seconds.toString().padLeft(2, '0')},
  );
}

IconData _iconFor(ProcessEvent event) {
  switch (event.kind) {
    case ProcessEventKind.reasoning:
      return Icons.psychology_outlined;
    case ProcessEventKind.skill:
      return Icons.auto_awesome_rounded;
    case ProcessEventKind.command:
      return _toolIcon(event.activity?.name ?? '');
  }
}

/// Material stand-ins for `PrismToolDisplayName.symbol`
/// (`PrismReasoningSection.swift:546–567`); unknown tools keep a wrench.
IconData _toolIcon(String name) {
  switch (name.toLowerCase()) {
    case 'prism_terminal':
    case 'terminal':
    case 'terminal_execute':
      return Icons.terminal_rounded;
    case 'read_file':
    case 'file_read':
    case 'read':
      return Icons.description_outlined;
    case 'write_file':
    case 'file_write':
    case 'write':
      return Icons.edit_note_rounded;
    case 'delete_file':
    case 'file_delete':
      return Icons.delete_outline_rounded;
    case 'web_search':
    case 'search':
      return Icons.search_rounded;
    case 'web_extract':
    case 'extract':
      return Icons.public_rounded;
    case 'skill_view':
    case 'skills_list':
    case 'skill_manage':
      return Icons.auto_awesome_rounded;
    case 'memory':
    case 'memory_read':
    case 'memory_write':
      return Icons.psychology_outlined;
    case 'delegate':
    case 'delegation':
      return Icons.people_outline_rounded;
    default:
      return Icons.build_rounded;
  }
}
