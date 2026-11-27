import 'package:material_ui/material_ui.dart';

import '../../core/chat_controller.dart';
import '../../core/chat_export.dart';
import '../../i18n/prism_i18n.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import 'memory_section.dart';
import 'prism_controls.dart';
import 'prism_keyboard.dart';

/// Sections of the command center, in the reference order
/// (`PrismCommandCenterSectionID`, Views.swift:5676–5711).
enum PrismCommandCenterSection {
  sessions('sessions', Icons.schedule_rounded),
  actions('actions', Icons.bolt_rounded),
  memory('memory', Icons.psychology_rounded),
  system('system', Icons.waves_rounded),
  usage('usage', Icons.bar_chart_rounded);

  const PrismCommandCenterSection(this.id, this.icon);

  final String id;
  final IconData icon;

  String get title => tr('command.tab.$id');
}

/// Near-fullscreen command center window.
///
/// Mirrors `CommandCenterView` + `ControlCenterWindow` (Views.swift:5714–5759,
/// 3399–3527): 24 pt inset, 13 pt radius, 48 pt header, 235 pt navigation,
/// 40 pt content padding, 28 pt footer. Content is only what the client knows:
/// local sessions, real actions, the live core state, and explicit empty
/// explanations where no data is available.
class PrismCommandCenter extends StatefulWidget {
  const PrismCommandCenter({
    super.key,
    required this.controller,
    required this.onClose,
    required this.onNewChat,
    required this.onOpenSettings,
    required this.onOpenModels,
    this.searchFocusNode,
    this.exportSession,
  });

  final ChatController controller;
  final VoidCallback onClose;
  final VoidCallback onNewChat;
  final VoidCallback onOpenSettings;
  final VoidCallback onOpenModels;
  final FocusNode? searchFocusNode;

  /// Test seam for the real file export; production uses [ChatExport].
  final ChatExportRunner? exportSession;

  @override
  State<PrismCommandCenter> createState() => PrismCommandCenterState();
}

class PrismCommandCenterState extends State<PrismCommandCenter> {
  final TextEditingController _search = TextEditingController();
  final PrismKeyboardListController _navList = PrismKeyboardListController(
    debugLabel: 'command-nav',
  );
  final FocusScopeNode _scope = FocusScopeNode(
    debugLabel: 'command-center-scope',
    traversalEdgeBehavior: TraversalEdgeBehavior.closedLoop,
  );
  FocusNode? _ownedSearchFocus;

  PrismCommandCenterSection _section = PrismCommandCenterSection.sessions;
  String? _exportMessage;

  FocusNode get _searchFocus =>
      widget.searchFocusNode ?? (_ownedSearchFocus ??= FocusNode());

  @override
  void initState() {
    super.initState();
    _search.addListener(_onSearchChanged);
  }

  @override
  void dispose() {
    _search.removeListener(_onSearchChanged);
    _search.dispose();
    _navList.dispose();
    _scope.dispose();
    _ownedSearchFocus?.dispose();
    super.dispose();
  }

  void _onSearchChanged() {
    if (mounted) {
      setState(() {});
    }
  }

  /// Wired to ⌘K; the reference prints the hint in the header.
  void focusSearch() {
    _searchFocus.requestFocus();
  }

  void _selectSection(PrismCommandCenterSection section) {
    setState(() {
      _section = section;
      _search.clear();
      _exportMessage = null;
    });
  }

  bool _matchesSearch(String query) {
    if (query.isEmpty) {
      return true;
    }
    final value = query.toLowerCase();
    return switch (_section) {
      PrismCommandCenterSection.sessions => widget.controller.sessions.any(
        (session) => session.displayTitle.toLowerCase().contains(value),
      ),
      PrismCommandCenterSection.actions => tr(
        'command.keywords.actions',
      ).contains(value),
      PrismCommandCenterSection.memory => true,
      PrismCommandCenterSection.system => tr(
        'command.keywords.system',
      ).contains(value),
      PrismCommandCenterSection.usage => tr(
        'command.keywords.usage',
      ).contains(value),
    };
  }

  Future<void> _export([
    ChatExportFormat format = ChatExportFormat.markdown,
  ]) async {
    final session = widget.controller.activeSession;
    final result = await (widget.exportSession ?? ChatExport().exportSession)(
      session,
      format: format,
    );
    if (!mounted) {
      return;
    }
    setState(() {
      _exportMessage = result.isSaved
          ? tr(
              'command.saved',
              args: {'format': format.label, 'path': result.path},
            )
          : tr(
              'command.save_failed',
              args: {'error': result.error ?? tr('common.unknown_error')},
            );
    });
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: widget.controller,
      builder: (context, _) {
        final query = _search.text.trim();
        return Stack(
          children: [
            Positioned.fill(
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: widget.onClose,
                child: ColoredBox(
                  color: Colors.black.withValues(
                    alpha: PrismMetrics.commandCenterBarrierOpacity,
                  ),
                ),
              ),
            ),
            Positioned.fill(
              child: Padding(
                padding: const EdgeInsets.all(PrismMetrics.commandCenterInset),
                child: Material(
                  type: MaterialType.transparency,
                  child: _buildPanel(context, query),
                ),
              ),
            ),
          ],
        );
      },
    );
  }

  Widget _buildPanel(BuildContext context, String query) {
    return Semantics(
      scopesRoute: true,
      namesRoute: true,
      explicitChildNodes: true,
      label: tr('command.title'),
      child: FocusScope.withExternalFocusNode(
        focusScopeNode: _scope,
        child: Container(
          key: const Key('command_center_panel'),
          decoration: BoxDecoration(
            color: PrismColors.background,
            borderRadius: BorderRadius.circular(
              PrismMetrics.commandCenterRadius,
            ),
            border: Border.all(
              color: PrismColors.ink(
                alpha: PrismMetrics.commandCenterStrokeOpacity,
              ),
            ),
            boxShadow: [
              BoxShadow(
                color: Colors.black.withValues(
                  alpha: PrismMetrics.commandCenterShadowOpacity,
                ),
                blurRadius: PrismMetrics.commandCenterShadowRadius,
                offset: const Offset(
                  0,
                  PrismMetrics.commandCenterShadowOffsetY,
                ),
              ),
            ],
          ),
          clipBehavior: Clip.antiAlias,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              _buildHeader(),
              Expanded(
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    _buildNavigation(),
                    Container(width: 1, color: PrismColors.line),
                    Expanded(
                      child: ColoredBox(
                        color: PrismColors.background,
                        child: SingleChildScrollView(
                          padding: const EdgeInsets.fromLTRB(
                            PrismMetrics.commandCenterContentHorizontalPadding,
                            PrismMetrics.commandCenterContentTopPadding,
                            PrismMetrics.commandCenterContentHorizontalPadding,
                            PrismMetrics.commandCenterContentBottomPadding,
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            spacing: PrismMetrics.commandCenterContentSpacing,
                            children: [
                              _buildBreadcrumb(),
                              Column(
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                spacing:
                                    PrismMetrics.commandCenterSectionSpacing,
                                children: [
                                  Text(
                                    _section.title,
                                    key: const Key('command_center_heading'),
                                    style: prismTextStyle(
                                      size:
                                          PrismMetrics.commandCenterHeadingSize,
                                      weight: FontWeight.w600,
                                      letterSpacing: PrismMetrics
                                          .commandCenterHeadingTracking,
                                    ),
                                  ),
                                  Text(
                                    _sectionDescription(_section),
                                    style: prismTextStyle(
                                      size: PrismMetrics
                                          .commandCenterDescriptionSize,
                                      height: 1.35,
                                      color: PrismColors.muted,
                                    ),
                                  ),
                                  if (!_matchesSearch(query))
                                    Padding(
                                      padding: const EdgeInsets.symmetric(
                                        vertical: 20,
                                      ),
                                      child: Text(
                                        tr('settings.no_matches'),
                                        style: prismTextStyle(
                                          size: 10,
                                          color: PrismColors.muted,
                                        ),
                                      ),
                                    )
                                  else
                                    _buildContent(),
                                ],
                              ),
                            ],
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
              _buildFooter(),
            ],
          ),
        ),
      ),
    );
  }

  Widget _buildHeader() {
    return Container(
      height: PrismMetrics.commandCenterHeaderHeight,
      padding: const EdgeInsets.symmetric(
        horizontal: PrismMetrics.commandCenterHeaderHorizontalPadding,
      ),
      decoration: BoxDecoration(
        color: PrismColors.sidebar,
        border: Border(bottom: BorderSide(color: PrismColors.line)),
      ),
      child: Row(
        spacing: PrismMetrics.commandCenterHeaderSpacing,
        children: [
          Row(
            spacing: PrismMetrics.commandCenterBrandSpacing,
            children: [
              Text(
                '◇',
                style: prismTextStyle(
                  size: PrismMetrics.commandCenterGlyphSize,
                  color: PrismColors.brandInk,
                ),
              ),
              Text(
                tr('command.title'),
                style: prismTextStyle(
                  size: PrismMetrics.commandCenterTitleSize,
                  weight: FontWeight.w600,
                  color: PrismColors.headerText,
                ),
              ),
            ],
          ),
          const Spacer(),
          ListenableBuilder(
            listenable: _searchFocus,
            builder: (context, _) => AnimatedContainer(
              duration: PrismMetrics.fastTransition,
              width: PrismMetrics.commandCenterSearchWidth,
              height: PrismMetrics.commandCenterSearchHeight,
              padding: const EdgeInsets.symmetric(
                horizontal: PrismMetrics.commandCenterSearchHorizontalPadding,
              ),
              decoration: BoxDecoration(
                color: PrismColors.background,
                borderRadius: BorderRadius.circular(
                  PrismMetrics.commandCenterSearchHeight / 2,
                ),
                border: Border.all(
                  color: _searchFocus.hasFocus
                      ? Theme.of(context).colorScheme.primary
                            .withValues(alpha: 0.9)
                      : PrismColors.ink(
                          alpha: PrismMetrics.commandCenterSearchStrokeOpacity,
                        ),
                ),
              ),
              child: Row(
                spacing: PrismMetrics.commandCenterSearchSpacing,
                children: [
                  Icon(
                    Icons.search_rounded,
                    size: PrismMetrics.commandCenterSearchIconSize,
                    color: PrismColors.muted,
                  ),
                  Expanded(
                    child: Semantics(
                      textField: true,
                      label: tr('command.search_label'),
                      child: TextField(
                        key: const Key('command_center_search'),
                        controller: _search,
                        focusNode: _searchFocus,
                        autofocus: true,
                        cursorColor: Theme.of(context).colorScheme.primary,
                        style: prismTextStyle(
                          size: PrismMetrics.commandCenterSearchTextSize,
                        ),
                        decoration: InputDecoration(
                          isDense: true,
                          filled: false,
                          border: InputBorder.none,
                          enabledBorder: InputBorder.none,
                          focusedBorder: InputBorder.none,
                          contentPadding: EdgeInsets.zero,
                          hintText: tr('command.search_hint'),
                          hintStyle: prismTextStyle(
                            size: PrismMetrics.commandCenterSearchTextSize,
                            color: PrismColors.muted,
                          ),
                        ),
                      ),
                    ),
                  ),
                  Text(
                    '⌘K',
                    style: prismMonoStyle(
                      fontSize: PrismMetrics.commandCenterSearchShortcutSize,
                      color: PrismColors.dim,
                    ),
                  ),
                ],
              ),
            ),
          ),
          const Spacer(),
          _CloseButton(onTap: widget.onClose),
        ],
      ),
    );
  }

  Widget _buildNavigation() {
    final sections = PrismCommandCenterSection.values;
    _navList.sync(sections.length);
    return Container(
      width: PrismMetrics.commandCenterNavWidth,
      color: PrismColors.sidebar,
      padding: const EdgeInsets.fromLTRB(
        PrismMetrics.commandCenterNavOuterHorizontalPadding,
        PrismMetrics.commandCenterNavTopPadding,
        PrismMetrics.commandCenterNavOuterHorizontalPadding,
        0,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: PrismMetrics.commandCenterNavSpacing,
        children: [
          for (var index = 0; index < sections.length; index++)
            Focus(
              onKeyEvent: (node, event) =>
                  _navList.handleKeyEvent(index, event),
              child: _NavItem(
                section: sections[index],
                selected: sections[index] == _section,
                focusNode: _navList.nodeAt(index),
                onTap: () => _selectSection(sections[index]),
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildBreadcrumb() {
    return Row(
      spacing: PrismMetrics.commandCenterBreadcrumbSpacing,
      children: [
        Text(
          tr('command.title'),
          style: prismTextStyle(
            size: PrismMetrics.commandCenterBreadcrumbTextSize,
            weight: FontWeight.w500,
            color: PrismColors.muted,
          ),
        ),
        Text(
          '›',
          style: prismTextStyle(
            size: PrismMetrics.commandCenterBreadcrumbTextSize,
            weight: FontWeight.w500,
            color: PrismColors.dim,
          ),
        ),
        Text(
          _section.title,
          style: prismTextStyle(
            size: PrismMetrics.commandCenterBreadcrumbTextSize,
            weight: FontWeight.w500,
            color: PrismColors.brandInk,
          ),
        ),
      ],
    );
  }

  Widget _buildFooter() {
    return Container(
      height: PrismMetrics.commandCenterFooterHeight,
      padding: const EdgeInsets.symmetric(
        horizontal: PrismMetrics.commandCenterFooterHorizontalPadding,
      ),
      decoration: BoxDecoration(
        color: PrismColors.composerSurface,
        border: Border(top: BorderSide(color: PrismColors.line)),
      ),
      child: Row(
        children: [
          Expanded(
            child: Text(
              tr('command.core_state'),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: prismTextStyle(
                size: PrismMetrics.commandCenterFooterTextSize,
                color: PrismColors.dim,
              ),
            ),
          ),
          const SizedBox(width: 8),
          Flexible(
            child: Text(
              tr('command.no_demo'),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              textAlign: TextAlign.right,
              style: prismTextStyle(
                size: PrismMetrics.commandCenterFooterTextSize,
                color: PrismColors.dim,
              ),
            ),
          ),
        ],
      ),
    );
  }

  String _sectionDescription(PrismCommandCenterSection section) {
    return switch (section) {
      PrismCommandCenterSection.sessions => tr('command.section_desc.sessions'),
      PrismCommandCenterSection.actions => tr('command.section_desc.actions'),
      PrismCommandCenterSection.memory => tr('command.section_desc.memory'),
      PrismCommandCenterSection.system => tr('command.section_desc.system'),
      PrismCommandCenterSection.usage => tr('command.section_desc.usage'),
    };
  }

  Widget _buildContent() {
    return switch (_section) {
      PrismCommandCenterSection.sessions => _sessionsCard(),
      PrismCommandCenterSection.actions => _actionsCard(),
      PrismCommandCenterSection.memory => _memoryCard(),
      PrismCommandCenterSection.system => _systemCard(),
      PrismCommandCenterSection.usage => _usageCard(),
    };
  }

  Widget _sessionsCard() {
    final query = _search.text.trim().toLowerCase();
    final sessions = widget.controller.sessions
        .where((session) {
          return query.isEmpty ||
              session.displayTitle.toLowerCase().contains(query);
        })
        .toList(growable: false);
    return PrismControlCard(
      title: tr('command.sessions_card'),
      children: [
        for (final session in sessions)
          PrismControlRow(
            title: session.displayTitle,
            description: session.messages.isEmpty
                ? tr('command.empty_chat')
                : tr(
                    'command.message_count',
                    args: {'count': session.messages.length},
                  ),
            control: session.id == widget.controller.activeSession.id
                ? Icon(
                    Icons.check_circle_rounded,
                    size: 14,
                    color: Theme.of(context).colorScheme.primary,
                  )
                : PrismControlButton(
                    label: tr('command.open'),
                    onPressed: () {
                      widget.controller.selectChat(session.id);
                      widget.onClose();
                    },
                  ),
          ),
      ],
    );
  }

  Widget _actionsCard() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: [
        PrismControlCard(
          title: tr('command.quick_actions_card'),
          children: [
            PrismControlRow(
              title: tr('sidebar.new_chat'),
              description: tr('command.new_chat_desc'),
              control: PrismControlButton(
                label: tr('command.create'),
                prominent: true,
                onPressed: () {
                  widget.onNewChat();
                  widget.onClose();
                },
              ),
            ),
            PrismControlRow(
              title: tr('command.export_title'),
              description: tr('command.export_desc'),
              control: Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 6,
                children: [
                  PrismControlButton(
                    key: const Key('command_center_export_markdown'),
                    label: tr('command.export'),
                    prominent: true,
                    onPressed: () => _export(ChatExportFormat.markdown),
                  ),
                  PrismControlButton(
                    key: const Key('command_center_export_txt'),
                    label: 'TXT',
                    onPressed: () => _export(ChatExportFormat.txt),
                  ),
                  PrismControlButton(
                    key: const Key('command_center_export_json'),
                    label: 'JSON',
                    onPressed: () => _export(ChatExportFormat.json),
                  ),
                ],
              ),
            ),
            PrismControlRow(
              title: tr('settings.nav.models.title'),
              description: tr('command.models_desc'),
              control: PrismControlButton(
                label: tr('command.open'),
                onPressed: widget.onOpenModels,
              ),
            ),
            PrismControlRow(
              title: tr('sidebar.settings'),
              description: tr('command.settings_desc'),
              control: PrismControlButton(
                label: tr('command.open'),
                onPressed: widget.onOpenSettings,
              ),
            ),
          ],
        ),
        if (_exportMessage != null)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 13),
            child: Text(
              _exportMessage!,
              key: const Key('command_center_export_status'),
              style: prismTextStyle(
                size: 9,
                height: 1.35,
                color: _exportMessage!.startsWith(tr('command.saved_prefix'))
                    ? PrismColors.muted
                    : PrismColors.danger,
              ),
            ),
          ),
      ],
    );
  }

  Widget _memoryCard() {
    return PrismMemorySection(
      gateway: widget.controller.gateway,
      query: _search.text.trim(),
    );
  }

  Widget _systemCard() {
    final controller = widget.controller;
    final connected = controller.isConnected;
    final statusLabel = switch (controller.coreStatus) {
      CoreStatus.connected => tr('settings.status.connected'),
      CoreStatus.connecting => tr('header.connecting'),
      CoreStatus.disconnected => tr('settings.status.disconnected'),
    };
    final keyLabel = switch (controller.providerAuthenticated) {
      true => tr('common.present'),
      false => tr('common.absent'),
      null => tr('common.unchecked'),
    };
    final catalogLabel = controller.modelCount == null
        ? tr('command.core_not_reported')
        : '${controller.modelCount}';
    return PrismControlCard(
      title: tr('command.components_card'),
      children: [
        PrismControlRow(
          title: 'Prism Core / Gateway',
          description: statusLabel,
          control: Row(
            mainAxisSize: MainAxisSize.min,
            spacing: 6,
            children: [
              Container(
                width: PrismMetrics.connectionDotSize,
                height: PrismMetrics.connectionDotSize,
                decoration: BoxDecoration(
                  color: connected ? PrismColors.success : _warningTint,
                  shape: BoxShape.circle,
                ),
              ),
              Text(
                statusLabel,
                style: prismTextStyle(size: 9, color: PrismColors.muted),
              ),
            ],
          ),
        ),
        PrismControlRow(
          title: tr('settings.nav.models.title'),
          description: tr('command.model_route_desc'),
          control: Text(
            controller.modelLabel?.trim().isNotEmpty == true
                ? controller.modelLabel!
                : tr('common.not_reported_f'),
            style: prismTextStyle(size: 9, color: PrismColors.muted),
          ),
        ),
        PrismControlRow(
          title: tr('settings.providers.provider'),
          description: tr('command.provider_desc'),
          control: Text(
            controller.providerId?.trim().isNotEmpty == true
                ? controller.providerId!
                : tr('common.not_reported_m'),
            style: prismTextStyle(size: 9, color: PrismColors.muted),
          ),
        ),
        PrismControlRow(
          title: tr('command.key_title'),
          description: tr('command.key_desc'),
          control: Text(
            keyLabel,
            style: prismTextStyle(size: 9, color: PrismColors.muted),
          ),
        ),
        PrismControlRow(
          title: tr('settings.models.catalog_card'),
          description: tr('command.catalog_desc'),
          control: Text(
            catalogLabel,
            style: prismTextStyle(size: 10, weight: FontWeight.w600),
          ),
        ),
        PrismControlRow(
          title: tr('command.local_sessions'),
          description: tr('command.local_sessions_desc'),
          control: Text(
            '${controller.sessions.length}',
            style: prismTextStyle(
              size: 10,
              weight: FontWeight.w600,
              color: Theme.of(context).colorScheme.primary,
            ),
          ),
        ),
        if (controller.kernelSummary != null)
          PrismControlRow(
            title: tr('command.core_card'),
            description: tr('command.core_desc'),
            control: Text(
              controller.kernelSummary!,
              style: prismTextStyle(size: 9, color: PrismColors.muted),
            ),
          ),
      ],
    );
  }

  Widget _usageCard() {
    return PrismControlCard(
      title: tr('command.tokens_card'),
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
          child: Text(
            tr('command.tokens_note'),
            key: const Key('command_center_usage_empty'),
            style: prismTextStyle(
              size: 10,
              height: 1.45,
              color: PrismColors.muted,
            ),
          ),
        ),
      ],
    );
  }
}

/// Views.swift:6123 — `Color(hex: "#D4AE70")` for the not-connected dot.
const Color _warningTint = Color(0xFFD4AE70);

class _NavItem extends StatelessWidget {
  const _NavItem({
    required this.section,
    required this.selected,
    required this.onTap,
    this.focusNode,
  });

  final PrismCommandCenterSection section;
  final bool selected;
  final VoidCallback onTap;
  final FocusNode? focusNode;

  @override
  Widget build(BuildContext context) {
    final color = selected ? PrismColors.brandInk : PrismColors.muted;
    return Semantics(
      button: true,
      selected: selected,
      label: section.title,
      child: PrismPressable(
        key: Key('command_center_nav_${section.id}'),
        focusNode: focusNode,
        onPressed: onTap,
        builder: (context, hovered, focused) => AnimatedContainer(
          duration: PrismMetrics.fastTransition,
          height: PrismMetrics.commandCenterNavItemHeight,
          padding: const EdgeInsets.symmetric(
            horizontal: PrismMetrics.commandCenterNavHorizontalPadding,
          ),
          decoration: BoxDecoration(
            color: selected
                ? PrismColors.brandInk.withValues(
                    alpha: PrismMetrics.commandCenterNavSelectedFillOpacity,
                  )
                : Colors.transparent,
            borderRadius: BorderRadius.circular(
              PrismMetrics.commandCenterNavItemRadius,
            ),
            border: focused
                ? Border.all(
                    color: Theme.of(context).colorScheme.primary
                        .withValues(alpha: 0.9),
                    width: 1.2,
                  )
                : null,
          ),
          child: Row(
            spacing: PrismMetrics.commandCenterNavItemSpacing,
            children: [
              SizedBox(
                width: PrismMetrics.commandCenterNavIconWidth,
                child: Icon(
                  section.icon,
                  size: PrismMetrics.commandCenterNavIconSize,
                  color: color,
                ),
              ),
              Expanded(
                child: Text(
                  section.title,
                  style: prismTextStyle(
                    size: PrismMetrics.commandCenterNavTextSize,
                    color: color,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _CloseButton extends StatelessWidget {
  const _CloseButton({required this.onTap});

  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      label: tr('common.close'),
      child: PrismPressable(
        key: const Key('command_center_close'),
        onPressed: onTap,
        builder: (context, hovered, focused) => Container(
          width: PrismMetrics.commandCenterCloseSize,
          height: PrismMetrics.commandCenterCloseSize,
          foregroundDecoration: focused
              ? BoxDecoration(
                  borderRadius: BorderRadius.circular(4),
                  border: Border.all(
                    color: Theme.of(context).colorScheme.primary
                        .withValues(alpha: 0.9),
                    width: 1.2,
                  ),
                )
              : null,
          child: Icon(
            Icons.close_rounded,
            size: PrismMetrics.commandCenterCloseIconSize,
            color: hovered ? PrismColors.text : PrismColors.muted,
          ),
        ),
      ),
    );
  }
}

/// `ControlCard` — Views.swift:3585–3603.
class PrismControlCard extends StatelessWidget {
  const PrismControlCard({
    super.key,
    required this.title,
    required this.children,
  });

  final String title;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return Container(
      decoration: BoxDecoration(
        color: PrismColors.sidebar,
        borderRadius: BorderRadius.circular(PrismMetrics.controlCardRadius),
        border: Border.all(
          color: PrismColors.ink(alpha: PrismMetrics.controlCardStrokeOpacity),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(
              PrismMetrics.controlCardHeaderHorizontalPadding,
              PrismMetrics.controlCardHeaderTopPadding,
              PrismMetrics.controlCardHeaderHorizontalPadding,
              PrismMetrics.controlCardHeaderBottomPadding,
            ),
            child: Text(
              title,
              style: prismTextStyle(
                size: PrismMetrics.controlCardHeaderTextSize,
                weight: FontWeight.w600,
              ),
            ),
          ),
          ...children,
        ],
      ),
    );
  }
}

/// `ControlSettingRow` — Views.swift:3605–3629.
class PrismControlRow extends StatelessWidget {
  const PrismControlRow({
    super.key,
    required this.title,
    required this.description,
    required this.control,
  });

  final String title;
  final String description;
  final Widget control;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.symmetric(
            horizontal: PrismMetrics.controlRowHorizontalPadding,
            vertical: PrismMetrics.controlRowVerticalPadding,
          ),
          child: Row(
            spacing: PrismMetrics.controlRowSpacing,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  spacing: PrismMetrics.controlRowTextSpacing,
                  children: [
                    Text(
                      title,
                      style: prismTextStyle(
                        size: PrismMetrics.controlRowTitleSize,
                        weight: FontWeight.w500,
                      ),
                    ),
                    Text(
                      description,
                      style: prismTextStyle(
                        size: PrismMetrics.controlRowDescriptionSize,
                        height: 1.35,
                        color: PrismColors.dim,
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 8),
              control,
            ],
          ),
        ),
        Container(
          height: 1,
          margin: const EdgeInsets.symmetric(
            horizontal: PrismMetrics.controlRowHorizontalPadding,
          ),
          color: PrismColors.ink(alpha: PrismMetrics.controlRowDividerOpacity),
        ),
      ],
    );
  }
}

/// Small bordered / prominent button used by the control rows.
class PrismControlButton extends StatelessWidget {
  const PrismControlButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.prominent = false,
  });

  final String label;
  final VoidCallback? onPressed;
  final bool prominent;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final enabled = onPressed != null;
    return Semantics(
      button: true,
      enabled: enabled,
      child: PrismPressable(
        onPressed: onPressed,
        builder: (context, hovered, focused) => AnimatedContainer(
          duration: PrismMetrics.fastTransition,
          curve: Curves.easeOut,
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
          decoration: BoxDecoration(
            color: prominent
                ? (enabled
                      ? (hovered
                            ? Color.alphaBlend(
                                PrismColors.ink(alpha: 0.12),
                                accent,
                              )
                            : accent)
                      : accent.withValues(alpha: 0.4))
                : hovered && enabled
                ? PrismColors.ink(alpha: PrismMetrics.rowHoverFillOpacity)
                : Colors.transparent,
            borderRadius: BorderRadius.circular(5),
            border: prominent
                ? null
                : Border.all(
                    color: focused && enabled
                        ? accent.withValues(
                            alpha: PrismMetrics.focusRingOpacity,
                          )
                        : PrismColors.line,
                  ),
          ),
          child: Text(
            label,
            style: prismTextStyle(
              size: 10,
              weight: FontWeight.w500,
              color: prominent
                  ? Theme.of(context).colorScheme.onPrimary
                  : (enabled ? PrismColors.text : PrismColors.dim),
            ),
          ),
        ),
      ),
    );
  }
}
