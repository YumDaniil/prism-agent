import 'dart:async';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../../core/app_info.dart';
import '../../core/appearance.dart';
import '../../core/chat_controller.dart';
import '../../core/chat_layout.dart';
import '../../core/client_settings.dart';
import '../../core/gateway_client.dart';
import '../../core/global_hotkey.dart';
import '../../core/global_hotkey_controller.dart';
import '../../core/interface_scale.dart';
import '../../core/mode_catalog.dart';
import '../../core/mode_default_models.dart';
import '../../core/model_catalog.dart';
import '../../core/release_info.dart';
import '../../core/settings_controller.dart';
import '../../core/settings_presets.dart';
import '../../core/settings_search.dart';
import '../../core/skill_catalog.dart';
import '../../core/tool_catalog.dart';
import '../../i18n/prism_i18n.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import 'prism_controls.dart';
import 'prism_keyboard.dart';
import 'prism_skeleton.dart';

part 'settings_sections.dart';
part 'settings_sessions.dart';
part 'settings_tools.dart';
part 'settings_skills.dart';
part 'settings_about.dart';
part 'settings_core.dart';
part 'settings_mail.dart';
part 'settings_providers.dart';

/// The sections of the reference settings window plus «Навыки», a Flutter-only
/// section backed by `skills.manage` (the reference has no skill browser).
/// Order and titles follow `PrismSettingsSectionID` (Views.swift:3257–3396).
enum PrismSettingsSection {
  general('general', Icons.tune_rounded),
  sessions('sessions', Icons.schedule_rounded),
  messages('messages', Icons.chat_bubble_outline_rounded),
  mail('mail', Icons.mail_outline_rounded),
  appearance('appearance', Icons.contrast_rounded),
  modes('modes', Icons.grid_view_rounded),
  tools('tools', Icons.handyman_outlined),
  skills('skills', Icons.auto_awesome_outlined),
  providers('providers', Icons.key_rounded),
  models('models', Icons.memory_rounded),
  generation('generation', Icons.speed_rounded),
  costs('costs', Icons.payments_outlined),
  diagnostics('diagnostics', Icons.monitor_heart_outlined),
  shortcuts('shortcuts', Icons.keyboard_outlined),
  about('about', Icons.info_outline_rounded),
  core('core', Icons.waves_rounded);

  const PrismSettingsSection(this.id, this.icon);

  final String id;
  final IconData icon;

  /// Localized in the active interface language. Getters keep the call sites
  /// unchanged while the enum itself stays `const`.
  String get title => tr('settings.nav.$id.title');
  String get description => tr('settings.nav.$id.description');
  String get keywords => tr('settings.nav.$id.keywords');
}

/// The reference settings window.
///
/// Frame copied from `ControlCenterWindow` (Views.swift:3399–3527): a
/// near-fullscreen panel with a 24 pt inset, 13 pt radius, 48 pt header,
/// 235 pt section rail, 40/25/32 pt content padding, 18 pt gap before the
/// section block and a 28 pt footer. The SwiftUI version has no fixed window
/// size — it fills the workspace (`maxWidth/maxHeight: .infinity`), so this
/// widget does the same.
class PrismSettingsWindow extends StatefulWidget {
  const PrismSettingsWindow({
    super.key,
    required this.controller,
    required this.onClose,
    this.initialSection = PrismSettingsSection.general,
    this.releaseSource,
  });

  final ChatController controller;
  final VoidCallback onClose;
  final PrismSettingsSection initialSection;

  /// Tests inject a scripted release feed. Production leaves this null and the
  /// window reads the public GitHub endpoint through [PrismGitHubReleaseClient].
  final PrismReleaseSource? releaseSource;

  @override
  State<PrismSettingsWindow> createState() => _PrismSettingsWindowState();
}

class _PrismSettingsWindowState extends State<PrismSettingsWindow> {
  final TextEditingController _search = TextEditingController();
  final TextEditingController _keyInput = TextEditingController();
  final TextEditingController _maxStepsInput = TextEditingController();
  final TextEditingController _maxTokensInput = TextEditingController();
  final TextEditingController _notifyInput = TextEditingController();
  final TextEditingController _presetNameInput = TextEditingController();
  final TextEditingController _accentInput = TextEditingController();
  final TextEditingController _toolsSearch = TextEditingController();
  final TextEditingController _skillsSearch = TextEditingController();
  final TextEditingController _coreMethodsSearch = TextEditingController();
  final TextEditingController _usageLimitInput = TextEditingController();
  final FocusNode _usageLimitFocus = FocusNode(
    debugLabel: 'settings-usage-limit',
  );
  final Map<String, TextEditingController> _usageInputControllers =
      <String, TextEditingController>{};
  final Map<String, TextEditingController> _usageOutputControllers =
      <String, TextEditingController>{};
  final Set<String> _usageSavingPriceKeys = <String>{};
  final FocusNode _searchFocus = FocusNode(debugLabel: 'settings-search');
  final PrismKeyboardListController _navList = PrismKeyboardListController(
    debugLabel: 'settings-nav',
  );
  final PrismKeyboardListController _skillList = PrismKeyboardListController(
    debugLabel: 'settings-skill',
  );
  final FocusScopeNode _scope = FocusScopeNode(
    debugLabel: 'settings-scope',
    traversalEdgeBehavior: TraversalEdgeBehavior.closedLoop,
  );

  late final PrismSettingsController _settings;
  late final PrismToolsController _tools;
  late final PrismSkillCatalogController _skills;
  late PrismSettingsSection _section = widget.initialSection;
  bool _seeded = false;
  String? _selectedProviderId;
  String? _draftProvider;
  String? _draftModel;
  bool _allProvidersExpanded = true;
  bool _customEndpointExpanded = false;
  bool _providerFormOpen = true;
  String _draftReasoning = 'off';
  String? _keyStatus;
  String? _checkError;
  String? _modelStatus;
  String? _limitsStatus;
  String? _limitsError;

  /// «Генерация» writes immediately. These pending values keep the picked
  /// option on screen while the core round-trip runs; a failed save clears
  /// them, so the row falls back to the value the core actually holds.
  bool _generationPendingReasoning = false;
  String _generationReasoning = 'medium';
  bool _generationPendingTokens = false;
  int? _generationTokens;
  bool _generationPendingSteps = false;
  int? _generationSteps;
  String? _generationError;

  /// The last values read from the core. «Общие» compares its text drafts to
  /// these baselines, so a change made in «Генерация» reaches the free fields
  /// while an unsaved edit in «Общие» is never overwritten.
  int? _coreMaxSteps;
  int? _coreMaxTokens;
  String _coreReasoning = 'medium';
  double? _coreUsageLimit;
  bool _usageDraftsSeeded = false;
  String? _usageActionStatus;
  String? _usageActionError;
  String? _usagePricesActionError;
  String? _displayStatus;
  String? _generalStatus;
  String? _sessionStatus;
  String? _toolsStatus;
  String? _autoApproveStatus;
  bool _autoApproveFailed = false;
  bool _autoApproveBusy = false;
  String? _capabilitiesStatus;
  String? _capabilityError;
  String? _resetStatus;
  bool _capabilitiesLoading = false;
  String? _capabilityModeChoice;
  bool _mailEditing = false;
  String? _mailStatus;

  /// Rebuilds the mail form from the core's answer after save or refresh, so
  /// the write-only password draft cannot survive and the fields show exactly
  /// what the core stored.
  int _mailFormEpoch = 0;
  String? _diagnosticsStatus;

  /// «Список ошибок» opens by default and «Описание ошибок» stays folded, as in
  /// the reference (`diagnosticsErrorsExpanded = true`,
  /// `diagnosticsDescriptionsExpanded = false`).
  bool _diagnosticsErrorsExpanded = true;
  bool _diagnosticsKindsExpanded = false;

  /// The kind a tapped journal entry pointed at; its description stays
  /// highlighted until another entry or a collapse picks a new one.
  String? _diagnosticsSelectedCode;

  /// Anchors «Описание ошибок» so a tap on a record can scroll its explanation
  /// into view instead of highlighting a row far below a 200-entry list.
  final GlobalKey _diagnosticsKindsKey = GlobalKey();
  String? _diagnosticsCheckStatus;
  List<PrismSettingsPreset> _presets = const <PrismSettingsPreset>[];
  String? _presetStatus;

  // Appearance / Messages / Sessions drafts. Saved through
  // `prism.settings.set`, so the transcript and the next launch read the same
  // values; the sidebar launch switch is client-owned instead.
  double _fontSizeDraft = 13;
  bool _showToolMessages = true;
  bool _showTimestamps = true;
  bool _showLiveResponse = true;
  bool _compactMessages = false;
  bool _autoScroll = true;
  bool _showSidebarOnLaunch = true;
  bool _accentError = false;

  final Set<String> _expandedToolsets = <String>{};
  Map<String, dynamic>? _about;
  bool _aboutLoading = false;
  String? _aboutError;
  bool _aboutLoaded = false;

  /// GitHub release state. `_release` doubles as the cache for «Что нового»:
  /// one request serves both the version verdict and the notes window.
  late final PrismReleaseSource _releaseSource;
  PrismReleaseInfo? _release;
  Future<PrismReleaseInfo>? _releaseInFlight;
  bool _versionChecking = false;
  PrismReleaseCheck? _versionCheck;
  PrismReleaseFailureKind? _versionFailure;
  bool _notesOpen = false;
  bool _notesLoading = false;
  bool _notesExpanded = false;
  PrismReleaseFailureKind? _notesFailure;

  /// «Проверить» in the core card. `null` means no check has run yet, so the
  /// channel state owns the dot; a failed check keeps the red dot even while
  /// the reconnect loop reopens the socket.
  bool _coreChecking = false;
  bool? _coreCheckOk;
  int? _coreCheckMs;
  String? _coreCheckError;

  /// Inline verdict for the last recorded chord. Cleared when a recording
  /// starts and when a chord is accepted.
  String? _hotKeyDraftError;
  bool _toolsLoaded = false;
  bool _skillsLoaded = false;

  @override
  void initState() {
    super.initState();
    _settings = PrismSettingsController(
      gateway: widget.controller.gateway,
      onModelApplied: () {
        unawaited(widget.controller.refreshConfiguredModel());
      },
    )..addListener(_onSettingsChanged);
    _tools = PrismToolsController(gateway: widget.controller.gateway)
      ..addListener(_onToolsChanged);
    _skills = PrismSkillCatalogController(gateway: widget.controller.gateway)
      ..addListener(_onToolsChanged);
    _search.addListener(_onSearchChanged);
    _toolsSearch.addListener(_onSearchChanged);
    _skillsSearch.addListener(_onSkillsQueryChanged);
    _coreMethodsSearch.addListener(_onSearchChanged);
    PrismI18n.instance.addListener(_onLanguageChanged);
    widget.controller.hotKey.addListener(_onHotKeyChanged);
    // The sidebar switch is client-owned, so it is correct even before (or
    // without) a successful `prism.settings.get`.
    _showSidebarOnLaunch = widget.controller.showSidebarOnLaunch;
    _releaseSource = widget.releaseSource ?? PrismGitHubReleaseClient();
    if (_section == PrismSettingsSection.core &&
        !widget.controller.showPrismCoreSection) {
      _section = PrismSettingsSection.general;
    }
    _accentInput.text = widget.controller.accentHex;
    unawaited(_settings.load());
    unawaited(_loadPresets());
    if (_section == PrismSettingsSection.tools) {
      _toolsLoaded = true;
      unawaited(_tools.load());
      unawaited(widget.controller.loadModes());
      unawaited(widget.controller.refreshApprovalSettings());
    }
    if (_section == PrismSettingsSection.skills) {
      _skillsLoaded = true;
      unawaited(_skills.load());
    }
    if (_section == PrismSettingsSection.about) {
      _aboutLoaded = true;
      unawaited(_loadAbout());
    }
    _loadSectionData(_section);
  }

  /// Each data-backed section fetches on open, so a stale value is never shown
  /// after the core restarts or a profile changes.
  void _loadSectionData(PrismSettingsSection section) {
    switch (section) {
      case PrismSettingsSection.mail:
        unawaited(_settings.loadMail());
        break;
      case PrismSettingsSection.modes:
        unawaited(
          _settings.loadModes(modeId: widget.controller.selectedModeId),
        );
        unawaited(widget.controller.loadModeDefaultModels());
        break;
      case PrismSettingsSection.skills:
        if (!_skillsLoaded) {
          _skillsLoaded = true;
          unawaited(_skills.load());
        }
        break;
      case PrismSettingsSection.costs:
        unawaited(_reloadUsageSection());
        break;
      case PrismSettingsSection.diagnostics:
        unawaited(_settings.loadCoreInfo());
        unawaited(_settings.loadDiagnosticsErrors());
        break;
      case PrismSettingsSection.core:
        unawaited(_settings.loadCoreInfo());
        unawaited(_reloadCoreUsage());
        break;
      case PrismSettingsSection.shortcuts:
        // Re-read the runner so a chord another program claimed after launch
        // is never painted as working.
        unawaited(widget.controller.hotKey.refreshStatus());
        break;
      case _:
        break;
    }
  }

  @override
  void dispose() {
    widget.controller.hotKey.removeListener(_onHotKeyChanged);
    _settings
      ..removeListener(_onSettingsChanged)
      ..dispose();
    _tools
      ..removeListener(_onToolsChanged)
      ..dispose();
    _skills
      ..removeListener(_onToolsChanged)
      ..dispose();
    _search.dispose();
    _toolsSearch.dispose();
    _skillsSearch.dispose();
    _coreMethodsSearch.dispose();
    _usageLimitInput.dispose();
    _usageLimitFocus.dispose();
    for (final controller in _usageInputControllers.values) {
      controller.dispose();
    }
    for (final controller in _usageOutputControllers.values) {
      controller.dispose();
    }
    _usageInputControllers.clear();
    _usageOutputControllers.clear();
    _searchFocus.dispose();
    _navList.dispose();
    _skillList.dispose();
    _scope.dispose();
    _keyInput.dispose();
    _maxStepsInput.dispose();
    _maxTokensInput.dispose();
    _notifyInput.dispose();
    _presetNameInput.dispose();
    _accentInput.dispose();
    PrismI18n.instance.removeListener(_onLanguageChanged);
    super.dispose();
  }

  void _onLanguageChanged() {
    if (mounted) {
      setState(() {});
    }
  }

  void _onToolsChanged() {
    if (mounted) {
      setState(() {});
    }
  }

  void _onSearchChanged() {
    if (mounted) {
      setState(() {});
    }
  }

  /// Part-file extensions live outside the `State` subclass, so they cannot
  /// call the protected `setState` directly. This narrow helper keeps the
  /// state updates in one legal place.
  void _refresh(VoidCallback update) {
    if (mounted) {
      setState(update);
    }
  }

  void _onSettingsChanged() {
    if (!mounted) {
      return;
    }
    if (!_seeded && !_settings.loading) {
      _seedDrafts();
    }
    if (_seeded) {
      _syncGeneralDrafts();
    }
    if (_section == PrismSettingsSection.costs) {
      _syncUsageDrafts();
    }
    setState(() {});
  }

  /// Mirrors a value written by «Генерация» into the «Общие» drafts.
  ///
  /// Only a draft that still equals the previous core value is replaced: an
  /// unsaved edit in «Общие» belongs to the person and is never overwritten.
  void _syncGeneralDrafts() {
    final snapshot = _settings.snapshot;
    final steps = snapshot.settings.maxToolSteps;
    if (steps != _coreMaxSteps) {
      final clean =
          _maxStepsInput.text.trim() == (_coreMaxSteps?.toString() ?? '');
      _coreMaxSteps = steps;
      if (clean) {
        _maxStepsInput.text = steps?.toString() ?? '';
      }
    }
    final tokens = snapshot.settings.maxResponseTokens;
    if (tokens != _coreMaxTokens) {
      final clean =
          _maxTokensInput.text.trim() == (_coreMaxTokens?.toString() ?? '');
      _coreMaxTokens = tokens;
      if (clean) {
        _maxTokensInput.text = tokens?.toString() ?? '';
      }
    }
    final reasoning = snapshot.reasoningLevel;
    if (reasoning != _coreReasoning) {
      final clean = _draftReasoning == _coreReasoning;
      _coreReasoning = reasoning;
      if (clean) {
        _draftReasoning = reasoning;
      }
    }
  }

  void _seedDrafts() {
    final snapshot = _settings.snapshot;
    _seeded = true;
    _selectedProviderId = snapshot.provider.isNotEmpty
        ? snapshot.provider
        : (snapshot.providers.isNotEmpty ? snapshot.providers.first.id : null);
    _draftProvider = snapshot.provider.isNotEmpty
        ? snapshot.provider
        : (snapshot.providers.isNotEmpty ? snapshot.providers.first.id : null);
    _draftModel = snapshot.model;
    _draftReasoning = snapshot.reasoningLevel;
    _coreReasoning = snapshot.reasoningLevel;
    _coreMaxSteps = snapshot.settings.maxToolSteps;
    _coreMaxTokens = snapshot.settings.maxResponseTokens;
    _maxStepsInput.text = snapshot.settings.maxToolSteps?.toString() ?? '';
    _maxTokensInput.text =
        snapshot.settings.maxResponseTokens?.toString() ?? '';
    _notifyInput.text = snapshot.settings.notifyThresholdSeconds.toString();
    _fontSizeDraft = snapshot.settings.messageFontSize.toDouble();
    _showToolMessages = snapshot.settings.showToolMessages;
    _showTimestamps = snapshot.settings.showMessageTimestamps;
    _showLiveResponse = snapshot.settings.showLiveResponse;
    _compactMessages = snapshot.settings.compactMessages;
    _autoScroll = snapshot.settings.autoScrollToLatest;
    _showSidebarOnLaunch = widget.controller.showSidebarOnLaunch;
    _accentInput.text = widget.controller.accentHex;
  }

  Future<void> _loadPresets() async {
    final store = widget.controller.modeStore;
    final presets = store == null
        ? const <PrismSettingsPreset>[]
        : await PrismSettingsPresetsStore(store).load();
    if (!mounted) {
      return;
    }
    setState(() {
      _presets = presets;
    });
  }

  Future<void> _persistPresets(List<PrismSettingsPreset> presets) async {
    final store = widget.controller.modeStore;
    if (store == null) {
      return;
    }
    try {
      await PrismSettingsPresetsStore(store).save(presets);
    } on Exception {
      // The in-memory list stays usable; a failed write is retried on the next
      // save and never blocks the window.
    }
  }

  String get _query => _search.text.trim().toLowerCase();

  bool _matches(PrismSettingsSection section) {
    if (_query.isEmpty) {
      return true;
    }
    return section.title.toLowerCase().contains(_query) ||
        section.keywords.contains(_query) ||
        prismSettingsSectionHasHit(_query, section.id);
  }

  /// Parameter hits for the current query, in index order. A section listed in
  /// the navigation because of one of these must show the same hit on screen,
  /// otherwise the filter would claim a match the person cannot find.
  List<PrismSettingsSearchEntry> get _parameterHits =>
      prismSettingsHits(_query);

  List<PrismSettingsSection> get _visibleSections {
    final sections = PrismSettingsSection.values.where((section) {
      if (section == PrismSettingsSection.core &&
          !widget.controller.showPrismCoreSection) {
        return false;
      }
      return _matches(section);
    });
    return sections.toList(growable: false);
  }

  PrismProviderKey? _providerRow(String? id) {
    if (id == null) {
      return null;
    }
    for (final row in _settings.snapshot.providers) {
      if (row.id == id) {
        return row;
      }
    }
    return null;
  }

  /// The key row the «Добавить ключ» action opened. A pristine profile has no
  /// key rows, so `_formProviderId` names a provider and [_formProvider]
  /// describes it as an empty row: no key yet, writable through the catalog.
  String? _formProviderId;

  /// Whether the user pressed «Добавить ключ» on the not-configured card.
  bool _addKeyRequested = false;

  PrismProviderKey? _formProvider(String? id) {
    if (id == null) {
      return null;
    }
    final row = _providerRow(id);
    if (row != null) {
      return row;
    }
    for (final provider in _settings.catalog) {
      if (provider.id == id) {
        return PrismProviderKey(
          id: provider.id,
          label: provider.label,
          canSaveKey: true,
        );
      }
    }
    return null;
  }

  String _providerKeyLabel(String? id) {
    if (id == null) {
      return tr('common.not_selected');
    }
    // The active provider's verdict comes from the route — the same object the
    // header paints. The providers list is only a fallback for a provider that
    // is being inspected without being the active route.
    final route = _settings.snapshot.route;
    if (route.provider == id && route.authenticatedReported) {
      if (!route.authenticated) {
        return tr('common.absent');
      }
      return route.keyHint.isEmpty
          ? tr('common.present')
          : tr(
              'settings.providers.key_present_hint',
              args: {'hint': route.keyHint},
            );
    }
    final row = _providerRow(id);
    if (row == null) {
      return tr('common.not_selected');
    }
    if (!row.authenticated) {
      return tr('common.absent');
    }
    return row.keyHint.isEmpty
        ? tr('common.present')
        : tr(
            'settings.providers.key_present_hint',
            args: {'hint': row.keyHint},
          );
  }

  bool get _modelDirty {
    final snapshot = _settings.snapshot;
    return (_draftProvider ?? '') != snapshot.provider ||
        (_draftModel ?? '') != snapshot.model ||
        _draftReasoning != snapshot.reasoningLevel;
  }

  @override
  Widget build(BuildContext context) {
    final sections = _visibleSections;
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
              child: _buildPanel(sections),
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildPanel(List<PrismSettingsSection> sections) {
    return Semantics(
      scopesRoute: true,
      namesRoute: true,
      explicitChildNodes: true,
      label: tr('settings.title'),
      child: FocusScope.withExternalFocusNode(
        focusScopeNode: _scope,
        child: Container(
          key: const Key('settings_window'),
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
                    _buildNavigation(sections),
                    Container(width: 1, color: PrismColors.line),
                    Expanded(
                      child: ColoredBox(
                        color: PrismColors.background,
                        child: SingleChildScrollView(
                          key: const Key('settings_scroll'),
                          // A vertical scroll view hands its child the height it
                          // asks for but full width; still pin the column so a
                          // card can never shrink to its content.
                          child: SizedBox(
                            width: double.infinity,
                            child: Padding(
                              padding: const EdgeInsets.fromLTRB(
                                PrismMetrics
                                    .commandCenterContentHorizontalPadding,
                                PrismMetrics.commandCenterContentTopPadding,
                                PrismMetrics
                                    .commandCenterContentHorizontalPadding,
                                PrismMetrics.commandCenterContentBottomPadding,
                              ),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                spacing:
                                    PrismMetrics.commandCenterContentSpacing,
                                children: [
                                  _buildBreadcrumb(),
                                  Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.stretch,
                                    spacing: PrismMetrics
                                        .commandCenterSectionSpacing,
                                    children: [
                                      Text(
                                        _section.title,
                                        key: const Key('settings_heading'),
                                        style: prismTextStyle(
                                          size: PrismMetrics
                                              .commandCenterHeadingSize,
                                          weight: FontWeight.w600,
                                          letterSpacing: PrismMetrics
                                              .commandCenterHeadingTracking,
                                        ),
                                      ),
                                      Text(
                                        _section.description,
                                        key: const Key('settings_description'),
                                        style: prismTextStyle(
                                          size: PrismMetrics
                                              .commandCenterDescriptionSize,
                                          height: 1.35,
                                          color: PrismColors.muted,
                                        ),
                                      ),
                                      if (_query.isNotEmpty &&
                                          _parameterHits.isNotEmpty)
                                        _searchHitsCard(_parameterHits),
                                      if (!_matches(_section))
                                        _parameterHits.isEmpty
                                            ? Padding(
                                                padding:
                                                    const EdgeInsets.symmetric(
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
                                            : const SizedBox.shrink()
                                      else
                                        _buildContent(),
                                    ],
                                  ),
                                ],
                              ),
                            ),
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
      key: const Key('settings_header'),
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
                tr('settings.title'),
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
                      label: tr('settings.search_label'),
                      child: TextField(
                        key: const Key('settings_search'),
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
                          hintText: tr('settings.search_hint'),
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
          PrismSettingsCloseButton(onClose: widget.onClose),
        ],
      ),
    );
  }

  Widget _buildNavigation(List<PrismSettingsSection> sections) {
    _navList.sync(sections.length);
    return Container(
      key: const Key('settings_nav'),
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
              child: _SettingsNavItem(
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

  void _selectSection(PrismSettingsSection section) {
    setState(() {
      _section = section;
      _search.clear();
      _keyStatus = null;
      _checkError = null;
      _modelStatus = null;
      _limitsStatus = null;
      _limitsError = null;
      _displayStatus = null;
      _generalStatus = null;
      _sessionStatus = null;
      _toolsStatus = null;
      _autoApproveStatus = null;
      _autoApproveFailed = false;
      _capabilitiesStatus = null;
      _capabilityError = null;
      _resetStatus = null;
      _mailEditing = false;
      _mailStatus = null;
      _mailFormEpoch++;
      _diagnosticsStatus = null;
      _diagnosticsCheckStatus = null;
      _diagnosticsSelectedCode = null;
      _usageActionStatus = null;
      _usageActionError = null;
      _usagePricesActionError = null;
    });
    if (section == PrismSettingsSection.tools && !_toolsLoaded) {
      _toolsLoaded = true;
      unawaited(_tools.load());
    }
    if (section == PrismSettingsSection.tools) {
      unawaited(widget.controller.loadModes());
      unawaited(widget.controller.refreshApprovalSettings());
    }
    if (section == PrismSettingsSection.skills && !_skillsLoaded) {
      _skillsLoaded = true;
      unawaited(_skills.load());
    }
    if (section == PrismSettingsSection.about && !_aboutLoaded) {
      _aboutLoaded = true;
      unawaited(_loadAbout());
    }
    _loadSectionData(section);
  }

  Widget _buildBreadcrumb() {
    return Row(
      spacing: PrismMetrics.commandCenterBreadcrumbSpacing,
      children: [
        Text(
          tr('settings.title'),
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

  /// «Найдено по запросу»: the parameters that answer the search box, each one
  /// tap away from the section that paints it. The section title sits under the
  /// parameter name so a hit is never mistaken for a row of the open section.
  Widget _searchHitsCard(List<PrismSettingsSearchEntry> hits) {
    const limit = 8;
    final visible = hits.take(limit).toList(growable: false);
    return _SettingsCard(
      key: const Key('settings_search_results'),
      title: tr(
        'settings.search.results',
        args: {'query': _search.text.trim()},
      ),
      children: <Widget>[
        for (final entry in visible)
          _SettingsRow(
            key: Key('settings_search_hit_${entry.sectionId}_${entry.slug}'),
            title: entry.title,
            description: entry.sectionTitle,
            control: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                _SettingsButton(
                  key: Key(
                    'settings_search_open_${entry.sectionId}_${entry.slug}',
                  ),
                  label: tr('common.open'),
                  onPressed: () => _openSearchHit(entry),
                ),
              ],
            ),
          ),
        if (hits.length > limit)
          _SettingsNote(
            tr(
              'settings.search.more',
              args: {'count': '${hits.length - limit}'},
            ),
            key: const Key('settings_search_more'),
          ),
      ],
    );
  }

  void _openSearchHit(PrismSettingsSearchEntry entry) {
    for (final section in PrismSettingsSection.values) {
      if (section.id == entry.sectionId) {
        _selectSection(section);
        return;
      }
    }
  }

  Widget _buildFooter() {
    return Container(
      key: const Key('settings_footer'),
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
              tr('settings.footer_title'),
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
              _section == PrismSettingsSection.sessions
                  ? tr('settings.footer.sessions')
                  : _section == PrismSettingsSection.tools
                  ? tr('settings.footer.tools')
                  : _section == PrismSettingsSection.skills
                  ? tr('settings.footer.skills')
                  : _section == PrismSettingsSection.about
                  ? tr('settings.footer.about')
                  : _section == PrismSettingsSection.mail
                  ? tr('settings.footer.mail')
                  : _section == PrismSettingsSection.modes
                  ? tr('settings.footer.modes')
                  : _section == PrismSettingsSection.costs
                  ? tr('settings.footer.costs')
                  : _section == PrismSettingsSection.diagnostics
                  ? tr('settings.footer.diagnostics')
                  : _section == PrismSettingsSection.core
                  ? tr('settings.footer.core')
                  : tr('settings.footer.default'),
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

  Widget _buildContent() {
    // Sections that do not read profile settings keep working when
    // `prism.settings.get` fails (an older core, or a transient read error).
    final needsSettings = switch (_section) {
      PrismSettingsSection.general ||
      PrismSettingsSection.appearance ||
      PrismSettingsSection.messages ||
      PrismSettingsSection.providers ||
      PrismSettingsSection.models ||
      PrismSettingsSection.generation => true,
      _ => false,
    };
    if (needsSettings &&
        _section != PrismSettingsSection.providers &&
        _settings.loading &&
        !_seeded) {
      return Column(
        key: const Key('settings_loading'),
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: PrismMetrics.commandCenterContentSpacing,
        children: <Widget>[
          Padding(
            padding: EdgeInsets.only(left: 2, bottom: 2),
            child: Text(
              tr('settings.loading'),
              style: TextStyle(fontSize: 10, color: PrismColors.muted),
            ),
          ),
          PrismSkeletonCard(lines: 3),
          PrismSkeletonCard(lines: 4),
        ],
      );
    }
    if (needsSettings &&
        _section != PrismSettingsSection.providers &&
        _settings.loadError != null) {
      return _SettingsCard(
        title: tr('settings.unavailable'),
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
            child: Text(
              _settings.loadError!,
              key: const Key('settings_load_error'),
              style: prismTextStyle(
                size: 10,
                height: 1.45,
                color: PrismColors.danger,
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
            child: Align(
              alignment: Alignment.centerLeft,
              child: _SettingsButton(
                key: const Key('settings_load_retry'),
                label: tr('common.retry'),
                onPressed: _settings.loading ? null : _reloadSettings,
              ),
            ),
          ),
        ],
      );
    }
    return switch (_section) {
      PrismSettingsSection.general => _generalContent(),
      PrismSettingsSection.sessions => _sessionsContent(),
      PrismSettingsSection.messages => _messagesContent(),
      PrismSettingsSection.mail => _mailContent(),
      PrismSettingsSection.appearance => _appearanceContent(),
      PrismSettingsSection.modes => _modesContent(),
      PrismSettingsSection.tools => _toolsContent(),
      PrismSettingsSection.skills => _skillsContent(),
      PrismSettingsSection.providers => _providersContent(),
      PrismSettingsSection.models => _modelsContent(),
      PrismSettingsSection.generation => _generationContent(),
      PrismSettingsSection.costs => _costsContent(),
      PrismSettingsSection.diagnostics => _diagnosticsContent(),
      PrismSettingsSection.shortcuts => _shortcutsContent(),
      PrismSettingsSection.about => _aboutContent(),
      PrismSettingsSection.core => _coreContent(),
    };
  }

  Widget _generalContent() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: [
        _SettingsCard(
          title: tr('settings.general.language_card'),
          children: [
            _SettingsRow(
              title: tr('settings.general.language'),
              description: tr('settings.general.language_description'),
              control: _SettingsSelect<PrismLanguage>(
                key: const Key('settings_language_menu'),
                value: PrismI18n.instance.language,
                hint: tr('settings.general.language'),
                options: <({PrismLanguage value, String label})>[
                  (
                    value: PrismLanguage.russian,
                    label: tr('settings.general.language_ru'),
                  ),
                  (
                    value: PrismLanguage.english,
                    label: tr('settings.general.language_en'),
                  ),
                ],
                onChanged: (value) {
                  if (value != null) {
                    _setLanguage(value);
                  }
                },
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.general.behavior_card'),
          children: [
            _SettingsRow(
              title: tr('settings.general.default_mode'),
              description: tr('settings.general.default_mode_description'),
              control: _SettingsSelect<String>(
                key: const Key('settings_default_mode'),
                value: _defaultModeValue,
                hint: tr('settings.general.default_mode_hint'),
                options: <({String value, String label})>[
                  for (final mode in widget.controller.modes)
                    (
                      value: mode.id,
                      label: prismModeDisplayLabel(mode.id, mode.label),
                    ),
                ],
                onChanged: (value) {
                  if (value == null) {
                    return;
                  }
                  setState(() {});
                  unawaited(widget.controller.setDefaultMode(value));
                },
              ),
            ),
            _SettingsRow(
              title: tr('settings.general.refresh_sessions'),
              description: tr('settings.general.refresh_sessions_description'),
              control: _SettingsToggle(
                key: const Key('settings_refresh_sessions_launch'),
                value: widget.controller.refreshSessionsOnLaunch,
                label: tr('settings.general.refresh_sessions'),
                onChanged: (value) {
                  setState(() {});
                  unawaited(
                    widget.controller.setRefreshSessionsOnLaunch(value),
                  );
                },
              ),
            ),
            _SettingsRow(
              title: tr('settings.general.launch_command_center'),
              description: tr('settings.general.launch_command_center_desc'),
              control: _SettingsToggle(
                key: const Key('settings_launch_command_center'),
                value: _settings.snapshot.settings.launchOpenCommandCenter,
                label: tr('settings.general.launch_command_center'),
                enabled: !_settings.saving && _settings.loadError == null,
                onChanged: (value) =>
                    unawaited(_saveGeneralFlag(launchOpenCommandCenter: value)),
              ),
            ),
            _SettingsRow(
              title: tr('settings.general.refresh_catalog'),
              description: tr('settings.general.refresh_catalog_desc'),
              control: _SettingsToggle(
                key: const Key('settings_refresh_catalog_launch'),
                value: _settings.snapshot.settings.refreshCatalogOnLaunch,
                label: tr('settings.general.refresh_catalog'),
                enabled: !_settings.saving && _settings.loadError == null,
                onChanged: (value) =>
                    unawaited(_saveGeneralFlag(refreshCatalogOnLaunch: value)),
              ),
            ),
            if (_generalStatus != null)
              _SettingsNote(
                _generalStatus!,
                key: const Key('settings_general_status'),
                danger: true,
              ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.general.default_chat_card'),
          children: [
            _SettingsRow(
              title: tr('settings.general.default_model'),
              description: _defaultChatOptions.isEmpty
                  ? tr('settings.general.default_chat_empty')
                  : tr('settings.general.default_chat_description'),
              control: _SettingsSelect<({String provider, String model})>(
                key: const Key('settings_model_menu'),
                value: _defaultChatValue,
                hint: tr('settings.models.no_models'),
                options: _defaultChatOptions,
                onChanged: (value) {
                  if (value == null) {
                    return;
                  }
                  setState(() {
                    _draftProvider = value.provider;
                    _draftModel = value.model;
                    _modelStatus = null;
                  });
                },
              ),
            ),
            _SettingsRow(
              title: tr('settings.models.reasoning'),
              description: tr('settings.general.default_reasoning_description'),
              control: _SettingsSelect<String>(
                key: const Key('settings_reasoning_menu'),
                value: _draftReasoning,
                hint: tr('settings.models.reasoning_hint'),
                options: <({String value, String label})>[
                  for (final level in ChatController.reasoningLevels)
                    (value: level, label: _reasoningOptionLabel(level)),
                ],
                onChanged: (value) {
                  if (value == null) {
                    return;
                  }
                  setState(() {
                    _draftReasoning = value;
                    _modelStatus = null;
                  });
                },
              ),
            ),
            _SettingsRow(
              title: tr('settings.models.apply_card'),
              description:
                  _modelStatus ??
                  (_modelDirty
                      ? tr('settings.models.dirty')
                      : tr('settings.models.applied')),
              control: Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 6,
                children: [
                  _SettingsButton(
                    key: const Key('settings_reset_model'),
                    label: tr('settings.models.revert'),
                    onPressed: _modelDirty
                        ? () {
                            setState(() {
                              _draftProvider = _settings.snapshot.provider;
                              _draftModel = _settings.snapshot.model;
                              _draftReasoning =
                                  _settings.snapshot.reasoningLevel;
                              _modelStatus = null;
                            });
                          }
                        : null,
                  ),
                  _SettingsButton(
                    key: const Key('settings_apply_model'),
                    label: tr('settings.models.apply'),
                    prominent: true,
                    onPressed:
                        !_modelDirty ||
                            _draftProvider == null ||
                            _draftModel == null ||
                            _settings.saving
                        ? null
                        : _applyModel,
                  ),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(13, 0, 13, 12),
              child: Text(
                tr('settings.general.default_chat_note'),
                key: const Key('settings_default_chat_note'),
                style: prismTextStyle(
                  size: 9,
                  height: 1.4,
                  color: PrismColors.dim,
                ),
              ),
            ),
          ],
        ),
        _limitsCard(),
        _presetsCard(),
      ],
    );
  }

  String? get _defaultModeValue {
    final modes = widget.controller.modes;
    final value = widget.controller.defaultModeId;
    if (modes.isEmpty) {
      return null;
    }
    return modes.any((mode) => mode.id == value) ? value : null;
  }

  ({String provider, String model})? get _defaultChatValue {
    final provider = _draftProvider ?? '';
    final model = _draftModel ?? '';
    if (provider.isEmpty || model.isEmpty) {
      return null;
    }
    final value = (provider: provider, model: model);
    if (!_defaultChatOptions.any((option) => option.value == value)) {
      return null;
    }
    return value;
  }

  List<({({String provider, String model}) value, String label})>
  get _defaultChatOptions {
    final options =
        <({({String provider, String model}) value, String label})>[];
    final seen = <String>{};
    final providerCount = _settings.catalog
        .where((provider) => provider.models.isNotEmpty)
        .length;
    void add(String provider, String model, String modelLabel) {
      final key = '$provider\u0000$model';
      if (provider.isEmpty || model.isEmpty || !seen.add(key)) {
        return;
      }
      final providerLabel = _settings.providerLabel(provider);
      final label = providerCount > 1
          ? '$providerLabel · $modelLabel'
          : modelLabel;
      options.add((value: (provider: provider, model: model), label: label));
    }

    for (final provider in _settings.catalog) {
      for (final model in provider.models) {
        add(provider.id, model.id, model.label);
      }
    }
    final provider = _draftProvider ?? '';
    final model = _draftModel ?? '';
    if (provider.isNotEmpty && model.isNotEmpty) {
      add(provider, model, model);
    }
    return options;
  }

  /// Applies the language immediately (the notifier repaints the window) and
  /// writes it to the client state file, preserving the remembered mode.
  void _setLanguage(PrismLanguage language) {
    PrismI18n.instance.setLanguage(language);
    unawaited(widget.controller.rememberLanguage(language.code));
    setState(() {});
  }

  /// Writes one of the two startup switches the core profile owns.
  ///
  /// The snapshot is copied, never rebuilt: every other key travels back
  /// exactly as Core last answered it, so this card cannot reset a value that
  /// belongs to «Сообщения», «Расход» or another section.
  Future<void> _saveGeneralFlag({
    bool? launchOpenCommandCenter,
    bool? refreshCatalogOnLaunch,
  }) async {
    if (_settings.loadError != null) {
      return;
    }
    final settings = _settings.snapshot.settings.copyWith(
      launchOpenCommandCenter: launchOpenCommandCenter,
      refreshCatalogOnLaunch: refreshCatalogOnLaunch,
    );
    final error = await _settings.saveSettings(settings);
    if (!mounted) {
      return;
    }
    _refresh(() {
      _generalStatus = error == null
          ? null
          : tr('settings.general.save_failed', args: {'error': error});
    });
    if (error == null) {
      widget.controller.applyClientSettings(_settings.snapshot.settings);
    }
  }

  /// One provider row's verdict, worded exactly as the reference
  /// (`Views.swift:3918–3948`) but driven only by what Core reported:
  /// `authenticated` for the row and `route.provider` for the active one.
  String _providerRowStatus(PrismProviderKey row) {
    if (!row.authenticated) {
      return tr('settings.providers.status_no_key');
    }
    if (_settings.route.provider == row.id) {
      return tr('settings.providers.status_active_unverified');
    }
    return tr('settings.providers.status_key_saved');
  }

  Future<void> _reloadProviders() async {
    setState(() {
      _keyStatus = null;
      _checkError = null;
      _keyInput.clear();
    });
    await _settings.load();
    if (!mounted) {
      return;
    }
    setState(() {
      _seeded = true;
      _selectedProviderId = _settings.route.provider.isNotEmpty
          ? _settings.route.provider
          : (_settings.snapshot.providers.isNotEmpty
                ? _settings.snapshot.providers.first.id
                : null);
      _providerFormOpen = true;
    });
  }

  /// «Добавить ключ» from the not-configured card: the list has no rows to
  /// expand, so the key form of the first known provider opens in place.
  /// The order is the catalog the core reported first, then its own key
  /// rows; with neither, the card stays and says so.
  void _revealKeyForm() {
    final ids = <String>[
      for (final provider in _settings.catalog) provider.id,
      for (final provider in _settings.snapshot.providers) provider.id,
    ].where((id) => id.isNotEmpty).toSet().toList();
    setState(() {
      _addKeyRequested = true;
      _formProviderId = ids.isEmpty ? null : ids.first;
      _keyStatus = null;
      _checkError = null;
      _keyInput.clear();
    });
  }

  /// «Повторить» on the shared settings read (Общие, Внешний вид, Сообщения,
  /// Модели, Генерация). It re-reads the profile and the catalog through the
  /// same controller as the first attempt, then re-seeds every draft from the
  /// answer Core actually gave; a second failure keeps the card with the new
  /// message instead of pretending the retry worked.
  Future<void> _reloadSettings() async {
    await _settings.load();
    if (!mounted) {
      return;
    }
    if (_settings.loadError == null) {
      _seedDrafts();
    }
    _refresh(() {});
  }

  /// One line for a group the core reported nothing for.
  Widget _providersEmptyNote(String message) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
      child: Text(
        message,
        key: const Key('settings_providers_empty'),
        style: prismTextStyle(size: 10, height: 1.45, color: PrismColors.muted),
      ),
    );
  }

  Widget _providersContent() {
    final providers = _settings.snapshot.providers;
    final requested = _selectedProviderId;
    final selected = providers.any((provider) => provider.id == requested)
        ? requested
        : (providers.isNotEmpty ? providers.first.id : null);
    final loading = _settings.loading;
    final error = _settings.loadError;

    // Split providers into standard and custom endpoint groups.
    // Custom endpoint providers have id 'custom' (or label containing 'custom').
    // Deduplicate: if there are multiple custom providers, keep only the first.
    final customProviders = <PrismProviderKey>[];
    final standardProviders = <PrismProviderKey>[];
    for (final provider in providers) {
      final isCustom =
          provider.id == 'custom' ||
          provider.label.toLowerCase().contains('custom');
      if (isCustom) {
        if (customProviders.isEmpty) {
          customProviders.add(provider);
        }
        // Skip additional custom providers (deduplication).
      } else {
        standardProviders.add(provider);
      }
    }

    /// When both [providerList] and the whole answer are empty the core has no
    /// key rows at all (a pristine profile): the group renders the
    /// not-configured card and, once its «Добавить ключ» is pressed, the key
    /// form of the first catalog provider underneath.
    Widget buildProvidersBody(
      List<PrismProviderKey> providerList, {
      required String emptyMessage,
      bool modelProviders = true,
    }) {
      if (loading && providerList.isEmpty && providers.isEmpty) {
        return Padding(
          padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 8,
            children: <Widget>[
              Text(
                tr('settings.providers.loading'),
                key: const Key('settings_providers_loading'),
                style: prismTextStyle(
                  size: 9.5,
                  height: 1.35,
                  color: PrismColors.muted,
                ),
              ),
              const PrismSkeletonCard(lines: 3),
            ],
          ),
        );
      } else if (error != null && providerList.isEmpty && providers.isEmpty) {
        return Padding(
          padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 8,
            children: <Widget>[
              Text(
                tr('settings.providers.load_failed'),
                key: const Key('settings_providers_error'),
                style: prismTextStyle(
                  size: 9.5,
                  height: 1.35,
                  color: PrismColors.danger,
                ),
              ),
              Text(
                error,
                style: prismTextStyle(
                  size: 9,
                  height: 1.35,
                  color: PrismColors.dim,
                ),
              ),
              _SettingsButton(
                key: const Key('settings_providers_retry'),
                label: tr('common.retry'),
                onPressed: _reloadProviders,
              ),
            ],
          ),
        );
      } else if (providerList.isEmpty && providers.isEmpty) {
        // A core with a pristine profile: `provider_configured: false` and no
        // key rows at all. The first group (the model providers) says so in
        // words and offers the key form; the custom-endpoint group stays empty
        // instead of repeating the same card and button under itself.
        final Widget body;
        if (!modelProviders) {
          body = _providersEmptyNote(emptyMessage);
        } else {
          final catalogNames = <String>[
            for (final provider in _settings.catalog) provider.label,
          ].where((label) => !label.toLowerCase().contains('custom')).toList();
          final Widget? form = _addKeyRequested
              ? switch (_formProvider(_formProviderId)) {
                  final formProvider? => Padding(
                    padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
                    child: _ProviderRow(
                      provider: formProvider,
                      status: _providerRowStatus(formProvider),
                      selected: true,
                      expanded: true,
                      onTap: () {},
                      form: _ProviderKeyForm(
                        provider: formProvider,
                        keyLabel: _providerKeyLabel(formProvider.id),
                        canSave: formProvider.canSaveKey,
                        canCheck: formProvider.canCheck,
                        keyInput: _keyInput,
                        keyStatus: _keyStatus,
                        saving: _settings.saving,
                        checking: _settings.isCheckingKey(formProvider.id),
                        checkLabel:
                            _checkError ?? _keyCheckLabel(formProvider.id),
                        onSave: () => _saveKey(formProvider.id),
                        onCheck: () => _checkKey(formProvider.id),
                        onKeyChanged: () => setState(() {}),
                      ),
                    ),
                  ),
                  null => Padding(
                    padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
                    child: Text(
                      tr('settings.providers.not_configured_none'),
                      key: const Key('settings_providers_add_key_unavailable'),
                      style: prismTextStyle(
                        size: 9.5,
                        height: 1.4,
                        color: PrismColors.muted,
                      ),
                    ),
                  ),
                }
              : null;
          body = Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: <Widget>[
              _ProvidersNotConfigured(
                key: const Key('settings_providers_not_configured'),
                availableProviders: catalogNames,
                revealForm: _revealKeyForm,
              ),
              // 0.1.11.2 keeps the old empty-state key as well: the settings
              // resilience suite drives every section with an honest `{}` and
              // still looks this line up by the key it has always used.
              _providersEmptyNote(tr('settings.providers.not_configured_desc')),
              ?form,
            ],
          );
        }
        return body;
      } else if (providerList.isEmpty) {
        return _providersEmptyNote(emptyMessage);
      } else {
        return Padding(
          padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 6,
            children: <Widget>[
              for (final provider in providerList)
                _ProviderRow(
                  provider: provider,
                  status: _providerRowStatus(provider),
                  selected: provider.id == selected,
                  expanded: provider.id == selected && _providerFormOpen,
                  onTap: () {
                    setState(() {
                      if (_selectedProviderId == provider.id) {
                        _providerFormOpen = !_providerFormOpen;
                        return;
                      }
                      _selectedProviderId = provider.id;
                      _providerFormOpen = true;
                      _keyStatus = null;
                      _checkError = null;
                      _keyInput.clear();
                    });
                  },
                  form: _ProviderKeyForm(
                    provider: provider,
                    keyLabel: _providerKeyLabel(provider.id),
                    canSave: provider.canSaveKey,
                    canCheck: provider.canCheck,
                    keyInput: _keyInput,
                    keyStatus: _keyStatus,
                    saving: _settings.saving,
                    checking: _settings.isCheckingKey(provider.id),
                    checkLabel: _checkError ?? _keyCheckLabel(provider.id),
                    onSave: () => _saveKey(provider.id),
                    onCheck: () => _checkKey(provider.id),
                    onKeyChanged: () => setState(() {}),
                  ),
                ),
            ],
          ),
        );
      }
    }

    final allProvidersBody = buildProvidersBody(
      standardProviders,
      emptyMessage: tr('settings.providers.empty'),
    );
    final customEndpointBody = buildProvidersBody(
      customProviders,
      emptyMessage: tr('settings.providers.custom_endpoint_desc'),
      modelProviders: false,
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: <Widget>[
        _ProvidersCard(
          expanded: _allProvidersExpanded,
          onToggleExpanded: () {
            setState(() {
              _allProvidersExpanded = !_allProvidersExpanded;
            });
          },
          titleOverride: tr('settings.providers.all_providers'),
          descriptionOverride: tr('settings.providers.all_providers_desc'),
          children: <Widget>[allProvidersBody],
        ),
        if (customProviders.isNotEmpty)
          _ProvidersCard(
            expanded: _customEndpointExpanded,
            onToggleExpanded: () {
              setState(() {
                _customEndpointExpanded = !_customEndpointExpanded;
              });
            },
            titleOverride: tr('settings.providers.custom_endpoint'),
            descriptionOverride: tr('settings.providers.custom_endpoint_desc'),
            children: <Widget>[customEndpointBody],
          ),
      ],
    );
  }

  Future<void> _saveKey(String? providerId) async {
    if (providerId == null) {
      return;
    }
    final error = await _settings.saveKey(providerId, _keyInput.text);
    if (!mounted) {
      return;
    }
    if (error == null) {
      _keyInput.clear();
      _checkError = null;
      _settings.clearKeyCheck(providerId);
      final route = _settings.route;
      if (route.provider.isNotEmpty) {
        _selectedProviderId = route.provider;
        _draftProvider = route.provider;
        _draftModel = route.model;
      }
    }
    setState(() {
      _keyStatus = error ?? tr('settings.providers.key_saved');
    });
    if (error == null) {
      unawaited(widget.controller.refreshConfiguredModel());
    }
  }

  String _keyCheckLabel(String? providerId) {
    final check = _settings.keyCheck(providerId ?? '');
    if (check == null) {
      return tr('settings.providers.check_desc');
    }
    return switch (check.status) {
      'ok' => tr('settings.providers.check_ok', args: {'count': check.models}),
      'no_key' => tr('settings.providers.check_no_key'),
      'unauthorized' => tr('settings.providers.check_unauthorized'),
      'empty' => tr('settings.providers.check_empty'),
      'unsupported' => tr('settings.providers.check_unsupported'),
      _ => tr('settings.providers.check_unreachable'),
    };
  }

  Future<void> _checkKey(String? providerId) async {
    if (providerId == null) {
      return;
    }
    final error = await _settings.checkKey(providerId);
    if (!mounted) {
      return;
    }
    setState(() {
      _checkError = error;
    });
  }

  Widget _modelsContent() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: [
        _SettingsCard(
          title: tr('settings.models.route_card'),
          children: [
            _SettingsRow(
              title: tr('settings.models.provider'),
              description: tr('settings.models.route_provider_desc'),
              control: Text(
                _settings.snapshot.provider.isEmpty
                    ? tr('common.not_reported_m')
                    : _settings.snapshot.provider,
                style: prismTextStyle(size: 9, color: PrismColors.muted),
              ),
            ),
            _SettingsRow(
              title: tr('settings.models.model'),
              description: tr('settings.models.route_model_desc'),
              control: Text(
                _settings.snapshot.model.isEmpty
                    ? tr('common.not_reported_f')
                    : _settings.snapshot.model,
                style: prismTextStyle(size: 9, color: PrismColors.muted),
              ),
            ),
            _SettingsRow(
              title: tr('settings.models.reasoning'),
              description: tr('settings.models.route_level_desc'),
              control: Text(
                _reasoningLabel(_settings.snapshot.reasoningLevel),
                style: prismTextStyle(size: 9, color: PrismColors.muted),
              ),
            ),
          ],
        ),
        if (_settings.catalogError != null)
          _SettingsCard(
            title: tr('settings.models.catalog_card'),
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
                child: Text(
                  _settings.catalogError!,
                  key: const Key('settings_catalog_error'),
                  style: prismTextStyle(
                    size: 10,
                    height: 1.45,
                    color: PrismColors.danger,
                  ),
                ),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: _SettingsButton(
                    key: const Key('settings_catalog_retry'),
                    label: tr('common.retry'),
                    onPressed: () => unawaited(_settings.refreshCatalog()),
                  ),
                ),
              ),
            ],
          )
        else if (_settings.catalog.isEmpty)
          _SettingsCard(
            title: tr('settings.models.catalog_card'),
            children: [
              _SettingsNote(
                tr('settings.models.catalog_empty'),
                key: const Key('settings_catalog_empty'),
              ),
            ],
          ),
      ],
    );
  }

  Future<void> _applyModel() async {
    final provider = _draftProvider;
    final model = _draftModel;
    if (provider == null || model == null) {
      return;
    }
    final error = await _settings.applyDefaultModel(
      provider: provider,
      model: model,
      reasoningLevel: _draftReasoning,
    );
    if (error == null) {
      await widget.controller.setDefaultChatReasoning(_draftReasoning);
    }
    if (!mounted) {
      return;
    }
    setState(() {
      _modelStatus = error ?? tr('settings.models.applied_status');
    });
  }

  Widget _limitsCard() {
    return _SettingsCard(
      title: tr('settings.limits.card'),
      children: [
        _SettingsRow(
          title: tr('settings.limits.max_steps'),
          description: tr('settings.limits.max_steps_desc'),
          control: Row(
            mainAxisSize: MainAxisSize.min,
            spacing: 6,
            children: [
              SizedBox(
                width: 100,
                child: _SettingsTextField(
                  key: const Key('settings_max_steps'),
                  controller: _maxStepsInput,
                  hint: tr('settings.limits.no_limit'),
                  numeric: true,
                ),
              ),
              _SettingsButton(
                key: const Key('settings_reset_max_steps'),
                label: tr('settings.limits.reset'),
                onPressed: () => _resetLimit(steps: true),
              ),
            ],
          ),
        ),
        _SettingsRow(
          title: tr('settings.limits.max_tokens'),
          description: tr('settings.limits.max_tokens_desc'),
          control: Row(
            mainAxisSize: MainAxisSize.min,
            spacing: 6,
            children: [
              SizedBox(
                width: 100,
                child: _SettingsTextField(
                  key: const Key('settings_max_tokens'),
                  controller: _maxTokensInput,
                  hint: tr('settings.limits.no_limit'),
                  numeric: true,
                ),
              ),
              _SettingsButton(
                key: const Key('settings_reset_max_tokens'),
                label: tr('settings.limits.reset'),
                onPressed: () => _resetLimit(steps: false),
              ),
            ],
          ),
        ),
        _SettingsRow(
          title: tr('settings.limits.notify_threshold'),
          description: tr('settings.limits.notify_threshold_desc'),
          control: SizedBox(
            width: 120,
            child: _SettingsTextField(
              key: const Key('settings_notify_threshold'),
              controller: _notifyInput,
              hint: tr('settings.limits.seconds'),
              numeric: true,
            ),
          ),
        ),
        if (_limitsError != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 0),
            child: Text(
              _limitsError!,
              key: const Key('settings_limits_error'),
              style: prismTextStyle(
                size: 9,
                height: 1.4,
                color: PrismColors.danger,
              ),
            ),
          ),
        _SettingsRow(
          title: tr('settings.general.saving'),
          description: _limitsStatus ?? tr('settings.limits.pending'),
          control: _SettingsButton(
            key: const Key('settings_save_limits'),
            label: tr('common.save'),
            prominent: true,
            onPressed: _settings.saving ? null : _saveLimits,
          ),
        ),
      ],
    );
  }

  Widget _presetsCard() {
    return _SettingsCard(
      title: tr('settings.general.presets_card'),
      children: [
        _SettingsRow(
          title: tr('settings.general.preset_name'),
          description: tr('settings.general.preset_description'),
          control: Row(
            mainAxisSize: MainAxisSize.min,
            spacing: 6,
            children: [
              SizedBox(
                width: 180,
                child: _SettingsTextField(
                  key: const Key('settings_preset_name'),
                  controller: _presetNameInput,
                  hint: tr('settings.general.preset_hint'),
                  onChanged: (_) => setState(() {}),
                ),
              ),
              _SettingsButton(
                key: const Key('settings_preset_save'),
                label: tr('settings.general.preset_save'),
                prominent: true,
                onPressed: _presetNameInput.text.trim().isEmpty
                    ? null
                    : _savePreset,
              ),
            ],
          ),
        ),
        if (_presets.isEmpty)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 2, 13, 12),
            child: Text(
              tr('settings.general.presets_empty'),
              key: const Key('settings_presets_empty'),
              style: prismTextStyle(
                size: 9,
                height: 1.4,
                color: PrismColors.muted,
              ),
            ),
          )
        else
          for (final preset in _presets)
            _SettingsRow(
              title: preset.name,
              description: _presetSummary(preset),
              control: Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 6,
                children: [
                  _SettingsButton(
                    key: Key('settings_preset_apply_${preset.id}'),
                    label: tr('settings.general.preset_apply'),
                    onPressed: () => _applyPreset(preset),
                  ),
                  _SettingsButton(
                    key: Key('settings_preset_delete_${preset.id}'),
                    label: tr('settings.general.preset_delete'),
                    danger: true,
                    onPressed: () => _deletePreset(preset),
                  ),
                ],
              ),
            ),
        if (_presetStatus != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 12),
            child: Text(
              _presetStatus!,
              key: const Key('settings_preset_status'),
              style: prismTextStyle(
                size: 9,
                height: 1.4,
                color: PrismColors.muted,
              ),
            ),
          ),
      ],
    );
  }

  String _presetSummary(PrismSettingsPreset preset) {
    final parts = <String>[];
    if (preset.hasModel) {
      parts.add(
        '${_settings.providerLabel(preset.provider)} · ${preset.model}',
      );
    } else {
      parts.add(tr('settings.general.preset_no_model'));
    }
    parts.add(_reasoningOptionLabel(preset.reasoningLevel));
    if (preset.maxToolSteps != null) {
      parts.add('${tr('settings.limits.steps_short')}: ${preset.maxToolSteps}');
    }
    if (preset.maxResponseTokens != null) {
      parts.add(
        '${tr('settings.limits.tokens_short')}: ${preset.maxResponseTokens}',
      );
    }
    return parts.join(' · ');
  }

  Future<void> _savePreset() async {
    final name = _presetNameInput.text.trim();
    if (name.isEmpty) {
      setState(() {
        _presetStatus = tr('settings.general.preset_name_required');
      });
      return;
    }
    final steps = _parseOptional(
      _maxStepsInput.text,
      minimum: 1,
      maximum: 100,
      label: tr('settings.limits.steps_short'),
    );
    final tokens = _parseOptional(
      _maxTokensInput.text,
      minimum: 128,
      maximum: 32768,
      label: tr('settings.limits.tokens_short'),
    );
    if (steps.error != null || tokens.error != null) {
      setState(() {
        _presetStatus = <String?>[
          steps.error,
          tokens.error,
        ].whereType<String>().join(' ');
      });
      return;
    }
    final preset = PrismSettingsPreset.create(
      name: name,
      provider: _draftProvider ?? '',
      model: _draftModel ?? '',
      reasoningLevel: _draftReasoning,
      maxToolSteps: steps.value,
      maxResponseTokens: tokens.value,
    );
    final next = <PrismSettingsPreset>[..._presets, preset];
    _presetNameInput.clear();
    setState(() {
      _presets = List<PrismSettingsPreset>.unmodifiable(next);
      _presetStatus = tr('settings.general.preset_saved', args: {'name': name});
    });
    unawaited(_persistPresets(next));
  }

  Future<void> _applyPreset(PrismSettingsPreset preset) async {
    String? error;
    if (preset.hasModel) {
      error = await _settings.applyDefaultModel(
        provider: preset.provider,
        model: preset.model,
        reasoningLevel: preset.reasoningLevel,
      );
    }
    // A preset may carry only a reasoning level (no model); applying it must
    // still persist that level for new chats.
    if (error == null) {
      await widget.controller.setDefaultChatReasoning(preset.reasoningLevel);
    }
    final limitError = await _settings.saveSettings(
      _settings.snapshot.settings.copyWith(
        maxToolSteps: preset.maxToolSteps,
        clearMaxToolSteps: preset.maxToolSteps == null,
        maxResponseTokens: preset.maxResponseTokens,
        clearMaxResponseTokens: preset.maxResponseTokens == null,
      ),
    );
    if (!mounted) {
      return;
    }
    if (error == null && limitError == null) {
      widget.controller.applyClientSettings(_settings.snapshot.settings);
      _maxStepsInput.text = preset.maxToolSteps?.toString() ?? '';
      _maxTokensInput.text = preset.maxResponseTokens?.toString() ?? '';
      _draftProvider = preset.hasModel ? preset.provider : _draftProvider;
      _draftModel = preset.hasModel ? preset.model : _draftModel;
      _draftReasoning = preset.reasoningLevel;
      _modelStatus = null;
    }
    setState(() {
      _presetStatus =
          error ??
          limitError ??
          tr('settings.general.preset_applied', args: {'name': preset.name});
    });
  }

  Future<void> _deletePreset(PrismSettingsPreset preset) async {
    final next = <PrismSettingsPreset>[
      for (final item in _presets)
        if (item.id != preset.id) item,
    ];
    setState(() {
      _presets = List<PrismSettingsPreset>.unmodifiable(next);
      _presetStatus = tr(
        'settings.general.preset_deleted',
        args: {'name': preset.name},
      );
    });
    unawaited(_persistPresets(next));
  }

  Widget _generationContent() {
    final settings = _settings.snapshot.settings;
    final reasoning = _generationPendingReasoning
        ? _generationReasoning
        : _normalizedReasoning(_settings.snapshot.reasoningLevel);
    final tokens = _generationPendingTokens
        ? _generationTokens
        : settings.maxResponseTokens;
    final steps = _generationPendingSteps
        ? _generationSteps
        : settings.maxToolSteps;
    final busy = _settings.saving;
    return _SettingsCard(
      title: tr('settings.generation.card'),
      children: [
        _SettingsRow(
          title: tr('settings.generation.reasoning'),
          description: tr('settings.generation.reasoning_desc'),
          control: _SettingsSelect<String>(
            key: const Key('settings_generation_reasoning'),
            value: reasoning,
            hint: tr('settings.models.reasoning_hint'),
            enabled: !busy,
            options: <({String value, String label})>[
              for (final level in ChatController.reasoningLevels)
                (value: level, label: _reasoningOptionLabel(level)),
            ],
            onChanged: (value) {
              if (value != null && value != reasoning) {
                unawaited(_saveGenerationReasoning(value));
              }
            },
          ),
        ),
        _SettingsRow(
          title: tr('settings.generation.max_tokens'),
          description: tr('settings.generation.max_tokens_desc'),
          control: _SettingsSelect<int>(
            key: const Key('settings_generation_max_tokens'),
            value: tokens ?? 0,
            hint: tokens == null
                ? tr('settings.generation.no_limit')
                : _countLabel(tokens),
            enabled: !busy,
            options: <({int value, String label})>[
              (value: 0, label: tr('settings.generation.no_limit')),
              for (final count in _responseTokenChoices)
                (value: count, label: _countLabel(count)),
            ],
            onChanged: (value) {
              if (value != null && value != (tokens ?? 0)) {
                unawaited(
                  _saveGenerationLimit(
                    steps: false,
                    value: value == 0 ? null : value,
                  ),
                );
              }
            },
          ),
        ),
        _SettingsRow(
          title: tr('settings.generation.max_steps'),
          description: tr('settings.generation.max_steps_desc'),
          control: _SettingsSelect<int>(
            key: const Key('settings_generation_max_steps'),
            value: steps ?? 0,
            hint: steps == null
                ? tr('settings.generation.no_limit')
                : _countLabel(steps),
            enabled: !busy,
            options: <({int value, String label})>[
              (value: 0, label: tr('settings.generation.no_limit')),
              for (final count in _toolStepChoices)
                (value: count, label: _countLabel(count)),
            ],
            onChanged: (value) {
              if (value != null && value != (steps ?? 0)) {
                unawaited(
                  _saveGenerationLimit(
                    steps: true,
                    value: value == 0 ? null : value,
                  ),
                );
              }
            },
          ),
        ),
        if (_generationError != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
            child: Text(
              _generationError!,
              key: const Key('settings_generation_error'),
              style: prismTextStyle(
                size: 9,
                height: 1.4,
                color: PrismColors.danger,
              ),
            ),
          ),
      ],
    );
  }

  static const List<int> _responseTokenChoices = <int>[
    128,
    256,
    512,
    1024,
    2048,
    4096,
    8192,
    16384,
    32768,
  ];

  static const List<int> _toolStepChoices = <int>[1, 2, 4, 8, 16, 32, 64, 100];

  /// Groups a count the way the reference menu does: «1 024», «32 768».
  static String _countLabel(int value) {
    final digits = value.toString();
    final buffer = StringBuffer();
    for (var index = 0; index < digits.length; index++) {
      if (index > 0 && (digits.length - index) % 3 == 0) {
        buffer.write(' ');
      }
      buffer.write(digits[index]);
    }
    return buffer.toString();
  }

  static String _normalizedReasoning(String raw) {
    final level = raw.trim().toLowerCase();
    if (level == 'ultra') {
      return 'max';
    }
    return ChatController.reasoningLevels.contains(level) ? level : 'medium';
  }

  /// Saves the reasoning level the moment it is picked. The pending value is
  /// cleared on both outcomes: success reads the answer back, and a failure
  /// shows the core's error while the row returns to the stored level.
  Future<void> _saveGenerationReasoning(String level) async {
    final normalized = _normalizedReasoning(level);
    if (normalized == _settings.snapshot.reasoningLevel.trim().toLowerCase()) {
      return;
    }
    setState(() {
      _generationPendingReasoning = true;
      _generationReasoning = normalized;
      _generationError = null;
    });
    final error = await _settings.saveReasoningLevel(normalized);
    if (!mounted) {
      return;
    }
    setState(() {
      _generationPendingReasoning = false;
      _generationError = error == null
          ? null
          : tr('settings.generation.save_failed', args: {'error': error});
    });
    if (error != null) {
      return;
    }
    widget.controller.adoptPersistedReasoningLevel(normalized);
    await widget.controller.setDefaultChatReasoning(normalized);
    if (!mounted) {
      return;
    }
    setState(() {
      _draftReasoning = normalized;
      _coreReasoning = _settings.snapshot.reasoningLevel;
    });
  }

  /// Writes one optional limit immediately. `null` clears it, which is exactly
  /// what «Без ограничения» means on the wire.
  Future<void> _saveGenerationLimit({
    required bool steps,
    required int? value,
  }) async {
    final current = steps
        ? _settings.snapshot.settings.maxToolSteps
        : _settings.snapshot.settings.maxResponseTokens;
    if (current == value) {
      return;
    }
    setState(() {
      if (steps) {
        _generationPendingSteps = true;
        _generationSteps = value;
      } else {
        _generationPendingTokens = true;
        _generationTokens = value;
      }
      _generationError = null;
    });
    final previous = _settings.snapshot.settings;
    final settings = steps
        ? previous.copyWith(
            maxToolSteps: value,
            clearMaxToolSteps: value == null,
          )
        : previous.copyWith(
            maxResponseTokens: value,
            clearMaxResponseTokens: value == null,
          );
    final error = await _settings.saveSettings(settings);
    if (!mounted) {
      return;
    }
    setState(() {
      if (steps) {
        _generationPendingSteps = false;
      } else {
        _generationPendingTokens = false;
      }
      _generationError = error == null
          ? null
          : tr('settings.generation.save_failed', args: {'error': error});
    });
    if (error == null) {
      widget.controller.applyClientSettings(_settings.snapshot.settings);
    }
  }

  /// Clears one optional limit and writes “no limit” immediately, leaving the
  /// other stored fields (and an unsaved draft elsewhere) untouched.
  Future<void> _resetLimit({required bool steps}) async {
    final previous = _settings.snapshot.settings;
    final settings = steps
        ? previous.copyWith(clearMaxToolSteps: true)
        : previous.copyWith(clearMaxResponseTokens: true);
    final error = await _settings.saveSettings(settings);
    if (!mounted) {
      return;
    }
    setState(() {
      if (steps) {
        _maxStepsInput.clear();
      } else {
        _maxTokensInput.clear();
      }
      _limitsError = error;
      _limitsStatus = error == null ? tr('common.saved') : null;
    });
    if (error == null) {
      widget.controller.applyClientSettings(_settings.snapshot.settings);
    }
  }

  Future<void> _saveLimits() async {
    final steps = _parseOptional(
      _maxStepsInput.text,
      minimum: 1,
      maximum: 100,
      label: tr('settings.limits.steps_short'),
    );
    final tokens = _parseOptional(
      _maxTokensInput.text,
      minimum: 128,
      maximum: 32768,
      label: tr('settings.limits.tokens_short'),
    );
    final notify = _parseOptional(
      _notifyInput.text,
      minimum: 5,
      maximum: 3600,
      label: tr('settings.limits.threshold_short'),
    );
    final problems = <String>[
      if (steps.error != null) steps.error!,
      if (tokens.error != null) tokens.error!,
      if (notify.error != null) notify.error!,
      if (notify.value == null && _notifyInput.text.trim().isEmpty)
        tr('settings.limits.threshold_required'),
    ];
    if (problems.isNotEmpty) {
      setState(() {
        _limitsError = problems.join(' ');
        _limitsStatus = null;
      });
      return;
    }
    final previous = _settings.snapshot.settings;
    final settings = previous.copyWith(
      maxToolSteps: steps.value,
      clearMaxToolSteps: steps.value == null,
      maxResponseTokens: tokens.value,
      clearMaxResponseTokens: tokens.value == null,
      notifyThresholdSeconds: notify.value!,
    );
    final error = await _settings.saveSettings(settings);
    if (!mounted) {
      return;
    }
    setState(() {
      _limitsError = error;
      _limitsStatus = error == null ? tr('common.saved') : null;
    });
    if (error == null) {
      widget.controller.applyClientSettings(_settings.snapshot.settings);
    }
  }

  ({int? value, String? error}) _parseOptional(
    String raw, {
    required int minimum,
    required int maximum,
    required String label,
  }) {
    final text = raw.trim();
    if (text.isEmpty) {
      return (value: null, error: null);
    }
    final value = int.tryParse(text);
    if (value == null) {
      return (
        value: null,
        error: tr('settings.limits.integer_error', args: {'label': label}),
      );
    }
    if (value < minimum || value > maximum) {
      return (
        value: null,
        error: tr(
          'settings.limits.range_error',
          args: {'label': label, 'min': minimum, 'max': maximum},
        ),
      );
    }
    return (value: value, error: null);
  }

  static String _reasoningLabel(String level) {
    return switch (level.trim().toLowerCase()) {
      'off' => tr('settings.reasoning.off'),
      'low' => tr('settings.reasoning.low'),
      'medium' => tr('settings.reasoning.medium'),
      'high' => tr('settings.reasoning.high'),
      'xhigh' => tr('settings.reasoning.xhigh'),
      'max' => tr('settings.reasoning.max'),
      _ => level,
    };
  }

  /// A capitalised option label for the picker: «Выключено», «Низкий» …
  static String _reasoningOptionLabel(String level) {
    final normalized = level.trim().toLowerCase();
    if (normalized == 'off') {
      return tr('settings.reasoning.off_option');
    }
    final label = _reasoningLabel(normalized);
    if (label.isEmpty) {
      return level;
    }
    return '${label[0].toUpperCase()}${label.substring(1)}';
  }
}

class _SettingsNavItem extends StatelessWidget {
  const _SettingsNavItem({
    required this.section,
    required this.selected,
    required this.onTap,
    this.focusNode,
  });

  final PrismSettingsSection section;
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
        key: Key('settings_nav_${section.id}'),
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
                : hovered
                ? PrismColors.ink(alpha: PrismMetrics.rowHoverFillOpacity)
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
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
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

class PrismSettingsCloseButton extends StatelessWidget {
  const PrismSettingsCloseButton({super.key, required this.onClose});

  final VoidCallback onClose;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      label: tr('common.close'),
      child: PrismPressable(
        key: const Key('settings_close'),
        onPressed: onClose,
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
class _SettingsCard extends StatelessWidget {
  const _SettingsCard({super.key, required this.title, required this.children});

  final String title;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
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
class _SettingsRow extends StatelessWidget {
  const _SettingsRow({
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
              // 0.1.11.8 right-edge contract: title/description take the free
              // width, the control is pinned to the row's right edge. Before
              // this `Flexible(child: control)` kept the control right after
              // the label text, hundreds of px short of the card's edge.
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

class _SettingsButton extends StatelessWidget {
  const _SettingsButton({
    super.key,
    required this.label,
    required this.onPressed,
    this.prominent = false,
    this.danger = false,
  });

  final String label;
  final VoidCallback? onPressed;
  final bool prominent;
  final bool danger;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final standard =
        PrismControlStyleScope.of(context) == PrismControlStyle.standard;
    final enabled = onPressed != null;
    final borderColor = danger
        ? PrismColors.danger.withValues(alpha: enabled ? 0.55 : 0.25)
        : PrismColors.line;
    return Semantics(
      button: true,
      enabled: enabled,
      label: label,
      child: PrismPressable(
        onPressed: onPressed,
        builder: (context, hovered, focused) => AnimatedContainer(
          duration: PrismMetrics.fastTransition,
          curve: Curves.easeOut,
          padding: EdgeInsets.symmetric(
            horizontal: standard ? 12 : 9,
            vertical: standard ? 7 : 5,
          ),
          decoration: BoxDecoration(
            color: prominent
                ? (enabled ? accent : PrismColors.surfaceRaised)
                : standard
                ? PrismColors.surfaceRaised
                : hovered && enabled
                ? PrismColors.ink(alpha: PrismMetrics.rowHoverFillOpacity)
                : Colors.transparent,
            borderRadius: BorderRadius.circular(standard ? 8 : 5),
            border: Border.all(
              color: focused && enabled
                  ? accent.withValues(alpha: PrismMetrics.focusRingOpacity)
                  : prominent
                  ? (enabled ? Colors.transparent : PrismColors.line)
                  : borderColor,
            ),
          ),
          child: Text(
            label,
            style: prismTextStyle(
              size: 10,
              weight: FontWeight.w500,
              color: prominent
                  ? (enabled
                        ? Theme.of(context).colorScheme.onPrimary
                        : PrismColors.dim)
                  : danger
                  ? (enabled ? PrismColors.danger : PrismColors.dim)
                  : (enabled ? PrismColors.text : PrismColors.dim),
            ),
          ),
        ),
      ),
    );
  }
}

class _SettingsToggle extends StatelessWidget {
  const _SettingsToggle({
    super.key,
    required this.value,
    required this.onChanged,
    required this.label,
    this.enabled = true,
  });

  final bool value;
  final ValueChanged<bool> onChanged;
  final String label;
  final bool enabled;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return Semantics(
      toggled: value,
      enabled: enabled,
      label: label,
      child: Opacity(
        opacity: enabled ? 1 : 0.45,
        child: PrismPressable(
          onPressed: enabled ? () => onChanged(!value) : null,
          builder: (context, hovered, focused) {
            final standard =
                PrismControlStyleScope.of(context) ==
                PrismControlStyle.standard;
            final height = standard ? 24.0 : 17.0;
            final thumb = standard ? 18.0 : 11.0;
            return AnimatedContainer(
              duration: const Duration(milliseconds: 120),
              width: standard ? 42 : 30,
              height: height,
              padding: EdgeInsets.all(standard ? 3 : 2),
              decoration: BoxDecoration(
                color: value ? accent : PrismColors.surfaceRaised,
                borderRadius: BorderRadius.circular(height / 2),
                border: Border.all(
                  color: focused
                      ? PrismColors.text.withValues(alpha: 0.9)
                      : value
                      ? accent
                      : PrismColors.line,
                  width: focused ? 1.2 : 1,
                ),
              ),
              child: AnimatedAlign(
                duration: const Duration(milliseconds: 120),
                alignment: value ? Alignment.centerRight : Alignment.centerLeft,
                child: Container(
                  width: thumb,
                  height: thumb,
                  decoration: BoxDecoration(
                    color: value
                        ? Theme.of(context).colorScheme.onPrimary
                        : PrismColors.dim,
                    shape: BoxShape.circle,
                  ),
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}

class _SettingsSelect<T> extends StatefulWidget {
  const _SettingsSelect({
    super.key,
    required this.value,
    required this.options,
    required this.onChanged,
    this.hint = '',
    this.enabled = true,
  });

  final T? value;
  final List<({T value, String label})> options;
  final ValueChanged<T?> onChanged;
  final String hint;

  /// False when the source list is empty and nothing can be chosen; the caller
  /// keeps the current value visible but the menu refuses to open.
  final bool enabled;

  @override
  State<_SettingsSelect<T>> createState() => _SettingsSelectState<T>();
}

class _SettingsSelectState<T> extends State<_SettingsSelect<T>> {
  final FocusNode _focus = FocusNode(debugLabel: 'settings-select');

  @override
  void dispose() {
    _focus.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final enabled = widget.enabled && widget.options.isNotEmpty;
    // DropdownButton installs `style` as a root DefaultTextStyle, so a style
    // without a family would fall back to the test font (solid blocks in a
    // golden). Merge with the theme's body style to keep the platform family.
    final baseStyle =
        Theme.of(context).textTheme.bodyMedium ?? const TextStyle();
    String label = widget.hint;
    if (widget.value != null) {
      for (final option in widget.options) {
        if (option.value == widget.value) {
          label = option.label;
          break;
        }
      }
    }
    return ListenableBuilder(
      listenable: _focus,
      builder: (context, _) => AnimatedContainer(
        duration: PrismMetrics.fastTransition,
        // 0.1.11.8: the row pins its control to the right edge, so the select
        // must state its own width — `infinity` now means "fill the row".
        width: PrismMetrics.settingsSelectWidth,
        height: 26,
        padding: const EdgeInsets.only(left: 8, right: 4),
        decoration: BoxDecoration(
          color: PrismColors.background,
          borderRadius: BorderRadius.circular(6),
          border: Border.all(
            color: _focus.hasFocus
                ? Theme.of(context).colorScheme.primary.withValues(alpha: 0.9)
                : PrismColors.line,
            width: _focus.hasFocus ? 1.2 : 1,
          ),
        ),
        child: DropdownButtonHideUnderline(
          child: DropdownButton<T>(
            value:
                widget.value != null &&
                    widget.options.any((option) => option.value == widget.value)
                ? widget.value
                : null,
            focusNode: _focus,
            focusColor: Colors.transparent,
            isExpanded: true,
            isDense: true,
            borderRadius: BorderRadius.circular(6),
            dropdownColor: PrismColors.surfaceRaised,
            icon: Icon(
              Icons.expand_more_rounded,
              size: 13,
              color: PrismColors.muted,
            ),
            style: baseStyle.merge(
              prismTextStyle(size: 10, color: PrismColors.text),
            ),
            hint: Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: prismTextStyle(size: 10, color: PrismColors.muted),
            ),
            onChanged: enabled ? widget.onChanged : null,
            items: [
              for (final option in widget.options)
                DropdownMenuItem<T>(
                  value: option.value,
                  child: Text(
                    option.label,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: prismTextStyle(size: 10),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class _SettingsTextField extends StatelessWidget {
  const _SettingsTextField({
    super.key,
    required this.controller,
    this.focusNode,
    this.hint = '',
    this.obscureText = false,
    this.enabled = true,
    this.numeric = false,
    this.decimal = false,
    this.onChanged,
  });

  final TextEditingController controller;
  final FocusNode? focusNode;
  final String hint;
  final bool obscureText;
  final bool enabled;
  final bool numeric;

  /// Accepts digits and one decimal separator, for a USD price field.
  final bool decimal;
  final ValueChanged<String>? onChanged;

  @override
  Widget build(BuildContext context) {
    return TextField(
      controller: controller,
      focusNode: focusNode,
      enabled: enabled,
      obscureText: obscureText,
      autocorrect: false,
      enableSuggestions: false,
      keyboardType: decimal
          ? const TextInputType.numberWithOptions(decimal: true)
          : numeric
          ? TextInputType.number
          : TextInputType.text,
      inputFormatters: decimal
          ? [FilteringTextInputFormatter.allow(RegExp(r'[0-9.,]'))]
          : numeric
          ? [FilteringTextInputFormatter.digitsOnly]
          : null,
      onChanged: onChanged,
      style: prismTextStyle(size: 10.5),
      decoration: InputDecoration(
        isDense: true,
        filled: true,
        fillColor: PrismColors.background,
        hintText: hint,
        hintStyle: prismTextStyle(size: 10, color: PrismColors.dim),
        contentPadding: const EdgeInsets.symmetric(horizontal: 8, vertical: 7),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(6),
          borderSide: BorderSide(color: PrismColors.line),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(6),
          borderSide: BorderSide(color: PrismColors.line),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(6),
          borderSide: BorderSide(color: Theme.of(context).colorScheme.primary),
        ),
        disabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(6),
          borderSide: BorderSide(color: PrismColors.line),
        ),
      ),
    );
  }
}
