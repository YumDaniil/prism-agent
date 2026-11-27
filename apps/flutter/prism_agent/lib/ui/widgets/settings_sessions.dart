part of 'settings_window.dart';

/// «Сеансы».
///
/// A merged section: `ControlCard` + `ControlSettingRow` (Views.swift:4459–4497)
/// supplies the two switches, the loaded-session count and the refresh action;
/// the Flutter chat list stays below with its per-row actions. The sidebar
/// switch is client-owned (`client-state.json`) because Core's strict
/// `prism.settings.set` rejects unknown fields; auto-scroll is the profile's
/// `auto_scroll_to_latest`. Deletion and history clearing go through a
/// confirmation dialog — they cannot be undone.
extension _SessionsSection on _PrismSettingsWindowState {
  Widget _sessionsContent() {
    final controller = widget.controller;
    final sessions = controller.sessions;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: [
        _SettingsCard(
          title: tr('settings.sessions.display_card'),
          children: [
            _SettingsRow(
              title: tr('settings.sessions.show_sidebar'),
              description: tr('settings.sessions.show_sidebar_desc'),
              control: _SettingsToggle(
                key: const Key('settings_show_sidebar_on_launch'),
                value: _showSidebarOnLaunch,
                label: tr('settings.sessions.show_sidebar_label'),
                onChanged: _setShowSidebarOnLaunch,
              ),
            ),
            _SettingsRow(
              title: tr('settings.sessions.autoscroll'),
              description: tr('settings.sessions.autoscroll_desc'),
              control: _SettingsToggle(
                key: const Key('settings_auto_scroll'),
                value: _autoScroll,
                label: tr('settings.sessions.autoscroll_label'),
                // The value lives in `prism.settings`; without a successful
                // read, saving would send the defaults and wipe the profile's
                // other display keys. Keep it disabled until the read works.
                enabled:
                    !_settings.saving &&
                    !_settings.loading &&
                    _settings.loadError == null,
                onChanged: _setAutoScrollToLatest,
              ),
            ),
            _SettingsRow(
              title: tr('settings.sessions.loaded'),
              description: tr('settings.sessions.loaded_desc'),
              control: Text(
                '${sessions.length}',
                key: const Key('settings_session_count'),
                style: prismMonoStyle(fontSize: 9, color: PrismColors.muted),
              ),
            ),
            _SettingsRow(
              title: tr('settings.sessions.refresh'),
              description: tr('settings.sessions.refresh_desc'),
              control: _SettingsButton(
                key: const Key('settings_sessions_refresh'),
                label: controller.isLoadingSessions
                    ? tr('common.refreshing')
                    : tr('common.refresh'),
                onPressed: controller.isLoadingSessions
                    ? null
                    : controller.refreshSessions,
              ),
            ),
            if (_sessionStatus != null ||
                controller.sessionListError != null ||
                _settings.loadError != null)
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
                child: Row(
                  spacing: 8,
                  children: <Widget>[
                    Expanded(
                      child: Text(
                        _sessionStatus ??
                            controller.sessionListError ??
                            _settings.loadError!,
                        key: const Key('settings_session_status'),
                        style: prismTextStyle(
                          size: 9,
                          height: 1.4,
                          color: PrismColors.muted,
                        ),
                      ),
                    ),
                    if (controller.sessionListError != null)
                      _SettingsButton(
                        key: const Key('settings_sessions_retry'),
                        label: tr('common.retry'),
                        onPressed: controller.isLoadingSessions
                            ? null
                            : controller.refreshSessions,
                      ),
                  ],
                ),
              ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.sessions.list_card'),
          children: [
            if (sessions.every((session) => !session.isStored))
              _SettingsNote(
                tr('settings.sessions.empty'),
                key: const Key('settings_sessions_empty'),
              ),
            for (final session in sessions)
              _SessionRow(
                key: Key('settings_session_row_${session.id}'),
                session: session,
                active: session.id == controller.activeSession.id,
                busy:
                    controller.isSending &&
                    session.id == controller.activeSession.id,
                onOpen: () {
                  controller.selectChat(session.id);
                  widget.onClose();
                },
                onRename: () => _renameSession(session),
                onClear: () => _clearSession(session),
                onDelete: () => _deleteSession(session),
              ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.sessions.changed_card'),
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
              child: Text(
                tr('settings.sessions.changed_desc'),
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

  /// The sidebar preference is client-owned: Core's `prism.settings.set`
  /// rejects unknown fields, and this value never leaves the machine. It is
  /// applied on the next launch, exactly like the reference.
  Future<void> _setShowSidebarOnLaunch(bool value) async {
    _refresh(() => _showSidebarOnLaunch = value);
    await widget.controller.setShowSidebarOnLaunch(value);
  }

  /// Auto-scroll is a profile setting (`auto_scroll_to_latest`); the reference
  /// applies it immediately, so this row saves on every tap instead of waiting
  /// for a button.
  Future<void> _setAutoScrollToLatest(bool value) async {
    // The switch is disabled until the profile settings have been read; this
    // guard keeps a programmatic call from writing defaults over them.
    if (_settings.loading || _settings.loadError != null) {
      return;
    }
    final previous = _autoScroll;
    _refresh(() {
      _autoScroll = value;
      _sessionStatus = null;
    });
    final error = await _settings.saveSettings(
      _settings.snapshot.settings.copyWith(autoScrollToLatest: value),
    );
    if (!mounted) {
      return;
    }
    if (error == null) {
      widget.controller.applyClientSettings(_settings.snapshot.settings);
    } else {
      // The core refused the write: do not leave the switch showing a value
      // that was never stored.
      _refresh(() {
        _autoScroll = previous;
        _sessionStatus = error;
      });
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
    if (!mounted) {
      return;
    }
    _refresh(() {
      _sessionStatus = renamed
          ? tr('settings.sessions.renamed')
          : (widget.controller.sessionActionError ??
                tr('settings.sessions.empty_name'));
    });
  }

  Future<void> _clearSession(ChatSession session) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) {
        return AlertDialog(
          key: const Key('settings_session_clear_dialog'),
          title: Text(
            tr('settings.sessions.clear_title'),
            style: prismTextStyle(size: 13, weight: FontWeight.w600),
          ),
          content: Text(
            tr(
              'settings.sessions.clear_body',
              args: {'title': session.displayTitle},
            ),
            style: prismTextStyle(
              size: 10.5,
              height: 1.45,
              color: PrismColors.muted,
            ),
          ),
          actions: [
            TextButton(
              key: const Key('settings_session_clear_cancel'),
              onPressed: () => Navigator.of(context).pop(false),
              child: Text(
                tr('common.cancel'),
                style: prismTextStyle(size: 10.5, color: PrismColors.muted),
              ),
            ),
            TextButton(
              key: const Key('settings_session_clear_confirm'),
              onPressed: () => Navigator.of(context).pop(true),
              child: Text(
                tr('settings.sessions.clear'),
                style: prismTextStyle(size: 10.5, color: PrismColors.danger),
              ),
            ),
          ],
        );
      },
    );
    if (!mounted || confirmed != true) {
      return;
    }
    final cleared = widget.controller.clearChatHistory(session.id);
    _refresh(() {
      _sessionStatus = cleared
          ? tr('settings.sessions.cleared')
          : (widget.controller.sessionActionError ??
                tr('settings.sessions.clear_busy'));
    });
  }

  Future<void> _deleteSession(ChatSession session) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) {
        return AlertDialog(
          key: const Key('settings_session_delete_dialog'),
          title: Text(
            tr('settings.sessions.delete_title'),
            style: prismTextStyle(size: 13, weight: FontWeight.w600),
          ),
          content: Text(
            tr(
              'settings.sessions.delete_body',
              args: {'title': session.displayTitle},
            ),
            style: prismTextStyle(
              size: 10.5,
              height: 1.45,
              color: PrismColors.muted,
            ),
          ),
          actions: [
            TextButton(
              key: const Key('settings_session_delete_cancel'),
              onPressed: () => Navigator.of(context).pop(false),
              child: Text(
                tr('common.cancel'),
                style: prismTextStyle(size: 10.5, color: PrismColors.muted),
              ),
            ),
            TextButton(
              key: const Key('settings_session_delete_confirm'),
              onPressed: () => Navigator.of(context).pop(true),
              child: Text(
                tr('common.delete'),
                style: prismTextStyle(size: 10.5, color: PrismColors.danger),
              ),
            ),
          ],
        );
      },
    );
    if (!mounted || confirmed != true) {
      return;
    }
    final deleted = await widget.controller.deleteChat(session.id);
    if (!mounted) {
      return;
    }
    _refresh(() {
      _sessionStatus = deleted
          ? tr('settings.sessions.deleted')
          : (widget.controller.sessionActionError ??
                tr('settings.sessions.delete_busy'));
    });
  }
}

/// Dialog wrapper that owns its text controller for the whole route lifetime.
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
      key: const Key('settings_session_rename_dialog'),
      title: Text(
        tr('sidebar.rename_title'),
        style: prismTextStyle(size: 13, weight: FontWeight.w600),
      ),
      content: SizedBox(
        width: 320,
        child: _SettingsTextField(
          key: const Key('settings_session_rename_field'),
          controller: _field,
          hint: tr('sidebar.rename_hint'),
        ),
      ),
      actions: [
        TextButton(
          key: const Key('settings_session_rename_cancel'),
          onPressed: () => Navigator.of(context).pop(),
          child: Text(
            tr('common.cancel'),
            style: prismTextStyle(size: 10.5, color: PrismColors.muted),
          ),
        ),
        TextButton(
          key: const Key('settings_session_rename_confirm'),
          onPressed: () => Navigator.of(context).pop(_field.text),
          child: Text(
            tr('common.save'),
            style: prismTextStyle(size: 10.5, color: PrismColors.text),
          ),
        ),
      ],
    );
  }
}

/// One session row. Spacing follows `ControlSettingRow`
/// (Views.swift:3605–3629): 13 pt side, 11 pt vertical, 10.5/9 pt type.
/// The status dot is the sidebar's 7 pt marker (`prism_metrics.dart:141/171`).
class _SessionRow extends StatelessWidget {
  const _SessionRow({
    super.key,
    required this.session,
    required this.active,
    required this.busy,
    required this.onOpen,
    required this.onRename,
    required this.onClear,
    required this.onDelete,
  });

  final ChatSession session;
  final bool active;
  final bool busy;
  final VoidCallback onOpen;
  final VoidCallback onRename;
  final VoidCallback onClear;
  final VoidCallback onDelete;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.symmetric(
            horizontal: PrismMetrics.controlRowHorizontalPadding,
            vertical: PrismMetrics.controlRowVerticalPadding,
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 6,
            children: [
              Row(
                spacing: 7,
                children: [
                  Container(
                    width: PrismMetrics.sidebarRowDotSize,
                    height: PrismMetrics.sidebarRowDotSize,
                    decoration: BoxDecoration(
                      color: active
                          ? accent
                          : const Color(PrismMetrics.sidebarRowIdleDot),
                      shape: BoxShape.circle,
                    ),
                  ),
                  Expanded(
                    child: Text(
                      session.displayTitle,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: prismTextStyle(
                        size: PrismMetrics.controlRowTitleSize,
                        weight: FontWeight.w500,
                        color: active ? accent : PrismColors.text,
                      ),
                    ),
                  ),
                  Text(
                    tr(
                      'settings.sessions.message_count',
                      args: {'count': session.displayMessageCount},
                    ),
                    style: prismMonoStyle(
                      fontSize: 8.5,
                      color: PrismColors.dim,
                    ),
                  ),
                ],
              ),
              Text(
                session.preview,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: prismTextStyle(
                  size: PrismMetrics.controlRowDescriptionSize,
                  height: 1.35,
                  color: PrismColors.dim,
                ),
              ),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: [
                  _SettingsButton(
                    key: Key('settings_session_open_${session.id}'),
                    label: active
                        ? tr('settings.sessions.active')
                        : tr('common.open'),
                    onPressed: active ? null : onOpen,
                  ),
                  _SettingsButton(
                    key: Key('settings_session_rename_${session.id}'),
                    label: tr('settings.sessions.rename'),
                    onPressed: onRename,
                  ),
                  _SettingsButton(
                    key: Key('settings_session_clear_${session.id}'),
                    label: tr('settings.sessions.clear'),
                    onPressed:
                        busy || session.messages.isEmpty || session.isStored
                        ? null
                        : onClear,
                  ),
                  _SettingsButton(
                    key: Key('settings_session_delete_${session.id}'),
                    label: tr('common.delete'),
                    danger: true,
                    onPressed: busy ? null : onDelete,
                  ),
                ],
              ),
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
