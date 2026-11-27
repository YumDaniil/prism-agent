/// Searchable index of the settings window's parameters.
///
/// The window used to filter only section titles and a handful of keywords, so
/// «автоодобрение» or «шрифт» found nothing even though both rows exist. Each
/// entry names one painted parameter: the label key it uses and a hidden
/// keywords key (RU + EN) from the same catalog. The navigation filter and the
/// hit list both read this one list, so a section can never claim a search hit
/// the person cannot see.
library;

import '../i18n/prism_i18n.dart';

/// One parameter inside one settings section.
class PrismSettingsSearchEntry {
  const PrismSettingsSearchEntry({
    required this.sectionId,
    required this.slug,
    required this.titleKey,
    required this.keywordsKey,
  });

  /// `PrismSettingsSection.id` of the section that paints this parameter.
  final String sectionId;

  /// Stable id inside the section; used for widget keys in the hit list.
  final String slug;

  /// The same i18n key the row paints, so the hit is worded as the row is.
  final String titleKey;

  /// Hidden bilingual keywords (`settings.search.<section>.<slug>`).
  final String keywordsKey;

  String get title => tr(titleKey);

  String get sectionTitle => tr('settings.nav.$sectionId.title');

  /// The translated label plus the section name. Matching the section name too
  /// keeps a hit visible when the person types the section and then a word.
  String get haystack => '$title $sectionTitle ${tr(keywordsKey)}';
}

/// Case- and `ё`-insensitive word match.
///
/// A token matches when it contains the query (`шрифт` → `шрифты`) or the query
/// contains the token (already a longer word). Whole-string `contains` covers a
/// multi-word query.
bool prismSettingsTextMatches(String query, String haystack) {
  final needle = _fold(query);
  if (needle.isEmpty) {
    return true;
  }
  final text = _fold(haystack);
  if (text.contains(needle)) {
    return true;
  }
  for (final token in text.split(RegExp(r'[^\p{L}\p{N}_#]+', unicode: true))) {
    if (token.isEmpty) {
      continue;
    }
    if (token.contains(needle)) {
      return true;
    }
    if (needle.length >= 3 && token.length >= 4 && needle.contains(token)) {
      return true;
    }
  }
  return false;
}

String _fold(String value) =>
    value.trim().toLowerCase().replaceAll('\u0451', '\u0435');

/// Every parameter hit for [query]; [sectionId] narrows it to one section.
List<PrismSettingsSearchEntry> prismSettingsHits(
  String query, {
  String? sectionId,
}) {
  if (query.trim().isEmpty) {
    return const <PrismSettingsSearchEntry>[];
  }
  return <PrismSettingsSearchEntry>[
    for (final entry in prismSettingsSearchIndex)
      if ((sectionId == null || entry.sectionId == sectionId) &&
          prismSettingsTextMatches(query, entry.haystack))
        entry,
  ];
}

/// True when at least one parameter of [sectionId] answers [query].
bool prismSettingsSectionHasHit(String query, String sectionId) {
  for (final entry in prismSettingsSearchIndex) {
    if (entry.sectionId == sectionId &&
        prismSettingsTextMatches(query, entry.haystack)) {
      return true;
    }
  }
  return false;
}

/// The index itself. Order follows the settings navigation.
const List<PrismSettingsSearchEntry> prismSettingsSearchIndex =
    <PrismSettingsSearchEntry>[
      PrismSettingsSearchEntry(
        sectionId: 'general',
        slug: 'language',
        titleKey: 'settings.general.language',
        keywordsKey: 'settings.search.general.language',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'general',
        slug: 'default_mode',
        titleKey: 'settings.general.default_mode',
        keywordsKey: 'settings.search.general.default_mode',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'general',
        slug: 'refresh_sessions',
        titleKey: 'settings.general.refresh_sessions',
        keywordsKey: 'settings.search.general.refresh_sessions',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'general',
        slug: 'launch_command_center',
        titleKey: 'settings.general.launch_command_center',
        keywordsKey: 'settings.search.general.launch_command_center',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'general',
        slug: 'refresh_catalog',
        titleKey: 'settings.general.refresh_catalog',
        keywordsKey: 'settings.search.general.refresh_catalog',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'general',
        slug: 'default_model',
        titleKey: 'settings.general.default_model',
        keywordsKey: 'settings.search.general.default_model',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'general',
        slug: 'reasoning',
        titleKey: 'settings.models.reasoning',
        keywordsKey: 'settings.search.general.reasoning',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'general',
        slug: 'max_steps',
        titleKey: 'settings.limits.max_steps',
        keywordsKey: 'settings.search.general.max_steps',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'general',
        slug: 'max_tokens',
        titleKey: 'settings.limits.max_tokens',
        keywordsKey: 'settings.search.general.max_tokens',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'general',
        slug: 'notify_threshold',
        titleKey: 'settings.limits.notify_threshold',
        keywordsKey: 'settings.search.general.notify_threshold',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'general',
        slug: 'presets',
        titleKey: 'settings.general.presets_card',
        keywordsKey: 'settings.search.general.presets',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'sessions',
        slug: 'show_sidebar',
        titleKey: 'settings.sessions.show_sidebar',
        keywordsKey: 'settings.search.sessions.show_sidebar',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'sessions',
        slug: 'autoscroll',
        titleKey: 'settings.sessions.autoscroll',
        keywordsKey: 'settings.search.sessions.autoscroll',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'sessions',
        slug: 'list',
        titleKey: 'settings.sessions.list_card',
        keywordsKey: 'settings.search.sessions.list',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'sessions',
        slug: 'refresh',
        titleKey: 'settings.sessions.refresh',
        keywordsKey: 'settings.search.sessions.refresh',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'sessions',
        slug: 'actions',
        titleKey: 'settings.sessions.rename',
        keywordsKey: 'settings.search.sessions.actions',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'messages',
        slug: 'show_tools',
        titleKey: 'settings.messages.show_tools',
        keywordsKey: 'settings.search.messages.show_tools',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'messages',
        slug: 'timestamps',
        titleKey: 'settings.messages.show_time',
        keywordsKey: 'settings.search.messages.timestamps',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'messages',
        slug: 'live',
        titleKey: 'settings.messages.live_response',
        keywordsKey: 'settings.search.messages.live',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'messages',
        slug: 'compact',
        titleKey: 'settings.messages.compact',
        keywordsKey: 'settings.search.messages.compact',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'messages',
        slug: 'save',
        titleKey: 'settings.messages.saving_card',
        keywordsKey: 'settings.search.messages.save',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'mail',
        slug: 'account',
        titleKey: 'settings.mail.account_card',
        keywordsKey: 'settings.search.mail.account',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'mail',
        slug: 'imap',
        titleKey: 'settings.mail.imap_server',
        keywordsKey: 'settings.search.mail.imap',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'mail',
        slug: 'smtp',
        titleKey: 'settings.mail.smtp_server',
        keywordsKey: 'settings.search.mail.smtp',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'mail',
        slug: 'login',
        titleKey: 'settings.mail.mailbox',
        keywordsKey: 'settings.search.mail.login',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'mail',
        slug: 'password',
        titleKey: 'settings.mail.password',
        keywordsKey: 'settings.search.mail.password',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'mail',
        slug: 'folder',
        titleKey: 'settings.mail.default_folder',
        keywordsKey: 'settings.search.mail.folder',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'mail',
        slug: 'from',
        titleKey: 'settings.mail.from',
        keywordsKey: 'settings.search.mail.from',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'mail',
        slug: 'test',
        titleKey: 'settings.mail.check',
        keywordsKey: 'settings.search.mail.test',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'appearance',
        slug: 'theme',
        titleKey: 'settings.appearance.theme',
        keywordsKey: 'settings.search.appearance.theme',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'appearance',
        slug: 'compact_window',
        titleKey: 'settings.appearance.compact_window',
        keywordsKey: 'settings.search.appearance.compact_window',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'appearance',
        slug: 'chat_view',
        titleKey: 'settings.appearance.chat_view',
        keywordsKey: 'settings.search.appearance.chat_view',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'appearance',
        slug: 'scale',
        titleKey: 'settings.appearance.scale',
        keywordsKey: 'settings.search.appearance.scale',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'appearance',
        slug: 'accent',
        titleKey: 'settings.appearance.accent_card',
        keywordsKey: 'settings.search.appearance.accent',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'appearance',
        slug: 'controls',
        titleKey: 'settings.appearance.controls',
        keywordsKey: 'settings.search.appearance.controls',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'appearance',
        slug: 'font_size',
        titleKey: 'settings.appearance.message_text',
        keywordsKey: 'settings.search.appearance.font_size',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'appearance',
        slug: 'composer_lines',
        titleKey: 'settings.appearance.composer_lines',
        keywordsKey: 'settings.search.appearance.composer_lines',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'appearance',
        slug: 'core_section',
        titleKey: 'settings.appearance.core_section',
        keywordsKey: 'settings.search.appearance.core_section',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'modes',
        slug: 'list',
        titleKey: 'settings.modes.title',
        keywordsKey: 'settings.search.modes.list',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'modes',
        slug: 'default_model',
        titleKey: 'settings.modes.default_model',
        keywordsKey: 'settings.search.modes.default_model',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'modes',
        slug: 'actions',
        titleKey: 'settings.modes.actions_card',
        keywordsKey: 'settings.search.modes.actions',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'modes',
        slug: 'storage',
        titleKey: 'settings.modes.stored_in_client',
        keywordsKey: 'settings.search.modes.storage',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'tools',
        slug: 'toolsets',
        titleKey: 'settings.tools.read_card',
        keywordsKey: 'settings.search.tools.toolsets',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'tools',
        slug: 'auto_all',
        titleKey: 'settings.tools.auto_all_title',
        keywordsKey: 'settings.search.tools.auto_all',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'tools',
        slug: 'auto_irreversible',
        titleKey: 'settings.tools.auto_irreversible_title',
        keywordsKey: 'settings.search.tools.auto_irreversible',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'tools',
        slug: 'permissions',
        titleKey: 'settings.tools.mode_row_title',
        keywordsKey: 'settings.search.tools.permissions',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'tools',
        slug: 'capabilities',
        titleKey: 'settings.tools.capabilities_card',
        keywordsKey: 'settings.search.tools.capabilities',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'tools',
        slug: 'reset',
        titleKey: 'settings.tools.reset_card',
        keywordsKey: 'settings.search.tools.reset',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'skills',
        slug: 'catalog',
        titleKey: 'settings.skills.toggle_card',
        keywordsKey: 'settings.search.skills.catalog',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'skills',
        slug: 'search',
        titleKey: 'settings.skills.search_hint',
        keywordsKey: 'settings.search.skills.search',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'skills',
        slug: 'read_only',
        titleKey: 'settings.skills.read_only',
        keywordsKey: 'settings.search.skills.read_only',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'skills',
        slug: 'open',
        titleKey: 'settings.skills.open',
        keywordsKey: 'settings.search.skills.open',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'providers',
        slug: 'list',
        titleKey: 'settings.providers.card',
        keywordsKey: 'settings.search.providers.list',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'providers',
        slug: 'key',
        titleKey: 'settings.providers.key',
        keywordsKey: 'settings.search.providers.key',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'providers',
        slug: 'save_key',
        titleKey: 'settings.providers.save_key',
        keywordsKey: 'settings.search.providers.save_key',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'providers',
        slug: 'check',
        titleKey: 'settings.providers.check_key',
        keywordsKey: 'settings.search.providers.check',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'models',
        slug: 'route',
        titleKey: 'settings.models.route_card',
        keywordsKey: 'settings.search.models.route',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'models',
        slug: 'catalog',
        titleKey: 'settings.models.catalog_card',
        keywordsKey: 'settings.search.models.catalog',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'models',
        slug: 'refresh',
        titleKey: 'settings.models.apply_card',
        keywordsKey: 'settings.search.models.refresh',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'models',
        slug: 'reasoning',
        titleKey: 'settings.models.reasoning',
        keywordsKey: 'settings.search.models.reasoning',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'generation',
        slug: 'reasoning',
        titleKey: 'settings.generation.reasoning',
        keywordsKey: 'settings.search.generation.reasoning',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'generation',
        slug: 'max_tokens',
        titleKey: 'settings.generation.max_tokens',
        keywordsKey: 'settings.search.generation.max_tokens',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'generation',
        slug: 'max_steps',
        titleKey: 'settings.generation.max_steps',
        keywordsKey: 'settings.search.generation.max_steps',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'costs',
        slug: 'limit',
        titleKey: 'settings.usage.limit_title',
        keywordsKey: 'settings.search.costs.limit',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'costs',
        slug: 'warning',
        titleKey: 'settings.usage.warning_title',
        keywordsKey: 'settings.search.costs.warning',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'costs',
        slug: 'prices',
        titleKey: 'settings.usage.prices_card',
        keywordsKey: 'settings.search.costs.prices',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'costs',
        slug: 'profile',
        titleKey: 'settings.usage.counters_card',
        keywordsKey: 'settings.search.costs.profile',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'costs',
        slug: 'session',
        titleKey: 'settings.usage.current_card',
        keywordsKey: 'settings.search.costs.session',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'costs',
        slug: 'refresh',
        titleKey: 'settings.usage.refresh_title',
        keywordsKey: 'settings.search.costs.refresh',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'diagnostics',
        slug: 'connection',
        titleKey: 'settings.diagnostics.check',
        keywordsKey: 'settings.search.diagnostics.connection',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'diagnostics',
        slug: 'version',
        titleKey: 'settings.diagnostics.core_version',
        keywordsKey: 'settings.search.diagnostics.version',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'diagnostics',
        slug: 'check_all',
        titleKey: 'settings.diagnostics.check_all',
        keywordsKey: 'settings.search.diagnostics.check_all',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'diagnostics',
        slug: 'errors',
        titleKey: 'settings.diagnostics.errors.title',
        keywordsKey: 'settings.search.diagnostics.errors',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'diagnostics',
        slug: 'kinds',
        titleKey: 'settings.diagnostics.kinds.title',
        keywordsKey: 'settings.search.diagnostics.kinds',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'diagnostics',
        slug: 'copy',
        titleKey: 'settings.diagnostics.copy_card',
        keywordsKey: 'settings.search.diagnostics.copy',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'shortcuts',
        slug: 'table',
        titleKey: 'settings.shortcuts.scope_card',
        keywordsKey: 'settings.search.shortcuts.table',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'shortcuts',
        slug: 'hotkey',
        titleKey: 'settings.shortcuts.hotkey_card',
        keywordsKey: 'settings.search.shortcuts.hotkey',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'shortcuts',
        slug: 'chord',
        titleKey: 'settings.shortcuts.hotkey_current',
        keywordsKey: 'settings.search.shortcuts.chord',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'shortcuts',
        slug: 'record',
        titleKey: 'settings.shortcuts.hotkey_record_hint',
        keywordsKey: 'settings.search.shortcuts.record',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'about',
        slug: 'version',
        titleKey: 'settings.about.check_version',
        keywordsKey: 'settings.search.about.version',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'about',
        slug: 'build',
        titleKey: 'settings.shortcuts.build',
        keywordsKey: 'settings.search.about.build',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'about',
        slug: 'whats_new',
        titleKey: 'settings.about.whats_new',
        keywordsKey: 'settings.search.about.whats_new',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'about',
        slug: 'feedback',
        titleKey: 'settings.about.feedback',
        keywordsKey: 'settings.search.about.feedback',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'about',
        slug: 'core_connection',
        titleKey: 'settings.about.core_card',
        keywordsKey: 'settings.search.about.core_connection',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'about',
        slug: 'profile',
        titleKey: 'settings.shortcuts.profile_desc',
        keywordsKey: 'settings.search.about.profile',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'core',
        slug: 'version',
        titleKey: 'settings.core.version',
        keywordsKey: 'settings.search.core.version',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'core',
        slug: 'route',
        titleKey: 'settings.core.provider_route',
        keywordsKey: 'settings.search.core.route',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'core',
        slug: 'model',
        titleKey: 'settings.core.model',
        keywordsKey: 'settings.search.core.model',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'core',
        slug: 'level',
        titleKey: 'settings.core.level',
        keywordsKey: 'settings.search.core.level',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'core',
        slug: 'profile',
        titleKey: 'settings.core.profile',
        keywordsKey: 'settings.search.core.profile',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'core',
        slug: 'check',
        titleKey: 'settings.core.check',
        keywordsKey: 'settings.search.core.check',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'core',
        slug: 'usage',
        titleKey: 'settings.core.usage_card',
        keywordsKey: 'settings.search.core.usage',
      ),
      PrismSettingsSearchEntry(
        sectionId: 'core',
        slug: 'rpc',
        titleKey: 'settings.core.rpc_card',
        keywordsKey: 'settings.search.core.rpc',
      ),
    ];
