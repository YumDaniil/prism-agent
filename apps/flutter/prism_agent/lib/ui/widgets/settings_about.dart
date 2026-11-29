part of 'settings_window.dart';

/// Release notes larger than this are cut for the first paint. GitHub accepts
/// bodies up to 125 000 characters; laying all of them out at once makes the
/// settings window hitch, while the person usually needs the first screen.
/// «Показать целиком» keeps the full text one click away.
const int _releaseNotesPreviewLimit = 20000;

/// «Сочетания клавиш» and «О программе».
///
/// Shortcut rows are the reference's `shortcutRow`
/// (Views.swift:5634–5644): 10.5 pt action, 10 pt monospaced key, 13/11 pt
/// padding and a 5.5%-white divider. Every row listed here is wired in
/// `PrismShortcuts`, `PrismComposer` or the macOS app menu.
extension _ShortcutsAndAboutSections on _PrismSettingsWindowState {
  Widget _shortcutsContent() {
    final hotKey = widget.controller.hotKey;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: [
        _SettingsCard(
          title: tr('settings.nav.shortcuts.title'),
          children: [
            const _ShortcutHeader(),
            for (final row in prismShortcutRows)
              _ShortcutRow(
                key: Key('settings_shortcut_${row.id}'),
                title: row.title,
                keys: row.keys,
              ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.shortcuts.hotkey_card'),
          children: [
            _SettingsRow(
              title: tr('settings.shortcuts.hotkey_toggle'),
              description: tr('settings.shortcuts.hotkey_toggle_desc'),
              control: _SettingsToggle(
                key: const Key('settings_hotkey_toggle'),
                value: hotKey.enabled,
                label: tr('settings.shortcuts.hotkey_toggle'),
                enabled: hotKey.supported,
                onChanged: (value) => unawaited(hotKey.setEnabled(value)),
              ),
            ),
            _SettingsRow(
              title: tr('settings.shortcuts.hotkey_current'),
              description: _hotKeyStatusText(hotKey),
              control: _HotKeyBadge(
                key: const Key('settings_hotkey_current'),
                // The badge names what the runner actually holds, not the
                // chord the person tried last. After a refused registration
                // this is the old working shortcut (or the muted fallback when
                // nothing is registered at all).
                spec: hotKey.activeSpec ?? hotKey.spec,
                active: hotKey.status == PrismHotKeyStatus.active,
              ),
            ),
            _SettingsRow(
              title: tr('settings.shortcuts.hotkey_new'),
              description: tr('settings.shortcuts.hotkey_note'),
              control: Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 8,
                children: [
                  _HotKeyRecorder(
                    key: const Key('settings_hotkey_recorder'),
                    hotKey: hotKey,
                    enabled: hotKey.supported,
                    onRecordingStarted: () => _setHotKeyError(null),
                    onCaptureFailed: () => _setHotKeyError(
                      tr('settings.shortcuts.hotkey_error_capture'),
                    ),
                    onCaptured: _applyHotKey,
                    onRejected: _rejectHotKey,
                  ),
                  _SettingsButton(
                    key: const Key('settings_hotkey_reset'),
                    label: tr('settings.shortcuts.hotkey_reset'),
                    onPressed: hotKey.supported
                        ? () {
                            _setHotKeyError(null);
                            unawaited(hotKey.reset());
                          }
                        : null,
                  ),
                ],
              ),
            ),
            if (_hotKeyDraftError != null)
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 12),
                child: Text(
                  _hotKeyDraftError!,
                  key: const Key('settings_hotkey_error'),
                  style: prismTextStyle(
                    size: 10,
                    height: 1.45,
                    color: PrismColors.danger,
                  ),
                ),
              ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.shortcuts.scope_card'),
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
              child: Text(
                tr('settings.shortcuts.scope_desc'),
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

  void _onHotKeyChanged() {
    _refresh(() {});
  }

  void _setHotKeyError(String? message) {
    if (_hotKeyDraftError == message) {
      return;
    }
    _refresh(() => _hotKeyDraftError = message);
  }

  void _rejectHotKey(PrismHotKeyError error) {
    _setHotKeyError(_hotKeyErrorText(error));
  }

  Future<void> _applyHotKey(PrismHotKeySpec spec) async {
    _setHotKeyError(null);
    final accepted = await widget.controller.hotKey.applySpec(spec);
    if (!mounted) {
      return;
    }
    if (!accepted) {
      final code = widget.controller.hotKey.errorCode;
      if (code == 'hotkey_taken') {
        _setHotKeyError(
          tr(
            widget.controller.hotKey.activeSpec == null
                ? 'settings.shortcuts.hotkey_status_taken'
                : 'settings.shortcuts.hotkey_status_taken_previous',
          ),
        );
      } else {
        _setHotKeyError(tr('settings.shortcuts.hotkey_status_failed'));
      }
    }
  }

  String _hotKeyStatusText(PrismGlobalHotKeyController hotKey) {
    final base = switch (hotKey.status) {
      PrismHotKeyStatus.off => tr('settings.shortcuts.hotkey_status_off'),
      PrismHotKeyStatus.unsupported => tr(
        'settings.shortcuts.hotkey_status_unsupported',
      ),
      PrismHotKeyStatus.active => tr(
        'settings.shortcuts.hotkey_status_active',
        args: {'spec': (hotKey.activeSpec ?? hotKey.spec).displayText},
      ),
      PrismHotKeyStatus.error =>
        hotKey.errorCode == 'hotkey_taken'
            ? tr(
                hotKey.activeSpec == null
                    ? 'settings.shortcuts.hotkey_status_taken'
                    : 'settings.shortcuts.hotkey_status_taken_previous',
              )
            : tr('settings.shortcuts.hotkey_status_failed'),
    };
    if (!hotKey.specRecovered ||
        hotKey.status == PrismHotKeyStatus.unsupported) {
      return base;
    }
    // The row must not present ⌥⌘P as a stored choice when the file held an
    // unreadable value; say that the fallback replaced it.
    return '$base ${tr('settings.shortcuts.hotkey_status_recovered', args: {'spec': PrismHotKeySpec.defaultSpec.displayText})}';
  }

  String _hotKeyErrorText(PrismHotKeyError error) {
    return switch (error) {
      PrismHotKeyError.empty => tr('settings.shortcuts.hotkey_error_empty'),
      PrismHotKeyError.missingKey => tr(
        'settings.shortcuts.hotkey_error_missing_key',
      ),
      PrismHotKeyError.missingModifier => tr(
        'settings.shortcuts.hotkey_error_missing_modifier',
      ),
      PrismHotKeyError.reserved => tr(
        'settings.shortcuts.hotkey_error_reserved',
      ),
      PrismHotKeyError.unknownKey => tr(
        'settings.shortcuts.hotkey_error_unknown',
      ),
    };
  }

  /// `ControlCard` Views.swift:4844–4895 with `ControlSettingRow` sizing
  /// (3605–3629); the connection dot is `connectionStatus` 5646–5654.
  ///
  /// Order follows the merged brief: identity and release actions, optional
  /// notes, core connection, then the profile the core serves. Every value in
  /// the bottom two cards comes from `prism.about.get`; nothing is read from a
  /// local settings cache, so a route changed elsewhere is never painted stale.
  Widget _aboutContent() {
    final about = _about;
    final coreVersion = about?['version']?.toString().trim() ?? '';
    final provider = about?['provider']?.toString().trim() ?? '';
    final model = about?['model']?.toString().trim() ?? '';
    final profileHome = about?['profile_home']?.toString().trim() ?? '';
    final connected = _coreCheckOk ?? widget.controller.isConnected;
    final stateLabel = _coreChecking
        ? tr('settings.about.core_checking')
        : connected
        ? tr('settings.about.core_connected')
        : tr('settings.about.core_disconnected');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: [
        _SettingsCard(
          title: tr('settings.shortcuts.info_card'),
          children: [
            _SettingsRow(
              title: tr('settings.shortcuts.app'),
              description: '${PrismAppInfo.appName} · ${PrismAppInfo.platform}',
              control: Text(
                PrismAppInfo.displayVersion,
                key: const Key('settings_about_app_version'),
                style: prismMonoStyle(fontSize: 9, color: PrismColors.muted),
              ),
            ),
            _SettingsRow(
              title: tr('settings.shortcuts.build'),
              description: tr('settings.shortcuts.build_desc'),
              control: Text(
                '${PrismAppInfo.build}',
                key: const Key('settings_about_build'),
                style: prismMonoStyle(fontSize: 9, color: PrismColors.muted),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(
                PrismMetrics.controlRowHorizontalPadding,
                0,
                PrismMetrics.controlRowHorizontalPadding,
                10,
              ),
              child: Row(
                spacing: 8,
                children: [
                  _SettingsButton(
                    key: const Key('settings_about_check_version'),
                    label: tr('settings.about.check_version'),
                    prominent: true,
                    onPressed: _versionChecking ? null : _checkVersion,
                  ),
                  _SettingsButton(
                    key: const Key('settings_about_whats_new'),
                    label: tr('settings.about.whats_new'),
                    onPressed: _notesLoading ? null : _toggleNotes,
                  ),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(
                PrismMetrics.controlRowHorizontalPadding,
                0,
                PrismMetrics.controlRowHorizontalPadding,
                10,
              ),
              child: Text(
                _versionStatusText(),
                key: const Key('settings_about_version_status'),
                style: prismTextStyle(
                  size: 10,
                  height: 1.4,
                  color: _versionFailure != null
                      ? PrismColors.danger
                      : PrismColors.muted,
                ),
              ),
            ),
            _SettingsRow(
              title: tr('settings.about.feedback'),
              description: tr('settings.about.feedback_desc'),
              control: SelectableText(
                PrismAppInfo.supportEmail,
                key: const Key('settings_about_feedback'),
                style: prismMonoStyle(fontSize: 9, color: PrismColors.text),
              ),
            ),
          ],
        ),
        if (_notesOpen) _releaseNotesCard(),
        _SettingsCard(
          title: tr('settings.about.core_card'),
          children: [
            _SettingsRow(
              title: tr('settings.about.core_state'),
              description: connected
                  ? tr('settings.about.core_connected_desc')
                  : tr('settings.about.core_disconnected_desc'),
              control: _AboutConnectionStatus(
                connected: connected,
                status: widget.controller.coreStatus,
                label: stateLabel,
              ),
            ),
            _SettingsRow(
              title: tr('settings.shortcuts.core_version'),
              description: coreVersion.isEmpty
                  ? tr('settings.shortcuts.core_version_missing')
                  : tr('settings.diagnostics.from_about'),
              control: Text(
                coreVersion.isEmpty ? tr('common.not_reported_f') : coreVersion,
                key: const Key('settings_about_core_version'),
                style: prismMonoStyle(
                  fontSize: 9,
                  color: coreVersion.isEmpty
                      ? PrismColors.dim
                      : PrismColors.muted,
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(
                PrismMetrics.controlRowHorizontalPadding,
                0,
                PrismMetrics.controlRowHorizontalPadding,
                13,
              ),
              child: Row(
                spacing: 10,
                children: [
                  _SettingsButton(
                    key: const Key('settings_about_check_core'),
                    label: _coreChecking
                        ? tr('settings.about.core_checking')
                        : tr('settings.about.check_core'),
                    onPressed: _coreChecking ? null : _checkCore,
                  ),
                  if (_coreCheckError != null)
                    Expanded(
                      child: Text(
                        _coreCheckError!,
                        key: const Key('settings_about_core_check_error'),
                        style: prismTextStyle(
                          size: 10,
                          height: 1.4,
                          color: PrismColors.danger,
                        ),
                      ),
                    )
                  else if (_coreCheckMs != null)
                    Expanded(
                      child: Text(
                        tr(
                          'settings.about.core_latency',
                          args: {
                            'ms': _coreCheckMs == 0 ? '<1' : '$_coreCheckMs',
                          },
                        ),
                        key: const Key('settings_about_core_latency'),
                        style: prismTextStyle(
                          size: 10,
                          height: 1.4,
                          color: PrismColors.success,
                        ),
                      ),
                    )
                  else
                    const Spacer(),
                ],
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.about.profile_card'),
          children: [
            if (_aboutLoading)
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
                child: Text(
                  tr('settings.shortcuts.core_loading'),
                  key: const Key('settings_about_loading'),
                  style: prismTextStyle(
                    size: 10,
                    height: 1.45,
                    color: PrismColors.muted,
                  ),
                ),
              )
            else if (_aboutError != null)
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
                child: Row(
                  spacing: 10,
                  children: [
                    Expanded(
                      child: Text(
                        _aboutError!,
                        key: const Key('settings_about_error'),
                        style: prismTextStyle(
                          size: 10,
                          height: 1.45,
                          color: PrismColors.danger,
                        ),
                      ),
                    ),
                    _SettingsButton(
                      key: const Key('settings_about_retry'),
                      label: tr('common.retry'),
                      onPressed: _loadAbout,
                    ),
                  ],
                ),
              ),
            _SettingsRow(
              title: tr('settings.providers.provider'),
              description: tr('settings.shortcuts.provider_desc'),
              control: Text(
                provider.isEmpty ? tr('common.not_reported_m') : provider,
                key: const Key('settings_about_provider'),
                style: prismTextStyle(size: 9, color: PrismColors.muted),
              ),
            ),
            _SettingsRow(
              title: tr('settings.models.model'),
              description: tr('settings.core.model_desc'),
              control: Text(
                model.isEmpty ? tr('common.not_reported_f') : model,
                key: const Key('settings_about_model'),
                style: prismTextStyle(size: 9, color: PrismColors.muted),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
              child: Text(
                tr('settings.shortcuts.profile_desc'),
                style: prismTextStyle(
                  size: 10,
                  height: 1.45,
                  color: PrismColors.muted,
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
              child: SelectableText(
                profileHome.isEmpty ? tr('common.not_reported_m') : profileHome,
                key: const Key('settings_about_profile_path'),
                style: prismMonoStyle(
                  fontSize: 9.5,
                  color: profileHome.isEmpty
                      ? PrismColors.dim
                      : PrismColors.text,
                ),
              ),
            ),
          ],
        ),
      ],
    );
  }

  /// The notes window. It sits below the information card rather than opening a
  /// second OS window: the settings window already owns the section scroll, and
  /// a nested scroll area keeps long release notes readable without resizing
  /// the window. The body is selectable so a person can copy a fix command.
  Widget _releaseNotesCard() {
    final release = _release;
    final body = release?.body ?? '';
    final truncated =
        !_notesExpanded && body.length > _releaseNotesPreviewLimit;
    final shownBody = truncated ? _releaseBodyPreview(body) : body;
    return _SettingsCard(
      title: tr('settings.about.notes_card'),
      children: [
        if (release != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
            child: Text(
              release.displayName,
              key: const Key('settings_about_release_name'),
              style: prismTextStyle(
                size: 11,
                weight: FontWeight.w600,
                color: PrismColors.text,
              ),
            ),
          ),
        if (_notesLoading)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
            child: Text(
              tr('settings.about.notes_loading'),
              key: const Key('settings_about_notes_loading'),
              style: prismTextStyle(
                size: 10,
                height: 1.45,
                color: PrismColors.muted,
              ),
            ),
          )
        else if (_notesFailure != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
            child: Text(
              tr(
                'settings.about.notes_error',
                args: {'reason': _releaseReason(_notesFailure!)},
              ),
              key: const Key('settings_about_notes_error'),
              style: prismTextStyle(
                size: 10,
                height: 1.45,
                color: PrismColors.danger,
              ),
            ),
          )
        else ...[
          Padding(
            padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
            child: Container(
              constraints: const BoxConstraints(maxHeight: 220),
              decoration: BoxDecoration(
                color: PrismColors.background,
                borderRadius: BorderRadius.circular(6),
                border: Border.all(color: PrismColors.line),
              ),
              child: Scrollbar(
                child: SingleChildScrollView(
                  key: const Key('settings_about_release_notes_scroll'),
                  padding: const EdgeInsets.all(10),
                  child: SelectableText(
                    shownBody.isEmpty
                        ? tr('settings.about.notes_empty')
                        : shownBody,
                    key: const Key('settings_about_release_notes'),
                    style: prismTextStyle(
                      size: 10,
                      height: 1.45,
                      color: PrismColors.text,
                    ),
                  ),
                ),
              ),
            ),
          ),
          if (truncated)
            Padding(
              padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
              child: Row(
                spacing: 10,
                children: [
                  _SettingsButton(
                    key: const Key('settings_about_notes_show_all'),
                    label: tr('settings.about.notes_show_all'),
                    onPressed: () => _refresh(() => _notesExpanded = true),
                  ),
                  Expanded(
                    child: Text(
                      tr(
                        'settings.about.notes_truncated',
                        args: {'count': '$_releaseNotesPreviewLimit'},
                      ),
                      key: const Key('settings_about_notes_truncated'),
                      style: prismTextStyle(
                        size: 10,
                        height: 1.4,
                        color: PrismColors.muted,
                      ),
                    ),
                  ),
                ],
              ),
            ),
        ],
      ],
    );
  }

  /// Cuts at the preview limit without splitting a surrogate pair, so a
  /// four-byte emoji at the boundary cannot become a replacement glyph.
  String _releaseBodyPreview(String body) {
    var end = _releaseNotesPreviewLimit;
    if (end < body.length) {
      final last = body.codeUnitAt(end - 1);
      if (last >= 0xD800 && last <= 0xDBFF) {
        end -= 1;
      }
    }
    return body.substring(0, end);
  }

  String _versionStatusText() {
    if (_versionChecking) {
      return tr('settings.about.version_checking');
    }
    final failure = _versionFailure;
    if (failure != null) {
      return tr(
        'settings.about.version_failed',
        args: {'reason': _releaseReason(failure)},
      );
    }
    final check = _versionCheck;
    if (check == null) {
      return tr('settings.about.version_idle');
    }
    final release = check.release;
    return switch (check.comparison) {
      PrismReleaseComparison.upToDate => tr(
        'settings.about.version_up_to_date',
        args: {'build': PrismAppInfo.build},
      ),
      PrismReleaseComparison.updateAvailable =>
        release.version != null && release.build != null
            ? tr(
                'settings.about.version_available',
                args: {'version': release.version, 'build': release.build},
              )
            : release.build != null
            ? tr(
                'settings.about.version_available_build_only',
                args: {'build': release.build},
              )
            : tr(
                'settings.about.version_available_no_build',
                args: {'version': release.version ?? release.displayName},
              ),
      PrismReleaseComparison.installedNewer => tr(
        'settings.about.version_installed_newer',
        args: {'build': PrismAppInfo.build},
      ),
      PrismReleaseComparison.incomparable => tr(
        'settings.about.version_failed',
        args: {'reason': tr('settings.about.reason_unexpected')},
      ),
    };
  }

  String _releaseReason(PrismReleaseFailureKind kind) {
    return switch (kind) {
      PrismReleaseFailureKind.network => tr('settings.about.reason_network'),
      PrismReleaseFailureKind.timeout => tr('settings.about.reason_timeout'),
      PrismReleaseFailureKind.rateLimited => tr(
        'settings.about.reason_rate_limited',
      ),
      PrismReleaseFailureKind.unexpected => tr(
        'settings.about.reason_unexpected',
      ),
    };
  }

  /// One in-flight request for both buttons. Repeated taps and «Что нового»
  /// opened during a check join the same future instead of spending another
  /// GitHub rate-limit slot.
  Future<PrismReleaseInfo> _fetchRelease() {
    final pending = _releaseInFlight;
    if (pending != null) {
      return pending;
    }
    late final Future<PrismReleaseInfo> request;
    request = _releaseSource.fetchLatest().whenComplete(() {
      if (identical(_releaseInFlight, request)) {
        _releaseInFlight = null;
      }
    });
    _releaseInFlight = request;
    return request;
  }

  Future<void> _checkVersion() async {
    if (_versionChecking) {
      return;
    }
    _refresh(() {
      _versionChecking = true;
      _versionCheck = null;
      _versionFailure = null;
    });
    try {
      final release = await _fetchRelease();
      final check = comparePrismRelease(
        release,
        installedVersion: PrismAppInfo.version,
        installedBuild: PrismAppInfo.build,
      );
      if (!mounted) {
        return;
      }
      _refresh(() {
        _versionChecking = false;
        _release = release;
        _versionCheck = check;
      });
    } on PrismReleaseException catch (error) {
      if (!mounted) {
        return;
      }
      _refresh(() {
        _versionChecking = false;
        _versionFailure = error.kind;
      });
    } catch (_) {
      if (!mounted) {
        return;
      }
      _refresh(() {
        _versionChecking = false;
        _versionFailure = PrismReleaseFailureKind.unexpected;
      });
    }
  }

  void _toggleNotes() {
    if (_notesOpen) {
      _refresh(() => _notesOpen = false);
      return;
    }
    _refresh(() {
      _notesOpen = true;
      _notesFailure = null;
      _notesExpanded = false;
    });
    if (_release == null) {
      unawaited(_loadReleaseNotes());
    }
  }

  Future<void> _loadReleaseNotes() async {
    if (_notesLoading) {
      return;
    }
    _refresh(() {
      _notesLoading = true;
      _notesFailure = null;
    });
    try {
      final release = await _fetchRelease();
      if (!mounted) {
        return;
      }
      _refresh(() {
        _notesLoading = false;
        _notesExpanded = false;
        _release = release;
      });
    } on PrismReleaseException catch (error) {
      if (!mounted) {
        return;
      }
      _refresh(() {
        _notesLoading = false;
        _notesFailure = error.kind;
      });
    } catch (_) {
      if (!mounted) {
        return;
      }
      _refresh(() {
        _notesLoading = false;
        _notesFailure = PrismReleaseFailureKind.unexpected;
      });
    }
  }

  /// A real `prism.about.get` round-trip, timed by the client. The response
  /// also refreshes the profile card, so «Проверить» proves both liveness and
  /// that the route shown is the one the core currently serves.
  Future<void> _checkCore() async {
    if (_coreChecking) {
      return;
    }
    _refresh(() {
      _coreChecking = true;
      _coreCheckError = null;
      _coreCheckMs = null;
    });
    final watch = Stopwatch()..start();
    try {
      final payload = await widget.controller.gateway
          .call('prism.about.get')
          .timeout(const Duration(seconds: 5));
      watch.stop();
      if (!mounted) {
        return;
      }
      _refresh(() {
        _coreChecking = false;
        _coreCheckOk = true;
        _coreCheckMs = watch.elapsedMilliseconds;
        _about = payload;
        _aboutLoading = false;
        _aboutError = null;
        _aboutLoaded = true;
      });
    } on TimeoutException {
      watch.stop();
      if (!mounted) {
        return;
      }
      _refresh(() {
        _coreChecking = false;
        _coreCheckOk = false;
        _coreCheckError = tr(
          'settings.about.core_check_failed',
          args: {'reason': tr('settings.about.core_timeout')},
        );
      });
    } on GatewayException catch (error) {
      watch.stop();
      if (!mounted) {
        return;
      }
      _refresh(() {
        _coreChecking = false;
        _coreCheckOk = false;
        _coreCheckError = tr(
          'settings.about.core_check_failed',
          args: {
            'reason': tr(
              'settings.about.core_error',
              args: {'error': error.message},
            ),
          },
        );
      });
    } catch (error) {
      watch.stop();
      if (!mounted) {
        return;
      }
      _refresh(() {
        _coreChecking = false;
        _coreCheckOk = false;
        _coreCheckError = tr(
          'settings.about.core_check_failed',
          args: {
            'reason': tr(
              'settings.about.core_error',
              args: {'error': error.toString()},
            ),
          },
        );
      });
    }
  }

  Future<void> _loadAbout() async {
    _refresh(() {
      _aboutLoading = true;
      _aboutError = null;
    });
    try {
      final payload = await widget.controller.gateway
          .call('prism.about.get')
          .timeout(const Duration(seconds: 5));
      if (!mounted) {
        return;
      }
      _refresh(() {
        _about = payload;
        _aboutLoading = false;
        _aboutLoaded = true;
      });
    } on TimeoutException {
      if (!mounted) {
        return;
      }
      _refresh(() {
        _aboutLoading = false;
        _aboutLoaded = false;
        _aboutError = tr(
          'settings.shortcuts.about_error',
          args: {'error': tr('settings.about.core_timeout')},
        );
      });
    } on GatewayRpcException catch (error) {
      if (!mounted) {
        return;
      }
      _refresh(() {
        _aboutLoading = false;
        _aboutLoaded = false;
        _aboutError = error.isMethodNotFound
            ? tr('settings.shortcuts.about_unavailable')
            : tr(
                'settings.shortcuts.about_error',
                args: {'error': error.message},
              );
      });
    } on GatewayException catch (error) {
      if (!mounted) {
        return;
      }
      _refresh(() {
        _aboutLoading = false;
        _aboutLoaded = false;
        _aboutError = tr(
          'settings.shortcuts.about_error',
          args: {'error': error.message},
        );
      });
    } catch (error) {
      if (!mounted) {
        return;
      }
      _refresh(() {
        _aboutLoading = false;
        _aboutLoaded = false;
        _aboutError = tr(
          'settings.shortcuts.about_error',
          args: {'error': '$error'},
        );
      });
    }
  }
}

class PrismShortcutSpec {
  const PrismShortcutSpec({
    required this.id,
    required this.title,
    required this.keys,
  });

  final String id;
  final String title;
  final String keys;
}

/// Bindings verified in `prism_shortcuts.dart`, `chat_screen.dart` and
/// `composer.dart`. Every row is wired; there is no "planned" entry. The send
/// row reproduces `PrismComposer._handleKeyEvent`: Enter submits, Shift+Enter
/// inserts a newline, and ⌘/Ctrl+Enter remain as the previous send chord.
/// ⌘, and ⌘. both toggle their window, as `App.swift:2218–2224` does.
List<PrismShortcutSpec> get prismShortcutRows => <PrismShortcutSpec>[
  PrismShortcutSpec(
    id: 'command_center',
    title: tr('settings.shortcuts.command_center'),
    keys: '⌘ .',
  ),
  PrismShortcutSpec(
    id: 'command_search',
    title: tr('settings.shortcuts.command_center_search'),
    keys: '⌘ K',
  ),
  PrismShortcutSpec(
    id: 'chat_search',
    title: tr('settings.shortcuts.chat_search'),
    keys: '⌘ F',
  ),
  PrismShortcutSpec(
    id: 'new_chat',
    title: tr('settings.shortcuts.new_chat'),
    keys: '⌘ N',
  ),
  PrismShortcutSpec(
    id: 'new_tab',
    title: tr('settings.shortcuts.new_tab'),
    keys: '⌘ T',
  ),
  PrismShortcutSpec(
    id: 'select_tab',
    title: tr('settings.shortcuts.select_tab'),
    keys: '⌘/Ctrl 1…9',
  ),
  PrismShortcutSpec(
    id: 'close_tab',
    title: tr('settings.shortcuts.close_tab'),
    keys: '⌘W / Ctrl+W',
  ),
  PrismShortcutSpec(
    id: 'escape',
    title: tr('settings.shortcuts.escape'),
    keys: 'Esc',
  ),
  PrismShortcutSpec(
    id: 'send',
    title: tr('settings.shortcuts.send'),
    keys: 'Enter',
  ),
  PrismShortcutSpec(
    id: 'newline',
    title: tr('settings.shortcuts.newline'),
    keys: '⇧ Enter',
  ),
  PrismShortcutSpec(
    id: 'send_legacy',
    title: tr('settings.shortcuts.send_legacy'),
    keys: '⌘/Ctrl Enter',
  ),
  PrismShortcutSpec(
    id: 'settings',
    title: tr('settings.shortcuts.open_settings'),
    keys: '⌘ ,',
  ),
  PrismShortcutSpec(
    id: 'export_chat',
    title: tr('settings.shortcuts.export_chat'),
    keys: '⇧ ⌘ E',
  ),
];

/// Column captions are this client's addition: 8 pt / 1.1 tracking, matching
/// the 8 pt footer scale used by the reference (`prism_metrics.dart:770`).
class _ShortcutHeader extends StatelessWidget {
  const _ShortcutHeader();

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(
        PrismMetrics.controlRowHorizontalPadding,
        0,
        PrismMetrics.controlRowHorizontalPadding,
        6,
      ),
      child: Row(
        children: [
          Text(
            tr('settings.shortcuts.column_action'),
            style: prismTextStyle(
              size: 8,
              weight: FontWeight.w700,
              letterSpacing: 1.1,
              color: PrismColors.dim,
            ),
          ),
          const Spacer(),
          Text(
            tr('settings.shortcuts.column_state'),
            style: prismTextStyle(
              size: 8,
              weight: FontWeight.w700,
              letterSpacing: 1.1,
              color: PrismColors.dim,
            ),
          ),
        ],
      ),
    );
  }
}

/// `shortcutRow` — Views.swift:5634–5644.
class _ShortcutRow extends StatelessWidget {
  const _ShortcutRow({super.key, required this.title, required this.keys});

  final String title;
  final String keys;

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
            spacing: 10,
            children: [
              Expanded(child: Text(title, style: prismTextStyle(size: 10.5))),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                decoration: BoxDecoration(
                  color: PrismColors.background,
                  borderRadius: BorderRadius.circular(5),
                  border: Border.all(color: PrismColors.line),
                ),
                child: Text(keys, style: prismShortcutStyle(fontSize: 10)),
              ),
              SizedBox(
                width: 78,
                child: Text(
                  tr('settings.shortcuts.works'),
                  textAlign: TextAlign.right,
                  style: prismTextStyle(size: 8.5, color: PrismColors.success),
                ),
              ),
            ],
          ),
        ),
        Container(
          height: 1,
          margin: const EdgeInsets.symmetric(
            horizontal: PrismMetrics.controlRowHorizontalPadding,
          ),
          color: PrismColors.ink(alpha: 0.055),
        ),
      ],
    );
  }
}

/// `connectionStatus` — Views.swift:5646–5654: 7 pt dot, 9 pt medium label.
class _AboutConnectionStatus extends StatelessWidget {
  const _AboutConnectionStatus({
    required this.connected,
    required this.status,
    this.label,
  });

  final bool connected;
  final CoreStatus status;

  /// Overrides the channel label after «Проверить»: a failed real request must
  /// read «Нет связи» even if the reconnect loop is between sockets.
  final String? label;

  @override
  Widget build(BuildContext context) {
    final text =
        label ??
        switch (status) {
          CoreStatus.connected => tr('settings.status.connected'),
          CoreStatus.connecting => tr('settings.status.connecting'),
          CoreStatus.disconnected => tr('settings.status.disconnected'),
        };
    final color = connected
        ? PrismColors.success
        : status == CoreStatus.connecting
        ? PrismColors.dim
        : PrismColors.danger;
    return Row(
      mainAxisSize: MainAxisSize.min,
      spacing: 6,
      children: [
        Container(
          width: 7,
          height: 7,
          decoration: BoxDecoration(color: color, shape: BoxShape.circle),
        ),
        Text(
          text,
          key: const Key('settings_about_connection'),
          style: prismTextStyle(size: 9, weight: FontWeight.w500, color: color),
        ),
      ],
    );
  }
}

/// The assigned chord, painted like a shortcut row's key cap.
class _HotKeyBadge extends StatelessWidget {
  const _HotKeyBadge({super.key, required this.spec, required this.active});

  final PrismHotKeySpec spec;
  final bool active;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
      decoration: BoxDecoration(
        color: PrismColors.background,
        borderRadius: BorderRadius.circular(5),
        border: Border.all(
          color: active ? PrismColors.line : PrismColors.ink(alpha: 0.055),
        ),
      ),
      child: Text(
        spec.displayText,
        style: prismShortcutStyle(
          fontSize: 10,
          color: active ? PrismColors.text : PrismColors.dim,
        ),
      ),
    );
  }
}

/// The recorder: tap, press a chord, and it is applied immediately.
///
/// While it waits, the native menu key equivalents and the `PlatformMenuBar`
/// accelerators are suspended, so ⌘N, ⌘,, ⌘. and the other menu chords reach
/// this listener instead of running an app action. ⌘Q is swallowed natively.
/// Every exit path — Escape, focus loss, accepted chord, widget disposed —
/// restores the menu; the controller's `endCapture` is idempotent. A bare
/// letter or ⇧-only press is rejected with the reason and keeps recording.
class _HotKeyRecorder extends StatefulWidget {
  const _HotKeyRecorder({
    super.key,
    required this.hotKey,
    required this.enabled,
    required this.onRecordingStarted,
    required this.onCaptureFailed,
    required this.onCaptured,
    required this.onRejected,
  });

  final PrismGlobalHotKeyController hotKey;
  final bool enabled;
  final VoidCallback onRecordingStarted;
  final VoidCallback onCaptureFailed;
  final ValueChanged<PrismHotKeySpec> onCaptured;
  final ValueChanged<PrismHotKeyError> onRejected;

  @override
  State<_HotKeyRecorder> createState() => _HotKeyRecorderState();
}

class _HotKeyRecorderState extends State<_HotKeyRecorder> {
  final FocusNode _focus = FocusNode(debugLabel: 'settings-hotkey-recorder');
  bool _recording = false;
  bool _starting = false;

  static final Set<LogicalKeyboardKey> _modifiers = <LogicalKeyboardKey>{
    LogicalKeyboardKey.shiftLeft,
    LogicalKeyboardKey.shiftRight,
    LogicalKeyboardKey.controlLeft,
    LogicalKeyboardKey.controlRight,
    LogicalKeyboardKey.altLeft,
    LogicalKeyboardKey.altRight,
    LogicalKeyboardKey.metaLeft,
    LogicalKeyboardKey.metaRight,
    LogicalKeyboardKey.capsLock,
    LogicalKeyboardKey.fn,
  };

  @override
  void initState() {
    super.initState();
    _focus.addListener(_handleFocusChange);
    widget.hotKey.menuCapture.addListener(_handleMenuCaptureChanged);
  }

  @override
  void didUpdateWidget(covariant _HotKeyRecorder oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.hotKey != widget.hotKey) {
      oldWidget.hotKey.menuCapture.removeListener(_handleMenuCaptureChanged);
      widget.hotKey.menuCapture.addListener(_handleMenuCaptureChanged);
    }
    if (!widget.enabled && (_recording || _starting)) {
      _recording = false;
      unawaited(widget.hotKey.endCapture());
    }
  }

  @override
  void dispose() {
    _focus.removeListener(_handleFocusChange);
    widget.hotKey.menuCapture.removeListener(_handleMenuCaptureChanged);
    _focus.dispose();
    if (_recording || _starting) {
      _recording = false;
      unawaited(widget.hotKey.endCapture());
    }
    super.dispose();
  }

  /// Another control (the on/off switch) can end the capture while this
  /// recorder is still on screen. Drop the "Recording…" state instead of
  /// pretending the next keystroke will be captured.
  void _handleMenuCaptureChanged() {
    if (!widget.hotKey.menuCapture.value && _recording) {
      _stopRecording();
    }
  }

  void _handleFocusChange() {
    if (!_focus.hasFocus && _recording) {
      _stopRecording();
      unawaited(widget.hotKey.endCapture());
    }
  }

  Future<void> _start() async {
    if (!widget.enabled || _recording || _starting) {
      return;
    }
    _starting = true;
    widget.onRecordingStarted();
    final began = await widget.hotKey.beginCapture();
    _starting = false;
    if (!mounted) {
      if (began) {
        unawaited(widget.hotKey.endCapture());
      }
      return;
    }
    if (!began) {
      widget.onCaptureFailed();
      return;
    }
    setState(() => _recording = true);
    _focus.requestFocus();
  }

  void _stopRecording() {
    if (!_recording) {
      return;
    }
    setState(() => _recording = false);
  }

  void _cancel() {
    _stopRecording();
    // Unfocus after the key event finishes: unfocusing inside the handler lets
    // the same Escape continue up to `PrismShortcuts`, which would close the
    // whole settings window instead of only cancelling the recording.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && !_recording) {
        _focus.unfocus();
      }
    });
    unawaited(widget.hotKey.endCapture());
  }

  /// Restores the menu before the new chord is registered, so the runner never
  /// sees the capture flag and a registration failure at the same time.
  Future<void> _finish(PrismHotKeySpec spec) async {
    await widget.hotKey.endCapture();
    if (mounted) {
      widget.onCaptured(spec);
    }
  }

  KeyEventResult _handleKey(KeyEvent event) {
    if (!_recording) {
      return KeyEventResult.ignored;
    }
    if (event is! KeyDownEvent) {
      return KeyEventResult.handled;
    }
    if (event.logicalKey == LogicalKeyboardKey.escape) {
      _cancel();
      return KeyEventResult.handled;
    }
    if (_modifiers.contains(event.logicalKey)) {
      return KeyEventResult.handled;
    }
    final keyboard = HardwareKeyboard.instance;
    final result = PrismHotKeySpec.capture(
      event.physicalKey,
      control: keyboard.isControlPressed,
      alt: keyboard.isAltPressed,
      shift: keyboard.isShiftPressed,
      meta: keyboard.isMetaPressed,
    );
    if (result.spec == null) {
      widget.onRejected(result.error ?? PrismHotKeyError.unknownKey);
      return KeyEventResult.handled;
    }
    _stopRecording();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && !_recording) {
        _focus.unfocus();
      }
    });
    unawaited(_finish(result.spec!));
    return KeyEventResult.handled;
  }

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final standard =
        PrismControlStyleScope.of(context) == PrismControlStyle.standard;
    final radius = BorderRadius.circular(standard ? 8 : 5);
    return Semantics(
      button: true,
      enabled: widget.enabled,
      label: tr('settings.shortcuts.hotkey_new'),
      // `KeyboardListener` always returns `ignored`, so Escape and ⌘N would
      // continue to `PrismShortcuts` and close settings or create a chat. A
      // raw `Focus.onKeyEvent` consumes the chord instead.
      child: Focus(
        focusNode: _focus,
        onKeyEvent: (node, event) => _handleKey(event),
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: _start,
          child: AnimatedContainer(
            duration: PrismMetrics.fastTransition,
            width: 138,
            padding: EdgeInsets.symmetric(
              horizontal: 8,
              vertical: standard ? 6 : 4,
            ),
            decoration: BoxDecoration(
              color: _recording
                  ? accent.withValues(alpha: 0.12)
                  : PrismColors.background,
              borderRadius: radius,
              border: Border.all(
                color: _recording
                    ? accent
                    : widget.enabled
                    ? PrismColors.line
                    : PrismColors.ink(alpha: 0.055),
              ),
            ),
            child: Text(
              _recording
                  ? tr('settings.shortcuts.hotkey_recording')
                  : tr('settings.shortcuts.hotkey_record_hint'),
              textAlign: TextAlign.center,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: prismTextStyle(
                size: 9.5,
                weight: FontWeight.w500,
                color: _recording
                    ? accent
                    : widget.enabled
                    ? PrismColors.muted
                    : PrismColors.dim,
              ),
            ),
          ),
        ),
      ),
    );
  }
}
