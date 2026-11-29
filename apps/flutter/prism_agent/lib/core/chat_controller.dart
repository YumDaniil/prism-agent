import 'dart:async';
import 'dart:io';
import 'dart:ui' show Color;

import 'package:flutter/foundation.dart';

import '../i18n/prism_i18n.dart';
import 'appearance.dart';
import 'client_settings.dart';
import 'approval.dart';
import 'attachments.dart';
import 'chat_layout.dart';
import 'composer_message_history.dart';
import 'debug_log.dart';
import 'gateway_client.dart';
import 'global_hotkey_controller.dart';
import 'interface_scale.dart';
import 'mode_catalog.dart';
import 'mode_default_models.dart';
import 'mode_store.dart';
import 'model_catalog.dart';
import 'prism_contract.dart';
import 'process_timeline.dart';
import 'session_search.dart';
import 'tool_activity.dart';
import 'tool_catalog.dart';

enum ChatRole { user, assistant }

enum CoreStatus { connecting, connected, disconnected }

/// One bubble in the transcript. Assistant messages are mutable while streamed
/// deltas arrive; the controller owns the only reference.
class ChatMessage {
  ChatMessage({
    required this.role,
    this.text = '',
    this.reasoning = '',
    this.isError = false,
    this.streaming = false,
    this.cancelled = false,
    this.attachments = const <PrismAttachment>[],
    this.rowId,
    DateTime? createdAt,
  }) : createdAt = createdAt ?? DateTime.now();

  final ChatRole role;
  final DateTime createdAt;
  String text;
  String reasoning;

  /// `messages.id` of the stored row this bubble came from. Only history reads
  /// set it; a live turn is not persisted yet. `prism.search.messages` returns
  /// the same id, which is how a search hit addresses one exact bubble.
  int? rowId;

  /// Files sent with this user turn, kept so the bubble can name them after
  /// the composer clears its chips.
  final List<PrismAttachment> attachments;

  /// Legacy human-readable tool notes. New turns also build [process], which
  /// is what the transcript renders; the list stays so older rows and callers
  /// keep their summary without a migration.
  final List<String> toolNotes = <String>[];

  /// The answer's chronology: reasoning fragments and tool calls in the exact
  /// order they happened (`PrismProcessEventLog`,
  /// `PrismReasoningSection.swift:243–309`).
  final ProcessTimeline process = ProcessTimeline();

  bool isError;
  bool streaming;

  /// The user stopped this turn; partial text stays, an empty turn is labelled
  /// as stopped instead of being reported as a core error.
  bool cancelled;

  /// The process block the transcript renders. A row restored without the
  /// structured log still shows its reasoning as fragment 1.
  ProcessTimeline get processTimeline {
    if (process.isNotEmpty) {
      return process;
    }
    if (reasoning.trim().isNotEmpty) {
      return ProcessTimeline.fromReasoning(reasoning);
    }
    return process;
  }

  List<ToolActivity> get toolActivities => process.activities;

  /// Fold one `prism.execution.tool` event into the chronology. The same call
  /// id updates its card in place, so a completion never adds a second card.
  void applyToolActivity(ToolActivity activity) {
    process.apply(activity);
  }
}

/// One chat thread in the sidebar.
///
/// A [ChatSession] is either a local draft (`storedId == null`, created by
/// «Новый чат») or a row of the core's session store. The row's identity in
/// the core is [storedId]; [id] is the stable identity this client uses for
/// widgets and never changes when the core list is refreshed.
class ChatSession {
  ChatSession({
    required this.id,
    this.title = '',
    this.storedId,
    this.runtimeId,
    this.previewText = '',
    this.messageCount = 0,
    this.modeId = 'universal',
    DateTime? startedAt,
    DateTime? lastActive,
  }) : startedAt = startedAt ?? DateTime.now(),
       lastActive = lastActive ?? startedAt ?? DateTime.now();

  final String id;
  String title;

  /// Durable `session.list` id (`state.db`). Null until the draft's first turn
  /// creates a core session.
  String? storedId;

  /// Live gateway session id, valid only while this process serves it. Null
  /// means opening the chat must `session.resume` first.
  String? runtimeId;

  /// The core's stored preview, used until the transcript is loaded.
  String previewText;

  /// `message_count` from `session.list`, used until the transcript is loaded.
  int messageCount;

  /// The Prism Core mode this chat sends with every turn (`prism.execute`
  /// `mode_id`). Owned by the client and kept per chat, so switching chats does
  /// not drag another chat's mode along — the reference stores it per session
  /// too (`App.swift:2247`). A new chat inherits the open chat's mode.
  String modeId;

  DateTime startedAt;

  /// Latest known activity. The sidebar groups on this, never on creation time.
  DateTime lastActive;

  /// True while `session.resume` / `session.history` is in flight.
  bool historyLoading = false;

  /// Why the last history read failed. Null after a successful read.
  String? historyError;

  /// Bumped when a new history read starts or a turn begins; a late response
  /// from an older read must not overwrite a live turn.
  int historyGeneration = 0;

  final List<ChatMessage> messages = <ChatMessage>[];
  String? model;

  /// Confirmation cards that belong to this chat, in arrival order. A turn can
  /// ask several times; each request keeps its own card and its own decision.
  final List<PrismApprovalRequest> approvals = <PrismApprovalRequest>[];

  /// Bumped on every approval add/change; the transcript uses it to notice a
  /// card update without comparing every field.
  int approvalRevision = 0;

  bool get isStored => storedId != null && storedId!.isNotEmpty;

  /// A local blank tab («Новый чат»). It has no durable row until its first
  /// turn calls `session.create`; the reference draws the same distinction with
  /// `runtimeID == nil && storedID == nil` (`Models.swift:701`).
  bool get isDraft => !isStored;

  /// An untitled draft shows the localized «Новый чат» instead of storing a
  /// Russian string in the model. Renames and core titles pass through as-is.
  String get displayTitle =>
      title.trim().isEmpty ? tr('session.new_chat') : title.trim();

  /// What the row's second line shows: the newest message, else the core's
  /// stored preview, else an honest state for a draft or an empty chat.
  String get preview {
    for (final message in messages.reversed) {
      final text = message.text.trim();
      if (text.isNotEmpty) {
        return text.replaceAll('\n', ' ');
      }
    }
    final remote = previewText.trim();
    if (remote.isNotEmpty) {
      return remote.replaceAll('\n', ' ');
    }
    return isStored ? tr('session.no_messages') : tr('session.draft');
  }

  /// Server count until the transcript is actually in memory.
  int get displayMessageCount =>
      messages.isNotEmpty ? messages.length : messageCount;
}

/// A request from the sidebar to reveal one stored message: open [sessionId],
/// scroll the bubble with [rowId] into view and highlight it.
///
/// [sessionId] is the client's chat id (not the core's). [token] increments on
/// every request so tapping the same hit twice is still a fresh reveal.
class MessageFocusRequest {
  const MessageFocusRequest({
    required this.sessionId,
    required this.rowId,
    required this.fragment,
    required this.query,
    required this.token,
  });

  final String sessionId;
  final int? rowId;

  /// First characters of the hit's snippet, used only when the history read
  /// could not provide row ids.
  final String fragment;
  final String query;
  final int token;
}

/// Sidebar date bucket. The order is the display order.
enum SessionDateBucket { today, yesterday, earlier }

class ChatSessionGroup {
  const ChatSessionGroup({
    required this.bucket,
    required this.label,
    required this.sessions,
  });

  final SessionDateBucket bucket;
  final String label;
  final List<ChatSession> sessions;
}

/// Filters by title only: the ask is «поиск по названиям сеансов», and a
/// preview match would make a row appear for text the title does not contain.
List<ChatSession> filterSessionsByTitle(
  List<ChatSession> sessions,
  String query,
) {
  final needle = query.trim().toLowerCase();
  if (needle.isEmpty) {
    return List<ChatSession>.of(sessions);
  }
  return sessions
      .where((session) => session.title.toLowerCase().contains(needle))
      .toList(growable: false);
}

/// Groups sessions into «Сегодня», «Вчера» and «Ранее» by [ChatSession.lastActive].
/// Empty buckets are omitted; each bucket is sorted newest first.
List<ChatSessionGroup> groupSessionsByDate(
  List<ChatSession> sessions, {
  required DateTime now,
}) {
  final today = DateTime(now.year, now.month, now.day);
  final buckets = <SessionDateBucket, List<ChatSession>>{
    SessionDateBucket.today: <ChatSession>[],
    SessionDateBucket.yesterday: <ChatSession>[],
    SessionDateBucket.earlier: <ChatSession>[],
  };
  for (final session in sessions) {
    final local = session.lastActive.toLocal();
    final day = DateTime(local.year, local.month, local.day);
    final age = today.difference(day).inDays;
    final bucket = age <= 0
        ? SessionDateBucket.today
        : age == 1
        ? SessionDateBucket.yesterday
        : SessionDateBucket.earlier;
    buckets[bucket]!.add(session);
  }
  final labels = <SessionDateBucket, String>{
    SessionDateBucket.today: tr('session.date.today'),
    SessionDateBucket.yesterday: tr('session.date.yesterday'),
    SessionDateBucket.earlier: tr('session.date.earlier'),
  };
  final result = <ChatSessionGroup>[];
  for (final bucket in SessionDateBucket.values) {
    final rows = buckets[bucket]!;
    if (rows.isEmpty) {
      continue;
    }
    rows.sort((left, right) => right.lastActive.compareTo(left.lastActive));
    result.add(
      ChatSessionGroup(bucket: bucket, label: labels[bucket]!, sessions: rows),
    );
  }
  return result;
}

/// One `session.list` row, parsed without trusting types the core never
/// promised. Malformed rows are skipped rather than rendered as blank chats.
class _CoreSessionRow {
  const _CoreSessionRow({
    required this.id,
    required this.title,
    required this.preview,
    required this.startedAt,
    required this.lastActive,
    required this.messageCount,
  });

  final String id;
  final String title;
  final String preview;
  final DateTime startedAt;
  final DateTime lastActive;
  final int messageCount;

  static _CoreSessionRow? tryParse(Object? raw) {
    if (raw is! Map) {
      return null;
    }
    final id = raw['id']?.toString().trim() ?? '';
    if (id.isEmpty) {
      return null;
    }
    final started = _sessionTimestamp(raw['started_at']) ?? DateTime.now();
    return _CoreSessionRow(
      id: id,
      title: raw['title']?.toString() ?? '',
      preview: raw['preview']?.toString() ?? '',
      startedAt: started,
      lastActive: _sessionTimestamp(raw['last_active']) ?? started,
      messageCount: raw['message_count'] is num
          ? (raw['message_count'] as num).toInt()
          : 0,
    );
  }
}

DateTime? _sessionTimestamp(Object? raw) {
  if (raw is num && raw > 0) {
    final value = raw.toDouble();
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

/// Replays the core's display projection (`session.history` /
/// `session.resume`) through the live transcript model.
///
/// The wire shape is one row per persisted message: a user row, assistant
/// rows with optional `reasoning`, and `tool` rows carrying the call name and
/// arguments. Consecutive assistant/tool rows after a user turn become ONE
/// [ChatMessage], because that is how the live turn is drawn: reasoning and
/// tool cards in [ChatMessage.process], the answer in [ChatMessage.text].
/// A history tool row has no result or timing, so its card is marked
/// [ToolActivity.historical] instead of pretending it completed successfully.
List<ChatMessage> parseSessionHistory(List<dynamic> rows) {
  final messages = <ChatMessage>[];
  ChatMessage? assistant;

  ChatMessage ensureAssistant(DateTime? createdAt) {
    final current = assistant;
    if (current != null) {
      return current;
    }
    final created = ChatMessage(
      role: ChatRole.assistant,
      createdAt: createdAt ?? DateTime.now(),
    );
    messages.add(created);
    assistant = created;
    return created;
  }

  for (var index = 0; index < rows.length; index++) {
    final row = rows[index];
    if (row is! Map) {
      continue;
    }
    final role = row['role']?.toString();
    final timestamp = _sessionTimestamp(row['timestamp']);
    if (role == 'user') {
      final rawText = row['text']?.toString() ?? '';
      final attachments = <PrismAttachment>[];
      final kept = <String>[];
      for (final line in rawText.split('\n')) {
        final reference = _historyImageReference(line);
        if (reference != null) {
          attachments.add(reference);
          continue;
        }
        final marker = _historyAttachmentMarker(line);
        if (marker != null) {
          attachments.add(marker);
          continue;
        }
        // Prism persists provider-native image parts as a data URL right after
        // the `[Image attachment: …]` marker. The chip above is the readable
        // form; dumping megabytes of base64 into the bubble is not.
        if (_isHistoryDataUrl(line)) {
          continue;
        }
        kept.add(line);
      }
      final text = kept.join('\n').trim();
      messages.add(
        ChatMessage(
          role: ChatRole.user,
          text: text,
          attachments: attachments,
          rowId: _historyRowId(row['row_id']),
          createdAt: timestamp ?? DateTime.now(),
        ),
      );
      assistant = null;
      continue;
    }
    if (role == 'assistant') {
      final text = row['text']?.toString() ?? '';
      final reasoning = _historyReasoning(row);
      final message = ensureAssistant(timestamp);
      message.rowId ??= _historyRowId(row['row_id']);
      if (text.trim().isNotEmpty) {
        message.text = message.text.isEmpty ? text : '${message.text}\n\n$text';
      }
      if (reasoning.trim().isNotEmpty) {
        message.reasoning = message.reasoning.isEmpty
            ? reasoning.trim()
            : '${message.reasoning}\n\n${reasoning.trim()}';
        message.process.appendReasoningBlock(reasoning);
      }
      continue;
    }
    if (role == 'tool') {
      final message = ensureAssistant(timestamp);
      final name = row['name']?.toString().trim() ?? '';
      final args = row['args'];
      final context = row['context']?.toString().trim() ?? '';
      final arguments = args is Map && args.isNotEmpty
          ? toolValueToText(args)
          : context;
      message.process.apply(
        ToolActivity(
          id: 'history-tool-$index',
          name: name.isEmpty ? 'tool' : name,
          arguments: arguments,
          command: args is Map ? args['command']?.toString() : null,
          status: ToolActivityStatus.success,
          historical: true,
        ),
      );
    }
  }

  // A turn with no visible text, reasoning or tool call carries nothing the
  // transcript can honestly draw.
  messages.removeWhere(
    (message) =>
        message.role == ChatRole.assistant &&
        message.text.trim().isEmpty &&
        message.reasoning.trim().isEmpty &&
        message.process.isEmpty,
  );
  return messages;
}

/// `messages.id` from a history row, when the core forwarded it.
int? _historyRowId(Object? raw) {
  if (raw is num) {
    final value = raw.toInt();
    return value > 0 ? value : null;
  }
  if (raw is String) {
    final value = int.tryParse(raw.trim());
    return value != null && value > 0 ? value : null;
  }
  return null;
}

/// Assistant reasoning from the display row. `reasoning_details` is a list of
/// provider-shaped parts on some routes; only their text is displayable.
String _historyReasoning(Map row) {
  final direct = row['reasoning'] ?? row['reasoning_content'];
  if (direct is String && direct.trim().isNotEmpty) {
    return direct;
  }
  final details = row['reasoning_details'];
  if (details is String && details.trim().isNotEmpty) {
    return details;
  }
  if (details is List) {
    final parts = <String>[];
    for (final part in details) {
      if (part is String && part.trim().isNotEmpty) {
        parts.add(part.trim());
      } else if (part is Map) {
        final text = part['text'] ?? part['content'];
        if (text is String && text.trim().isNotEmpty) {
          parts.add(text.trim());
        }
      }
    }
    return parts.join('\n\n');
  }
  return '';
}

/// `@image:<path>` is the core's persisted form of an attached image
/// (`session_history._build_persist_message_with_image_refs`). The quoted
/// form appears when the path contains spaces.
PrismAttachment? _historyImageReference(String line) {
  const prefix = '@image:';
  final trimmed = line.trim();
  if (!trimmed.startsWith(prefix)) {
    return null;
  }
  var value = trimmed.substring(prefix.length).trim();
  if (value.length >= 2) {
    final first = value[0];
    final last = value[value.length - 1];
    if ((first == '`' || first == '"' || first == "'") && last == first) {
      value = value.substring(1, value.length - 1);
    }
  }
  if (value.isEmpty) {
    return null;
  }
  final filename = value.split('/').last.split('\\').last;
  return PrismAttachment(
    path: value,
    filename: filename.isEmpty ? 'image' : filename,
    // The core persists the path, not the size; -1 tells the chip to omit it
    // instead of printing a fabricated "0 Б".
    size: -1,
    mimeType: attachmentMimeType(filename) ?? 'image/png',
  );
}

/// `[Image attachment: name]` / `[Text attachment: name]` is the marker
/// `prism_core.attachments.build_provider_content` puts on the persisted user
/// row. The core keeps the provider-native bytes as a data URL, not metadata,
/// so the transcript can honestly show the file name but not its size.
PrismAttachment? _historyAttachmentMarker(String line) {
  final match = RegExp(r'^\[(Image|Text) attachment:\s*(.+?)\]$')
      .firstMatch(line.trim());
  if (match == null) {
    return null;
  }
  final kind = match.group(1);
  final filename = match.group(2)?.trim() ?? '';
  if (filename.isEmpty) {
    return null;
  }
  final mime =
      attachmentMimeType(filename) ??
      (kind == 'Image' ? 'image/png' : 'text/plain');
  return PrismAttachment(
    path: '',
    filename: filename,
    size: -1,
    mimeType: mime,
  );
}

bool _isHistoryDataUrl(String line) {
  final trimmed = line.trim();
  return trimmed.startsWith('data:image/') && trimmed.contains(';base64,');
}

/// Owns the chat list, the active transcript and the core handshake.
class ChatController extends ChangeNotifier {
  ChatController({
    required this.gateway,
    DebugLog? debug,
    bool autoConnect = true,
    DateTime Function()? clock,
    this.modeStore,
    PrismHotKeyBridge? hotKeyBridge,
  }) : debug = debug ?? DebugLog(),
       _clock = clock ?? DateTime.now {
    hotKey = PrismGlobalHotKeyController(
      store: modeStore,
      bridge: hotKeyBridge,
    );
    _logSubscription = gateway.logs.listen(this.debug.add);
    _stateSubscription = gateway.states.listen(_handleGatewayState);
    _eventSubscription = gateway.events.listen(_handleGatewayEvent);
    final first = ChatSession(id: _nextSessionId());
    _sessions.add(first);
    _activeSessionId = first.id;
    _openTabs.add(first.id);
    _activeTabId = first.id;
    if (modeStore != null) {
      final preferences = modeStore!.readStartupPreferencesSync();
      final refresh = preferences.refreshSessionsOnLaunch;
      final showSidebar = preferences.showSidebarOnLaunch;
      final reasoning = preferences.defaultChatReasoning;
      if (refresh != null) {
        _refreshSessionsOnLaunch = refresh;
      }
      if (showSidebar != null) {
        _showSidebarOnLaunch = showSidebar;
      }
      if (reasoning != null && reasoningLevels.contains(reasoning)) {
        _defaultChatReasoning = reasoning;
      }
      _appearanceMode = preferences.appearanceMode;
      _accentHex = preferences.accentHex;
      _compactWindow = preferences.compactWindow;
      _composerMaximumLines = preferences.composerMaxLines;
      _controlStyle = preferences.controlStyle;
      _showPrismCoreSection = preferences.showPrismCoreSection;
      for (final entry in preferences.toolCapabilitySelection.entries) {
        _capabilitySelectionByMode[entry.key] = entry.value.toSet();
      }
      _savedAutoApproveSettings = preferences.autoApproveSettings;
      unawaited(restoreSavedMode());
      unawaited(restoreSavedInterfaceScale());
      final savedLayout = modeStore!.readChatLayoutSync();
      if (savedLayout != null && savedLayout != PrismChatLayout.initial) {
        _chatLayout = savedLayout;
      }
    }
    if (autoConnect) {
      unawaited(connect());
    }
  }

  final GatewayConnection gateway;
  final DebugLog debug;

  /// Client-side memory of the last selected mode. Null keeps the controller
  /// hermetic (unit tests and widget tests that never touch the disk); the real
  /// app passes [PrismModeStore.standard].
  final PrismModeStore? modeStore;

  /// The one system-wide shortcut, its patient switch and the runner channel.
  /// Presentation-adjacent but client-owned, like the sidebar preference: the
  /// state lives in `client-state.json`, not in Core.
  late final PrismGlobalHotKeyController hotKey;

  final DateTime Function() _clock;

  final List<ChatSession> _sessions = <ChatSession>[];
  late String _activeSessionId;
  CoreStatus _coreStatus = CoreStatus.connecting;
  String? _connectionError;

  /// The ONE object every route surface paints: provider, model, catalog,
  /// credential verdict and origin. Network answers are parsed into this and
  /// nothing else; a catalog refresh may replace `models`, never the key state.
  PrismRouteState _route = const PrismRouteState();
  String? _catalogError;
  bool _isRefreshingCatalog = false;
  String? _kernelSummary;
  PrismClientSettings _clientSettings = const PrismClientSettings();
  bool _clientSettingsLoaded = false;

  /// Client-owned startup preferences, read from the same state file as the
  /// mode before the first handshake. `true` and `off` are the documented
  /// defaults when the file has no value.
  bool _refreshSessionsOnLaunch = true;
  bool _showSidebarOnLaunch = true;
  String _defaultChatReasoning = 'off';

  /// Interface zoom applied to every screen; 1.0 until the client state file
  /// answers. Kept in the controller (not in a widget) so the menu, the
  /// workspace and a restart all read the same value.
  double _interfaceScale = PrismInterfaceScale.normal;
  PrismChatLayout _chatLayout = PrismChatLayout.initial;

  /// Appearance chosen in «Внешний вид». These apply immediately and live in
  /// the client state file, not in the gateway profile: they describe this
  /// window, not the model configuration Core owns.
  PrismAppearanceMode _appearanceMode = PrismAppearanceMode.system;
  String _accentHex = PrismAccentPalette.neutralHex;
  bool _compactWindow = false;
  int _composerMaximumLines = 4;
  PrismControlStyle _controlStyle = PrismControlStyle.system;
  bool _showPrismCoreSection = true;
  bool _longTaskNotice = false;
  Timer? _longTaskTimer;
  bool _isSending = false;
  bool _cancelling = false;
  bool _cancelRequested = false;
  bool _disposed = false;
  int _sessionCounter = 0;

  /// The chat ids shown as tabs, left to right, and the one on screen. A chat
  /// is shown in a tab once it is opened there: the session that existed at
  /// launch, a chat picked in the sidebar, or a chat created by ⌘T (which
  /// always opens a new tab). [openTabIds] is what the strip draws; the
  /// controller's own chat list stays the single source of truth for the
  /// transcripts, and a tab is just one of its chats.
  final List<String> _openTabs = <String>[];
  String? _activeTabId;

  /// The chat ids shown as tabs, in strip order. Always contains the active
  /// chat; never empty while a session exists.
  List<String> get openTabIds => List<String>.unmodifiable(_openTabs);

  /// True while [id] is the empty «Новый чат» tab: a local draft with no
  /// message and no typed text. It is a tab, not a chat, until its first turn.
  bool isBlankDraftTab(String id) {
    final session = _sessionById(id);
    return session != null && _isPristineDraft(session);
  }

  /// The tab highlighted in the strip.
  String get activeTabId => _activeTabId ?? _activeSessionId;

  bool get hasMultipleTabs => _openTabs.length > 1;

  /// True when [id] is open in a tab.
  bool isTabOpen(String id) => _openTabs.contains(id);

  /// A shorter strip label: the chat's title, or «Новый чат» for a draft.
  String tabTitleFor(String id) {
    final session = _sessionById(id);
    return session?.displayTitle ?? tr('session.new_chat');
  }

  /// Puts [id] in the strip if it is not there yet and makes it active. The
  /// tab is inserted after the current one, like a browser's next tab.
  void _openTabFor(ChatSession session) {
    if (!_openTabs.contains(session.id)) {
      final index = _openTabs.indexOf(activeTabId);
      _openTabs.insert(index < 0 ? _openTabs.length : index + 1, session.id);
    }
    _activeTabId = session.id;
  }

  /// Drops tabs whose chat no longer exists (a deleted chat is gone for good).
  void _pruneTabs() {
    _openTabs.removeWhere((id) => _sessionById(id) == null);
    if (_openTabs.isEmpty && _sessions.isNotEmpty) {
      _openTabs.add(_activeSessionId);
    }
    if (!_openTabs.contains(_activeTabId)) {
      _activeTabId = _openTabs.contains(_activeSessionId)
          ? _activeSessionId
          : _openTabs.isEmpty
          ? null
          : _openTabs.first;
    }
  }

  /// ⌘/Ctrl+T and the strip's «+»: a fresh chat in its own tab.
  ///
  /// One empty draft is enough (0.1.11.7): a tab that already holds an
  /// untouched «Новый чат» is adopted — made active — instead of a second
  /// indistinguishable blank tab being stacked next to it. Once that draft has
  /// text, a core session, or is no longer active, ⌘T adds its own tab again.
  Future<void> newTab() async {
    final reusable = openDraftTab;
    if (reusable != null) {
      _sessionActionError = null;
      messageFocus = null;
      notifyListeners();
      return;
    }
    final session = ChatSession(
      id: _nextSessionId(),
      modeId: _preferredModeId ?? selectedModeId,
    );
    _sessions.insert(0, session);
    _activeSessionId = session.id;
    _openTabs.add(session.id);
    _activeTabId = session.id;
    _sessionActionError = null;
    messageFocus = null;
    debug.add('Открыта новая вкладка ${session.id}');
    notifyListeners();
    final apply = _applyModeDefaultModel(session.modeId);
    _pendingModeDefaultApply = apply;
    await apply;
    if (identical(_pendingModeDefaultApply, apply)) {
      _pendingModeDefaultApply = null;
    }
  }

  /// Switches to the chat behind tab [id]; a tab whose stored chat was never
  /// read starts loading its transcript, exactly like a sidebar click.
  void selectTab(String id) {
    if (!_openTabs.contains(id)) {
      return;
    }
    _activeTabId = id;
    selectChat(id);
    notifyListeners();
  }

  /// Closes tab [id]. The chat itself is kept (it still lives in the sidebar);
  /// the last remaining tab cannot be closed, because the workspace always
  /// shows one chat.
  void closeTab(String id) {
    if (_openTabs.length <= 1 || !_openTabs.contains(id)) {
      return;
    }
    final index = _openTabs.indexOf(id);
    _openTabs.removeAt(index);
    if (_activeTabId == id) {
      final next = index.clamp(0, _openTabs.length - 1);
      _activeTabId = _openTabs[next];
      _activeSessionId = _activeTabId!;
      messageFocus = null;
    }
    final session = _sessionById(_activeTabId ?? '');
    if (session != null &&
        session.isStored &&
        session.messages.isEmpty &&
        !session.historyLoading) {
      unawaited(loadSessionHistory(session));
    }
    notifyListeners();
  }

  /// Composer text per client chat id, mirroring the reference's
  /// `sendTextsByChat` (`App.swift:514`). Switching chats must never move what
  /// was typed into another draft or lose it before the first turn.
  final Map<String, String> _composerTextByChat = <String, String>{};
  PrismApprovalSettings? _approvalSettings;

  /// What was sent in each chat, recalled with ↑/↓ in the composer — the
  /// port of `PrismComposerMessageHistory`, one list per chat.
  final ComposerMessageHistory composerHistory = ComposerMessageHistory();
  final Map<String, Timer> _approvalTimers = <String, Timer>{};

  /// False once Core refused `prism.approvals.*` with “method not found”.
  /// The settings section then explains that the switches are unavailable
  /// instead of drawing controls that cannot do anything.
  bool _approvalSettingsSupported = true;

  /// Both switches as this client last saved them. Core keeps them only in
  /// memory, so this record is re-sent after every successful handshake.
  ({bool enabled, bool irreversible})? _savedAutoApproveSettings;

  /// The explicit capability selection per mode: mode id → the exact ids the
  /// person allowed. A missing mode keeps Core's default posture; only a mode
  /// that was actually edited is sent to `prism.execute`, so an untouched
  /// client cannot widen anything.
  final Map<String, Set<String>> _capabilitySelectionByMode =
      <String, Set<String>>{};

  // ── Prism Core modes and their action catalogs ───────────────────────────
  List<PrismCoreMode> _modes = const <PrismCoreMode>[];
  bool _modesLoading = false;
  bool _modesLoaded = false;
  String? _modesError;
  bool _modesSupported = true;

  /// Per-mode default models. Core owns the map under
  /// `prism.mode_default_models` and answers `prism.mode.default_model.*`.
  /// A core without those methods makes the client fall back to its own state
  /// file; [modeDefaultModelsInCore] is the honest flag the settings window
  /// paints instead of pretending the core stored anything.
  PrismModeDefaultModels _modeDefaultModels = PrismModeDefaultModels.empty;
  bool _modeDefaultModelsInCore = true;
  bool _modeDefaultModelsLoaded = false;
  String? _modeDefaultModelsError;

  /// The route write started by the last «Новый чат». [sendMessage] awaits it so
  /// a user who types immediately still sends with the mode's default model,
  /// not with the route from the chat that was open a moment ago.
  Future<void>? _pendingModeDefaultApply;

  /// Last `prism.actions.catalog` answer per mode id. A cache of the core's
  /// words, never a built-in list.
  final Map<String, List<PrismModeAction>> _actionsByMode =
      <String, List<PrismModeAction>>{};
  final Map<String, PrismActionCatalogFailure> _actionFailureByMode =
      <String, PrismActionCatalogFailure>{};
  final Set<String> _loadingActionModes = <String>{};
  final Map<String, Future<void>> _actionLoadFutures = <String, Future<void>>{};

  /// The one action picked for a chat; cleared when the turn is sent and when
  /// the mode changes, because an action belongs to exactly one mode.
  final Map<String, PrismModeAction> _selectedActionByChat =
      <String, PrismModeAction>{};

  /// Mode and action of the last started turn, re-used by [retryFailedTurn].
  String? _lastTurnModeId;
  String? _lastTurnActionId;

  /// The mode a new chat starts with — the last explicit choice, restored from
  /// [modeStore] at startup (`prism.defaultMode` in the reference). Null until
  /// the person picks one or a saved value is read.
  String? _preferredModeId;

  /// True once [selectMode] ran: a late restore must not overwrite a choice the
  /// person already made in this launch.
  bool _modeChosenByUser = false;

  /// Slice state of the core session list (`session.list`).
  bool _isLoadingSessions = false;
  bool _sessionsLoaded = false;
  String? _sessionListError;
  String? _sessionActionError;
  bool _initialCoreSelectionApplied = false;

  String? _activeExecutionId;
  String? _activeRuntimeId;
  String? _turnErrorDetail;
  ChatMessage? _streamingAssistant;

  /// Answer and reasoning withheld while «Показывать ответ по мере
  /// поступления» is off. They are committed to [_streamingAssistant] as one
  /// piece when the turn ends, so a cancelled turn still shows what the core
  /// managed to produce.
  final StringBuffer _pendingAnswer = StringBuffer();
  final StringBuffer _pendingReasoning = StringBuffer();

  StreamSubscription<String>? _logSubscription;
  StreamSubscription<GatewayState>? _stateSubscription;
  StreamSubscription<GatewayEvent>? _eventSubscription;

  List<ChatSession> get sessions => List<ChatSession>.unmodifiable(_sessions);

  /// The chats the sidebar lists: real chats only. A «Новый чат» is a draft —
  /// it exists as a tab, but until its first message creates a core session
  /// (0.1.11.7 draft rule) it is not a chat anyone can come back to, so it is
  /// not a row in the left list.
  List<ChatSession> get chatListSessions =>
      List<ChatSession>.unmodifiable(_sessions.where((s) => s.isStored));

  /// The open blank draft the next ⌘/Ctrl+T or «+» reuses, or null when no
  /// tab holds an untouched draft. Only the active tab counts: a draft parked
  /// in a background tab with typed text is someone's unsent chat, not a
  /// placeholder.
  ChatSession? get openDraftTab {
    if (!_isPristineDraft(activeSession)) {
      return null;
    }
    return activeSession;
  }

  bool get hasOpenDraftTab => openDraftTab != null;

  bool _isPristineDraft(ChatSession session) =>
      session.isDraft &&
      _openTabs.contains(session.id) &&
      session.messages.isEmpty &&
      session.approvals.isEmpty &&
      composerTextFor(session.id).trim().isEmpty;

  ChatSession get activeSession =>
      _sessions.firstWhere((session) => session.id == _activeSessionId);

  /// True while `session.list` is in flight. The sidebar shows a progress row,
  /// never a stale “no sessions” claim during this window.
  bool get isLoadingSessions => _isLoadingSessions;

  /// True once the first `session.list` answered (even with zero rows).
  bool get sessionsLoaded => _sessionsLoaded;

  /// Why the last `session.list` failed; null after a successful read.
  String? get sessionListError => _sessionListError;

  /// Why the last rename/delete failed. The dialogs surface it verbatim.
  String? get sessionActionError => _sessionActionError;

  /// Clock used for grouping; injectable in tests so «Сегодня/Вчера» is stable.
  DateTime get currentTime => _clock();

  CoreStatus get coreStatus => _coreStatus;

  String? get connectionError => _connectionError;

  String? get modelName => _route.model.isEmpty ? null : _route.model;

  /// What the composer chip shows: the core's label, else its model id.
  String? get modelLabel {
    if (_route.modelLabel.isNotEmpty) {
      return _route.modelLabel;
    }
    return modelName;
  }

  /// The provider catalog the core reported for the active route.
  List<ModelOption> get models => List<ModelOption>.unmodifiable(_route.models);

  /// Effective reasoning level from the core route, e.g. `medium`. Null until
  /// Core actually reports one — the chip then shows its neutral placeholder.
  String? get reasoningLevel =>
      _route.reasoningReported ? _route.reasoningLevel : null;

  /// Number of models the core reports for the active provider, when the
  /// backend exposes it. Null means "not reported" — the header then omits the
  /// count instead of inventing one.
  int? get modelCount => _route.modelCountReported ? _route.modelCount : null;

  /// The whole authoritative route, for callers that need more than one field.
  PrismRouteState get route => _route;

  /// Set when the last catalog read failed; null after a successful read.
  String? get catalogError => _catalogError;

  bool get isRefreshingCatalog => _isRefreshingCatalog;

  // ── Modes and actions ────────────────────────────────────────────────────

  /// Modes `prism.capabilities.list` reported. Empty until the core answers;
  /// the picker shows why instead of a preset list.
  List<PrismCoreMode> get modes => List<PrismCoreMode>.unmodifiable(_modes);

  bool get modesLoading => _modesLoading;

  /// True once the first `prism.capabilities.list` answered, even with no rows.
  bool get modesLoaded => _modesLoaded;

  bool get modesSupported => _modesSupported;

  /// Why the mode catalog could not be read; null after a successful read.
  String? get modesError => _modesError;

  /// The open chat's mode id; what `prism.execute` receives as `mode_id`.
  String get selectedModeId => activeSession.modeId;

  /// The core's label for the open chat's mode, else the reference label, else
  /// the raw id. Never an invented mode.
  String get selectedModeLabel {
    for (final mode in _modes) {
      if (mode.id == selectedModeId) {
        return prismModeDisplayLabel(mode.id, mode.label);
      }
    }
    return prismModeFallbackLabel(selectedModeId);
  }

  PrismCoreMode? get selectedMode {
    for (final mode in _modes) {
      if (mode.id == selectedModeId) {
        return mode;
      }
    }
    return null;
  }

  /// Actions the core returned for the open chat's mode.
  List<PrismModeAction> get modeActions => List<PrismModeAction>.unmodifiable(
    _actionsByMode[selectedModeId] ?? const <PrismModeAction>[],
  );

  /// Why the action catalog of the open mode is missing; null when it loaded.
  PrismActionCatalogFailure? get modeActionsFailure =>
      _actionFailureByMode[selectedModeId];

  /// Plain-language explanation of [modeActionsFailure] for the open mode.
  String? get modeActionsError {
    final failure = modeActionsFailure;
    return failure == null ? null : prismActionFailureMessage(failure);
  }

  bool get isLoadingModeActions => _loadingActionModes.contains(selectedModeId);

  /// Per-mode default models exactly as loaded from Core or the client store.
  Map<String, PrismModeDefaultModel> get modeDefaultModels =>
      _modeDefaultModels.byMode;

  /// The default model of one mode, or null when the mode has none.
  PrismModeDefaultModel? modeDefaultModelFor(String modeId) =>
      _modeDefaultModels.forMode(modeId);

  /// True while the map lives in Prism Core; false means this client keeps it
  /// in `PrismModeStore` because the core does not register the methods.
  bool get modeDefaultModelsInCore => _modeDefaultModelsInCore;

  bool get modeDefaultModelsLoaded => _modeDefaultModelsLoaded;

  String? get modeDefaultModelsError => _modeDefaultModelsError;

  /// The action picked for the open chat, and only while it still belongs to
  /// the open mode's catalog.
  PrismModeAction? get selectedAction {
    final action = _selectedActionByChat[activeSession.id];
    if (action == null) {
      return null;
    }
    for (final candidate in modeActions) {
      if (candidate.id == action.id) {
        return candidate;
      }
    }
    return null;
  }

  String? get selectedActionId => selectedAction?.id;

  String? get providerId => _route.provider.isEmpty ? null : _route.provider;

  /// The core's label for the active provider, else the id. The header and
  /// composer show this next to the model so the pair is never ambiguous.
  String? get providerLabel {
    if (_route.providerLabel.isNotEmpty) {
      return _route.providerLabel;
    }
    return providerId;
  }

  /// What the next `prism.execute` will ask Core to use. The same values are
  /// painted by the header and the composer chip.
  Map<String, String>? get requestRoute {
    final provider = _route.provider.trim();
    final model = _route.model.trim();
    if (provider.isEmpty || model.isEmpty) {
      return null;
    }
    return <String, String>{'provider': provider, 'model': model};
  }

  /// Three-state: null means Core has not reported a credential verdict yet.
  bool? get providerAuthenticated =>
      _route.authenticatedReported ? _route.authenticated : null;

  /// Honest status hint: the configured provider is not authenticated in this
  /// isolated runtime home, so a turn will fail with `provider_error` unless a
  /// key is added there. Null when nothing is known or the route is ready.
  String? get providerWarning {
    if (_route.authenticatedReported && _route.authenticated) {
      return null;
    }
    if (!_route.authenticatedReported) {
      return null;
    }
    final provider = _route.provider;
    return provider.isEmpty
        ? tr('core.provider_key_missing')
        : tr('core.provider_key_named', args: {'provider': provider});
  }

  String? get kernelSummary => _kernelSummary;

  /// Profile settings read during the handshake. Defaults mirror the core until
  /// `prism.settings.get` answers; [clientSettingsLoaded] distinguishes the two.
  PrismClientSettings get clientSettings => _clientSettings;

  bool get clientSettingsLoaded => _clientSettingsLoaded;

  /// Whether the handshake requests the saved session list from the gateway.
  bool get refreshSessionsOnLaunch => _refreshSessionsOnLaunch;

  /// Whether the chat sidebar is visible when the window opens. Read once by
  /// [ChatScreen] at startup; changing it affects the next launch.
  bool get showSidebarOnLaunch => _showSidebarOnLaunch;

  /// The reasoning level a new chat starts with. Client-owned, next to the
  /// remembered mode; `off` is the documented starting value.
  String get defaultChatReasoning => _defaultChatReasoning;

  /// The mode new chats start with: the last explicit choice, or the mode of
  /// the open session before the person ever picked one.
  String get defaultModeId => _preferredModeId ?? selectedModeId;

  /// The zoom every screen renders at (`PrismInterfaceScale`).
  double get interfaceScale => _interfaceScale;

  /// How Prism follows macOS: `system`, `light` or `dark`.
  PrismAppearanceMode get appearanceMode => _appearanceMode;

  /// The chosen accent as stored (`#RRGGBB`). The default is `#D6D6D6`.
  String get accentHex => _accentHex;

  /// [accentHex] resolved to the colour the theme builder expects.
  Color get accentColor => PrismAccentPalette.colorOf(_accentHex);

  /// Compact window mode: the sidebar is hidden and the workspace tightens.
  bool get compactWindow => _compactWindow;

  /// How many lines the composer grows to (1…4).
  int get composerMaximumLines => _composerMaximumLines;

  /// Button and switch styling: the flat chrome or the reference's custom one.
  PrismControlStyle get controlStyle => _controlStyle;

  /// Whether «Prism Core» appears in the settings navigation.
  bool get showPrismCoreSection => _showPrismCoreSection;

  /// The stored «Вид чата» preference. The transcript, settings and command
  /// centre always span the whole workspace; the value only picks the side
  /// insets (`PrismChatLayout`).
  PrismChatLayout get chatLayout => _chatLayout;

  /// True while a turn has been running past the configured notification
  /// threshold; cleared when the turn settles.
  bool get longTaskNotice => _longTaskNotice;

  bool get isSending => _isSending;

  /// The core's process-wide automatic-approval switches. Null means the run
  /// did not report them (older core or a failed read); the banner stays
  /// hidden rather than claiming a setting we do not know.
  PrismApprovalSettings? get approvalSettings => _approvalSettings;

  bool get autoApproveAll => _approvalSettings?.enabled ?? false;

  bool get autoApproveIrreversible => _approvalSettings?.irreversible ?? false;

  /// True only when the core says cards are being skipped. The banner must
  /// mirror that fact, never a local preference.
  bool get showsAutoApproveBanner => autoApproveAll;

  /// Whether this Core registers `prism.approvals.get/set_auto_approve`.
  /// False is an honest older-core state, not a failed read.
  bool get approvalSettingsSupported => _approvalSettingsSupported;

  /// True when this exact capability is allowed for the mode.
  ///
  /// Before the person edits the block the answer mirrors Core's own default:
  /// file/terminal/web/memory/document/delegate capabilities are on, while
  /// browser, external MCP, network writes, publishing and scheduling stay
  /// opt-in (`prismDefaultCapabilities`).
  bool isCapabilityEnabled(String modeId, String capabilityId) {
    final mode = _modeById(modeId);
    if (mode == null || !mode.capabilities.contains(capabilityId)) {
      return false;
    }
    final selection = _capabilitySelectionByMode[modeId];
    if (selection != null) {
      return selection.contains(capabilityId);
    }
    return prismCapabilityEnabledByDefault(capabilityId);
  }

  /// True once [modeId] has an explicit selection that differs from Core's
  /// default posture.
  bool hasCapabilitySelection(String modeId) =>
      _capabilitySelectionByMode[modeId]?.isNotEmpty ?? false;

  /// Cards of the visible chat, in arrival order.
  List<PrismApprovalRequest> get activeApprovals =>
      List<PrismApprovalRequest>.unmodifiable(activeSession.approvals);

  /// A stop request is in flight and the turn has not finished yet.
  bool get isCancelling => _cancelling;

  /// The stop button is only meaningful once the core has an execution id.
  bool get canCancel =>
      _isSending && _activeExecutionId != null && _activeRuntimeId != null;

  bool get isConnected => _coreStatus == CoreStatus.connected;

  /// Shows a configuration error that no handshake can fix (for example a
  /// missing Python interpreter). The message stays in [connectionError] so
  /// the workspace explains what to change instead of showing a bare
  /// disconnected state.
  void reportConfigurationError(String message) {
    _coreStatus = CoreStatus.disconnected;
    _connectionError = message;
    _kernelSummary = null;
    debug.error(message);
    if (!_disposed) {
      notifyListeners();
    }
  }

  /// Handshake used at startup and by the retry button: start the child if
  /// needed, ask what this build supports, then read the configured model.
  Future<void> connect() async {
    if (_disposed) {
      return;
    }
    _coreStatus = CoreStatus.connecting;
    _connectionError = null;
    _turnErrorDetail = null;
    _route = const PrismRouteState();
    _catalogError = null;
    _isRefreshingCatalog = false;
    _cancelling = false;
    _cancelRequested = false;
    _clientSettingsLoaded = false;
    _clientSettings = const PrismClientSettings();
    _approvalSettings = null;
    _longTaskNotice = false;
    _longTaskTimer?.cancel();
    // A retry boots a fresh gateway process: modes and action catalogs belong
    // to the process that answered them.
    _modes = const <PrismCoreMode>[];
    _modesLoaded = false;
    _modesError = null;
    _modesSupported = true;
    _actionsByMode.clear();
    _actionFailureByMode.clear();
    _loadingActionModes.clear();
    _actionLoadFutures.clear();
    _selectedActionByChat.clear();
    // A retry boots a fresh gateway process: every still-open card belongs to
    // the dead one and must stop pretending it can be answered.
    _withdrawPendingApprovals(tr('core.approvals_restarted'));
    // A retry boots a fresh gateway process: runtime IDs from the previous
    // process are dead, but the durable stored IDs stay valid — dropping them
    // would orphan every saved chat and create duplicates on the next turn.
    for (final session in _sessions) {
      session.runtimeId = null;
      session.historyLoading = false;
    }
    _sessionsLoaded = false;
    _initialCoreSelectionApplied = false;
    _sessionListError = null;
    notifyListeners();
    try {
      await gateway.connect();
      final capabilities = await gateway.call('gateway.capabilities');
      final exclusive = capabilities['per_session_exclusive_submit'];
      _kernelSummary = tr('core.kernel_ready');
      debug.add(
        'gateway.capabilities: per_session_exclusive_submit=$exclusive',
      );
      await _readConfiguredModel();
      await _readClientSettings();
      await _readApprovalSettings();
      await _applySavedAutoApproveSettings();
      await loadModes();
      if (_clientSettings.refreshCatalogOnLaunch) {
        await refreshModelCatalog();
      }
      _coreStatus = CoreStatus.connected;
      debug.add('Подключение к ядру установлено.');
      if (_refreshSessionsOnLaunch) {
        await refreshSessions();
      }
    } on GatewayException catch (error) {
      _connectionError = error.message;
      _coreStatus = CoreStatus.disconnected;
      debug.error('Не удалось подключиться к ядру: ${error.message}');
    } catch (error) {
      _connectionError = tr('core.connect_failed', args: {'error': error});
      _coreStatus = CoreStatus.disconnected;
      debug.error(_connectionError!);
    }
    if (!_disposed) {
      notifyListeners();
    }
  }

  Future<void> _readConfiguredModel() async {
    try {
      // One Core answer owns provider + model + catalog + key state. The old
      // `config.get` merge could paint a provider from one source and a model
      // from another; `prism.route.get` cannot disagree with itself.
      Map<String, dynamic> payload;
      try {
        payload = await gateway.call('prism.route.get', <String, dynamic>{
          'include_models': true,
        });
      } on GatewayRpcException catch (error) {
        if (!error.isMethodNotFound) {
          rethrow;
        }
        payload = await gateway.call('config.get', <String, dynamic>{
          'key': 'provider',
        });
      }
      _applyRoutePayload(payload, fallback: _route);
      debug.add(
        'Модель: ${_route.model.isEmpty ? '—' : _route.model}, '
        'провайдер: ${_route.provider.isEmpty ? '—' : _route.provider}, '
        'каталог: ${_route.models.length}, '
        'ключ: ${!_route.authenticatedReported ? 'не проверен' : (_route.authenticated ? 'есть' : 'нет')}',
      );
    } on GatewayException catch (error) {
      _catalogError = error.message;
      debug.warning('Не удалось узнать модель: ${error.message}');
    }
  }

  /// Paints one route answer. `route`, `prism.route.get`, `config.get` (legacy)
  /// and `prism.model.select` all go through the same parser, so the key state
  /// always belongs to the provider painted beside it.
  void _applyRoutePayload(Object? payload, {PrismRouteState? fallback}) {
    _route = PrismRouteState.fromPayload(payload, fallback: fallback);
    _catalogError = null;
  }

  /// Re-asserts the route the UI shows right before one turn runs.
  ///
  /// `prism.model.select` persists the pair when the person picks a model, but
  /// a profile edited elsewhere (or a fresh checkout pointed at an existing
  /// home) can still hold a `model:` block naming a provider that cannot
  /// serve — a local server on another machine is the common case. The core
  /// then resolves the turn from that block and answers `provider_error`
  /// while the header shows a saved key, so the client writes its own pair
  /// again immediately before `prism.execute`. A core that refuses the write
  /// is not fatal: the turn proceeds with whatever route it can resolve.
  Future<void> _pinRouteForTurn() async {
    final provider = _route.provider.trim();
    final model = _route.model.trim();
    if (provider.isEmpty || model.isEmpty || providerAuthenticated != true) {
      return;
    }
    try {
      final result = await gateway.call('prism.model.select', <String, dynamic>{
        'provider': provider,
        'model': model,
      });
      _applyRoutePayload(result, fallback: _route);
    } on GatewayRpcException catch (error) {
      if (!error.isMethodNotFound) {
        debug.warning('Не удалось закрепить маршрут: ${error.message}');
      }
    } on GatewayException catch (error) {
      debug.warning('Не удалось закрепить маршрут: ${error.message}');
    }
  }

  /// Reads the profile settings that change client behavior. An older core
  /// without the method keeps the documented defaults; that is not an error
  /// the user has to act on.
  Future<void> _readClientSettings() async {
    try {
      final payload = await gateway.call(
        'prism.settings.get',
        <String, dynamic>{'include_providers': false},
      );
      _clientSettings = PrismClientSettings.fromJson(payload['settings']);
    } on GatewayRpcException catch (error) {
      if (!error.isMethodNotFound) {
        debug.warning(
          'Не удалось прочитать настройки профиля: ${error.message}',
        );
      }
    } on GatewayException catch (error) {
      debug.warning('Не удалось прочитать настройки профиля: ${error.message}');
    } finally {
      _clientSettingsLoaded = true;
    }
  }

  /// Reads the core's automatic-approval switches. A core without the method
  /// keeps the banner hidden: the client never guesses that cards are skipped.
  Future<void> _readApprovalSettings() async {
    try {
      final payload = await gateway.call('prism.approvals.get_auto_approve');
      _approvalSettings = PrismApprovalSettings.fromJson(payload);
      _approvalSettingsSupported = true;
      debug.add(
        'Автоодобрение: ${autoApproveAll ? 'включено' : 'выключено'}'
        '${autoApproveIrreversible ? ', необратимые тоже' : ''}',
      );
    } on GatewayRpcException catch (error) {
      if (error.isMethodNotFound) {
        _approvalSettings = null;
        _approvalSettingsSupported = false;
        debug.add('Ядро не сообщает настройку автоодобрения.');
      } else {
        debug.warning('Не удалось прочитать автоодобрение: ${error.message}');
      }
    } on GatewayException catch (error) {
      debug.warning('Не удалось прочитать автоодобрение: ${error.message}');
    }
  }

  /// Re-send the saved switches after a handshake.
  ///
  /// Core keeps them only in process memory, so a restart would silently return
  /// to “ask for everything” while the settings screen still showed the saved
  /// choice. Sending only a real difference keeps a first launch (nothing
  /// saved) at Core's own safe default without an extra RPC.
  Future<void> _applySavedAutoApproveSettings() async {
    final saved = _savedAutoApproveSettings;
    if (saved == null || !_approvalSettingsSupported) {
      return;
    }
    final current = _approvalSettings;
    if (current != null &&
        current.enabled == saved.enabled &&
        current.irreversible == saved.irreversible) {
      return;
    }
    final error = await _pushAutoApprove(
      enabled: saved.enabled,
      irreversible: saved.irreversible,
    );
    if (error == null) {
      debug.add('Настройка автоодобрения восстановлена из этого клиента.');
    } else {
      debug.warning('Не удалось восстановить автоодобрение: $error');
    }
  }

  /// Apply both automatic-approval switches and persist them in this client.
  ///
  /// Returns null on success or a sentence the settings card can show. Turning
  /// the master switch off also clears the irreversible switch: otherwise the
  /// stronger permission would stay armed and silently come back the next time
  /// the master switch is turned on.
  Future<String?> setAutoApprove({
    required bool enabled,
    bool? irreversible,
  }) async {
    if (_disposed) {
      return null;
    }
    if (!_approvalSettingsSupported) {
      return tr('settings.tools.auto_unsupported');
    }
    final targetIrreversible = enabled
        ? (irreversible ?? (autoApproveAll && autoApproveIrreversible))
        : false;
    final error = await _pushAutoApprove(
      enabled: enabled,
      irreversible: targetIrreversible,
    );
    if (error != null) {
      return error;
    }
    _savedAutoApproveSettings = (
      enabled: enabled,
      irreversible: targetIrreversible,
    );
    try {
      modeStore?.writeAutoApproveSettingsSync(
        enabled: enabled,
        irreversible: targetIrreversible,
      );
    } on FileSystemException catch (error) {
      debug.warning('Не удалось сохранить автоодобрение: $error');
    }
    if (!_disposed) {
      notifyListeners();
    }
    return null;
  }

  /// One RPC that both the toggle and the handshake use. Core's answer wins:
  /// the local switches are replaced by what it actually applied.
  Future<String?> _pushAutoApprove({
    required bool enabled,
    required bool irreversible,
  }) async {
    try {
      final payload = await gateway.call(
        'prism.approvals.set_auto_approve',
        <String, dynamic>{'enabled': enabled, 'irreversible': irreversible},
      );
      final applied = PrismApprovalSettings.fromJson(payload);
      _approvalSettings = applied;
      if (!_disposed) {
        notifyListeners();
      }
      if (applied.enabled != enabled || applied.irreversible != irreversible) {
        return tr('settings.tools.auto_not_applied');
      }
      return null;
    } on GatewayRpcException catch (error) {
      if (error.isMethodNotFound) {
        _approvalSettingsSupported = false;
        _approvalSettings = null;
        if (!_disposed) {
          notifyListeners();
        }
        return tr('settings.tools.auto_unsupported');
      }
      return tr('settings.tools.auto_failed', args: {'error': error.message});
    } on GatewayException catch (error) {
      return tr('settings.tools.auto_failed', args: {'error': error.message});
    }
  }

  /// Re-reads the switch after the settings surface or another window changed
  /// it, without tearing down the chat.
  Future<void> refreshApprovalSettings() async {
    if (_disposed) {
      return;
    }
    await _readApprovalSettings();
    if (!_disposed) {
      notifyListeners();
    }
  }

  /// Turns the master switch off from the banner. The core is the source of
  /// truth: the banner disappears only after it reports the applied value.
  Future<bool> disableAutoApprove() async {
    if (_disposed) {
      return false;
    }
    try {
      final payload = await gateway.call(
        'prism.approvals.set_auto_approve',
        <String, dynamic>{'enabled': false, 'irreversible': false},
      );
      _approvalSettings = PrismApprovalSettings.fromJson(payload);
      _savedAutoApproveSettings = (enabled: false, irreversible: false);
      try {
        modeStore?.writeAutoApproveSettingsSync(
          enabled: false,
          irreversible: false,
        );
      } on FileSystemException catch (error) {
        debug.warning('Не удалось сохранить автоодобрение: $error');
      }
      debug.add('Автоодобрение выключено из ленты.');
      notifyListeners();
      return true;
    } on GatewayRpcException catch (error) {
      debug.error('Не удалось выключить автоодобрение: ${error.message}');
      return false;
    } on GatewayException catch (error) {
      debug.error('Не удалось выключить автоодобрение: ${error.message}');
      return false;
    }
  }

  /// Repaint from the route the core now reports, after the settings window
  /// applies a model pick.
  Future<void> refreshConfiguredModel() async {
    if (_disposed) {
      return;
    }
    await _readConfiguredModel();
    if (!_disposed) {
      notifyListeners();
    }
  }

  /// Adopt settings that the window just persisted, without another RPC.
  void applyClientSettings(PrismClientSettings settings) {
    if (_disposed) {
      return;
    }
    final wasLive = _clientSettings.showLiveResponse;
    _clientSettings = settings;
    _clientSettingsLoaded = true;
    // Turning live output back on during a turn must not lose what the core
    // already streamed while the setting was off.
    if (!wasLive && settings.showLiveResponse) {
      final assistant = _streamingAssistant;
      if (assistant != null) {
        if (_pendingAnswer.isNotEmpty) {
          assistant.text += _pendingAnswer.toString();
          _pendingAnswer.clear();
        }
        if (_pendingReasoning.isNotEmpty) {
          final withheld = _pendingReasoning.toString();
          assistant.reasoning += withheld;
          assistant.process.appendReasoning(withheld);
          _pendingReasoning.clear();
        }
      }
    }
    notifyListeners();
  }

  // ── Modes and their actions ──────────────────────────────────────────────

  /// Reads the modes the running core exposes (`prism.capabilities.list`).
  ///
  /// Nothing is assumed when the call fails: [modes] stays empty and
  /// [modesError] says why, so the picker can be honest instead of offering a
  /// preset list. The open chat keeps its transcript either way.
  Future<void> loadModes({bool force = false}) async {
    if (_disposed || _modesLoading) {
      return;
    }
    if (!force && _modesLoaded && _modesError == null) {
      return;
    }
    _modesLoading = true;
    _modesError = null;
    notifyListeners();
    try {
      final payload = await gateway.call('prism.capabilities.list');
      final rows = PrismCoreMode.listFromPayload(payload['modes']);
      _modes = rows;
      _modesSupported = true;
      _modesLoaded = true;
      if (rows.isEmpty) {
        _modesError = tr('core.no_modes');
      } else {
        // A mode the core no longer offers cannot be sent: Core would refuse
        // every turn of that chat. Normalise every remembered chat once, and
        // say so in the debug log rather than silently changing the label.
        final offered = rows.map((mode) => mode.id).toSet();
        for (final session in _sessions) {
          if (!offered.contains(session.modeId)) {
            debug.warning(
              'Режим ${session.modeId} больше не в каталоге — чат переведён '
              'на ${rows.first.id}',
            );
            session.modeId = rows.first.id;
            _selectedActionByChat.remove(session.id);
          }
        }
        // A saved mode the core no longer offers must not be restored forever:
        // rewrite the client file with the mode that is actually usable.
        final preferred = _preferredModeId;
        if (preferred != null && !offered.contains(preferred)) {
          debug.warning(
            'Сохранённый режим $preferred больше не в каталоге — '
            'запоминаю ${rows.first.id}',
          );
          _preferredModeId = rows.first.id;
          unawaited(_saveMode(rows.first.id));
        }
      }
      debug.add(
        'Режимы ядра: ${rows.length}'
        '${rows.isEmpty ? ' (пусто)' : ' · ${rows.map((mode) => mode.id).join(', ')}'}',
      );
    } on GatewayRpcException catch (error) {
      _modesSupported = !error.isMethodNotFound;
      _modesError = error.isMethodNotFound
          ? tr('core.modes_unsupported')
          : error.message;
      debug.warning('Не удалось прочитать режимы: ${error.message}');
    } on GatewayException catch (error) {
      _modesError = error.message;
      debug.warning('Не удалось прочитать режимы: ${error.message}');
    } finally {
      _modesLoading = false;
      if (!_disposed) {
        notifyListeners();
      }
    }
    await loadModeActions();
    await loadModeDefaultModels();
  }

  /// The capability list this client sends for [modeId].
  ///
  /// An empty list means “Core's own defaults”. The client sends empty until
  /// the person edits the block, so opening the settings page (or upgrading)
  /// cannot widen a mode's tools by accident. Once edited, the turn carries the
  /// exact ids of the saved selection; Core honours an explicit non-empty list
  /// (`_effective_prism_capabilities`).
  List<String> capabilitiesForMode(String modeId) {
    final selection = _capabilitySelectionByMode[modeId];
    if (selection == null || selection.isEmpty) {
      return const <String>[];
    }
    final mode = _modeById(modeId);
    if (mode == null) {
      return const <String>[];
    }
    final selected = <String>[
      for (final capability in mode.capabilities)
        if (selection.contains(capability)) capability,
    ];
    // Core replaces an empty list with the mode defaults, which would silently
    // undo “everything off”. The UI refuses that last toggle instead.
    if (selected.isEmpty) {
      return const <String>[];
    }
    return List<String>.unmodifiable(selected);
  }

  /// Turn one capability of one mode off or on. Returns null on success or a
  /// readable refusal. The value is stored in this client and applied to the
  /// next turn of that mode; other modes keep their own selection.
  Future<String?> setCapabilityEnabled(
    String modeId,
    String capabilityId,
    bool enabled,
  ) async {
    final mode = _modeById(modeId);
    if (mode == null) {
      return tr('settings.tools.capability_mode_unknown');
    }
    if (!mode.capabilities.contains(capabilityId)) {
      return tr('settings.tools.capability_not_declared');
    }
    final selection = <String>{
      for (final capability in mode.capabilities)
        if (isCapabilityEnabled(modeId, capability)) capability,
    };
    if (enabled) {
      selection.add(capabilityId);
    } else {
      selection.remove(capabilityId);
      if (selection.isEmpty) {
        return tr('settings.tools.capability_last');
      }
    }
    final defaults = <String>{
      for (final capability in mode.capabilities)
        if (prismCapabilityEnabledByDefault(capability)) capability,
    };
    // A selection equal to Core's default posture carries no information and
    // would needlessly turn the empty “Core decides” request into an explicit
    // list. Dropping it keeps reset and manual restoration identical.
    if (selection.length == defaults.length &&
        selection.containsAll(defaults)) {
      _capabilitySelectionByMode.remove(modeId);
    } else {
      _capabilitySelectionByMode[modeId] = selection;
    }
    if (!_disposed) {
      notifyListeners();
    }
    _persistCapabilities();
    return null;
  }

  /// «Сбросить»: forget the explicit selection of [modeId], returning the mode
  /// to Core's declared defaults. Other modes are untouched.
  Future<String?> resetCapabilities(String modeId) async {
    _capabilitySelectionByMode.remove(modeId);
    if (!_disposed) {
      notifyListeners();
    }
    _persistCapabilities();
    return null;
  }

  PrismCoreMode? _modeById(String modeId) {
    for (final mode in _modes) {
      if (mode.id == modeId) {
        return mode;
      }
    }
    return null;
  }

  void _persistCapabilities() {
    final store = modeStore;
    if (store == null) {
      return;
    }
    try {
      store.writeToolCapabilitySelectionSync(<String, List<String>>{
        for (final entry in _capabilitySelectionByMode.entries)
          if (entry.value.isNotEmpty) entry.key: (entry.value.toList()..sort()),
      });
    } on FileSystemException catch (error) {
      debug.warning('Не удалось сохранить разрешения режимов: $error');
    }
  }

  /// Loads the per-mode default models from the core, falling back to the
  /// client state file only when the core does not know the methods.
  ///
  /// `prism.mode.default_model.get` answers `{models: {mode_id: {provider,
  /// model}}}`. An older core throws `-32601`; that is the one case where the
  /// client keeps the map itself, and [modeDefaultModelsInCore] becomes false so
  /// the settings window can say so instead of implying the core saved it.
  Future<void> loadModeDefaultModels() async {
    if (_disposed) {
      return;
    }
    var inCore = true;
    try {
      final payload = await gateway.call('prism.mode.default_model.get');
      _modeDefaultModels = PrismModeDefaultModels.fromJson(payload['models']);
      _modeDefaultModelsError = null;
    } on GatewayRpcException catch (error) {
      if (!error.isMethodNotFound) {
        _modeDefaultModelsError = error.message;
        _modeDefaultModelsLoaded = true;
        if (!_disposed) {
          notifyListeners();
        }
        return;
      }
      inCore = false;
      _modeDefaultModelsError = null;
    } on GatewayException catch (error) {
      _modeDefaultModelsError = error.message;
      _modeDefaultModelsLoaded = true;
      if (!_disposed) {
        notifyListeners();
      }
      return;
    }
    if (!inCore) {
      final stored = await modeStore?.readModeDefaultModels();
      _modeDefaultModels = PrismModeDefaultModels.fromJson(stored);
    }
    _modeDefaultModelsInCore = inCore;
    _modeDefaultModelsLoaded = true;
    debug.add(
      'Модели по режимам: ${_modeDefaultModels.byMode.length}'
      '${inCore ? ' (ядро)' : ' (клиент: RPC не поддерживается)'}',
    );
    if (!_disposed) {
      notifyListeners();
    }
  }

  /// Stores or clears the default model of one mode.
  ///
  /// The write goes to Prism Core when it answers the RPC. If the core reports
  /// the method missing, the same map is written to the client state file and
  /// [modeDefaultModelsInCore] flips to false — the choice still works, and the
  /// settings window tells the user where it lives.
  Future<bool> setModeDefaultModel(
    String modeId,
    PrismModeDefaultModel? selection,
  ) async {
    final id = modeId.trim();
    if (_disposed || id.isEmpty) {
      return false;
    }
    if (_modeDefaultModelsInCore) {
      try {
        final payload = await gateway.call(
          'prism.mode.default_model.set',
          <String, dynamic>{
            'mode_id': id,
            if (selection != null) 'provider': selection.provider,
            if (selection != null) 'model': selection.model,
          },
        );
        _modeDefaultModels = PrismModeDefaultModels.fromJson(payload['models']);
        _modeDefaultModelsError = null;
        if (!_disposed) {
          notifyListeners();
        }
        return true;
      } on GatewayRpcException catch (error) {
        if (!error.isMethodNotFound) {
          _modeDefaultModelsError = error.message;
          if (!_disposed) {
            notifyListeners();
          }
          return false;
        }
        _modeDefaultModelsInCore = false;
        _modeDefaultModelsError = null;
      } on GatewayException catch (error) {
        _modeDefaultModelsError = error.message;
        if (!_disposed) {
          notifyListeners();
        }
        return false;
      }
    }
    _modeDefaultModels = _modeDefaultModels.withSelection(id, selection);
    try {
      await modeStore?.writeModeDefaultModels(_modeDefaultModels.toJson());
    } on Exception catch (error) {
      debug.warning('Не удалось сохранить модель режима: $error');
    }
    if (!_disposed) {
      notifyListeners();
    }
    return true;
  }

  /// Clears the default model of one mode (the «Не задана» menu item).
  Future<bool> clearModeDefaultModel(String modeId) =>
      setModeDefaultModel(modeId, null);

  /// Applies the mode's default model to the next turn of a new chat.
  ///
  /// Flutter has one core route, not a model attached to every chat, so this is
  /// `prism.model.select`: the same call the composer chip makes. A core that
  /// refuses it leaves the route untouched and the failure is only logged —
  /// creating a chat must never be blocked by a saved default.
  Future<void> _applyModeDefaultModel(String modeId) async {
    final selection = _modeDefaultModels.forMode(modeId);
    if (selection == null) {
      return;
    }
    if (_route.provider == selection.provider &&
        _route.model == selection.model) {
      return;
    }
    final applied = await selectModel(
      ModelOption(
        id: selection.model,
        label: selection.model,
        provider: selection.provider,
      ),
    );
    if (applied) {
      debug.add(
        'Модель режима $modeId применена к новому чату: '
        '${selection.provider}/${selection.model}',
      );
    } else {
      debug.warning(
        'Не удалось применить модель режима $modeId: '
        '${selection.provider}/${selection.model}',
      );
    }
  }

  /// Reads the client's remembered mode and applies it to the first chat.
  ///
  /// Called from the constructor (fire-and-forget) and awaited by tests. A
  /// saved id is applied optimistically: `loadModes` later normalises it when
  /// this core does not offer it. A choice made in this launch always wins over
  /// a late restore.
  Future<void> restoreSavedMode() async {
    final store = modeStore;
    if (store == null || _disposed) {
      return;
    }
    final saved = await store.read();
    if (_disposed || saved == null || saved.isEmpty || _modeChosenByUser) {
      return;
    }
    _preferredModeId = saved;
    if (_modes.isNotEmpty && !_modes.any((mode) => mode.id == saved)) {
      final fallback = _modes.first.id;
      debug.warning(
        'Сохранённый режим $saved не предложен ядром — запоминаю $fallback',
      );
      _preferredModeId = fallback;
      unawaited(_saveMode(fallback));
      return;
    }
    for (final session in _sessions) {
      if (session.modeId != saved) {
        session.modeId = saved;
        _selectedActionByChat.remove(session.id);
      }
    }
    debug.add('Режим восстановлен из профиля клиента: $saved');
    notifyListeners();
    // Before the handshake the catalog cannot answer; `loadModes` loads the
    // saved mode's actions once the core is up.
    if (gateway.state == GatewayState.connected) {
      unawaited(loadModeActions());
    }
  }

  Future<void> _saveMode(String modeId) async {
    try {
      await modeStore?.write(modeId);
    } on Exception catch (error) {
      debug.warning('Не удалось сохранить режим: $error');
    }
  }

  /// Remembers the interface language in the client state file. Prism Core's
  /// profile setting stays `ru` (the gateway accepts no other value), so this
  /// preference deliberately never travels over RPC.
  Future<void> rememberLanguage(String code) async {
    try {
      await modeStore?.writeLanguage(code);
    } on Exception catch (error) {
      debug.warning('Не удалось сохранить язык интерфейса: $error');
    }
    if (_disposed) {
      return;
    }
    _clientSettings = _clientSettings.copyWith(language: code);
    notifyListeners();
  }

  /// Applies “обновлять сессии при запуске” and remembers it for the next
  /// launch. The change takes effect on the next handshake, not retroactively.
  Future<void> setRefreshSessionsOnLaunch(bool enabled) async {
    if (_disposed || _refreshSessionsOnLaunch == enabled) {
      return;
    }
    _refreshSessionsOnLaunch = enabled;
    notifyListeners();
    try {
      await modeStore?.writeRefreshSessionsOnLaunch(enabled);
    } on Exception catch (error) {
      debug.warning('Не удалось сохранить настройку сессий: $error');
    }
  }

  /// Remembers whether the sidebar is shown when the window opens. The change
  /// applies on the next launch, not to the window already on screen.
  Future<void> setShowSidebarOnLaunch(bool visible) async {
    if (_disposed || _showSidebarOnLaunch == visible) {
      return;
    }
    _showSidebarOnLaunch = visible;
    notifyListeners();
    try {
      await modeStore?.writeShowSidebarOnLaunch(visible);
    } on Exception catch (error) {
      debug.warning('Не удалось сохранить настройку боковой панели: $error');
    }
  }

  /// Paints a level Core has already persisted outside the chat.
  ///
  /// The settings window writes `config.set reasoning` itself; this method only
  /// updates the route the header, the chip and `prism.execute` read, so the
  /// next turn cannot keep the previous level.
  void adoptPersistedReasoningLevel(String level) {
    final normalized = level.trim().toLowerCase();
    if (_disposed || !reasoningLevels.contains(normalized)) {
      return;
    }
    if (_route.reasoningLevel == normalized && _route.reasoningReported) {
      return;
    }
    _route = _route.copyWith(reasoningLevel: normalized);
    notifyListeners();
  }

  /// Remembers the reasoning level new chats start with.
  Future<void> setDefaultChatReasoning(String level) async {
    final normalized = level.trim().toLowerCase();
    if (_disposed || !ChatController.reasoningLevels.contains(normalized)) {
      return;
    }
    if (_defaultChatReasoning == normalized) {
      return;
    }
    _defaultChatReasoning = normalized;
    notifyListeners();
    try {
      await modeStore?.writeDefaultChatReasoning(normalized);
    } on Exception catch (error) {
      debug.warning('Не удалось сохранить уровень размышления: $error');
    }
  }

  /// Remembers the mode new chats start with without changing the open chat.
  Future<void> setDefaultMode(String modeId) async {
    final id = modeId.trim();
    if (_disposed || id.isEmpty) {
      return;
    }
    if (_modes.isNotEmpty && !_modes.any((mode) => mode.id == id)) {
      return;
    }
    if (_preferredModeId == id) {
      return;
    }
    _preferredModeId = id;
    notifyListeners();
    await _saveMode(id);
  }

  /// Reads the interface zoom saved by a previous launch.
  ///
  /// Called from the constructor (fire-and-forget) and awaited by tests. A
  /// missing or out-of-range value keeps the 100 % default.
  Future<void> restoreSavedInterfaceScale() async {
    final store = modeStore;
    if (store == null || _disposed) {
      return;
    }
    final saved = await store.readInterfaceScale();
    if (_disposed || saved == null) {
      return;
    }
    final normalized = PrismInterfaceScale.normalized(saved);
    if ((normalized - _interfaceScale).abs() < 0.0001) {
      return;
    }
    _interfaceScale = normalized;
    notifyListeners();
  }

  /// Applies [value] immediately and remembers it for the next launch.
  ///
  /// The menu, the keyboard and a future settings control all go through this
  /// one method, so the clamp and the 10 % grid never differ between them.
  Future<void> setInterfaceScale(double value) async {
    if (_disposed) {
      return;
    }
    final normalized = PrismInterfaceScale.normalized(value);
    final changed = (normalized - _interfaceScale).abs() > 0.0001;
    _interfaceScale = normalized;
    if (changed) {
      notifyListeners();
    }
    try {
      await modeStore?.writeInterfaceScale(normalized);
    } on Exception catch (error) {
      debug.warning('Не удалось сохранить масштаб интерфейса: $error');
    }
  }

  Future<void> zoomInterfaceIn() =>
      setInterfaceScale(_interfaceScale + PrismInterfaceScale.step);

  Future<void> zoomInterfaceOut() =>
      setInterfaceScale(_interfaceScale - PrismInterfaceScale.step);

  Future<void> resetInterfaceScale() =>
      setInterfaceScale(PrismInterfaceScale.normal);

  /// Reads the chat view saved by a previous launch.
  ///
  /// A missing value keeps [PrismChatLayout.initial]; only a value the store
  /// accepted as one of the two reference strings can override it.
  Future<void> restoreSavedChatLayout() async {
    final store = modeStore;
    if (store == null || _disposed) {
      return;
    }
    final saved = await store.readChatLayout();
    if (_disposed || saved == null || saved == _chatLayout) {
      return;
    }
    _chatLayout = saved;
    notifyListeners();
  }

  /// Applies [layout] immediately and remembers it for the next launch.
  ///
  /// «Внешний вид» will call this from its «Вид чата» segments; until then the
  /// shipped default is [PrismChatLayout.initial].
  Future<void> setChatLayout(PrismChatLayout layout) async {
    if (_disposed) {
      return;
    }
    final changed = layout != _chatLayout;
    _chatLayout = layout;
    if (changed) {
      notifyListeners();
    }
    try {
      // Synchronous: the read-modify-write of the state file must not race an
      // appearance save into dropping this field (0.1.10.60).
      modeStore?.writeChatLayoutSync(layout);
    } on Exception catch (error) {
      debug.warning('Не удалось сохранить вид чата: $error');
    }
  }

  /// Applies a new appearance mode immediately (the root rebuilds
  /// `MaterialApp`) and remembers it for the next launch.
  Future<void> setAppearanceMode(PrismAppearanceMode mode) async {
    if (_disposed || mode == _appearanceMode) {
      return;
    }
    _appearanceMode = mode;
    notifyListeners();
    _persistAppearance();
  }

  /// Applies an accent immediately. Returns false for anything that is not a
  /// six-digit hex colour, so the field can show its error without repainting
  /// the interface with a fallback.
  Future<bool> setAccentHex(String value) async {
    final normalized = PrismAccentPalette.normalize(value);
    if (_disposed || normalized == null) {
      return false;
    }
    if (_accentHex == normalized) {
      return true;
    }
    _accentHex = normalized;
    notifyListeners();
    _persistAppearance();
    return true;
  }

  /// Selects one of the ready-made swatches.
  Future<bool> setAccentPreset(PrismAccentPreset preset) =>
      setAccentHex(preset.hex);

  /// Compact window: hides the sidebar and tightens the workspace. The window
  /// itself is not resized; Flutter has no window-size API without a plugin.
  Future<void> setCompactWindow(bool compact) async {
    if (_disposed || compact == _compactWindow) {
      return;
    }
    _compactWindow = compact;
    notifyListeners();
    _persistAppearance();
  }

  /// Composer growth limit, 1…4 lines.
  Future<void> setComposerMaximumLines(int lines) async {
    final normalized = lines.clamp(1, 4).toInt();
    if (_disposed || normalized == _composerMaximumLines) {
      return;
    }
    _composerMaximumLines = normalized;
    notifyListeners();
    _persistAppearance();
  }

  /// Switches every settings button and switch between the compact chrome and
  /// the reference's custom style.
  Future<void> setControlStyle(PrismControlStyle style) async {
    if (_disposed || style == _controlStyle) {
      return;
    }
    _controlStyle = style;
    notifyListeners();
    _persistAppearance();
  }

  /// Shows or hides the «Prism Core» section in the settings navigation.
  Future<void> setShowPrismCoreSection(bool visible) async {
    if (_disposed || visible == _showPrismCoreSection) {
      return;
    }
    _showPrismCoreSection = visible;
    notifyListeners();
    _persistAppearance();
  }

  /// One atomic write for all six appearance fields.
  void _persistAppearance() {
    try {
      modeStore?.writeAppearanceSettingsSync(
        mode: _appearanceMode,
        accentHex: _accentHex,
        compactWindow: _compactWindow,
        composerMaxLines: _composerMaximumLines,
        controlStyle: _controlStyle,
        showPrismCoreSection: _showPrismCoreSection,
      );
    } on Exception catch (error) {
      debug.warning('Не удалось сохранить оформление: $error');
    }
  }

  /// Switches the open chat's mode. Only a mode this core actually listed is
  /// accepted; an unknown id would make every following turn fail at Core.
  ///
  /// The transcript and a running turn are untouched: the new mode applies to
  /// the next `prism.execute`, exactly like the reference
  /// (`App.swift:2262–2275`). The choice is also remembered for the next launch
  /// and for 「Новый чат」.
  void selectMode(String modeId) {
    final id = modeId.trim();
    if (_disposed || id.isEmpty) {
      return;
    }
    if (!_modes.any((mode) => mode.id == id)) {
      return;
    }
    _modeChosenByUser = true;
    _preferredModeId = id;
    unawaited(_saveMode(id));
    final session = activeSession;
    if (session.modeId == id) {
      return;
    }
    session.modeId = id;
    // An action belongs to one mode; a switch drops the label instead of
    // sending a stale `action_id` the core would refuse.
    _selectedActionByChat.remove(session.id);
    debug.add('Режим сеанса: $id ($selectedModeLabel)');
    notifyListeners();
    unawaited(loadModeActions());
  }

  /// Reads `prism.actions.catalog` for [modeId] (the open mode by default).
  ///
  /// A successful answer replaces the cached list. A failure keeps the last
  /// good list usable and records why it is stale, so the panel can say so
  /// rather than pretending the mode has no actions.
  Future<void> loadModeActions({String? modeId, bool force = false}) async {
    if (_disposed) {
      return;
    }
    final target = (modeId ?? selectedModeId).trim();
    if (target.isEmpty) {
      return;
    }
    // A second caller waits for the load already in flight instead of getting
    // an instantly "finished" answer with no catalog behind it.
    final inFlight = _actionLoadFutures[target];
    if (inFlight != null) {
      return inFlight;
    }
    if (!force) {
      if (_actionsByMode.containsKey(target) &&
          _actionFailureByMode[target] == null) {
        return;
      }
      if (_actionFailureByMode[target] ==
          PrismActionCatalogFailure.unsupported) {
        return;
      }
    }
    final future = _loadModeActionsFor(target);
    _actionLoadFutures[target] = future;
    _loadingActionModes.add(target);
    if (target == selectedModeId) {
      notifyListeners();
    }
    try {
      await future;
    } finally {
      _actionLoadFutures.remove(target);
      _loadingActionModes.remove(target);
      if (!_disposed) {
        notifyListeners();
      }
    }
  }

  Future<void> _loadModeActionsFor(String target) async {
    _actionFailureByMode.remove(target);
    try {
      final payload = await gateway.call(
        'prism.actions.catalog',
        <String, dynamic>{'mode': target},
      );
      final rows = PrismModeAction.listFromPayload(payload['actions']);
      _actionsByMode[target] = rows;
      _actionFailureByMode.remove(target);
      debug.add('Действия режима $target: ${rows.length}');
    } on GatewayTimeoutException catch (error) {
      _actionFailureByMode[target] = PrismActionCatalogFailure.timedOut;
      debug.warning('Действия режима $target: тайм-аут (${error.message})');
    } on GatewayRpcException catch (error) {
      _actionFailureByMode[target] =
          error.isMethodNotFound ||
              prismCatalogUnsupported(code: error.code, message: error.message)
          ? PrismActionCatalogFailure.unsupported
          : PrismActionCatalogFailure.unavailable;
      debug.warning('Действия режима $target: ${error.message}');
    } on GatewayException catch (error) {
      _actionFailureByMode[target] = PrismActionCatalogFailure.unavailable;
      debug.warning('Действия режима $target: ${error.message}');
    }
  }

  /// Explicit retry after a timeout or a transport failure.
  Future<void> retryModeActions({String? modeId}) =>
      loadModeActions(modeId: modeId, force: true);

  /// Picks one action for the open chat. Only an action from the open mode's
  /// current catalog is accepted.
  void selectAction(PrismModeAction action) {
    if (_disposed) {
      return;
    }
    if (!modeActions.any((candidate) => candidate.id == action.id)) {
      return;
    }
    _selectedActionByChat[activeSession.id] = action;
    debug.add('Действие сеанса: ${action.id} (${action.title})');
    notifyListeners();
  }

  void clearSelectedAction() {
    if (_disposed || _selectedActionByChat.remove(activeSession.id) == null) {
      return;
    }
    notifyListeners();
  }

  /// Asks Core to re-read the current provider's catalog. `prism.model.catalog`
  /// answers `{providers: [{slug, name, models}], model, provider}`; only the
  /// model list is merged into the route. The catalog carries no credential
  /// fields, so it must never repaint `authenticated`/`key_hint` — that was the
  /// second source that made the key blink.
  Future<bool> refreshModelCatalog() async {
    if (_isRefreshingCatalog) {
      return false;
    }
    _isRefreshingCatalog = true;
    _catalogError = null;
    if (!_disposed) {
      notifyListeners();
    }
    try {
      final result = await gateway.call(
        'prism.model.catalog',
        <String, dynamic>{'refresh': true},
      );
      _applyPickerCatalog(result);
      debug.add('Каталог моделей обновлён: ${_route.models.length}');
      return true;
    } on GatewayRpcException catch (error) {
      _catalogError = error.isMethodNotFound
          ? tr('core.model_catalog_unsupported')
          : error.message;
      debug.warning('Не удалось обновить каталог: $_catalogError');
      return false;
    } on GatewayException catch (error) {
      _catalogError = error.message;
      debug.warning('Не удалось обновить каталог: ${error.message}');
      return false;
    } finally {
      _isRefreshingCatalog = false;
      if (!_disposed) {
        notifyListeners();
      }
    }
  }

  /// Only models and their count change here. Provider, model and the key
  /// verdict stay exactly as the last route answer reported them.
  void _applyPickerCatalog(Map<String, dynamic> payload) {
    _route = _route.withModelsFrom(payload);
  }

  /// Sends a chip pick to Core and repaints from its answer, not from a local
  /// guess. Older cores without `prism.model.select` keep the pick for this
  /// process and say so in the debug log.
  Future<bool> selectModel(ModelOption option) async {
    final provider = option.provider.trim().isNotEmpty
        ? option.provider.trim()
        : _route.provider.trim();
    final model = option.id.trim();
    if (provider.isEmpty || model.isEmpty) {
      return false;
    }
    try {
      final result = await gateway.call('prism.model.select', <String, dynamic>{
        'provider': provider,
        'model': model,
      });
      _applyRoutePayload(
        result,
        fallback: _route.copyWith(
          provider: provider,
          model: model,
          modelLabel: option.label,
          providerLabel: _route.providerLabel,
          source: 'selected',
        ),
      );
      debug.add('Модель выбрана: $provider/$model');
      if (!_disposed) {
        notifyListeners();
      }
      return true;
    } on GatewayRpcException catch (error) {
      if (error.isMethodNotFound) {
        // Ядро не поддерживает prism.model.select: пара применяется только в
        // этом клиенте. Сохранённый ключ не трогаем — он относится к провайдеру,
        // а не к выбранной модели, и не должен мигнуть при смене модели.
        _route = _route.copyWith(
          provider: provider,
          model: model,
          modelLabel: option.label,
          source: 'selected',
        );
        debug.warning(
          'Ядро не поддерживает prism.model.select; модель $model '
          'применена только в этом клиенте.',
        );
        if (!_disposed) {
          notifyListeners();
        }
        return true;
      }
      debug.error('Не удалось выбрать модель: ${error.message}');
      return false;
    } on GatewayException catch (error) {
      debug.error('Не удалось выбрать модель: ${error.message}');
      return false;
    }
  }

  /// Persists the reasoning level and paints the value Core reports back.
  Future<bool> selectReasoningLevel(String level) async {
    final normalized = level.trim().toLowerCase();
    if (!reasoningLevels.contains(normalized)) {
      return false;
    }
    try {
      final result = await gateway.call('config.set', <String, dynamic>{
        'key': 'reasoning',
        'value': normalized,
        'scope': 'global',
      });
      final applied = result['value'];
      _route = _route.copyWith(
        reasoningLevel: applied is String && applied.trim().isNotEmpty
            ? applied.trim()
            : normalized,
      );
      debug.add('Уровень размышления: ${_route.reasoningLevel}');
      if (!_disposed) {
        notifyListeners();
      }
      return true;
    } on GatewayRpcException catch (error) {
      if (error.isMethodNotFound) {
        _route = _route.copyWith(reasoningLevel: normalized);
        debug.warning(
          'Ядро не поддерживает config.set reasoning; уровень $normalized '
          'применён к следующему запросу.',
        );
        if (!_disposed) {
          notifyListeners();
        }
        return true;
      }
      debug.error('Не удалось сменить уровень размышления: ${error.message}');
      return false;
    } on GatewayException catch (error) {
      debug.error('Не удалось сменить уровень размышления: ${error.message}');
      return false;
    }
  }

  /// One timer per turn: the notice is a client-side hint that the turn is
  /// taking longer than the profile's threshold, not a system notification.
  void _startLongTaskTimer() {
    _longTaskTimer?.cancel();
    _longTaskNotice = false;
    final seconds = _clientSettings.notifyThresholdSeconds;
    _longTaskTimer = Timer(Duration(seconds: seconds), () {
      if (_disposed || !_isSending) {
        return;
      }
      _longTaskNotice = true;
      notifyListeners();
    });
  }

  /// Asks Core to interrupt this exact execution; the turn's own result then
  /// settles the bubble (partial text is kept).
  Future<void> cancelGeneration() async {
    final executionId = _activeExecutionId;
    final runtimeId = _activeRuntimeId;
    if (!_isSending ||
        _cancelling ||
        executionId == null ||
        runtimeId == null) {
      return;
    }
    _cancelling = true;
    if (!_disposed) {
      notifyListeners();
    }
    try {
      final result = await gateway.call('session.interrupt', <String, dynamic>{
        'session_id': runtimeId,
        'expected_prism_execution_id': executionId,
      });
      if (result['interrupted'] == true) {
        _cancelRequested = true;
        debug.add('Отмена отправлена в ядро: execution=$executionId');
      } else {
        _cancelling = false;
        debug.warning('Ядро не подтвердило отмену execution=$executionId.');
      }
    } on GatewayException catch (error) {
      _cancelling = false;
      debug.error('Не удалось отменить генерацию: ${error.message}');
    }
    if (!_disposed) {
      notifyListeners();
    }
  }

  /// Levels Core applies. `ultra` is accepted on the wire but normalized to
  /// `max`, so it is not offered as a separate checkable state here.
  static const List<String> reasoningLevels = <String>[
    'off',
    'low',
    'medium',
    'high',
    'xhigh',
    'max',
  ];

  /// Opens a blank tab. Nothing is written to the core here: the draft becomes
  /// a stored chat only when [_sendTurn] sees its first message and calls
  /// `session.create` (`App.swift:2295–2318`).
  ///
  /// One empty chat is enough. Pressing «Новый чат» again on an untouched draft
  /// returns to that same tab instead of producing indistinguishable rows; the
  /// reference blocks the same gesture in `PrismNewChatPolicy.canCreate`.
  Future<void> newChat() async {
    final reusable = _emptyDraft();
    if (reusable != null) {
      // A reused blank tab is still a new chat: it inherits the mode the person
      // is using right now, exactly like a freshly inserted draft below.
      reusable.modeId = _preferredModeId ?? selectedModeId;
      _selectSession(reusable);
      _openTabFor(reusable);
      _sessionActionError = null;
      messageFocus = null;
      notifyListeners();
      // The mode's own default model applies to the chat being created, not to
      // whichever chat was open before.
      final apply = _applyModeDefaultModel(reusable.modeId);
      _pendingModeDefaultApply = apply;
      await apply;
      if (identical(_pendingModeDefaultApply, apply)) {
        _pendingModeDefaultApply = null;
      }
      return;
    }
    // A new chat starts with the mode the person is using right now, or the
    // mode remembered from the previous launch when an older chat is open —
    // silently dropping the choice would look like the chip did not save
    // anything (`ChatSession.modeId`, `prism.defaultMode` in the reference).
    final session = ChatSession(
      id: _nextSessionId(),
      modeId: _preferredModeId ?? selectedModeId,
    );
    _sessions.insert(0, session);
    _activeSessionId = session.id;
    _openTabFor(session);
    _sessionActionError = null;
    messageFocus = null;
    debug.add('Открыт черновик ${session.id} (сеанс ядра не создавался)');
    notifyListeners();
    final apply = _applyModeDefaultModel(session.modeId);
    _pendingModeDefaultApply = apply;
    await apply;
    if (identical(_pendingModeDefaultApply, apply)) {
      _pendingModeDefaultApply = null;
    }
  }

  /// The draft a second «Новый чат» may reuse: no core row, no messages and no
  /// typed text. A draft with content is a real unsent chat and is left alone.
  ChatSession? _emptyDraft() {
    for (final session in _sessions) {
      if (session.isDraft &&
          session.messages.isEmpty &&
          composerTextFor(session.id).trim().isEmpty) {
        return session;
      }
    }
    return null;
  }

  /// What the composer holds for [id]. Empty when the chat has no unsent text.
  String composerTextFor(String id) => _composerTextByChat[id] ?? '';

  /// Text of the chat on screen, used by the «one empty chat» rule.
  String get activeComposerText => composerTextFor(_activeSessionId);

  /// Remembers typed text without rebuilding the window on every keystroke.
  void updateComposerText(String id, String text) {
    if (text.isEmpty) {
      _composerTextByChat.remove(id);
    } else {
      _composerTextByChat[id] = text;
    }
  }

  /// Selects a chat and loads its transcript when it has not been opened yet.
  /// The previous chat keeps its [ChatSession.messages] untouched.
  void selectChat(String id) {
    final session = _sessionById(id);
    if (session == null) {
      return;
    }
    _selectSession(session);
    // Opening a chat from the sidebar puts it on screen in a tab of its own.
    _openTabFor(session);
    notifyListeners();
    if (session.isStored &&
        session.messages.isEmpty &&
        !session.historyLoading) {
      unawaited(loadSessionHistory(session));
    }
  }

  /// The stored chat whose core id is [storedId], or null when the core list
  /// does not contain it (deleted, archived, or filtered out).
  ChatSession? sessionByStoredId(String storedId) {
    for (final session in _sessions) {
      if (session.storedId == storedId) {
        return session;
      }
    }
    return null;
  }

  /// The bubble a search hit addresses, for the sidebar's "reveal" flow.
  /// Null means the hit points at a message this transcript does not contain.
  MessageFocusRequest? messageFocus;

  int _messageFocusToken = 0;

  /// Opens the chat behind a message hit, loads its history when needed, then
  /// asks the transcript to scroll to that row and highlight it. Returns false
  /// only when the core no longer lists the chat.
  Future<bool> revealSearchHit(MessageSearchHit hit) async {
    var session = sessionByStoredId(hit.sessionId);
    if (session == null) {
      await refreshSessions();
      session = sessionByStoredId(hit.sessionId);
    }
    // A title hit carries the chat as the core described it; adopt it when the
    // sidebar has not loaded that row yet, so the hit is still openable.
    if (session == null) {
      session = hit.session;
      if (session != null) {
        _sessions.insert(0, session);
        notifyListeners();
      }
    }
    if (session == null) {
      return false;
    }
    _selectSession(session);
    if (session.isStored && session.messages.isEmpty) {
      await loadSessionHistory(session);
    }
    // A title hit addresses the chat, not a bubble: opening it is the whole
    // job. Highlighting an arbitrary row would point at a stranger message.
    if (hit.isTitleHit) {
      messageFocus = null;
      notifyListeners();
      return true;
    }
    messageFocus = MessageFocusRequest(
      sessionId: session.id,
      rowId: hit.messageId,
      fragment: hit.snippet.length > 30
          ? hit.snippet.substring(0, 30)
          : hit.snippet,
      query: hit.query,
      token: ++_messageFocusToken,
    );
    notifyListeners();
    return true;
  }

  /// Drops the highlight (a new chat, a different session, a new search).
  void clearMessageFocus() {
    if (messageFocus == null) {
      return;
    }
    messageFocus = null;
    notifyListeners();
  }

  /// Reads `prism.search.messages`. The core owns query sanitizing, the
  /// 50-row cap and the profile boundary; this only parses the projection.
  Future<List<MessageSearchHit>> searchMessages(
    String query, {
    int limit = 50,
  }) async {
    final trimmed = query.trim();
    // The contract requires 2–200 characters after trimming. Returning an
    // empty result for a shorter needle keeps this public method from asking
    // Core a question Core answers with 4000; the sidebar already treats such
    // a query as inactive.
    if (trimmed.length < 2) {
      return const <MessageSearchHit>[];
    }
    // The wire refuses a query longer than 200 characters; a pasted log line
    // should still search its beginning instead of failing the whole call.
    final needle = trimmed.length > 200 ? trimmed.substring(0, 200) : trimmed;
    final result = await gateway.call(
      'prism.search.messages',
      <String, dynamic>{'query': needle, 'limit': limit},
    );
    final parsed = parseMessageSearchResults(result, query: query);
    final titles = await _searchSessionTitles(result);
    if (titles.isEmpty) {
      return parsed;
    }
    return _mergeTitleHits(titles, parsed);
  }

  /// Reads `prism.search.sessions` — the chats whose TITLE matches but that the
  /// sidebar has not loaded. Those chats become a hit addressed at their
  /// [MessageSearchHit.messageId] sentinel: opening it selects the chat, and
  /// the transcript has no row to highlight.
  ///
  /// A core that predates the method answers `method_not_found`; the sidebar
  /// then keeps title filtering to the loaded list instead of failing.
  Future<List<MessageSearchHit>> _searchSessionTitles(
    Map<String, dynamic> messagesPayload,
  ) async {
    final query = messagesPayload['query']?.toString().trim() ?? '';
    if (query.isEmpty) {
      return const <MessageSearchHit>[];
    }
    Map<String, dynamic> payload;
    try {
      payload = await gateway.call('prism.search.sessions', <String, dynamic>{
        'query': query,
        'limit': 50,
      });
    } on GatewayRpcException catch (error) {
      if (error.code == -32601 || error.code == 4041) {
        return const <MessageSearchHit>[];
      }
      rethrow;
    }
    return parseSessionSearchResults(payload, query: query);
  }

  /// Title hits first, then message hits. A chat matched by title is not
  /// repeated by its own messages: the title row is what the person typed.
  static List<MessageSearchHit> _mergeTitleHits(
    List<MessageSearchHit> titles,
    List<MessageSearchHit> messages,
  ) {
    final titledIds = <String>{for (final hit in titles) hit.sessionId};
    return <MessageSearchHit>[
      ...titles,
      for (final hit in messages)
        if (!titledIds.contains(hit.sessionId)) hit,
    ];
  }

  /// Awaitable form used by the UI and tests: select, then finish the history
  /// read before returning. A failed read stays in [ChatSession.historyError].
  Future<void> openSession(String id) async {
    final session = _sessionById(id);
    if (session == null) {
      return;
    }
    _selectSession(session);
    if (session.isStored && session.messages.isEmpty) {
      await loadSessionHistory(session);
    }
  }

  void _selectSession(ChatSession session) {
    if (_activeSessionId != session.id) {
      _activeSessionId = session.id;
      _sessionActionError = null;
      // A highlight belongs to the chat it was revealed in.
      messageFocus = null;
      notifyListeners();
    }
  }

  /// Reads the core's session list. Called once at startup and after every
  /// finished turn, so the sidebar never drifts from the durable store.
  Future<void> refreshSessions() async {
    if (_disposed || _isLoadingSessions) {
      return;
    }
    if (!isConnected) {
      _sessionListError = tr('core.no_connection');
      notifyListeners();
      return;
    }
    _isLoadingSessions = true;
    _sessionListError = null;
    notifyListeners();
    try {
      final result = await gateway.call('session.list', <String, dynamic>{
        'limit': 200,
      });
      final rawRows = result['sessions'];
      if (rawRows is! List) {
        throw GatewayProtocolException(tr('core.session_list_shape'));
      }
      final rows = <_CoreSessionRow>[];
      for (final raw in rawRows) {
        final row = _CoreSessionRow.tryParse(raw);
        if (row != null) {
          rows.add(row);
        }
      }
      _mergeCoreSessions(rows);
      _sessionsLoaded = true;
      _applyInitialCoreSelection();
      debug.add('Сеансы ядра: ${rows.length}');
    } on GatewayRpcException catch (error) {
      _sessionListError = error.isMethodNotFound
          ? tr('core.session_list_unsupported')
          : error.message;
      debug.warning('Не удалось прочитать сеансы: $_sessionListError');
    } on GatewayException catch (error) {
      _sessionListError = error.message;
      debug.warning('Не удалось прочитать сеансы: ${error.message}');
    } on Object catch (error) {
      _sessionListError = tr(
        'core.session_read_failed',
        args: {'error': error},
      );
      debug.warning(_sessionListError!);
    } finally {
      _isLoadingSessions = false;
      if (!_disposed) {
        notifyListeners();
      }
    }
  }

  void _mergeCoreSessions(List<_CoreSessionRow> rows) {
    final previousStored = <String, ChatSession>{
      for (final session in _sessions)
        if (session.isStored) session.storedId!: session,
    };
    final drafts = _sessions.where((session) => !session.isStored).toList();
    final merged = <ChatSession>[];
    for (final row in rows) {
      final existing = previousStored.remove(row.id);
      if (existing != null) {
        if (row.title.trim().isNotEmpty) {
          existing.title = row.title.trim();
        }
        existing.previewText = row.preview;
        existing.messageCount = row.messageCount;
        existing.startedAt = row.startedAt;
        existing.lastActive = row.lastActive;
        merged.add(existing);
        continue;
      }
      merged.add(
        ChatSession(
          id: 'stored-${row.id}',
          storedId: row.id,
          title: row.title.trim().isEmpty
              ? tr('session.untitled')
              : row.title.trim(),
          previewText: row.preview,
          messageCount: row.messageCount,
          modeId: _preferredModeId ?? 'universal',
          startedAt: row.startedAt,
          lastActive: row.lastActive,
        ),
      );
    }
    // A stored chat the core no longer lists is gone: drop its cached copy.
    // Exception: a chat this process still holds a live runtime for — the row
    // may simply not be visible yet (a just-finished turn), and dropping the
    // partial transcript would be worse than a one-refresh lag.
    for (final leftover in previousStored.values) {
      if (leftover.runtimeId != null ||
          (leftover.id == _activeSessionId && _isSending)) {
        merged.add(leftover);
      }
    }
    drafts.sort((a, b) => b.lastActive.compareTo(a.lastActive));
    merged.sort((a, b) => b.lastActive.compareTo(a.lastActive));
    _sessions
      ..clear()
      ..addAll(drafts)
      ..addAll(merged);
    if (_sessionById(_activeSessionId) == null) {
      if (_sessions.isEmpty) {
        _sessions.add(
          ChatSession(
            id: _nextSessionId(),
            modeId: _preferredModeId ?? 'universal',
          ),
        );
      }
      _activeSessionId = _sessions.first.id;
    }
    _pruneTabs();
  }

  /// First launch: an untouched draft gives way to the most recent saved chat,
  /// so a restart actually shows the history the user came back for.
  void _applyInitialCoreSelection() {
    if (_initialCoreSelectionApplied) {
      return;
    }
    _initialCoreSelectionApplied = true;
    final active = _sessionById(_activeSessionId);
    if (active == null || active.isStored || active.messages.isNotEmpty) {
      return;
    }
    for (final session in _sessions) {
      if (session.isStored) {
        _activeSessionId = session.id;
        unawaited(loadSessionHistory(session));
        return;
      }
    }
  }

  /// Reads one stored chat's transcript. With a live runtime it asks
  /// `session.history`; otherwise it asks `session.resume` (which mints the
  /// runtime this chat's next turn continues). Both return the core's
  /// display projection, replayed through the same widgets as live messages.
  Future<void> loadSessionHistory(ChatSession session) async {
    if (_disposed || !session.isStored || session.historyLoading) {
      return;
    }
    session.historyLoading = true;
    session.historyError = null;
    final generation = ++session.historyGeneration;
    notifyListeners();
    try {
      List<dynamic> rawMessages;
      final runtimeId = session.runtimeId;
      if (runtimeId != null && runtimeId.isNotEmpty) {
        final result = await gateway.call('session.history', <String, dynamic>{
          'session_id': runtimeId,
        });
        final messages = result['messages'];
        if (messages is! List) {
          throw GatewayProtocolException(tr('core.history_shape'));
        }
        rawMessages = messages;
      } else {
        final result = await gateway.call('session.resume', <String, dynamic>{
          'session_id': session.storedId,
          'defer_history': false,
          'omit_messages': false,
        });
        final runtime = result['session_id'];
        if (runtime is String && runtime.trim().isNotEmpty) {
          session.runtimeId = runtime.trim();
        }
        final stored = result['session_key'];
        if (stored is String && stored.trim().isNotEmpty) {
          // resume follows a compression tip; the tip is the id future
          // turns must continue.
          session.storedId = stored.trim();
        }
        final messages = result['messages'];
        if (messages is! List) {
          throw GatewayProtocolException(tr('core.resume_shape'));
        }
        rawMessages = messages;
        final count = result['message_count'];
        if (count is num && count >= 0) {
          session.messageCount = count.toInt();
        }
      }
      final parsed = parseSessionHistory(rawMessages);
      if (generation != session.historyGeneration) {
        debug.add('История ${session.storedId} устарела: начался новый ход.');
        return;
      }
      session.messages
        ..clear()
        ..addAll(parsed);
      session.messageCount = parsed.length;
      session.historyError = null;
      // ↑/↓ recalls this chat's own questions, including the ones from before
      // the client was started.
      composerHistory.replaceSent(session.id, <String>[
        for (final message in parsed)
          if (message.role == ChatRole.user) message.text,
      ]);
      debug.add('История ${session.storedId}: ${parsed.length} сообщений');
    } on GatewayRpcException catch (error) {
      session.historyError = error.isMethodNotFound
          ? tr('core.history_unsupported', args: {'method': error.method})
          : tr('core.open_chat_failed', args: {'error': error.message});
      debug.error(session.historyError!);
    } on GatewayException catch (error) {
      session.historyError = tr(
        'core.open_chat_failed',
        args: {'error': error.message},
      );
      debug.error(session.historyError!);
    } on Object catch (error) {
      session.historyError = tr(
        'core.read_history_failed',
        args: {'error': error},
      );
      debug.error(session.historyError!);
    } finally {
      if (generation == session.historyGeneration) {
        session.historyLoading = false;
      }
      if (!_disposed) {
        notifyListeners();
      }
    }
  }

  ChatSession? _sessionById(String id) {
    for (final session in _sessions) {
      if (session.id == id) {
        return session;
      }
    }
    return null;
  }

  /// Renames through the core. A live chat uses `session.title`; a stored but
  /// not-open chat uses `prism.session.title`; a local draft stays local
  /// because it has no durable row yet.
  Future<bool> renameChat(String id, String title) async {
    final session = _sessionById(id);
    final clean = title.trim();
    if (session == null) {
      return false;
    }
    if (clean.isEmpty) {
      _sessionActionError = tr('core.empty_name');
      return false;
    }
    final value = clean.length > 120 ? clean.substring(0, 120) : clean;
    if (!session.isStored) {
      session.title = value;
      _sessionActionError = null;
      notifyListeners();
      return true;
    }
    final runtime = session.runtimeId;
    try {
      var method = runtime != null && runtime.isNotEmpty
          ? 'session.title'
          : 'prism.session.title';
      Map<String, dynamic> result;
      try {
        result = await gateway.call(method, <String, dynamic>{
          'session_id': runtime ?? session.storedId,
          'title': value,
        });
      } on GatewayRpcException catch (error) {
        if (!error.isMethodNotFound) {
          rethrow;
        }
        method = 'prism.session.title';
        result = await gateway.call(method, <String, dynamic>{
          'session_id': session.storedId,
          'title': value,
        });
      }
      final saved = result['title'];
      if (saved is! String || saved.trim().isEmpty) {
        _sessionActionError = tr('core.rename_unconfirmed');
        debug.error(_sessionActionError!);
        return false;
      }
      session.title = saved.trim();
      _sessionActionError = null;
      debug.add('Сеанс ${session.storedId} переименован: ${session.title}');
      notifyListeners();
      return true;
    } on GatewayException catch (error) {
      _sessionActionError = tr(
        'core.rename_failed',
        args: {'error': error.message},
      );
      debug.error(_sessionActionError!);
      return false;
    }
  }

  /// Clears an unsaved draft. A stored chat's durable transcript is not this
  /// client's to erase — deletion is the only truthful option there.
  bool clearChatHistory(String id) {
    if (_isSending && id == _activeSessionId) {
      return false;
    }
    final session = _sessionById(id);
    if (session == null) {
      return false;
    }
    if (session.isStored) {
      _sessionActionError = tr('core.clear_stored');
      return false;
    }
    session.messages.clear();
    session.runtimeId = null;
    // The transcript is gone, so ↑ has nothing left to recall.
    composerHistory.replaceSent(id, const <String>[]);
    notifyListeners();
    return true;
  }

  /// Deletes a chat through the core: close its live runtime first (the core
  /// refuses to delete a live session), then delete the durable row and
  /// re-read the list to verify it is actually gone.
  Future<bool> deleteChat(String id) async {
    if (_isSending && id == _activeSessionId) {
      return false;
    }
    final session = _sessionById(id);
    if (session == null) {
      return false;
    }
    if (session.isStored) {
      final runtime = session.runtimeId;
      if (runtime != null && runtime.isNotEmpty) {
        try {
          await gateway.call('session.close', <String, dynamic>{
            'session_id': runtime,
          });
        } on GatewayRpcException catch (error) {
          if (!error.isMethodNotFound && error.code != 4007) {
            _sessionActionError = tr(
              'core.close_before_delete',
              args: {'error': error.message},
            );
            debug.error(_sessionActionError!);
            return false;
          }
        } on GatewayException catch (error) {
          _sessionActionError = tr(
            'core.close_before_delete',
            args: {'error': error.message},
          );
          debug.error(_sessionActionError!);
          return false;
        }
        session.runtimeId = null;
      }
      try {
        final result = await gateway.call('session.delete', <String, dynamic>{
          'session_id': session.storedId,
        });
        final deleted = result['deleted'];
        if (deleted is! String || deleted != session.storedId) {
          _sessionActionError = tr('core.delete_unconfirmed');
          debug.error(_sessionActionError!);
          return false;
        }
      } on GatewayRpcException catch (error) {
        _sessionActionError = error.code == 4023
            ? tr('core.delete_still_open')
            : tr('core.delete_failed', args: {'error': error.message});
        debug.error(_sessionActionError!);
        return false;
      } on GatewayException catch (error) {
        _sessionActionError = tr(
          'core.delete_failed',
          args: {'error': error.message},
        );
        debug.error(_sessionActionError!);
        return false;
      }
    }
    final storedId = session.storedId;
    _sessions.remove(session);
    _selectedActionByChat.remove(id);
    _composerTextByChat.remove(id);
    composerHistory.retainOnly(_sessions.map((session) => session.id));
    ChatSession? replacement;
    if (_activeSessionId == id) {
      if (_sessions.isEmpty) {
        _sessions.add(
          ChatSession(
            id: _nextSessionId(),
            modeId: _preferredModeId ?? 'universal',
          ),
        );
      }
      replacement = _sessions.first;
      _activeSessionId = replacement.id;
    }
    _pruneTabs();
    _sessionActionError = null;
    notifyListeners();
    // Closing a draft lands on a saved chat: its transcript must come from the
    // core now, not wait for a second click on the already-selected row.
    if (replacement != null &&
        replacement.isStored &&
        replacement.messages.isEmpty &&
        !replacement.historyLoading) {
      unawaited(loadSessionHistory(replacement));
    }
    if (storedId != null) {
      await refreshSessions();
      final resurrected = _sessions.any(
        (candidate) => candidate.storedId == storedId,
      );
      if (resurrected) {
        _sessionActionError = tr('core.delete_still_listed');
        debug.error(_sessionActionError!);
        notifyListeners();
        return false;
      }
    }
    debug.add('Сеанс $storedId удалён');
    return true;
  }

  /// Sends one turn. The user message is appended before any network/process
  /// work so the transcript never loses what the person typed.
  Future<void> sendMessage(
    String raw, {
    List<PrismAttachment> attachments = const <PrismAttachment>[],
  }) async {
    final text = raw.trim();
    if (text.isEmpty) {
      return;
    }
    // A «Новый чат» may still be selecting its mode's default model. Waiting
    // here is what makes the first turn of that chat use it.
    final pendingApply = _pendingModeDefaultApply;
    if (pendingApply != null) {
      await pendingApply;
    }
    // The turn now owns this text: it lives in the transcript, so the composer
    // draft is gone even if the core fails afterwards (the reference clears
    // `sendTextsByChat` on submit the same way).
    _composerTextByChat.remove(activeSession.id);
    composerHistory.recordSent(activeSession.id, text);
    await _sendTurn(
      text,
      appendUserMessage: true,
      attachments: attachments,
      modeId: selectedModeId,
      actionId: selectedActionId,
    );
  }

  /// Re-runs the turn behind the last failed answer without duplicating the
  /// user's text. The failed bubble is replaced by a fresh streaming one.
  Future<void> retryFailedTurn() async {
    if (_isSending || _disposed) {
      return;
    }
    final session = activeSession;
    if (session.messages.length < 2) {
      return;
    }
    final failed = session.messages.last;
    if (failed.role != ChatRole.assistant || !failed.isError) {
      return;
    }
    String? text;
    List<PrismAttachment> attachments = const <PrismAttachment>[];
    for (var index = session.messages.length - 2; index >= 0; index--) {
      final message = session.messages[index];
      if (message.role == ChatRole.user) {
        text = message.text;
        attachments = message.attachments;
        break;
      }
    }
    if (text == null || text.trim().isEmpty) {
      return;
    }
    session.messages.removeLast();
    await _sendTurn(
      text,
      appendUserMessage: false,
      attachments: attachments,
      modeId: _lastTurnModeId,
      actionId: _lastTurnActionId,
    );
  }

  /// Regenerates the newest answer, not only a failed one.
  ///
  /// Drops the last assistant bubble and re-sends the user turn that produced
  /// it, so the transcript keeps one user message and one fresh answer. Only
  /// the last answer is eligible: regenerating an older one would silently
  /// duplicate the turns below it.
  Future<void> retryLastAnswer() async {
    if (_isSending || _disposed) {
      return;
    }
    final session = activeSession;
    if (session.messages.length < 2) {
      return;
    }
    final last = session.messages.last;
    if (last.role != ChatRole.assistant || last.streaming) {
      return;
    }
    String? text;
    List<PrismAttachment> attachments = const <PrismAttachment>[];
    for (var index = session.messages.length - 2; index >= 0; index--) {
      final message = session.messages[index];
      if (message.role == ChatRole.user) {
        text = message.text;
        attachments = message.attachments;
        break;
      }
    }
    if (text == null || text.trim().isEmpty) {
      return;
    }
    session.messages.removeLast();
    await _sendTurn(
      text,
      appendUserMessage: false,
      attachments: attachments,
      modeId: _lastTurnModeId,
      actionId: _lastTurnActionId,
    );
  }

  Future<void> _sendTurn(
    String text, {
    required bool appendUserMessage,
    List<PrismAttachment> attachments = const <PrismAttachment>[],
    String? modeId,
    String? actionId,
  }) async {
    if (_isSending || _disposed) {
      return;
    }
    final session = activeSession;
    final requestedMode = (modeId ?? session.modeId).trim();
    var turnModeId = requestedMode.isEmpty ? 'universal' : requestedMode;
    // Last line of defence: never send a mode this core does not list.
    if (_modes.isNotEmpty && !_modes.any((mode) => mode.id == turnModeId)) {
      turnModeId = _modes.first.id;
    }
    final turnActionId = actionId == null || actionId.trim().isEmpty
        ? null
        : actionId.trim();
    // The label is one-shot: it goes out with this message and never stays on
    // screen (`App.swift:2830–2834`).
    _selectedActionByChat.remove(session.id);
    _lastTurnModeId = turnModeId;
    _lastTurnActionId = turnActionId;
    // A turn supersedes a pending history read: its late response must not
    // clear the live bubbles (the generation check below enforces this).
    session.historyGeneration++;
    session.historyLoading = false;
    session.historyError = null;
    if (appendUserMessage) {
      session.messages.add(
        ChatMessage(
          role: ChatRole.user,
          text: text,
          attachments: attachments,
          createdAt: _clock(),
        ),
      );
      if (session.title.isEmpty) {
        session.title = _titleFrom(text);
      }
    }
    final assistant = ChatMessage(
      role: ChatRole.assistant,
      streaming: true,
      createdAt: _clock(),
    );
    session.messages.add(assistant);
    _streamingAssistant = assistant;
    _pendingAnswer.clear();
    _pendingReasoning.clear();
    _isSending = true;
    _cancelling = false;
    _cancelRequested = false;
    _startLongTaskTimer();
    notifyListeners();

    try {
      final core = await _ensureCoreSession(session);
      final executionId = 'flutter-${DateTime.now().microsecondsSinceEpoch}';
      _activeExecutionId = executionId;
      _activeRuntimeId = core.runtimeId;
      _turnErrorDetail = null;
      // The full minimal `prism.execute` contract
      // (`tui_gateway/contracts/prism.py`). The mode and the action are the
      // client's picks from the core's own catalogs; approvals round-trip
      // through ChatController. Provider/model are already persisted in
      // `prism.route` by `prism.model.select`, so the core resolves this turn
      // from that route; they must not travel here (extra keys answer 4000).
      final request = PrismExecuteRequest(
        input: text,
        storedSessionId: core.storedId,
        runtimeSessionId: core.runtimeId,
        executionId: executionId,
        modeId: turnModeId,
        actionId: turnActionId,
        capabilities: capabilitiesForMode(turnModeId),
        reasoningLevel: _route.reasoningLevel,
        debug: debug,
        attachments: attachments,
      );
      debug.add(
        'prism.execute → mode=$turnModeId, action=${turnActionId ?? '—'}, '
        'stored=${core.storedId}, '
        'runtime=${core.runtimeId}, execution=$executionId, '
        'attachments=${attachments.length}',
      );
      // Pin the route the header and composer already show BEFORE the turn.
      // `config.yaml` may still carry an unrelated default (a local server on
      // another machine, a retired provider); without this write the core
      // resolves the turn from that config while the UI claims a keyed
      // provider, and every request dies as `provider_error` with the address
      // of a server that is not running.
      await _pinRouteForTurn();
      final result = await gateway.call('prism.execute', request.toParams());
      _applyResult(assistant, result);
    } on GatewayRpcException catch (error) {
      if (error.isMethodNotFound) {
        _applyError(assistant, tr('core.execute_missing'));
      } else {
        _applyError(
          assistant,
          tr(
            'core.error_prefix',
            args: {'code': error.code, 'message': error.message},
          ),
        );
      }
    } on GatewayException catch (error) {
      _applyError(assistant, error.message);
    } catch (error) {
      _applyError(assistant, tr('core.execute_failed', args: {'error': error}));
    } finally {
      if (_cancelRequested && !assistant.isError) {
        assistant.cancelled = true;
        if (assistant.text.trim().isEmpty) {
          assistant.text = tr('core.stopped');
        }
      }
      assistant.streaming = false;
      _streamingAssistant = null;
      _pendingAnswer.clear();
      _pendingReasoning.clear();
      _activeExecutionId = null;
      _activeRuntimeId = null;
      _isSending = false;
      _cancelling = false;
      _cancelRequested = false;
      _longTaskTimer?.cancel();
      _longTaskTimer = null;
      _longTaskNotice = false;
      if (!_disposed) {
        notifyListeners();
        // The core owns the durable row's title/preview/message_count; re-read
        // the list now so the sidebar reflects the turn that just finished.
        unawaited(refreshSessions());
      }
    }
  }

  /// The ids `prism.usage.snapshot` needs for the chat the window is on.
  ///
  /// A draft chat has no durable row yet, so it returns null instead of
  /// creating a session just to read counters. A stored-but-not-resumed chat is
  /// resumed (the same read path the transcript uses) so the card can show its
  /// real counters.
  Future<({String runtimeId, String storedId})?> usageSessionIds() async {
    final session = activeSession;
    final storedId = session.storedId;
    if (storedId == null || storedId.isEmpty) {
      return null;
    }
    final runtimeId = session.runtimeId;
    if (runtimeId != null && runtimeId.isNotEmpty) {
      return (runtimeId: runtimeId, storedId: storedId);
    }
    try {
      return await _ensureCoreSession(session);
    } on Object catch (error) {
      debug.warning('Не удалось открыть сеанс для счётчиков: $error');
      return null;
    }
  }

  Future<({String runtimeId, String storedId})> _ensureCoreSession(
    ChatSession session,
  ) async {
    final runtimeId = session.runtimeId;
    final storedId = session.storedId;
    if (runtimeId != null && storedId != null) {
      return (runtimeId: runtimeId, storedId: storedId);
    }
    // A stored chat that has not been resumed yet must CONTINUE its transcript,
    // not fork a new one under the same title. Resume binds a runtime to the
    // durable row; `session.create` is only for drafts.
    if (storedId != null && storedId.isNotEmpty) {
      final result = await gateway.call('session.resume', <String, dynamic>{
        'session_id': storedId,
        'defer_history': false,
        'omit_messages': true,
      });
      final runtime = result['session_id'];
      final stored = result['session_key'];
      if (runtime is! String ||
          runtime.trim().isEmpty ||
          stored is! String ||
          stored.trim().isEmpty) {
        throw GatewayProtocolException(tr('core.resume_missing_ids'));
      }
      session.runtimeId = runtime.trim();
      session.storedId = stored.trim();
      debug.add(
        'Сеанс продолжен: runtime=${session.runtimeId}, '
        'stored=${session.storedId}',
      );
      if (!_disposed) {
        notifyListeners();
      }
      return (runtimeId: session.runtimeId!, storedId: session.storedId!);
    }
    final result = await gateway.call('session.create', <String, dynamic>{
      'title': session.title,
    });
    final runtime = result['session_id'];
    final stored = result['stored_session_id'];
    if (runtime is! String ||
        runtime.isEmpty ||
        stored is! String ||
        stored.isEmpty) {
      throw GatewayProtocolException(tr('core.create_missing_ids'));
    }
    session.runtimeId = runtime;
    session.storedId = stored;
    session.startedAt = _clock();
    session.lastActive = _clock();
    final info = result['info'];
    if (info is Map<String, dynamic>) {
      final model = info['model'];
      if (model is String && model.trim().isNotEmpty) {
        session.model = model.trim();
        if (_route.model.isEmpty) {
          _route = _route.copyWith(
            model: model.trim(),
            modelLabel: model.trim(),
          );
        }
      }
    }
    debug.add('Создана сессия ядра: runtime=$runtime, stored=$stored');
    if (!_disposed) {
      notifyListeners();
    }
    return (runtimeId: runtime, storedId: stored);
  }

  void _applyResult(ChatMessage assistant, Map<String, dynamic> result) {
    final returnedRoute = result['route'];
    if (returnedRoute is Map) {
      // credential state (authenticated / key_hint) belongs to the saved route
      // and must survive a turn: the execute answer may not re-report it, so
      // never let it wipe the key the person already saved.
      _applyRoutePayload(
        Map<String, dynamic>.from(returnedRoute),
        fallback: _route,
      );
    }
    final finalAnswer = result['final_answer'];
    if (finalAnswer is String && finalAnswer.trim().isNotEmpty) {
      assistant.text = finalAnswer;
    } else if (assistant.text.trim().isEmpty && _pendingAnswer.isNotEmpty) {
      // The deltas were withheld, but the core returned no final answer. What
      // it did stream is still the honest text of the turn.
      assistant.text = _pendingAnswer.toString();
    }
    final reasoning = result['reasoning'];
    if (reasoning is String &&
        reasoning.trim().isNotEmpty &&
        assistant.reasoning.trim().isEmpty) {
      assistant.reasoning = reasoning;
      assistant.process.appendReasoningBlock(reasoning);
    } else if (assistant.reasoning.trim().isEmpty &&
        _pendingReasoning.isNotEmpty) {
      // Same fallback for the reasoning channel when live output is off.
      final withheld = _pendingReasoning.toString();
      assistant.reasoning = withheld;
      assistant.process.appendReasoningBlock(withheld);
    }

    final status = result['status'];
    final errors = result['errors'];
    final errorLines = <String>[
      if (errors is List)
        for (final item in errors)
          if (item is String && item.trim().isNotEmpty) item.trim(),
    ];
    if (errorLines.isNotEmpty) {
      assistant.isError = true;
      final detail = _turnErrorDetail ?? _explainExecuteError(errorLines);
      if (assistant.text.trim().isEmpty) {
        assistant.text = detail;
      } else if (!assistant.text.contains(detail)) {
        assistant.text = '${assistant.text}\n\n$detail';
      }
      debug.error(
        'prism.execute: ${errorLines.join(', ')}'
        '${_turnErrorDetail == null ? '' : ' — $_turnErrorDetail'}',
      );
    } else if (assistant.text.trim().isEmpty && _turnErrorDetail != null) {
      assistant.isError = true;
      assistant.text = _turnErrorDetail!;
    }
    if (status == 'cancelled' || _cancelRequested) {
      assistant.cancelled = true;
      if (assistant.text.trim().isEmpty) {
        assistant.text = tr('core.stopped');
      }
    } else if (status == 'pending_approval') {
      // The card in the feed carries the request. Only speak when no card
      // arrived, so the transcript never duplicates what the card already says.
      final hasCard = (_sessionForMessage(assistant) ?? activeSession).approvals
          .any((request) => request.isAwaiting);
      if (!hasCard && assistant.text.trim().isEmpty) {
        assistant.text = tr('core.awaiting_approval');
      }
      debug.add('prism.execute: ожидается подтверждение инструмента.');
    } else if (assistant.text.trim().isEmpty) {
      // A reasoning-only clean stop is a real turn: the reasoning block above
      // carries the content, so this is not an empty answer error.
      if (assistant.reasoning.trim().isEmpty) {
        assistant.isError = true;
        assistant.text = tr(
          'core.empty_answer',
          args: {'status': status ?? '—'},
        );
      }
    }
    if (status is String &&
        status != 'success' &&
        status != 'pending_approval' &&
        status != 'cancelled') {
      debug.warning('prism.execute завершился со статусом $status');
    }
  }

  /// Turns the core's error codes into a truthful sentence.
  ///
  /// 0.1.10.60: the core now reports the provider failure as
  /// `provider_error:<тип>:<текст>` (see `HermesModelGateway.complete`), so the
  /// person sees the real reason instead of a generic "the core could not
  /// start the model". A bare `provider_error` (an older core, or a failure
  /// outside the exception path) keeps the previous guidance.
  String _explainExecuteError(List<String> errors) {
    final attachment = errors.firstWhere(
      (line) => line.startsWith('attachment_error:'),
      orElse: () => '',
    );
    if (attachment.isNotEmpty) {
      final code = attachment.substring('attachment_error:'.length);
      return switch (code) {
        'attachment_too_large' => tr('core.attach_too_large'),
        'unsupported_attachment_format' => tr('core.attach_unsupported'),
        _ => tr('core.attach_unreadable'),
      };
    }
    final providerLine = errors.firstWhere(
      (line) => line == 'provider_error' || line.startsWith('provider_error:'),
      orElse: () => '',
    );
    if (providerLine.isNotEmpty) {
      final provider = _route.provider;
      final missingKey = _route.authenticatedReported && !_route.authenticated
          ? tr(
              'core.provider_missing_key',
              args: {'provider': provider.isEmpty ? '—' : provider},
            )
          : '';
      final detail = _providerErrorDetail(providerLine);
      if (detail.isNotEmpty) {
        return tr(
          'core.provider_error_detail',
          args: {'missing': missingKey, 'detail': detail},
        );
      }
      return tr('core.provider_error', args: {'missing': missingKey});
    }
    return tr('core.error_joined', args: {'errors': errors.join('; ')});
  }

  /// The readable part of `provider_error:<type>:<text>`.
  ///
  /// `*` is the core's stand-in for "no text": the marker itself is never
  /// shown, because it is not a reason the person can act on.
  static String _providerErrorDetail(String line) {
    if (!line.startsWith('provider_error:')) {
      return '';
    }
    final rest = line.substring('provider_error:'.length).trim();
    if (rest.isEmpty) {
      return '';
    }
    final colon = rest.indexOf(':');
    final kind = colon < 0 ? rest : rest.substring(0, colon).trim();
    final text = colon < 0 ? '' : rest.substring(colon + 1).trim();
    final safeText = text == '*' ? '' : text;
    if (kind.isEmpty || kind == '*') {
      return safeText;
    }
    return safeText.isEmpty ? kind : '$kind: $safeText';
  }

  void _applyError(ChatMessage assistant, String message) {
    assistant.isError = true;
    assistant.text = message;
    debug.error(message);
  }

  // ── approvals ─────────────────────────────────────────────────────────────

  /// One server→client `approval` request, or the same payload mirrored as a
  /// `prism.approval.request` notification. Both describe the same durable
  /// `request_id`; the first one creates the card, the second only fills in the
  /// legacy server-request id (used as a raw-response fallback).
  void _handleApprovalEvent(GatewayEvent event) {
    final request = PrismApprovalRequest.fromPayload(
      event.payload,
      serverRequestId: event.serverRequestId,
      receivedAt: _clock(),
    );
    if (request == null) {
      _protocolError(
        '${event.type}: ожидался request_id и choices, получено: '
        '${event.payload}',
      );
      return;
    }
    final session = _sessionForRuntime(request.sessionId) ?? activeSession;
    final index = session.approvals.indexWhere(
      (candidate) => candidate.requestId == request.requestId,
    );
    if (index >= 0) {
      final existing = session.approvals[index];
      if (existing.isSettled) {
        return;
      }
      if (existing.serverRequestId == null && request.serverRequestId != null) {
        session.approvals[index] = existing.copyWith(
          serverRequestId: request.serverRequestId,
        );
        session.approvalRevision++;
        notifyListeners();
      }
      return;
    }
    session.approvals.add(request);
    session.approvalRevision++;
    _scheduleApprovalTimeout(session.id, request);
    debug.add(
      'Запрос подтверждения ${request.requestId} '
      '(${request.toolName ?? 'действие'}, ${request.timeout.inSeconds} с)',
    );
    notifyListeners();
  }

  ChatSession? _sessionForRuntime(String runtimeId) {
    if (runtimeId.isEmpty) {
      return null;
    }
    for (final session in _sessions) {
      if (session.runtimeId == runtimeId) {
        return session;
      }
    }
    return null;
  }

  ChatSession? _sessionContaining(String requestId) {
    for (final session in _sessions) {
      if (session.approvals.any((request) => request.requestId == requestId)) {
        return session;
      }
    }
    return null;
  }

  ChatSession? _sessionForMessage(ChatMessage message) {
    for (final session in _sessions) {
      if (session.messages.contains(message)) {
        return session;
      }
    }
    return null;
  }

  void _scheduleApprovalTimeout(
    String localSessionId,
    PrismApprovalRequest request,
  ) {
    _approvalTimers.remove(request.requestId)?.cancel();
    final remaining = request.expiresAt.difference(_clock());
    _approvalTimers[request.requestId] = Timer(
      remaining.isNegative ? Duration.zero : remaining,
      () => _expireApproval(localSessionId, request.requestId),
    );
  }

  /// The client's own deadline. The card must say «Истекло» at the moment the
  /// user can no longer answer, even when the core's queue still has a few
  /// seconds left; the deny is a best-effort early unblock and is always safe.
  void _expireApproval(String localSessionId, String requestId) {
    _approvalTimers.remove(requestId)?.cancel();
    final session = _sessionById(localSessionId);
    if (session == null) {
      return;
    }
    final index = session.approvals.indexWhere(
      (request) => request.requestId == requestId,
    );
    if (index < 0) {
      return;
    }
    final request = session.approvals[index];
    if (!request.isAwaiting) {
      return;
    }
    session.approvals[index] = request.copyWith(
      status: PrismApprovalStatus.expired,
      clearError: true,
    );
    session.approvalRevision++;
    debug.warning(
      'Подтверждение $requestId истекло: решение не отправлено пользователем.',
    );
    notifyListeners();
    unawaited(_denyAfterExpiry(session, request));
  }

  /// Fail-closed best effort: the core denies on its own timeout anyway, but
  /// sending `deny` now releases the agent thread earlier. Errors are ignored
  /// because the card already reports the honest local state.
  Future<void> _denyAfterExpiry(
    ChatSession session,
    PrismApprovalRequest request,
  ) async {
    try {
      await gateway.call('approval.respond', <String, dynamic>{
        'session_id': request.sessionId.isNotEmpty
            ? request.sessionId
            : (session.runtimeId ?? ''),
        'request_id': request.requestId,
        'choice': PrismApprovalChoice.deny.wireValue,
      });
    } on GatewayException {
      // The expired card is the truth; a transport failure adds nothing.
    }
  }

  /// Answers one request. The card moves to `sending`, then to the state the
  /// core actually applied. No chat message is appended in any path.
  Future<bool> respondToApproval(
    String requestId,
    PrismApprovalChoice choice,
  ) async {
    if (_disposed) {
      return false;
    }
    final session = _sessionContaining(requestId);
    if (session == null) {
      return false;
    }
    final index = session.approvals.indexWhere(
      (request) => request.requestId == requestId,
    );
    if (index < 0) {
      return false;
    }
    final request = session.approvals[index];
    if (!request.isAwaiting ||
        request.status == PrismApprovalStatus.sending ||
        !request.choices.contains(choice)) {
      return false;
    }
    if (!_clock().isBefore(request.expiresAt)) {
      _expireApproval(session.id, requestId);
      return false;
    }
    return _sendApprovalDecision(session.id, request, choice);
  }

  Future<bool> _sendApprovalDecision(
    String localSessionId,
    PrismApprovalRequest request,
    PrismApprovalChoice choice,
  ) async {
    final session = _sessionById(localSessionId);
    if (session == null) {
      return false;
    }
    final index = session.approvals.indexWhere(
      (candidate) => candidate.requestId == request.requestId,
    );
    if (index < 0) {
      return false;
    }
    session.approvals[index] = request.copyWith(
      status: PrismApprovalStatus.sending,
      clearError: true,
    );
    session.approvalRevision++;
    notifyListeners();
    try {
      final result = await gateway.call('approval.respond', <String, dynamic>{
        'session_id': request.sessionId.isNotEmpty
            ? request.sessionId
            : (session.runtimeId ?? ''),
        'request_id': request.requestId,
        'choice': choice.wireValue,
      });
      final resolved = result['resolved'];
      if (resolved is num && resolved > 0) {
        _settleApproval(
          localSessionId,
          request.requestId,
          choice.isDeny
              ? PrismApprovalStatus.denied
              : PrismApprovalStatus.approved,
          decision: choice,
        );
        return true;
      }
      final expired = !_clock().isBefore(request.expiresAt);
      _settleApproval(
        localSessionId,
        request.requestId,
        expired ? PrismApprovalStatus.expired : PrismApprovalStatus.withdrawn,
        decision: choice,
      );
      return false;
    } on GatewayRpcException catch (error) {
      // Older cores may not expose `approval.respond`; the legacy request id
      // still accepts the same decision as a response frame.
      if (error.isMethodNotFound && request.serverRequestId != null) {
        final sent = gateway.respond(
          request.serverRequestId!,
          <String, dynamic>{'choice': choice.wireValue},
        );
        if (sent) {
          _settleApproval(
            localSessionId,
            request.requestId,
            choice.isDeny
                ? PrismApprovalStatus.denied
                : PrismApprovalStatus.approved,
            decision: choice,
          );
          return true;
        }
      }
      _restoreAfterApprovalFailure(
        localSessionId,
        request.requestId,
        error.message,
      );
      return false;
    } on GatewayException catch (error) {
      _restoreAfterApprovalFailure(
        localSessionId,
        request.requestId,
        error.message,
      );
      return false;
    }
  }

  void _settleApproval(
    String localSessionId,
    String requestId,
    PrismApprovalStatus status, {
    PrismApprovalChoice? decision,
  }) {
    final session = _sessionById(localSessionId);
    if (session == null) {
      return;
    }
    final index = session.approvals.indexWhere(
      (request) => request.requestId == requestId,
    );
    if (index < 0) {
      return;
    }
    _approvalTimers.remove(requestId)?.cancel();
    session.approvals[index] = session.approvals[index].copyWith(
      status: status,
      decision: decision,
      clearError: true,
    );
    session.approvalRevision++;
    notifyListeners();
  }

  void _restoreAfterApprovalFailure(
    String localSessionId,
    String requestId,
    String message,
  ) {
    final session = _sessionById(localSessionId);
    if (session == null) {
      return;
    }
    final index = session.approvals.indexWhere(
      (request) => request.requestId == requestId,
    );
    if (index < 0) {
      return;
    }
    final request = session.approvals[index];
    if (!request.isAwaiting || !_clock().isBefore(request.expiresAt)) {
      _expireApproval(localSessionId, requestId);
      return;
    }
    session.approvals[index] = request.copyWith(
      status: PrismApprovalStatus.pending,
      error: message,
    );
    session.approvalRevision++;
    notifyListeners();
  }

  /// Handles the gateway's `request.cancel`: the queue entry ended without
  /// this client's answer (timeout, interrupt, session close, another window).
  void _handleRequestCancel(GatewayEvent event) {
    final id = event.payload['id'];
    final method = event.payload['method'];
    final reason = event.payload['reason'];
    if (id is! String ||
        (method != 'approval' && method != 'prism.approval.request')) {
      return;
    }
    for (final session in _sessions) {
      final index = session.approvals.indexWhere(
        (request) => request.serverRequestId == id || request.requestId == id,
      );
      if (index < 0) {
        continue;
      }
      final request = session.approvals[index];
      if (!request.isAwaiting) {
        return;
      }
      _approvalTimers.remove(request.requestId)?.cancel();
      session.approvals[index] = request.copyWith(
        status: reason == 'timeout'
            ? PrismApprovalStatus.expired
            : PrismApprovalStatus.withdrawn,
        clearError: true,
      );
      session.approvalRevision++;
      notifyListeners();
      return;
    }
  }

  /// Removes a settled card from the feed. A live request cannot be hidden:
  /// the core is still waiting for an answer.
  bool dismissApproval(String requestId) {
    final session = _sessionContaining(requestId);
    if (session == null) {
      return false;
    }
    final index = session.approvals.indexWhere(
      (request) => request.requestId == requestId,
    );
    if (index < 0 || session.approvals[index].isAwaiting) {
      return false;
    }
    session.approvals.removeAt(index);
    session.approvalRevision++;
    notifyListeners();
    return true;
  }

  /// A dead socket cannot deliver a decision: every live card must stop
  /// pretending it can be answered. The cards stay in the transcript with an
  /// honest note instead of hanging until their timer.
  void _withdrawPendingApprovals(String reason) {
    var changed = false;
    for (final session in _sessions) {
      for (var index = 0; index < session.approvals.length; index++) {
        final request = session.approvals[index];
        if (!request.isAwaiting) {
          continue;
        }
        _approvalTimers.remove(request.requestId)?.cancel();
        session.approvals[index] = request.copyWith(
          status: PrismApprovalStatus.withdrawn,
          error: reason,
        );
        session.approvalRevision++;
        changed = true;
      }
    }
    if (changed) {
      notifyListeners();
    }
  }

  void _handleGatewayState(GatewayState state) {
    if (_disposed) {
      return;
    }
    if (state == GatewayState.disconnected &&
        _coreStatus != CoreStatus.disconnected) {
      _coreStatus = CoreStatus.disconnected;
      _connectionError = gateway.lastError ?? tr('core.connection_lost');
      _kernelSummary = null;
      _isSending = false;
      _cancelling = false;
      _cancelRequested = false;
      _streamingAssistant?.streaming = false;
      _streamingAssistant = null;
      _pendingAnswer.clear();
      _pendingReasoning.clear();
      _turnErrorDetail = null;
      _withdrawPendingApprovals(tr('core.connection_lost_decision'));
      // Runtime IDs belong to the dead process; a later retry must resume the
      // stored id instead of addressing the old runtime. Stored IDs survive.
      for (final session in _sessions) {
        session.runtimeId = null;
        session.historyLoading = false;
      }
      debug.error(_connectionError!);
      notifyListeners();
    } else if (state == GatewayState.connected &&
        _coreStatus == CoreStatus.disconnected) {
      // Automatic reconnection succeeded: re-run the handshake to restore
      // the route, modes, and session list without a full explicit connect().
      debug.add('Переподключение установлено, восстанавливаем состояние...');
      unawaited(_restoreAfterReconnect());
    }
  }

  /// Restores chat state after an automatic reconnect: handshake, route,
  /// modes, and session list. Does not clear stored session IDs.
  Future<void> _restoreAfterReconnect() async {
    if (_disposed) {
      return;
    }
    try {
      final capabilities = await gateway.call('gateway.capabilities');
      final exclusive = capabilities['per_session_exclusive_submit'];
      _kernelSummary = tr('core.kernel_ready');
      debug.add(
        'gateway.capabilities: per_session_exclusive_submit=$exclusive',
      );
      await _readConfiguredModel();
      await _readClientSettings();
      await _readApprovalSettings();
      await _applySavedAutoApproveSettings();
      await loadModes();
      if (_clientSettings.refreshCatalogOnLaunch) {
        await refreshModelCatalog();
      }
      _coreStatus = CoreStatus.connected;
      debug.add('Переподключение завершено.');
      if (_refreshSessionsOnLaunch) {
        await refreshSessions();
      }
    } on GatewayException catch (error) {
      _connectionError = error.message;
      _coreStatus = CoreStatus.disconnected;
      debug.error(
        'Не удалось восстановить состояние после переподключения: ${error.message}',
      );
    } catch (error) {
      _connectionError = tr('core.connect_failed', args: {'error': error});
      _coreStatus = CoreStatus.disconnected;
      debug.error(_connectionError!);
    }
    if (!_disposed) {
      notifyListeners();
    }
  }

  void _handleGatewayEvent(GatewayEvent event) {
    if (_disposed) {
      return;
    }
    if (event.type == 'approval' || event.type == 'prism.approval.request') {
      _handleApprovalEvent(event);
      return;
    }
    if (event.type == 'request.cancel') {
      _handleRequestCancel(event);
      return;
    }
    if (event.type == 'gateway.ready') {
      debug.add('Ядро сообщило gateway.ready.');
      return;
    }
    if (event.type == 'error') {
      _handleCoreError(event);
      return;
    }
    if (event.type == 'protocol.invalid_event') {
      _protocolError(
        'Некорректное уведомление event без строкового type: '
        '${event.params}',
      );
      return;
    }
    if (event.type != 'prism.delta' &&
        !event.type.startsWith('prism.execution.')) {
      debug.add('Уведомление ${event.type} (не обрабатывается в каркасе).');
      return;
    }

    final payload = event.payload;
    final executionId = payload['execution_id'];
    final runtimeId = payload['runtime_session_id'];
    final shortDelta = event.type == 'prism.delta';
    if (executionId is! String ||
        (!shortDelta && runtimeId is! String) ||
        (shortDelta && runtimeId != null && runtimeId is! String)) {
      _protocolError(
        '${event.type}: ожидались строковые execution_id и '
        'runtime_session_id, получено: $payload',
      );
      return;
    }
    if (executionId != _activeExecutionId ||
        (!shortDelta && runtimeId != _activeRuntimeId)) {
      debug.add(
        '${event.type} для другой сессии (execution=$executionId), пропущено.',
      );
      return;
    }
    final assistant = _streamingAssistant;
    if (assistant == null) {
      _protocolError('${event.type} пришёл без активного сообщения.');
      return;
    }

    switch (event.type) {
      case 'prism.delta':
      case 'prism.execution.delta':
        final text = payload['text'];
        if (text is! String) {
          _protocolError('${event.type} без строкового text: $payload');
          return;
        }
        if (text.isNotEmpty && !_clientSettings.showLiveResponse) {
          _pendingAnswer.write(text);
          return;
        }
        if (!_clientSettings.showLiveResponse) {
          // A `done` marker is not the end of the turn: the bubble keeps its
          // streaming shape until `prism.execute` returns.
          return;
        }
        if (text.isNotEmpty) {
          assistant.text += text;
        }
        if (payload['done'] == true) {
          assistant.streaming = false;
        }
        notifyListeners();
      case 'prism.execution.reasoning':
        final text = payload['text'];
        if (text is! String) {
          _protocolError(
            'prism.execution.reasoning без строкового text: $payload',
          );
          return;
        }
        // Reasoning is part of the streamed answer; it is withheld with the
        // text and appended to the process block on completion.
        if (!_clientSettings.showLiveResponse) {
          _pendingReasoning.write(text);
          return;
        }
        assistant.reasoning += text;
        assistant.process.appendReasoning(text);
        notifyListeners();
      case 'prism.execution.tool':
        final name = payload['name'];
        if (name is! String || name.trim().isEmpty) {
          _protocolError('prism.execution.tool без строкового name: $payload');
          return;
        }
        final activity = ToolActivity.fromPayload(
          payload,
          receivedAt: _clock(),
        );
        assistant.applyToolActivity(activity);
        // Keep the old note list as a human-readable fallback; the transcript
        // now renders the structured card and ignores this list.
        assistant.toolNotes.add(
          '${activity.status == ToolActivityStatus.running
              ? '▶'
              : activity.hasError
              ? '✕'
              : '✓'} ${activity.name}'
          '${activity.visibleResult != null ? ': ${_short(activity.visibleResult!)}' : ''}',
        );
        notifyListeners();
      default:
        debug.add('Неизвестное событие ${event.type}, пропущено.');
    }
  }

  /// The gateway's own `error` event carries the human-readable reason a turn
  /// could not start (missing provider key, model unavailable, …). It is shown
  /// verbatim; nothing here is synthesised.
  void _handleCoreError(GatewayEvent event) {
    final raw = event.payload['message'];
    final message = raw is String && raw.trim().isNotEmpty
        ? raw.trim()
        : tr('core.error_without_description', args: {'params': event.params});
    final runtimeId = _activeRuntimeId;
    if (runtimeId != null &&
        event.sessionId.isNotEmpty &&
        event.sessionId != runtimeId) {
      debug.add(
        'Ошибка другой сессии (${event.sessionId}), пропущена: $message',
      );
      return;
    }
    debug.error(message);
    final assistant = _streamingAssistant;
    if (assistant == null) {
      // Outside a turn this is diagnostics only: storing it would attach a
      // stale error to the next message.
      return;
    }
    _turnErrorDetail = message;
    if (assistant.text.trim().isEmpty) {
      assistant.isError = true;
      assistant.text = message;
      notifyListeners();
    }
  }

  void _protocolError(String message) {
    debug.error('Ошибка формата уведомления: $message');
  }

  String _nextSessionId() => 'local-${_sessionCounter++}';

  static String _titleFrom(String text) {
    final singleLine = text.replaceAll('\n', ' ').trim();
    if (singleLine.length <= 42) {
      return singleLine;
    }
    return '${singleLine.substring(0, 41)}…';
  }

  static String _short(String value, {int limit = 160}) {
    final singleLine = value.replaceAll('\n', ' ').trim();
    if (singleLine.length <= limit) {
      return singleLine;
    }
    return '${singleLine.substring(0, limit)}…';
  }

  @override
  void dispose() {
    _disposed = true;
    hotKey.dispose();
    for (final timer in _approvalTimers.values) {
      timer.cancel();
    }
    _approvalTimers.clear();
    _longTaskTimer?.cancel();
    _longTaskTimer = null;
    unawaited(_logSubscription?.cancel());
    unawaited(_stateSubscription?.cancel());
    unawaited(_eventSubscription?.cancel());
    unawaited(gateway.close());
    super.dispose();
  }
}
