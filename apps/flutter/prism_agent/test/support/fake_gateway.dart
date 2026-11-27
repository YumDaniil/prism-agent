import 'dart:async';

import 'package:prism_agent/core/gateway_client.dart';

/// Scripted transport: tests decide exactly which WebSocket frames arrive and
/// when the child process exits. No Python is started.
class FakeGatewayTransport implements GatewayTransport {
  final StreamController<String> _frames = StreamController<String>.broadcast();
  final StreamController<String> _stderr = StreamController<String>.broadcast();
  final Completer<int> _exit = Completer<int>();

  final List<String> sentLines = <String>[];
  bool terminated = false;

  @override
  Stream<String> get frames => _frames.stream;

  @override
  Stream<String> get stderrLines => _stderr.stream;

  @override
  String get logPath => '/tmp/prism-agent-test/gateway-stderr.log';

  @override
  String get endpoint => 'ws://127.0.0.1:0/api/ws';

  @override
  Future<int> get exitCode => _exit.future;

  @override
  void send(String line) {
    sentLines.add(line);
  }

  void emit(String frame) {
    if (!_frames.isClosed) {
      _frames.add(frame);
    }
  }

  void emitStderr(String line) {
    if (!_stderr.isClosed) {
      _stderr.add(line);
    }
  }

  void die([int code = 1]) {
    if (!_exit.isCompleted) {
      _exit.complete(code);
    }
    if (!_frames.isClosed) {
      unawaited(_frames.close());
    }
    if (!_stderr.isClosed) {
      unawaited(_stderr.close());
    }
  }

  @override
  Future<void> terminate() async {
    terminated = true;
    if (!_exit.isCompleted) {
      _exit.complete(0);
    }
    if (!_frames.isClosed) {
      await _frames.close();
    }
    if (!_stderr.isClosed) {
      await _stderr.close();
    }
  }
}

/// The keys `tui_gateway/contracts/prism.py::PrismExecuteParams` accepts.
/// `Params` is `extra="forbid"`, so the fake rejects an unknown key with 4000
/// exactly like the running core does. This is what turns every controller
/// test into a contract test: 0.1.10.27 sent `provider`/`model` here and every
/// real send failed before the handler ran.
const Set<String> _prismExecuteParamKeys = <String>{
  'mode_id',
  'mode_version',
  'input',
  'session_id',
  'action_id',
  'actionId',
  'reasoning_level',
  'reasoningLevel',
  'capabilities',
  'workspace',
  'plan_context',
  'generation_settings',
  'attachments',
  'runtime_session_id',
  'execution_id',
};

/// In-memory core used by controller and widget tests. It answers the handshake
/// and streams a deterministic answer without any process.
class FakeGateway implements GatewayConnection {
  FakeGateway({
    this.model = 'test/model',
    this.provider = 'test',
    this.modelLabel,
    this.modelIds = const <String>[],
    this.modelCount,
    this.reasoningLevel = 'medium',
    this.prismExecuteMissing = false,
    this.providerMissing = false,
    this.providerMissingOnce = false,
    this.providerAuthenticated = true,
    this.providerRows = const <Map<String, dynamic>>[],
    this.providersEmpty = false,
    this.settingsError,
    this.settingsGate,
    this.providerCheckStatus = 'ok',
    Map<String, dynamic> profileSettings = const <String, dynamic>{},
    this.toolsetRows = const <Map<String, dynamic>>[],
    this.coreVersion = '0.21.3',
    this.profileHome = '/tmp/prism-agent-test/profile',
    this.aboutError,
    this.aboutGate,
    this.aboutProvider,
    this.aboutModel,
    this.logPath = '/tmp/prism-agent-test/gateway-stderr.log',
    this.endpoint = 'ws://127.0.0.1:0/api/ws',
    Map<String, dynamic>? mailConfig,
    this.mailSupported = true,
    this.mailTestResult,
    this.modeRows = const <Map<String, dynamic>>[],
    this.modesEmpty = false,
    this.modeActionsByMode = const <String, List<Map<String, dynamic>>>{},
    this.modeActionsMissing = false,
    this.modeActionsError,
    Map<String, Map<String, String>> modeDefaultModels =
        const <String, Map<String, String>>{},
    this.modeDefaultModelsMissing = false,
    this.usageReport,
    this.usageError,
    this.usagePrices = const <Map<String, dynamic>>[],
    this.usagePricesError,
    this.usagePricesSetError,
    this.usagePricesSetGates = const <Completer<void>>[],
    this.usageSnapshot,
    this.usageSnapshotError,
    this.rpcMethods,
    this.rpcError,
    this.capabilitiesError,
    this.holdExecute = false,
    this.cancelCompletesExecution = true,
    this.emitInitialDelta = true,
    this.autoApproveEnabled = false,
    this.autoApproveIrreversible = false,
    this.autoApproveMissing = false,
    this.approvalRespondMissing = false,
    this.sessionRows = const <Map<String, dynamic>>[],
    this.sessionHistories = const <String, List<Map<String, dynamic>>>{},
    this.sessionCreateAddsRow = false,
    this.sessionListMissing = false,
    this.sessionListError,
    this.sessionListGate,
    this.resumeGate,
    this.skillRows = const <Map<String, dynamic>>[],
    this.skillBodies = const <String, String>{},
    this.skillsMissing = false,
    this.skillsError,
    this.memoryEntries = const <Map<String, dynamic>>[],
    this.memoryDatabaseExists,
    this.memoryDatabaseSizeBytes = 0,
    this.memoryMissing = false,
    this.memoryError,
    this.memoryCanPin = true,
    this.memoryCanDelete = true,
    this.memoryCanClear = true,
    this.memoryAvailable = true,
    this.memoryReason = '',
    this.memoryPinMissing = false,
    this.memoryDeleteMissing = false,
    this.memoryClearMissing = false,
    this.searchResults = const <Map<String, dynamic>>[],
    this.searchResultsByQuery = const <String, List<Map<String, dynamic>>>{},
    this.searchMissing = false,
    this.searchError,
    this.searchGate,
    this.sessionSearchMissing = false,
    this.sessionSearchRows = const <Map<String, dynamic>>[],
    this.diagnosticsErrors = const <Map<String, dynamic>>[],
    this.diagnosticsCheck,
    this.diagnosticsMissing = false,
    this.diagnosticsError,
    this.diagnosticsCheckMissing = false,
    this.diagnosticsCheckError,
    this.emptyCoreAnswers = false,
    Map<String, String> methodErrors = const <String, String>{},
    Map<String, Completer<void>> callGates = const <String, Completer<void>>{},
  }) {
    _methodErrors.addAll(methodErrors);
    _callGates.addAll(callGates);
    _profileSettings.addAll(profileSettings);
    _usagePricesState.addAll(usagePrices);
    for (final entry in modeDefaultModels.entries) {
      _modeDefaultModels[entry.key] = Map<String, dynamic>.from(entry.value);
    }
    _toolsetState.addAll(
      toolsetRows.map((row) => Map<String, dynamic>.from(row)),
    );
    _mailConfig.addAll(_defaultMailConfig);
    if (mailConfig != null) {
      _mailConfig.addAll(mailConfig);
    }
    _sessionRows.addAll(
      sessionRows.map((row) => Map<String, dynamic>.from(row)),
    );
    _memoryEntries.addAll(
      memoryEntries.map((row) => Map<String, dynamic>.from(row)),
    );
    for (final entry in sessionHistories.entries) {
      _sessionHistories[entry.key] = entry.value
          .map((row) => Map<String, dynamic>.from(row))
          .toList(growable: false);
    }
  }

  final String model;
  final String provider;
  final String? modelLabel;
  final List<String> modelIds;
  final int? modelCount;
  final String reasoningLevel;
  final bool prismExecuteMissing;
  final bool providerMissing;
  final bool providerMissingOnce;
  bool _providerFailureEmitted = false;
  bool providerAuthenticated;

  /// Extra provider rows for the settings surface. Empty means "the one
  /// provider this fake already reports".
  final List<Map<String, dynamic>> providerRows;

  /// An honest empty `providers` list, as an older or freshly installed core
  /// can answer before it has read its catalog.
  final bool providersEmpty;

  /// Scripted `prism.settings.get` failure; the client must show the retry
  /// state instead of an empty list. Mutable so a test can clear it and prove
  /// «Повторить» recovers.
  String? settingsError;

  /// Holds `prism.settings.get` open so a test can observe the loading row.
  final Completer<void>? settingsGate;

  /// Scripted `prism.settings.set` failure: the card must show the error and
  /// return to the value Core still holds. Mutable so a test can clear it.
  String? settingsSetError;

  /// Scripted `config.set reasoning` failure for the «Генерация» card.
  String? configSetError;

  /// `prism.provider.check` status for a provider with a saved key: `ok`,
  /// `unauthorized`, `empty` or `unreachable`.
  final String providerCheckStatus;

  /// The live profile settings, updated by `prism.settings.set`.
  Map<String, dynamic> get profileSettings => _profileSettings;

  /// Rows returned by `tools.list`; `tools.configure` flips their `enabled`.
  final List<Map<String, dynamic>> toolsetRows;
  final String coreVersion;
  final String profileHome;

  /// Scripted `prism.about.get` failure for the About card's «Проверить».
  final String? aboutError;

  /// Holds `prism.about.get` open so a test can observe the checking state.
  final Completer<void>? aboutGate;

  /// Route reported only by `prism.about.get`. `null` falls back to the same
  /// effective route the settings payload reports, as the real core does.
  final String? aboutProvider;
  final String? aboutModel;
  @override
  final String logPath;
  @override
  final String endpoint;

  /// Mail account returned by `prism.mail.get_config`; merged over the empty
  /// default so a test names only the fields it cares about.
  final bool mailSupported;
  final Map<String, dynamic>? mailTestResult;

  /// Rows returned by `prism.capabilities.list`. Empty means the built-in five
  /// production modes.
  final List<Map<String, dynamic>> modeRows;

  /// `prism.actions.catalog` answers per mode id. A missing key uses
  /// [_defaultModeActions]; an explicit empty list is an honest empty catalog.
  final Map<String, List<Map<String, dynamic>>> modeActionsByMode;

  /// Makes `prism.actions.catalog` answer -32601, like an older core.
  final bool modeActionsMissing;

  /// Makes `prism.actions.catalog` fail with this message (code 5001).
  final String? modeActionsError;

  /// Makes `prism.mode.default_model.get/set` answer -32601, like an older
  /// core. The client must fall back to its own state file and say so.
  final bool modeDefaultModelsMissing;

  final Map<String, Map<String, dynamic>> _modeDefaultModels =
      <String, Map<String, dynamic>>{};
  int modeDefaultModelGetCalls = 0;
  final List<Map<String, dynamic>> modeDefaultModelSetCalls =
      <Map<String, dynamic>>[];

  /// Values merged into the honest empty `prism.usage.get` answer.
  final Map<String, dynamic>? usageReport;

  /// Scripted `prism.usage.get` failure. Mutable so «Повторить» can recover.
  String? usageError;

  /// Rows returned by `prism.usage.prices.get`; `prices.set` replaces them.
  final List<Map<String, dynamic>> usagePrices;

  /// Scripted `prism.usage.prices.get/set` failures. Mutable for retry tests.
  String? usagePricesError;
  String? usagePricesSetError;

  /// Gates applied to successive `prism.usage.prices.set` calls, in order.
  /// A test completes them to prove the client serializes its writes.
  final List<Completer<void>> usagePricesSetGates;

  /// Scripted `prism.usage.snapshot` answer and failure.
  final Map<String, dynamic>? usageSnapshot;
  String? usageSnapshotError;

  /// Rows returned by `prism.rpc.list`; empty means the default list.
  final List<String>? rpcMethods;

  /// Scripted `prism.rpc.list` failure. Mutable so «Повторить» can recover.
  String? rpcError;

  /// Makes `gateway.capabilities` fail with this message, so «Проверить»
  /// exercises the red-dot path.
  String? capabilitiesError;

  /// Every `gateway.capabilities` call, so a test can prove the check is a
  /// real round-trip and not a locally painted green dot.
  int capabilitiesCalls = 0;

  /// Leaves `prism.execute` pending until [releaseExecute] (or a simulated
  /// cancel) so tests can inspect the in-progress UI.
  final bool holdExecute;
  final bool cancelCompletesExecution;

  /// Emits one partial delta before the gate; turn it off for an empty-turn test.
  final bool emitInitialDelta;

  /// Values returned by `prism.approvals.get_auto_approve`; `set_auto_approve`
  /// updates them so the banner can be dismissed in a widget test.
  bool autoApproveEnabled;
  bool autoApproveIrreversible;

  /// Makes `prism.approvals.get/set_auto_approve` answer -32601, like an older
  /// core. The settings section must explain the absence instead of pretending.
  final bool autoApproveMissing;

  /// Makes `prism.capabilities.list` answer `[]` when true, so the settings page
  /// can be checked against a core with no mode catalog.
  final bool modesEmpty;

  /// Makes `approval.respond` answer -32601, forcing the raw-frame fallback.
  final bool approvalRespondMissing;

  /// Saved sessions returned by `session.list`, and the transcript each one
  /// returns from `session.resume` / `session.history`.
  final List<Map<String, dynamic>> sessionRows;
  final Map<String, List<Map<String, dynamic>>> sessionHistories;

  /// When true, `session.create` also adds the new chat to the `session.list`
  /// fixture, the way Core does. Off by default so older tests keep their
  /// hand-written list fixture.
  final bool sessionCreateAddsRow;
  final bool sessionListMissing;
  final String? sessionListError;

  /// When set, `session.list` waits for this future before answering, so a
  /// widget test can observe the honest loading state.
  final Future<void>? sessionListGate;

  /// When set, `session.resume` waits for this future before answering.
  final Future<void>? resumeGate;

  /// Rows returned by `skills.manage` (`action: catalog`), plus the body each
  /// skill returns for `action: read`. No body means an honestly empty text.
  final List<Map<String, dynamic>> skillRows;
  final Map<String, String> skillBodies;
  final bool skillsMissing;
  final String? skillsError;
  final List<Map<String, dynamic>> skillCalls = <Map<String, dynamic>>[];

  /// Rows returned by `prism.memory.snapshot`. The fake filters by every word
  /// in the query, like the core's FTS search, and keeps counters database-wide.
  final List<Map<String, dynamic>> memoryEntries;
  final bool? memoryDatabaseExists;
  final int memoryDatabaseSizeBytes;
  final bool memoryMissing;
  final String? memoryError;
  final bool memoryCanPin;
  final bool memoryCanDelete;
  final bool memoryCanClear;
  final bool memoryAvailable;
  final String memoryReason;
  final bool memoryPinMissing;
  final bool memoryDeleteMissing;
  final bool memoryClearMissing;

  /// Rows `prism.search.messages` returns for any query, unless
  /// [searchResultsByQuery] names that exact trimmed query.
  final List<Map<String, dynamic>> searchResults;
  final Map<String, List<Map<String, dynamic>>> searchResultsByQuery;

  /// Makes `prism.search.messages` answer -32601, like an older core.
  final bool searchMissing;

  /// Makes `prism.search.messages` fail with this message (code 5007).
  final String? searchError;

  /// When set, searches wait for this future before answering.
  final Future<void>? searchGate;

  /// Makes `prism.search.sessions` answer -32601, like a core that predates
  /// title search in the store.
  final bool sessionSearchMissing;

  /// Rows returned by `prism.diagnostics.errors`; the fake filters them by the
  /// period the client asked for and sorts newest first, like the core.
  final List<Map<String, dynamic>> diagnosticsErrors;

  /// The `prism.diagnostics.check` answer; null uses a healthy three-point
  /// report so the default state is a passing check.
  final Map<String, dynamic>? diagnosticsCheck;

  /// Makes both diagnostics methods answer -32601, like an older core.
  final bool diagnosticsMissing;
  final bool diagnosticsCheckMissing;

  /// Scripted RPC failures for the two diagnostics methods.
  final String? diagnosticsError;
  final String? diagnosticsCheckError;

  /// When true every core read answers an honest empty map (`{}`), the way a
  /// minimal or half-initialised core can. No method is faked with values.
  final bool emptyCoreAnswers;

  /// Per-method fatal errors, so a settings section can be checked against a
  /// network failure in exactly one RPC without a new constructor flag.
  final Map<String, String> _methodErrors = <String, String>{};

  /// Per-method gates: `call` waits for the completer before answering, so a
  /// widget test can observe the honest loading state of that section.
  final Map<String, Completer<void>> _callGates =
      <String, Completer<void>>{};

  /// Every `prism.diagnostics.errors` params map, in call order.
  final List<Map<String, dynamic>> diagnosticsPeriodCalls =
      <Map<String, dynamic>>[];
  int diagnosticsCheckCalls = 0;

  /// Every `prism.search.messages` params map, in call order.
  final List<Map<String, dynamic>> searchCalls = <Map<String, dynamic>>[];
  /// Every `prism.search.sessions` params map, in call order.
  final List<Map<String, dynamic>> sessionSearchCalls =
      <Map<String, dynamic>>[];

  /// Rows `prism.search.sessions` answers with IN ADDITION to [sessionRows].
  /// A test uses this for a chat the sidebar has not loaded: the core still
  /// knows it, the local list does not.
  final List<Map<String, dynamic>> sessionSearchRows;
  final List<Map<String, dynamic>> memorySnapshotCalls =
      <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> memoryPinCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> memoryDeleteCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> memoryClearCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> _memoryEntries = <Map<String, dynamic>>[];

  final List<Map<String, dynamic>> _sessionRows = <Map<String, dynamic>>[];
  final Map<String, List<Map<String, dynamic>>> _sessionHistories =
      <String, List<Map<String, dynamic>>>{};
  final Map<String, String> _runtimeByStored = <String, String>{};

  int sessionListCalls = 0;
  int createCalls = 0;
  final List<String> createdTitles = <String>[];
  final List<Map<String, dynamic>> resumeCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> historyCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> closeCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> deleteCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> titleCalls = <Map<String, dynamic>>[];

  GatewayState _state = GatewayState.disconnected;
  String? _lastError;

  final StreamController<GatewayState> _states =
      StreamController<GatewayState>.broadcast();
  final StreamController<GatewayEvent> _events =
      StreamController<GatewayEvent>.broadcast();
  final StreamController<String> _logs = StreamController<String>.broadcast();

  int executeCalls = 0;
  int connectCalls = 0;
  bool closed = false;

  final List<Map<String, dynamic>> modelSelectCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> modelCatalogCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> modeCapabilityCalls =
      <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> modeActionCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> reasoningSetCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> interruptCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> executeParams = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> saveKeyCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> checkKeyCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> settingsSetCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> usagePricesSetCalls =
      <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> usageSnapshotCalls =
      <Map<String, dynamic>>[];
  int usagePricesGetCalls = 0;
  final List<Map<String, dynamic>> toolsConfigureCalls =
      <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> mailSetCalls = <Map<String, dynamic>>[];
  final List<Map<String, dynamic>> mailTestCalls = <Map<String, dynamic>>[];
  int mailGetCalls = 0;

  /// Every `approval.respond` call, in order.
  final List<Map<String, dynamic>> approvalRespondCalls =
      <Map<String, dynamic>>[];

  /// Every `prism.approvals.set_auto_approve` call, in order.
  final List<Map<String, dynamic>> autoApproveSetCalls =
      <Map<String, dynamic>>[];

  /// Raw response frames written through [respond].
  final List<({String requestId, Map<String, dynamic> result})>
  serverResponses = <({String requestId, Map<String, dynamic> result})>[];

  final Set<String> _pendingApprovalIds = <String>{};
  int _approvalSequence = 0;

  final Map<String, String> _keyHints = <String, String>{};
  final List<Map<String, dynamic>> _toolsetState = <Map<String, dynamic>>[];
  final Map<String, dynamic> _mailConfig = <String, dynamic>{};
  static const Map<String, dynamic> _defaultMailConfig = <String, dynamic>{
    'host': '',
    'port': 993,
    'username': '',
    'smtp_host': '',
    'smtp_port': 465,
    'from': '',
    'mailbox': 'INBOX',
    'password_saved': false,
    'configured': false,
  };
  static const List<Map<String, dynamic>>
  _defaultModes = <Map<String, dynamic>>[
    <String, dynamic>{
      'mode_id': 'universal',
      'label': 'Универсальный',
      'capabilities': <String>['file_read', 'file_write', 'terminal_execute'],
    },
    <String, dynamic>{
      'mode_id': 'coder',
      'label': 'Кодер',
      'capabilities': <String>['file_read', 'file_write', 'terminal_execute'],
    },
    <String, dynamic>{
      'mode_id': 'research',
      'label': 'Исследование',
      'capabilities': <String>['web_search', 'web_extract', 'document_write'],
    },
    <String, dynamic>{
      'mode_id': 'automation',
      'label': 'Автоматизация',
      'capabilities': <String>['terminal_execute', 'delegate'],
    },
    <String, dynamic>{
      'mode_id': 'documents',
      'label': 'Документы',
      'capabilities': <String>['document_read', 'document_write'],
    },
  ];
  static const List<Map<String, String>> _defaultModeActions =
      <Map<String, String>>[
        <String, String>{
          'id': 'plan',
          'title': 'План',
          'hint': 'Разложить задачу на шаги',
          'instruction': 'Составь пошаговый план.',
        },
        <String, String>{
          'id': 'review',
          'title': 'Разбор',
          'hint': 'Проверить результат и риски',
          'instruction': 'Разбери текущий результат.',
        },
      ];
  static const List<String> _defaultRpcMethods = <String>[
    'prism.about.get',
    'prism.actions.catalog',
    'prism.capabilities.list',
    'prism.mail.get_config',
    'prism.mail.set_config',
    'prism.mail.test',
    'prism.memory.clear',
    'prism.memory.delete',
    'prism.memory.pin',
    'prism.memory.snapshot',
    'prism.model.catalog',
    'prism.model.select',
    'prism.provider.save_key',
    'prism.rpc.list',
    'prism.settings.get',
    'prism.settings.set',
    'prism.usage.get',
    'prism.usage.prices.get',
    'prism.usage.prices.set',
    'prism.usage.snapshot',
  ];
  final Map<String, dynamic> _profileSettings = <String, dynamic>{
    'language': 'ru',
    'launch_open_command_center': false,
    'refresh_catalog_on_launch': false,
    'max_tool_steps': null,
    'max_response_tokens': null,
    'notify_threshold_seconds': 30,
    'show_tool_messages': true,
    'show_message_timestamps': true,
    'show_live_response': true,
    'compact_messages': false,
    'auto_scroll_to_latest': true,
    'message_font_size': 13,
    'usage_limit_usd': null,
    'usage_warning_enabled': true,
  };
  final List<Map<String, dynamic>> _usagePricesState = <Map<String, dynamic>>[];

  Completer<void>? _executeGate;
  String _executeStatus = 'success';
  String _executeAnswer = 'Ответ ядра';
  bool _releaseEmitsTail = true;
  String? _selectedModel;
  String? _selectedProvider;
  String? _effectiveReasoningLevel;

  @override
  GatewayState get state => _state;

  @override
  String? get lastError => _lastError;

  @override
  Stream<GatewayState> get states => _states.stream;

  @override
  Stream<GatewayEvent> get events => _events.stream;

  @override
  Stream<String> get logs => _logs.stream;

  @override
  bool get isReady => _state == GatewayState.connected;

  String get effectiveModel => _selectedModel ?? model;
  String get effectiveModelLabel => _selectedModel ?? modelLabel ?? model;
  String get effectiveProvider => _selectedProvider ?? provider;
  String get effectiveReasoningLevel =>
      _effectiveReasoningLevel ?? reasoningLevel;

  List<Map<String, String>> get _catalog => modelIds
      .map((id) => <String, String>{'id': id, 'label': id})
      .toList(growable: false);

  @override
  Future<void> connect() async {
    connectCalls++;
    _state = GatewayState.connected;
    _states.add(_state);
  }

  @override
  Future<Map<String, dynamic>> call(
    String method, [
    Map<String, dynamic> params = const <String, dynamic>{},
  ]) async {
    final gate = _callGates[method];
    if (gate != null) {
      await gate.future;
    }
    final scriptedError = _methodErrors[method];
    if (scriptedError != null) {
      throw GatewayRpcException(
        method: method,
        code: 5001,
        message: scriptedError,
      );
    }
    if (emptyCoreAnswers &&
        (method.startsWith('prism.') ||
            method == 'config.get' ||
            method == 'tools.list' ||
            method == 'skills.manage')) {
      return <String, dynamic>{};
    }
    switch (method) {
      case 'gateway.capabilities':
        capabilitiesCalls++;
        if (capabilitiesError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5001,
            message: capabilitiesError!,
          );
        }
        return <String, dynamic>{'per_session_exclusive_submit': true};
      case 'config.get':
        final payload = <String, dynamic>{
          'model': effectiveModel,
          'model_label': effectiveModelLabel,
          'provider': effectiveProvider,
          'reasoning_level': effectiveReasoningLevel,
          'providers': _providerPayload(),
        };
        if (modelIds.isNotEmpty) {
          payload['models'] = _catalog;
          payload['model_count'] = _catalog.length;
        } else if (modelCount != null) {
          payload['models'] = const <Map<String, String>>[];
          payload['model_count'] = modelCount;
        }
        return payload;
      case 'prism.route.get':
        return _routePayload();
      case 'prism.model.select':
        modelSelectCalls.add(Map<String, dynamic>.from(params));
        _selectedProvider = params['provider']?.toString();
        _selectedModel = params['model']?.toString();
        final catalog = _catalog;
        final selected = _providerRow(effectiveProvider);
        return <String, dynamic>{
          'value': effectiveModel,
          'model': effectiveModel,
          'model_label': effectiveModelLabel,
          'provider': effectiveProvider,
          'provider_label': selected['label'],
          'models': catalog,
          'model_count': catalog.length,
          'authenticated': providerAuthenticated,
          'authenticated_reported': true,
          'key_hint': _keyHints[effectiveProvider] ?? '',
          'can_save_key': selected['can_save_key'] == true,
          'can_check': selected['can_check'] == true,
          'source': 'selected',
          'reasoning_level': effectiveReasoningLevel,
          'route': _routePayload(),
        };
      case 'prism.model.catalog':
        modelCatalogCalls.add(Map<String, dynamic>.from(params));
        final catalog = _catalog;
        return <String, dynamic>{
          'providers': <Map<String, dynamic>>[
            <String, dynamic>{
              'slug': effectiveProvider,
              'name': _providerRow(effectiveProvider)['label'],
              'models': catalog.map((item) => item['id']).toList(),
            },
          ],
          'model': effectiveModel,
          'provider': effectiveProvider,
        };
      case 'prism.approvals.get_auto_approve':
        if (autoApproveMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.approvals.get_auto_approve',
          );
        }
        return _autoApprovePayload();
      case 'prism.approvals.set_auto_approve':
        if (autoApproveMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.approvals.set_auto_approve',
          );
        }
        autoApproveSetCalls.add(Map<String, dynamic>.from(params));
        if (params['enabled'] is bool) {
          autoApproveEnabled = params['enabled'] as bool;
        }
        if (params['irreversible'] is bool) {
          autoApproveIrreversible = params['irreversible'] as bool;
        }
        return _autoApprovePayload();
      case 'approval.respond':
        approvalRespondCalls.add(Map<String, dynamic>.from(params));
        if (approvalRespondMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: approval.respond',
          );
        }
        final requestId = params['request_id']?.toString() ?? '';
        final resolved = _pendingApprovalIds.remove(requestId) ? 1 : 0;
        return <String, dynamic>{
          'resolved': resolved,
          'choice': params['choice']?.toString() ?? 'deny',
        };
      case 'approval.pending':
        return <String, dynamic>{
          'approvals': <Map<String, dynamic>>[
            for (final id in _pendingApprovalIds)
              <String, dynamic>{'request_id': id},
          ],
        };
      case 'prism.settings.get':
        if (settingsGate != null) {
          await settingsGate!.future;
        }
        if (settingsError != null) {
          throw GatewayRpcException(
            method: method,
            code: 4000,
            message: settingsError!,
          );
        }
        return <String, dynamic>{
          'settings': Map<String, dynamic>.from(_profileSettings),
          'current': <String, dynamic>{
            'provider': effectiveProvider,
            'model': effectiveModel,
            'reasoning_level': effectiveReasoningLevel,
          },
          'route': _routePayload(),
          'providers': _providerPayload(),
        };
      case 'prism.settings.set':
        settingsSetCalls.add(Map<String, dynamic>.from(params));
        if (settingsSetError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5007,
            message: settingsSetError!,
          );
        }
        for (final entry in params.entries) {
          if (_profileSettings.containsKey(entry.key)) {
            _profileSettings[entry.key] = entry.value;
          }
        }
        return <String, dynamic>{
          'settings': Map<String, dynamic>.from(_profileSettings),
        };
      case 'prism.mode.default_model.get':
        modeDefaultModelGetCalls++;
        if (modeDefaultModelsMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.mode.default_model.get',
          );
        }
        return <String, dynamic>{'models': _modeDefaultModelsPayload()};
      case 'prism.mode.default_model.set':
        modeDefaultModelSetCalls.add(Map<String, dynamic>.from(params));
        if (modeDefaultModelsMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.mode.default_model.set',
          );
        }
        final modeId = params['mode_id']?.toString().trim() ?? '';
        final selectedProvider =
            params['provider']?.toString().trim().toLowerCase() ?? '';
        final selectedModel = params['model']?.toString().trim() ?? '';
        if (selectedProvider.isEmpty || selectedModel.isEmpty) {
          _modeDefaultModels.remove(modeId);
        } else {
          _modeDefaultModels[modeId] = <String, dynamic>{
            'provider': selectedProvider,
            'model': selectedModel,
          };
        }
        return <String, dynamic>{
          'mode_id': modeId,
          'provider': selectedProvider,
          'model': selectedModel,
          'models': _modeDefaultModelsPayload(),
        };
      case 'prism.about.get':
        if (aboutGate != null) {
          await aboutGate!.future;
        }
        if (aboutError != null) {
          throw GatewayRpcException(
            method: method,
            code: -32000,
            message: aboutError!,
          );
        }
        return <String, dynamic>{
          'app': 'Prism Core',
          'version': coreVersion,
          'release_date': '2026.9.14',
          'profile_home': profileHome,
          'provider': aboutProvider ?? effectiveProvider,
          'model': aboutModel ?? effectiveModel,
          'reasoning_level': effectiveReasoningLevel,
        };
      case 'prism.mail.get_config':
        if (!mailSupported) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.mail.get_config',
          );
        }
        mailGetCalls++;
        return Map<String, dynamic>.from(_mailConfig);
      case 'prism.mail.set_config':
        if (!mailSupported) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.mail.set_config',
          );
        }
        mailSetCalls.add(Map<String, dynamic>.from(params));
        for (final key in <String>[
          'host',
          'port',
          'username',
          'smtp_host',
          'smtp_port',
          'from',
          'mailbox',
        ]) {
          if (params.containsKey(key)) {
            _mailConfig[key] = params[key];
          }
        }
        if ((params['password']?.toString() ?? '').isNotEmpty) {
          _mailConfig['password_saved'] = true;
        }
        _mailConfig['configured'] =
            (_mailConfig['host']?.toString() ?? '').isNotEmpty &&
            (_mailConfig['username']?.toString() ?? '').isNotEmpty &&
            _mailConfig['password_saved'] == true;
        return Map<String, dynamic>.from(_mailConfig);
      case 'prism.mail.test':
        mailTestCalls.add(Map<String, dynamic>.from(params));
        if (mailTestResult != null) {
          return Map<String, dynamic>.from(mailTestResult!);
        }
        if (_mailConfig['configured'] != true ||
            (params['host']?.toString() ?? '').isEmpty ||
            (params['username']?.toString() ?? '').isEmpty) {
          return <String, dynamic>{
            'ok': false,
            'code': 'config_missing',
            'detail': 'Укажите сервер, логин и пароль.',
            'folders': const <String>[],
            'folder_count': 0,
          };
        }
        return <String, dynamic>{
          'ok': true,
          'code': 'ok',
          'folders': const <String>['INBOX', 'Sent'],
          'folder_count': 2,
        };
      case 'prism.memory.snapshot':
        memorySnapshotCalls.add(Map<String, dynamic>.from(params));
        if (memoryMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.memory.snapshot',
          );
        }
        if (memoryError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5001,
            message: memoryError!,
          );
        }
        final query = params['query']?.toString().trim() ?? '';
        final limit = params['limit'] is num
            ? (params['limit'] as num).toInt()
            : 100;
        final tokens = query
            .toLowerCase()
            .split(RegExp(r'[^\p{L}\p{N}_]+', unicode: true))
            .where((token) => token.isNotEmpty)
            .toList(growable: false);
        final rows = _memoryEntries
            .where((row) {
              if (tokens.isEmpty) {
                return true;
              }
              final text = row['text']?.toString().toLowerCase() ?? '';
              // The core's FTS expression ORs word tokens.
              return tokens.any(text.contains);
            })
            .toList(growable: false);
        rows.sort((left, right) {
          final byTime = ((right['created_at'] as num?) ?? 0).compareTo(
            (left['created_at'] as num?) ?? 0,
          );
          if (byTime != 0) {
            return byTime;
          }
          return ((right['id'] as num?) ?? 0).compareTo(
            (left['id'] as num?) ?? 0,
          );
        });
        return <String, dynamic>{
          'available': memoryAvailable,
          'database_exists': memoryDatabaseExists ?? _memoryEntries.isNotEmpty,
          'total_entries': _memoryEntries.length,
          'session_count': _memoryEntries
              .map((row) => row['session_id']?.toString() ?? '')
              .toSet()
              .length,
          'database_size_bytes': memoryDatabaseSizeBytes,
          'entries': rows
              .take(limit)
              .map((row) => Map<String, dynamic>.from(row))
              .toList(growable: false),
          'can_pin': memoryCanPin,
          'can_delete': memoryCanDelete,
          'can_clear': memoryCanClear,
          'reason': memoryReason,
        };
      case 'prism.memory.pin':
        memoryPinCalls.add(Map<String, dynamic>.from(params));
        if (memoryPinMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.memory.pin',
          );
        }
        final id = params['id'];
        final pinned = params['pinned'] == true;
        Map<String, dynamic>? row;
        for (final entry in _memoryEntries) {
          if (entry['id'] == id) {
            row = entry;
            break;
          }
        }
        if (row == null) {
          throw GatewayRpcException(
            method: method,
            code: 4044,
            message: 'memory entry not found',
          );
        }
        row['pinned'] = pinned;
        return <String, dynamic>{'id': id, 'pinned': pinned};
      case 'prism.memory.delete':
        memoryDeleteCalls.add(Map<String, dynamic>.from(params));
        if (memoryDeleteMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.memory.delete',
          );
        }
        final id = params['id'];
        final before = _memoryEntries.length;
        _memoryEntries.removeWhere((row) => row['id'] == id);
        return <String, dynamic>{'deleted': _memoryEntries.length < before};
      case 'prism.memory.clear':
        memoryClearCalls.add(Map<String, dynamic>.from(params));
        if (memoryClearMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.memory.clear',
          );
        }
        final deleted = _memoryEntries.length;
        _memoryEntries.clear();
        return <String, dynamic>{'deleted': deleted};
      case 'prism.capabilities.list':
        modeCapabilityCalls.add(Map<String, dynamic>.from(params));
        return <String, dynamic>{
          'modes': modesEmpty
              ? const <Map<String, dynamic>>[]
              : (modeRows.isEmpty ? _defaultModes : modeRows)
                    .map((row) => Map<String, dynamic>.from(row))
                    .toList(),
        };
      case 'prism.actions.catalog':
        modeActionCalls.add(Map<String, dynamic>.from(params));
        if (modeActionsMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.actions.catalog',
          );
        }
        if (modeActionsError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5001,
            message: modeActionsError!,
          );
        }
        final mode = params['mode']?.toString() ?? 'universal';
        final rows = modeActionsByMode[mode] ?? _defaultModeActions;
        return <String, dynamic>{
          'mode': mode,
          'actions': rows
              .map((row) => Map<String, dynamic>.from(row))
              .toList(growable: false),
        };
      case 'prism.usage.get':
        if (usageError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5001,
            message: usageError!,
          );
        }
        return <String, dynamic>{
          'available': false,
          'scope': 'profile',
          'source': 'profile_store',
          'sessions': 0,
          'requests': 0,
          'input_tokens': 0,
          'output_tokens': 0,
          'total_tokens': 0,
          'estimated_cost_usd': 0.0,
          'cost_status': 'unknown',
          'reason': 'no_usage',
          'models': const <Map<String, dynamic>>[],
          ...?usageReport,
        };
      case 'prism.usage.prices.get':
        usagePricesGetCalls += 1;
        if (usagePricesError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5001,
            message: usagePricesError!,
          );
        }
        return <String, dynamic>{
          'prices': _usagePricesState
              .map((row) => Map<String, dynamic>.from(row))
              .toList(growable: false),
        };
      case 'prism.usage.prices.set':
        if (usagePricesSetGates.isNotEmpty) {
          await usagePricesSetGates.removeAt(0).future;
        }
        usagePricesSetCalls.add(Map<String, dynamic>.from(params));
        if (usagePricesSetError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5007,
            message: usagePricesSetError!,
          );
        }
        final prices = params['prices'];
        _usagePricesState
          ..clear()
          ..addAll(
            prices is List
                ? <Map<String, dynamic>>[
                    for (final row in prices)
                      if (row is Map) Map<String, dynamic>.from(row),
                  ]
                : const <Map<String, dynamic>>[],
          );
        return <String, dynamic>{
          'prices': _usagePricesState
              .map((row) => Map<String, dynamic>.from(row))
              .toList(growable: false),
        };
      case 'prism.usage.snapshot':
        usageSnapshotCalls.add(Map<String, dynamic>.from(params));
        if (usageSnapshotError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5004,
            message: usageSnapshotError!,
          );
        }
        if (usageSnapshot != null) {
          return <String, dynamic>{
            ...const <String, dynamic>{
              'source': 'local_runtime',
              'scope': 'session',
              'available': false,
              'model': '',
              'input_tokens': 0,
              'output_tokens': 0,
              'cache_read_tokens': 0,
              'cache_write_tokens': 0,
              'reasoning_tokens': 0,
              'prompt_tokens': 0,
              'completion_tokens': 0,
              'total_tokens': 0,
              'api_calls': 0,
              'estimated_cost_usd': 0.0,
              'cost_status': '',
              'cost_source': '',
            },
            ...usageSnapshot!,
          };
        }
        return <String, dynamic>{
          'source': 'local_runtime',
          'scope': 'session',
          'available': false,
          'model': effectiveModel,
          'input_tokens': 0,
          'output_tokens': 0,
          'cache_read_tokens': 0,
          'cache_write_tokens': 0,
          'reasoning_tokens': 0,
          'prompt_tokens': 0,
          'completion_tokens': 0,
          'total_tokens': 0,
          'api_calls': 0,
          'estimated_cost_usd': 0.0,
          'cost_status': '',
          'cost_source': '',
        };
      case 'prism.diagnostics.errors':
        diagnosticsPeriodCalls.add(Map<String, dynamic>.from(params));
        if (diagnosticsMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.diagnostics.errors',
          );
        }
        if (diagnosticsError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5001,
            message: diagnosticsError!,
          );
        }
        final period = params['period']?.toString() ?? 'all';
        final nowSeconds = DateTime.now().millisecondsSinceEpoch / 1000.0;
        final cutoff = switch (period) {
          'day' => nowSeconds - 86400,
          'week' => nowSeconds - 7 * 86400,
          _ => null,
        };
        final rows =
            diagnosticsErrors
                .where((row) {
                  if (cutoff == null) {
                    return true;
                  }
                  final raw = row['time'];
                  final seconds = raw is num
                      ? raw.toDouble()
                      : double.tryParse(raw?.toString() ?? '') ?? 0;
                  return seconds >= cutoff;
                })
                .map((row) => Map<String, dynamic>.from(row))
                .toList()
              ..sort((left, right) {
                final leftTime = left['time'] is num
                    ? (left['time'] as num).toDouble()
                    : 0.0;
                final rightTime = right['time'] is num
                    ? (right['time'] as num).toDouble()
                    : 0.0;
                return rightTime.compareTo(leftTime);
              });
        return <String, dynamic>{
          'period': period,
          'count': rows.length,
          'errors': rows,
        };
      case 'prism.diagnostics.check':
        diagnosticsCheckCalls++;
        if (diagnosticsCheckMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.diagnostics.check',
          );
        }
        if (diagnosticsCheckError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5001,
            message: diagnosticsCheckError!,
          );
        }
        return Map<String, dynamic>.from(
          diagnosticsCheck ?? _defaultDiagnosticsCheck(),
        );
      case 'prism.rpc.list':
        if (rpcError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5001,
            message: rpcError!,
          );
        }
        final methods = rpcMethods ?? _defaultRpcMethods;
        return <String, dynamic>{'methods': methods, 'count': methods.length};
      case 'tools.list':
        return <String, dynamic>{
          'toolsets': [
            for (final row in _toolsetState)
              <String, dynamic>{
                ...row,
                'enabled': row['enabled'] != false,
                'tool_count':
                    row['tool_count'] ??
                    (row['tools'] is List ? (row['tools'] as List).length : 0),
                'tools': row['tools'] ?? const <String>[],
              },
          ],
        };
      case 'tools.configure':
        toolsConfigureCalls.add(Map<String, dynamic>.from(params));
        final names = (params['names'] as List? ?? const <Object>[])
            .map((value) => value.toString())
            .toSet();
        final enabled = params['action'] == 'enable';
        for (final row in _toolsetState) {
          if (names.contains(row['name']?.toString())) {
            row['enabled'] = enabled;
          }
        }
        return <String, dynamic>{
          'changed': names.toList(),
          'enabled_toolsets': [
            for (final row in _toolsetState)
              if (row['enabled'] != false) row['name'],
          ],
        };
      case 'prism.provider.save_key':
        final providerId = params['provider']?.toString() ?? effectiveProvider;
        final apiKey = params['api_key']?.toString() ?? '';
        saveKeyCalls.add(<String, dynamic>{
          'provider': providerId,
          // The test key is the literal [REDACTED]; never a real secret.
          'api_key': apiKey,
        });
        providerAuthenticated = true;
        _keyHints[providerId] = _maskKey(apiKey);
        _selectedProvider = providerId;
        if ((params['model']?.toString() ?? '').isNotEmpty) {
          _selectedModel = params['model']?.toString();
        } else if (_selectedModel == null && modelIds.isNotEmpty) {
          _selectedModel = modelIds.first;
        }
        return <String, dynamic>{
          'saved': true,
          'provider': _providerRow(providerId),
          'route': _routePayload(),
        };
      case 'prism.provider.check':
        final providerId = params['provider']?.toString() ?? effectiveProvider;
        checkKeyCalls.add(<String, dynamic>{'provider': providerId});
        final row = _providerRow(providerId);
        if (row['can_check'] != true) {
          return <String, dynamic>{
            'provider': providerId,
            'status': 'unsupported',
            'models': 0,
          };
        }
        if (row['authenticated'] != true) {
          return <String, dynamic>{
            'provider': providerId,
            'status': 'no_key',
            'models': 0,
          };
        }
        return <String, dynamic>{
          'provider': providerId,
          'status': providerCheckStatus,
          'models': providerCheckStatus == 'ok' ? modelIds.length : 0,
        };
      case 'config.set':
        reasoningSetCalls.add(Map<String, dynamic>.from(params));
        if (configSetError != null && params['key'] == 'reasoning') {
          throw GatewayRpcException(
            method: method,
            code: 5007,
            message: configSetError!,
          );
        }
        final value = params['value']?.toString() ?? '';
        if (params['key'] == 'reasoning') {
          _effectiveReasoningLevel = value;
        }
        return <String, dynamic>{'key': params['key'], 'value': value};
      case 'prism.search.messages':
        searchCalls.add(Map<String, dynamic>.from(params));
        if (searchGate != null) {
          await searchGate;
        }
        if (searchMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.search.messages',
          );
        }
        if (searchError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5007,
            message: searchError!,
          );
        }
        final query = params['query']?.toString().trim() ?? '';
        final rows =
            searchResultsByQuery[query] ??
            (searchResultsByQuery.isEmpty ? searchResults : const []);
        return <String, dynamic>{
          'query': query,
          'limit': params['limit'] ?? 50,
          'count': rows.length,
          'has_more': false,
          'results': rows
              .map((row) => Map<String, dynamic>.from(row))
              .toList(growable: false),
        };
      case 'prism.search.sessions':
        sessionSearchCalls.add(Map<String, dynamic>.from(params));
        if (sessionSearchMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.search.sessions',
          );
        }
        final titleQuery = params['query']?.toString().trim() ?? '';
        // Same rule as the core: Unicode case-folded substring, ё == е.
        String fold(String value) =>
            value.toLowerCase().replaceAll('ё', 'е');
        final needle = fold(titleQuery);
        final titleRows = <Map<String, dynamic>>[
          // `sessionSearchRows` lets a test answer with chats the sidebar has
          // NOT loaded — the report's case, where only the core knows the chat.
          for (final row in <Map<String, dynamic>>[
            ...sessionRows,
            ...sessionSearchRows,
          ])
            if (needle.isNotEmpty &&
                fold(row['title']?.toString() ?? '').contains(needle) &&
                !(row['archived'] == true || row['archived'] == 1))
              <String, dynamic>{
                'session_id': row['id'],
                'title': row['title'] ?? '',
                'last_active': row['last_active'] ?? row['started_at'] ?? 0,
                'source': row['source'] ?? '',
              },
        ];
        return <String, dynamic>{
          'query': titleQuery,
          'limit': params['limit'] ?? 50,
          'count': titleRows.length,
          'has_more': false,
          'results': titleRows,
        };
      case 'session.list':
        sessionListCalls++;
        if (sessionListGate != null) {
          await sessionListGate;
        }
        if (sessionListMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: session.list',
          );
        }
        if (sessionListError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5006,
            message: sessionListError!,
          );
        }
        return <String, dynamic>{
          'sessions': _sessionRows
              .map((row) => Map<String, dynamic>.from(row))
              .toList(growable: false),
        };
      case 'session.resume':
        resumeCalls.add(Map<String, dynamic>.from(params));
        if (resumeGate != null) {
          await resumeGate;
        }
        final storedId = params['session_id']?.toString() ?? '';
        final row = _sessionRow(storedId);
        if (row == null) {
          throw GatewayRpcException(
            method: method,
            code: 4007,
            message: 'session not found',
          );
        }
        final runtime = _runtimeByStored.putIfAbsent(
          storedId,
          () => 'runtime-$storedId',
        );
        final messages = _sessionHistories[storedId] ?? const [];
        return <String, dynamic>{
          'session_id': runtime,
          'resumed': storedId,
          'session_key': storedId,
          'message_count': messages.length,
          'messages': messages
              .map((message) => Map<String, dynamic>.from(message))
              .toList(growable: false),
          'info': <String, dynamic>{'model': effectiveModel},
          'status': 'idle',
        };
      case 'session.history':
        historyCalls.add(Map<String, dynamic>.from(params));
        final runtime = params['session_id']?.toString() ?? '';
        final stored = _storedForRuntime(runtime);
        if (stored == null) {
          throw GatewayRpcException(
            method: method,
            code: 4007,
            message: 'live session not found',
          );
        }
        final messages = _sessionHistories[stored] ?? const [];
        return <String, dynamic>{
          'count': messages.length,
          'messages': messages
              .map((message) => Map<String, dynamic>.from(message))
              .toList(growable: false),
        };
      case 'session.close':
        closeCalls.add(Map<String, dynamic>.from(params));
        final runtime = params['session_id']?.toString() ?? '';
        _runtimeByStored.removeWhere((_, value) => value == runtime);
        return <String, dynamic>{'closed': true};
      case 'session.delete':
        deleteCalls.add(Map<String, dynamic>.from(params));
        final target = params['session_id']?.toString() ?? '';
        if (_runtimeByStored.containsKey(target)) {
          throw GatewayRpcException(
            method: method,
            code: 4023,
            message: 'cannot delete an active session',
          );
        }
        final index = _sessionRows.indexWhere(
          (row) => row['id']?.toString() == target,
        );
        if (index < 0) {
          throw GatewayRpcException(
            method: method,
            code: 4007,
            message: 'session not found',
          );
        }
        _sessionRows.removeAt(index);
        _sessionHistories.remove(target);
        return <String, dynamic>{'deleted': target};
      case 'session.title':
      case 'prism.session.title':
        titleCalls.add(<String, dynamic>{'method': method, ...params});
        var target = params['session_id']?.toString() ?? '';
        if (method == 'session.title') {
          target = _storedForRuntime(target) ?? target;
        }
        final row = _sessionRow(target);
        if (row == null) {
          throw GatewayRpcException(
            method: method,
            code: 4002,
            message: 'stored session not found',
          );
        }
        final title = params['title']?.toString() ?? '';
        if (title.trim().isEmpty) {
          throw GatewayRpcException(
            method: method,
            code: 4002,
            message: 'title must be a non-empty string',
          );
        }
        row['title'] = title.trim();
        return <String, dynamic>{'title': title.trim(), 'session_key': target};
      case 'session.create':
        createCalls++;
        final title = params['title']?.toString() ?? '';
        createdTitles.add(title);
        final stored = 'stored-$createCalls';
        final runtime = 'runtime-$createCalls';
        _runtimeByStored[stored] = runtime;
        if (sessionCreateAddsRow) {
          final now = DateTime.now().millisecondsSinceEpoch / 1000.0;
          _sessionRows.insert(0, <String, dynamic>{
            'id': stored,
            'title': title.trim(),
            'preview': '',
            'started_at': now,
            'last_active': now,
            'message_count': 1,
            'source': 'prism',
          });
          _sessionHistories.putIfAbsent(stored, () => <Map<String, dynamic>>[]);
        }
        return <String, dynamic>{
          'session_id': runtime,
          'stored_session_id': stored,
          'info': <String, dynamic>{'model': effectiveModel},
        };
      case 'session.interrupt':
        interruptCalls.add(Map<String, dynamic>.from(params));
        if (cancelCompletesExecution) {
          _executeStatus = 'cancelled';
          _executeAnswer = '';
          if (_executeGate != null && !_executeGate!.isCompleted) {
            _executeGate!.complete();
          }
        }
        return <String, dynamic>{'status': 'interrupted', 'interrupted': true};
      case 'prism.execute':
        executeCalls++;
        executeParams.add(Map<String, dynamic>.from(params));
        final unknownKeys =
            params.keys
                .where((key) => !_prismExecuteParamKeys.contains(key))
                .toList()
              ..sort();
        if (unknownKeys.isNotEmpty) {
          throw GatewayRpcException(
            method: method,
            code: 4000,
            message:
                'invalid params for prism.execute: ${unknownKeys.first}: '
                'Extra inputs are not permitted',
          );
        }
        if (prismExecuteMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: prism.execute',
          );
        }
        final executionId = params['execution_id'];
        final runtimeId = params['runtime_session_id'];
        if (providerMissing ||
            (providerMissingOnce && !_providerFailureEmitted)) {
          _providerFailureEmitted = true;
          final event = GatewayEvent(
            type: 'error',
            sessionId: runtimeId is String ? runtimeId : '',
            payload: <String, dynamic>{
              'message':
                  'Hermes is not connected to any AI provider yet. '
                  'Add an API key with `hermes auth add <provider>`.',
            },
            params: const <String, dynamic>{},
          );
          if (!_events.isClosed) {
            _events.add(event);
          }
          return <String, dynamic>{
            'status': 'error',
            'final_answer': '',
            'errors': <String>['provider_error'],
          };
        }
        if (executionId is String && runtimeId is String) {
          if (emitInitialDelta) {
            _emitDelta(executionId, runtimeId, 'Ответ ');
          }
          if (holdExecute) {
            _executeGate = Completer<void>();
            await _executeGate!.future;
            if (_executeStatus != 'cancelled' && _releaseEmitsTail) {
              _emitDelta(executionId, runtimeId, 'ядра');
            }
          }
        }
        return <String, dynamic>{
          'status': _executeStatus,
          'final_answer': _executeAnswer,
          'errors': <String>[],
        };
      case 'skills.manage':
        skillCalls.add(Map<String, dynamic>.from(params));
        if (skillsMissing) {
          throw GatewayRpcException(
            method: method,
            code: -32601,
            message: 'unknown method: skills.manage',
          );
        }
        if (skillsError != null) {
          throw GatewayRpcException(
            method: method,
            code: 5001,
            message: skillsError!,
          );
        }
        final action = params['action']?.toString() ?? 'list';
        if (action == 'catalog') {
          return <String, dynamic>{
            'catalog': skillRows,
            'count': skillRows.length,
            'can_toggle': false,
          };
        }
        if (action == 'read') {
          final name = params['name']?.toString() ?? '';
          Map<String, dynamic>? row;
          for (final entry in skillRows) {
            if (entry['name'] == name) {
              row = entry;
              break;
            }
          }
          if (row == null) {
            throw GatewayRpcException(
              method: method,
              code: 4044,
              message: 'unknown skill: $name',
            );
          }
          return <String, dynamic>{
            ...row,
            'content': skillBodies[name] ?? '',
            'path': '/tmp/prism-agent-test/skills/$name/SKILL.md',
          };
        }
        throw GatewayRpcException(
          method: method,
          code: 4000,
          message: 'unknown skills action: $action',
        );
      default:
        throw GatewayRpcException(
          method: method,
          code: -32601,
          message: 'unknown method: $method',
        );
    }
  }

  Map<String, dynamic> _modeDefaultModelsPayload() {
    return <String, dynamic>{
      for (final entry in _modeDefaultModels.entries)
        entry.key: Map<String, dynamic>.from(entry.value),
    };
  }

  Map<String, dynamic> _defaultDiagnosticsCheck() {
    final keyed = providerAuthenticated;
    return <String, dynamic>{
      'checked_at': DateTime.now().millisecondsSinceEpoch / 1000.0,
      'ok': keyed,
      'passed': keyed ? 3 : 2,
      'total': 3,
      'items': <Map<String, dynamic>>[
        <String, dynamic>{
          'id': 'core',
          'title': 'Prism Core',
          'ok': true,
          'detail': 'Core отвечает, версия $coreVersion.',
        },
        <String, dynamic>{
          'id': 'data_folder',
          'title': 'Папка данных',
          'ok': true,
          'detail': profileHome,
        },
        <String, dynamic>{
          'id': 'provider_key',
          'title': 'Ключ активного провайдера',
          'ok': keyed,
          'detail': keyed
              ? 'Ключ провайдера Test сохранён.'
              : 'Для провайдера Test нет сохранённого ключа.',
        },
      ],
    };
  }

  Map<String, dynamic> _routePayload() {
    final catalog = _catalog;
    final row = _providerRow(effectiveProvider);
    return <String, dynamic>{
      'provider': effectiveProvider,
      if (providerRows.isNotEmpty) 'provider_label': row['label'],
      'model': effectiveModel,
      'model_label': effectiveModelLabel,
      if (modelIds.isNotEmpty || modelCount != null) 'models': catalog,
      if (modelIds.isNotEmpty || modelCount != null)
        'model_count': modelIds.isNotEmpty ? catalog.length : modelCount,
      'authenticated': providerAuthenticated,
      'authenticated_reported': true,
      'key_hint':
          _keyHints[effectiveProvider] ?? row['key_hint']?.toString() ?? '',
      'can_save_key': row['can_save_key'] == true,
      'can_check': row['can_check'] == true,
      'source': 'selected',
      'reasoning_level': effectiveReasoningLevel,
    };
  }

  List<Map<String, dynamic>> _providerPayload() {
    if (providersEmpty) {
      return <Map<String, dynamic>>[];
    }
    final rows = providerRows.isEmpty
        ? <Map<String, dynamic>>[
            <String, dynamic>{'id': provider, 'label': 'Test'},
          ]
        : providerRows;
    final result = <Map<String, dynamic>>[
      for (final row in rows)
        _providerRowFrom(row['id']?.toString() ?? provider, row),
    ];
    if (!result.any((row) => row['id'] == effectiveProvider)) {
      result.add(_providerRow(effectiveProvider));
    }
    return result;
  }

  Map<String, dynamic>? _sessionRow(String id) {
    for (final row in _sessionRows) {
      if (row['id']?.toString() == id) {
        return row;
      }
    }
    return null;
  }

  String? _storedForRuntime(String runtime) {
    for (final entry in _runtimeByStored.entries) {
      if (entry.value == runtime) {
        return entry.key;
      }
    }
    return null;
  }

  Map<String, dynamic> _providerRow(String id) {
    for (final row in providerRows) {
      if (row['id']?.toString() == id) {
        return _providerRowFrom(id, row);
      }
    }
    return _providerRowFrom(id, const <String, dynamic>{});
  }

  Map<String, dynamic> _providerRowFrom(String id, Map<String, dynamic> row) {
    final isCurrent = id == effectiveProvider;
    return <String, dynamic>{
      'id': id,
      'label': row['label']?.toString() ?? (id == provider ? 'Test' : id),
      'authenticated': isCurrent
          ? providerAuthenticated
          : row['authenticated'] == true,
      'key_hint': _keyHints[id] ?? row['key_hint']?.toString() ?? '',
      'can_save_key': row['can_save_key'] != false,
      'can_check': row['can_check'] == true,
    };
  }

  static String _maskKey(String value) {
    final text = value.trim();
    if (text.isEmpty) {
      return '';
    }
    if (text.length < 8) {
      return '••••';
    }
    return '•••• ${text.substring(text.length - 4)}';
  }

  Map<String, dynamic> _autoApprovePayload() {
    return <String, dynamic>{
      'auto_approve_all': autoApproveEnabled,
      'auto_approve_irreversible': autoApproveIrreversible,
      'enabled': autoApproveEnabled,
      'irreversible': autoApproveIrreversible,
      'scope': 'all_actions',
    };
  }

  @override
  bool respond(String requestId, Map<String, dynamic> result) {
    serverResponses.add((requestId: requestId, result: result));
    _pendingApprovalIds.remove(requestId.replaceFirst('srq-', ''));
    return true;
  }

  /// Delivers one approval the way the gateway does: a server→client
  /// `approval` request with a string id. `mirrorEvent` also sends the
  /// `prism.approval.request` notification so the de-duplication path can be
  /// exercised without a second card.
  void emitApprovalRequest({
    String? requestId,
    String? serverRequestId,
    String sessionId = 'runtime-1',
    String command = 'Prism action: write_file\nRedacted arguments: {}',
    String description = 'This call may change files. Review the action.',
    String? toolName = 'write_workspace_file',
    List<String> choices = const <String>['once', 'deny'],
    num timeoutSeconds = 180,
    bool legacyFrame = true,
    bool mirrorEvent = false,
  }) {
    final id = requestId ?? 'req-${++_approvalSequence}';
    _pendingApprovalIds.add(id);
    final payload = <String, dynamic>{
      'session_id': sessionId,
      'request_id': id,
      'command': command,
      'description': description,
      'choices': choices,
      'allow_session': choices.contains('session'),
      'allow_permanent': choices.contains('always'),
      'tool_name': toolName,
      'timeout_seconds': timeoutSeconds,
    };
    if (mirrorEvent) {
      emitEvent(
        GatewayEvent(
          type: 'prism.approval.request',
          sessionId: sessionId,
          payload: payload,
          params: payload,
        ),
      );
    }
    if (legacyFrame) {
      emitEvent(
        GatewayEvent(
          type: 'approval',
          sessionId: sessionId,
          payload: payload,
          params: payload,
          serverRequestId: serverRequestId ?? 'srq-$id',
        ),
      );
    }
  }

  void _emitDelta(String executionId, String runtimeId, String text) {
    if (_events.isClosed) {
      return;
    }
    _events.add(
      GatewayEvent(
        type: 'prism.execution.delta',
        sessionId: '',
        payload: <String, dynamic>{
          'execution_id': executionId,
          'runtime_session_id': runtimeId,
          'text': text,
          'done': false,
        },
        params: const <String, dynamic>{},
      ),
    );
  }

  /// Completes a held `prism.execute` with the chosen outcome. A test that
  /// wants to inspect an empty final answer turns off the tail delta that the
  /// normal streamed turn emits.
  void releaseExecute({
    String status = 'success',
    String answer = 'Ответ ядра',
    bool emitTailDelta = true,
  }) {
    _executeStatus = status;
    _executeAnswer = answer;
    _releaseEmitsTail = emitTailDelta;
    final gate = _executeGate;
    if (gate != null && !gate.isCompleted) {
      gate.complete();
    }
  }

  void emitEvent(GatewayEvent event) {
    if (!_events.isClosed) {
      _events.add(event);
    }
  }

  @override
  Future<void> close() async {
    if (closed) {
      return;
    }
    closed = true;
    _state = GatewayState.disconnected;
    if (!_states.isClosed) {
      _states.add(_state);
    }
    final gate = _executeGate;
    if (gate != null && !gate.isCompleted) {
      gate.complete();
    }
    await _states.close();
    await _events.close();
    await _logs.close();
  }
}
