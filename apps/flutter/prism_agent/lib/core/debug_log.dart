import 'package:flutter/foundation.dart';

/// Severity of a diagnostic line. Kept deliberately small: the skeleton only
/// needs to distinguish normal protocol traffic from something that went wrong.
enum DebugLevel { info, warning, error }

/// One timestamped diagnostic entry shown in the in-app debug panel.
@immutable
class DebugEntry {
  const DebugEntry({
    required this.timestamp,
    required this.level,
    required this.message,
  });

  final DateTime timestamp;
  final DebugLevel level;
  final String message;

  String get formattedTime {
    final local = timestamp.toLocal();
    String two(int value) => value.toString().padLeft(2, '0');
    return '${two(local.hour)}:${two(local.minute)}:${two(local.second)}';
  }
}

/// Bounded application log. The UI observes this object; the gateway client
/// pushes protocol and process diagnostics into it through [add].
class DebugLog extends ChangeNotifier {
  DebugLog({this.capacity = 200});

  final int capacity;
  final List<DebugEntry> _entries = <DebugEntry>[];

  List<DebugEntry> get entries => List<DebugEntry>.unmodifiable(_entries);

  int get errorCount =>
      _entries.where((entry) => entry.level == DebugLevel.error).length;

  void add(String message, {DebugLevel level = DebugLevel.info}) {
    final trimmed = message.trim();
    if (trimmed.isEmpty) {
      return;
    }
    _entries.add(
      DebugEntry(timestamp: DateTime.now(), level: level, message: trimmed),
    );
    if (_entries.length > capacity) {
      _entries.removeRange(0, _entries.length - capacity);
    }
    notifyListeners();
  }

  void error(String message) => add(message, level: DebugLevel.error);

  void warning(String message) => add(message, level: DebugLevel.warning);

  void clear() {
    if (_entries.isEmpty) {
      return;
    }
    _entries.clear();
    notifyListeners();
  }
}
