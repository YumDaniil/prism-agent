import 'dart:async';
import 'dart:io';

import 'package:material_ui/material_ui.dart';

import '../core/chat_controller.dart';
import '../core/chat_export.dart';
import '../core/approval.dart';
import '../core/app_info.dart';
import '../core/session_search.dart';
import '../core/system_actions.dart';
import '../i18n/prism_i18n.dart';
import 'app_menu.dart';
import 'prism_interface_scale.dart';
import 'prism_shortcuts.dart';
import 'swiftui/prism_metrics.dart';
import 'theme.dart';
import 'widgets/approval_card.dart';
import 'widgets/auto_approve_banner.dart';
import 'widgets/chat_header.dart';
import 'widgets/chat_sidebar.dart';
import 'widgets/chat_tabs.dart';
import 'widgets/command_center.dart';
import 'widgets/composer.dart';
import 'widgets/debug_panel.dart';
import 'widgets/message_bubble.dart';
import 'widgets/model_manager.dart';
import 'widgets/prism_skeleton.dart';
import 'widgets/settings_window.dart';
import 'widgets/training_window.dart';

/// Main window: fixed sidebar, workspace header, transcript and composer.
class ChatScreen extends StatefulWidget {
  const ChatScreen({
    super.key,
    required this.controller,
    this.showAppMenu = false,
    this.exportSession,
    this.systemActions,
  });

  static const String emptyTitle = 'PRISM AGENT';

  final ChatController controller;

  /// Installs the real `PlatformMenuBar`. Off by default so widget tests that
  /// are not about the menu never touch the `flutter/menu` channel; the app
  /// turns it on in `app.dart`.
  final bool showAppMenu;

  /// Test seam for the real file export. Production writes through [ChatExport].
  final ChatExportRunner? exportSession;

  /// Native AppKit calls behind the Window/Help menus. Tests inject a fake or
  /// mock the channel; production uses [PrismSystemActions].
  final PrismSystemActions? systemActions;

  @override
  State<ChatScreen> createState() => _ChatScreenState();
}

/// One of the overlays the reference opens above the workspace.
enum _WorkspaceOverlay { none, commandCenter, modelManager, settings, training }

class _ChatScreenState extends State<ChatScreen> {
  /// A user who stayed within this distance of the bottom still follows new
  /// deltas; beyond it the transcript is theirs and must not jump.
  static const double autoScrollThreshold = 48;

  final ScrollController _scrollController = ScrollController();
  final TextEditingController _composerController = TextEditingController();
  final FocusNode _composerFocus = FocusNode();
  final FocusNode _searchFocus = FocusNode();
  final FocusNode _commandSearchFocus = FocusNode();
  final PrismSystemActions _defaultSystemActions = PrismSystemActions();

  late bool _sidebarVisible;
  _WorkspaceOverlay _overlay = _WorkspaceOverlay.none;
  PrismSettingsSection _settingsSection = PrismSettingsSection.general;
  bool _launchOverlayApplied = false;
  bool _stickToBottom = true;
  String _lastSignature = '';
  String _lastOrderSignature = '';
  int _lastMessageCount = 0;
  String? _lastSessionId;
  int _lastFocusToken = 0;
  int _lastHotKeyActivation = 0;

  /// The chat whose text currently sits in [_composerController]. Switching
  /// chats saves the old text and restores the new chat's own draft, matching
  /// the reference's `sendTextsByChat` (`App.swift:514`).
  String? _composerSessionId;

  /// The control that had focus when an overlay opened. Closing the overlay
  /// returns the keyboard there instead of dropping focus to the root.
  FocusNode? _overlayReturnFocus;

  /// Anchors the bubble a search hit addressed so [Scrollable.ensureVisible]
  /// can bring it into view after an estimated jump.
  final GlobalKey _focusedMessageKey = GlobalKey(
    debugLabel: 'focused-search-message',
  );

  @override
  void initState() {
    super.initState();
    _sidebarVisible = widget.controller.showSidebarOnLaunch;
    widget.controller.addListener(_onControllerChanged);
    widget.controller.hotKey.addListener(_onHotKeyChanged);
    _lastHotKeyActivation = widget.controller.hotKey.activationCount;
    PrismI18n.instance.addListener(_onLanguageChanged);
    _scrollController.addListener(_handleScroll);
    _lastSignature = _signature(widget.controller.activeSession);
    _lastOrderSignature = _orderSignature(widget.controller.activeSession);
    _lastMessageCount = widget.controller.activeSession.messages.length;
    _lastSessionId = widget.controller.activeSession.id;
    _composerSessionId = _lastSessionId;
    _composerController.text = widget.controller.composerTextFor(
      _lastSessionId!,
    );
    _composerController.addListener(_onComposerTextChanged);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      _maybeApplyLaunchOverlay();
    });
  }

  @override
  void didUpdateWidget(covariant ChatScreen oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.controller != widget.controller) {
      oldWidget.controller.removeListener(_onControllerChanged);
      oldWidget.controller.hotKey.removeListener(_onHotKeyChanged);
      widget.controller.addListener(_onControllerChanged);
      widget.controller.hotKey.addListener(_onHotKeyChanged);
      _lastHotKeyActivation = widget.controller.hotKey.activationCount;
      _sidebarVisible = widget.controller.showSidebarOnLaunch;
      _lastSignature = _signature(widget.controller.activeSession);
      _lastOrderSignature = _orderSignature(widget.controller.activeSession);
      _lastMessageCount = widget.controller.activeSession.messages.length;
      _lastSessionId = widget.controller.activeSession.id;
      _composerSessionId = _lastSessionId;
      final text = widget.controller.composerTextFor(_lastSessionId!);
      _composerController.value = TextEditingValue(
        text: text,
        selection: TextSelection.collapsed(offset: text.length),
      );
    }
  }

  @override
  void dispose() {
    widget.controller.removeListener(_onControllerChanged);
    widget.controller.hotKey.removeListener(_onHotKeyChanged);
    PrismI18n.instance.removeListener(_onLanguageChanged);
    _scrollController.removeListener(_handleScroll);
    _scrollController.dispose();
    _composerController.removeListener(_onComposerTextChanged);
    _composerController.dispose();
    _composerFocus.dispose();
    _searchFocus.dispose();
    _commandSearchFocus.dispose();
    super.dispose();
  }

  String _signature(ChatSession session) {
    final last = session.messages.isEmpty ? null : session.messages.last;
    return '${session.id}|${session.messages.length}|'
        '${last?.text.length ?? 0}|${last?.reasoning.length ?? 0}|'
        '${last?.process.revision ?? 0}|${session.approvalRevision}|'
        '${widget.controller.isSending ? 1 : 0}';
  }

  /// Repaints when the timeline's order can change — not on every delta.
  /// Cards are already covered by [ChatSession.approvalRevision]; this catches
  /// the other case, a stored turn whose timestamp predates what is on screen.
  String _orderSignature(ChatSession session) {
    final last = session.messages.isEmpty ? null : session.messages.last;
    return '${session.id}|${session.messages.length}|'
        '${last?.createdAt.millisecondsSinceEpoch ?? 0}';
  }

  /// Keeps the controller's per-chat memory in sync with what is on screen.
  /// No `notifyListeners` runs here: typing must not rebuild the transcript.
  void _onComposerTextChanged() {
    final id = _composerSessionId;
    if (id == null) {
      return;
    }
    widget.controller.updateComposerText(id, _composerController.text);
  }

  /// Puts the chat's own unsent text back into the single composer.
  void _restoreComposerText(ChatSession session) {
    final text = widget.controller.composerTextFor(session.id);
    if (_composerController.text == text) {
      return;
    }
    _composerController.value = TextEditingValue(
      text: text,
      selection: TextSelection.collapsed(offset: text.length),
    );
  }

  void _handleScroll() {
    if (!_scrollController.hasClients) {
      return;
    }
    final position = _scrollController.position;
    _stickToBottom =
        position.maxScrollExtent - position.pixels <= autoScrollThreshold;
  }

  void _onLanguageChanged() {
    if (mounted) {
      setState(() {});
    }
  }

  /// The runner fires the registered chord, brings the window forward and
  /// calls back; the composer then takes the caret, matching the reference.
  void _onHotKeyChanged() {
    final count = widget.controller.hotKey.activationCount;
    if (count == _lastHotKeyActivation) {
      return;
    }
    _lastHotKeyActivation = count;
    if (!mounted) {
      return;
    }
    _focusComposer();
  }

  void _onControllerChanged() {
    final session = widget.controller.activeSession;
    if (session.id != _lastSessionId) {
      _lastSessionId = session.id;
      _stickToBottom = true;
      _lastFocusToken = 0;
    }
    if (session.id != _composerSessionId) {
      // Point at the new chat before writing its text: the controller listener
      // must not file the restored text under the chat we just left.
      _composerSessionId = session.id;
      _restoreComposerText(session);
    }
    final focus = widget.controller.messageFocus;
    if (focus == null) {
      _lastFocusToken = 0;
    } else if (focus.token != _lastFocusToken) {
      _lastFocusToken = focus.token;
      _revealFocusedMessage();
    }
    _maybeApplyLaunchOverlay();
    final signature = _signature(session);
    final orderSignature = _orderSignature(session);
    if (signature == _lastSignature && orderSignature == _lastOrderSignature) {
      return;
    }
    final orderChanged = orderSignature != _lastOrderSignature;
    _lastSignature = signature;
    _lastOrderSignature = orderSignature;
    // An out-of-order turn does not warrant a jump to the bottom; only live
    // growth (or the first paint) does.
    if (orderChanged && _lastMessageCount == session.messages.length) {
      if (mounted) {
        setState(() {});
      }
      return;
    }
    _lastMessageCount = session.messages.length;
    if (_stickToBottom && widget.controller.clientSettings.autoScrollToLatest) {
      _scrollToBottom();
    }
  }

  /// One-shot launch preference: the first frame that has both a connected
  /// core and its settings may open the command center.
  void _maybeApplyLaunchOverlay() {
    if (_launchOverlayApplied ||
        !mounted ||
        !widget.controller.isConnected ||
        !widget.controller.clientSettingsLoaded) {
      return;
    }
    _launchOverlayApplied = true;
    if (widget.controller.clientSettings.launchOpenCommandCenter &&
        _overlay == _WorkspaceOverlay.none) {
      _setOverlay(_WorkspaceOverlay.commandCenter);
    } else if (!widget.controller.clientSettings.launchOpenCommandCenter) {
      // The command centre is not there to navigate. An overlay the screen
      // already shows (⌘, opened settings before the core answered) must
      // become reachable: the startup flag used to drop it out of the tree.
      _setOverlay(_overlay);
    }
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || !_scrollController.hasClients) {
        return;
      }
      _scrollController.jumpTo(_scrollController.position.maxScrollExtent);
    });
  }

  /// One transcript row: either a bubble or an approval card. Both carry their
  /// own arrival instant, so the list can be interleaved by time.
  static _TranscriptRow _messageRow(ChatMessage message) =>
      _TranscriptRow._(message: message);
  static _TranscriptRow _approvalRow(PrismApprovalRequest request) =>
      _TranscriptRow._(approval: request);

  /// Messages and approval cards in one list ordered by time: a card sits
  /// exactly where it arrived, and turns that come after it are drawn below.
  /// Ties keep the list order — a stable sort keeps a turn's bubbles in
  /// sequence and a card after the turn it belongs to.
  static List<_TranscriptRow> _transcriptTimeline(ChatSession session) {
    final rows = <_TranscriptRow>[
      for (final message in session.messages) _messageRow(message),
      for (final request in session.approvals) _approvalRow(request),
    ];
    // Stable to time: bubble/card order inside one instant is the list order
    // (a turn's first bubble comes with the turn, a card answers it).
    final sorted = List<_TranscriptRow>.of(rows)..sort(_byArrival);
    return sorted;
  }

  static int _byArrival(_TranscriptRow a, _TranscriptRow b) =>
      a.at.compareTo(b.at);

  /// The bubble a search hit points at, or null. Shared by the reveal jump and
  /// the highlight so both agree on the row.
  ChatMessage? _focusMessage(ChatSession session) {
    final index = _focusIndex(session);
    if (index == null || index < 0 || index >= session.messages.length) {
      return null;
    }
    return session.messages[index];
  }

  /// Index of the bubble a search hit addresses, or null when this transcript
  /// does not contain it. `row_id` is the durable address; the snippet prefix
  /// is a fallback for a history read that predates row ids.
  int? _focusIndex(ChatSession session) {
    final focus = widget.controller.messageFocus;
    if (focus == null || focus.sessionId != session.id) {
      return null;
    }
    final rowId = focus.rowId;
    // A title hit (`prism.search.sessions`) addresses the chat, not a row;
    // its sentinel id must not be mistaken for a real `messages.id`.
    if (rowId != null && rowId > MessageSearchHit.titleHitMessageId) {
      final byId = session.messages.indexWhere(
        (message) => message.rowId == rowId,
      );
      if (byId >= 0) {
        return byId;
      }
    }
    final needle = focus.fragment.trim().toLowerCase();
    if (needle.length < 8) {
      return null;
    }
    final byText = session.messages.indexWhere(
      (message) => message.text.toLowerCase().contains(needle),
    );
    return byText >= 0 ? byText : null;
  }

  /// Jumps near the target (ListView.builder has no fixed row height), then
  /// lets [Scrollable.ensureVisible] align the built bubble exactly.
  void _revealFocusedMessage() {
    final focus = widget.controller.messageFocus;
    if (focus == null) {
      return;
    }
    final session = widget.controller.activeSession;
    if (session.id != focus.sessionId) {
      return;
    }
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      if (!mounted || !_scrollController.hasClients) {
        return;
      }
      final focusMessage = _focusMessage(session);
      if (focusMessage == null) {
        return;
      }
      final timeline = _transcriptTimeline(session);
      final index = timeline.indexWhere(
        (row) => identical(row.message, focusMessage),
      );
      final position = _scrollController.position;
      final rowCount = timeline.length;
      if (position.hasContentDimensions &&
          position.maxScrollExtent > 0 &&
          rowCount > 1) {
        final estimate = position.maxScrollExtent * (index / (rowCount - 1));
        _scrollController.jumpTo(estimate.clamp(0.0, position.maxScrollExtent));
        await WidgetsBinding.instance.endOfFrame;
        if (!mounted) {
          return;
        }
      }
      final target = _focusedMessageKey.currentContext;
      if (target == null || !target.mounted) {
        return;
      }
      await Scrollable.ensureVisible(
        target,
        alignment: 0.32,
        duration: const Duration(milliseconds: 220),
        curve: Curves.easeOut,
      );
    });
  }

  void _focusSearch() {
    // The search field lives in the chat sidebar, so an overlay covering it
    // would make ⌘F look dead. Close the overlay first, like ⌘L does.
    if (_overlay != _WorkspaceOverlay.none) {
      _setOverlay(_WorkspaceOverlay.none);
    }
    if (widget.controller.compactWindow) {
      unawaited(widget.controller.setCompactWindow(false));
    }
    if (!_sidebarVisible) {
      setState(() => _sidebarVisible = true);
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) {
        _searchFocus.requestFocus();
      }
    });
  }

  PrismSystemActions get _systemActions =>
      widget.systemActions ?? _defaultSystemActions;

  void _toggleSidebar() {
    // A sidebar request in compact mode is a request to see the panel, not an
    // appearance edit: opening it must not silently turn compact mode off on
    // the next launch. Only the ⌘Ж command owns that switch, and the panel is
    // already floating above the compact workspace when the preference asked
    // for it, so there is nothing to add here.
    if (widget.controller.compactWindow) {
      return;
    }
    setState(() => _sidebarVisible = !_sidebarVisible);
  }

  /// Closes the floating chat panel. The workspace underneath never changed
  /// width, so this only drops the overlay and returns the caret where the
  /// person was typing.
  void _dismissSidebar() {
    if (!_sidebarVisible) {
      return;
    }
    setState(() => _sidebarVisible = false);
    _composerFocus.requestFocus();
  }

  /// ⌘Ж on a Russian layout (the physical `;` key): the reference's compact
  /// window. Leaving compact restores the sidebar that was visible before.
  void _toggleCompactWindow() {
    final compact = !widget.controller.compactWindow;
    unawaited(widget.controller.setCompactWindow(compact));
    if (!compact) {
      setState(() => _sidebarVisible = true);
    }
  }

  /// View → «Фокус в поле ввода»: closes an overlay that would cover the
  /// composer, then puts the caret back where the user types.
  void _focusComposer() {
    if (_overlay != _WorkspaceOverlay.none) {
      _setOverlay(_WorkspaceOverlay.none);
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) {
          _composerFocus.requestFocus();
        }
      });
      return;
    }
    _composerFocus.requestFocus();
  }

  void _zoomInterfaceIn() {
    unawaited(widget.controller.zoomInterfaceIn());
  }

  void _zoomInterfaceOut() {
    unawaited(widget.controller.zoomInterfaceOut());
  }

  void _resetInterfaceScale() {
    unawaited(widget.controller.resetInterfaceScale());
  }

  void _closeWindow() {
    unawaited(_systemActions.closeWindow());
  }

  void _openFeedbackEmail() {
    unawaited(_systemActions.openFeedbackEmail(PrismAppInfo.supportEmail));
  }

  void _beginEdit(String text) {
    _composerController.value = TextEditingValue(
      text: text,
      selection: TextSelection.collapsed(offset: text.length),
    );
    _composerFocus.requestFocus();
  }

  void _toggleCommandCenter() {
    if (_overlay != _WorkspaceOverlay.commandCenter) {
      _rememberOverlayFocus();
    }
    _setOverlay(
      _overlay == _WorkspaceOverlay.commandCenter
          ? _WorkspaceOverlay.none
          : _WorkspaceOverlay.commandCenter,
    );
  }

  /// Opens or closes an overlay. The command centre must follow the same
  /// width contract as the transcript and settings window: while it is open
  /// the sidebar steps aside, so the overlay spans the whole window instead of
  /// only the workspace column to its right.
  void _setOverlay(_WorkspaceOverlay overlay) {
    final leaving =
        _overlay != _WorkspaceOverlay.none && overlay == _WorkspaceOverlay.none;
    setState(() {
      _overlay = overlay;
      // An overlay owns the window: the floating chat panel is hidden under it
      // so it cannot reappear over the settings frame later.
      if (overlay != _WorkspaceOverlay.none) {
        _sidebarVisible = false;
      }
    });
    if (leaving) {
      _restoreOverlayFocus();
    }
  }

  /// Whether the sidebar takes part in the row. Only the command centre takes
  /// the whole window (0.1.10.60 width contract); every other overlay keeps
  /// the sidebar so it can still be reached and its focus restored.
  /// 0.1.11.7: the panel floats over the workspace, so it may stay visible
  /// while a transcript tap or a keyboard shortcut is meant for the workspace
  /// underneath. Only the command centre claims the whole window.
  bool get _sidebarShown =>
      _sidebarVisible &&
      !widget.controller.compactWindow &&
      _overlay == _WorkspaceOverlay.none;

  void _rememberOverlayFocus() {
    if (_overlay != _WorkspaceOverlay.none) {
      return;
    }
    final focus = FocusManager.instance.primaryFocus;
    if (focus != null && focus.canRequestFocus) {
      _overlayReturnFocus = focus;
    }
  }

  void _restoreOverlayFocus() {
    final target = _overlayReturnFocus;
    _overlayReturnFocus = null;
    if (target == null) {
      return;
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || target.context == null) {
        return;
      }
      target.requestFocus();
    });
  }

  void _closeOverlay() {
    if (_overlay == _WorkspaceOverlay.none) {
      return;
    }
    _setOverlay(_WorkspaceOverlay.none);
  }

  void _focusCommandSearch() {
    if (_overlay != _WorkspaceOverlay.commandCenter) {
      _rememberOverlayFocus();
      _setOverlay(_WorkspaceOverlay.commandCenter);
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) {
          _commandSearchFocus.requestFocus();
        }
      });
      return;
    }
    _commandSearchFocus.requestFocus();
  }

  void _openModelManager() {
    _rememberOverlayFocus();
    _setOverlay(_WorkspaceOverlay.modelManager);
  }

  void _newChat() {
    unawaited(widget.controller.newChat());
    _afterNewChat();
  }

  /// ⌘/Ctrl+T: a new chat in a new tab, leaving the current one untouched.
  void _newTab() {
    unawaited(widget.controller.newTab());
    _afterNewChat();
  }

  /// ⌘/Ctrl+1 … ⌘/Ctrl+9: switches to the tab at [index] (0 = leftmost).
  ///
  /// A number past the last open tab does nothing at all — no new chat, no
  /// wrap-around — so a stray chord can never change what is on screen.
  void _selectTabAt(int index) {
    final tabs = widget.controller.openTabIds;
    if (index < 0 || index >= tabs.length) {
      return;
    }
    if (tabs[index] == widget.controller.activeTabId) {
      return;
    }
    widget.controller.selectTab(tabs[index]);
    if (_overlay != _WorkspaceOverlay.none) {
      _setOverlay(_WorkspaceOverlay.none);
    }
  }

  /// Whether ⌘/Ctrl+W should close a tab rather than the window: true only
  /// while more than one tab is open. A workspace overlay (settings, command
  /// centre) owns the window and keeps the old Esc-style dismissal path, so
  /// the chord is not stolen from it.
  bool get _canCloseTab =>
      _overlay == _WorkspaceOverlay.none &&
      widget.controller.openTabIds.length > 1;

  /// ⌘/Ctrl+W: closes the active tab. Never called for the last tab — the
  /// chord is unbound then, and [PrismChatController.closeTab] also refuses.
  void _closeActiveTab() {
    if (!_canCloseTab) {
      return;
    }
    widget.controller.closeTab(widget.controller.activeTabId);
  }

  void _afterNewChat() {
    if (_overlay != _WorkspaceOverlay.none) {
      _setOverlay(_WorkspaceOverlay.none);
    }
    // A blank tab exists to be typed into: put the caret in the composer, as
    // the reference does after creating a draft (`App.swift:2314`).
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) {
        _composerFocus.requestFocus();
      }
    });
  }

  /// ⌘, opens Settings; pressed again while they are open, it closes them and
  /// returns focus, exactly like `App.swift:2218–2220`.
  void _openSettings({
    PrismSettingsSection section = PrismSettingsSection.general,
  }) {
    if (_overlay == _WorkspaceOverlay.settings) {
      _closeOverlay();
      return;
    }
    _rememberOverlayFocus();
    setState(() => _settingsSection = section);
    _setOverlay(_WorkspaceOverlay.settings);
  }

  void _openSettingsFromOverlay() {
    _openSettings();
  }

  /// Menu «Обучение»: a reference card, not a staged flow. Opening it again
  /// while it is up closes it, like the other workspace overlays.
  void _openTraining() {
    if (_overlay == _WorkspaceOverlay.training) {
      _closeOverlay();
      return;
    }
    _rememberOverlayFocus();
    _setOverlay(_WorkspaceOverlay.training);
  }

  /// Menu item «Командный центр»: opens or closes, like
  /// `App.swift:2222–2224`.
  void _openCommandCenter() {
    _toggleCommandCenter();
  }

  void _openAbout() {
    showDialog<void>(
      context: context,
      builder: (context) => const PrismAboutDialog(),
    );
  }

  Future<void> _exportChat([
    ChatExportFormat format = ChatExportFormat.markdown,
  ]) async {
    final export = widget.exportSession ?? ChatExport().exportSession;
    final result = await export(
      widget.controller.activeSession,
      format: format,
    );
    if (!mounted) {
      return;
    }
    final message = result.isSaved
        ? tr('chat.saved', args: {'format': format.label, 'path': result.path})
        : tr(
            'chat.save_failed',
            args: {'error': result.error ?? tr('common.unknown_error')},
          );
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        SnackBar(key: const Key('chat_export_status'), content: Text(message)),
      );
  }

  /// The native Edit menu runs these against whatever owns the keyboard, the
  /// same intents Flutter's own text-editing shortcuts dispatch.
  void _invokeOnPrimaryFocus(Intent intent) {
    final context = FocusManager.instance.primaryFocus?.context;
    if (context != null) {
      Actions.maybeInvoke(context, intent);
    }
  }

  void _copySelection() {
    _invokeOnPrimaryFocus(CopySelectionTextIntent.copy);
  }

  void _paste() {
    _invokeOnPrimaryFocus(
      const PasteTextIntent(SelectionChangedCause.keyboard),
    );
  }

  void _selectAllText() {
    _invokeOnPrimaryFocus(
      const SelectAllTextIntent(SelectionChangedCause.keyboard),
    );
  }

  /// Oldest live card in the visible chat. Sending cards are skipped: their
  /// answer is already in flight.
  PrismApprovalRequest? _oldestPendingApproval() {
    for (final request in widget.controller.activeApprovals) {
      if (request.status == PrismApprovalStatus.pending) {
        return request;
      }
    }
    return null;
  }

  void _approveOldestApproval() {
    final request = _oldestPendingApproval();
    if (request == null || request.allowChoices.isEmpty) {
      return;
    }
    widget.controller.respondToApproval(
      request.requestId,
      request.allowChoices.first,
    );
  }

  void _denyOldestApproval() {
    final request = _oldestPendingApproval();
    if (request == null || !request.canDeny) {
      return;
    }
    widget.controller.respondToApproval(
      request.requestId,
      PrismApprovalChoice.deny,
    );
  }

  @override
  Widget build(BuildContext context) {
    final shortcutActions = PrismShortcutActions(
      newChat: _newChat,
      newTab: _newTab,
      closeTab: _closeActiveTab,
      openSettings: () => _openSettings(),
      exportChat: _exportChat,
      openCommandCenter: _toggleCommandCenter,
      focusSearch: _focusSearch,
      focusCommandSearch: _focusCommandSearch,
      closeOverlay: _closeOverlay,
      approveOldest: _approveOldestApproval,
      denyOldest: _denyOldestApproval,
      zoomIn: _zoomInterfaceIn,
      zoomOut: _zoomInterfaceOut,
      actualSize: _resetInterfaceScale,
      toggleSidebar: _toggleSidebar,
      focusComposer: _focusComposer,
      toggleCompactWindow: _toggleCompactWindow,
      selectTab: _selectTabAt,
    );
    // The native menu bar shares the settings shortcut on macOS; on Linux it
    // is a clickable item only (a GTK menu is not a shortcut authority), so
    // the in-app Ctrl+, stays live there and is suppressed nowhere else.
    final menuBarActive = Platform.isMacOS;
    Widget workspace = PrismShortcuts(
      actions: shortcutActions,
      excludeSettingsShortcut: widget.showAppMenu && menuBarActive,
      closeTabEnabled: _canCloseTab,
      child: Scaffold(
        backgroundColor: PrismColors.background,
        body: AnimatedBuilder(
          animation: widget.controller,
          builder: (context, child) {
            return FocusTraversalGroup(
              policy: OrderedTraversalPolicy(),
              child: Stack(
                children: [
                  // The workspace always gets the whole window (0.1.11.7
                  // width contract). The chat sidebar is an overlay above it,
                  // never a column beside it: a `Row` used to take 268 px off
                  // the transcript, composer and settings, so every element
                  // looked three quarters wide in a maximised window.
                  LayoutBuilder(
                    builder: (context, constraints) {
                      final canOverlay =
                          _sidebarShown && constraints.maxWidth >= 640;
                      return Stack(
                        fit: StackFit.expand,
                        children: [
                          _buildMain(context),
                          if (canOverlay) ...[
                            // Clicking the dimmed workspace closes the panel,
                            // like the command centre's barrier.
                            Positioned.fill(
                              child: GestureDetector(
                                key: const Key('sidebar_barrier'),
                                behavior: HitTestBehavior.opaque,
                                onTap: _dismissSidebar,
                                child: ColoredBox(
                                  color: Colors.black.withValues(
                                    alpha:
                                        PrismMetrics.sidebarOverlayBarrierAlpha,
                                  ),
                                ),
                              ),
                            ),
                            Positioned(
                              left: 0,
                              top: 0,
                              bottom: 0,
                              child: FocusTraversalOrder(
                                order: const NumericFocusOrder(1),
                                child: ChatSidebar(
                                  key: const Key('sidebar_overlay_panel'),
                                  controller: widget.controller,
                                  onNewChat: () {
                                    widget.controller.newChat();
                                    _dismissSidebar();
                                  },
                                  onSelectChat: (id) {
                                    widget.controller.selectChat(id);
                                    _dismissSidebar();
                                  },
                                  onOpenCommandCenter: _toggleCommandCenter,
                                  onOpenSettings: () => _openSettings(),
                                  onClose: _dismissSidebar,
                                  searchFocusNode: _searchFocus,
                                ),
                              ),
                            ),
                          ],
                        ],
                      );
                    },
                  ),
                  if (_overlay == _WorkspaceOverlay.commandCenter)
                    // The command centre spans the whole window, sidebar
                    // included: it is not pinned to the workspace column.
                    Positioned(
                      left: 0,
                      top: 0,
                      right: 0,
                      bottom: 0,
                      child: PrismCommandCenter(
                        controller: widget.controller,
                        onClose: _closeOverlay,
                        onNewChat: () => unawaited(widget.controller.newChat()),
                        onOpenSettings: _openSettingsFromOverlay,
                        onOpenModels: _openModelManager,
                        searchFocusNode: _commandSearchFocus,
                        exportSession: widget.exportSession,
                      ),
                    ),
                  if (_overlay == _WorkspaceOverlay.modelManager)
                    Positioned.fill(
                      child: PrismModelManager(
                        controller: widget.controller,
                        onClose: _closeOverlay,
                      ),
                    ),
                  if (_overlay == _WorkspaceOverlay.settings)
                    Positioned.fill(
                      child: PrismSettingsWindow(
                        controller: widget.controller,
                        onClose: _closeOverlay,
                        initialSection: _settingsSection,
                      ),
                    ),
                  if (_overlay == _WorkspaceOverlay.training)
                    Positioned.fill(
                      child: PrismTrainingWindow(
                        onClose: _closeOverlay,
                        onOpenSettings: () => _openSettings(),
                        onOpenCommandCenter: () {
                          _rememberOverlayFocus();
                          _toggleCommandCenter();
                        },
                      ),
                    ),
                ],
              ),
            );
          },
        ),
      ),
    );
    // The zoom sits above the Scaffold (sidebar, header, transcript, composer
    // and every overlay) but below the platform menu bar, so changing it never
    // re-creates the native menu delegate mid-session.
    workspace = AnimatedBuilder(
      animation: widget.controller,
      builder: (context, child) => PrismInterfaceScaleView(
        scale: widget.controller.interfaceScale,
        child: child!,
      ),
      child: workspace,
    );
    if (widget.showAppMenu) {
      workspace = PrismAppMenuBar(
        actions: PrismAppMenuActions(
          openAbout: _openAbout,
          openSettings: () => _openSettings(),
          newChat: _newChat,
          newTab: _newTab,
          openCommandCenter: _openCommandCenter,
          openTraining: _openTraining,
          exportChat: _exportChat,
          exportChatAs: (format) => _exportChat(format),
          copySelection: _copySelection,
          paste: _paste,
          selectAll: _selectAllText,
          zoomIn: _zoomInterfaceIn,
          zoomOut: _zoomInterfaceOut,
          actualSize: _resetInterfaceScale,
          toggleSidebar: _toggleSidebar,
          focusComposer: _focusComposer,
          sidebarVisible: _sidebarVisible,
          closeWindow: _closeWindow,
          closeTab: _closeActiveTab,
          hasMultipleTabs: widget.controller.openTabIds.length > 1,
          openFeedback: _openFeedbackEmail,
        ),
        shortcutCapture: widget.controller.hotKey.menuCapture,
        child: workspace,
      );
    }
    return workspace;
  }

  Widget _buildMain(BuildContext context) {
    final controller = widget.controller;
    final error = controller.connectionError;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        FocusTraversalOrder(
          order: const NumericFocusOrder(2),
          child: PrismChatHeader(
            controller: controller,
            sidebarVisible: _sidebarVisible && !widget.controller.compactWindow,
            onToggleSidebar: _toggleSidebar,
            onSearch: _focusSearch,
            onOpenDebug: () => showDebugPanel(context, controller.debug),
            onOpenSettings: () => _openSettings(),
          ),
        ),
        if (error != null)
          FocusTraversalOrder(
            order: const NumericFocusOrder(2.1),
            child: _ConnectionErrorBanner(
              message: error,
              onRetry: () {
                controller.connect();
              },
            ),
          ),
        if (controller.showsAutoApproveBanner)
          FocusTraversalOrder(
            order: const NumericFocusOrder(2.2),
            child: Padding(
              padding: const EdgeInsets.only(
                left: PrismMetrics.autoApproveBannerOuterHorizontalPadding,
                right: PrismMetrics.autoApproveBannerOuterHorizontalPadding,
                top: PrismMetrics.autoApproveBannerOuterTopPadding,
              ),
              child: PrismAutoApproveBanner(
                irreversible: controller.autoApproveIrreversible,
                onDisable: () {
                  controller.disableAutoApprove();
                },
                onOpenSettings: () => _openSettings(),
              ),
            ),
          ),
        FocusTraversalOrder(
          order: const NumericFocusOrder(2.5),
          child: PrismTabStrip(
            controller: controller,
            onNewTab: _newTab,
            onFocusComposer: _focusComposer,
          ),
        ),
        Expanded(
          child: FocusTraversalOrder(
            order: const NumericFocusOrder(3),
            child: _buildTranscript(controller),
          ),
        ),
        if (controller.longTaskNotice)
          Container(
            key: const Key('long_task_notice'),
            width: double.infinity,
            padding: const EdgeInsets.fromLTRB(18, 5, 18, 5),
            color: PrismColors.surface,
            child: Text(
              tr(
                'chat.long_task',
                args: {
                  'seconds': controller.clientSettings.notifyThresholdSeconds,
                },
              ),
              style: prismTextStyle(size: 9.5, color: PrismColors.muted),
            ),
          ),
        FocusTraversalOrder(
          order: const NumericFocusOrder(4),
          child: SizedBox(
            width: double.infinity,
            child: PrismComposer(
              isSending: controller.isSending,
              isCancelling: controller.isCancelling,
              canCancel: controller.canCancel,
              onCancel: controller.cancelGeneration,
              modelName: controller.modelName,
              modelLabel: controller.modelLabel,
              models: controller.models,
              modelCount: controller.modelCount,
              currentProvider: controller.providerId,
              catalogError: controller.catalogError,
              isRefreshingCatalog: controller.isRefreshingCatalog,
              onSelectModel: controller.selectModel,
              onRefreshCatalog: controller.refreshModelCatalog,
              onManageModels: _openModelManager,
              reasoningLevel: controller.reasoningLevel,
              onSelectReasoningLevel: controller.selectReasoningLevel,
              modeLabel: controller.selectedModeLabel,
              modeActions: controller.modeActions,
              selectedActionId: controller.selectedActionId,
              modeActionsFailure: controller.modeActionsFailure,
              isLoadingModeActions: controller.isLoadingModeActions,
              onSelectModeAction: controller.selectAction,
              onClearModeAction: controller.clearSelectedAction,
              onRetryModeActions: controller.retryModeActions,
              controller: _composerController,
              focusNode: _composerFocus,
              maxLines: controller.composerMaximumLines,
              compact: controller.compactWindow,
              messageHistory: controller.composerHistory,
              chatId: controller.activeSession.id,
              onSend: (text, attachments) =>
                  controller.sendMessage(text, attachments: attachments),
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildTranscript(ChatController controller) {
    final session = controller.activeSession;
    final Widget content;
    if (session.historyLoading && session.messages.isEmpty) {
      content = const _HistorySkeleton(key: Key('history_loading'));
    } else if (session.historyError != null && session.messages.isEmpty) {
      content = _HistoryState(
        key: const Key('history_error'),
        text: session.historyError!,
        color: PrismColors.danger,
        action: TextButton(
          key: const Key('history_retry'),
          onPressed: () => controller.loadSessionHistory(session),
          child: Text(tr('common.retry')),
        ),
      );
    } else if (session.messages.isEmpty && session.approvals.isEmpty) {
      content = const _EmptyChat();
    } else {
      content = _transcriptList(controller, session);
    }
    // Only the loading/empty/error shells cross-fade. A populated transcript
    // keeps its identity so streaming deltas never restart the animation and
    // the scroll controller is never attached to two lists at once.
    //
    // `AnimatedSwitcher` lays its children out in a `Stack(alignment:
    // center)` with LOOSE constraints, so a `ListView` inside it shrinks to
    // its intrinsic width — the transcript (and, with it, every bubble) was
    // only as wide as the widest row instead of the workspace. The custom
    // layout builder below hands the child the full incoming box.
    return AnimatedSwitcher(
      duration: PrismMetrics.stateTransition,
      switchInCurve: Curves.easeOut,
      switchOutCurve: Curves.easeIn,
      layoutBuilder: (currentChild, previousChildren) => Stack(
        fit: StackFit.expand,
        alignment: Alignment.topLeft,
        children: [
          for (final child in previousChildren) Positioned.fill(child: child),
          if (currentChild != null) Positioned.fill(child: currentChild),
        ],
      ),
      child: KeyedSubtree(
        key: ValueKey<String>(_transcriptStateKey(session)),
        child: content,
      ),
    );
  }

  String _transcriptStateKey(ChatSession session) {
    if (session.historyLoading && session.messages.isEmpty) {
      return 'transcript-loading';
    }
    if (session.historyError != null && session.messages.isEmpty) {
      return 'transcript-error';
    }
    if (session.messages.isEmpty && session.approvals.isEmpty) {
      return 'transcript-ready';
    }
    return 'transcript-ready';
  }

  Widget _transcriptList(ChatController controller, ChatSession session) {
    final settings = controller.clientSettings;
    final timeline = _transcriptTimeline(session);
    final lastAssistantIndex = session.messages.lastIndexWhere(
      (message) => message.role == ChatRole.assistant,
    );
    final rowSpacing = settings.compactMessages
        ? PrismMetrics.messageCompactRowSpacing
        : PrismMetrics.transcriptRowSpacing;
    // Resolved once: the builder runs per row and an O(n) lookup per row would
    // make a long transcript quadratic.
    final focusMessage = _focusMessage(session);
    final focusIndex = focusMessage == null
        ? -1
        : timeline.indexWhere((row) => identical(row.message, focusMessage));
    final layout = controller.chatLayout;
    Widget list = ListView.builder(
      key: const Key('chat_transcript'),
      controller: _scrollController,
      padding: EdgeInsets.symmetric(
        vertical: controller.compactWindow
            ? PrismMetrics.transcriptVerticalPadding / 2
            : PrismMetrics.transcriptVerticalPadding,
      ),
      itemCount: timeline.length,
      itemBuilder: (context, index) {
        final row = timeline[index];
        if (row.approval != null) {
          final request = row.approval!;
          return Padding(
            padding: EdgeInsets.only(bottom: rowSpacing),
            child: Align(
              alignment: Alignment.topLeft,
              child: PrismApprovalCard(
                key: ValueKey<String>('approval-${request.requestId}'),
                request: request,
                onChoice: (choice) =>
                    controller.respondToApproval(request.requestId, choice),
                onDismiss: () => controller.dismissApproval(request.requestId),
              ),
            ),
          );
        }
        final message = row.message!;
        final focused = index == focusIndex;
        final bubble = MessageBubble(
          key: ObjectKey(message),
          message: message,
          showTimestamp: settings.showMessageTimestamps,
          showToolMessages: settings.showToolMessages,
          compact: settings.compactMessages,
          fontSize: settings.messageFontSize.toDouble(),
          onEdit: _beginEdit,
          onRetry: index == session.messages.length - 1
              ? controller.retryFailedTurn
              : null,
          onRetryAnswer: controller.retryLastAnswer,
          canRetry:
              index == lastAssistantIndex &&
              !message.streaming &&
              !controller.isSending,
        );
        return Padding(
          padding: EdgeInsets.only(bottom: rowSpacing),
          child: focused
              ? _FocusedMessage(key: _focusedMessageKey, child: bubble)
              : bubble,
        );
      },
    );
    // Transcript now always spans the full workspace width (the composer
    // was already full-width). The layout enum keeps the horizontal padding
    // distinction: 30 pt for the legacy 'chat' look, 24 pt for 'expanded'.
    return Padding(
      padding: EdgeInsets.symmetric(
        horizontal: controller.compactWindow
            ? layout.transcriptHorizontalPadding / 2
            : layout.transcriptHorizontalPadding,
      ),
      child: list,
    );
  }
}

/// One row of the merged transcript: exactly one of [message] / [approval] is
/// set. [at] is its arrival instant — `ChatMessage.createdAt` for a bubble,
/// `PrismApprovalRequest.receivedAt` for a card — and is what orders the list.
class _TranscriptRow {
  const _TranscriptRow._({this.message, this.approval})
    : assert(
        (message == null) != (approval == null),
        'a row is a bubble or an approval card, never both',
      );

  final ChatMessage? message;
  final PrismApprovalRequest? approval;

  DateTime get at => message?.createdAt ?? approval!.receivedAt;
}

/// Tint and ring around the bubble a search hit revealed. It stays until the
/// person opens another chat or search, so the hit remains visible while they
/// read the surrounding turn.
class _FocusedMessage extends StatelessWidget {
  const _FocusedMessage({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return Container(
      key: const Key('message_highlight'),
      padding: const EdgeInsets.fromLTRB(8, 6, 8, 6),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: 0.07),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: accent.withValues(alpha: 0.35)),
      ),
      child: child,
    );
  }
}

class _ConnectionErrorBanner extends StatelessWidget {
  const _ConnectionErrorBanner({required this.message, required this.onRetry});

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.fromLTRB(18, 6, 10, 6),
      decoration: BoxDecoration(
        color: PrismColors.surface,
        border: Border(bottom: BorderSide(color: PrismColors.line)),
      ),
      child: Row(
        children: [
          Container(
            width: 5,
            height: 5,
            decoration: BoxDecoration(
              color: PrismColors.danger,
              shape: BoxShape.circle,
            ),
          ),
          const SizedBox(width: 9),
          Expanded(
            child: SelectableText(
              message,
              style: prismTextStyle(
                size: 10.5,
                height: 1.35,
                color: PrismColors.danger,
              ),
            ),
          ),
          const SizedBox(width: 10),
          TextButton(
            onPressed: onRetry,
            style: TextButton.styleFrom(
              foregroundColor: PrismColors.danger,
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
              minimumSize: const Size(0, 24),
              tapTargetSize: MaterialTapTargetSize.shrinkWrap,
            ),
            child: Text(
              tr('common.retry'),
              style: prismTextStyle(size: 9.5, color: PrismColors.danger),
            ),
          ),
        ],
      ),
    );
  }
}

/// Transcript placeholder shown while `session.resume` streams the stored
/// conversation back.
///
/// The reference puts a labelled `ProgressView` in the empty transcript
/// (`Views.swift:1177–1179`); the skeleton below it keeps the same 10 pt label
/// and shows where the turns will land instead of leaving the pane blank.
class _HistorySkeleton extends StatelessWidget {
  const _HistorySkeleton({super.key});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(
        horizontal: PrismMetrics.transcriptHorizontalPadding,
      ),
      child: Align(
        alignment: Alignment.topLeft,
        child: PrismSkeletonFade(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 8,
                children: <Widget>[
                  SizedBox(
                    width: 10,
                    height: 10,
                    child: CircularProgressIndicator(
                      strokeWidth: 1.2,
                      color: PrismColors.dim,
                    ),
                  ),
                  Text(
                    tr('chat.loading_history'),
                    style: TextStyle(
                      fontSize: 10,
                      height: 1.35,
                      color: PrismColors.muted,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 18),
              _skeletonBubble(
                width: 440,
                lineWidths: const <double>[310, 360, 210],
              ),
              const SizedBox(height: 14),
              Align(
                alignment: Alignment.centerRight,
                child: _skeletonBubble(
                  width: 260,
                  lineWidths: const <double>[190, 140],
                ),
              ),
              const SizedBox(height: 14),
              _skeletonBubble(
                width: 380,
                lineWidths: const <double>[260, 330, 170],
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _skeletonBubble({
    required double width,
    required List<double> lineWidths,
  }) {
    // A fixed 440/380 pt skeleton cannot fit a very narrow window; clamp it to
    // the column instead of painting past the right edge.
    return LayoutBuilder(
      builder: (context, bounds) => Container(
        width: width.clamp(0.0, bounds.maxWidth),
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(
          color: PrismColors.surface.withValues(alpha: 0.65),
          borderRadius: BorderRadius.circular(PrismMetrics.messageBlockRadius),
          border: Border.all(color: PrismColors.line.withValues(alpha: 0.6)),
        ),
        child: LayoutBuilder(
          builder: (context, constraints) => Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 7,
            children: <Widget>[
              const PrismSkeletonLine(width: 38, height: 5),
              for (final lineWidth in lineWidths)
                PrismSkeletonLine(
                  width: lineWidth.clamp(0.0, constraints.maxWidth),
                  height: 6,
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class _HistoryState extends StatelessWidget {
  const _HistoryState({super.key, required this.text, this.color, this.action});

  final String text;
  final Color? color;
  final Widget? action;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(PrismMetrics.emptyTitlePadding),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          spacing: 10,
          children: [
            Text(
              text,
              textAlign: TextAlign.center,
              style: prismTextStyle(
                size: 11,
                height: 1.4,
                color: color ?? PrismColors.muted,
              ),
            ),
            ?action,
          ],
        ),
      ),
    );
  }
}

class _EmptyChat extends StatelessWidget {
  const _EmptyChat();

  /// Views.swift:1167–1174: the wordmark scales with the transcript width —
  /// `min(88, max(40, width × 0.058))`, tracking `min(14, max(6, width × 0.0093))`,
  /// medium weight, accent colour, 24 pt padding.
  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return LayoutBuilder(
      builder: (context, constraints) {
        final width = constraints.maxWidth;
        return Center(
          child: Padding(
            padding: const EdgeInsets.all(PrismMetrics.emptyTitlePadding),
            child: PrismText(
              ChatScreen.emptyTitle,
              key: const Key('empty_chat_title'),
              size: PrismMetrics.emptyTitleSize(width),
              weight: FontWeight.w500,
              letterSpacing: PrismMetrics.emptyTitleTracking(width),
              color: accent,
              height: 1.1,
              textAlign: TextAlign.center,
            ),
          ),
        );
      },
    );
  }
}
