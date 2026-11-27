import '../i18n/prism_i18n.dart';

import 'dart:convert';

/// One tool call as the transcript shows it inside the process section.
///
/// Mirrors `PrismToolActivity` in
/// `apps/macos/Sources/PrismMacOS/PrismReasoningSection.swift:84–129`, plus
/// the error and timing fields this client needs to render the card's state:
/// `status`, `error`, `startedAt`, `finishedAt` and `duration`.
enum ToolActivityStatus { running, success, error }

class ToolActivity {
  const ToolActivity({
    required this.id,
    required this.name,
    this.arguments = '',
    this.command,
    this.result,
    this.error,
    this.status = ToolActivityStatus.running,
    this.startedAt,
    this.finishedAt,
    this.duration,
    this.historical = false,
  });

  /// `tool_call_id` from `prism.execution.tool`; empty for providers that do
  /// not issue one. [key] then falls back to `name|arguments`, exactly like
  /// the Swift event log's `activityKey`
  /// (`PrismReasoningSection.swift:196–201`).
  final String id;
  final String name;

  /// Readable arguments (pretty JSON or a plain command line).
  final String arguments;

  /// The `command` field of a terminal call, shown without the JSON wrapper
  /// (`PrismReasoningSection.swift:863–871`).
  final String? command;

  /// Bounded result/preview from the tool.
  final String? result;

  /// Human-readable failure, when the core reported one.
  final String? error;

  final ToolActivityStatus status;
  final DateTime? startedAt;
  final DateTime? finishedAt;
  final Duration? duration;

  /// True for a call read back from persisted history: the row carries the
  /// name and arguments but not the outcome, so the card must not claim
  /// «Готово» or an error it never saw.
  final bool historical;

  String get key => id.isNotEmpty ? id : '$name|$arguments';

  /// `skill_view` / `skill_manage` are skills in the chronology, even when a
  /// start event arrives before the argument payload
  /// (`PrismReasoningSection.swift:116–121`).
  bool get isSkillTool {
    final normalized = name.toLowerCase();
    return normalized == 'skill_view' || normalized == 'skill_manage';
  }

  /// Skill name from `skill_view` / `skill_manage` arguments.
  String? get skillName {
    if (!isSkillTool) {
      return null;
    }
    try {
      final decoded = jsonDecode(arguments.trim());
      if (decoded is Map) {
        for (final key in const <String>['name', 'skill']) {
          final value = decoded[key];
          if (value is String && value.trim().isNotEmpty) {
            return value.trim();
          }
        }
      }
    } on FormatException {
      return null;
    }
    return null;
  }

  bool get hasError => status == ToolActivityStatus.error;

  /// The result the card shows: never a duplicate of the arguments, and never
  /// an empty block (`PrismReasoningSection.swift:852–858`).
  String? get visibleResult {
    final text = result?.trim();
    if (text == null || text.isEmpty) {
      return null;
    }
    if (text == arguments.trim() || text == command?.trim()) {
      return null;
    }
    return text;
  }

  ToolActivity merge(ToolActivity next) {
    // A late start frame must not downgrade a completed card.
    final mergedStatus =
        next.status == ToolActivityStatus.running &&
            status != ToolActivityStatus.running
        ? status
        : next.status;
    final mergedStarted = startedAt ?? next.startedAt;
    final mergedFinished = next.finishedAt ?? finishedAt;
    final mergedDuration =
        next.duration ??
        duration ??
        (mergedStarted != null && mergedFinished != null
            ? mergedFinished.difference(mergedStarted)
            : null);
    return ToolActivity(
      id: id.isNotEmpty ? id : next.id,
      name: next.name.isNotEmpty ? next.name : name,
      arguments: next.arguments.isNotEmpty ? next.arguments : arguments,
      command: _nonEmpty(next.command) ?? command,
      result: _nonEmpty(next.result) ?? result,
      error: _nonEmpty(next.error) ?? error,
      status: mergedStatus,
      startedAt: mergedStarted,
      finishedAt: mergedFinished,
      duration: mergedDuration,
      historical: historical,
    );
  }

  /// Parse one `prism.execution.tool` payload. Unknown keys are ignored so a
  /// newer core can add fields without a client release.
  static ToolActivity fromPayload(
    Map<String, dynamic> payload, {
    DateTime? receivedAt,
  }) {
    final rawName = payload['name'];
    final name = rawName is String && rawName.trim().isNotEmpty
        ? rawName.trim()
        : 'tool';
    final rawId = payload['tool_call_id'];
    final id = rawId is String ? rawId.trim() : '';

    final rawArguments = payload['arguments'];
    final arguments = toolValueToText(rawArguments);
    final command = _commandFrom(rawArguments);

    final rawResult = payload['result'];
    final result = rawResult == null ? null : toolValueToText(rawResult);
    final rawError = payload['error'];
    final error = rawError == null ? null : toolValueToText(rawError).trim();

    final phase = (payload['phase']?.toString() ?? 'start').toLowerCase();
    final explicitStatus = payload['status']?.toString().toLowerCase();
    final flaggedError = payload['is_error'] == true;
    final hasError =
        flaggedError ||
        (error != null && error.isNotEmpty) ||
        explicitStatus == 'error' ||
        explicitStatus == 'failed' ||
        phase == 'error' ||
        phase == 'failed';
    final completed =
        phase == 'complete' ||
        phase == 'end' ||
        phase == 'completed' ||
        explicitStatus == 'success' ||
        explicitStatus == 'completed' ||
        hasError;

    final status = hasError
        ? ToolActivityStatus.error
        : completed
        ? ToolActivityStatus.success
        : ToolActivityStatus.running;

    var startedAt = parseToolTimestamp(payload['started_at']);
    var finishedAt = parseToolTimestamp(payload['finished_at']);
    if (status == ToolActivityStatus.running && startedAt == null) {
      // A core that predates the timing fields still gets a usable duration:
      // the client remembers when the start frame arrived and subtracts it
      // from the completion's arrival time.
      startedAt = receivedAt;
    }
    if (status != ToolActivityStatus.running && finishedAt == null) {
      finishedAt = receivedAt;
    }
    Duration? duration = _payloadDuration(payload);
    if (duration == null && startedAt != null && finishedAt != null) {
      duration = finishedAt.difference(startedAt);
    }
    if (startedAt == null &&
        duration != null &&
        finishedAt != null &&
        duration > Duration.zero) {
      startedAt = finishedAt.subtract(duration);
    }

    return ToolActivity(
      id: id,
      name: name,
      arguments: arguments,
      command: command,
      result: result,
      error: error != null && error.isNotEmpty ? error : null,
      status: status,
      startedAt: startedAt,
      finishedAt: finishedAt,
      duration: duration,
    );
  }

  static String? _nonEmpty(String? value) {
    final text = value?.trim();
    return text == null || text.isEmpty ? null : value;
  }

  static String? _commandFrom(Object? arguments) {
    if (arguments is Map) {
      final value = arguments['command'];
      if (value is String && value.trim().isNotEmpty) {
        return value;
      }
    }
    return null;
  }

  static Duration? _payloadDuration(Map<String, dynamic> payload) {
    final milliseconds = payload['duration_ms'];
    if (milliseconds is num && milliseconds >= 0) {
      return Duration(milliseconds: milliseconds.round());
    }
    final seconds = payload['duration'];
    if (seconds is num && seconds >= 0) {
      return Duration(milliseconds: (seconds * 1000).round());
    }
    return null;
  }
}

/// `PrismToolArguments.readableText` (`PrismReasoningSection.swift:134–148`):
/// scalars stay text, maps and lists become pretty JSON, and an odd value is
/// still printed instead of disappearing behind a failed cast.
String toolValueToText(Object? value) {
  if (value == null) {
    return '';
  }
  if (value is String) {
    return value;
  }
  try {
    return const JsonEncoder.withIndent('  ').convert(_normalizeJson(value));
  } on JsonUnsupportedObjectError {
    return value.toString();
  }
}

Object? _normalizeJson(Object? value) {
  if (value == null || value is num || value is bool || value is String) {
    return value;
  }
  if (value is Map) {
    final entries =
        value.entries
            .map((entry) => MapEntry(entry.key.toString(), entry.value))
            .toList()
          ..sort((left, right) => left.key.compareTo(right.key));
    return <String, Object?>{
      for (final entry in entries) entry.key: _normalizeJson(entry.value),
    };
  }
  if (value is Iterable) {
    return value.map(_normalizeJson).toList(growable: false);
  }
  return value.toString();
}

/// Epoch seconds (or milliseconds) or an ISO-8601 string from the core.
DateTime? parseToolTimestamp(Object? raw) {
  if (raw is num) {
    final value = raw.toDouble();
    if (value <= 0) {
      return null;
    }
    final milliseconds = value > 100000000000
        ? value.round()
        : (value * 1000).round();
    return DateTime.fromMillisecondsSinceEpoch(milliseconds);
  }
  if (raw is String && raw.trim().isNotEmpty) {
    return DateTime.tryParse(raw.trim())?.toLocal();
  }
  return null;
}

/// Display names from `PrismToolDisplayName.title`
/// (`PrismReasoningSection.swift:518–544`). Unknown names are shown verbatim.
abstract final class PrismToolNames {
  static String title(String name) {
    switch (name.toLowerCase()) {
      case 'prism_terminal':
      case 'terminal':
      case 'terminal_execute':
        return tr('tool.name.terminal');
      case 'read_file':
      case 'file_read':
      case 'read':
        return tr('tool.name.read_file');
      case 'write_file':
      case 'file_write':
      case 'write':
        return tr('tool.name.write_file');
      case 'delete_file':
      case 'file_delete':
        return tr('tool.name.delete_file');
      case 'web_search':
      case 'search':
        return tr('tool.name.web_search');
      case 'web_extract':
      case 'extract':
        return tr('tool.name.read_page');
      case 'skill_view':
      case 'skills_list':
        return tr('tool.name.view_skill');
      case 'skill_manage':
        return tr('tool.name.manage_skill');
      case 'memory':
      case 'memory_read':
      case 'memory_write':
        return tr('tool.name.memory');
      case 'delegate':
      case 'delegation':
        return tr('tool.name.subagent');
      default:
        return name;
    }
  }
}
