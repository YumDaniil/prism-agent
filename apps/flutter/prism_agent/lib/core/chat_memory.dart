import '../i18n/prism_i18n.dart';

import 'package:flutter/foundation.dart';

import 'gateway_client.dart';

/// One compact record from Prism's chat-memory database.
class ChatMemoryEntry {
  const ChatMemoryEntry({
    required this.id,
    required this.sessionId,
    required this.kind,
    required this.text,
    required this.createdAt,
    required this.pinned,
    this.role,
  });

  final int id;
  final String sessionId;
  final String kind;
  final String? role;
  final String text;
  final DateTime createdAt;
  final bool pinned;

  factory ChatMemoryEntry.fromJson(Map<String, dynamic> json) {
    final id = json['id'];
    final sessionId = json['session_id'];
    final text = json['text'];
    final createdAt = json['created_at'];
    if (id is! num ||
        sessionId is! String ||
        text is! String ||
        createdAt is! num) {
      throw FormatException(tr('memory.error.invalid_record'));
    }
    return ChatMemoryEntry(
      id: id.toInt(),
      sessionId: sessionId,
      kind: json['kind'] is String ? json['kind'] as String : 'turn',
      role: json['role'] is String ? json['role'] as String : null,
      text: text,
      createdAt: DateTime.fromMillisecondsSinceEpoch(
        (createdAt.toDouble() * 1000).round(),
        isUtc: true,
      ).toLocal(),
      pinned: json['pinned'] == true,
    );
  }
}

/// A page of chat memory plus database-wide counters.
///
/// [totalEntries] and [sessionCount] always describe the whole database, even
/// when [entries] is filtered by a search query, matching the macOS reference.
class ChatMemorySnapshot {
  const ChatMemorySnapshot({
    required this.available,
    required this.databaseExists,
    required this.totalEntries,
    required this.sessionCount,
    required this.databaseSizeBytes,
    required this.entries,
    required this.canPin,
    required this.canDelete,
    required this.canClear,
    required this.reason,
  });

  final bool available;
  final bool databaseExists;
  final int totalEntries;
  final int sessionCount;
  final int databaseSizeBytes;
  final List<ChatMemoryEntry> entries;
  final bool canPin;
  final bool canDelete;
  final bool canClear;
  final String reason;

  factory ChatMemorySnapshot.fromJson(Map<String, dynamic> json) {
    final available = json['available'];
    final databaseExists = json['database_exists'];
    final total = json['total_entries'];
    final sessions = json['session_count'];
    final size = json['database_size_bytes'];
    final entries = json['entries'];
    if (available is! bool ||
        databaseExists is! bool ||
        total is! num ||
        sessions is! num ||
        size is! num ||
        entries is! List) {
      throw FormatException(tr('memory.error.incomplete_snapshot'));
    }
    final parsedEntries = <ChatMemoryEntry>[];
    for (final entry in entries) {
      if (entry is! Map<String, dynamic>) {
        throw FormatException(tr('memory.error.invalid_record'));
      }
      parsedEntries.add(ChatMemoryEntry.fromJson(entry));
    }
    return ChatMemorySnapshot(
      available: available,
      databaseExists: databaseExists,
      totalEntries: total.toInt(),
      sessionCount: sessions.toInt(),
      databaseSizeBytes: size.toInt(),
      entries: List<ChatMemoryEntry>.unmodifiable(parsedEntries),
      canPin: json['can_pin'] != false,
      canDelete: json['can_delete'] != false,
      canClear: json['can_clear'] != false,
      reason: json['reason'] is String ? json['reason'] as String : '',
    );
  }
}

/// Read/write client for `prism.memory.*`.
///
/// Every mutation is followed by a fresh snapshot, so counters and the list
/// always come from the core rather than from a locally edited copy.
class ChatMemoryController extends ChangeNotifier {
  ChatMemoryController({required this.gateway});

  final GatewayConnection gateway;

  ChatMemorySnapshot? _snapshot;
  bool _loading = false;
  String? _error;
  String? _actionError;
  bool _methodMissing = false;
  bool _pinUnavailable = false;
  bool _deleteUnavailable = false;
  bool _clearUnavailable = false;
  String _query = '';
  int _generation = 0;
  int? _lastDeleted;
  bool _disposed = false;

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }

  @override
  void notifyListeners() {
    if (!_disposed) {
      super.notifyListeners();
    }
  }

  ChatMemorySnapshot? get snapshot => _snapshot;
  bool get loading => _loading;
  String? get error => _error;

  /// A failed pin/delete/clear; shown inline so the list stays readable.
  String? get actionError => _actionError;
  bool get methodMissing => _methodMissing;
  bool get pinUnavailable => _pinUnavailable;
  bool get deleteUnavailable => _deleteUnavailable;
  bool get clearUnavailable => _clearUnavailable;
  String get query => _query;
  int? get lastDeleted => _lastDeleted;

  bool get supportsPin => (_snapshot?.canPin ?? false) && !_pinUnavailable;
  bool get supportsDelete =>
      (_snapshot?.canDelete ?? false) && !_deleteUnavailable;
  bool get supportsClear =>
      (_snapshot?.canClear ?? false) && !_clearUnavailable;

  bool get isReadOnly => !supportsPin && !supportsDelete && !supportsClear;

  Future<void> load({String query = '', bool force = false}) async {
    if (!force && query == _query && (_snapshot != null || _loading)) {
      return;
    }
    _query = query;
    final generation = ++_generation;
    _loading = true;
    _error = null;
    _actionError = null;
    _methodMissing = false;
    notifyListeners();
    try {
      final payload = await gateway.call(
        'prism.memory.snapshot',
        <String, dynamic>{'query': query, 'limit': 100},
      );
      if (generation != _generation) {
        return;
      }
      final snapshot = ChatMemorySnapshot.fromJson(payload);
      if (!snapshot.available) {
        _snapshot = null;
        _error = _reasonText(snapshot.reason);
      } else {
        _snapshot = snapshot;
      }
    } on GatewayRpcException catch (error) {
      if (generation != _generation) {
        return;
      }
      _snapshot = null;
      _methodMissing = error.isMethodNotFound;
      _error = _methodMissing
          ? tr('memory.error.unsupported')
          : tr('memory.error.read_failed', args: {'error': error.message});
    } on FormatException catch (error) {
      if (generation != _generation) {
        return;
      }
      _snapshot = null;
      _error = tr('memory.error.parse_failed', args: {'error': error.message});
    } catch (error) {
      if (generation != _generation) {
        return;
      }
      _snapshot = null;
      _error = tr('memory.error.read_failed', args: {'error': error});
    } finally {
      if (generation == _generation) {
        _loading = false;
        notifyListeners();
      }
    }
  }

  Future<bool> setPinned(int id, bool pinned) async {
    try {
      await gateway.call('prism.memory.pin', <String, dynamic>{
        'id': id,
        'pinned': pinned,
      });
    } on GatewayRpcException catch (error) {
      if (error.isMethodNotFound) {
        _pinUnavailable = true;
      }
      _actionError = error.isMethodNotFound
          ? tr('memory.error.pin_unsupported')
          : tr('memory.error.pin_failed', args: {'error': error.message});
      notifyListeners();
      return false;
    }
    await load(query: _query, force: true);
    return true;
  }

  Future<bool> deleteEntry(int id) async {
    try {
      final result = await gateway.call(
        'prism.memory.delete',
        <String, dynamic>{'id': id},
      );
      if (result['deleted'] != true) {
        _actionError = tr('memory.error.already_deleted');
        notifyListeners();
        return false;
      }
      _lastDeleted = 1;
    } on GatewayRpcException catch (error) {
      if (error.isMethodNotFound) {
        _deleteUnavailable = true;
      }
      _actionError = error.isMethodNotFound
          ? tr('memory.error.delete_unsupported')
          : tr('memory.error.delete_failed', args: {'error': error.message});
      notifyListeners();
      return false;
    }
    await load(query: _query, force: true);
    return true;
  }

  Future<int?> clearAll() async {
    try {
      final result = await gateway.call('prism.memory.clear', <String, dynamic>{
        'confirm': true,
      });
      final deleted = result['deleted'];
      _lastDeleted = deleted is num ? deleted.toInt() : null;
    } on GatewayRpcException catch (error) {
      if (error.isMethodNotFound) {
        _clearUnavailable = true;
      }
      _actionError = error.isMethodNotFound
          ? tr('memory.error.clear_unsupported')
          : tr('memory.error.clear_failed', args: {'error': error.message});
      notifyListeners();
      return null;
    }
    await load(query: _query, force: true);
    return _lastDeleted;
  }

  static String _reasonText(String reason) {
    return switch (reason) {
      'database_unreadable' => tr('memory.error.unreadable_file'),
      'memory_provider_unavailable' => tr('memory.error.provider_unavailable'),
      _ => tr(
        'memory.error.unavailable_reason',
        args: {
          'reason': reason.isEmpty ? tr('memory.error.no_reason') : reason,
        },
      ),
    };
  }
}

/// Text ranges matched by a word query, for highlighting.
class ChatMemoryMatch {
  const ChatMemoryMatch(this.start, this.end);

  final int start;
  final int end;
}

/// All word-token matches of [query] in [text], merged and sorted.
List<ChatMemoryMatch> chatMemoryMatches(String text, String query) {
  final tokens = RegExp(r'[\p{L}\p{N}_]+', unicode: true)
      .allMatches(query)
      .map((match) => match.group(0) ?? '')
      .where((token) => token.isNotEmpty)
      .toSet();
  if (tokens.isEmpty || text.isEmpty) {
    return const <ChatMemoryMatch>[];
  }
  final lowerText = text.toLowerCase();
  final ranges = <ChatMemoryMatch>[];
  for (final token in tokens) {
    final needle = token.toLowerCase();
    var index = lowerText.indexOf(needle);
    while (index >= 0) {
      ranges.add(ChatMemoryMatch(index, index + needle.length));
      index = lowerText.indexOf(needle, index + needle.length);
    }
  }
  if (ranges.isEmpty) {
    return const <ChatMemoryMatch>[];
  }
  ranges.sort((left, right) => left.start.compareTo(right.start));
  final merged = <ChatMemoryMatch>[ranges.first];
  for (final range in ranges.skip(1)) {
    final last = merged.last;
    if (range.start <= last.end) {
      if (range.end > last.end) {
        merged[merged.length - 1] = ChatMemoryMatch(last.start, range.end);
      }
    } else {
      merged.add(range);
    }
  }
  return merged;
}

/// `dd.MM.yyyy HH:mm`, the reference's memory timestamp (`Views.swift:5868`).
String formatChatMemoryDate(DateTime value) {
  String two(int number) => number.toString().padLeft(2, '0');
  return '${two(value.day)}.${two(value.month)}.${value.year} '
      '${two(value.hour)}:${two(value.minute)}';
}

/// File-size label used for the database counter.
String formatMemoryBytes(int bytes) {
  if (bytes < 0) {
    return '—';
  }
  if (bytes < 1024) {
    return tr('memory.bytes', args: {'bytes': bytes});
  }
  const units = <String>['memory.kb', 'memory.mb', 'memory.gb'];
  var value = bytes / 1024;
  var unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit++;
  }
  final digits = value >= 10 ? 0 : 1;
  return '${value.toStringAsFixed(digits).replaceAll('.', ',')} ${tr(units[unit])}';
}
