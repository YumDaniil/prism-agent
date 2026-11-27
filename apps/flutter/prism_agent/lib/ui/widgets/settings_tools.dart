part of 'settings_window.dart';

/// «Инструменты».
///
/// Three layers, in the reference order:
///  * «Доступ к инструментам» — the two process-wide automatic-approval
///    switches, their exact warning and the device-root note
///    (`Views.swift:5188–5260`, copy from `PrismAutoApproveBanner.swift:8–118`);
///  * «Режим» + «Список возможностей Core» + «Вернуть исходные разрешения» —
///    per-mode capability permissions from `prism.capabilities.list`;
///  * the Flutter-only toolset browser below them: `tools.list` rows toggled
///    through `tools.configure`.
///
/// Cards and rows reuse the reference metrics: `ControlCard`
/// Views.swift:3585–3603, `ControlSettingRow` 3605–3629.
extension _ToolsSection on _PrismSettingsWindowState {
  String get _toolsQueryText => _toolsSearch.text.trim().toLowerCase();

  List<PrismToolInfo> _visibleTools(PrismToolset toolset) {
    final query = _toolsQueryText;
    if (query.isEmpty) {
      return toolset.tools;
    }
    return toolset.tools
        .where(
          (tool) =>
              tool.name.toLowerCase().contains(query) ||
              tool.description.toLowerCase().contains(query),
        )
        .toList(growable: false);
  }

  bool _toolsetVisible(PrismToolset toolset) {
    if (_toolsQueryText.isEmpty) {
      return true;
    }
    return toolset.name.toLowerCase().contains(_toolsQueryText) ||
        toolset.description.toLowerCase().contains(_toolsQueryText) ||
        _visibleTools(toolset).isNotEmpty;
  }

  // ── Per-mode permissions ────────────────────────────────────────────────

  /// The mode whose permissions are being edited. Deliberately separate from
  /// the open chat's mode: choosing «Research» here must not switch the chat.
  String get _capabilityModeId {
    final modes = widget.controller.modes;
    if (modes.isEmpty) {
      return '';
    }
    final picked = _capabilityModeChoice;
    if (picked != null && modes.any((mode) => mode.id == picked)) {
      return picked;
    }
    final active = widget.controller.selectedModeId;
    if (modes.any((mode) => mode.id == active)) {
      return active;
    }
    return modes.first.id;
  }

  PrismCoreMode? get _capabilityMode {
    final id = _capabilityModeId;
    for (final mode in widget.controller.modes) {
      if (mode.id == id) {
        return mode;
      }
    }
    return null;
  }

  String _modeLabel(String modeId) {
    for (final mode in widget.controller.modes) {
      if (mode.id == modeId) {
        return prismModeDisplayLabel(mode.id, mode.label);
      }
    }
    return modeId;
  }

  String _capabilityLabel(String capabilityId) =>
      trOr('settings.tools.capability.$capabilityId', capabilityId);

  Future<void> _changeCapability(
    String modeId,
    String capabilityId,
    bool enabled,
  ) async {
    final error = await widget.controller.setCapabilityEnabled(
      modeId,
      capabilityId,
      enabled,
    );
    if (!mounted) {
      return;
    }
    _refresh(() {
      _capabilityError = error;
    });
  }

  Future<void> _resetPermissions() async {
    final modeId = _capabilityModeId;
    if (modeId.isEmpty) {
      return;
    }
    await widget.controller.resetCapabilities(modeId);
    if (!mounted) {
      return;
    }
    _refresh(() {
      _capabilityError = null;
      _resetStatus = tr(
        'settings.tools.reset_done',
        args: {'mode': _modeLabel(modeId)},
      );
    });
  }

  /// «Обновить»: ask the running Core for `prism.capabilities.list` again.
  /// The answer replaces the mode rows this page paints; a failure keeps the
  /// previous rows and says what happened instead of pretending they are new.
  Future<void> _refreshCapabilities() async {
    if (_capabilitiesLoading) {
      return;
    }
    _refresh(() {
      _capabilitiesLoading = true;
      _capabilitiesStatus = null;
      _capabilityError = null;
    });
    await widget.controller.loadModes(force: true);
    if (!mounted) {
      return;
    }
    _refresh(() {
      _capabilitiesLoading = false;
      final error = widget.controller.modesError;
      if (error != null) {
        _capabilitiesStatus = tr(
          'settings.tools.capabilities_failed',
          args: {'error': error},
        );
      } else if (widget.controller.modes.isEmpty) {
        _capabilitiesStatus = tr('settings.tools.mode_empty');
      } else {
        _capabilitiesStatus = tr(
          'settings.tools.capabilities_refreshed',
          args: {'mode': _modeLabel(_capabilityModeId)},
        );
      }
    });
  }

  // ── Automatic approval ──────────────────────────────────────────────────

  Future<void> _changeAutoApprove({bool? enabled, bool? irreversible}) async {
    final current = widget.controller.approvalSettings;
    if (current == null || _autoApproveBusy) {
      return;
    }
    final nextEnabled = enabled ?? current.enabled;
    // Turning the master switch off must also clear the stronger permission:
    // leaving it armed would silently re-enable it on the next «on». The same
    // applies to a flag Core still holds while the master is off — it was never
    // visible as a permission, so turning the master on must start without it.
    final nextIrreversible = nextEnabled
        ? (irreversible ?? (current.enabled && current.irreversible))
        : false;
    _refresh(() {
      _autoApproveBusy = true;
      _autoApproveFailed = false;
      _autoApproveStatus = null;
    });
    final error = await widget.controller.setAutoApprove(
      enabled: nextEnabled,
      irreversible: nextIrreversible,
    );
    if (!mounted) {
      return;
    }
    _refresh(() {
      _autoApproveBusy = false;
      _autoApproveFailed = error != null;
      _autoApproveStatus =
          error ??
          tr(
            nextEnabled
                ? 'settings.tools.auto_enabled_status'
                : 'settings.tools.auto_disabled_status',
          );
    });
  }

  Widget _toolAccessCard() {
    final controller = widget.controller;
    final settings = controller.approvalSettings;
    final supported = controller.approvalSettingsSupported;
    final enabled = settings?.enabled ?? false;
    final irreversible = settings?.irreversible ?? false;
    return _SettingsCard(
      title: tr('settings.tools.access_card'),
      children: [
        if (!supported)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
            child: Text(
              tr('settings.tools.auto_unsupported'),
              key: const Key('settings_tools_auto_unsupported'),
              style: prismTextStyle(
                size: 10,
                height: 1.45,
                color: PrismColors.danger,
              ),
            ),
          )
        else if (settings == null)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
            child: Text(
              tr('settings.tools.auto_unknown'),
              key: const Key('settings_tools_auto_unknown'),
              style: prismTextStyle(
                size: 9,
                height: 1.45,
                color: PrismColors.muted,
              ),
            ),
          )
        else ...[
          _SettingsRow(
            title: tr('settings.tools.auto_all_title'),
            description: tr('settings.tools.auto_all_desc'),
            control: _SettingsToggle(
              key: const Key('settings_tools_auto_all'),
              value: enabled,
              enabled: !_autoApproveBusy,
              label: tr('settings.tools.auto_all_title'),
              onChanged: (value) => _changeAutoApprove(enabled: value),
            ),
          ),
          _SettingsRow(
            title: tr('settings.tools.auto_irreversible_title'),
            description: tr('settings.tools.auto_irreversible_desc'),
            control: _SettingsToggle(
              key: const Key('settings_tools_auto_irreversible'),
              value: irreversible && enabled,
              enabled: enabled && !_autoApproveBusy,
              label: tr('settings.tools.auto_irreversible_title'),
              onChanged: (value) => _changeAutoApprove(irreversible: value),
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
            child: Text(
              tr('settings.tools.auto_irreversible_warning'),
              key: const Key('settings_tools_irreversible_warning'),
              style: prismTextStyle(
                size: 9,
                height: 1.4,
                color: PrismColors.danger,
              ),
            ),
          ),
          _autoApproveNotice(enabled: enabled, irreversible: irreversible),
          if (_autoApproveStatus != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
              child: Text(
                _autoApproveStatus!,
                key: const Key('settings_tools_auto_status'),
                style: prismTextStyle(
                  size: 9,
                  height: 1.4,
                  color: _autoApproveFailed
                      ? PrismColors.danger
                      : PrismColors.muted,
                ),
              ),
            ),
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
            child: Text(
              tr('settings.tools.root_note'),
              key: const Key('settings_tools_root_note'),
              style: prismTextStyle(
                size: 9,
                height: 1.45,
                color: PrismColors.dim,
              ),
            ),
          ),
        ],
      ],
    );
  }

  /// `PrismAutoApproveSettingsNotice` (`PrismAutoApproveBanner.swift:207–258`):
  /// muted and future-tense while off, red and factual while on, strongest
  /// wording when the irreversible switch is on too.
  Widget _autoApproveNotice({
    required bool enabled,
    required bool irreversible,
  }) {
    final full = enabled && irreversible;
    final tint = enabled ? PrismColors.danger : PrismColors.muted;
    final title = enabled
        ? tr(
            full
                ? 'settings.tools.auto_full_title'
                : 'settings.tools.auto_on_title',
          )
        : tr('settings.tools.auto_disabled_title');
    final detail = enabled
        ? tr(
            full
                ? 'settings.tools.auto_full_detail'
                : 'settings.tools.auto_on_detail',
          )
        : null;
    final warning = enabled
        ? tr(
            full
                ? 'settings.tools.auto_full_warning'
                : 'settings.tools.auto_on_warning',
          )
        : tr('settings.tools.auto_disabled_warning');
    return Padding(
      padding: const EdgeInsets.fromLTRB(13, 0, 13, 10),
      child: Container(
        key: const Key('settings_tools_auto_notice'),
        padding: const EdgeInsets.all(11),
        decoration: BoxDecoration(
          color: enabled
              ? PrismColors.danger.withValues(alpha: 0.10)
              : PrismColors.ink(alpha: 0.03),
          borderRadius: BorderRadius.circular(PrismMetrics.controlCardRadius),
          border: Border.all(
            color: enabled
                ? PrismColors.danger.withValues(alpha: 0.32)
                : PrismColors.ink(alpha: 0.08),
          ),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: 9,
          children: [
            Icon(
              enabled ? Icons.gpp_maybe_rounded : Icons.verified_user_outlined,
              size: 13,
              color: tint,
            ),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                spacing: 4,
                children: [
                  Text(
                    title,
                    key: const Key('settings_tools_auto_notice_title'),
                    style: prismTextStyle(
                      size: 10.5,
                      weight: FontWeight.w600,
                      color: tint,
                    ),
                  ),
                  if (detail != null)
                    Text(
                      detail,
                      style: prismTextStyle(
                        size: 9,
                        height: 1.4,
                        color: PrismColors.muted,
                      ),
                    ),
                  Text(
                    warning,
                    key: const Key('settings_tools_auto_warning'),
                    style: prismTextStyle(
                      size: 9,
                      height: 1.4,
                      color: enabled ? PrismColors.danger : PrismColors.dim,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _modePermissionsCard() {
    final modes = widget.controller.modes;
    return _SettingsCard(
      title: tr('settings.tools.mode_card'),
      children: [
        if (modes.isEmpty)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
            child: Text(
              tr('settings.tools.mode_empty'),
              key: const Key('settings_tools_mode_empty'),
              style: prismTextStyle(
                size: 10,
                height: 1.45,
                color: PrismColors.muted,
              ),
            ),
          )
        else
          _SettingsRow(
            title: tr('settings.tools.mode_row_title'),
            description: tr('settings.tools.mode_row_desc'),
            control: _SettingsSelect<String>(
              key: const Key('settings_tools_mode_select'),
              value: _capabilityModeId.isEmpty ? null : _capabilityModeId,
              hint: tr('settings.tools.mode_row_title'),
              options: <({String value, String label})>[
                for (final mode in modes)
                  (
                    value: mode.id,
                    label: prismModeDisplayLabel(mode.id, mode.label),
                  ),
              ],
              onChanged: (value) {
                if (value == null) {
                  return;
                }
                _refresh(() {
                  _capabilityModeChoice = value;
                  _capabilityError = null;
                  _resetStatus = null;
                });
              },
            ),
          ),
      ],
    );
  }

  Widget _capabilityListCard() {
    final controller = widget.controller;
    final mode = _capabilityMode;
    final declared = mode?.capabilities ?? const <String>[];
    final enabledCount = mode == null
        ? 0
        : declared
              .where((id) => controller.isCapabilityEnabled(mode.id, id))
              .length;
    return _SettingsCard(
      title: tr('settings.tools.capabilities_card'),
      children: [
        _SettingsRow(
          title: tr('settings.tools.capabilities_row_title'),
          description: tr('settings.tools.capabilities_desc'),
          control: _SettingsButton(
            key: const Key('settings_tools_capabilities_refresh'),
            label: _capabilitiesLoading
                ? tr('settings.tools.capabilities_loading')
                : tr('common.refresh'),
            onPressed: _capabilitiesLoading ? null : _refreshCapabilities,
          ),
        ),
        if (_capabilitiesStatus != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
            child: Text(
              _capabilitiesStatus!,
              key: const Key('settings_tools_capabilities_status'),
              style: prismTextStyle(
                size: 9,
                height: 1.4,
                color: controller.modesError != null
                    ? PrismColors.danger
                    : PrismColors.muted,
              ),
            ),
          ),
        if (_capabilityError != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
            child: Text(
              _capabilityError!,
              key: const Key('settings_tools_capability_error'),
              style: prismTextStyle(
                size: 9,
                height: 1.4,
                color: PrismColors.danger,
              ),
            ),
          ),
        if (!controller.modesSupported)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
            child: Text(
              tr('settings.tools.capability_read_only'),
              key: const Key('settings_tools_capability_read_only'),
              style: prismTextStyle(
                size: 9,
                height: 1.45,
                color: PrismColors.muted,
              ),
            ),
          )
        else if (mode == null)
          const SizedBox.shrink()
        else if (declared.isEmpty)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
            child: Text(
              tr('settings.tools.capability_empty'),
              key: const Key('settings_tools_capabilities_empty'),
              style: prismTextStyle(
                size: 10,
                height: 1.45,
                color: PrismColors.muted,
              ),
            ),
          )
        else ...[
          for (final capability in declared)
            _SettingsRow(
              title: _capabilityLabel(capability),
              description: prismCapabilityEnabledByDefault(capability)
                  ? tr('settings.tools.capability_declared')
                  : tr('settings.tools.capability_opt_in'),
              control: _SettingsToggle(
                key: Key('settings_tools_capability_${mode.id}_$capability'),
                value: controller.isCapabilityEnabled(mode.id, capability),
                // The last live capability cannot be turned off: Core would
                // replace the empty list with the mode defaults.
                enabled:
                    !(enabledCount <= 1 &&
                        controller.isCapabilityEnabled(mode.id, capability)),
                label: _capabilityLabel(capability),
                onChanged: (value) =>
                    _changeCapability(mode.id, capability, value),
              ),
            ),
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
            child: Text(
              tr('settings.tools.permissions_applied'),
              key: const Key('settings_tools_permissions_applied'),
              style: prismTextStyle(
                size: 9,
                height: 1.4,
                color: PrismColors.dim,
              ),
            ),
          ),
        ],
      ],
    );
  }

  Widget _resetPermissionsCard() {
    final mode = _capabilityMode;
    return _SettingsCard(
      title: tr('settings.tools.reset_card'),
      children: [
        _SettingsRow(
          title: tr('settings.tools.reset_row_title'),
          description: tr('settings.tools.reset_desc'),
          control: _SettingsButton(
            key: const Key('settings_tools_reset'),
            label: tr('settings.tools.reset_button'),
            onPressed: mode == null ? null : _resetPermissions,
          ),
        ),
        if (_resetStatus != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
            child: Text(
              _resetStatus!,
              key: const Key('settings_tools_reset_status'),
              style: prismTextStyle(
                size: 9,
                height: 1.4,
                color: PrismColors.muted,
              ),
            ),
          ),
        Padding(
          padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
          child: Text(
            tr('settings.tools.permissions_note'),
            key: const Key('settings_tools_permissions_note'),
            style: prismTextStyle(
              size: 9,
              height: 1.45,
              color: PrismColors.dim,
            ),
          ),
        ),
      ],
    );
  }

  Widget _toolsContent() {
    final toolsets = _tools.toolsets.where(_toolsetVisible).toList();
    final totalTools = _tools.toolsets.fold<int>(
      0,
      (sum, toolset) => sum + toolset.toolCount,
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: [
        _toolAccessCard(),
        _modePermissionsCard(),
        _capabilityListCard(),
        _resetPermissionsCard(),
        _SettingsCard(
          title: tr('settings.tools.search_card'),
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
              child: SizedBox(
                height: 30,
                child: _SettingsTextField(
                  key: const Key('settings_tools_search'),
                  controller: _toolsSearch,
                  hint: tr('settings.tools.search_hint'),
                ),
              ),
            ),
            _SettingsRow(
              title: tr('settings.tools.read_card'),
              description: tr(
                'settings.tools.read_desc',
                args: {'toolsets': _tools.toolsets.length, 'tools': totalTools},
              ),
              control: _SettingsButton(
                key: const Key('settings_tools_retry'),
                label: _tools.loading
                    ? tr('common.reading')
                    : tr('common.refresh'),
                onPressed: _tools.loading ? null : _tools.load,
              ),
            ),
            if (_toolsStatus != null)
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
                child: Text(
                  _toolsStatus!,
                  key: const Key('settings_tools_status'),
                  style: prismTextStyle(
                    size: 9,
                    height: 1.4,
                    color: PrismColors.muted,
                  ),
                ),
              ),
          ],
        ),
        if (_tools.loading && _tools.toolsets.isEmpty)
          _SettingsCard(
            title: tr('settings.skills.reading_card'),
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
                child: Text(
                  tr('settings.tools.loading'),
                  key: const Key('settings_tools_loading'),
                  style: prismTextStyle(
                    size: 10,
                    height: 1.45,
                    color: PrismColors.muted,
                  ),
                ),
              ),
            ],
          )
        else if (_tools.error != null)
          _SettingsCard(
            title: tr('settings.tools.unavailable'),
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
                child: Text(
                  _tools.error!,
                  key: const Key('settings_tools_error'),
                  style: prismTextStyle(
                    size: 10,
                    height: 1.45,
                    color: PrismColors.danger,
                  ),
                ),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: _SettingsButton(
                    key: const Key('settings_tools_retry_error'),
                    label: tr('common.retry'),
                    onPressed: _tools.loading ? null : _tools.load,
                  ),
                ),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
                child: Text(
                  tr('settings.tools.unavailable_note'),
                  style: prismTextStyle(
                    size: 9,
                    height: 1.45,
                    color: PrismColors.dim,
                  ),
                ),
              ),
            ],
          )
        else if (toolsets.isEmpty)
          _SettingsCard(
            title: tr('settings.tools.nothing_found'),
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
                child: Text(
                  _toolsQueryText.isEmpty
                      ? tr('settings.tools.empty')
                      : tr(
                          'settings.tools.no_match',
                          args: {'query': _toolsSearch.text.trim()},
                        ),
                  key: const Key('settings_tools_empty'),
                  style: prismTextStyle(
                    size: 10,
                    height: 1.45,
                    color: PrismColors.muted,
                  ),
                ),
              ),
            ],
          )
        else
          for (final toolset in toolsets)
            _ToolsetCard(
              key: Key('settings_toolset_${toolset.name}'),
              toolset: toolset,
              tools: _visibleTools(toolset),
              expanded:
                  _toolsQueryText.isNotEmpty ||
                  _expandedToolsets.contains(toolset.name),
              busy: _tools.isBusy(toolset.name),
              onToggleExpanded: () {
                _refresh(() {
                  if (!_expandedToolsets.add(toolset.name)) {
                    _expandedToolsets.remove(toolset.name);
                  }
                });
              },
              onToggleEnabled: (enabled) => _toggleToolset(toolset, enabled),
            ),
        _SettingsCard(
          title: tr('settings.tools.how_card'),
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
              child: Text(
                tr('settings.tools.how_desc'),
                style: prismTextStyle(
                  size: 10,
                  height: 1.45,
                  color: PrismColors.muted,
                ),
              ),
            ),
          ],
        ),
      ],
    );
  }

  Future<void> _toggleToolset(PrismToolset toolset, bool enabled) async {
    if (widget.controller.isSending) {
      _refresh(() {
        _toolsStatus = tr('settings.tools.busy');
      });
      return;
    }
    final error = await _tools.setEnabled(
      toolset,
      enabled,
      sessionId: widget.controller.activeSession.runtimeId,
    );
    if (!mounted) {
      return;
    }
    _refresh(() {
      _toolsStatus =
          error ??
          tr(
            'settings.tools.toggled',
            args: {
              'name': toolset.name,
              'state': enabled
                  ? tr('settings.tools.enabled')
                  : tr('settings.tools.disabled'),
            },
          );
    });
  }
}

/// One toolset card: a 11 pt header, a 9 pt description and an optional list of
/// monospaced tool names. The reference's card header is Views.swift:3589–3601;
/// the expanded tool rows (9.5 pt mono name / 9 pt description) are this
/// client's addition because the reference has no per-tool list.
class _ToolsetCard extends StatelessWidget {
  const _ToolsetCard({
    super.key,
    required this.toolset,
    required this.tools,
    required this.expanded,
    required this.busy,
    required this.onToggleExpanded,
    required this.onToggleEnabled,
  });

  final PrismToolset toolset;
  final List<PrismToolInfo> tools;
  final bool expanded;
  final bool busy;
  final VoidCallback onToggleExpanded;
  final ValueChanged<bool> onToggleEnabled;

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
            child: Row(
              spacing: 8,
              children: [
                GestureDetector(
                  key: Key('settings_toolset_expand_${toolset.name}'),
                  behavior: HitTestBehavior.opaque,
                  onTap: onToggleExpanded,
                  child: Row(
                    spacing: 6,
                    children: [
                      AnimatedRotation(
                        turns: expanded ? 0.25 : 0,
                        duration: const Duration(milliseconds: 120),
                        child: Icon(
                          Icons.chevron_right_rounded,
                          size: 13,
                          color: PrismColors.muted,
                        ),
                      ),
                      Text(
                        toolset.name,
                        style: prismTextStyle(
                          size: PrismMetrics.controlCardHeaderTextSize,
                          weight: FontWeight.w600,
                        ),
                      ),
                    ],
                  ),
                ),
                Text(
                  '${toolset.toolCount}',
                  style: prismMonoStyle(fontSize: 8.5, color: PrismColors.dim),
                ),
                const Spacer(),
                _SettingsToggle(
                  key: Key('settings_tools_toggle_${toolset.name}'),
                  value: toolset.enabled,
                  enabled: !busy,
                  label: toolset.name,
                  onChanged: onToggleEnabled,
                ),
              ],
            ),
          ),
          if (toolset.description.isNotEmpty)
            Padding(
              padding: const EdgeInsets.fromLTRB(
                PrismMetrics.controlCardHeaderHorizontalPadding,
                0,
                PrismMetrics.controlCardHeaderHorizontalPadding,
                8,
              ),
              child: Text(
                toolset.description,
                style: prismTextStyle(
                  size: PrismMetrics.controlRowDescriptionSize,
                  height: 1.35,
                  color: PrismColors.dim,
                ),
              ),
            ),
          if (expanded && tools.isNotEmpty)
            Padding(
              padding: const EdgeInsets.fromLTRB(
                PrismMetrics.controlCardHeaderHorizontalPadding,
                0,
                PrismMetrics.controlCardHeaderHorizontalPadding,
                10,
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                spacing: 5,
                children: [
                  for (final tool in tools)
                    Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      spacing: 8,
                      children: [
                        SizedBox(
                          width: 170,
                          child: Text(
                            tool.name,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: prismMonoStyle(
                              fontSize: 9.5,
                              color: toolset.enabled
                                  ? PrismColors.text
                                  : PrismColors.dim,
                            ),
                          ),
                        ),
                        Expanded(
                          child: Text(
                            tool.description,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                            style: prismTextStyle(
                              size: 9,
                              height: 1.3,
                              color: PrismColors.dim,
                            ),
                          ),
                        ),
                      ],
                    ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}
