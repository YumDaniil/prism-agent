part of 'settings_window.dart';

/// «Почта», «Режимы Core», «Расход», «Диагностика» and «Prism Core».
///
/// Every value on these pages comes from a core RPC; where the core has no
/// answer the page says so instead of drawing an empty control. Layout uses the
/// same `ControlCard` (Views.swift:3585–3603) and `ControlSettingRow`
/// (Views.swift:3605–3629) as the rest of the window, so all sizes stay in
/// `prism_metrics.dart` with their source line.
extension _DataSections on _PrismSettingsWindowState {
  // ── Почта ────────────────────────────────────────────────────────────────

  Widget _mailContent() {
    final mail = _settings.mail;
    final cards = <Widget>[];
    if (_settings.mailLoading && mail == null) {
      return _SettingsCard(
        title: tr('settings.nav.mail.title'),
        children: <Widget>[
          _SettingsNote(
            tr('settings.mail.loading'),
            key: Key('settings_mail_loading'),
          ),
        ],
      );
    }
    if (_settings.mailError != null) {
      cards.add(
        _SettingsCard(
          title: tr('settings.mail.unavailable'),
          children: <Widget>[
            _SettingsNote(
              _settings.mailError!,
              key: const Key('settings_mail_error'),
              danger: true,
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
              child: Align(
                alignment: Alignment.centerLeft,
                child: _SettingsButton(
                  key: const Key('settings_mail_retry'),
                  label: tr('common.retry'),
                  onPressed: _settings.mailLoading ? null : _refreshMail,
                ),
              ),
            ),
          ],
        ),
      );
    }
    if (mail != null) {
      final hasAccount = mail.host.isNotEmpty || mail.username.isNotEmpty;
      cards.add(
        _SettingsCard(
          title: tr('settings.mail.account_card'),
          children: <Widget>[
            _SettingsRow(
              title: tr('settings.mail.state'),
              description: mail.configured
                  ? tr('settings.mail.state_ok_desc')
                  : tr('settings.mail.state_missing_desc'),
              control: Text(
                mail.configured
                    ? tr('settings.mail.configured')
                    : tr('settings.mail.not_configured'),
                key: const Key('settings_mail_status'),
                style: prismTextStyle(
                  size: 9,
                  weight: FontWeight.w500,
                  color: mail.configured
                      ? PrismColors.success
                      : PrismColors.muted,
                ),
              ),
            ),
            if (mail.host.isNotEmpty)
              _SettingsRow(
                title: tr('settings.mail.imap_server'),
                description: tr(
                  'settings.mail.port_from_core',
                  args: {'port': mail.port},
                ),
                control: Text(
                  '${mail.host}:${mail.port}',
                  key: const Key('settings_mail_host'),
                  style: prismMonoStyle(fontSize: 9, color: PrismColors.muted),
                ),
              ),
            if (mail.username.isNotEmpty)
              _SettingsRow(
                title: tr('settings.mail.mailbox'),
                description: tr('settings.mail.mailbox_desc'),
                control: Text(
                  mail.username,
                  key: const Key('settings_mail_username'),
                  style: prismMonoStyle(fontSize: 9, color: PrismColors.muted),
                ),
              ),
            if (mail.smtpHost.isNotEmpty)
              _SettingsRow(
                title: tr('settings.mail.smtp_server'),
                description: tr(
                  'settings.mail.smtp_desc',
                  args: {'port': mail.smtpPort},
                ),
                control: Text(
                  '${mail.smtpHost}:${mail.smtpPort}',
                  key: const Key('settings_mail_smtp'),
                  style: prismMonoStyle(fontSize: 9, color: PrismColors.muted),
                ),
              ),
            if (mail.from.isNotEmpty)
              _SettingsRow(
                title: tr('settings.mail.from'),
                description: tr('settings.mail.from_desc'),
                control: Text(
                  mail.from,
                  key: const Key('settings_mail_from'),
                  style: prismMonoStyle(fontSize: 9, color: PrismColors.muted),
                ),
              ),
            if (hasAccount)
              _SettingsRow(
                title: tr('settings.mail.default_folder'),
                description: tr('settings.mail.folder_desc'),
                control: Text(
                  mail.mailbox,
                  key: const Key('settings_mail_mailbox'),
                  style: prismTextStyle(size: 9, color: PrismColors.muted),
                ),
              ),
            _SettingsRow(
              title: tr('settings.mail.password'),
              description: mail.passwordSaved
                  ? tr('settings.mail.password_saved_desc')
                  : tr('settings.mail.password_missing_desc'),
              control: Text(
                mail.passwordSaved
                    ? tr('settings.mail.password_saved')
                    : tr('settings.mail.password_not_saved'),
                key: const Key('settings_mail_password'),
                style: prismTextStyle(
                  size: 9,
                  color: mail.passwordSaved
                      ? PrismColors.success
                      : PrismColors.muted,
                ),
              ),
            ),
          ],
        ),
      );
      if (!hasAccount && !mail.configured) {
        cards.add(
          _SettingsCard(
            title: tr('settings.mail.why_no_fields'),
            children: <Widget>[
              _SettingsNote(
                tr('settings.mail.config_missing_note'),
                key: Key('settings_mail_config_missing'),
              ),
            ],
          ),
        );
      }
    }

    if (_settings.mailSupported) {
      // The reference keeps the form open once an account exists; before that
      // it appears only after «Настроить», so an empty account is not a wall
      // of blank fields.
      final showForm = _mailEditing || mail?.configured == true;
      if (!showForm) {
        cards.add(
          _SettingsCard(
            title: tr('settings.mail.change_card'),
            children: <Widget>[
              _SettingsRow(
                title: tr('settings.mail.configure_account'),
                description: _mailStatus ?? tr('settings.mail.write_desc'),
                control: _SettingsButton(
                  key: const Key('settings_mail_edit'),
                  label: tr('settings.mail.configure'),
                  onPressed: _settings.mailSaving
                      ? null
                      : () => _refresh(() {
                          _mailEditing = true;
                          _mailStatus = null;
                        }),
                ),
              ),
            ],
          ),
        );
      } else {
        final result = _settings.mailTestResult;
        cards.add(
          _MailForm(
            key: ValueKey<String>('settings_mail_form_$_mailFormEpoch'),
            initial: mail ?? const PrismMailConfig(),
            saving: _settings.mailSaving,
            testing: _settings.mailTesting,
            loading: _settings.mailLoading,
            testMessage: result == null ? null : _mailTestText(result),
            testOk: result?['ok'] == true,
            testFolders: _mailTestFolders(result),
            status: _mailStatus,
            onSave: _saveMail,
            onTest: _testMail,
            onRefresh: _refreshMail,
          ),
        );
      }
    } else {
      cards.add(
        _SettingsCard(
          title: tr('settings.mail.read_only_card'),
          children: <Widget>[
            _SettingsNote(
              tr('settings.mail.read_only_note'),
              key: Key('settings_mail_read_only'),
            ),
          ],
        ),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: cards,
    );
  }

  Future<String?> _saveMail(PrismMailConfig config, String password) async {
    final error = await _settings.saveMail(config, password: password);
    if (!mounted) {
      return error;
    }
    _refresh(() {
      // The form owns the error line; the section keeps only the success note.
      _mailStatus = error == null ? tr('common.saved') : null;
      // A successful write keeps the form open even when the core still
      // reports the account as incomplete (no password yet), so the next
      // field is one tap away instead of behind «Настроить» again.
      _mailEditing = true;
      if (error == null) {
        _mailFormEpoch++;
      }
    });
    return error;
  }

  Future<void> _testMail(PrismMailConfig config, String password) async {
    await _settings.testMail(config, password: password);
  }

  Future<void> _refreshMail() async {
    await _settings.loadMail();
    if (!mounted) {
      return;
    }
    _refresh(() {
      _mailStatus = null;
      _mailFormEpoch++;
    });
  }

  String _mailTestFolders(Map<String, dynamic>? result) {
    if (result == null || result['ok'] != true) {
      return '';
    }
    final folders = result['folders'];
    if (folders is! List) {
      return '';
    }
    return folders.take(6).map((folder) => folder.toString()).join(', ');
  }

  String _mailTestText(Map<String, dynamic> result) {
    if (result['ok'] == true) {
      final folders = result['folder_count'];
      final count = folders is num ? folders.toInt() : 0;
      return tr('settings.mail.test_ok', args: {'count': count});
    }
    return switch (result['code']?.toString()) {
      'config_missing' => tr('settings.mail.test_config_missing'),
      'auth_failed' => tr('settings.mail.test_auth_failed'),
      'connection_failed' => tr('settings.mail.test_connection_failed'),
      'tls_required' => tr('settings.mail.test_tls_required'),
      'keychain_denied' => tr('settings.mail.test_keychain_denied'),
      'keychain_timeout' => tr('settings.mail.test_keychain_timeout'),
      'unsupported' => tr('settings.mail.test_unsupported'),
      _ =>
        result['detail']?.toString().trim().isNotEmpty == true
            ? tr(
                'settings.mail.test_failed_detail',
                args: {'detail': result['detail']},
              )
            : tr('settings.mail.test_failed'),
    };
  }

  // ── Режимы Core ──────────────────────────────────────────────────────────

  /// «Повторить» in «Режимы Core»: re-read the mode catalog, its action list
  /// for the open chat's mode and the per-mode default models in one go, so a
  /// failed first read cannot leave the page half-seeded.
  Future<void> _reloadModes() async {
    await _settings.loadModes(modeId: widget.controller.selectedModeId);
    await widget.controller.loadModeDefaultModels();
    if (mounted) {
      _refresh(() {});
    }
  }

  Widget _modesContent() {
    final modes = _settings.modes;
    final selectedId = widget.controller.selectedModeId;
    final selectedName = _settingsModeName(
      selectedId,
      widget.controller.selectedMode?.label ?? selectedId,
    );
    final actions = _settings.modeActions;
    final route = _settings.route;
    final provider = route.provider.trim();
    final models = route.models.isNotEmpty
        ? route.models
        : _settings.modelsFor(provider);
    final hasCatalog = models.isNotEmpty;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: <Widget>[
        _SettingsCard(
          title: tr('settings.modes.title'),
          children: <Widget>[
            if (_settings.modesLoading && modes.isEmpty)
              _SettingsNote(
                tr('settings.modes.loading'),
                key: Key('settings_modes_loading'),
              )
            else if (modes.isEmpty) ...<Widget>[
              _SettingsNote(
                _settings.modesError ?? tr('settings.modes.empty'),
                key: const Key('settings_modes_empty'),
                danger: _settings.modesError != null,
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 10),
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: _SettingsButton(
                    key: const Key('settings_modes_retry'),
                    label: tr('common.retry'),
                    onPressed: _settings.modesLoading ? null : _reloadModes,
                  ),
                ),
              ),
            ] else
              for (final mode in modes) ...<Widget>[
                _SettingsRow(
                  title: _settingsModeName(mode.id, mode.label),
                  description: _settingsModeDescription(mode.id),
                  control: mode.id == selectedId
                      ? Text(
                          tr('settings.modes.current_session'),
                          key: Key('settings_mode_state_${mode.id}'),
                          style: prismTextStyle(
                            size: 9,
                            weight: FontWeight.w500,
                            color: Theme.of(context).colorScheme.primary,
                          ),
                        )
                      : _SettingsButton(
                          key: Key('settings_mode_state_${mode.id}'),
                          label: tr('settings.modes.select'),
                          onPressed: () {
                            widget.controller.selectMode(mode.id);
                            _refresh(() {});
                            unawaited(_settings.loadModeActionsFor(mode.id));
                          },
                        ),
                ),
                _SettingsNote(
                  _modeCapabilitiesLabel(mode),
                  key: Key('settings_mode_capabilities_${mode.id}'),
                ),
                _SettingsRow(
                  title: tr('settings.modes.default_model'),
                  description: _modeDefaultModelHint(
                    mode: mode,
                    selection: widget.controller.modeDefaultModelFor(mode.id),
                    hasCatalog: hasCatalog,
                  ),
                  control: _modeDefaultModelSelect(
                    mode.id,
                    provider: provider,
                    models: models,
                    selection: widget.controller.modeDefaultModelFor(mode.id),
                  ),
                ),
              ],
            _SettingsRow(
              title: tr('settings.modes.coder_max'),
              description: tr('settings.modes.coder_max_note'),
              control: Text(
                tr('settings.modes.in_development'),
                key: const Key('settings_mode_coder_max_state'),
                style: prismTextStyle(size: 9, color: PrismColors.dim),
              ),
            ),
            if (widget.controller.modeDefaultModelsLoaded &&
                !widget.controller.modeDefaultModelsInCore)
              _SettingsNote(
                tr('settings.modes.stored_in_client'),
                key: const Key('settings_modes_storage'),
              ),
            if (widget.controller.modeDefaultModelsError != null)
              _SettingsNote(
                tr(
                  'settings.modes.storage_error',
                  args: <String, Object?>{
                    'error': widget.controller.modeDefaultModelsError,
                  },
                ),
                key: const Key('settings_modes_storage_error'),
                danger: true,
              ),
          ],
        ),
        _SettingsCard(
          title: tr(
            'settings.modes.actions_card',
            args: {'mode': selectedName},
          ),
          children: <Widget>[
            if (actions.isEmpty)
              _SettingsNote(
                _settings.modeActionsError ??
                    tr(
                      'settings.modes.actions_empty',
                      args: {'mode': selectedName},
                    ),
                key: const Key('settings_mode_actions_empty'),
                danger: _settings.modeActionsError != null,
              )
            else
              for (final action in actions)
                _SettingsRow(
                  title: action.title,
                  description: action.hint.isEmpty
                      ? action.id
                      : '${action.id} · ${action.hint}',
                  control: Text(
                    tr('settings.modes.read_only'),
                    key: Key('settings_mode_action_state_${action.id}'),
                    style: prismTextStyle(size: 9, color: PrismColors.dim),
                  ),
                ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.modes.switching_card'),
          children: <Widget>[
            _SettingsNote(
              tr('settings.modes.switching_note'),
              key: Key('settings_modes_read_only'),
            ),
          ],
        ),
      ],
    );
  }

  /// The five production names are the reference's own (`CoreModeID.title`),
  /// not the core's Russian labels. An unknown mode keeps the core's label so a
  /// future mode is never renamed by this client.
  String _settingsModeName(String id, String coreLabel) {
    switch (id) {
      case 'universal':
        return tr('settings.modes.name.universal');
      case 'coder':
      case 'coder-mini':
        return tr('settings.modes.name.coder');
      case 'research':
        return tr('settings.modes.name.research');
      case 'automation':
        return tr('settings.modes.name.automation');
      case 'documents':
        return tr('settings.modes.name.documents');
      default:
        return prismModeDisplayLabel(id, coreLabel);
    }
  }

  /// The reference descriptions from the task's screenshot. Unknown modes get
  /// no invented sentence, exactly like `modeDescription(_:)` in SwiftUI.
  String _settingsModeDescription(String id) {
    switch (id) {
      case 'universal':
        return tr('settings.modes.desc.universal');
      case 'coder':
      case 'coder-mini':
        return tr('settings.modes.desc.coder');
      case 'research':
        return tr('settings.modes.desc.research');
      case 'automation':
        return tr('settings.modes.desc.automation');
      case 'documents':
        return tr('settings.modes.desc.documents');
      default:
        return '';
    }
  }

  String _modeCapabilitiesLabel(PrismCoreMode mode) {
    if (mode.capabilities.isEmpty) {
      return tr('settings.modes.capabilities_empty_line');
    }
    return tr(
      'settings.modes.capabilities_line',
      args: <String, Object?>{
        'count': mode.capabilities.length,
        'list': mode.capabilities.join(', '),
      },
    );
  }

  String _modeDefaultModelHint({
    required PrismCoreMode mode,
    required PrismModeDefaultModel? selection,
    required bool hasCatalog,
  }) {
    if (!hasCatalog) {
      return tr('settings.modes.default_model_empty');
    }
    final name = _settingsModeName(mode.id, mode.label);
    if (selection == null) {
      return tr(
        'settings.modes.default_model_hint_unset',
        args: <String, Object?>{'mode': name},
      );
    }
    return tr(
      'settings.modes.default_model_hint_set',
      args: <String, Object?>{
        'mode': name,
        'model':
            '${_settings.providerLabel(selection.provider)} · '
            '${selection.model}',
      },
    );
  }

  /// The dropdown of the current provider's models. The first row is the
  /// explicit «Не задана» — choosing it clears the mode's default.
  Widget _modeDefaultModelSelect(
    String modeId, {
    required String provider,
    required List<ModelOption> models,
    required PrismModeDefaultModel? selection,
  }) {
    final selected = selection == null
        ? null
        : (provider: selection.provider, model: selection.model);
    // The saved pair is foreign when either half is not in this provider's
    // list. Comparing the model id alone hid an openrouter default behind an
    // anthropic model with the same id: the dropdown painted «Не задана» while
    // the hint above promised that default.
    final selectionInList =
        selection != null &&
        selection.provider == provider &&
        models.any((model) => model.id == selection.model);
    final options = <({({String provider, String model}) value, String label})>[
      (value: (provider: '', model: ''), label: tr('settings.modes.not_set')),
      for (final model in models)
        (value: (provider: provider, model: model.id), label: model.label),
      // A default saved against a provider the current catalog does not list
      // stays visible; it is never silently replaced by "Не задана".
      if (selection != null && !selectionInList)
        (
          value: (provider: selection.provider, model: selection.model),
          label:
              '${selection.model} · '
              '${_settings.providerLabel(selection.provider)} · '
              '${tr('settings.modes.not_in_list')}',
        ),
    ];
    return _SettingsSelect<({String provider, String model})>(
      key: Key('settings_mode_default_model_$modeId'),
      value: selected,
      hint: tr('settings.modes.not_set'),
      options: options,
      enabled: models.isNotEmpty || selection != null,
      onChanged: (value) {
        if (value == null) {
          return;
        }
        if (value.provider.isEmpty) {
          unawaited(widget.controller.clearModeDefaultModel(modeId));
          _refresh(() {});
          return;
        }
        unawaited(
          widget.controller.setModeDefaultModel(
            modeId,
            PrismModeDefaultModel(provider: value.provider, model: value.model),
          ),
        );
        _refresh(() {});
      },
    );
  }

  // ── Расход ───────────────────────────────────────────────────────────────

  Widget _costsContent() {
    final usage = _settings.usage;
    final snapshot = _settings.usageSnapshot;
    final limit = _settings.snapshot.settings.usageLimitUsd;
    final warningEnabled = _settings.snapshot.settings.usageWarningEnabled;
    final sessionModel = snapshot != null && snapshot.model.isNotEmpty
        ? snapshot.model
        : _settings.route.model;
    final price = _settings.usagePriceFor(
      _usagePriceProviderFor(sessionModel),
      sessionModel,
    );
    final estimate = snapshot == null
        ? null
        : estimatePrismUsageCost(snapshot: snapshot, price: price);
    final coreCost = snapshot != null && snapshot.hasCoreCost
        ? snapshot.estimatedCostUsd
        : null;
    final effectiveCost =
        estimate?.totalCostUsd ??
        (coreCost == null ? 0.0 : roundPrismUsd4(coreCost));
    final warningLevel = prismUsageWarningLevel(
      costUsd: effectiveCost,
      limitUsd: limit,
      enabled: warningEnabled,
    );

    if (_settings.usageError != null && usage == null) {
      return _SettingsCard(
        title: tr('settings.usage.no_data'),
        children: <Widget>[
          _SettingsNote(
            _settings.usageError!,
            key: const Key('settings_usage_error'),
            danger: true,
          ),
          _SettingsNote(
            _usageReason(usage),
            key: const Key('settings_usage_reason'),
          ),
          _SettingsRow(
            title: tr('settings.usage.retry_title'),
            description: tr('settings.usage.retry_desc'),
            control: _SettingsButton(
              key: const Key('settings_usage_retry'),
              label: tr('settings.usage.retry'),
              onPressed: () => unawaited(_reloadUsageSection()),
              prominent: true,
            ),
          ),
        ],
      );
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: <Widget>[
        _SettingsCard(
          title: tr('settings.usage.counters_card'),
          children: <Widget>[
            if (_settings.usageLoading && usage == null)
              _SettingsNote(
                tr('settings.usage.loading'),
                key: const Key('settings_usage_profile_loading'),
              )
            else if (usage == null || !usage.available)
              _SettingsNote(
                _usageReason(usage),
                key: const Key('settings_usage_profile_empty'),
              )
            else ...<Widget>[
              _SettingsRow(
                title: tr('settings.usage.sessions'),
                description: tr('settings.usage.sessions_desc'),
                control: _UsageValue(
                  _formatTokens(usage.sessions),
                  key: const Key('settings_usage_profile_sessions'),
                ),
              ),
              _SettingsRow(
                title: tr('settings.usage.requests'),
                description: tr('settings.usage.requests_desc'),
                control: _UsageValue(
                  _formatTokens(usage.requests),
                  key: const Key('settings_usage_profile_requests'),
                ),
              ),
              _SettingsRow(
                title: tr('settings.usage.input'),
                description: tr('settings.usage.input_desc'),
                control: _UsageValue(
                  _formatTokens(usage.inputTokens),
                  key: const Key('settings_usage_profile_input'),
                ),
              ),
              _SettingsRow(
                title: tr('settings.usage.output'),
                description: tr('settings.usage.output_desc'),
                control: _UsageValue(
                  _formatTokens(usage.outputTokens),
                  key: const Key('settings_usage_profile_output'),
                ),
              ),
              _SettingsRow(
                title: tr('settings.usage.total'),
                description: tr('settings.usage.total_desc'),
                control: _UsageValue(
                  _formatTokens(usage.totalTokens),
                  key: const Key('settings_usage_profile_total'),
                ),
              ),
              _SettingsRow(
                title: tr('settings.usage.cost'),
                description: _profileCostDescription(usage),
                control: _UsageValue(
                  usage.costStatus == 'unknown' || usage.costUsd <= 0
                      ? tr('settings.usage.cost_not_calculated')
                      : _formatCost(usage.costUsd),
                  key: const Key('settings_usage_profile_cost'),
                  dim: usage.costStatus == 'unknown' || usage.costUsd <= 0,
                ),
              ),
            ],
            _SettingsNote(
              tr('settings.usage.source_note'),
              key: const Key('settings_usage_source_note'),
            ),
          ],
        ),
        if (warningLevel != PrismUsageWarningLevel.normal)
          _UsageWarningBanner(
            level: warningLevel,
            costUsd: effectiveCost,
            limitUsd: limit ?? 0,
          ),
        _SettingsCard(
          title: tr('settings.usage.limit_card'),
          children: <Widget>[
            _SettingsRow(
              title: tr('settings.usage.limit_title'),
              description: tr('settings.usage.limit_desc'),
              control: Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 6,
                children: <Widget>[
                  SizedBox(
                    width: 108,
                    child: _SettingsTextField(
                      key: const Key('settings_usage_limit'),
                      controller: _usageLimitInput,
                      focusNode: _usageLimitFocus,
                      hint: tr('settings.usage.limit_hint'),
                      decimal: true,
                    ),
                  ),
                  _SettingsButton(
                    key: const Key('settings_usage_limit_apply'),
                    label: tr('settings.usage.apply'),
                    prominent: true,
                    onPressed: () => unawaited(_applyUsageLimitDraft()),
                  ),
                ],
              ),
            ),
            if (_settings.usageLimitError != null)
              _SettingsNote(
                _settings.usageLimitError!,
                key: const Key('settings_usage_limit_error'),
                danger: true,
              ),
            if (_usageActionError != null)
              _SettingsNote(
                _usageActionError!,
                key: const Key('settings_usage_action_error'),
                danger: true,
              ),
            if (_usageActionStatus != null)
              _SettingsNote(
                _usageActionStatus!,
                key: const Key('settings_usage_action_status'),
              ),
            _SettingsRow(
              title: tr('settings.usage.warning_title'),
              description: tr('settings.usage.warning_desc'),
              control: _SettingsToggle(
                key: const Key('settings_usage_warning_toggle'),
                value: warningEnabled,
                label: tr('settings.usage.warning_title'),
                onChanged: (value) => unawaited(_setUsageWarning(value)),
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.usage.prices_card'),
          children: <Widget>[
            _SettingsNote(
              tr('settings.usage.prices_note'),
              key: const Key('settings_usage_prices_note'),
            ),
            if (_settings.usagePricesLoading && _settings.usagePrices.isEmpty)
              _SettingsNote(
                tr('settings.usage.prices_loading'),
                key: const Key('settings_usage_prices_loading'),
              ),
            if (_settings.usagePricesError != null) ...<Widget>[
              _SettingsNote(
                _settings.usagePricesError!,
                key: const Key('settings_usage_prices_error'),
                danger: true,
              ),
              _SettingsRow(
                title: tr('settings.usage.retry_title'),
                description: tr('settings.usage.retry_desc'),
                control: _SettingsButton(
                  key: const Key('settings_usage_prices_retry'),
                  label: tr('settings.usage.retry'),
                  onPressed: () => unawaited(_reloadUsageSection()),
                ),
              ),
            ],
            if (_usagePricesActionError != null)
              _SettingsNote(
                _usagePricesActionError!,
                key: const Key('settings_usage_prices_action_error'),
                danger: true,
              ),
            if (_usageRows().isEmpty)
              _SettingsNote(
                tr('settings.usage.prices_empty'),
                key: const Key('settings_usage_prices_empty'),
              ),
            for (final row in _usageRows()) _usagePriceEditor(row),
          ],
        ),
        _SettingsCard(
          title: tr('settings.usage.current_card'),
          children: <Widget>[
            if (_settings.usageSessionMissing)
              _SettingsNote(
                tr('settings.usage.session_missing'),
                key: const Key('settings_usage_session_missing'),
              ),
            if (_settings.usageSnapshotLoading)
              _SettingsNote(
                tr('settings.usage.loading'),
                key: const Key('settings_usage_loading'),
              ),
            if (_settings.usageSnapshotError != null) ...<Widget>[
              _SettingsNote(
                _settings.usageSnapshotError!,
                key: const Key('settings_usage_snapshot_error'),
                danger: true,
              ),
              _SettingsRow(
                title: tr('settings.usage.retry_title'),
                description: tr('settings.usage.retry_desc'),
                control: _SettingsButton(
                  key: const Key('settings_usage_snapshot_retry'),
                  label: tr('settings.usage.retry'),
                  onPressed: () => unawaited(_refreshUsageSession()),
                ),
              ),
            ],
            _SettingsRow(
              title: tr('settings.usage.requests'),
              description: tr('settings.usage.requests_desc'),
              control: _UsageValue(
                _formatTokens(snapshot?.apiCalls ?? 0),
                key: const Key('settings_usage_current_requests'),
              ),
            ),
            _SettingsRow(
              title: tr('settings.usage.input'),
              description: tr('settings.usage.input_desc'),
              control: _UsageValue(
                _formatTokens(snapshot?.inputTokens ?? 0),
                key: const Key('settings_usage_current_input'),
              ),
            ),
            _SettingsRow(
              title: tr('settings.usage.output'),
              description: tr('settings.usage.output_desc'),
              control: _UsageValue(
                _formatTokens(snapshot?.outputTokens ?? 0),
                key: const Key('settings_usage_current_output'),
              ),
            ),
            _SettingsRow(
              title: tr('settings.usage.reasoning'),
              description: tr('settings.usage.reasoning_desc'),
              control: _UsageValue(
                _formatTokens(snapshot?.reasoningTokens ?? 0),
                key: const Key('settings_usage_current_reasoning'),
              ),
            ),
            _SettingsRow(
              title: tr('settings.usage.cache'),
              description: tr('settings.usage.cache_desc'),
              control: _UsageValue(
                tr(
                  'settings.usage.cache_value',
                  args: <String, Object?>{
                    'read': _formatTokens(snapshot?.cacheReadTokens ?? 0),
                    'write': _formatTokens(snapshot?.cacheWriteTokens ?? 0),
                  },
                ),
                key: const Key('settings_usage_current_cache'),
              ),
            ),
            _SettingsRow(
              title: tr('settings.usage.total'),
              description: tr('settings.usage.total_desc'),
              control: _UsageValue(
                _formatTokens(snapshot?.totalTokens ?? 0),
                key: const Key('settings_usage_current_total'),
              ),
            ),
            _SettingsRow(
              title: tr('settings.usage.cost'),
              description: estimate != null
                  ? tr('settings.usage.cost_user_desc')
                  : tr('settings.usage.cost_no_price_desc'),
              control: estimate != null
                  ? _UsageValue(
                      _formatCost(estimate.totalCostUsd),
                      key: const Key('settings_usage_current_cost'),
                      accent: true,
                    )
                  : _UsageValue(
                      tr('settings.usage.price_not_set'),
                      key: const Key('settings_usage_current_cost'),
                      dim: true,
                    ),
            ),
            if (coreCost != null)
              _SettingsRow(
                title: tr('settings.usage.cost_tariff'),
                description: tr('settings.usage.cost_tariff_desc'),
                control: _UsageValue(
                  _formatCost(coreCost),
                  key: const Key('settings_usage_core_cost'),
                ),
              ),
            _SettingsRow(
              title: tr('settings.usage.refresh_title'),
              description: tr('settings.usage.refresh_desc'),
              control: _SettingsButton(
                key: const Key('settings_usage_refresh'),
                label: _settings.usageSnapshotLoading
                    ? tr('settings.usage.refreshing')
                    : tr('settings.usage.refresh'),
                onPressed: _settings.usageSnapshotLoading
                    ? null
                    : () => unawaited(_refreshUsageSession()),
              ),
            ),
          ],
        ),
      ],
    );
  }

  /// One editable price pair: a model plus «за 1 млн входных/выходных».
  Widget _usagePriceEditor(_UsagePriceRow row) {
    final key = _usageRowKey(row.provider, row.model);
    final input = _usageInputControllers.putIfAbsent(
      key,
      () => TextEditingController(),
    );
    final output = _usageOutputControllers.putIfAbsent(
      key,
      () => TextEditingController(),
    );
    final saving = _usageSavingPriceKeys.contains(key);
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        PrismMetrics.controlRowHorizontalPadding,
        2,
        PrismMetrics.controlRowHorizontalPadding,
        10,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 4,
        children: <Widget>[
          Row(
            children: <Widget>[
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    Text(
                      row.model,
                      style: prismTextStyle(
                        size: PrismMetrics.controlRowTitleSize,
                        weight: FontWeight.w500,
                      ),
                    ),
                    Text(
                      row.provider.isEmpty
                          ? tr('settings.usage.provider_unknown')
                          : _settings.providerLabel(row.provider),
                      style: prismTextStyle(
                        size: PrismMetrics.controlRowDescriptionSize,
                        color: PrismColors.dim,
                      ),
                    ),
                  ],
                ),
              ),
              if (saving)
                Text(
                  tr('settings.usage.saving'),
                  key: Key('settings_usage_price_saving_$key'),
                  style: prismTextStyle(size: 8, color: PrismColors.dim),
                ),
            ],
          ),
          Row(
            spacing: 8,
            children: <Widget>[
              Expanded(
                child: _usagePriceField(
                  label: tr('settings.usage.price_input_label'),
                  fieldKey: Key('settings_usage_price_${key}_input'),
                  controller: input,
                  onChanged: () => _scheduleUsagePriceSave(row),
                ),
              ),
              Expanded(
                child: _usagePriceField(
                  label: tr('settings.usage.price_output_label'),
                  fieldKey: Key('settings_usage_price_${key}_output'),
                  controller: output,
                  onChanged: () => _scheduleUsagePriceSave(row),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _usagePriceField({
    required String label,
    required Key fieldKey,
    required TextEditingController controller,
    required VoidCallback onChanged,
  }) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      spacing: 3,
      children: <Widget>[
        Text(label, style: prismTextStyle(size: 8, color: PrismColors.dim)),
        _SettingsTextField(
          key: fieldKey,
          controller: controller,
          hint: '0.00',
          decimal: true,
          onChanged: (_) => onChanged(),
        ),
      ],
    );
  }

  static String _usageRowKey(String provider, String model) {
    final raw = '${provider}_$model';
    return raw.replaceAll(RegExp(r'[^A-Za-z0-9]+'), '_');
  }

  /// The provider that owns *model* in this profile.
  ///
  /// `prism.usage.snapshot` reports the model but not its provider, and the
  /// route may already point at another provider after a model switch. The
  /// profile usage report still knows which provider actually billed the
  /// model, so a price is looked up there first and only then falls back to
  /// the current route.
  String _usagePriceProviderFor(String model) {
    final wanted = model.trim().toLowerCase();
    if (wanted.isNotEmpty) {
      for (final row in _settings.usage?.models ?? const <PrismUsageModel>[]) {
        if (row.model.trim().toLowerCase() == wanted &&
            row.provider.trim().isNotEmpty) {
          return row.provider;
        }
      }
    }
    return _settings.route.provider;
  }

  /// Current model first, then measured models, then any saved price row so a
  /// price can still be edited after the profile store forgot the model.
  List<_UsagePriceRow> _usageRows() {
    final rows = <_UsagePriceRow>[];
    final seen = <String>{};
    void add(String provider, String model) {
      final trimmedModel = model.trim();
      if (trimmedModel.isEmpty) {
        return;
      }
      final key =
          '${provider.trim().toLowerCase()}\u0000${trimmedModel.toLowerCase()}';
      if (!seen.add(key)) {
        return;
      }
      rows.add(_UsagePriceRow(provider.trim(), trimmedModel));
    }

    add(_settings.route.provider, _settings.route.model);
    final snapshotModel = _settings.usageSnapshot?.model ?? '';
    add(
      _usagePriceProviderFor(
        snapshotModel.isEmpty ? _settings.route.model : snapshotModel,
      ),
      snapshotModel.isEmpty ? _settings.route.model : snapshotModel,
    );
    for (final model in _settings.usage?.models ?? const <PrismUsageModel>[]) {
      add(
        model.provider.isEmpty ? _settings.route.provider : model.provider,
        model.model,
      );
    }
    for (final price in _settings.usagePrices) {
      add(price.provider, price.model);
    }
    return rows;
  }

  /// Copy values from Core into the drafts without overwriting a focused
  /// limit field. Price fields are seeded once per row; their own save echo
  /// must not move the caret.
  void _seedUsageDrafts({bool force = false}) {
    final settings = _settings.snapshot.settings;
    final limit = settings.usageLimitUsd;
    if (force || !_usageDraftsSeeded) {
      _usageLimitInput.text = limit == null ? '' : formatPrismPriceInput(limit);
      _coreUsageLimit = limit;
      _usageDraftsSeeded = true;
    } else if (limit != _coreUsageLimit) {
      final previous = _coreUsageLimit == null
          ? ''
          : formatPrismPriceInput(_coreUsageLimit!);
      _coreUsageLimit = limit;
      if (!_usageLimitFocus.hasFocus ||
          _usageLimitInput.text.trim() == previous) {
        _usageLimitInput.text = limit == null
            ? ''
            : formatPrismPriceInput(limit);
      }
    }
    for (final row in _usageRows()) {
      final key = _usageRowKey(row.provider, row.model);
      final price = _settings.usagePriceFor(row.provider, row.model);
      final input = _usageInputControllers.putIfAbsent(
        key,
        () => TextEditingController(),
      );
      final output = _usageOutputControllers.putIfAbsent(
        key,
        () => TextEditingController(),
      );
      final isNew = input.text.isEmpty && output.text.isEmpty;
      if (!force && !isNew) {
        continue;
      }
      input.text = price == null
          ? ''
          : formatPrismPriceInput(price.inputPerMillionUsd);
      output.text = price == null
          ? ''
          : formatPrismPriceInput(price.outputPerMillionUsd);
    }
  }

  void _syncUsageDrafts() {
    _seedUsageDrafts();
  }

  Future<void> _reloadUsageSection() async {
    _usageDraftsSeeded = false;
    _usageActionStatus = null;
    _usageActionError = null;
    _usagePricesActionError = null;
    final ids = await widget.controller.usageSessionIds();
    if (!mounted) {
      return;
    }
    await _settings.loadUsage(
      runtimeSessionId: ids?.runtimeId,
      sessionId: ids?.storedId,
    );
    if (!mounted) {
      return;
    }
    _seedUsageDrafts(force: true);
    _refresh(() {});
  }

  Future<void> _refreshUsageSession() async {
    _usageActionError = null;
    final ids = await widget.controller.usageSessionIds();
    if (!mounted) {
      return;
    }
    if (ids == null) {
      await _reloadUsageSection();
      return;
    }
    await _settings.refreshSessionUsage(
      runtimeSessionId: ids.runtimeId,
      sessionId: ids.storedId,
    );
    if (!mounted) {
      return;
    }
    _seedUsageDrafts(force: true);
    _refresh(() {});
  }

  Future<void> _applyUsageLimitDraft() async {
    _usageActionStatus = null;
    _usageActionError = null;
    final raw = _usageLimitInput.text.trim().replaceAll(',', '.');
    if (raw.isEmpty) {
      final ok = await _settings.applyUsageLimit(null);
      if (!mounted) {
        return;
      }
      _seedUsageDrafts(force: true);
      _refresh(() {
        _usageActionStatus = ok ? tr('settings.usage.limit_cleared') : null;
      });
      return;
    }
    final value = double.tryParse(raw);
    if (value == null || !value.isFinite || value < 0 || value > 1000000) {
      _refresh(() {
        _usageActionError = tr('settings.usage.limit_invalid');
      });
      return;
    }
    final ok = await _settings.applyUsageLimit(value);
    if (!mounted) {
      return;
    }
    _seedUsageDrafts(force: true);
    _refresh(() {
      _usageActionStatus = ok ? tr('settings.usage.limit_saved') : null;
    });
  }

  Future<void> _setUsageWarning(bool enabled) async {
    _usageActionStatus = null;
    _usageActionError = null;
    await _settings.setUsageWarningEnabled(enabled);
    if (!mounted) {
      return;
    }
    _refresh(() {});
  }

  void _scheduleUsagePriceSave(_UsagePriceRow row) {
    // The section promises «сохранение сразу»: every edit sends the whole list.
    // The controller ignores an out-of-order response, so a fast typist cannot
    // make an older price overwrite a newer one.
    unawaited(_saveUsagePrice(row));
  }

  Future<void> _saveUsagePrice(_UsagePriceRow row) async {
    final key = _usageRowKey(row.provider, row.model);
    final inputText = (_usageInputControllers[key]?.text ?? '')
        .trim()
        .replaceAll(',', '.');
    final outputText = (_usageOutputControllers[key]?.text ?? '')
        .trim()
        .replaceAll(',', '.');
    final hasInput = inputText.isNotEmpty;
    final hasOutput = outputText.isNotEmpty;
    if (!hasInput && !hasOutput) {
      final next = <PrismUsagePrice>[
        for (final price in _settings.usagePrices)
          if (!price.matches(row.provider, row.model)) price,
      ];
      _usageSavingPriceKeys.add(key);
      _usagePricesActionError = null;
      _refresh(() {});
      await _settings.saveUsagePrices(next);
      _usageSavingPriceKeys.remove(key);
      if (mounted) {
        _refresh(() {});
      }
      return;
    }
    final input = double.tryParse(hasInput ? inputText : '0');
    final output = double.tryParse(hasOutput ? outputText : '0');
    if (input == null ||
        output == null ||
        !input.isFinite ||
        !output.isFinite ||
        input < 0 ||
        output < 0 ||
        input > 1000000 ||
        output > 1000000) {
      _refresh(() {
        _usagePricesActionError = tr('settings.usage.prices_invalid');
      });
      return;
    }
    final next = <PrismUsagePrice>[];
    var replaced = false;
    for (final price in _settings.usagePrices) {
      if (price.matches(row.provider, row.model)) {
        next.add(
          PrismUsagePrice(
            provider: row.provider,
            model: row.model,
            inputPerMillionUsd: input,
            outputPerMillionUsd: output,
          ),
        );
        replaced = true;
      } else {
        next.add(price);
      }
    }
    if (!replaced) {
      next.add(
        PrismUsagePrice(
          provider: row.provider,
          model: row.model,
          inputPerMillionUsd: input,
          outputPerMillionUsd: output,
        ),
      );
    }
    _usageSavingPriceKeys.add(key);
    _usagePricesActionError = null;
    _refresh(() {});
    final ok = await _settings.saveUsagePrices(next);
    _usageSavingPriceKeys.remove(key);
    if (!mounted) {
      return;
    }
    _refresh(() {
      if (ok) {
        _usagePricesActionError = null;
      } else {
        final stored = _settings.usagePriceFor(row.provider, row.model);
        _usageInputControllers[key]?.text = stored == null
            ? ''
            : formatPrismPriceInput(stored.inputPerMillionUsd);
        _usageOutputControllers[key]?.text = stored == null
            ? ''
            : formatPrismPriceInput(stored.outputPerMillionUsd);
      }
    });
  }

  String _profileCostDescription(PrismUsageReport? usage) {
    return switch (usage?.costStatus) {
      'recorded' => tr('settings.usage.cost_recorded_desc'),
      'estimated' => tr('settings.usage.cost_estimated_desc'),
      _ => tr('settings.usage.cost_unknown_desc'),
    };
  }

  String _usageReason(PrismUsageReport? usage) {
    return switch (usage?.reason) {
      'state_store_unavailable' => tr('settings.usage.reason.state_store'),
      'no_sessions' => tr('settings.usage.reason.no_sessions'),
      'no_usage' => tr('settings.usage.reason.no_usage'),
      _ => tr('settings.usage.reason.unknown'),
    };
  }

  // ── Диагностика ──────────────────────────────────────────────────────────

  Widget _diagnosticsContent() {
    final about = _settings.coreInfo;
    final version = about?['version']?.toString().trim() ?? '';
    final profile = about?['profile_home']?.toString().trim() ?? '';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: <Widget>[
        _SettingsCard(
          title: tr('settings.diagnostics.connection_card'),
          children: <Widget>[
            _SettingsRow(
              title: 'Prism Core / Gateway',
              description: tr('settings.diagnostics.channel_state'),
              control: _DiagnosticsConnectionStatus(
                connected: widget.controller.isConnected,
                status: widget.controller.coreStatus,
              ),
            ),
            _SettingsRow(
              title: tr('settings.diagnostics.check'),
              description:
                  _settings.connectionCheckMessage ??
                  tr('settings.diagnostics.check_desc'),
              control: _SettingsButton(
                key: const Key('settings_diagnostics_check'),
                label: _settings.checkingConnection
                    ? tr('settings.diagnostics.checking')
                    : tr('settings.diagnostics.check_button'),
                onPressed: _settings.checkingConnection
                    ? null
                    : () => _settings.checkConnection(),
              ),
            ),
            _SettingsRow(
              title: tr('settings.diagnostics.core_version'),
              description: _settings.coreLoading
                  ? tr('settings.core.loading')
                  : about == null
                  ? (_settings.coreError ?? tr('settings.diagnostics.not_yet'))
                  : tr('settings.diagnostics.from_about'),
              control: Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 6,
                children: <Widget>[
                  Text(
                    version.isEmpty ? tr('common.not_reported_f') : version,
                    key: const Key('settings_diagnostics_core_version'),
                    style: prismMonoStyle(
                      fontSize: 9,
                      color: version.isEmpty
                          ? PrismColors.dim
                          : PrismColors.muted,
                    ),
                  ),
                  if (about == null)
                    _SettingsButton(
                      key: const Key('settings_diagnostics_retry'),
                      label: tr('common.retry'),
                      onPressed: _settings.coreLoading
                          ? null
                          : () => unawaited(_settings.loadCoreInfo()),
                    ),
                ],
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.diagnostics.card'),
          children: <Widget>[
            _SettingsRow(
              title: tr('settings.diagnostics.check_all'),
              description: tr('settings.diagnostics.check_all_desc'),
              control: _SettingsButton(
                key: const Key('settings_diagnostics_check_all'),
                label: _settings.diagnosticsCheckRunning
                    ? tr('settings.diagnostics.checking')
                    : tr('settings.diagnostics.check_all_button'),
                onPressed: _settings.diagnosticsCheckRunning
                    ? null
                    : () => _runDiagnosticsCheck(),
              ),
            ),
            _diagnosticsCheckSection(),
            _DiagnosticsDisclosure(
              key: const Key('settings_diagnostics_errors_section'),
              title: tr('settings.diagnostics.errors.title'),
              expanded: _diagnosticsErrorsExpanded,
              onToggle: () => _refresh(
                () => _diagnosticsErrorsExpanded = !_diagnosticsErrorsExpanded,
              ),
              child: _diagnosticsErrorList(),
            ),
            KeyedSubtree(
              key: _diagnosticsKindsKey,
              child: _DiagnosticsDisclosure(
                key: const Key('settings_diagnostics_kinds_section'),
                title: tr('settings.diagnostics.kinds.title'),
                expanded: _diagnosticsKindsExpanded,
                onToggle: () => _refresh(
                  () => _diagnosticsKindsExpanded = !_diagnosticsKindsExpanded,
                ),
                child: _diagnosticsKindList(),
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.diagnostics.log_card'),
          children: <Widget>[
            _SettingsRow(
              title: tr('settings.diagnostics.log_path'),
              description: tr('settings.diagnostics.log_desc'),
              control: SelectableText(
                widget.controller.gateway.logPath.isEmpty
                    ? tr('common.not_reported_m')
                    : widget.controller.gateway.logPath,
                key: const Key('settings_diagnostics_log_path'),
                style: prismMonoStyle(fontSize: 9, color: PrismColors.muted),
              ),
            ),
            _SettingsRow(
              title: tr('settings.diagnostics.profile'),
              description: tr('settings.diagnostics.profile_desc'),
              control: SelectableText(
                profile.isEmpty ? tr('common.not_reported_m') : profile,
                key: const Key('settings_diagnostics_profile'),
                style: prismMonoStyle(fontSize: 9, color: PrismColors.muted),
              ),
            ),
            _SettingsRow(
              title: tr('settings.diagnostics.copy_card'),
              description:
                  _diagnosticsStatus ?? tr('settings.diagnostics.copy_desc'),
              control: _SettingsButton(
                key: const Key('settings_diagnostics_copy'),
                label: tr('settings.diagnostics.copy_button'),
                prominent: true,
                onPressed: _copyDiagnosticsReport,
              ),
            ),
          ],
        ),
      ],
    );
  }

  Future<void> _runDiagnosticsCheck() async {
    _refresh(() => _diagnosticsCheckStatus = null);
    await _settings.runDiagnosticsCheck();
  }

  /// The check's report: one row per point, a pass/fail summary and the copy
  /// button. Nothing here is derived from a key — only a verdict and a path.
  Widget _diagnosticsCheckSection() {
    final report = _settings.diagnosticsCheck;
    final error = _settings.diagnosticsCheckError;
    if (report == null) {
      if (error != null) {
        return _SettingsNote(
          error,
          key: const Key('settings_diagnostics_check_all_error'),
          danger: true,
        );
      }
      return _SettingsNote(
        tr('settings.diagnostics.check_all_waiting'),
        key: const Key('settings_diagnostics_check_all_waiting'),
      );
    }
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        PrismMetrics.controlRowHorizontalPadding,
        0,
        PrismMetrics.controlRowHorizontalPadding,
        PrismMetrics.controlRowVerticalPadding,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 6,
        children: <Widget>[
          Column(
            key: const Key('settings_diagnostics_check_results'),
            crossAxisAlignment: CrossAxisAlignment.stretch,
            spacing: 5,
            children: <Widget>[
              for (final item in report.items)
                _DiagnosticsCheckRow(
                  key: Key('settings_diagnostics_check_item_${item.id}'),
                  item: item,
                ),
              Text(
                report.ok
                    ? tr(
                        'settings.diagnostics.check_all_summary_ok',
                        args: <String, Object?>{
                          'passed': report.passed,
                          'total': report.total,
                        },
                      )
                    : tr(
                        'settings.diagnostics.check_all_summary_fail',
                        args: <String, Object?>{
                          'passed': report.passed,
                          'total': report.total,
                        },
                      ),
                key: const Key('settings_diagnostics_check_summary'),
                style: prismTextStyle(
                  size: 9.5,
                  weight: FontWeight.w500,
                  color: report.ok ? PrismColors.success : PrismColors.danger,
                ),
              ),
            ],
          ),
          Row(
            children: <Widget>[
              Expanded(
                child: Text(
                  _diagnosticsCheckStatus ?? '',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  textAlign: TextAlign.right,
                  style: prismTextStyle(size: 9, color: PrismColors.dim),
                ),
              ),
              const SizedBox(width: 8),
              _SettingsButton(
                key: const Key('settings_diagnostics_check_copy'),
                label: tr('settings.diagnostics.copy_check_report'),
                onPressed: () => _copyDiagnosticsCheckReport(report),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Future<void> _copyDiagnosticsCheckReport(
    PrismDiagnosticsCheckReport report,
  ) async {
    await Clipboard.setData(ClipboardData(text: report.toText()));
    if (!mounted) {
      return;
    }
    _refresh(
      () => _diagnosticsCheckStatus = tr(
        'settings.diagnostics.check_report_copied',
      ),
    );
  }

  Widget _diagnosticsErrorList() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: 6,
      children: <Widget>[
        Padding(
          padding: const EdgeInsets.fromLTRB(
            PrismMetrics.controlRowHorizontalPadding,
            0,
            PrismMetrics.controlRowHorizontalPadding,
            2,
          ),
          child: Row(
            children: <Widget>[
              _SettingsSegmented<PrismDiagnosticsPeriod>(
                key: const Key('settings_diagnostics_errors_filter'),
                value: _settings.diagnosticsPeriod,
                width: 246,
                options: <({PrismDiagnosticsPeriod value, String label})>[
                  for (final period in PrismDiagnosticsPeriod.values)
                    (value: period, label: period.label),
                ],
                onChanged: (period) =>
                    _settings.loadDiagnosticsErrors(period: period),
              ),
            ],
          ),
        ),
        if (_settings.diagnosticsErrorsLoading)
          _SettingsNote(
            tr('settings.diagnostics.errors.loading'),
            key: const Key('settings_diagnostics_errors_loading'),
          )
        else if (_settings.diagnosticsErrorsError != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(
              PrismMetrics.controlRowHorizontalPadding,
              0,
              PrismMetrics.controlRowHorizontalPadding,
              PrismMetrics.controlRowVerticalPadding,
            ),
            child: Row(
              spacing: 10,
              children: <Widget>[
                Expanded(
                  child: Text(
                    _settings.diagnosticsErrorsError!,
                    key: const Key('settings_diagnostics_errors_error'),
                    style: prismTextStyle(
                      size: 10,
                      height: 1.45,
                      color: PrismColors.danger,
                    ),
                  ),
                ),
                _SettingsButton(
                  key: const Key('settings_diagnostics_errors_retry'),
                  label: tr('settings.diagnostics.errors.retry'),
                  onPressed: () => _settings.loadDiagnosticsErrors(),
                ),
              ],
            ),
          )
        else if (_settings.diagnosticsErrors.isEmpty)
          _SettingsNote(
            tr('settings.diagnostics.errors.empty'),
            key: const Key('settings_diagnostics_errors_empty'),
          )
        else
          for (final (index, entry) in _settings.diagnosticsErrors.indexed)
            _DiagnosticsErrorRow(
              key: Key('settings_diagnostics_error_$index'),
              entry: entry,
              onTap: () => _showDiagnosticsKind(entry.code),
            ),
      ],
    );
  }

  /// A tapped journal entry selects its kind: the description section opens
  /// and that row is highlighted. An unknown code does nothing (there is no
  /// row to point at). The second tap on the same entry is a no-op highlight,
  /// not a crash or a toggle.
  void _showDiagnosticsKind(String code) {
    if (prismDiagnosticsKindFor(code) == null) {
      return;
    }
    _refresh(() {
      _diagnosticsSelectedCode = code;
      _diagnosticsKindsExpanded = true;
    });
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final context = _diagnosticsKindsKey.currentContext;
      if (context == null || !mounted) {
        return;
      }
      Scrollable.ensureVisible(
        context,
        alignment: 0.08,
        duration: PrismMetrics.fastTransition,
        curve: Curves.easeOutCubic,
      );
    });
  }

  Widget _diagnosticsKindList() {
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        PrismMetrics.controlRowHorizontalPadding,
        0,
        PrismMetrics.controlRowHorizontalPadding,
        PrismMetrics.controlRowVerticalPadding,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        spacing: 6,
        children: <Widget>[
          for (final kind in prismDiagnosticsKinds)
            _DiagnosticsKindRow(
              key: Key('settings_diagnostics_kind_${kind.code}'),
              kind: kind,
              highlighted: _diagnosticsSelectedCode == kind.code,
            ),
        ],
      ),
    );
  }

  String _diagnosticsReportText() {
    final about = _settings.coreInfo;
    final version = about?['version']?.toString().trim() ?? '';
    final provider = about?['provider']?.toString().trim() ?? '';
    final model = about?['model']?.toString().trim() ?? '';
    final level = about?['reasoning_level']?.toString().trim() ?? '';
    final profile = about?['profile_home']?.toString().trim() ?? '';
    final check =
        _settings.connectionCheckMessage ?? tr('settings.diagnostics.not_run');
    return <String>[
      'Prism Agent ${PrismAppInfo.displayVersion}',
      tr(
        'settings.diagnostics.report_core',
        args: {
          'value': about == null
              ? tr('settings.diagnostics.unavailable')
              : 'Prism Core $version',
        },
      ),
      tr(
        'settings.diagnostics.report_channel',
        args: {'value': _coreStatusLabel(widget.controller.coreStatus)},
      ),
      tr('settings.diagnostics.report_check', args: {'value': check}),
      tr(
        'settings.diagnostics.report_provider',
        args: {
          'value': provider.isEmpty ? tr('common.not_reported_m') : provider,
        },
      ),
      tr(
        'settings.diagnostics.report_model',
        args: {'value': model.isEmpty ? tr('common.not_reported_f') : model},
      ),
      tr(
        'settings.diagnostics.report_level',
        args: {
          'value': level.isEmpty
              ? tr('common.not_reported_m')
              : _PrismSettingsWindowState._reasoningLabel(level),
        },
      ),
      tr(
        'settings.diagnostics.report_profile',
        args: {
          'value': profile.isEmpty ? tr('common.not_reported_m') : profile,
        },
      ),
      tr(
        'settings.diagnostics.report_log',
        args: {'value': widget.controller.gateway.logPath},
      ),
      tr(
        'settings.diagnostics.report_rpc',
        args: {'count': _settings.rpcMethods.length},
      ),
    ].join('\n');
  }

  Future<void> _copyDiagnosticsReport() async {
    await Clipboard.setData(ClipboardData(text: _diagnosticsReportText()));
    if (!mounted) {
      return;
    }
    _refresh(
      () => _diagnosticsStatus = tr('settings.diagnostics.report_copied'),
    );
  }

  String _coreStatusLabel(CoreStatus status) {
    return switch (status) {
      CoreStatus.connected => tr('settings.status.connected_lower'),
      CoreStatus.connecting => tr('settings.status.connecting_lower'),
      CoreStatus.disconnected => tr('settings.status.disconnected_lower'),
    };
  }

  // ── Prism Core ───────────────────────────────────────────────────────────

  Widget _coreContent() {
    final about = _settings.coreInfo;
    final version = about?['version']?.toString().trim() ?? '';
    final level = about?['reasoning_level']?.toString().trim() ?? '';
    final profile = about?['profile_home']?.toString().trim() ?? '';
    final route = _settings.coreRoute;
    final routeError = _settings.coreRouteError;
    final routeProvider = route?.provider.trim() ?? '';
    final routeModel = route?.model.trim() ?? '';
    // Core's own credential verdict. A keyless default (`source: default`)
    // names a configured provider that cannot serve a turn; that is exactly
    // the stale zai route the person never connected, so it is never painted.
    final keyMissing =
        route != null && route.authenticatedReported && !route.authenticated;
    final providerText = route == null
        ? tr('common.not_reported_m')
        : keyMissing || routeProvider.isEmpty
        ? tr('settings.core.no_key')
        : routeProvider;
    final modelText = route == null || keyMissing || routeModel.isEmpty
        ? '—'
        : routeModel;
    final checking = _settings.checkingConnection;
    final connected =
        _settings.connectionCheckOk ?? widget.controller.isConnected;
    final connectionLabel = checking
        ? tr('settings.core.checking')
        : connected
        ? tr('settings.about.core_connected')
        : tr('settings.about.core_disconnected');
    final snapshot = _settings.usageSnapshot;
    final hasSession = !_settings.usageSessionMissing;
    final cost = snapshot != null && snapshot.hasCoreCost
        ? _formatCost(snapshot.estimatedCostUsd)
        : null;
    final methods = _settings.rpcMethods;
    final needle = _coreMethodsSearch.text.trim().toLowerCase();
    final filtered = needle.isEmpty
        ? methods
        : methods
              .where((method) => method.toLowerCase().contains(needle))
              .toList(growable: false);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: <Widget>[
        _SettingsCard(
          title: tr('settings.core.info_card'),
          children: <Widget>[
            if (_settings.coreLoading && about == null)
              _SettingsNote(
                tr('settings.core.loading'),
                key: Key('settings_core_loading'),
              )
            else if (about == null) ...<Widget>[
              _SettingsNote(
                _settings.coreError ?? tr('settings.core.empty'),
                key: const Key('settings_core_error'),
                danger: true,
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 10),
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: _SettingsButton(
                    key: const Key('settings_core_retry'),
                    label: tr('common.retry'),
                    onPressed: _settings.coreLoading
                        ? null
                        : () => unawaited(_settings.loadCoreInfo()),
                  ),
                ),
              ),
            ],
            _SettingsRow(
              title: tr('settings.core.version'),
              description: tr('settings.core.version_desc'),
              control: Text(
                version.isEmpty ? tr('common.not_reported_f') : version,
                key: const Key('settings_core_version'),
                style: prismMonoStyle(
                  fontSize: 9,
                  color: version.isEmpty ? PrismColors.dim : PrismColors.muted,
                ),
              ),
            ),
            _SettingsRow(
              title: tr('settings.core.provider_route'),
              description: tr('settings.core.provider_route_desc'),
              control: Text(
                providerText,
                key: const Key('settings_core_provider'),
                style: prismTextStyle(
                  size: 9,
                  color: route == null || keyMissing
                      ? PrismColors.dim
                      : PrismColors.muted,
                ),
              ),
            ),
            _SettingsRow(
              title: tr('settings.core.model'),
              description: tr('settings.core.model_route_desc'),
              control: Text(
                modelText,
                key: const Key('settings_core_model'),
                style: prismTextStyle(
                  size: 9,
                  color: modelText == '—' ? PrismColors.dim : PrismColors.muted,
                ),
              ),
            ),
            _SettingsRow(
              title: tr('settings.core.level'),
              description: tr('settings.core.level_desc'),
              control: Text(
                level.isEmpty
                    ? tr('common.not_reported_m')
                    : _PrismSettingsWindowState._reasoningLabel(level),
                key: const Key('settings_core_level'),
                style: prismTextStyle(size: 9, color: PrismColors.muted),
              ),
            ),
            _SettingsRow(
              title: tr('settings.diagnostics.profile'),
              description: tr('settings.diagnostics.profile_desc'),
              control: SelectableText(
                profile.isEmpty ? tr('common.not_reported_m') : profile,
                key: const Key('settings_core_profile'),
                style: prismMonoStyle(
                  fontSize: 9,
                  color: profile.isEmpty ? PrismColors.dim : PrismColors.muted,
                ),
              ),
            ),
            if (routeError != null)
              _SettingsNote(
                routeError,
                key: const Key('settings_core_route_error'),
                danger: true,
              ),
            if (keyMissing)
              _SettingsNote(
                tr('settings.core.no_key_note'),
                key: const Key('settings_core_no_key'),
              ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.core.link_card'),
          children: <Widget>[
            _SettingsRow(
              title: 'Prism Core / Gateway',
              description: tr('settings.core.link_state'),
              control: Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 6,
                children: <Widget>[
                  Container(
                    width: PrismMetrics.connectionDotSize,
                    height: PrismMetrics.connectionDotSize,
                    decoration: BoxDecoration(
                      color: checking
                          ? PrismColors.dim
                          : connected
                          ? PrismColors.success
                          : PrismColors.danger,
                      shape: BoxShape.circle,
                    ),
                  ),
                  Text(
                    connectionLabel,
                    key: const Key('settings_core_connection'),
                    style: prismTextStyle(
                      size: 9,
                      weight: FontWeight.w500,
                      color: checking
                          ? PrismColors.muted
                          : connected
                          ? PrismColors.success
                          : PrismColors.danger,
                    ),
                  ),
                ],
              ),
            ),
            _SettingsRow(
              title: tr('settings.core.check'),
              description: tr('settings.core.check_desc'),
              control: _SettingsButton(
                key: const Key('settings_core_check'),
                label: checking
                    ? tr('settings.core.checking')
                    : tr('settings.core.check'),
                onPressed: checking ? null : () => _settings.checkConnection(),
              ),
            ),
            if (checking)
              _SettingsNote(
                tr('settings.core.checking'),
                key: const Key('settings_core_check_waiting'),
              )
            else if (_settings.connectionCheckOk == true)
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  PrismMetrics.controlRowHorizontalPadding,
                  0,
                  PrismMetrics.controlRowHorizontalPadding,
                  PrismMetrics.controlRowVerticalPadding,
                ),
                child: Text(
                  tr(
                    'settings.core.check_ms',
                    args: <String, Object?>{
                      'ms': _settings.connectionCheckMs == 0
                          ? '<1'
                          : '${_settings.connectionCheckMs}',
                    },
                  ),
                  key: const Key('settings_core_check_ms'),
                  style: prismTextStyle(
                    size: 10,
                    height: 1.45,
                    color: PrismColors.success,
                  ),
                ),
              )
            else if (_settings.connectionCheckOk == false)
              _SettingsNote(
                _settings.connectionCheckMessage ??
                    tr('settings.core.check_failed'),
                key: const Key('settings_core_check_error'),
                danger: true,
              ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.core.usage_card'),
          children: <Widget>[
            if (_settings.usageSnapshotLoading)
              _SettingsNote(
                tr('settings.usage.loading'),
                key: const Key('settings_core_usage_loading'),
              ),
            if (_settings.usageSnapshotError != null) ...<Widget>[
              _SettingsNote(
                _settings.usageSnapshotError!,
                key: const Key('settings_core_usage_error'),
                danger: true,
              ),
              _SettingsRow(
                title: tr('settings.core.usage_retry_title'),
                description: tr('settings.core.usage_retry_desc'),
                control: _SettingsButton(
                  key: const Key('settings_core_usage_retry'),
                  label: tr('settings.core.usage_retry'),
                  onPressed: () => unawaited(_reloadCoreUsage()),
                ),
              ),
            ],
            if (!hasSession && !_settings.usageSnapshotLoading)
              _SettingsNote(
                tr('settings.usage.session_missing'),
                key: const Key('settings_core_usage_missing'),
              ),
            _SettingsRow(
              title: tr('settings.core.usage_cost'),
              description: tr('settings.core.usage_cost_desc'),
              control: _UsageValue(
                cost ?? '—',
                key: const Key('settings_core_usage_cost'),
                accent: cost != null,
                dim: cost == null,
              ),
            ),
            _SettingsRow(
              title: tr('settings.core.usage_requests'),
              description: tr('settings.core.usage_requests_desc'),
              control: _UsageValue(
                snapshot == null ? '—' : _formatTokens(snapshot.apiCalls),
                key: const Key('settings_core_usage_requests'),
                dim: snapshot == null,
              ),
            ),
            if (snapshot != null && !snapshot.hasCoreCost)
              _SettingsNote(
                tr('settings.core.usage_no_cost'),
                key: const Key('settings_core_usage_no_cost'),
              ),
            _SettingsRow(
              title: tr('settings.core.usage_refresh_title'),
              description: tr('settings.core.usage_refresh_desc'),
              control: _SettingsButton(
                key: const Key('settings_core_usage_refresh'),
                label: _settings.usageSnapshotLoading
                    ? tr('settings.usage.refreshing')
                    : tr('settings.core.usage_refresh'),
                onPressed: _settings.usageSnapshotLoading
                    ? null
                    : () => unawaited(_reloadCoreUsage()),
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.core.rpc_card'),
          children: <Widget>[
            _SettingsRow(
              title: tr('settings.core.rpc_methods'),
              description:
                  _settings.rpcError ?? tr('settings.core.rpc_list_desc'),
              control: Text(
                '${methods.length}',
                key: const Key('settings_core_rpc_count'),
                style: prismMonoStyle(fontSize: 10, color: PrismColors.muted),
              ),
            ),
            if (_settings.coreLoading && methods.isEmpty)
              _SettingsNote(
                tr('settings.core.rpc_loading'),
                key: const Key('settings_core_rpc_loading'),
              )
            else if (methods.isNotEmpty) ...<Widget>[
              Padding(
                padding: const EdgeInsets.fromLTRB(
                  PrismMetrics.controlRowHorizontalPadding,
                  0,
                  PrismMetrics.controlRowHorizontalPadding,
                  8,
                ),
                child: _SettingsTextField(
                  key: const Key('settings_core_methods_search'),
                  controller: _coreMethodsSearch,
                  hint: tr('settings.core.rpc_search_hint'),
                ),
              ),
              if (filtered.isEmpty)
                _SettingsNote(
                  tr('settings.core.rpc_search_empty'),
                  key: const Key('settings_core_methods_empty'),
                )
              else
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    PrismMetrics.controlRowHorizontalPadding,
                    0,
                    PrismMetrics.controlRowHorizontalPadding,
                    PrismMetrics.controlRowVerticalPadding,
                  ),
                  child: Wrap(
                    key: const Key('settings_core_rpc_list'),
                    spacing: 6,
                    runSpacing: 6,
                    children: <Widget>[
                      for (final method in filtered)
                        Container(
                          // `shortcutRow` key chip — Views.swift:5639–5642:
                          // 7/3 pt padding, 5 pt radius.
                          padding: const EdgeInsets.symmetric(
                            horizontal: 7,
                            vertical: 3,
                          ),
                          decoration: BoxDecoration(
                            color: PrismColors.background,
                            borderRadius: BorderRadius.circular(5),
                            border: Border.all(color: PrismColors.line),
                          ),
                          child: Text(
                            method,
                            style: prismMonoStyle(
                              fontSize: 9,
                              color: PrismColors.muted,
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
            ] else if (_settings.rpcError != null) ...<Widget>[
              _SettingsNote(
                _settings.rpcError!,
                key: const Key('settings_core_rpc_error'),
                danger: true,
              ),
              _SettingsRow(
                title: tr('settings.core.rpc_retry_title'),
                description: tr('settings.core.rpc_retry_desc'),
                control: _SettingsButton(
                  key: const Key('settings_core_rpc_retry'),
                  label: tr('settings.core.rpc_retry'),
                  prominent: true,
                  onPressed: () => unawaited(_settings.loadCoreInfo()),
                ),
              ),
            ],
          ],
        ),
      ],
    );
  }

  /// Read the active session's counters for the Core card.
  ///
  /// `prism.usage.snapshot` needs the runtime/stored pair; a draft returns
  /// `null` from the controller and the card says the counter does not exist
  /// yet instead of drawing a zero that was never measured.
  Future<void> _reloadCoreUsage() async {
    final ids = await widget.controller.usageSessionIds();
    if (!mounted) {
      return;
    }
    await _settings.loadSessionUsage(
      runtimeSessionId: ids?.runtimeId,
      sessionId: ids?.storedId,
    );
    if (!mounted) {
      return;
    }
    _refresh(() {});
  }

  static String _formatTokens(int value) {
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

  /// `$0.0123` under one dollar, `$12.34` at and above it — the reference's
  /// `formattedCost` (PrismUsageCost.swift:100–104). One implementation lives
  /// in `usage_pricing.dart` so the warning banner and this row cannot drift.
  static String _formatCost(double value) => formatPrismUsd(value);
}

/// One editable model row in «Цены для расчёта».
class _UsagePriceRow {
  const _UsagePriceRow(this.provider, this.model);

  final String provider;
  final String model;
}

/// A noticeable line above the cards when the session crossed 80 %/100 % of
/// the user's limit. It is never painted for an unset or disabled limit.
class _UsageWarningBanner extends StatelessWidget {
  const _UsageWarningBanner({
    required this.level,
    required this.costUsd,
    required this.limitUsd,
  });

  final PrismUsageWarningLevel level;
  final double costUsd;
  final double limitUsd;

  @override
  Widget build(BuildContext context) {
    final exceeded = level == PrismUsageWarningLevel.exceeded;
    final message = exceeded
        ? tr(
            'settings.usage.warning_exceeded',
            args: <String, Object?>{
              'cost': formatPrismUsd(costUsd),
              'limit': formatPrismUsd(limitUsd),
            },
          )
        : tr(
            'settings.usage.warning_approaching',
            args: <String, Object?>{
              'cost': formatPrismUsd(costUsd),
              'limit': formatPrismUsd(limitUsd),
            },
          );
    return Container(
      key: const Key('settings_usage_warning'),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
      decoration: BoxDecoration(
        color: PrismColors.danger.withValues(alpha: exceeded ? 0.16 : 0.09),
        borderRadius: BorderRadius.circular(PrismMetrics.controlCardRadius),
        border: Border.all(
          color: PrismColors.danger.withValues(alpha: exceeded ? 0.65 : 0.4),
        ),
      ),
      child: Row(
        spacing: 8,
        children: <Widget>[
          Icon(
            exceeded
                ? Icons.warning_amber_rounded
                : Icons.notifications_active_outlined,
            size: 14,
            color: PrismColors.danger,
          ),
          Expanded(
            child: Text(
              message,
              style: prismTextStyle(
                size: 10,
                weight: FontWeight.w600,
                height: 1.35,
                color: PrismColors.danger,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// A full-width paragraph inside a `ControlCard`: 13 pt side padding, 10 pt
/// body, 1.45 line height (the same body copy used by `_SettingsCard` notes).
class _SettingsNote extends StatelessWidget {
  const _SettingsNote(this.text, {super.key, this.danger = false});

  final String text;
  final bool danger;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        PrismMetrics.controlRowHorizontalPadding,
        0,
        PrismMetrics.controlRowHorizontalPadding,
        PrismMetrics.controlRowVerticalPadding,
      ),
      child: Text(
        text,
        style: prismTextStyle(
          size: 10,
          height: 1.45,
          color: danger ? PrismColors.danger : PrismColors.muted,
        ),
      ),
    );
  }
}

/// A monospaced counter: 10 pt semibold, tabular digits (Views.swift:5092–5098
/// and 5553–5589 use the same 10 pt semibold monospaced counter style). The
/// 120 pt right-aligned column keeps numbers on one edge like the reference.
class _UsageValue extends StatelessWidget {
  const _UsageValue(
    this.value, {
    super.key,
    this.accent = false,
    this.dim = false,
  });

  final String value;
  final bool accent;
  final bool dim;

  @override
  Widget build(BuildContext context) {
    // 0.1.11.8: the row pins its control to the right edge, so the counter is
    // its own fixed 120 pt column instead of `double.infinity` (which now
    // means "fill the row"). The number still ends flush with the card edge.
    return SizedBox(
      width: 120,
      child: Text(
        value,
        textAlign: TextAlign.right,
        style: prismMonoStyle(
          fontSize: 10,
          fontWeight: FontWeight.w600,
          color: accent
              ? Theme.of(context).colorScheme.primary
              : dim
              ? PrismColors.dim
              : PrismColors.text,
        ),
      ),
    );
  }
}

/// `connectionStatus` — Views.swift:5646–5654: 7 pt dot, 9 pt medium label.
class _DiagnosticsConnectionStatus extends StatelessWidget {
  const _DiagnosticsConnectionStatus({
    required this.connected,
    required this.status,
  });

  final bool connected;
  final CoreStatus status;

  @override
  Widget build(BuildContext context) {
    final label = switch (status) {
      CoreStatus.connected => tr('settings.status.connected'),
      CoreStatus.connecting => tr('settings.status.connecting'),
      CoreStatus.disconnected => tr('settings.status.disconnected'),
    };
    return Row(
      mainAxisSize: MainAxisSize.min,
      spacing: 6,
      children: <Widget>[
        Container(
          width: PrismMetrics.connectionDotSize,
          height: PrismMetrics.connectionDotSize,
          decoration: BoxDecoration(
            color: connected ? PrismColors.success : PrismColors.dim,
            shape: BoxShape.circle,
          ),
        ),
        Text(
          label,
          key: const Key('settings_diagnostics_connection'),
          style: prismTextStyle(
            size: 9,
            weight: FontWeight.w500,
            color: connected ? PrismColors.success : PrismColors.muted,
          ),
        ),
      ],
    );
  }
}

/// A `DisclosureGroup` from the reference (Views.swift:5363–5377): one header
/// row that folds its content, 13 pt inset like every `ControlCard` child.
class _DiagnosticsDisclosure extends StatelessWidget {
  const _DiagnosticsDisclosure({
    super.key,
    required this.title,
    required this.expanded,
    required this.onToggle,
    required this.child,
  });

  final String title;
  final bool expanded;
  final VoidCallback onToggle;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        Semantics(
          button: true,
          expanded: expanded,
          label: title,
          child: PrismPressable(
            onPressed: onToggle,
            builder: (context, hovered, focused) => Container(
              decoration: BoxDecoration(
                color: hovered
                    ? PrismColors.ink(
                        alpha: PrismMetrics.rowHoverFillOpacity / 2,
                      )
                    : Colors.transparent,
                border: Border(
                  top: BorderSide(
                    color: PrismColors.ink(
                      alpha: PrismMetrics.controlRowDividerOpacity,
                    ),
                  ),
                ),
              ),
              padding: const EdgeInsets.symmetric(
                horizontal: PrismMetrics.controlRowHorizontalPadding,
                vertical: 9,
              ),
              child: Row(
                spacing: 6,
                children: <Widget>[
                  Icon(
                    expanded
                        ? Icons.expand_less_rounded
                        : Icons.expand_more_rounded,
                    size: 14,
                    color: focused
                        ? Theme.of(context).colorScheme.primary
                        : PrismColors.muted,
                  ),
                  Expanded(
                    child: Text(
                      title,
                      style: prismTextStyle(size: 12, weight: FontWeight.w500),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
        if (expanded) child,
      ],
    );
  }
}

/// One verdict of «Проверить всё»: a state icon, the check's title with its
/// verdict and the core's detail line underneath.
class _DiagnosticsCheckRow extends StatelessWidget {
  const _DiagnosticsCheckRow({super.key, required this.item});

  final PrismDiagnosticsCheckItem item;

  @override
  Widget build(BuildContext context) {
    final color = item.ok ? PrismColors.success : PrismColors.danger;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      spacing: 6,
      children: <Widget>[
        Padding(
          padding: const EdgeInsets.only(top: 1),
          child: Icon(
            item.ok
                ? Icons.check_circle_outline_rounded
                : Icons.error_outline_rounded,
            size: 12,
            color: color,
          ),
        ),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 1,
            children: <Widget>[
              Text(
                '${item.localizedTitle}: ${item.stateLabel}',
                style: prismTextStyle(
                  size: 9.5,
                  weight: FontWeight.w500,
                  color: color,
                ),
              ),
              Text(
                item.detail,
                maxLines: 3,
                overflow: TextOverflow.ellipsis,
                style: prismTextStyle(
                  size: 9,
                  height: 1.35,
                  color: PrismColors.dim,
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

/// One journal record: `dd.MM.yyyy HH:mm:ss`, the chat and the message.
/// Tapping an entry with a known code points «Описание ошибок» at that kind.
class _DiagnosticsErrorRow extends StatelessWidget {
  const _DiagnosticsErrorRow({
    super.key,
    required this.entry,
    required this.onTap,
  });

  final PrismDiagnosticsError entry;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final kind = prismDiagnosticsKindFor(entry.code);
    return PrismPressable(
      onPressed: kind == null ? null : onTap,
      builder: (context, hovered, focused) => Container(
        color: hovered && kind != null
            ? PrismColors.ink(alpha: PrismMetrics.rowHoverFillOpacity)
            : Colors.transparent,
        padding: const EdgeInsets.symmetric(
          horizontal: PrismMetrics.controlRowHorizontalPadding,
          vertical: 4,
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          spacing: 2,
          children: <Widget>[
            Row(
              spacing: 6,
              children: <Widget>[
                Text(
                  entry.formattedTime,
                  style: prismMonoStyle(fontSize: 9, color: PrismColors.dim),
                ),
                Expanded(
                  child: Text(
                    entry.chatLabel,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: prismTextStyle(size: 9, color: PrismColors.muted),
                  ),
                ),
                if (kind != null)
                  _DiagnosticsCodeChip(text: kind.label, highlighted: focused),
              ],
            ),
            Text(
              entry.message,
              maxLines: 3,
              overflow: TextOverflow.ellipsis,
              style: prismTextStyle(
                size: 9.5,
                height: 1.35,
                color: PrismColors.text,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// One of the twelve kinds: the code, its title and the explanation. A record
/// that points here paints the row with the accent so the match is obvious.
class _DiagnosticsKindRow extends StatelessWidget {
  const _DiagnosticsKindRow({
    super.key,
    required this.kind,
    required this.highlighted,
  });

  final PrismDiagnosticsKind kind;
  final bool highlighted;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return AnimatedContainer(
      duration: PrismMetrics.fastTransition,
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 5),
      decoration: BoxDecoration(
        color: highlighted
            ? accent.withValues(alpha: 0.12)
            : Colors.transparent,
        borderRadius: BorderRadius.circular(5),
        border: Border.all(
          color: highlighted
              ? accent.withValues(alpha: 0.55)
              : Colors.transparent,
        ),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 8,
        children: <Widget>[
          _DiagnosticsCodeChip(text: kind.label, highlighted: highlighted),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              spacing: 1,
              children: <Widget>[
                Text(
                  kind.title,
                  style: prismTextStyle(size: 10, weight: FontWeight.w500),
                ),
                Text(
                  kind.hint,
                  style: prismTextStyle(
                    size: 9,
                    height: 1.35,
                    color: PrismColors.muted,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

/// The code as the reference shows it: `401`, `500/502/503/504`, `timeout`.
class _DiagnosticsCodeChip extends StatelessWidget {
  const _DiagnosticsCodeChip({required this.text, this.highlighted = false});

  final String text;
  final bool highlighted;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 2),
      decoration: BoxDecoration(
        color: PrismColors.background,
        borderRadius: BorderRadius.circular(4),
        border: Border.all(
          color: highlighted ? accent.withValues(alpha: 0.6) : PrismColors.line,
        ),
      ),
      child: Text(
        text,
        style: prismMonoStyle(
          fontSize: 8.5,
          color: highlighted ? accent : PrismColors.muted,
        ),
      ),
    );
  }
}
