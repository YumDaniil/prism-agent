import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../../core/chat_controller.dart';
import '../../core/session_search.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_stack.dart';
import '../swiftui/prism_text.dart';
import '../../i18n/prism_i18n.dart';
import 'prism_controls.dart';
import 'prism_keyboard.dart';
import 'prism_skeleton.dart';

/// Fixed workspace sidebar: brand, new chat, local search, the core's session
/// list grouped by recency, and the two bottom destinations.
///
/// Structure and every number mirror `Sidebar` in
/// `apps/macos/Sources/PrismMacOS/Views.swift:573–902`, with the reference's
/// date groups («Сегодня/Вчера/Ранее») and its rename/delete dialogs. The rows
/// come from `session.list`; nothing here invents a chat the core does not
/// return.
class ChatSidebar extends StatefulWidget {
  const ChatSidebar({
    super.key,
    required this.controller,
    required this.onNewChat,
    required this.onSelectChat,
    required this.onOpenCommandCenter,
    required this.onOpenSettings,
    this.onClose,
    this.searchFocusNode,
  });

  /// Views.swift:721
  static const double width = PrismMetrics.sidebarWidth;

  final ChatController controller;
  final VoidCallback onNewChat;
  final ValueChanged<String> onSelectChat;
  final VoidCallback onOpenCommandCenter;
  final VoidCallback onOpenSettings;

  /// Shown as «×» in the section header when the panel floats over the
  /// workspace: an overlay needs a way out that is not only the barrier.
  final VoidCallback? onClose;
  final FocusNode? searchFocusNode;

  @override
  State<ChatSidebar> createState() => _ChatSidebarState();
}

class _ChatSidebarState extends State<ChatSidebar> {
  final TextEditingController _search = TextEditingController();
  FocusNode? _ownedFocus;
  late final SessionSearchController _searchResults;
  final PrismKeyboardListController _chatList = PrismKeyboardListController(
    debugLabel: 'sidebar-chat',
  );
  final PrismKeyboardListController _hitList = PrismKeyboardListController(
    debugLabel: 'sidebar-hit',
  );

  FocusNode get _focus =>
      widget.searchFocusNode ?? (_ownedFocus ??= FocusNode());

  @override
  void initState() {
    super.initState();
    _searchResults = SessionSearchController(
      // Read the current widget so a rebuilt sidebar never searches through a
      // stale controller reference.
      loader: (query) => widget.controller.searchMessages(query),
    )..addListener(_onSearchStateChanged);
    _search.addListener(_onQueryChanged);
  }

  @override
  void dispose() {
    _searchResults
      ..removeListener(_onSearchStateChanged)
      ..dispose();
    _search.removeListener(_onQueryChanged);
    _search.dispose();
    _ownedFocus?.dispose();
    _chatList.dispose();
    _hitList.dispose();
    super.dispose();
  }

  void _onSearchStateChanged() {
    if (mounted) {
      setState(() {});
    }
  }

  void _onQueryChanged() {
    // The controller states the contract: 2+ characters, 250 ms without a
    // keystroke, and every new keystroke cancels the previous request.
    _searchResults.updateQuery(_search.text);
  }

  /// While a search is active only title matches stay in the chat list; message
  /// hits are drawn as their own rows below it.
  ///
  /// Only real chats: a «Новый чат» draft lives in its tab and joins this list
  /// once its first message created a core session (0.1.11.7).
  List<ChatSession> get _visibleSessions => _searchResults.isActive
      ? filterSessionsByTitle(widget.controller.chatListSessions, _search.text)
      : widget.controller.chatListSessions;

  Future<void> _openSearchHit(MessageSearchHit hit) async {
    final opened = await widget.controller.revealSearchHit(hit);
    if (!mounted || opened) {
      return;
    }
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        SnackBar(
          key: const Key('search_hit_missing'),
          content: Text(tr('sidebar.session_gone')),
        ),
      );
  }

  Future<void> _showSessionMenu(ChatSession session, Offset position) async {
    final overlay = Overlay.of(context).context.findRenderObject();
    final size = overlay is RenderBox
        ? overlay.size
        : MediaQuery.sizeOf(context);
    final action = await showMenu<String>(
      context: context,
      position: RelativeRect.fromLTRB(
        position.dx,
        position.dy,
        math.max(0, size.width - position.dx),
        math.max(0, size.height - position.dy),
      ),
      items: <PopupMenuEntry<String>>[
        PopupMenuItem<String>(
          key: const Key('session_menu_rename'),
          value: 'rename',
          child: Text(tr('sidebar.rename')),
        ),
        PopupMenuItem<String>(
          key: const Key('session_menu_delete'),
          value: 'delete',
          child: Text(
            session.isDraft
                ? tr('sidebar.close_draft')
                : tr('sidebar.delete_menu'),
          ),
        ),
      ],
    );
    if (!mounted || action == null) {
      return;
    }
    if (action == 'rename') {
      await _renameSession(session);
    } else if (action == 'delete') {
      await _deleteSession(session);
    }
  }

  Future<void> _renameSession(ChatSession session) async {
    final name = await showDialog<String>(
      context: context,
      builder: (context) =>
          _SessionRenameDialog(initialTitle: session.displayTitle),
    );
    if (!mounted || name == null) {
      return;
    }
    final renamed = await widget.controller.renameChat(session.id, name);
    if (!mounted || renamed) {
      return;
    }
    _showActionError();
  }

  Future<void> _deleteSession(ChatSession session) async {
    // A draft has no durable row and no saved history: closing it is purely
    // local, so it needs no core call and no alarming delete confirmation.
    if (session.isDraft) {
      final closed = await widget.controller.deleteChat(session.id);
      if (!mounted || closed) {
        return;
      }
      _showActionError();
      return;
    }
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        key: const Key('session_delete_dialog'),
        title: Text(tr('sidebar.delete_title')),
        content: Text(
          tr('sidebar.delete_body', args: {'title': session.displayTitle}),
        ),
        actions: <Widget>[
          TextButton(
            key: const Key('session_delete_cancel'),
            onPressed: () => Navigator.of(context).pop(false),
            child: Text(tr('common.cancel')),
          ),
          TextButton(
            key: const Key('session_delete_confirm'),
            onPressed: () => Navigator.of(context).pop(true),
            child: Text(
              tr('sidebar.delete'),
              style: TextStyle(color: PrismColors.danger),
            ),
          ),
        ],
      ),
    );
    if (!mounted || confirmed != true) {
      return;
    }
    final deleted = await widget.controller.deleteChat(session.id);
    if (!mounted || deleted) {
      return;
    }
    _showActionError();
  }

  void _showActionError() {
    final message =
        widget.controller.sessionActionError ?? tr('sidebar.action_failed');
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(
        SnackBar(
          key: const Key('session_action_error'),
          content: Text(message),
        ),
      );
  }

  /// Which shape the list has right now. Animating only across the loading and
  /// populated shapes keeps new rows from replaying the fade on every event.
  String get _listStateKey {
    final controller = widget.controller;
    if (controller.isLoadingSessions &&
        !controller.sessions.any((session) => session.isStored)) {
      return 'loading';
    }
    return 'list';
  }

  List<Widget> _listChildren(BuildContext context) {
    if (_searchResults.isActive) {
      return _searchChildren();
    }
    final controller = widget.controller;
    final sessions = _visibleSessions;
    final groups = groupSessionsByDate(sessions, now: controller.currentTime);
    final children = <Widget>[];
    var tileIndex = 0;
    if (controller.sessionListError != null) {
      children.add(
        _SessionListMessage(
          key: const Key('session_list_error'),
          text: tr(
            'sidebar.load_failed',
            args: {'error': controller.sessionListError},
          ),
          color: PrismColors.danger,
          action: TextButton(
            key: const Key('session_list_retry'),
            onPressed: controller.refreshSessions,
            child: Text(tr('common.retry')),
          ),
        ),
      );
    }
    if (controller.isLoadingSessions &&
        !controller.sessions.any((session) => session.isStored)) {
      children.add(
        Padding(
          key: const Key('session_list_loading'),
          padding: EdgeInsets.only(top: 2),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: <Widget>[
              Padding(
                padding: EdgeInsets.fromLTRB(9, 2, 9, 7),
                child: PrismText(
                  tr('sidebar.loading'),
                  size: PrismMetrics.sidebarSearchTextSize,
                  color: PrismColors.dim,
                ),
              ),
              PrismSkeletonChatRows(rows: 3),
            ],
          ),
        ),
      );
    }
    for (final group in groups) {
      children.add(
        _GroupHeader(
          label: group.label,
          key: Key('group_${group.bucket.name}'),
        ),
      );
      for (final session in group.sessions) {
        final index = tileIndex++;
        children.add(
          Focus(
            onKeyEvent: (node, event) => _chatList.handleKeyEvent(index, event),
            child: _ChatTile(
              key: Key('session_tile_${session.id}'),
              session: session,
              selected: session.id == controller.activeSession.id,
              focusNode: _chatList.nodeAt(index),
              onTap: () => widget.onSelectChat(session.id),
              onMenu: (position) => _showSessionMenu(session, position),
            ),
          ),
        );
      }
    }
    if (controller.sessionsLoaded &&
        _search.text.trim().isEmpty &&
        !controller.sessions.any((session) => session.isStored)) {
      children.add(
        _SessionListMessage(
          key: const Key('session_list_empty'),
          text: tr('sidebar.no_sessions'),
        ),
      );
    }
    _chatList.sync(tileIndex);
    return children;
  }

  /// Search mode: title matches first (instant, local), then message hits from
  /// `prism.search.messages`. While the debounce is pending the list says so
  /// instead of claiming the search is over.
  List<Widget> _searchChildren() {
    final controller = widget.controller;
    final results = _searchResults;
    final titleMatches = _visibleSessions;
    final children = <Widget>[];
    var tileIndex = 0;
    if (titleMatches.isNotEmpty) {
      children.add(
        _GroupHeader(
          key: const Key('search_group_chats'),
          label: tr('sidebar.group_chats'),
        ),
      );
      for (final session in titleMatches) {
        final index = tileIndex++;
        children.add(
          Focus(
            onKeyEvent: (node, event) => _chatList.handleKeyEvent(index, event),
            child: _ChatTile(
              key: Key('session_tile_${session.id}'),
              session: session,
              selected: session.id == controller.activeSession.id,
              focusNode: _chatList.nodeAt(index),
              onTap: () => widget.onSelectChat(session.id),
              onMenu: (position) => _showSessionMenu(session, position),
            ),
          ),
        );
      }
    }
    _chatList.sync(tileIndex);
    var hitIndex = 0;
    // A title hit names a chat the local list may already show. The two ids
    // differ in spelling — the local row is `stored-chat-1`, the core answers
    // `chat-1` — so the check strips the prefix before comparing. Drawing both
    // would repeat the same row, and the duplicate has no message to reveal
    // (its `messageId` is 0). A title hit for a chat the sidebar did NOT load
    // stays, because that hit is the only way to reach it.
    String baseId(String id) => id.startsWith('stored-') ? id.substring(7) : id;
    final listedBase = <String>{
      for (final session in titleMatches) baseId(session.id),
    };
    final messageHits = <MessageSearchHit>[
      for (final hit in results.hits)
        if (!hit.isTitleHit || !listedBase.contains(baseId(hit.sessionId))) hit,
    ];
    if (messageHits.isNotEmpty) {
      children.add(
        _GroupHeader(
          key: const Key('search_group_messages'),
          label: tr('sidebar.group_messages'),
        ),
      );
      for (final hit in messageHits) {
        final index = hitIndex++;
        children.add(
          Focus(
            onKeyEvent: (node, event) => _hitList.handleKeyEvent(index, event),
            child: _SearchHitTile(
              key: Key('search_hit_${hit.sessionId}_${hit.messageId}'),
              hit: hit,
              focusNode: _hitList.nodeAt(index),
              onTap: () => _openSearchHit(hit),
            ),
          ),
        );
      }
    }
    _hitList.sync(hitIndex);
    if (results.isLoading) {
      children.add(
        _SessionListMessage(
          key: const Key('search_loading'),
          text: tr('sidebar.searching'),
        ),
      );
    }
    final error = results.error;
    if (error != null) {
      children.add(
        _SessionListMessage(
          key: const Key('search_error'),
          text: tr('sidebar.search_error', args: {'error': error}),
          color: PrismColors.danger,
        ),
      );
    }
    if (!results.isLoading && error == null && children.isEmpty) {
      children.add(
        _SessionListMessage(
          key: const Key('search_no_matches'),
          text: tr('sidebar.nothing_found'),
        ),
      );
    }
    return children;
  }

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return Container(
      key: const Key('chat_sidebar'),
      width: ChatSidebar.width,
      color: PrismColors.sidebar,
      child: PrismVStack(
        alignment: PrismHorizontalAlignment.leading,
        children: [
          _BrandHeader(accent: accent),
          Padding(
            padding: const EdgeInsets.fromLTRB(
              PrismMetrics.sidebarNewChatOuterPadding,
              0,
              PrismMetrics.sidebarNewChatOuterPadding,
              PrismMetrics.sidebarNewChatBottomPadding,
            ),
            child: _NewChatRow(accent: accent, onTap: widget.onNewChat),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(
              PrismMetrics.sidebarSearchOuterPadding,
              0,
              PrismMetrics.sidebarSearchOuterPadding,
              PrismMetrics.sidebarSearchBottomPadding,
            ),
            child: _SearchField(
              controller: _search,
              focusNode: _focus,
              accent: accent,
            ),
          ),
          SizedBox(
            height: PrismMetrics.sidebarSectionHeaderHeight,
            child: Padding(
              padding: const EdgeInsets.symmetric(
                horizontal: PrismMetrics.sidebarSectionHeaderHorizontalPadding,
              ),
              child: Row(
                children: [
                  PrismText(
                    _searchResults.isActive
                        ? tr('sidebar.results')
                        : tr('sidebar.chats'),
                    size: PrismMetrics.sidebarSectionHeaderTextSize,
                    weight: FontWeight.w700,
                    letterSpacing: PrismMetrics.sidebarSectionHeaderTracking,
                    color: PrismColors.dim,
                    height: 1.1,
                  ),
                  const PrismSpacer(),
                  Tooltip(
                    message: tr('sidebar.refresh_sessions'),
                    child: Semantics(
                      button: true,
                      enabled: !widget.controller.isLoadingSessions,
                      label: tr('sidebar.refresh_sessions'),
                      child: PrismPressable(
                        key: const Key('sidebar_refresh_sessions'),
                        onPressed: widget.controller.isLoadingSessions
                            ? null
                            : widget.controller.refreshSessions,
                        builder: (context, hovered, focused) =>
                            AnimatedContainer(
                              duration: PrismMetrics.fastTransition,
                              width: 18,
                              height: 18,
                              decoration: BoxDecoration(
                                borderRadius: BorderRadius.circular(4),
                                border: focused
                                    ? Border.all(
                                        color: accent.withValues(
                                          alpha: PrismMetrics.focusRingOpacity,
                                        ),
                                        width: 1.2,
                                      )
                                    : null,
                              ),
                              child: widget.controller.isLoadingSessions
                                  ? const Padding(
                                      padding: EdgeInsets.all(3),
                                      child: CircularProgressIndicator(
                                        strokeWidth: 1.4,
                                      ),
                                    )
                                  : Icon(
                                      Icons.refresh_rounded,
                                      size: 12,
                                      color: PrismColors.dim.withValues(
                                        alpha: 0.75,
                                      ),
                                    ),
                            ),
                      ),
                    ),
                  ),
                  if (widget.onClose != null)
                    Tooltip(
                      message: tr('header.hide_sidebar'),
                      child: Semantics(
                        button: true,
                        label: tr('header.hide_sidebar'),
                        child: PrismPressable(
                          key: const Key('sidebar_close'),
                          onPressed: widget.onClose,
                          builder: (context, hovered, focused) => SizedBox(
                            width: PrismMetrics.sidebarOverlayHeaderTrailing,
                            height: PrismMetrics.sidebarOverlayHeaderTrailing,
                            child: Icon(
                              Icons.close_rounded,
                              size: 13,
                              color: focused ? accent : PrismColors.dim,
                            ),
                          ),
                        ),
                      ),
                    ),
                ],
              ),
            ),
          ),
          Expanded(
            child: AnimatedSwitcher(
              duration: PrismMetrics.stateTransition,
              switchInCurve: Curves.easeOut,
              switchOutCurve: Curves.easeIn,
              child: KeyedSubtree(
                key: ValueKey<String>(_listStateKey),
                child: ListView(
                  padding: const EdgeInsets.fromLTRB(
                    PrismMetrics.sidebarListHorizontalPadding,
                    PrismMetrics.sidebarListTopPadding,
                    PrismMetrics.sidebarListHorizontalPadding,
                    PrismMetrics.sidebarListBottomPadding,
                  ),
                  children: _listChildren(context),
                ),
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.all(PrismMetrics.sidebarBottomPadding),
            child: PrismVStack(
              spacing: PrismMetrics.sidebarBottomSpacing,
              children: [
                _SidebarAction(
                  key: const Key('sidebar_command_center'),
                  icon: Icons.view_quilt_outlined,
                  label: tr('sidebar.command_center'),
                  onTap: widget.onOpenCommandCenter,
                ),
                _SidebarAction(
                  key: const Key('sidebar_settings'),
                  icon: Icons.settings_outlined,
                  label: tr('sidebar.settings'),
                  onTap: widget.onOpenSettings,
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// One date bucket label («Сегодня», «Вчера», «Ранее») — Views.swift:761.
class _GroupHeader extends StatelessWidget {
  const _GroupHeader({super.key, required this.label});

  final String label;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      height: 25,
      child: Padding(
        padding: const EdgeInsets.only(left: 9, top: 7),
        child: Align(
          alignment: Alignment.topLeft,
          child: PrismText(
            label.toUpperCase(),
            size: 8.5,
            weight: FontWeight.w700,
            letterSpacing: 1.1,
            color: PrismColors.dim,
            height: 1.1,
          ),
        ),
      ),
    );
  }
}

/// Empty, search and error rows. Each one states exactly what is known:
/// «Нет сохранённых сеансов» means the core answered with zero rows, and an
/// error quotes the failure. The in-flight read is a skeleton, not this row.
class _SessionListMessage extends StatelessWidget {
  const _SessionListMessage({
    super.key,
    required this.text,
    this.color,
    this.action,
  });

  final String text;
  final Color? color;
  final Widget? action;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(9, 6, 9, 6),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 7,
        children: [
          Expanded(
            child: PrismText(
              text,
              size: PrismMetrics.sidebarSearchTextSize,
              color: color ?? PrismColors.dim,
              height: 1.35,
            ),
          ),
          ?action,
        ],
      ),
    );
  }
}

/// Dialog wrapper that owns its text controller for the whole route lifetime.
/// Disposing it in the caller raced the route's exit animation.
class _SessionRenameDialog extends StatefulWidget {
  const _SessionRenameDialog({required this.initialTitle});

  final String initialTitle;

  @override
  State<_SessionRenameDialog> createState() => _SessionRenameDialogState();
}

class _SessionRenameDialogState extends State<_SessionRenameDialog> {
  late final TextEditingController _field = TextEditingController(
    text: widget.initialTitle,
  );

  @override
  void dispose() {
    _field.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      key: const Key('session_rename_dialog'),
      title: Text(tr('sidebar.rename_title')),
      content: TextField(
        key: const Key('session_rename_field'),
        controller: _field,
        autofocus: true,
        decoration: InputDecoration(hintText: tr('sidebar.rename_hint')),
        onSubmitted: (value) => Navigator.of(context).pop(value),
      ),
      actions: <Widget>[
        TextButton(
          key: const Key('session_rename_cancel'),
          onPressed: () => Navigator.of(context).pop(),
          child: Text(tr('common.cancel')),
        ),
        TextButton(
          key: const Key('session_rename_confirm'),
          onPressed: () => Navigator.of(context).pop(_field.text),
          child: Text(tr('common.save')),
        ),
      ],
    );
  }
}

/// Views.swift:594–609: 30 pt diamond tile, `Prism` 14 semibold, subtitle 10,
/// 66 pt tall, 17 pt side insets.
class _BrandHeader extends StatelessWidget {
  const _BrandHeader({required this.accent});

  final Color accent;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      height: PrismMetrics.sidebarBrandHeight,
      child: Padding(
        padding: const EdgeInsets.symmetric(
          horizontal: PrismMetrics.sidebarBrandHorizontalPadding,
        ),
        child: PrismHStack(
          spacing: PrismMetrics.sidebarBrandSpacing,
          children: [
            _BrandMark(color: accent),
            Expanded(
              child: PrismVStack(
                alignment: PrismHorizontalAlignment.leading,
                spacing: PrismMetrics.sidebarBrandTextSpacing,
                mainAxisSize: MainAxisSize.min,
                children: [
                  PrismText(
                    'Prism',
                    size: PrismMetrics.sidebarBrandTitleSize,
                    weight: FontWeight.w600,
                    color: accent,
                    height: 1.1,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  PrismText(
                    tr('sidebar.workspace'),
                    size: PrismMetrics.sidebarBrandSubtitleSize,
                    color: PrismColors.dim,
                    height: 1.1,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// The reference brand mark: a thin diamond inside a soft accent tile
/// (Views.swift:596–600).
class _BrandMark extends StatelessWidget {
  const _BrandMark({required this.color});

  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      key: const Key('sidebar_logo'),
      width: PrismMetrics.sidebarLogoSize,
      height: PrismMetrics.sidebarLogoSize,
      alignment: Alignment.center,
      decoration: BoxDecoration(
        color: color.withValues(alpha: PrismMetrics.sidebarLogoFillOpacity),
        borderRadius: BorderRadius.circular(PrismMetrics.sidebarLogoRadius),
      ),
      child: Transform.rotate(
        angle: math.pi / 4,
        child: Container(
          width: 13,
          height: 13,
          decoration: BoxDecoration(
            border: Border.all(color: color, width: 1.2),
            borderRadius: BorderRadius.circular(1.5),
          ),
        ),
      ),
    );
  }
}

/// Views.swift:611–628. The button is a raised surface at 36 pt with a 7 pt
/// radius and a white 11% stroke, not an accent-tinted row.
class _NewChatRow extends StatelessWidget {
  const _NewChatRow({required this.accent, required this.onTap});

  final Color accent;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      label: tr('sidebar.new_chat'),
      child: PrismPressable(
        key: const Key('new_chat_button'),
        onPressed: onTap,
        builder: (context, hovered, focused) => AnimatedContainer(
          duration: PrismMetrics.fastTransition,
          curve: Curves.easeOut,
          height: PrismMetrics.sidebarNewChatHeight,
          padding: const EdgeInsets.symmetric(
            horizontal: PrismMetrics.sidebarNewChatHorizontalPadding,
          ),
          decoration: BoxDecoration(
            color: hovered
                ? Color.alphaBlend(
                    PrismColors.ink(alpha: PrismMetrics.rowHoverFillOpacity),
                    PrismColors.surfaceRaised,
                  )
                : PrismColors.surfaceRaised,
            borderRadius: BorderRadius.circular(
              PrismMetrics.sidebarNewChatRadius,
            ),
            border: Border.all(
              color: focused
                  ? accent.withValues(alpha: PrismMetrics.focusRingOpacity)
                  : PrismColors.ink(
                      alpha: PrismMetrics.sidebarNewChatStrokeOpacity,
                    ),
            ),
          ),
          child: Row(
            spacing: PrismMetrics.sidebarNewChatSpacing,
            children: [
              PrismText(
                '＋',
                size: PrismMetrics.sidebarNewChatPlusSize,
                color: accent,
                height: 1.1,
              ),
              PrismText(
                tr('sidebar.new_chat'),
                size: PrismMetrics.sidebarNewChatLabelSize,
                weight: FontWeight.w500,
                color: PrismColors.text,
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Views.swift:630–647: surface fill, 6 pt radius, line stroke, 33 pt tall.
class _SearchField extends StatelessWidget {
  const _SearchField({
    required this.controller,
    required this.focusNode,
    required this.accent,
  });

  final TextEditingController controller;
  final FocusNode focusNode;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: focusNode,
      builder: (context, _) {
        final focused = focusNode.hasFocus;
        return AnimatedContainer(
          duration: PrismMetrics.fastTransition,
          curve: Curves.easeOut,
          height: PrismMetrics.sidebarSearchHeight,
          padding: const EdgeInsets.symmetric(
            horizontal: PrismMetrics.sidebarSearchHorizontalPadding,
          ),
          decoration: BoxDecoration(
            color: PrismColors.surface,
            borderRadius: BorderRadius.circular(
              PrismMetrics.sidebarSearchRadius,
            ),
            border: Border.all(
              color: focused
                  ? accent.withValues(alpha: PrismMetrics.focusRingOpacity)
                  : PrismColors.line,
            ),
          ),
          child: Row(
            spacing: PrismMetrics.sidebarSearchSpacing,
            children: [
              Icon(
                Icons.search_rounded,
                size: PrismMetrics.sidebarSearchIconSize,
                color: PrismColors.dim,
              ),
              Expanded(
                child: Semantics(
                  textField: true,
                  label: tr('sidebar.search_label'),
                  child: TextField(
                    key: const Key('sidebar_search'),
                    controller: controller,
                    focusNode: focusNode,
                    cursorColor: accent,
                    cursorWidth: 1,
                    cursorHeight: 12,
                    style: prismTextStyle(
                      size: PrismMetrics.sidebarSearchTextSize,
                      color: PrismColors.text,
                      height: 1.2,
                    ),
                    decoration: InputDecoration(
                      isDense: true,
                      border: InputBorder.none,
                      enabledBorder: InputBorder.none,
                      focusedBorder: InputBorder.none,
                      contentPadding: EdgeInsets.zero,
                      hintText: tr('sidebar.search_hint'),
                      hintStyle: prismTextStyle(
                        size: PrismMetrics.sidebarSearchTextSize,
                        color: PrismColors.dim,
                        height: 1.2,
                      ),
                    ),
                  ),
                ),
              ),
              PrismText(
                '⌘F',
                size: PrismMetrics.sidebarSearchShortcutSize,
                monospaced: true,
                color: PrismColors.dim,
              ),
            ],
          ),
        );
      },
    );
  }
}

/// One message hit in the sidebar: chat title + date on the first line, the
/// stored fragment below with the matched run in the accent color.
///
/// The row is addressed by the core's `messages.id`; tapping asks the workspace
/// to open that chat and reveal exactly that bubble.
class _SearchHitTile extends StatelessWidget {
  const _SearchHitTile({
    super.key,
    required this.hit,
    required this.onTap,
    this.focusNode,
  });

  final MessageSearchHit hit;
  final VoidCallback onTap;
  final FocusNode? focusNode;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final date = hit.timestamp;
    final dateLabel = date == null ? '' : formatMessageSearchDate(date);
    final snippetStyle = prismTextStyle(
      size: PrismMetrics.sidebarSearchHitSnippetSize,
      color: PrismColors.muted,
      height: 1.3,
    );
    return Padding(
      padding: const EdgeInsets.only(bottom: PrismMetrics.sidebarRowSpacing),
      child: Semantics(
        button: true,
        label: tr(
          'sidebar.hit_semantics',
          args: {
            'title': hit.chatTitle,
            if (dateLabel.isNotEmpty) 'date': dateLabel,
            'snippet': hit.snippet,
          },
        ),
        child: PrismPressable(
          focusNode: focusNode,
          onPressed: onTap,
          builder: (context, hovered, focused) => AnimatedContainer(
            duration: PrismMetrics.fastTransition,
            curve: Curves.easeOut,
            padding: const EdgeInsets.symmetric(
              horizontal: PrismMetrics.sidebarSearchHitHorizontalPadding,
              vertical: PrismMetrics.sidebarSearchHitVerticalPadding,
            ),
            decoration: BoxDecoration(
              color: hovered
                  ? PrismColors.ink(alpha: PrismMetrics.rowHoverFillOpacity)
                  : Colors.transparent,
              borderRadius: BorderRadius.circular(
                PrismMetrics.sidebarSearchHitRadius,
              ),
              border: Border.all(
                color: focused
                    ? accent.withValues(alpha: PrismMetrics.focusRingOpacity)
                    : Colors.transparent,
              ),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              spacing: PrismMetrics.sidebarSearchHitTextSpacing,
              children: [
                Row(
                  spacing: PrismMetrics.sidebarSearchHitHeaderSpacing,
                  children: [
                    Icon(
                      // A title hit addresses the chat, not a message.
                      hit.isTitleHit
                          ? Icons.chat_outlined
                          : Icons.chat_bubble_outline_rounded,
                      size: PrismMetrics.sidebarSearchHitIconSize,
                      color: PrismColors.dim,
                    ),
                    Expanded(
                      child: PrismText(
                        hit.chatTitle,
                        size: PrismMetrics.sidebarSearchHitTitleSize,
                        weight: FontWeight.w500,
                        color: PrismColors.dim,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                    if (date != null)
                      PrismText(
                        formatMessageSearchDate(date),
                        size: PrismMetrics.sidebarSearchHitDateSize,
                        monospaced: true,
                        color: PrismColors.dim.withValues(alpha: 0.8),
                      ),
                  ],
                ),
                Text.rich(
                  TextSpan(
                    style: snippetStyle,
                    children: <InlineSpan>[
                      for (final part in hit.parts)
                        TextSpan(
                          text: part.text,
                          style: part.matched
                              ? snippetStyle.copyWith(
                                  color: accent,
                                  fontWeight: FontWeight.w600,
                                )
                              : null,
                        ),
                    ],
                  ),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Views.swift:772–835. The dot is 7 pt, the title 11 medium, the subtitle
/// 9 dim; the selected row gets accent @ 11% with an accent @ 13% stroke at
/// radius 6. The trailing menu opens the reference's rename/delete actions
/// (right-click works too).
class _ChatTile extends StatelessWidget {
  const _ChatTile({
    super.key,
    required this.session,
    required this.selected,
    required this.onTap,
    required this.onMenu,
    this.focusNode,
  });

  final ChatSession session;
  final bool selected;
  final VoidCallback onTap;
  final ValueChanged<Offset> onMenu;
  final FocusNode? focusNode;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final date = formatMessageSearchDate(session.lastActive);
    return Padding(
      padding: const EdgeInsets.only(bottom: PrismMetrics.sidebarRowSpacing),
      child: GestureDetector(
        onSecondaryTapDown: (details) => onMenu(details.globalPosition),
        behavior: HitTestBehavior.opaque,
        child: Semantics(
          button: true,
          selected: selected,
          label: tr(
            'sidebar.chat_row_semantics',
            args: {'title': session.displayTitle, 'date': date},
          ),
          child: PrismPressable(
            focusNode: focusNode,
            onPressed: onTap,
            builder: (context, hovered, focused) => AnimatedContainer(
              duration: PrismMetrics.fastTransition,
              curve: Curves.easeOut,
              padding: const EdgeInsets.symmetric(
                horizontal: PrismMetrics.sidebarRowHorizontalPadding,
                vertical: PrismMetrics.sidebarRowVerticalPadding,
              ),
              decoration: BoxDecoration(
                color: selected
                    ? accent.withValues(
                        alpha: PrismMetrics.sidebarRowSelectedFillOpacity,
                      )
                    : hovered
                    ? PrismColors.ink(alpha: PrismMetrics.rowHoverFillOpacity)
                    : Colors.transparent,
                borderRadius: BorderRadius.circular(
                  PrismMetrics.sidebarRowRadius,
                ),
                border: Border.all(
                  color: focused
                      ? accent.withValues(alpha: PrismMetrics.focusRingOpacity)
                      : selected
                      ? accent.withValues(
                          alpha: PrismMetrics.sidebarRowSelectedStrokeOpacity,
                        )
                      : Colors.transparent,
                ),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                spacing: PrismMetrics.sidebarRowInnerSpacing,
                children: [
                  Padding(
                    padding: const EdgeInsets.only(
                      top: PrismMetrics.sidebarRowDotTopPadding,
                    ),
                    child: Container(
                      width: PrismMetrics.sidebarRowDotSize,
                      height: PrismMetrics.sidebarRowDotSize,
                      decoration: BoxDecoration(
                        color: selected
                            ? accent
                            : const Color(PrismMetrics.sidebarRowIdleDot),
                        shape: BoxShape.circle,
                      ),
                    ),
                  ),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      spacing: PrismMetrics.sidebarRowTextSpacing,
                      children: [
                        PrismText(
                          session.displayTitle,
                          size: PrismMetrics.sidebarRowTitleSize,
                          weight: FontWeight.w500,
                          color: selected ? accent : PrismColors.text,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                        PrismText(
                          session.preview,
                          size: PrismMetrics.sidebarRowModeSize,
                          color: PrismColors.dim,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ],
                    ),
                  ),
                  Builder(
                    builder: (context) => SizedBox(
                      width: 18,
                      height: 18,
                      child: IconButton(
                        key: Key('session_menu_${session.id}'),
                        tooltip: tr('sidebar.chat_actions'),
                        padding: EdgeInsets.zero,
                        iconSize: 13,
                        splashRadius: 10,
                        onPressed: () {
                          final box = context.findRenderObject() as RenderBox?;
                          final origin = box == null
                              ? Offset.zero
                              : box.localToGlobal(
                                  Offset(box.size.width, box.size.height),
                                );
                          onMenu(origin);
                        },
                        icon: Icon(
                          Icons.more_horiz_rounded,
                          color: PrismColors.muted,
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// Views.swift:877–902: 32 pt row, icon 11 (14 pt slot), label 10.5.
class _SidebarAction extends StatelessWidget {
  const _SidebarAction({
    super.key,
    required this.icon,
    required this.label,
    required this.onTap,
  });

  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return _SidebarActionHover(
      accent: accent,
      icon: icon,
      label: label,
      onTap: onTap,
    );
  }
}

class _SidebarActionHover extends StatelessWidget {
  const _SidebarActionHover({
    required this.accent,
    required this.icon,
    required this.label,
    required this.onTap,
  });

  final Color accent;
  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      label: label,
      child: PrismPressable(
        onPressed: onTap,
        builder: (context, hovered, focused) {
          final foreground = hovered ? accent : PrismColors.muted;
          return AnimatedContainer(
            duration: PrismMetrics.fastTransition,
            curve: Curves.easeOut,
            height: PrismMetrics.sidebarActionHeight,
            padding: const EdgeInsets.symmetric(
              horizontal: PrismMetrics.sidebarActionHorizontalPadding,
            ),
            decoration: BoxDecoration(
              color: hovered
                  ? accent.withValues(
                      alpha: PrismMetrics.sidebarActionHoverOpacity,
                    )
                  : Colors.transparent,
              borderRadius: BorderRadius.circular(
                PrismMetrics.sidebarActionRadius,
              ),
              border: focused
                  ? Border.all(
                      color: accent.withValues(
                        alpha: PrismMetrics.focusRingOpacity,
                      ),
                    )
                  : null,
            ),
            child: Row(
              spacing: PrismMetrics.sidebarActionSpacing,
              children: [
                SizedBox(
                  width: PrismMetrics.sidebarActionIconWidth,
                  child: Icon(
                    icon,
                    size: PrismMetrics.sidebarActionIconSize,
                    color: foreground,
                  ),
                ),
                Flexible(
                  child: PrismText(
                    label,
                    size: PrismMetrics.sidebarActionTextSize,
                    color: foreground,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              ],
            ),
          );
        },
      ),
    );
  }
}
