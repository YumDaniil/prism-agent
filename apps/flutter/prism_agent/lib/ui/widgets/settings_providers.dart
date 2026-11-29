part of 'settings_window.dart';

/// «Провайдеры моделей» — the collapsible card above the key form.
///
/// The reference renders one card per provider with an accordion inside
/// (`Views.swift:3733–3790`); this client keeps a single card whose rows are
/// the list itself. The header is the collapse control and starts expanded, so
/// the list is visible without a click.
class _ProvidersCard extends StatelessWidget {
  const _ProvidersCard({
    required this.expanded,
    required this.onToggleExpanded,
    required this.children,
    this.titleOverride,
    this.descriptionOverride,
  });

  final bool expanded;
  final VoidCallback onToggleExpanded;
  final List<Widget> children;
  final String? titleOverride;
  final String? descriptionOverride;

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
        children: <Widget>[
          Semantics(
            button: true,
            expanded: expanded,
            label: expanded
                ? tr('settings.providers.collapse_list')
                : tr('settings.providers.expand_list'),
            child: PrismPressable(
              key: const Key('settings_providers_toggle'),
              onPressed: onToggleExpanded,
              builder: (context, hovered, focused) => AnimatedContainer(
                duration: PrismMetrics.fastTransition,
                padding: const EdgeInsets.fromLTRB(
                  PrismMetrics.controlCardHeaderHorizontalPadding,
                  PrismMetrics.controlCardHeaderTopPadding,
                  PrismMetrics.controlCardHeaderHorizontalPadding,
                  PrismMetrics.controlCardHeaderBottomPadding,
                ),
                decoration: BoxDecoration(
                  color: hovered
                      ? PrismColors.ink(alpha: PrismMetrics.rowHoverFillOpacity)
                      : Colors.transparent,
                  borderRadius: BorderRadius.vertical(
                    top: Radius.circular(PrismMetrics.controlCardRadius),
                  ),
                ),
                child: Row(
                  spacing: 6,
                  children: <Widget>[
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
                      titleOverride ?? tr('settings.providers.models_card'),
                      style: prismTextStyle(
                        size: PrismMetrics.controlCardHeaderTextSize,
                        weight: FontWeight.w600,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(
              PrismMetrics.controlCardHeaderHorizontalPadding,
              0,
              PrismMetrics.controlCardHeaderHorizontalPadding,
              10,
            ),
            child: Text(
              descriptionOverride ?? tr('settings.providers.models_desc'),
              key: const Key('settings_providers_description'),
              style: prismTextStyle(
                size: 9,
                height: 1.35,
                color: PrismColors.dim,
              ),
            ),
          ),
          if (expanded) ...children,
        ],
      ),
    );
  }
}

/// One provider line: title on the left, the core's credential verdict on the
/// right, chevron at the end. Selected rows carry the accent fill and open the
/// key form directly underneath, so the form always edits the row the user
/// just chose.
class _ProviderRow extends StatelessWidget {
  const _ProviderRow({
    required this.provider,
    required this.status,
    required this.selected,
    required this.expanded,
    required this.onTap,
    this.form,
  });

  final PrismProviderKey provider;
  final String status;
  final bool selected;
  final bool expanded;
  final VoidCallback onTap;

  /// Built only for the expanded row; `null` keeps the row folded.
  final Widget? form;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return AnimatedContainer(
      key: Key('settings_provider_tile_${provider.id}'),
      duration: PrismMetrics.fastTransition,
      decoration: BoxDecoration(
        color: selected
            ? accent.withValues(alpha: 0.10)
            : PrismColors.background,
        borderRadius: BorderRadius.circular(7),
        border: Border.all(
          color: selected ? accent.withValues(alpha: 0.38) : PrismColors.line,
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: <Widget>[
          Semantics(
            button: true,
            selected: selected,
            expanded: expanded,
            child: PrismPressable(
              key: Key('settings_provider_row_${provider.id}'),
              onPressed: onTap,
              builder: (context, hovered, focused) => AnimatedContainer(
                duration: PrismMetrics.fastTransition,
                padding: const EdgeInsets.fromLTRB(10, 8, 8, 8),
                decoration: BoxDecoration(
                  color: hovered && !selected
                      ? PrismColors.ink(alpha: PrismMetrics.rowHoverFillOpacity)
                      : Colors.transparent,
                  borderRadius: BorderRadius.circular(7),
                ),
                child: Row(
                  spacing: 8,
                  children: <Widget>[
                    Expanded(
                      child: Text(
                        provider.label,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: prismTextStyle(
                          size: 10.5,
                          weight: FontWeight.w500,
                          color: selected
                              ? PrismColors.textStrong
                              : PrismColors.text,
                        ),
                      ),
                    ),
                    Flexible(
                      child: Text(
                        status,
                        key: Key('settings_provider_status_${provider.id}'),
                        maxLines: 2,
                        textAlign: TextAlign.right,
                        overflow: TextOverflow.ellipsis,
                        style: prismTextStyle(
                          size: 9,
                          height: 1.25,
                          color: PrismColors.muted,
                        ),
                      ),
                    ),
                    if (provider.keyHint.isNotEmpty)
                      Text(
                        provider.keyHint,
                        key: Key('settings_provider_mask_${provider.id}'),
                        maxLines: 1,
                        style: prismMonoStyle(
                          fontSize: 8.5,
                          color: PrismColors.dim,
                        ),
                      ),
                    AnimatedRotation(
                      turns: expanded ? 0.25 : 0,
                      duration: const Duration(milliseconds: 120),
                      child: Icon(
                        Icons.chevron_right_rounded,
                        size: 13,
                        color: PrismColors.dim,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
          if (expanded && form != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(10, 0, 10, 8),
              child: form,
            ),
        ],
      ),
    );
  }
}

/// The empty-profile state of «Провайдеры моделей».
///
/// A core that started with a pristine profile answers `provider_configured:
/// false` and reports no key rows at all. Rendering that as an empty list made
/// the app look broken; this card says what happened in words, names the
/// providers the core's catalog offers, and carries one action that opens the
/// key form, so the user is never left with a blank box.
class _ProvidersNotConfigured extends StatelessWidget {
  const _ProvidersNotConfigured({
    super.key,
    required this.availableProviders,
    required this.revealForm,
  });

  /// Labels from the core's model catalog, minus the custom endpoint: that one
  /// needs an address as well as a key and has its own card.
  final List<String> availableProviders;
  final VoidCallback revealForm;

  @override
  Widget build(BuildContext context) {
    final names = availableProviders.toSet().toList();
    return Padding(
      padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 8,
        children: <Widget>[
          Row(
            spacing: 6,
            children: <Widget>[
              Icon(Icons.key_off_rounded, size: 13, color: PrismColors.muted),
              Expanded(
                child: Text(
                  tr('settings.providers.not_configured'),
                  key: const Key('settings_providers_not_configured_title'),
                  style: prismTextStyle(
                    size: 10.5,
                    weight: FontWeight.w600,
                    color: PrismColors.textStrong,
                  ),
                ),
              ),
            ],
          ),
          Text(
            tr('settings.providers.not_configured_desc'),
            key: const Key('settings_providers_not_configured_desc'),
            style: prismTextStyle(
              size: 9.5,
              height: 1.4,
              color: PrismColors.muted,
            ),
          ),
          Text(
            names.isEmpty
                ? tr('settings.providers.not_configured_none')
                : tr(
                    'settings.providers.not_configured_available',
                    args: <String, Object?>{'list': names.join(', ')},
                  ),
            key: const Key('settings_providers_available'),
            style: prismTextStyle(
              size: 9,
              height: 1.35,
              color: PrismColors.dim,
            ),
          ),
          Align(
            alignment: Alignment.centerLeft,
            child: _SettingsButton(
              key: const Key('settings_providers_add_key'),
              label: tr('settings.providers.add_key'),
              prominent: true,
              onPressed: revealForm,
            ),
          ),
        ],
      ),
    );
  }
}

/// The key form of one provider. It keeps the shape of the original card:
/// the saved mask, a write-only «Новый ключ» field, «Сохранить ключ» and,
/// when Core can really probe the provider, «Проверить ключ».
class _ProviderKeyForm extends StatelessWidget {
  const _ProviderKeyForm({
    required this.provider,
    required this.keyLabel,
    required this.canSave,
    required this.canCheck,
    required this.keyInput,
    required this.keyStatus,
    required this.saving,
    required this.checking,
    required this.checkLabel,
    required this.onSave,
    required this.onCheck,
    required this.onKeyChanged,
  });

  final PrismProviderKey provider;
  final String keyLabel;
  final bool canSave;
  final bool canCheck;
  final TextEditingController keyInput;
  final String? keyStatus;
  final bool saving;
  final bool checking;
  final String checkLabel;
  final VoidCallback onSave;
  final VoidCallback onCheck;
  final VoidCallback onKeyChanged;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: <Widget>[
        _SettingsRow(
          title: tr('settings.providers.key'),
          description: tr('settings.providers.key_desc'),
          control: Text(
            keyLabel,
            key: const Key('settings_key_status'),
            style: prismTextStyle(
              size: 9,
              weight: FontWeight.w500,
              color: provider.authenticated
                  ? PrismColors.success
                  : PrismColors.muted,
            ),
          ),
        ),
        _SettingsRow(
          title: tr('settings.providers.new_key'),
          description: canSave
              ? tr('settings.providers.new_key_desc')
              : tr('settings.providers.read_only_desc'),
          control: SizedBox(
            width: 220,
            child: _SettingsTextField(
              key: const Key('settings_key_input'),
              controller: keyInput,
              hint: tr('settings.providers.key_hint'),
              obscureText: true,
              enabled: canSave,
              onChanged: (_) => onKeyChanged(),
            ),
          ),
        ),
        _SettingsRow(
          title: tr('settings.general.saving'),
          description: keyStatus ?? tr('settings.providers.key_save_desc'),
          control: _SettingsButton(
            key: const Key('settings_save_key'),
            label: tr('settings.providers.save_key'),
            prominent: true,
            onPressed: !canSave || saving || keyInput.text.trim().isEmpty
                ? null
                : onSave,
          ),
        ),
        if (canCheck)
          _SettingsRow(
            title: tr('settings.providers.check'),
            description: checkLabel,
            control: _SettingsButton(
              key: const Key('settings_check_key'),
              label: checking
                  ? tr('settings.providers.checking')
                  : tr('settings.providers.check_key'),
              onPressed: checking || !provider.authenticated ? null : onCheck,
            ),
          ),
      ],
    );
  }
}
