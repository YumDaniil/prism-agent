part of 'settings_window.dart';

/// «Внешний вид» and «Сообщения».
///
/// Layout follows the reference's cards and rows:
/// * `ControlCard` — Views.swift:3585–3603; 8 pt radius, 7% stroke,
///   13/13/7 pt header padding, 11 pt header text (`prism_metrics.dart:798–807`).
/// * `ControlSettingRow` — Views.swift:3605–3629; 13 pt horizontal and 11 pt
///   vertical padding, title 10.5, description 9 (`prism_metrics.dart:810–828`).
/// * Theme picker — Views.swift:4524–4543; text size slider — 4662–4672;
///   accent presets — 4611–4659. This client has one built theme and no window
///   chrome, so those two rows are read-only instead of imitation controls.
extension _AppearanceAndMessagesSections on _PrismSettingsWindowState {
  Widget _appearanceContent() {
    final controller = widget.controller;
    final accent = controller.accentHex;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: [
        _SettingsCard(
          title: tr('settings.appearance.theme_card'),
          children: [
            _SettingsRow(
              title: tr('settings.appearance.theme'),
              description: tr('settings.appearance.theme_desc'),
              control: _SettingsSelect<PrismAppearanceMode>(
                key: const Key('settings_theme_mode'),
                value: controller.appearanceMode,
                hint: tr('settings.appearance.theme'),
                options: <({PrismAppearanceMode value, String label})>[
                  for (final mode in PrismAppearanceMode.values)
                    (value: mode, label: tr(mode.titleKey)),
                ],
                onChanged: (value) {
                  if (value == null) {
                    return;
                  }
                  _refresh(() => _displayStatus = null);
                  unawaited(controller.setAppearanceMode(value));
                },
              ),
            ),
            _SettingsRow(
              title: tr('settings.appearance.compact_window'),
              description: tr('settings.appearance.compact_window_desc'),
              control: _SettingsToggle(
                key: const Key('settings_compact_window'),
                value: controller.compactWindow,
                label: tr('settings.appearance.compact_window'),
                onChanged: (value) {
                  _refresh(() => _displayStatus = null);
                  unawaited(controller.setCompactWindow(value));
                },
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.appearance.workspace_card'),
          children: [
            _SettingsRow(
              title: tr('settings.appearance.chat_view'),
              description: tr(
                controller.chatLayout == PrismChatLayout.chat
                    ? 'settings.appearance.chat_view.chat_desc'
                    : 'settings.appearance.chat_view.expanded_desc',
              ),
              control: _SettingsSegmented<PrismChatLayout>(
                key: const Key('settings_chat_layout'),
                value: controller.chatLayout,
                width: 210,
                options: <({PrismChatLayout value, String label})>[
                  (
                    value: PrismChatLayout.chat,
                    label: tr('settings.appearance.chat_view.chat'),
                  ),
                  (
                    value: PrismChatLayout.expanded,
                    label: tr('settings.appearance.chat_view.expanded'),
                  ),
                ],
                onChanged: (value) {
                  _refresh(() => _displayStatus = null);
                  unawaited(controller.setChatLayout(value));
                },
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.appearance.scale_card'),
          children: [
            _SettingsRow(
              title: tr('settings.appearance.scale'),
              description: tr('settings.appearance.scale_desc'),
              control: Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 6,
                children: [
                  _SettingsButton(
                    key: const Key('settings_zoom_out'),
                    label: '−',
                    onPressed:
                        controller.interfaceScale <=
                            PrismInterfaceScale.minimum + 0.001
                        ? null
                        : () => unawaited(controller.zoomInterfaceOut()),
                  ),
                  SizedBox(
                    width: 44,
                    child: Text(
                      PrismInterfaceScale.label(controller.interfaceScale),
                      key: const Key('settings_scale_value'),
                      textAlign: TextAlign.center,
                      style: prismMonoStyle(
                        fontSize: 9,
                        color: PrismColors.muted,
                      ),
                    ),
                  ),
                  _SettingsButton(
                    key: const Key('settings_zoom_in'),
                    label: '+',
                    onPressed:
                        controller.interfaceScale >=
                            PrismInterfaceScale.maximum - 0.001
                        ? null
                        : () => unawaited(controller.zoomInterfaceIn()),
                  ),
                  _SettingsButton(
                    key: const Key('settings_zoom_reset'),
                    label: tr('settings.appearance.reset'),
                    onPressed: () =>
                        unawaited(controller.resetInterfaceScale()),
                  ),
                ],
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.appearance.accent_card'),
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                spacing: 9,
                children: [
                  Text(
                    tr('settings.appearance.accent_desc'),
                    style: prismTextStyle(
                      size: 10,
                      height: 1.45,
                      color: PrismColors.muted,
                    ),
                  ),
                  Text(
                    tr('settings.appearance.accent_presets'),
                    style: prismTextStyle(
                      size: 9,
                      weight: FontWeight.w500,
                      color: PrismColors.muted,
                    ),
                  ),
                  Wrap(
                    spacing: 8,
                    runSpacing: 9,
                    children: [
                      for (final preset in PrismAccentPalette.presets)
                        _AccentSwatch(
                          key: Key('settings_accent_${preset.id}'),
                          preset: preset,
                          selected: preset.matches(accent),
                          onTap: () {
                            _refresh(() {
                              _accentError = false;
                              _displayStatus = null;
                              _accentInput.text = preset.hex;
                            });
                            unawaited(controller.setAccentPreset(preset));
                          },
                        ),
                    ],
                  ),
                  Container(height: 1, color: PrismColors.line),
                  Text(
                    tr('settings.appearance.accent_custom'),
                    style: prismTextStyle(size: 10, weight: FontWeight.w500),
                  ),
                  Row(
                    spacing: 10,
                    children: [
                      Container(
                        key: const Key('settings_accent_swatch'),
                        width: 27,
                        height: 27,
                        decoration: BoxDecoration(
                          color: controller.accentColor,
                          borderRadius: BorderRadius.circular(6),
                          border: Border.all(
                            color: PrismColors.text.withValues(alpha: 0.18),
                          ),
                        ),
                      ),
                      SizedBox(
                        width: 100,
                        child: _SettingsTextField(
                          key: const Key('settings_accent_input'),
                          controller: _accentInput,
                          hint: '#D6D6D6',
                          onChanged: (_) {
                            if (_accentError) {
                              _refresh(() => _accentError = false);
                            }
                          },
                        ),
                      ),
                      _SettingsButton(
                        key: const Key('settings_accent_apply'),
                        label: tr('settings.appearance.accent_apply'),
                        prominent: true,
                        onPressed: _applyCustomAccent,
                      ),
                    ],
                  ),
                  if (_accentError)
                    Text(
                      tr('settings.appearance.accent_invalid'),
                      key: const Key('settings_accent_error'),
                      style: prismTextStyle(size: 9, color: PrismColors.danger),
                    ),
                ],
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.appearance.controls_card'),
          children: [
            _SettingsRow(
              title: tr('settings.appearance.controls'),
              description: tr('settings.appearance.controls_desc'),
              control: _SettingsSegmented<PrismControlStyle>(
                key: const Key('settings_control_style'),
                value: controller.controlStyle,
                width: 210,
                options: <({PrismControlStyle value, String label})>[
                  (
                    value: PrismControlStyle.system,
                    label: tr('settings.appearance.controls.system'),
                  ),
                  (
                    value: PrismControlStyle.standard,
                    label: tr('settings.appearance.controls.standard'),
                  ),
                ],
                onChanged: (value) {
                  _refresh(() => _displayStatus = null);
                  unawaited(controller.setControlStyle(value));
                },
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.appearance.text_size_card'),
          children: [
            _SettingsRow(
              title: tr('settings.appearance.message_text'),
              description: tr('settings.appearance.message_text_desc'),
              control: Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 8,
                children: [
                  SizedBox(
                    width: 142,
                    child: _SettingsSlider(
                      key: const Key('settings_font_size'),
                      value: _fontSizeDraft,
                      min: 12,
                      max: 18,
                      divisions: 6,
                      onChanged: (value) {
                        _refresh(() {
                          _fontSizeDraft = value;
                          _displayStatus = null;
                        });
                      },
                    ),
                  ),
                  SizedBox(
                    width: 38,
                    child: Text(
                      '${_fontSizeDraft.round()} pt',
                      key: const Key('settings_font_size_value'),
                      textAlign: TextAlign.right,
                      style: prismMonoStyle(
                        fontSize: 9,
                        color: PrismColors.muted,
                      ),
                    ),
                  ),
                ],
              ),
            ),
            _SettingsRow(
              title: tr('settings.appearance.composer_lines'),
              description: tr('settings.appearance.composer_lines_desc'),
              control: _SettingsSelect<int>(
                key: const Key('settings_composer_lines'),
                value: controller.composerMaximumLines,
                hint: tr('settings.appearance.composer_lines'),
                options: <({int value, String label})>[
                  for (var lines = 1; lines <= 4; lines++)
                    (
                      value: lines,
                      label: tr(
                        'settings.appearance.composer_lines_value',
                        args: {'count': '$lines'},
                      ),
                    ),
                ],
                onChanged: (value) {
                  if (value == null) {
                    return;
                  }
                  _refresh(() => _displayStatus = null);
                  unawaited(controller.setComposerMaximumLines(value));
                },
              ),
            ),
            _SettingsRow(
              title: tr('settings.appearance.saving_card'),
              description:
                  _displayStatus ?? tr('settings.appearance.saving_hint'),
              control: _SettingsButton(
                key: const Key('settings_save_appearance'),
                label: tr('common.save'),
                prominent: true,
                onPressed: _settings.saving ? null : _saveAppearanceSettings,
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.appearance.sections_card'),
          children: [
            _SettingsRow(
              title: tr('settings.appearance.core_section'),
              description: tr('settings.appearance.core_section_desc'),
              control: _SettingsToggle(
                key: const Key('settings_show_core_section'),
                value: controller.showPrismCoreSection,
                label: tr('settings.appearance.core_section'),
                onChanged: (value) {
                  _refresh(() {
                    _displayStatus = null;
                    if (!value && _section == PrismSettingsSection.core) {
                      _section = PrismSettingsSection.general;
                    }
                  });
                  unawaited(controller.setShowPrismCoreSection(value));
                },
              ),
            ),
          ],
        ),
      ],
    );
  }

  Future<void> _applyCustomAccent() async {
    final applied = await widget.controller.setAccentHex(_accentInput.text);
    if (!mounted) {
      return;
    }
    _refresh(() {
      _accentError = !applied;
      _displayStatus = applied ? tr('common.saved') : null;
      if (applied) {
        _accentInput.text = widget.controller.accentHex;
      }
    });
  }

  /// `ControlCard` Views.swift:4498–4523; each toggle is a
  /// `ControlSettingRow` (3605–3629) at 13/11 pt padding, 10.5/9 pt type.
  /// The reference has no «Компактные сообщения» and no save button; this
  /// client keeps both, and auto-scroll lives in «Сеансы».
  Widget _messagesContent() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: [
        _SettingsCard(
          title: tr('settings.messages.show_card'),
          children: [
            _SettingsRow(
              title: tr('settings.messages.show_tools'),
              description: tr('settings.messages.show_tools_desc'),
              control: _SettingsToggle(
                key: const Key('settings_show_tool_messages'),
                value: _showToolMessages,
                label: tr('settings.messages.show_tools'),
                onChanged: (value) => _refresh(() {
                  _showToolMessages = value;
                  _displayStatus = null;
                }),
              ),
            ),
            _SettingsRow(
              title: tr('settings.messages.show_time'),
              description: tr('settings.messages.show_time_desc'),
              control: _SettingsToggle(
                key: const Key('settings_show_timestamps'),
                value: _showTimestamps,
                label: tr('settings.messages.show_time'),
                onChanged: (value) => _refresh(() {
                  _showTimestamps = value;
                  _displayStatus = null;
                }),
              ),
            ),
            _SettingsRow(
              title: tr('settings.messages.live_response'),
              description: tr('settings.messages.live_response_desc'),
              control: _SettingsToggle(
                key: const Key('settings_show_live_response'),
                value: _showLiveResponse,
                label: tr('settings.messages.live_response'),
                onChanged: (value) => _refresh(() {
                  _showLiveResponse = value;
                  _displayStatus = null;
                }),
              ),
            ),
            _SettingsRow(
              title: tr('settings.messages.compact'),
              description: tr('settings.messages.compact_desc'),
              control: _SettingsToggle(
                key: const Key('settings_compact_messages'),
                value: _compactMessages,
                label: tr('settings.messages.compact'),
                onChanged: (value) => _refresh(() {
                  _compactMessages = value;
                  _displayStatus = null;
                }),
              ),
            ),
            _SettingsRow(
              title: tr('settings.messages.saving_card'),
              description:
                  _displayStatus ?? tr('settings.messages.saving_hint'),
              control: _SettingsButton(
                key: const Key('settings_save_messages'),
                label: tr('common.save'),
                prominent: true,
                onPressed: _settings.saving
                    ? null
                    : _saveMessageDisplaySettings,
              ),
            ),
          ],
        ),
        _SettingsCard(
          title: tr('settings.messages.how_card'),
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
              child: Text(
                tr('settings.messages.how_desc'),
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

  /// Saves only the appearance keys this section owns. It must not read the
  /// Messages drafts: pressing «Сохранить» here used to commit an unsaved
  /// visibility change from another section.
  Future<void> _saveAppearanceSettings() async {
    final settings = _settings.snapshot.settings.copyWith(
      messageFontSize: _fontSizeDraft.round(),
    );
    final error = await _settings.saveSettings(settings);
    if (!mounted) {
      return;
    }
    _refresh(() => _displayStatus = error ?? tr('common.saved'));
    if (error == null) {
      widget.controller.applyClientSettings(_settings.snapshot.settings);
    }
  }

  /// Saves only the transcript visibility keys owned by «Сообщения».
  /// The font size is read from the saved snapshot, never from the appearance
  /// slider draft, so a section cannot persist another section's edits.
  Future<void> _saveMessageDisplaySettings() async {
    final settings = _settings.snapshot.settings.copyWith(
      showToolMessages: _showToolMessages,
      showMessageTimestamps: _showTimestamps,
      showLiveResponse: _showLiveResponse,
      compactMessages: _compactMessages,
    );
    final error = await _settings.saveSettings(settings);
    if (!mounted) {
      return;
    }
    _refresh(() => _displayStatus = error ?? tr('common.saved'));
    if (error == null) {
      widget.controller.applyClientSettings(_settings.snapshot.settings);
    }
  }
}

/// `Slider` from Views.swift:4667–4671: 142 pt wide, 12…18 pt, 1 pt steps.
/// The reference prints the value in a 38 pt monospaced column next to it.
class _SettingsSlider extends StatelessWidget {
  const _SettingsSlider({
    super.key,
    required this.value,
    required this.min,
    required this.max,
    required this.divisions,
    required this.onChanged,
  });

  final double value;
  final double min;
  final double max;
  final int divisions;
  final ValueChanged<double> onChanged;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return SizedBox(
      height: 26,
      child: SliderTheme(
        data: SliderTheme.of(context).copyWith(
          trackHeight: 2,
          activeTrackColor: accent,
          inactiveTrackColor: PrismColors.line,
          thumbColor: accent,
          overlayColor: accent.withValues(alpha: 0.12),
          thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 5),
          overlayShape: const RoundSliderOverlayShape(overlayRadius: 10),
          tickMarkShape: SliderTickMarkShape.noTickMark,
          showValueIndicator: ShowValueIndicator.never,
        ),
        child: Slider(
          value: value,
          min: min,
          max: max,
          divisions: divisions,
          label: '${value.round()} pt',
          onChanged: onChanged,
        ),
      ),
    );
  }
}

/// Round accent swatch from `Views.swift:4611–4635`.
///
/// The selected swatch keeps a 32 pt ring in its own colour; an unselected one
/// only gets the 27 pt neutral stroke, exactly like the reference's two
/// overlapping circles.
class _AccentSwatch extends StatelessWidget {
  const _AccentSwatch({
    super.key,
    required this.preset,
    required this.selected,
    required this.onTap,
  });

  final PrismAccentPreset preset;
  final bool selected;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: '${tr(preset.titleKey)} · ${preset.hex}',
      child: Semantics(
        button: true,
        selected: selected,
        label: tr(preset.titleKey),
        child: PrismPressable(
          onPressed: onTap,
          builder: (context, hovered, focused) => SizedBox(
            width: 34,
            height: 34,
            child: Center(
              child: Container(
                width: selected ? 32 : 27,
                height: selected ? 32 : 27,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  border: Border.all(
                    color: selected
                        ? preset.color
                        : (focused
                              ? PrismColors.text.withValues(alpha: 0.9)
                              : PrismColors.text.withValues(alpha: 0.20)),
                    width: selected ? 2 : 1,
                  ),
                ),
                child: Center(
                  child: Container(
                    width: 25,
                    height: 25,
                    decoration: BoxDecoration(
                      color: preset.color,
                      shape: BoxShape.circle,
                    ),
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// Two- or three-way segmented control from the reference's `Picker`
/// (`.pickerStyle(.segmented)`). The system style keeps a 26 pt rail and the
/// standard style the larger 30 pt rail; both use the active accent only for
/// the selected segment.
class _SettingsSegmented<T> extends StatelessWidget {
  const _SettingsSegmented({
    super.key,
    required this.value,
    required this.options,
    required this.onChanged,
    this.width = 210,
  });

  final T value;
  final List<({T value, String label})> options;
  final ValueChanged<T> onChanged;
  final double width;

  @override
  Widget build(BuildContext context) {
    final standard =
        PrismControlStyleScope.of(context) == PrismControlStyle.standard;
    final accent = Theme.of(context).colorScheme.primary;
    return Container(
      width: width,
      height: standard ? 30 : 26,
      padding: const EdgeInsets.all(2),
      decoration: BoxDecoration(
        color: PrismColors.background,
        borderRadius: BorderRadius.circular(standard ? 8 : 6),
        border: Border.all(color: PrismColors.line),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final option in options)
            Expanded(
              child: PrismPressable(
                onPressed: option.value == value
                    ? null
                    : () => onChanged(option.value),
                builder: (context, hovered, focused) {
                  final selected = option.value == value;
                  return AnimatedContainer(
                    duration: const Duration(milliseconds: 100),
                    alignment: Alignment.center,
                    decoration: BoxDecoration(
                      color: selected
                          ? accent.withValues(alpha: 0.16)
                          : (hovered && option.value != value
                                ? PrismColors.surfaceRaised
                                : Colors.transparent),
                      borderRadius: BorderRadius.circular(standard ? 6 : 4),
                      border: selected
                          ? Border.all(color: accent.withValues(alpha: 0.55))
                          : (focused ? Border.all(color: accent) : null),
                    ),
                    child: Text(
                      option.label,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: prismTextStyle(
                        size: 9.5,
                        weight: selected ? FontWeight.w600 : FontWeight.w400,
                        color: selected ? PrismColors.text : PrismColors.muted,
                      ),
                    ),
                  );
                },
              ),
            ),
        ],
      ),
    );
  }
}
