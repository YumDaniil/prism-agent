import 'dart:async';

import '../i18n/prism_i18n.dart';

import 'package:flutter/foundation.dart';

import 'chat_controller.dart';
import 'gateway_client.dart';

/// One `prism.search.messages` (or title-only `prism.search.sessions`) hit:
/// a stored message whose text matches the sidebar query, or a chat whose
/// title does, plus the chat it belongs to.
///
/// [sessionId] is the core's durable `session.list` id, never the client's
/// local chat id; [messageId] is the `messages.id` row, which is also the
/// `row_id` a history read forwards, so the transcript can address exactly
/// this turn.
class MessageSearchHit {
  const MessageSearchHit({
    required this.sessionId,
    required this.sessionTitle,
    required this.messageId,
    required this.role,
    required this.snippet,
    required this.query,
    this.highlights = const <SnippetHighlight>[],
    this.timestamp,
    this.session,
  });

  final String sessionId;
  final String sessionTitle;
  final int messageId;
  final String role;
  final String snippet;
  final String query;
  final List<SnippetHighlight> highlights;
  final DateTime? timestamp;

  /// The chat row a title hit addresses, built from the RPC answer. Null for a
  /// message hit: its chat is the one the sidebar already lists.
  final ChatSession? session;

  /// True when the match is the chat's title, not one of its messages
  /// (`prism.search.sessions`). Such a hit opens the chat and highlights
  /// nothing; [messageId] is [titleHitMessageId], never a real row.
  bool get isTitleHit => messageId == titleHitMessageId;

  /// Address for a title hit. `messages.id` is a positive rowid, so 0 can
  /// never collide with one.
  static const int titleHitMessageId = 0;

  /// Honest display name: the core may store an empty title.
  String get chatTitle => sessionTitle.trim().isEmpty
      ? tr('session.untitled')
      : sessionTitle.trim();

  /// Snippet split into plain and matched runs, clamped to the string so a
  /// malformed range can never throw inside a build.
  List<SearchSnippetPart> get parts {
    if (highlights.isEmpty) {
      return <SearchSnippetPart>[SearchSnippetPart(snippet, matched: false)];
    }
    final ranges = <SnippetHighlight>[...highlights]
      ..sort((left, right) => left.start.compareTo(right.start));
    final parts = <SearchSnippetPart>[];
    var cursor = 0;
    for (final range in ranges) {
      final start = range.start.clamp(0, snippet.length);
      final end = range.end.clamp(0, snippet.length);
      if (end <= start || start < cursor) {
        continue;
      }
      if (start > cursor) {
        parts.add(SearchSnippetPart(snippet.substring(cursor, start)));
      }
      parts.add(
        SearchSnippetPart(snippet.substring(start, end), matched: true),
      );
      cursor = end;
    }
    if (cursor < snippet.length) {
      parts.add(SearchSnippetPart(snippet.substring(cursor)));
    }
    return parts.isEmpty
        ? <SearchSnippetPart>[SearchSnippetPart(snippet)]
        : parts;
  }
}

class SnippetHighlight {
  const SnippetHighlight({required this.start, required this.end});

  final int start;
  final int end;
}

class SearchSnippetPart {
  const SearchSnippetPart(this.text, {this.matched = false});

  final String text;
  final bool matched;
}

/// Parses the RPC payload without trusting types the core never promised.
/// A row missing an id or a chat is skipped rather than drawn as a blank hit.
List<MessageSearchHit> parseMessageSearchResults(
  Map<String, dynamic> payload, {
  required String query,
}) {
  final raw = payload['results'];
  if (raw is! List) {
    return const <MessageSearchHit>[];
  }
  final hits = <MessageSearchHit>[];
  for (final item in raw) {
    if (item is! Map) {
      continue;
    }
    final sessionId = item['session_id']?.toString().trim() ?? '';
    final messageId = item['message_id'];
    if (sessionId.isEmpty || messageId is! num) {
      continue;
    }
    final highlights = <SnippetHighlight>[];
    final rawRanges = item['highlights'];
    if (rawRanges is List) {
      for (final range in rawRanges) {
        if (range is Map && range['start'] is num && range['end'] is num) {
          highlights.add(
            SnippetHighlight(
              start: (range['start'] as num).toInt(),
              end: (range['end'] as num).toInt(),
            ),
          );
        }
      }
    }
    hits.add(
      MessageSearchHit(
        sessionId: sessionId,
        sessionTitle: item['session_title']?.toString() ?? '',
        messageId: messageId.toInt(),
        role: item['role']?.toString() ?? '',
        snippet: (item['snippet']?.toString() ?? '').trim(),
        query: query,
        highlights: highlights,
        timestamp: _searchTimestamp(item['timestamp']),
      ),
    );
  }
  return hits;
}

DateTime? _searchTimestamp(Object? raw) {
  if (raw is num && raw > 0) {
    final value = raw.toDouble();
    return DateTime.fromMillisecondsSinceEpoch(
      value > 100000000000 ? value.round() : (value * 1000).round(),
    );
  }
  return null;
}

/// Parses `prism.search.sessions`. Only the chat identity is trusted: a row
/// without an id is skipped, and an empty title still yields a hit because the
/// sidebar prefers the title it already holds for that chat.
List<MessageSearchHit> parseSessionSearchResults(
  Map<String, dynamic> payload, {
  required String query,
}) {
  final raw = payload['results'];
  if (raw is! List) {
    return const <MessageSearchHit>[];
  }
  final hits = <MessageSearchHit>[];
  for (final item in raw) {
    if (item is! Map) {
      continue;
    }
    final sessionId = item['session_id']?.toString().trim() ?? '';
    if (sessionId.isEmpty) {
      continue;
    }
    final title = item['title']?.toString().trim() ?? '';
    // The sidebar loads rows in pages and may lack this chat: `session.list`
    // by exact title is how the client gets its local row — and the title the
    // chat was stored under.
    final placeholder = ChatSession(
      id: 'search-$sessionId',
      storedId: sessionId,
    );
    if (title.isNotEmpty) {
      placeholder.title = title;
    }
    hits.add(
      MessageSearchHit(
        sessionId: sessionId,
        sessionTitle: title,
        messageId: MessageSearchHit.titleHitMessageId,
        role: '',
        snippet: title,
        query: query,
        timestamp: _searchTimestamp(item['last_active']),
        session: placeholder,
      ),
    );
  }
  return hits;
}

/// `dd.MM, HH:mm` — compact enough for a 268 pt sidebar and still a real date.
String formatMessageSearchDate(DateTime value) {
  String two(int number) => number.toString().padLeft(2, '0');
  final local = value.toLocal();
  return '${two(local.day)}.${two(local.month)}, '
      '${two(local.hour)}:${two(local.minute)}';
}

typedef MessageSearchLoader = Future<List<MessageSearchHit>> Function(
  String query,
);

/// Drives the sidebar's message search.
///
/// The contract the UI relies on: a query needs [minimumQueryLength] trimmed
/// characters, the request waits [debounce], and every new keystroke invalidates
/// the in-flight one — a slow answer for "пои" can never overwrite the answer
/// for "поиск". [query] itself changes immediately so title filtering stays
/// instant while message hits are still loading.
class SessionSearchController extends ChangeNotifier {
  SessionSearchController({
    required this.loader,
    this.debounce = const Duration(milliseconds: 250),
    this.minimumQueryLength = 2,
    this.limit = 50,
  });

  final MessageSearchLoader loader;
  final Duration debounce;
  final int minimumQueryLength;
  final int limit;

  String _query = '';
  List<MessageSearchHit> _hits = const <MessageSearchHit>[];
  Timer? _timer;
  int _generation = 0;
  bool _loading = false;
  String? _error;
  bool _disposed = false;

  String get query => _query;

  bool get isActive => _query.trim().length >= minimumQueryLength;

  bool get isLoading => _loading;

  String? get error => _error;

  List<MessageSearchHit> get hits => _hits;

  /// Called from the text field's listener. `null` work is skipped so a
  /// rebuild-only keystroke does not restart the debounce timer.
  void updateQuery(String value) {
    if (value == _query) {
      return;
    }
    _query = value;
    _timer?.cancel();
    final generation = ++_generation;
    if (!isActive) {
      _loading = false;
      _error = null;
      _hits = const <MessageSearchHit>[];
      _notify();
      return;
    }
    _loading = true;
    _error = null;
    _notify();
    _timer = Timer(debounce, () => _run(_query.trim(), generation));
  }

  Future<void> _run(String needle, int generation) async {
    _loading = true;
    _error = null;
    _notify();
    try {
      final hits = await loader(needle);
      if (generation != _generation || _disposed) {
        return;
      }
      _hits = List<MessageSearchHit>.unmodifiable(hits.take(limit));
      _error = null;
    } on Object catch (error) {
      if (generation != _generation || _disposed) {
        return;
      }
      _hits = const <MessageSearchHit>[];
      _error = _describe(error);
    } finally {
      if (generation == _generation && !_disposed) {
        _loading = false;
        _notify();
      }
    }
  }

  /// A missing RPC is a version gap, not a failure: say so instead of an
  /// empty list that would claim nothing matched.
  static String _describe(Object error) {
    if (error is GatewayRpcException && error.isMethodNotFound) {
      return tr('session.search_unsupported');
    }
    final text = error is GatewayException
        ? error.message.trim()
        : error.toString().trim();
    return text.isEmpty ? tr('session.search_unavailable') : text;
  }

  /// Clears the query and every pending request (new chat, sidebar reset).
  void clear() {
    _timer?.cancel();
    if (_query.isEmpty && _hits.isEmpty && !_loading && _error == null) {
      return;
    }
    _query = '';
    _generation++;
    _hits = const <MessageSearchHit>[];
    _loading = false;
    _error = null;
    _notify();
  }

  void _notify() {
    if (!_disposed) {
      notifyListeners();
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _timer?.cancel();
    super.dispose();
  }
}
