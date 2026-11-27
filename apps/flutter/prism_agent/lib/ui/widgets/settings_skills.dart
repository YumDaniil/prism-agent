part of 'settings_window.dart';

/// «Навыки».
///
/// Data comes from `skills.manage` (`action: catalog` / `action: read`), a
/// read-only gateway surface. The reference has no skill browser — its only
/// skill UI is the `skill_view` block in the reasoning timeline
/// (`PrismReasoningSection.swift:116–130`) — so this section is built from the
/// same cards and rows as «Инструменты» instead of an invented layout.
///
/// The core reports `can_toggle: false`; the section shows the profile's
/// `enabled` verdict as a badge and says plainly that switching is not
/// available, rather than drawing a switch that cannot persist.
extension _SkillsSection on _PrismSettingsWindowState {
  void _onSkillsQueryChanged() {
    _skills.setQuery(_skillsSearch.text);
  }

  Widget _skillsContent() {
    final selected = _skills.selected;
    if (selected != null) {
      return _skillDetail(selected);
    }
    final groups = _skills.groups;
    final total = _skills.skills.length;
    final categories = groups.length;
    _skillList.sync(
      groups.values.fold<int>(0, (sum, rows) => sum + rows.length),
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: [
        _SettingsCard(
          title: tr('settings.tools.search_card'),
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
              child: SizedBox(
                height: 30,
                child: _SettingsTextField(
                  key: const Key('settings_skills_search'),
                  controller: _skillsSearch,
                  hint: tr('settings.skills.search_hint'),
                ),
              ),
            ),
            _SettingsRow(
              title: tr('settings.tools.read_card'),
              description: tr(
                'settings.skills.read_desc',
                args: {'total': total, 'categories': categories},
              ),
              control: _SettingsButton(
                key: const Key('settings_skills_retry'),
                label: _skills.loading
                    ? tr('common.reading')
                    : tr('common.refresh'),
                onPressed: _skills.loading ? null : _skills.load,
              ),
            ),
            _SettingsRow(
              title: tr('settings.skills.toggle_card'),
              description: _skills.canToggle
                  ? tr('settings.skills.toggle_supported')
                  : tr('settings.skills.toggle_read_only'),
              control: Text(
                tr('settings.skills.read_only'),
                key: const Key('settings_skills_readonly'),
                style: prismTextStyle(size: 9, color: PrismColors.dim),
              ),
            ),
            if (_skills.error != null && _skills.skills.isNotEmpty)
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 10),
                child: Text(
                  tr(
                    'settings.skills.refresh_failed',
                    args: {'error': _skills.error},
                  ),
                  key: const Key('settings_skills_stale'),
                  style: prismTextStyle(
                    size: 9,
                    height: 1.4,
                    color: PrismColors.danger,
                  ),
                ),
              ),
          ],
        ),
        if (_skills.loading && _skills.skills.isEmpty)
          _SettingsCard(
            title: tr('settings.skills.reading_card'),
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 6),
                child: Text(
                  tr('settings.skills.loading'),
                  style: TextStyle(
                    fontSize: 10,
                    height: 1.45,
                    color: PrismColors.muted,
                  ),
                ),
              ),
              const Padding(
                key: Key('settings_skills_loading'),
                padding: EdgeInsets.fromLTRB(13, 0, 13, 13),
                child: PrismSkeletonTextRows(rows: 4, padding: EdgeInsets.zero),
              ),
            ],
          )
        else if (_skills.error != null && _skills.skills.isEmpty)
          _SettingsCard(
            title: tr('settings.skills.unavailable'),
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 8),
                child: Text(
                  _skills.error!,
                  key: const Key('settings_skills_error'),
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
                    key: const Key('settings_skills_error_retry'),
                    label: tr('common.retry'),
                    onPressed: _skills.loading ? null : _skills.load,
                  ),
                ),
              ),
            ],
          )
        else if (_skills.skills.isEmpty)
          _SettingsCard(
            title: tr('settings.skills.none'),
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
                child: Text(
                  tr('settings.skills.none_note'),
                  key: const Key('settings_skills_empty'),
                  style: prismTextStyle(
                    size: 10,
                    height: 1.45,
                    color: PrismColors.muted,
                  ),
                ),
              ),
            ],
          )
        else if (groups.isEmpty)
          _SettingsCard(
            title: tr('settings.skills.nothing_found'),
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(13, 0, 13, 13),
                child: Text(
                  tr(
                    'settings.skills.no_match',
                    args: {'query': _skillsSearch.text.trim(), 'total': total},
                  ),
                  key: const Key('settings_skills_no_results'),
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
          for (final entry in groups.entries)
            _SettingsCard(
              title: entry.key,
              children: [
                for (var index = 0; index < entry.value.length; index++)
                  _skillRow(
                    entry.value[index],
                    _skillOffset(groups, entry.key) + index,
                  ),
              ],
            ),
      ],
    );
  }

  int _skillOffset(Map<String, List<PrismSkill>> groups, String key) {
    var offset = 0;
    for (final entry in groups.entries) {
      if (entry.key == key) {
        break;
      }
      offset += entry.value.length;
    }
    return offset;
  }

  Widget _skillRow(PrismSkill skill, int index) {
    return _SettingsRow(
      title: skill.name,
      description: skill.description.isEmpty
          ? tr('settings.skills.no_description')
          : skill.description,
      control: Row(
        mainAxisSize: MainAxisSize.min,
        spacing: 8,
        children: [
          _skillBadge(
            skill.enabled
                ? tr('settings.skills.enabled')
                : tr('settings.skills.disabled'),
            danger: !skill.enabled,
          ),
          Focus(
            onKeyEvent: (node, event) =>
                _skillList.handleKeyEvent(index, event),
            child: Semantics(
              button: true,
              label: skill.name,
              child: PrismPressable(
                key: Key('settings_skill_row_${skill.name}'),
                focusNode: _skillList.nodeAt(index),
                onPressed: () => _skills.open(skill),
                builder: (context, hovered, focused) => AnimatedContainer(
                  duration: PrismMetrics.fastTransition,
                  curve: Curves.easeOut,
                  padding: const EdgeInsets.symmetric(
                    horizontal: 9,
                    vertical: 5,
                  ),
                  decoration: BoxDecoration(
                    color: hovered
                        ? PrismColors.ink(
                            alpha: PrismMetrics.rowHoverFillOpacity,
                          )
                        : Colors.transparent,
                    borderRadius: BorderRadius.circular(5),
                    border: Border.all(
                      color: focused
                          ? Theme.of(context).colorScheme.primary.withValues(
                              alpha: PrismMetrics.focusRingOpacity,
                            )
                          : PrismColors.line,
                    ),
                  ),
                  child: Text(
                    tr('settings.skills.open'),
                    style: prismTextStyle(size: 10, color: PrismColors.text),
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _skillDetail(PrismSkill skill) {
    final body = skill.content?.trim() ?? '';
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      spacing: PrismMetrics.commandCenterContentSpacing,
      children: [
        Align(
          alignment: Alignment.centerLeft,
          child: _SettingsButton(
            key: const Key('settings_skills_back'),
            label: tr('settings.skills.back'),
            onPressed: _skills.close,
          ),
        ),
        Container(
          key: const Key('settings_skills_detail'),
          decoration: BoxDecoration(
            color: PrismColors.sidebar,
            borderRadius: BorderRadius.circular(PrismMetrics.controlCardRadius),
            border: Border.all(
              color: PrismColors.ink(
                alpha: PrismMetrics.controlCardStrokeOpacity,
              ),
            ),
          ),
          padding: const EdgeInsets.fromLTRB(13, 12, 13, 13),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            spacing: 7,
            children: [
              Text(
                skill.name,
                key: const Key('settings_skill_title'),
                style: prismTextStyle(
                  size: 13,
                  weight: FontWeight.w600,
                  color: PrismColors.text,
                ),
              ),
              if (skill.description.isNotEmpty)
                Text(
                  skill.description,
                  style: prismTextStyle(
                    size: 9.5,
                    height: 1.4,
                    color: PrismColors.muted,
                  ),
                ),
              Wrap(
                spacing: 7,
                runSpacing: 5,
                children: [
                  if (skill.category.isNotEmpty)
                    _skillBadge(skill.category, neutral: true),
                  _skillBadge(
                    skill.enabled
                        ? tr('settings.skills.enabled')
                        : tr('settings.skills.disabled'),
                    danger: !skill.enabled,
                  ),
                  if (skill.path.isNotEmpty)
                    _skillBadge('SKILL.md', neutral: true),
                ],
              ),
              if (_skills.detailLoading && body.isEmpty)
                Text(
                  tr('settings.skills.reading_instruction'),
                  key: const Key('settings_skill_loading'),
                  style: prismTextStyle(
                    size: 10,
                    height: 1.45,
                    color: PrismColors.muted,
                  ),
                )
              else if (_skills.detailError != null && body.isEmpty)
                Text(
                  _skills.detailError!,
                  key: const Key('settings_skill_error'),
                  style: prismTextStyle(
                    size: 10,
                    height: 1.45,
                    color: PrismColors.danger,
                  ),
                )
              else
                SelectableText(
                  body,
                  key: const Key('settings_skill_content'),
                  style: prismTextStyle(
                    size: 10,
                    height: 1.5,
                    color: PrismColors.text,
                  ),
                ),
              if (!_skills.canToggle)
                Text(
                  tr('settings.skills.read_only_note'),
                  key: const Key('settings_skill_readonly'),
                  style: prismTextStyle(
                    size: 8.5,
                    height: 1.4,
                    color: PrismColors.dim,
                  ),
                ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _skillBadge(
    String label, {
    bool danger = false,
    bool neutral = false,
  }) {
    final color = danger
        ? PrismColors.danger
        : neutral
        ? PrismColors.muted
        : PrismColors.brandInk;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.10),
        borderRadius: BorderRadius.circular(4),
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Text(label, style: prismTextStyle(size: 8.5, color: color)),
    );
  }
}
