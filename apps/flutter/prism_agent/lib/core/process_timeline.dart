import 'tool_activity.dart';

import '../i18n/prism_i18n.dart';

/// One step of an answer, in the order it happened.
///
/// Mirrors `PrismProcessEvent` in
/// `apps/macos/Sources/PrismMacOS/PrismReasoningSection.swift:167–241`:
/// reasoning carries one contiguous streamed fragment, a command carries a
/// tool call, and a skill is a `skill_view` / `skill_manage` call shown by the
/// skill's name.
enum ProcessEventKind { reasoning, command, skill }

class ProcessEvent {
  const ProcessEvent({
    required this.id,
    required this.kind,
    this.fragmentIndex,
    this.text = '',
    this.activity,
  });

  final String id;
  final ProcessEventKind kind;

  /// 1-based number of this reasoning fragment; null for tool events.
  final int? fragmentIndex;

  final String text;
  final ToolActivity? activity;

  /// Stable key used to fold a tool's `start` and `complete` into one event
  /// (`PrismReasoningSection.swift:195–201`).
  String? get activityKey => activity?.key;

  String get typeTitle {
    switch (kind) {
      case ProcessEventKind.reasoning:
        return tr('process.kind.reasoning');
      case ProcessEventKind.command:
        return tr('process.kind.command');
      case ProcessEventKind.skill:
        return tr('process.kind.skill');
    }
  }

  String get title {
    switch (kind) {
      case ProcessEventKind.reasoning:
        return tr('process.fragment', args: {'index': fragmentIndex ?? 1});
      case ProcessEventKind.command:
        final value = activity;
        return value == null
            ? tr('process.kind.command')
            : PrismToolNames.title(value.name);
      case ProcessEventKind.skill:
        final value = activity;
        if (value == null) {
          return tr('process.kind.skill');
        }
        return value.skillName ?? PrismToolNames.title(value.name);
    }
  }

  String get symbolName {
    switch (kind) {
      case ProcessEventKind.reasoning:
        return 'reasoning';
      case ProcessEventKind.skill:
        return 'skill';
      case ProcessEventKind.command:
        return activity?.name.toLowerCase() ?? 'tool';
    }
  }
}

/// Ordered event log shared by the live stream and saved-history projection.
///
/// Reasoning deltas coalesce into the fragment that is currently open. Any
/// other event closes it, so the next delta starts fragment N+1. Tool events
/// with the same call id update their existing event instead of appending a
/// second block when the completion arrives
/// (`PrismReasoningSection.swift:243–309`).
class ProcessTimeline {
  ProcessTimeline();

  final List<ProcessEvent> _events = <ProcessEvent>[];
  int _reasoningFragments = 0;
  int _revision = 0;

  List<ProcessEvent> get events => List<ProcessEvent>.unmodifiable(_events);

  bool get isEmpty => _events.isEmpty;

  bool get isNotEmpty => _events.isNotEmpty;

  /// Bumped on every mutation; the transcript uses it to notice tool-only
  /// updates that do not change any text length.
  int get revision => _revision;

  bool get hasActivities =>
      _events.any((event) => event.kind != ProcessEventKind.reasoning);

  /// The same reasoning chronology with tool and skill events removed.
  ///
  /// Used when the reader turned «Показывать сообщения инструментов» off: the
  /// answer's reasoning stays in its original fragments and order, while the
  /// command cards disappear from the feed (`Views.swift:1548`).
  ProcessTimeline withoutActivities() {
    if (!hasActivities) {
      return this;
    }
    final filtered = ProcessTimeline();
    for (final event in _events) {
      if (event.kind == ProcessEventKind.reasoning) {
        filtered._events.add(event);
      }
    }
    filtered._reasoningFragments = _reasoningFragments;
    return filtered;
  }

  List<ToolActivity> get activities => _events
      .where((event) => event.activity != null)
      .map((event) => event.activity!)
      .toList(growable: false);

  /// The reasoning channel as one string, for saved-turn fallbacks.
  String get reasoning => _events
      .where((event) => event.kind == ProcessEventKind.reasoning)
      .map((event) => event.text)
      .join('\n\n');

  void appendReasoning(String delta) {
    if (delta.isEmpty) {
      return;
    }
    if (_events.isNotEmpty && _events.last.kind == ProcessEventKind.reasoning) {
      final last = _events.last;
      _events[_events.length - 1] = ProcessEvent(
        id: last.id,
        kind: last.kind,
        fragmentIndex: last.fragmentIndex,
        text: last.text + delta,
      );
      _revision++;
      return;
    }
    _reasoningFragments++;
    _events.add(
      ProcessEvent(
        id: 'reasoning-$_reasoningFragments',
        kind: ProcessEventKind.reasoning,
        fragmentIndex: _reasoningFragments,
        text: delta,
      ),
    );
    _revision++;
  }

  /// Append a trimmed reasoning block from a final result or saved history.
  /// An identical consecutive block is a duplicate projection, not a second
  /// fragment (`PrismReasoningSection.swift:277–291`).
  void appendReasoningBlock(String text) {
    final trimmed = text.trim();
    if (trimmed.isEmpty) {
      return;
    }
    if (_events.isNotEmpty &&
        _events.last.kind == ProcessEventKind.reasoning &&
        _events.last.text.trim() == trimmed) {
      return;
    }
    _reasoningFragments++;
    _events.add(
      ProcessEvent(
        id: 'reasoning-$_reasoningFragments',
        kind: ProcessEventKind.reasoning,
        fragmentIndex: _reasoningFragments,
        text: trimmed,
      ),
    );
    _revision++;
  }

  void apply(ToolActivity activity) {
    final key = activity.key;
    // A provider may omit the call id. Folding by `name|arguments` alone would
    // erase a second identical command, so a start/complete pair only merges
    // with the currently running card of that signature. A real call id
    // always addresses the same card, including a late start frame.
    final index = _events.indexWhere((event) {
      if (event.activityKey != key) {
        return false;
      }
      if (activity.id.isNotEmpty) {
        return true;
      }
      return event.activity?.status == ToolActivityStatus.running;
    });
    if (index >= 0) {
      final current = _events[index];
      final merged = current.activity!.merge(activity);
      _events[index] = ProcessEvent(
        id: current.id,
        kind: merged.isSkillTool
            ? ProcessEventKind.skill
            : ProcessEventKind.command,
        activity: merged,
      );
      _revision++;
      return;
    }
    final kind = activity.isSkillTool
        ? ProcessEventKind.skill
        : ProcessEventKind.command;
    _events.add(
      ProcessEvent(id: '${kind.name}-$key', kind: kind, activity: activity),
    );
    _revision++;
  }

  /// A reasoning-only timeline, used by transcript rows that predate the
  /// structured event log and by restored messages that carry `reasoning`
  /// but no tool activity.
  static ProcessTimeline fromReasoning(String text) {
    final timeline = ProcessTimeline();
    timeline.appendReasoningBlock(text);
    return timeline;
  }
}
