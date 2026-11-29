/// Profile settings shared with Prism Core (`prism.settings.get` /
/// `prism.settings.set`, `tui_gateway/methods_prism.py`).
///
/// The defaults mirror the core's `_PRISM_SETTINGS_DEFAULTS`: a client that has
/// never saved anything must show exactly what the core would apply.
library;

import 'model_catalog.dart';

class PrismClientSettings {
  const PrismClientSettings({
    this.language = 'ru',
    this.launchOpenCommandCenter = false,
    this.refreshCatalogOnLaunch = false,
    this.maxToolSteps,
    this.maxResponseTokens,
    this.notifyThresholdSeconds = 30,
    this.showToolMessages = true,
    this.showMessageTimestamps = true,
    this.showLiveResponse = true,
    this.compactMessages = false,
    this.autoScrollToLatest = true,
    this.messageFontSize = 13,
    this.usageLimitUsd,
    this.usageWarningEnabled = true,
  });

  final String language;

  /// Open the command center once after the first successful handshake.
  final bool launchOpenCommandCenter;

  /// Re-read the provider catalog during the handshake.
  final bool refreshCatalogOnLaunch;

  /// `null` means no limit; the core treats a missing field the same way.
  final int? maxToolSteps;
  final int? maxResponseTokens;

  /// Seconds before a still-running turn is called a long task.
  final int notifyThresholdSeconds;

  /// Transcript display preferences. The core stores them next to the other
  /// profile settings so a restart keeps the user's choice.
  ///
  /// [showToolMessages] hides tool/command cards without touching the answer
  /// (`Views.swift:4498–4523`); [showLiveResponse] withholds streamed deltas
  /// until the turn completes.
  final bool showToolMessages;
  final bool showMessageTimestamps;
  final bool showLiveResponse;
  final bool compactMessages;
  final bool autoScrollToLatest;

  /// Conversation text size in points, 12–18 (`Views.swift:4663–4672`).
  final int messageFontSize;

  /// «Расход»: one session limit in USD. `null` means no limit, so no warning.
  final double? usageLimitUsd;

  /// Whether the 80 % session-spend warning is armed. The limit field being
  /// empty disables the warning regardless of this switch.
  final bool usageWarningEnabled;

  static int? _optionalInt(Object? raw, int minimum, int maximum) {
    if (raw is! int || raw < minimum || raw > maximum) {
      return null;
    }
    return raw;
  }

  static double? _optionalUsd(Object? raw) {
    if (raw is! num || raw.isNaN || raw.isInfinite || raw < 0) {
      return null;
    }
    return raw.toDouble();
  }

  factory PrismClientSettings.fromJson(Object? raw) {
    final map = raw is Map ? raw : const <String, dynamic>{};
    final threshold = map['notify_threshold_seconds'];
    final fontSize = map['message_font_size'];
    return PrismClientSettings(
      language: 'ru',
      launchOpenCommandCenter: map['launch_open_command_center'] == true,
      refreshCatalogOnLaunch: map['refresh_catalog_on_launch'] == true,
      maxToolSteps: _optionalInt(map['max_tool_steps'], 1, 100),
      maxResponseTokens: _optionalInt(map['max_response_tokens'], 128, 32768),
      notifyThresholdSeconds:
          threshold is int && threshold >= 5 && threshold <= 3600
          ? threshold
          : 30,
      showToolMessages: map['show_tool_messages'] != false,
      showMessageTimestamps: map['show_message_timestamps'] != false,
      showLiveResponse: map['show_live_response'] != false,
      compactMessages: map['compact_messages'] == true,
      autoScrollToLatest: map['auto_scroll_to_latest'] != false,
      messageFontSize: fontSize is int && fontSize >= 12 && fontSize <= 18
          ? fontSize
          : 13,
      usageLimitUsd: _optionalUsd(map['usage_limit_usd']),
      usageWarningEnabled: map['usage_warning_enabled'] != false,
    );
  }

  PrismClientSettings copyWith({
    String? language,
    bool? launchOpenCommandCenter,
    bool? refreshCatalogOnLaunch,
    int? maxToolSteps,
    bool clearMaxToolSteps = false,
    int? maxResponseTokens,
    bool clearMaxResponseTokens = false,
    int? notifyThresholdSeconds,
    bool? showToolMessages,
    bool? showMessageTimestamps,
    bool? showLiveResponse,
    bool? compactMessages,
    bool? autoScrollToLatest,
    int? messageFontSize,
    double? usageLimitUsd,
    bool clearUsageLimit = false,
    bool? usageWarningEnabled,
  }) {
    return PrismClientSettings(
      language: language ?? this.language,
      launchOpenCommandCenter:
          launchOpenCommandCenter ?? this.launchOpenCommandCenter,
      refreshCatalogOnLaunch:
          refreshCatalogOnLaunch ?? this.refreshCatalogOnLaunch,
      maxToolSteps: clearMaxToolSteps
          ? null
          : (maxToolSteps ?? this.maxToolSteps),
      maxResponseTokens: clearMaxResponseTokens
          ? null
          : (maxResponseTokens ?? this.maxResponseTokens),
      notifyThresholdSeconds:
          notifyThresholdSeconds ?? this.notifyThresholdSeconds,
      showToolMessages: showToolMessages ?? this.showToolMessages,
      showMessageTimestamps:
          showMessageTimestamps ?? this.showMessageTimestamps,
      showLiveResponse: showLiveResponse ?? this.showLiveResponse,
      compactMessages: compactMessages ?? this.compactMessages,
      autoScrollToLatest: autoScrollToLatest ?? this.autoScrollToLatest,
      messageFontSize: messageFontSize ?? this.messageFontSize,
      usageLimitUsd: clearUsageLimit
          ? null
          : (usageLimitUsd ?? this.usageLimitUsd),
      usageWarningEnabled: usageWarningEnabled ?? this.usageWarningEnabled,
    );
  }

  /// The full payload for `prism.settings.set`; `null` limits travel as
  /// explicit nulls and therefore clear a stored limit.
  Map<String, dynamic> toSetParams() {
    return <String, dynamic>{
      'launch_open_command_center': launchOpenCommandCenter,
      'refresh_catalog_on_launch': refreshCatalogOnLaunch,
      'max_tool_steps': maxToolSteps,
      'max_response_tokens': maxResponseTokens,
      'notify_threshold_seconds': notifyThresholdSeconds,
      'show_tool_messages': showToolMessages,
      'show_message_timestamps': showMessageTimestamps,
      'show_live_response': showLiveResponse,
      'compact_messages': compactMessages,
      'auto_scroll_to_latest': autoScrollToLatest,
      'message_font_size': messageFontSize,
      'usage_limit_usd': usageLimitUsd,
      'usage_warning_enabled': usageWarningEnabled,
    };
  }
}

/// One provider's credential state as the core reports it. [keyHint] is a mask
/// such as `•••• 1234`; the key itself never reaches the client.
class PrismProviderKey {
  const PrismProviderKey({
    required this.id,
    required this.label,
    this.authenticated = false,
    this.keyHint = '',
    this.canSaveKey = false,
    this.canCheck = false,
  });

  final String id;
  final String label;
  final bool authenticated;
  final String keyHint;
  final bool canSaveKey;

  /// True only when Core can make a real credential probe for this provider;
  /// the «Проверить ключ» button is hidden otherwise rather than lying.
  final bool canCheck;

  factory PrismProviderKey.fromJson(Object? raw) {
    final map = raw is Map ? raw : const <String, dynamic>{};
    final id = map['id']?.toString().trim() ?? '';
    return PrismProviderKey(
      id: id,
      label: map['label']?.toString().trim().isNotEmpty == true
          ? map['label'].toString().trim()
          : id,
      authenticated: map['authenticated'] == true,
      keyHint: map['key_hint']?.toString().trim() ?? '',
      canSaveKey: map['can_save_key'] == true,
      canCheck: map['can_check'] == true,
    );
  }
}

/// One coherent route from `prism.route.get` / `prism.settings.get`.
///
/// Provider, model, catalog and credential state travel together: the header,
/// the composer and the settings window paint exactly this object, so they
/// cannot disagree about which pair the next turn will use.
class PrismRouteState {
  const PrismRouteState({
    this.provider = '',
    this.providerLabel = '',
    this.model = '',
    this.modelLabel = '',
    this.reasoningLevel = 'medium',
    this.reasoningReported = false,
    this.models = const <ModelOption>[],
    this.modelCount = 0,
    this.modelCountReported = false,
    this.authenticated = false,
    this.authenticatedReported = false,
    this.keyHint = '',
    this.canSaveKey = false,
    this.canCheck = false,
    this.source = '',
    this.selectedProvider = '',
    this.selectedModel = '',
  });

  final String provider;
  final String providerLabel;
  final String model;
  final String modelLabel;
  final String reasoningLevel;

  /// True once a Core answer actually contained a reasoning level.
  final bool reasoningReported;
  final List<ModelOption> models;
  final int modelCount;

  /// True once a Core answer actually reported a catalog or a count.
  final bool modelCountReported;

  /// The core's credential verdict for [provider]. Meaningful only when
  /// [authenticatedReported] is true; a default-constructed route must not
  /// claim "no key" before Core answered.
  final bool authenticated;

  /// True once a Core answer actually contained an `authenticated` field.
  /// Kept separately so the header can show «Ключ не проверен» instead of
  /// inventing «Ключа нет» from a default `false`.
  final bool authenticatedReported;

  final String keyHint;

  /// Whether this provider accepts a key through `prism.provider.save_key`.
  final bool canSaveKey;

  final bool canCheck;

  /// `selected`, `config`, `runtime`, `credential` or `default` — why Core
  /// picked this pair. An empty string means an older core did not say.
  final String source;

  /// The last explicit provider+model pair Core persisted, if any.
  final String selectedProvider;
  final String selectedModel;

  bool get isEmpty => provider.isEmpty && model.isEmpty;

  String get displayLabel {
    final modelText = modelLabel.trim().isNotEmpty ? modelLabel.trim() : model;
    final providerText = providerLabel.trim().isNotEmpty
        ? providerLabel.trim()
        : provider;
    if (providerText.isEmpty) {
      return modelText;
    }
    if (modelText.isEmpty) {
      return providerText;
    }
    return '$providerText · $modelText';
  }

  PrismRouteState copyWith({
    String? provider,
    String? providerLabel,
    String? model,
    String? modelLabel,
    String? reasoningLevel,
    bool? reasoningReported,
    List<ModelOption>? models,
    int? modelCount,
    bool? modelCountReported,
    bool? authenticated,
    bool? authenticatedReported,
    String? keyHint,
    bool? canSaveKey,
    bool? canCheck,
    String? source,
    String? selectedProvider,
    String? selectedModel,
  }) {
    return PrismRouteState(
      provider: provider ?? this.provider,
      providerLabel: providerLabel ?? this.providerLabel,
      model: model ?? this.model,
      modelLabel: modelLabel ?? this.modelLabel,
      reasoningLevel: reasoningLevel ?? this.reasoningLevel,
      reasoningReported:
          reasoningReported ??
          (reasoningLevel != null || this.reasoningReported),
      models: models ?? this.models,
      modelCount: modelCount ?? this.modelCount,
      modelCountReported: modelCountReported ?? this.modelCountReported,
      authenticated: authenticated ?? this.authenticated,
      authenticatedReported:
          authenticatedReported ?? this.authenticatedReported,
      keyHint: keyHint ?? this.keyHint,
      canSaveKey: canSaveKey ?? this.canSaveKey,
      canCheck: canCheck ?? this.canCheck,
      source: source ?? this.source,
      selectedProvider: selectedProvider ?? this.selectedProvider,
      selectedModel: selectedModel ?? this.selectedModel,
    );
  }

  factory PrismRouteState.fromJson(Object? raw) {
    final map = raw is Map ? raw : const <String, dynamic>{};
    final rawModels = map['models'];
    final rawProvider = map['provider'];
    final provider = rawProvider is String ? rawProvider.trim() : '';
    final models = ModelOption.parseList(rawModels, provider: provider);
    final rawCount = map['model_count'];
    final rawModel = map['model'];
    final model = rawModel is String ? rawModel.trim() : '';
    final rawModelLabel = map['model_label'];
    final rawLabel = rawModelLabel is String ? rawModelLabel.trim() : '';
    final rawProviderLabel = map['provider_label'];
    final providerLabel = rawProviderLabel is String
        ? rawProviderLabel.trim()
        : '';
    final reported =
        map['authenticated_reported'] == true ||
        map.containsKey('authenticated');
    return PrismRouteState(
      provider: provider,
      providerLabel: providerLabel,
      model: model,
      modelLabel: rawLabel.isNotEmpty ? rawLabel : model,
      reasoningLevel:
          map['reasoning_level']?.toString().trim().isNotEmpty == true
          ? map['reasoning_level'].toString().trim()
          : 'medium',
      reasoningReported:
          map['reasoning_level']?.toString().trim().isNotEmpty == true,
      models: models,
      modelCount: rawCount is int && rawCount >= 0 ? rawCount : models.length,
      modelCountReported: rawCount is int || rawModels is List,
      authenticated: map['authenticated'] == true,
      authenticatedReported: reported,
      keyHint: map['key_hint']?.toString().trim() ?? '',
      canSaveKey: map['can_save_key'] == true,
      canCheck: map['can_check'] == true,
      source: map['source']?.toString().trim() ?? '',
      selectedProvider:
          map['selected_provider']?.toString().trim() ??
          (map['selected'] is Map
              ? map['selected']['provider']?.toString().trim() ?? ''
              : ''),
      selectedModel:
          map['selected_model']?.toString().trim() ??
          (map['selected'] is Map
              ? map['selected']['model']?.toString().trim() ?? ''
              : ''),
    );
  }

  /// The one parser every Core answer goes through.
  ///
  /// A response may carry the route under `route` (`prism.settings.get`,
  /// `prism.model.catalog`, `prism.provider.save_key`) or flat
  /// (`prism.route.get`, `prism.model.select`). When an older answer has no
  /// credential fields but does carry `providers` rows, the matching row fills
  /// them — the snapshot is never rebuilt with a default `authenticated=false`.
  factory PrismRouteState.fromPayload(
    Object? raw, {
    PrismRouteState? fallback,
  }) {
    final map = raw is Map ? raw : const <String, dynamic>{};
    final nested = map['route'];
    if (nested is Map) {
      return PrismRouteState.fromJson(nested);
    }
    // An older `prism.settings.get` carried the pair under `current`; a flat
    // `prism.route.get` carries it at the top level.
    final current = map['current'];
    final source = map['provider'] is! String && current is Map ? current : map;
    var route = PrismRouteState.fromJson(source);
    if (!route.authenticatedReported && route.provider.isNotEmpty) {
      final rows = map['providers'];
      if (rows is List) {
        for (final row in rows) {
          if (row is! Map || row['id']?.toString() != route.provider) {
            continue;
          }
          route = route.copyWith(
            authenticated: row['authenticated'] == true,
            authenticatedReported: row.containsKey('authenticated'),
            keyHint: row['key_hint']?.toString().trim() ?? route.keyHint,
            canSaveKey: row['can_save_key'] == true,
          );
          break;
        }
      }
    }
    if (fallback == null) {
      return route;
    }
    // An old core answering without one of the fields must not wipe the value
    // this client already paints from the last complete answer.
    //
    // A route the core attaches to another answer (notably `prism.execute`)
    // must not evict a saved, authenticated key: the core may report its
    // default unauthenticated provider (e.g. `zai`) and overwrite `commandcode`
    // together with the key state. The route only changes provider / model /
    // credentials through `prism.settings.get`, `prism.route.get` or
    // `prism.model.select`, which answer with an authenticated route when a
    // key is really in play.
    final bool routeVouchesAuthenticated =
        route.authenticatedReported && route.authenticated;
    final bool keepSavedCredentials =
        fallback.authenticated && !routeVouchesAuthenticated;
    return route.copyWith(
      provider: keepSavedCredentials
          ? fallback.provider
          : (route.provider.isEmpty ? fallback.provider : route.provider),
      providerLabel: route.providerLabel.isEmpty
          ? fallback.providerLabel
          : route.providerLabel,
      model: keepSavedCredentials
          ? fallback.model
          : (route.model.isEmpty ? fallback.model : route.model),
      modelLabel: route.modelLabel.isEmpty
          ? fallback.modelLabel
          : route.modelLabel,
      reasoningLevel: route.reasoningReported
          ? route.reasoningLevel
          : fallback.reasoningLevel,
      reasoningReported: route.reasoningReported || fallback.reasoningReported,
      models: route.models.isEmpty ? fallback.models : route.models,
      modelCount: route.models.isEmpty ? fallback.modelCount : route.modelCount,
      modelCountReported:
          route.modelCountReported || fallback.modelCountReported,
      authenticated: keepSavedCredentials
          ? fallback.authenticated
          : (route.authenticatedReported
                ? route.authenticated
                : fallback.authenticated),
      authenticatedReported:
          route.authenticatedReported || fallback.authenticatedReported,
      keyHint: keepSavedCredentials
          ? fallback.keyHint
          : (route.authenticatedReported ? route.keyHint : fallback.keyHint),
      canSaveKey: route.canSaveKey || fallback.canSaveKey,
      canCheck: route.canCheck || fallback.canCheck,
      source: route.source.isEmpty ? fallback.source : route.source,
      selectedProvider: route.selectedProvider.isEmpty
          ? fallback.selectedProvider
          : route.selectedProvider,
      selectedModel: route.selectedModel.isEmpty
          ? fallback.selectedModel
          : route.selectedModel,
    );
  }

  /// Merge a `prism.model.catalog` answer into this route.
  ///
  /// Only the model list/count may change. The catalog says nothing about
  /// credentials, and a catalog for another provider must not repaint the
  /// active provider: that was the second source that made the key blink.
  PrismRouteState withModelsFrom(Object? raw) {
    final map = raw is Map ? raw : const <String, dynamic>{};
    final catalogProvider = map['provider']?.toString().trim() ?? '';
    if (catalogProvider.isNotEmpty &&
        provider.isNotEmpty &&
        catalogProvider != provider) {
      return this;
    }
    var options = models;
    final rows = map['providers'];
    if (rows is List) {
      for (final row in rows) {
        if (row is! Map) {
          continue;
        }
        final slug = row['slug']?.toString().trim() ?? '';
        if (slug.isNotEmpty &&
            slug != (catalogProvider.isNotEmpty ? catalogProvider : provider)) {
          continue;
        }
        options = ModelOption.parseList(
          row['models'],
          provider: slug.isNotEmpty ? slug : provider,
        );
        break;
      }
    }
    final rawCount = map['model_count'];
    final count = rawCount is int && rawCount >= 0 ? rawCount : options.length;
    final nextProvider = provider.isEmpty ? catalogProvider : provider;
    final rawModel = map['model']?.toString().trim() ?? '';
    return copyWith(
      provider: nextProvider,
      model: model.isEmpty && nextProvider == catalogProvider
          ? rawModel
          : model,
      modelLabel: model.isEmpty && nextProvider == catalogProvider
          ? rawModel
          : modelLabel,
      models: options,
      modelCount: count,
      modelCountReported: true,
    );
  }
}

/// The whole `prism.settings.get` answer.
///
/// Provider, model and reasoning are NOT copied into separate fields: they are
/// getters over [route], the same object the header paints. A second copy was
/// the place where one answer could say "key present" and another "no key".
class PrismSettingsSnapshot {
  const PrismSettingsSnapshot({
    this.settings = const PrismClientSettings(),
    this.providers = const <PrismProviderKey>[],
    this.route = const PrismRouteState(),
  });

  final PrismClientSettings settings;
  final List<PrismProviderKey> providers;

  /// The same object the header/composer read from `prism.route.get`.
  final PrismRouteState route;

  String get provider => route.provider;
  String get model => route.model;
  String get reasoningLevel => route.reasoningLevel;

  factory PrismSettingsSnapshot.fromJson(Map<String, dynamic> payload) {
    final route = PrismRouteState.fromPayload(payload);
    final rawProviders = payload['providers'];
    final providers = <PrismProviderKey>[];
    if (rawProviders is List) {
      for (final row in rawProviders) {
        final provider = PrismProviderKey.fromJson(row);
        if (provider.id.isNotEmpty) {
          providers.add(provider);
        }
      }
    }
    return PrismSettingsSnapshot(
      settings: PrismClientSettings.fromJson(payload['settings']),
      providers: List<PrismProviderKey>.unmodifiable(providers),
      route: route,
    );
  }

  PrismSettingsSnapshot copyWith({
    PrismClientSettings? settings,
    PrismRouteState? route,
    List<PrismProviderKey>? providers,
  }) {
    return PrismSettingsSnapshot(
      settings: settings ?? this.settings,
      providers: providers ?? this.providers,
      route: route ?? this.route,
    );
  }
}
