import 'package:flutter/foundation.dart';

import '../i18n/prism_i18n.dart';

import 'client_settings.dart';
import 'gateway_client.dart';
import 'mode_catalog.dart';
import 'model_catalog.dart';
import 'prism_diagnostics.dart';
import 'usage_pricing.dart';

export 'mode_catalog.dart' show PrismCoreMode, PrismModeAction;
export 'prism_diagnostics.dart'
    show
        PrismDiagnosticsCheckItem,
        PrismDiagnosticsCheckReport,
        PrismDiagnosticsError,
        PrismDiagnosticsKind,
        PrismDiagnosticsPeriod,
        prismDiagnosticsKindFor,
        prismDiagnosticsKinds;
export 'usage_pricing.dart'
    show
        PrismUsageEstimate,
        PrismUsagePrice,
        PrismUsageSnapshot,
        PrismUsageWarningLevel,
        estimatePrismUsageCost,
        formatPrismPriceInput,
        formatPrismUsd,
        prismUsageWarningLevel,
        roundPrismUsd4;

/// One provider group of the core model catalog (`prism.model.catalog`).
class PrismCatalogProvider {
  const PrismCatalogProvider({
    required this.id,
    required this.label,
    this.models = const <ModelOption>[],
  });

  final String id;
  final String label;
  final List<ModelOption> models;
}

/// The core's answer to `prism.provider.check`.
///
/// `status` is literal: `ok` means the provider answered its models endpoint
/// with the saved key; `no_key`, `unauthorized`, `empty`, `unreachable` and
/// `unsupported` are reported as-is, never upgraded to a green check.
class PrismKeyCheck {
  const PrismKeyCheck({
    required this.provider,
    required this.status,
    this.models = 0,
  });

  final String provider;
  final String status;
  final int models;

  bool get ok => status == 'ok';

  factory PrismKeyCheck.fromJson(
    String provider,
    Map<String, dynamic> payload,
  ) {
    final raw = payload['models'];
    return PrismKeyCheck(
      provider: provider,
      status: payload['status']?.toString().trim() ?? 'unsupported',
      models: raw is num ? raw.toInt() : 0,
    );
  }
}

/// The mail account exactly as `prism.mail.get_config` reports it.
///
/// The password is never part of this shape: the core only says whether one is
/// saved.  `configured` is the core's own verdict (host + username + password),
/// so the UI never upgrades a partial account to «настроено».
class PrismMailConfig {
  const PrismMailConfig({
    this.host = '',
    this.port = 993,
    this.username = '',
    this.smtpHost = '',
    this.smtpPort = 465,
    this.from = '',
    this.mailbox = 'INBOX',
    this.passwordSaved = false,
    this.configured = false,
  });

  final String host;
  final int port;
  final String username;
  final String smtpHost;
  final int smtpPort;
  final String from;
  final String mailbox;
  final bool passwordSaved;
  final bool configured;

  factory PrismMailConfig.fromJson(Map<String, dynamic>? json) {
    final data = json ?? const <String, dynamic>{};
    String text(String key) => data[key]?.toString().trim() ?? '';
    int number(String key, int fallback) {
      final value = data[key];
      if (value is num) {
        return value.toInt();
      }
      return int.tryParse(value?.toString() ?? '') ?? fallback;
    }

    final mailbox = text('mailbox');
    return PrismMailConfig(
      host: text('host'),
      port: number('port', 993),
      username: text('username'),
      smtpHost: text('smtp_host'),
      smtpPort: number('smtp_port', 465),
      from: text('from'),
      mailbox: mailbox.isEmpty ? 'INBOX' : mailbox,
      passwordSaved: data['password_saved'] == true,
      configured: data['configured'] == true,
    );
  }

  Map<String, dynamic> toSetParams({String? password}) {
    return <String, dynamic>{
      'host': host.trim(),
      'port': port,
      'username': username.trim(),
      'smtp_host': smtpHost.trim(),
      'smtp_port': smtpPort,
      'from': from.trim(),
      'mailbox': mailbox.trim(),
      if (password != null && password.isNotEmpty) 'password': password,
    };
  }
}

/// One model with measured profile usage, from `prism.usage.get.models`.
class PrismUsageModel {
  const PrismUsageModel({
    required this.provider,
    required this.model,
    this.requests = 0,
    this.inputTokens = 0,
    this.outputTokens = 0,
  });

  final String provider;
  final String model;
  final int requests;
  final int inputTokens;
  final int outputTokens;

  factory PrismUsageModel.fromJson(Object? raw) {
    final map = raw is Map ? raw : const <String, dynamic>{};
    int number(String key) {
      final value = map[key];
      return value is num
          ? value.toInt()
          : int.tryParse(value?.toString() ?? '') ?? 0;
    }

    return PrismUsageModel(
      provider: map['provider']?.toString().trim() ?? '',
      model: map['model']?.toString().trim() ?? '',
      requests: number('requests'),
      inputTokens: number('input_tokens'),
      outputTokens: number('output_tokens'),
    );
  }
}

/// Counters from `prism.usage.get`.
///
/// `available` is the core's statement that the numbers were measured.  When it
/// is false the section shows «нет данных», never a chart of zeroes.
class PrismUsageReport {
  const PrismUsageReport({
    this.available = false,
    this.source = 'profile_store',
    this.sessions = 0,
    this.requests = 0,
    this.inputTokens = 0,
    this.outputTokens = 0,
    this.totalTokens = 0,
    this.costUsd = 0,
    this.costStatus = 'unknown',
    this.reason = '',
    this.models = const <PrismUsageModel>[],
  });

  final bool available;
  final String source;
  final int sessions;
  final int requests;
  final int inputTokens;
  final int outputTokens;
  final int totalTokens;
  final double costUsd;
  final String costStatus;
  final String reason;
  final List<PrismUsageModel> models;

  factory PrismUsageReport.fromJson(Map<String, dynamic>? json) {
    final data = json ?? const <String, dynamic>{};
    int number(String key) {
      final value = data[key];
      if (value is num) {
        return value.toInt();
      }
      return int.tryParse(value?.toString() ?? '') ?? 0;
    }

    double money(String key) {
      final value = data[key];
      if (value is num) {
        return value.toDouble();
      }
      return double.tryParse(value?.toString() ?? '') ?? 0;
    }

    final rawModels = data['models'];
    final models = <PrismUsageModel>[];
    if (rawModels is List) {
      for (final row in rawModels) {
        final model = PrismUsageModel.fromJson(row);
        if (model.model.isNotEmpty) {
          models.add(model);
        }
      }
    }

    return PrismUsageReport(
      available: data['available'] == true,
      source: data['source']?.toString().trim().isNotEmpty == true
          ? data['source'].toString().trim()
          : 'profile_store',
      sessions: number('sessions'),
      requests: number('requests'),
      inputTokens: number('input_tokens'),
      outputTokens: number('output_tokens'),
      totalTokens: number('total_tokens'),
      costUsd: money('estimated_cost_usd'),
      costStatus: data['cost_status']?.toString().trim().isNotEmpty == true
          ? data['cost_status'].toString().trim()
          : 'unknown',
      reason: data['reason']?.toString().trim() ?? '',
      models: models,
    );
  }
}

/// Owns the settings window's view of the core: profile settings, provider
/// credential state, and the model catalog. Every value is read from the core;
/// nothing is kept as a local guess, and only a last-four mask is ever handled
/// for a saved key.
class PrismSettingsController extends ChangeNotifier {
  PrismSettingsController({required this.gateway, this.onModelApplied});

  final GatewayConnection gateway;

  /// Called after `prism.model.select` + `config.set reasoning` succeed so the
  /// chat header/composer repaint from the new route.
  final VoidCallback? onModelApplied;

  PrismSettingsSnapshot _snapshot = const PrismSettingsSnapshot();
  List<PrismCatalogProvider> _catalog = const <PrismCatalogProvider>[];
  bool _loading = true;
  String? _loadError;
  String? _catalogError;
  bool _saving = false;
  bool _disposed = false;

  // «Проверить ключ» — `prism.provider.check`, one result per provider.
  final Map<String, PrismKeyCheck> _keyChecks = <String, PrismKeyCheck>{};
  final Set<String> _checkingKeys = <String>{};

  // «Почта» — `prism.mail.get_config` / `set_config` / `test`.
  PrismMailConfig? _mail;
  bool _mailLoading = false;
  bool _mailSupported = true;
  bool _mailSaving = false;
  bool _mailTesting = false;
  String? _mailError;
  Map<String, dynamic>? _mailTestResult;

  // «Режимы Core» — `prism.capabilities.list`.
  List<PrismCoreMode> _modes = const <PrismCoreMode>[];
  List<PrismModeAction> _modeActions = const <PrismModeAction>[];
  bool _modesLoading = false;
  bool _modesSupported = true;
  String? _modesError;
  String? _modeActionsError;

  // «Расход» — `prism.usage.get`, `prism.usage.prices.*`, `prism.usage.snapshot`.
  PrismUsageReport? _usage;
  bool _usageLoading = false;
  String? _usageError;
  List<PrismUsagePrice> _usagePrices = const <PrismUsagePrice>[];
  bool _usagePricesLoading = false;
  String? _usagePricesError;
  int _usagePricesSaveSeq = 0;
  Future<void> _usagePricesWrite = Future<void>.value();
  String? _usageLimitError;
  PrismUsageSnapshot? _usageSnapshot;
  bool _usageSnapshotLoading = false;
  String? _usageSnapshotError;
  bool _usageSessionMissing = false;

  // «Диагностика» / «Prism Core» — `prism.about.get`, `prism.rpc.list`.
  Map<String, dynamic>? _coreInfo;

  /// The route exactly as this visit to «Prism Core» read it from
  /// `prism.settings.get`. Never seeded from the header's cached route: a
  /// provider saved in another window must not be painted from an old answer.
  PrismRouteState? _coreRoute;
  String? _coreRouteError;
  List<String> _rpcMethods = const <String>[];
  bool _coreLoading = false;
  String? _coreError;
  String? _rpcError;
  bool _checkingConnection = false;
  bool? _connectionCheckOk;
  String? _connectionCheckMessage;
  int? _connectionCheckMs;

  // «Диагностика»: the error journal and the full local check.
  PrismDiagnosticsPeriod _diagnosticsPeriod = PrismDiagnosticsPeriod.all;
  List<PrismDiagnosticsError> _diagnosticsErrors =
      const <PrismDiagnosticsError>[];
  bool _diagnosticsErrorsLoading = false;
  bool _diagnosticsErrorsSupported = true;
  String? _diagnosticsErrorsError;
  int _diagnosticsErrorsToken = 0;
  PrismDiagnosticsCheckReport? _diagnosticsCheck;
  bool _diagnosticsCheckRunning = false;
  String? _diagnosticsCheckError;

  PrismSettingsSnapshot get snapshot => _snapshot;
  List<PrismCatalogProvider> get catalog => _catalog;
  bool get loading => _loading;
  String? get loadError => _loadError;
  String? get catalogError => _catalogError;
  bool get saving => _saving;

  /// The coherent route the settings window paints and edits.
  PrismRouteState get route => _snapshot.route;

  PrismKeyCheck? keyCheck(String providerId) => _keyChecks[providerId];

  bool isCheckingKey(String providerId) => _checkingKeys.contains(providerId);

  /// A saved key invalidates an earlier probe for that provider: keep the
  /// result only while it describes the key that was actually tested.
  void clearKeyCheck(String providerId) {
    _keyChecks.remove(providerId);
  }

  bool canCheckKey(String providerId) =>
      _providerRow(providerId)?.canCheck == true;

  PrismMailConfig? get mail => _mail;
  bool get mailLoading => _mailLoading;
  bool get mailSupported => _mailSupported;
  bool get mailSaving => _mailSaving;
  bool get mailTesting => _mailTesting;
  String? get mailError => _mailError;
  Map<String, dynamic>? get mailTestResult => _mailTestResult;
  bool get mailConfigured => _mail?.configured == true;

  PrismDiagnosticsPeriod get diagnosticsPeriod => _diagnosticsPeriod;
  List<PrismDiagnosticsError> get diagnosticsErrors => _diagnosticsErrors;
  bool get diagnosticsErrorsLoading => _diagnosticsErrorsLoading;
  bool get diagnosticsErrorsSupported => _diagnosticsErrorsSupported;
  String? get diagnosticsErrorsError => _diagnosticsErrorsError;
  PrismDiagnosticsCheckReport? get diagnosticsCheck => _diagnosticsCheck;
  bool get diagnosticsCheckRunning => _diagnosticsCheckRunning;
  String? get diagnosticsCheckError => _diagnosticsCheckError;

  List<PrismCoreMode> get modes => _modes;
  List<PrismModeAction> get modeActions => _modeActions;
  bool get modesLoading => _modesLoading;
  bool get modesSupported => _modesSupported;
  String? get modesError => _modesError;
  String? get modeActionsError => _modeActionsError;

  PrismUsageReport? get usage => _usage;
  bool get usageLoading => _usageLoading;
  String? get usageError => _usageError;
  List<PrismUsagePrice> get usagePrices => _usagePrices;
  bool get usagePricesLoading => _usagePricesLoading;
  String? get usagePricesError => _usagePricesError;
  String? get usageLimitError => _usageLimitError;
  PrismUsageSnapshot? get usageSnapshot => _usageSnapshot;
  bool get usageSnapshotLoading => _usageSnapshotLoading;
  String? get usageSnapshotError => _usageSnapshotError;

  /// True when the active chat has no durable/core session yet, so there are
  /// no session counters to read (a draft must not be invented as a zeros row).
  bool get usageSessionMissing => _usageSessionMissing;

  /// The person's price for exactly this provider and model, if any.
  PrismUsagePrice? usagePriceFor(String provider, String model) {
    for (final price in _usagePrices) {
      if (price.matches(provider, model)) {
        return price;
      }
    }
    return null;
  }

  Map<String, dynamic>? get coreInfo => _coreInfo;
  PrismRouteState? get coreRoute => _coreRoute;
  String? get coreRouteError => _coreRouteError;
  List<String> get rpcMethods => _rpcMethods;
  bool get coreLoading => _coreLoading;
  String? get coreError => _coreError;
  String? get rpcError => _rpcError;
  bool get checkingConnection => _checkingConnection;
  bool? get connectionCheckOk => _connectionCheckOk;
  String? get connectionCheckMessage => _connectionCheckMessage;

  /// Round-trip time of the last successful `gateway.capabilities` check.
  /// `null` until a check succeeds; `0` means it answered under a millisecond.
  int? get connectionCheckMs => _connectionCheckMs;

  List<ModelOption> modelsFor(String providerId) {
    for (final provider in _catalog) {
      if (provider.id == providerId) {
        return provider.models;
      }
    }
    return const <ModelOption>[];
  }

  String providerLabel(String id) {
    for (final provider in _snapshot.providers) {
      if (provider.id == id) {
        return provider.label;
      }
    }
    for (final provider in _catalog) {
      if (provider.id == id) {
        return provider.label;
      }
    }
    return id;
  }

  Future<void> load() async {
    _loading = true;
    _loadError = null;
    _notify();
    try {
      final payload = await gateway.call('prism.settings.get');
      _snapshot = PrismSettingsSnapshot.fromJson(payload);
      _loadError = null;
    } on GatewayRpcException catch (error) {
      _loadError = error.isMethodNotFound
          ? tr('settings.error.unsupported')
          : error.message;
      _loading = false;
      _notify();
      return;
    } on GatewayException catch (error) {
      _loadError = error.message;
      _loading = false;
      _notify();
      return;
    }
    await _loadCatalog(refresh: false).whenComplete(() {
      _loading = false;
      _notify();
    });
  }

  Future<void> refreshCatalog() async {
    await _loadCatalog(refresh: true);
    _notify();
  }

  Future<void> _loadCatalog({required bool refresh, String? provider}) async {
    _catalogError = null;
    try {
      final payload = await gateway.call(
        'prism.model.catalog',
        <String, dynamic>{
          'refresh': refresh,
          if (provider != null && provider.trim().isNotEmpty)
            'provider': provider.trim(),
        },
      );
      _catalog = _parsePickerCatalog(payload);
      if (_catalog.isEmpty) {
        _catalog = await _fallbackCatalog();
      }
    } on GatewayRpcException catch (error) {
      _catalog = await _fallbackCatalog();
      if (_catalog.isEmpty) {
        _catalogError = error.isMethodNotFound
            ? tr('settings.error.catalog_unsupported')
            : error.message;
      }
    } on GatewayException catch (error) {
      _catalog = await _fallbackCatalog();
      if (_catalog.isEmpty) {
        _catalogError = error.message;
      }
    }
  }

  List<PrismCatalogProvider> _parsePickerCatalog(Map<String, dynamic> payload) {
    final rawProviders = payload['providers'];
    if (rawProviders is! List) {
      return const <PrismCatalogProvider>[];
    }
    final active = payload['provider']?.toString().trim() ?? '';
    final providers = <PrismCatalogProvider>[];
    for (final row in rawProviders) {
      if (row is! Map) {
        continue;
      }
      final slug = row['slug']?.toString().trim() ?? '';
      if (slug.isEmpty) {
        continue;
      }
      final models = ModelOption.parseList(row['models'], provider: slug);
      providers.add(
        PrismCatalogProvider(
          id: slug,
          label: row['name']?.toString().trim().isNotEmpty == true
              ? row['name'].toString().trim()
              : slug,
          models: models,
        ),
      );
    }
    // Put the active route first; the settings draft starts there.
    providers.sort((a, b) {
      if (a.id == active) {
        return -1;
      }
      if (b.id == active) {
        return 1;
      }
      return 0;
    });
    return List<PrismCatalogProvider>.unmodifiable(providers);
  }

  /// Older cores only expose the flat list of the active provider through
  /// `config.get provider`; that is still real data, not a fabricated catalog.
  Future<List<PrismCatalogProvider>> _fallbackCatalog() async {
    try {
      final payload = await gateway.call('config.get', <String, dynamic>{
        'key': 'provider',
      });
      final provider = payload['provider']?.toString().trim() ?? '';
      if (provider.isEmpty) {
        return const <PrismCatalogProvider>[];
      }
      final models = ModelOption.parseList(
        payload['models'],
        provider: provider,
      );
      if (models.isEmpty) {
        return const <PrismCatalogProvider>[];
      }
      final name = _providerRow(provider)?.label;
      return <PrismCatalogProvider>[
        PrismCatalogProvider(
          id: provider,
          label: name ?? provider,
          models: models,
        ),
      ];
    } on GatewayException {
      return const <PrismCatalogProvider>[];
    }
  }

  /// Read the mail account. The password itself never travels to this client.
  Future<void> loadMail() async {
    _mailLoading = true;
    _mailError = null;
    _notify();
    try {
      final payload = await gateway.call('prism.mail.get_config');
      _mail = PrismMailConfig.fromJson(payload);
      _mailSupported = true;
    } on GatewayRpcException catch (error) {
      _mail = null;
      _mailSupported = !error.isMethodNotFound;
      _mailError = error.isMethodNotFound
          ? tr('settings.error.mail_read_unsupported')
          : error.message;
    } on GatewayException catch (error) {
      _mail = null;
      _mailError = error.message;
    } finally {
      _mailLoading = false;
      _notify();
    }
  }

  /// Save the mail account through the core. An unsupported core flips the
  /// section to read-only instead of pretending the write landed.
  Future<String?> saveMail(PrismMailConfig config, {String? password}) async {
    _mailSaving = true;
    _mailError = null;
    _notify();
    try {
      final payload = await gateway.call(
        'prism.mail.set_config',
        config.toSetParams(password: password),
      );
      _mail = PrismMailConfig.fromJson(payload);
      _mailSupported = true;
      // The probe described the draft that was just replaced; keeping its green
      // line next to new credentials would claim a login that was never tested.
      _mailTestResult = null;
      return null;
    } on GatewayRpcException catch (error) {
      if (error.isMethodNotFound) {
        _mailSupported = false;
        return tr('settings.error.mail_write_unsupported');
      }
      _mailError = error.message;
      return error.message;
    } on GatewayException catch (error) {
      _mailError = error.message;
      return error.message;
    } finally {
      _mailSaving = false;
      _notify();
    }
  }

  /// Probe IMAP through `prism.mail.test`; failures are a normal result.
  Future<void> testMail(PrismMailConfig config, {String? password}) async {
    _mailTesting = true;
    _mailTestResult = null;
    _notify();
    try {
      _mailTestResult = await gateway.call(
        'prism.mail.test',
        config.toSetParams(password: password),
      );
    } on GatewayRpcException catch (error) {
      _mailTestResult = <String, dynamic>{
        'ok': false,
        'code': error.isMethodNotFound ? 'unsupported' : 'rpc_error',
        'detail': error.message,
      };
    } on GatewayException catch (error) {
      _mailTestResult = <String, dynamic>{
        'ok': false,
        'code': 'rpc_error',
        'detail': error.message,
      };
    } finally {
      _mailTesting = false;
      _notify();
    }
  }

  /// List the modes the core actually exposes.
  ///
  /// [modeId] picks whose action catalog the page shows; the settings window
  /// passes the open chat's mode so «Действия режима» always describes the mode
  /// the person is in, not a hard-coded universal one.
  Future<void> loadModes({String modeId = 'universal'}) async {
    _modesLoading = true;
    _modesError = null;
    _notify();
    try {
      final payload = await gateway.call('prism.capabilities.list');
      _modes = PrismCoreMode.listFromPayload(payload['modes']);
      _modesSupported = true;
      if (_modes.isEmpty) {
        _modesError = tr('settings.error.no_modes');
      }
      _modeActions = const <PrismModeAction>[];
      _modeActionsError = null;
      await _loadModeActions(modeId);
    } on GatewayRpcException catch (error) {
      _modesSupported = !error.isMethodNotFound;
      _modesError = error.isMethodNotFound
          ? tr('settings.error.modes_unsupported')
          : error.message;
    } on GatewayException catch (error) {
      _modesError = error.message;
    } finally {
      _modesLoading = false;
      _notify();
    }
  }

  /// Re-reads `prism.actions.catalog` for one mode after the person selects it
  /// in «Режимы Core». The card must not keep the previous mode's actions,
  /// because an action id belongs to exactly one mode.
  Future<void> loadModeActionsFor(String modeId) async {
    _modeActions = const <PrismModeAction>[];
    _modeActionsError = null;
    _notify();
    await _loadModeActions(modeId);
    _notify();
  }

  Future<void> _loadModeActions(String modeId) async {
    final target = modeId.trim().isEmpty ? 'universal' : modeId.trim();
    try {
      final catalog = await gateway.call(
        'prism.actions.catalog',
        <String, dynamic>{'mode': target},
      );
      _modeActions = PrismModeAction.listFromPayload(catalog['actions']);
    } on GatewayRpcException catch (error) {
      _modeActionsError = error.isMethodNotFound
          ? tr('settings.error.actions_unsupported')
          : error.message;
    } on GatewayException catch (error) {
      _modeActionsError = error.message;
    }
  }

  /// Read the three independent sources behind «Расход»: profile counters,
  /// the user's price list, and the active session's counters.
  ///
  /// Session ids come from the chat the settings window was opened on. A draft
  /// chat has no durable session yet, so the session card says so instead of
  /// asking the core for a session that does not exist.
  Future<void> loadUsage({String? runtimeSessionId, String? sessionId}) async {
    final hasSession =
        runtimeSessionId != null &&
        runtimeSessionId.trim().isNotEmpty &&
        sessionId != null &&
        sessionId.trim().isNotEmpty;
    _usageLoading = true;
    _usageError = null;
    _usagePricesLoading = true;
    _usagePricesError = null;
    _usageSnapshotLoading = hasSession;
    _usageSnapshotError = null;
    _usageSessionMissing = !hasSession;
    if (!hasSession) {
      _usageSnapshot = null;
    }
    _notify();

    await Future.wait(<Future<void>>[
      _loadProfileUsage(),
      _loadUsagePrices(),
      if (hasSession)
        _loadSessionUsage(
          runtimeSessionId: runtimeSessionId.trim(),
          sessionId: sessionId.trim(),
        ),
    ]);

    _usageLoading = false;
    _usagePricesLoading = false;
    _usageSnapshotLoading = false;
    _notify();
  }

  Future<void> _loadProfileUsage() async {
    try {
      final payload = await gateway.call('prism.usage.get');
      _usage = PrismUsageReport.fromJson(payload);
    } on GatewayRpcException catch (error) {
      _usage = null;
      _usageError = error.isMethodNotFound
          ? tr('settings.error.usage_unsupported')
          : error.message;
    } on GatewayException catch (error) {
      _usage = null;
      _usageError = error.message;
    }
  }

  Future<void> _loadUsagePrices() async {
    try {
      final payload = await gateway.call('prism.usage.prices.get');
      _usagePrices = _parseUsagePrices(payload['prices']);
    } on GatewayRpcException catch (error) {
      _usagePricesError = error.isMethodNotFound
          ? tr('settings.error.usage_prices_unsupported')
          : error.message;
    } on GatewayException catch (error) {
      _usagePricesError = error.message;
    }
  }

  Future<void> _loadSessionUsage({
    required String runtimeSessionId,
    required String sessionId,
  }) async {
    try {
      final payload = await gateway.call(
        'prism.usage.snapshot',
        <String, dynamic>{
          'runtime_session_id': runtimeSessionId,
          'session_id': sessionId,
        },
      );
      _usageSnapshot = PrismUsageSnapshot.fromJson(payload);
      _usageSnapshotError = null;
    } on GatewayRpcException catch (error) {
      _usageSnapshot = null;
      _usageSnapshotError = error.isMethodNotFound
          ? tr('settings.error.usage_snapshot_unsupported')
          : error.message;
    } on GatewayException catch (error) {
      _usageSnapshot = null;
      _usageSnapshotError = error.message;
    }
  }

  /// Re-read only the session card, keeping the profile and price state.
  Future<void> refreshSessionUsage({
    required String runtimeSessionId,
    required String sessionId,
  }) async {
    _usageSnapshotLoading = true;
    _usageSnapshotError = null;
    _usageSessionMissing = false;
    _notify();
    await _loadSessionUsage(
      runtimeSessionId: runtimeSessionId,
      sessionId: sessionId,
    );
    _usageSnapshotLoading = false;
    _notify();
  }

  static List<PrismUsagePrice> _parseUsagePrices(Object? raw) {
    if (raw is! List) {
      return const <PrismUsagePrice>[];
    }
    return <PrismUsagePrice>[
      for (final row in raw)
        if (PrismUsagePrice.fromJson(row) case final price
            when price.provider.isNotEmpty && price.model.isNotEmpty)
          price,
    ];
  }

  /// Replace the profile price list; the whole list travels in one call.
  ///
  /// The edit is painted immediately and rolled back when Core rejects it, so
  /// a field never keeps a price the core did not store. Writes are serialized:
  /// typing `2.5` fires `2`, `2.` and `2.5`, and without ordering the first
  /// request could reach Core last and leave the stored price at `2` even
  /// though the screen shows `2.5`.
  Future<bool> saveUsagePrices(List<PrismUsagePrice> prices) async {
    final previous = _usagePrices;
    final sequence = ++_usagePricesSaveSeq;
    _usagePrices = List<PrismUsagePrice>.unmodifiable(prices);
    _usagePricesError = null;
    _notify();
    final params = <String, dynamic>{
      'prices': <Map<String, dynamic>>[
        for (final price in prices) price.toJson(),
      ],
    };
    final request = _usagePricesWrite.then(
      (_) => gateway.call('prism.usage.prices.set', params),
    );
    _usagePricesWrite = request.then<void>((_) {}, onError: (Object _) {});
    try {
      final payload = await request;
      if (sequence != _usagePricesSaveSeq) {
        return true;
      }
      final stored = _parseUsagePrices(payload['prices']);
      _usagePrices = List<PrismUsagePrice>.unmodifiable(stored);
      _notify();
      return true;
    } on GatewayRpcException catch (error) {
      if (sequence != _usagePricesSaveSeq) {
        return false;
      }
      _usagePrices = previous;
      _usagePricesError = error.isMethodNotFound
          ? tr('settings.error.usage_prices_unsupported')
          : error.message;
      _notify();
      return false;
    } on GatewayException catch (error) {
      if (sequence != _usagePricesSaveSeq) {
        return false;
      }
      _usagePrices = previous;
      _usagePricesError = error.message;
      _notify();
      return false;
    }
  }

  /// Store the session limit (or clear it with `null`).
  Future<bool> applyUsageLimit(double? limitUsd) async {
    _usageLimitError = null;
    _notify();
    try {
      final payload = await gateway.call(
        'prism.settings.set',
        <String, dynamic>{'usage_limit_usd': limitUsd},
      );
      _applySettingsPayload(payload);
      _notify();
      return true;
    } on GatewayRpcException catch (error) {
      _usageLimitError = error.message;
      _notify();
      return false;
    } on GatewayException catch (error) {
      _usageLimitError = error.message;
      _notify();
      return false;
    }
  }

  /// Arm or disarm the 80 % warning without touching the limit value.
  Future<bool> setUsageWarningEnabled(bool enabled) async {
    _usageLimitError = null;
    _notify();
    try {
      final payload = await gateway.call(
        'prism.settings.set',
        <String, dynamic>{'usage_warning_enabled': enabled},
      );
      _applySettingsPayload(payload);
      _notify();
      return true;
    } on GatewayRpcException catch (error) {
      _usageLimitError = error.message;
      _notify();
      return false;
    } on GatewayException catch (error) {
      _usageLimitError = error.message;
      _notify();
      return false;
    }
  }

  void _applySettingsPayload(Map<String, dynamic> payload) {
    final raw = payload['settings'];
    if (raw is Map) {
      _snapshot = _snapshot.copyWith(
        settings: PrismClientSettings.fromJson(
          raw.map((key, value) => MapEntry('$key', value)),
        ),
      );
    }
  }

  /// Read build identity, the live route and the registered `prism.*` methods.
  ///
  /// The provider/model pair comes from `prism.settings.get`, never from
  /// `prism.about.get` or a local cache: `about.get` names the configured
  /// provider even when its key is gone, which is how a stale zai route used
  /// to reach the screen. `route.authenticated` is the core's own verdict, so
  /// a keyless default is shown as «ключ не задан», not as a real route.
  Future<void> loadCoreInfo() async {
    _coreLoading = true;
    _coreError = null;
    _rpcError = null;
    _coreRoute = null;
    _coreRouteError = null;
    _notify();
    try {
      try {
        _coreInfo = await gateway.call('prism.about.get');
      } on GatewayRpcException catch (error) {
        _coreInfo = null;
        _coreError = error.isMethodNotFound
            ? tr('settings.error.about_unsupported')
            : error.message;
      } on GatewayException catch (error) {
        _coreInfo = null;
        _coreError = error.message;
      }
      try {
        final payload = await gateway.call(
          'prism.settings.get',
          <String, dynamic>{'include_providers': false},
        );
        final snapshot = PrismSettingsSnapshot.fromJson(payload);
        _coreRoute = snapshot.route;
        // Keep the header and this card on the same core answer.
        _snapshot = _snapshot.copyWith(route: snapshot.route);
      } on GatewayRpcException catch (error) {
        _coreRoute = null;
        _coreRouteError = error.isMethodNotFound
            ? tr('settings.core.route_unsupported')
            : error.message;
      } on GatewayException catch (error) {
        _coreRoute = null;
        _coreRouteError = error.message;
      }
      try {
        final payload = await gateway.call('prism.rpc.list');
        final raw = payload['methods'];
        _rpcMethods = List<String>.unmodifiable(<String>[
          if (raw is List)
            for (final name in raw)
              if (name.toString().trim().isNotEmpty) name.toString().trim(),
        ]);
        if (_rpcMethods.isEmpty) {
          _rpcError = tr('settings.error.no_rpc');
        }
      } on GatewayRpcException catch (error) {
        _rpcMethods = const <String>[];
        _rpcError = error.isMethodNotFound
            ? tr('settings.error.rpc_unsupported')
            : error.message;
      } on GatewayException catch (error) {
        _rpcMethods = const <String>[];
        _rpcError = error.message;
      }
    } finally {
      // A non-RPC failure must still release the section's loading state;
      // otherwise «Prism Core» would show its skeleton forever.
      _coreLoading = false;
      _notify();
    }
  }

  /// A real round-trip to the core: `gateway.capabilities` is answered by the
  /// dispatcher, not by this client. The elapsed time is kept so the card can
  /// show what the check actually measured.
  Future<void> checkConnection() async {
    _checkingConnection = true;
    _connectionCheckOk = null;
    _connectionCheckMessage = null;
    _connectionCheckMs = null;
    _notify();
    final watch = Stopwatch()..start();
    try {
      await gateway.call('gateway.capabilities');
      watch.stop();
      _connectionCheckOk = true;
      _connectionCheckMs = watch.elapsedMilliseconds;
      _connectionCheckMessage = tr('settings.error.check_ok');
    } on GatewayRpcException catch (error) {
      watch.stop();
      _connectionCheckOk = false;
      _connectionCheckMessage = error.message;
    } on GatewayException catch (error) {
      watch.stop();
      _connectionCheckOk = false;
      _connectionCheckMessage = error.message;
    } finally {
      _checkingConnection = false;
      _notify();
    }
  }

  /// Read only the active session's counters for «Счётчик использования».
  ///
  /// A draft without a stored session has nothing to measure, so the section
  /// says that instead of painting zeroes. No profile or price reads happen
  /// here: this card owns one session, not the whole profile.
  Future<void> loadSessionUsage({
    String? runtimeSessionId,
    String? sessionId,
  }) async {
    final hasSession =
        runtimeSessionId != null &&
        runtimeSessionId.trim().isNotEmpty &&
        sessionId != null &&
        sessionId.trim().isNotEmpty;
    _usageSessionMissing = !hasSession;
    _usageSnapshotLoading = hasSession;
    _usageSnapshotError = null;
    if (!hasSession) {
      _usageSnapshot = null;
      _notify();
      return;
    }
    _notify();
    await _loadSessionUsage(
      runtimeSessionId: runtimeSessionId.trim(),
      sessionId: sessionId.trim(),
    );
    _usageSnapshotLoading = false;
    _notify();
  }

  /// Read the profile error journal for [period].
  ///
  /// A core without the method says so once (-32601) and the section shows
  /// that, never an empty "no errors" that would be a lie. A late answer from
  /// a superseded filter is dropped instead of overwriting the new one.
  Future<void> loadDiagnosticsErrors({PrismDiagnosticsPeriod? period}) async {
    final next = period ?? _diagnosticsPeriod;
    _diagnosticsPeriod = next;
    final token = ++_diagnosticsErrorsToken;
    _diagnosticsErrorsLoading = true;
    _diagnosticsErrorsError = null;
    _notify();
    try {
      final payload = await gateway.call(
        'prism.diagnostics.errors',
        <String, dynamic>{'period': next.wireValue},
      );
      if (token != _diagnosticsErrorsToken) {
        return;
      }
      _diagnosticsErrors = PrismDiagnosticsError.listFromPayload(payload);
      _diagnosticsErrorsSupported = true;
    } on GatewayRpcException catch (error) {
      if (token != _diagnosticsErrorsToken) {
        return;
      }
      _diagnosticsErrors = const <PrismDiagnosticsError>[];
      _diagnosticsErrorsSupported = !error.isMethodNotFound;
      _diagnosticsErrorsError = error.isMethodNotFound
          ? tr('settings.diagnostics.errors.unsupported')
          : error.message;
    } on GatewayException catch (error) {
      if (token != _diagnosticsErrorsToken) {
        return;
      }
      _diagnosticsErrors = const <PrismDiagnosticsError>[];
      _diagnosticsErrorsError = error.message;
    } finally {
      if (token == _diagnosticsErrorsToken) {
        _diagnosticsErrorsLoading = false;
        _notify();
      }
    }
  }

  /// «Проверить всё»: Core, the data folder and the active provider key.
  ///
  /// The core does the checking locally; this client never adds a model call
  /// to it. A missing method keeps the previous report off screen and says
  /// the core cannot run the check.
  Future<void> runDiagnosticsCheck() async {
    if (_diagnosticsCheckRunning) {
      return;
    }
    _diagnosticsCheckRunning = true;
    _diagnosticsCheckError = null;
    _notify();
    try {
      final payload = await gateway.call('prism.diagnostics.check');
      _diagnosticsCheck = PrismDiagnosticsCheckReport.fromJson(payload);
    } on GatewayRpcException catch (error) {
      _diagnosticsCheck = null;
      _diagnosticsCheckError = error.isMethodNotFound
          ? tr('settings.diagnostics.check_all_unsupported')
          : tr(
              'settings.diagnostics.check_all_failed',
              args: <String, Object?>{'value': error.message},
            );
    } on GatewayException catch (error) {
      _diagnosticsCheck = null;
      _diagnosticsCheckError = tr(
        'settings.diagnostics.check_all_failed',
        args: <String, Object?>{'value': error.message},
      );
    } finally {
      _diagnosticsCheckRunning = false;
      _notify();
    }
  }

  /// Probe the saved key for *providerId* with a real Core request.
  ///
  /// The button exists only when [canCheckKey] is true; the answer is kept
  /// verbatim so the section can say "ключ принят", "провайдер не ответил" or
  /// "ядро не умеет проверять" without inventing a success.
  Future<String?> checkKey(String providerId) async {
    final provider = providerId.trim();
    if (provider.isEmpty) {
      return tr('settings.error.choose_provider_key');
    }
    if (!canCheckKey(provider)) {
      return tr('settings.providers.check_unsupported');
    }
    if (_checkingKeys.contains(provider)) {
      return null;
    }
    _checkingKeys.add(provider);
    _notify();
    try {
      final payload = await gateway.call(
        'prism.provider.check',
        <String, dynamic>{'provider': provider},
      );
      _keyChecks[provider] = PrismKeyCheck.fromJson(provider, payload);
      return null;
    } on GatewayRpcException catch (error) {
      _keyChecks[provider] = PrismKeyCheck(
        provider: provider,
        status: error.isMethodNotFound ? 'unsupported' : 'unreachable',
      );
      return error.message;
    } on GatewayException catch (error) {
      _keyChecks[provider] = PrismKeyCheck(
        provider: provider,
        status: 'unreachable',
      );
      return error.message;
    } finally {
      _checkingKeys.remove(provider);
      _notify();
    }
  }

  void _notify() {
    if (!_disposed) {
      notifyListeners();
    }
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }

  PrismProviderKey? _providerRow(String id) {
    for (final item in _snapshot.providers) {
      if (item.id == id) {
        return item;
      }
    }
    return null;
  }

  /// Persists the default reasoning level in Core (`config.set reasoning`).
  ///
  /// The value is the same one the chat chip and «Общие» write, so the next
  /// `prism.execute` and the settings card cannot disagree. Returns an honest
  /// error instead of leaving the UI on a value Core refused.
  Future<String?> saveReasoningLevel(String level) async {
    final normalized = level.trim().toLowerCase();
    if (normalized.isEmpty) {
      return tr('settings.error.reasoning_invalid');
    }
    _saving = true;
    _notify();
    try {
      final payload = await gateway.call('config.set', <String, dynamic>{
        'key': 'reasoning',
        'value': normalized,
        'scope': 'global',
      });
      final applied = payload['value']?.toString().trim().toLowerCase() ?? '';
      _snapshot = _snapshot.copyWith(
        route: _snapshot.route.copyWith(
          reasoningLevel: applied.isEmpty ? normalized : applied,
        ),
      );
      return null;
    } on GatewayRpcException catch (error) {
      if (error.isMethodNotFound) {
        // An older core cannot persist the level; the client still sends it
        // with the next turn, so the choice is applied and reported honestly.
        _snapshot = _snapshot.copyWith(
          route: _snapshot.route.copyWith(reasoningLevel: normalized),
        );
        return null;
      }
      return error.message;
    } on GatewayException catch (error) {
      return error.message;
    } finally {
      _saving = false;
      _notify();
    }
  }

  /// Persist the profile settings. Returns null on success or a readable error.
  Future<String?> saveSettings(PrismClientSettings settings) async {
    _saving = true;
    _notify();
    try {
      final payload = await gateway.call(
        'prism.settings.set',
        settings.toSetParams(),
      );
      final stored = payload['settings'];
      _snapshot = _snapshot.copyWith(
        settings: PrismClientSettings.fromJson(stored),
      );
      return null;
    } on GatewayRpcException catch (error) {
      return error.isMethodNotFound
          ? tr('settings.error.save_unsupported')
          : error.message;
    } on GatewayException catch (error) {
      return error.message;
    } finally {
      _saving = false;
      _notify();
    }
  }

  /// Save a provider API key and activate that provider.
  ///
  /// `activate: true` tells Core to pin the provider together with its model,
  /// so the settings window, header and composer all move to the new provider
  /// instead of keeping the previous route. Only the returned mask is kept.
  Future<String?> saveKey(
    String providerId,
    String apiKey, {
    String? model,
  }) async {
    final provider = providerId.trim();
    final key = apiKey.trim();
    if (provider.isEmpty || key.isEmpty) {
      return tr('settings.error.choose_provider_key');
    }
    _saving = true;
    _notify();
    try {
      final payload = await gateway.call(
        'prism.provider.save_key',
        <String, dynamic>{
          'provider': provider,
          'api_key': key,
          'activate': true,
          if (model != null && model.trim().isNotEmpty) 'model': model.trim(),
        },
      );
      final row = PrismProviderKey.fromJson(payload['provider']);
      var route = PrismRouteState.fromPayload(
        payload,
        fallback: _snapshot.route.copyWith(provider: provider),
      );
      if (row.id == route.provider && row.authenticated) {
        route = route.copyWith(
          authenticated: true,
          authenticatedReported: true,
          keyHint: row.keyHint.isNotEmpty ? row.keyHint : route.keyHint,
          canSaveKey: row.canSaveKey || route.canSaveKey,
          canCheck: row.canCheck || route.canCheck,
        );
      }
      _replaceProvider(
        row.keyHint.isEmpty && route.keyHint.isNotEmpty
            ? PrismProviderKey(
                id: row.id,
                label: row.label,
                authenticated: row.authenticated || route.authenticated,
                keyHint: route.keyHint,
                canSaveKey: row.canSaveKey,
                canCheck: row.canCheck,
              )
            : row,
        route: route,
      );
      if (route.provider.isNotEmpty) {
        await _loadCatalog(refresh: true, provider: route.provider);
        onModelApplied?.call();
      }
      return null;
    } on GatewayRpcException catch (error) {
      if (error.isMethodNotFound) {
        return _saveKeyWithLegacyMethod(provider, key);
      }
      return error.message;
    } on GatewayException catch (error) {
      return error.message;
    } finally {
      _saving = false;
      _notify();
    }
  }

  /// Older cores shipped `model.save_key` without a mask. The key is still
  /// stored by the core; the status says "есть" without inventing last digits.
  Future<String?> _saveKeyWithLegacyMethod(
    String provider,
    String apiKey,
  ) async {
    try {
      await gateway.call('model.save_key', <String, dynamic>{
        'slug': provider,
        'api_key': apiKey,
      });
      final current = _providerRow(provider);
      _replaceProvider(
        PrismProviderKey(
          id: provider,
          label: current?.label ?? provider,
          authenticated: true,
          keyHint: '',
          canSaveKey: current?.canSaveKey ?? false,
          canCheck: current?.canCheck ?? false,
        ),
      );
      return null;
    } on GatewayRpcException catch (error) {
      return error.message;
    } on GatewayException catch (error) {
      return error.message;
    }
  }

  /// Rows with the route's credential state applied to the route provider.
  ///
  /// The route is the same answer the header paints; when it reports a key, the
  /// providers section must not keep an older row that says otherwise.
  List<PrismProviderKey> _providersWithRoute(PrismRouteState route) {
    if (route.provider.isEmpty || !route.authenticatedReported) {
      return _snapshot.providers;
    }
    final existing = _providerRow(route.provider);
    final row = PrismProviderKey(
      id: route.provider,
      label: existing?.label.isNotEmpty == true
          ? existing!.label
          : (route.providerLabel.isNotEmpty
                ? route.providerLabel
                : route.provider),
      authenticated: route.authenticated,
      keyHint: route.keyHint,
      canSaveKey: route.canSaveKey || (existing?.canSaveKey ?? false),
      canCheck: route.canCheck || (existing?.canCheck ?? false),
    );
    return List<PrismProviderKey>.unmodifiable(<PrismProviderKey>[
      for (final item in _snapshot.providers)
        if (item.id != row.id) item,
      row,
    ]);
  }

  void _replaceProvider(PrismProviderKey row, {PrismRouteState? route}) {
    final rows = <PrismProviderKey>[
      for (final item in _snapshot.providers)
        if (item.id != row.id) item,
      row,
    ];
    _snapshot = _snapshot.copyWith(
      providers: List<PrismProviderKey>.unmodifiable(rows),
      route: route,
    );
  }

  /// Commit the draft route. Nothing is written before this call.
  Future<String?> applyDefaultModel({
    required String provider,
    required String model,
    required String reasoningLevel,
  }) async {
    if (provider.trim().isEmpty || model.trim().isEmpty) {
      return tr('settings.error.choose_provider_model');
    }
    _saving = true;
    _notify();
    try {
      final payload = await gateway.call(
        'prism.model.select',
        <String, dynamic>{'provider': provider, 'model': model},
      );
      String? reasoningError;
      try {
        await gateway.call('config.set', <String, dynamic>{
          'key': 'reasoning',
          'value': reasoningLevel,
          'scope': 'global',
        });
      } on GatewayException catch (error) {
        reasoningError = error.message;
      }
      final fallback = _snapshot.route.copyWith(
        provider: provider,
        model: model,
        modelLabel: model,
        source: 'selected',
      );
      var route = PrismRouteState.fromPayload(payload, fallback: fallback);
      if (reasoningError != null) {
        route = route.copyWith(reasoningLevel: _snapshot.reasoningLevel);
      } else {
        route = route.copyWith(reasoningLevel: reasoningLevel);
      }
      _snapshot = _snapshot.copyWith(
        route: route,
        providers: _providersWithRoute(route),
      );
      onModelApplied?.call();
      if (reasoningError != null) {
        return tr(
          'settings.error.model_level_partial',
          args: {'error': reasoningError},
        );
      }
      return null;
    } on GatewayRpcException catch (error) {
      return error.message;
    } on GatewayException catch (error) {
      return error.message;
    } finally {
      _saving = false;
      _notify();
    }
  }
}
