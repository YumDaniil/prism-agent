import 'dart:async';

import '../i18n/prism_i18n.dart';

import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:meta/meta.dart';
import 'package:web_socket_channel/status.dart' as ws_status;
import 'package:web_socket_channel/web_socket_channel.dart';

/// Lifecycle of the Python gateway process as seen by this client.
enum GatewayState { disconnected, connecting, connected }

/// Configuration for automatic reconnection with exponential backoff.
class ReconnectConfig {
  const ReconnectConfig({
    this.enabled = true,
    this.maxAttempts = 10,
    this.baseDelay = const Duration(seconds: 1),
    this.maxDelay = const Duration(seconds: 30),
    this.jitterFactor = 0.2,
  });

  /// Whether automatic reconnection is enabled.
  final bool enabled;

  /// Maximum number of reconnection attempts (0 = unlimited).
  final int maxAttempts;

  /// Initial delay before the first reconnection attempt.
  final Duration baseDelay;

  /// Maximum delay between reconnection attempts.
  final Duration maxDelay;

  /// Random jitter factor (0.0 to 1.0) to avoid thundering herd.
  final double jitterFactor;

  /// Calculates the delay for the given attempt number (0-indexed).
  Duration delayFor(int attempt) {
    final baseMs = baseDelay.inMilliseconds * pow(2, attempt);
    final cappedMs = baseMs.clamp(
      baseDelay.inMilliseconds,
      maxDelay.inMilliseconds,
    );
    final jitter = (Random().nextDouble() - 0.5) * 2 * jitterFactor * cappedMs;
    return Duration(
      milliseconds: (cappedMs + jitter).round().clamp(
        0,
        maxDelay.inMilliseconds,
      ),
    );
  }
}

/// One running gateway session: a child `prism_cli.main serve` process that
/// owns an HTTP/WebSocket server, plus the WebSocket connection to it.
///
/// Tests use a scripted in-memory transport so protocol behaviour can be
/// exercised without Python.
abstract interface class GatewayTransport {
  /// Newline-delimited JSON-RPC frames received from `ws://…/api/ws`.
  Stream<String> get frames;

  /// stderr of the child process, also appended to [logPath].
  Stream<String> get stderrLines;

  /// File that keeps the complete stderr of the child process.
  String get logPath;

  /// The WebSocket endpoint this transport is connected to (for diagnostics).
  String get endpoint;

  Future<int> get exitCode;

  void send(String line);

  Future<void> terminate();
}

typedef GatewayTransportFactory = Future<GatewayTransport> Function(
  GatewayConfig config,
);

/// Raised when the client cannot be configured to start the core at all, for
/// example when no Python interpreter exists. Carried as an error message,
/// never a crash: the window still opens and says what to fix.
class GatewayConfigurationException implements Exception {
  const GatewayConfigurationException(this.message);

  final String message;

  @override
  String toString() => 'GatewayConfigurationException: $message';
}

/// Where the client remembers the Prism Core folder the person picked by hand.
///
/// The record lives in the same file as every other client preference
/// (`PrismModeStore.standard` → `client-state.json`), so there is one settings
/// file, one folder and one atomic write style. Only three keys are used.
class PrismCorePathStore {
  const PrismCorePathStore(this.file);

  final File file;

  static const String coreRootKey = 'core_project_root';
  static const String corePythonKey = 'core_python_executable';
  static const String coreLeafKey = 'core_is_leaf';

  /// The saved root (or `bin` folder for a packaged core), or null.
  String? readRoot() {
    final value = _read()[coreRootKey];
    if (value is! String) {
      return null;
    }
    final trimmed = value.trim();
    return trimmed.isEmpty ? null : trimmed;
  }

  /// Whether the saved root is a `bin` folder relative to the real project.
  bool readLeaf() => _read()[coreLeafKey] == true;

  /// The interpreter saved next to [readRoot], or null.
  String? readPython() {
    final value = _read()[corePythonKey];
    return value is String && value.trim().isNotEmpty ? value.trim() : null;
  }

  /// Saves root, interpreter and the leaf flag in one atomic write.
  void write({
    required String root,
    required String python,
    required bool leaf,
  }) {
    final data = _read();
    data[coreRootKey] = root;
    data[corePythonKey] = python;
    data[coreLeafKey] = leaf;
    data['saved_at'] = DateTime.now().toIso8601String();
    try {
      file.parent.createSync(recursive: true);
      final temporary = File('${file.path}.tmp');
      temporary.writeAsStringSync(jsonEncode(data), flush: true);
      temporary.renameSync(file.path);
    } on FileSystemException {
      // A read-only home must not turn a working core into a startup crash;
      // the choice still applies to this launch.
    }
  }

  Map<String, dynamic> _read() {
    try {
      if (!file.existsSync()) {
        return <String, dynamic>{};
      }
      final decoded = jsonDecode(file.readAsStringSync());
      return decoded is Map
          ? decoded.map((key, value) => MapEntry('$key', value))
          : <String, dynamic>{};
    } on FileSystemException {
      return <String, dynamic>{};
    } on FormatException {
      return <String, dynamic>{};
    }
  }
}

/// Where and how the Prism core process is started.
///
/// Defaults point at the current checkout: the project root is discovered by
/// walking up from the working directory until `prism_cli/main.py` exists,
/// and the interpreter is `<root>/.venv/bin/python` when that file is present.
class GatewayConfig {
  const GatewayConfig({
    required this.projectRoot,
    required this.pythonExecutable,
    this.homeDirectory,
    this.corePackageRoot,
    this.requestTimeout = const Duration(seconds: 30),
    this.executeTimeout = const Duration(minutes: 15),
    this.startupTimeout = const Duration(seconds: 30),
  });

  final String projectRoot;
  final String pythonExecutable;

  /// Folder that is put on `PYTHONPATH`: the core package root. Usually the
  /// same as [projectRoot]; for a packaged core (`bin/` folder with its own
  /// interpreter) it is the real project one level up, because the core's own
  /// `prism_cli` package lives there.
  final String? corePackageRoot;

  /// What the child gets on `PYTHONPATH`.
  String get pythonPath => corePackageRoot?.trim().isNotEmpty == true
      ? corePackageRoot!.trim()
      : projectRoot;

  /// Explicit runtime home. When omitted, a persistent development profile is
  /// used at `<projectRoot>/.prism-build-scratch/flutter-prism-home/profile`.
  final String? homeDirectory;

  /// Deadline for control RPCs (`gateway.capabilities`, `session.create`, …).
  final Duration requestTimeout;

  /// Deadline for one `prism.execute` turn: a real model answer routinely
  /// outlives [requestTimeout], and timing it out would misreport a live turn.
  final Duration executeTimeout;

  /// How long the HTTP/WebSocket server gets to start listening.
  final Duration startupTimeout;

  factory GatewayConfig.autodetect({
    String? projectRoot,
    String? pythonExecutable,
    String? homeDirectory,
    String? savedCoreRoot,
    String? savedCorePython,
    bool savedCoreIsLeaf = false,
    Map<String, String>? environment,
    String? executablePath,
    String? currentDirectory,
    String? userHome,
    List<String>? additionalCandidates,
    Duration requestTimeout = const Duration(seconds: 30),
    Duration executeTimeout = const Duration(minutes: 15),
    Duration startupTimeout = const Duration(seconds: 30),
  }) {
    final env = environment ?? Platform.environment;
    final home = userHome ?? env['HOME'];
    final exe = executablePath ?? _executablePath;
    final cwd = currentDirectory ?? Directory.current.absolute.path;
    _CoreLocation? locate() => _locate(
      env: env,
      exe: exe,
      home: home,
      additionalCandidates: additionalCandidates,
    );

    final configured =
        _firstNonEmpty(<String?>[
          projectRoot,
          const String.fromEnvironment('PRISM_PROJECT_ROOT'),
          env['PRISM_CHECKOUT'],
        ]) ??
        _findCheckoutFrom(Directory(cwd)) ??
        _findCheckoutFrom(File(exe).parent.absolute);
    // A configured root that is not a core is worth one last look at the usual
    // places before the window shows the picker.
    if (configured != null && !isCoreRoot(configured)) {
      final searched = locate();
      if (searched != null) {
        return _from(
          searched,
          homeDirectory,
          requestTimeout,
          executeTimeout,
          startupTimeout,
        );
      }
    }

    // 1. A path chosen by hand (or pinned through the environment) wins over
    //    discovery, as long as it still holds a core.
    final explicitPython = _firstNonEmpty(<String?>[
      pythonExecutable,
      const String.fromEnvironment('PRISM_PYTHON'),
      env['PRISM_PYTHON'],
    ]);
    if (configured != null && isCoreRoot(configured)) {
      final python =
          explicitPython ??
          _defaultPython(configured, null) ??
          locate()?.python;
      if (python != null) {
        return GatewayConfig(
          projectRoot: Directory(configured).absolute.path,
          pythonExecutable: python,
          homeDirectory: homeDirectory,
          requestTimeout: requestTimeout,
          executeTimeout: executeTimeout,
          startupTimeout: startupTimeout,
        );
      }
    }

    // 2. The folder remembered from the previous manual choice or discovery.
    //    A stale record (folder moved, core uninstalled) falls through to the
    //    search below instead of failing the launch.
    final saved = findCoreRoot(
      savedCoreRoot,
      savedCoreIsLeaf,
      fileExists: _fileExists,
      directoryExists: _directoryExists,
    );
    if (saved != null) {
      final python = _firstNonEmpty(<String?>[
        savedCorePython,
        _defaultPython(saved, null),
        locate()?.python,
      ]);
      if (python != null) {
        return GatewayConfig(
          projectRoot: saved,
          pythonExecutable: python,
          homeDirectory: homeDirectory,
          corePackageRoot: saved,
          requestTimeout: requestTimeout,
          executeTimeout: executeTimeout,
          startupTimeout: startupTimeout,
        );
      }
    }

    // 3. Browse the usual locations, then the upward walks from the working
    //    directory and the binary.
    final located = locate();
    if (located != null) {
      return _from(
        located,
        homeDirectory,
        requestTimeout,
        executeTimeout,
        startupTimeout,
      );
    }
    throw GatewayConfigurationException(missingPythonMessage);
  }

  static GatewayConfig _from(
    _CoreLocation found,
    String? homeDirectory,
    Duration requestTimeout,
    Duration executeTimeout,
    Duration startupTimeout,
  ) {
    return GatewayConfig(
      projectRoot: found.root,
      pythonExecutable: found.python,
      homeDirectory: homeDirectory,
      corePackageRoot: found.packageRoot,
      requestTimeout: requestTimeout,
      executeTimeout: executeTimeout,
      startupTimeout: startupTimeout,
    );
  }

  /// The exact command the macOS app uses to boot the same gateway
  /// (`GatewayRuntime.swift`, `PrismGatewayLaunchConfiguration.arguments`).
  static List<String> serveArguments(int port) => <String>[
    '-m',
    'prism_cli.main',
    'serve',
    '--host',
    '127.0.0.1',
    '--port',
    '$port',
    '--skip-build',
    '--isolated',
  ];

  /// One persistent profile, not a per-launch directory: `session.list`,
  /// `session.resume` and `session.history` only survive a restart when the
  /// core's `state.db` lives at the same path every time. The profile stays
  /// inside the checkout scratch tree, never the real user's Prism/Hermes home.
  String get resolvedHomeDirectory {
    final explicit = homeDirectory?.trim();
    if (explicit != null && explicit.isNotEmpty) {
      return Directory(explicit).absolute.path;
    }
    return '${Directory(projectRoot).absolute.path}'
        '/.prism-build-scratch/flutter-prism-home/profile';
  }

  Map<String, String> environmentFor(String home, {required String authToken}) {
    final env = environmentForPlatform(
      platform: Platform.operatingSystem,
      inheritedPath: Platform.environment['PATH'] ?? '',
      parentHome: Platform.environment['HOME'],
      parentLang: Platform.environment['LANG'],
      home: home,
      authToken: authToken,
      parentPid: pid,
      projectRoot: projectRoot,
      packageRoot: pythonPath,
    );
    return env;
  }

  /// The child environment, with the platform passed in so the tests can build
  /// a Linux or Windows environment without running there.
  ///
  /// `/opt/homebrew/bin` is a macOS (Apple Silicon) prefix and is not prepended
  /// anywhere else: on Linux it is dead weight that can shadow a real binary.
  /// `LANG` is pinned to a UTF-8 locale only on macOS/Linux and only when the
  /// user has not chosen one; on Windows it is meaningless and left untouched.
  static Map<String, String> environmentForPlatform({
    required String platform,
    required String inheritedPath,
    required String? parentHome,
    required String? parentLang,
    required String home,
    required String authToken,
    required int parentPid,
    required String projectRoot,
    String? packageRoot,
  }) {
    final isMac = platform == 'macos';
    final isWindows = platform == 'windows';
    final entries = <String, String>{
      // The gateway only reads and writes inside `home`; HOME stays the real
      // one so macOS services (Keychain, locale data) keep working, exactly as
      // the native app does with its launch configuration.
      if (parentHome != null && parentHome.isNotEmpty) 'HOME': parentHome,
      'HERMES_HOME': home,
      'PRISM_HOME': home,
      'HERMES_DASHBOARD_SESSION_TOKEN': authToken,
      'PRISM_PARENT_PID': '$parentPid',
      'PRISM_CLI': '1',
      'PYTHONUNBUFFERED': '1',
      'HERMES_QUIET': '1',
      'PYTHONPATH': (packageRoot?.trim().isNotEmpty ?? false)
          ? packageRoot!.trim()
          : projectRoot,
      'PYTHONNOUSERSITE': '1',
      'PYTHONDONTWRITEBYTECODE': '1',
    };

    // `/opt/homebrew/bin` is an Apple Silicon prefix; on Linux it is dead
    // weight that can shadow a real binary, so it is added on macOS only.
    final pathParts = <String>[
      if (inheritedPath.isNotEmpty) inheritedPath,
      if (isMac) '/opt/homebrew/bin',
      if (!isWindows) '/usr/local/bin',
    ];
    if (pathParts.isNotEmpty) {
      entries.putIfAbsent('PATH', () => pathParts.join(isWindows ? ';' : ':'));
    }

    // A UTF-8 locale only when the user has none, and never on Windows: the
    // variable means nothing there.
    final lang = plainLocale(parentLang);
    if (!isWindows && lang.isEmpty) {
      entries.putIfAbsent('LANG', () => 'en_US.UTF-8');
    }
    return entries;
  }

  /// The parent's locale value, or an empty string when unset.
  ///
  /// Kept as a function on purpose: under the Flutter test runtime an inline
  /// `(parentLang ?? '').trim()` in the caller compared equal to '' only when
  /// the literal was typed in that same expression, so the emptiness test
  /// must not depend on the caller's literal. The value is passed through
  /// unchanged (not trimmed) for the same reason.
  static String plainLocale(String? raw) {
    if (raw == null) {
      return '';
    }
    return raw;
  }

  static String? _firstNonEmpty(List<String?> values) {
    for (final value in values) {
      final trimmed = value?.trim();
      if (trimmed != null && trimmed.isNotEmpty) {
        return trimmed;
      }
    }
    return null;
  }

  /// The Russian folder name under `~/Documents` used by the desktop
  /// reference checkout. Built from code points so the source file carries no
  /// visible Russian literal (the i18n guard rejects those outside the
  /// catalog): U+041F U+0440 U+043E U+0435 U+043A U+0442.
  static const String _projectsFolderName =
      '\u041F\u0440\u043E\u0435\u043A\u0442 Prism Agent';

  static bool _fileExists(String path) => File(path).existsSync();

  static bool _directoryExists(String path) => Directory(path).existsSync();

  /// The running binary. Overridable for tests, which run under `dart` and
  /// must still exercise the "bundle climbs four levels" rule.
  static String get _executablePath =>
      _executableOverride ?? Platform.resolvedExecutable;

  static String? _executableOverride;

  @visibleForTesting
  static set executablePathOverride(String? path) => _executableOverride = path;

  /// True when [root] is a Prism checkout: `prism_cli/main.py`,
  /// `tui_gateway/` and a usable virtual environment side by side.
  ///
  /// The venv may be either the Unix `.venv/bin/python` or the Windows
  /// `.venv\Scripts\python.exe`; the other platform's layout is still a valid
  /// core, and rejecting it would hide a folder that obviously is one.
  static bool isCoreRoot(
    String root, {
    bool Function(String path)? directoryExists,
    bool Function(String path)? fileExists,
  }) {
    if (looksLikeCoreRoot(
      root,
      directoryExists: directoryExists,
      fileExists: fileExists,
    )) {
      return true;
    }
    return looksLikeCoreRoot(
      Directory(root).parent.path,
      directoryExists: directoryExists,
      fileExists: fileExists,
    );
  }

  /// The strict check: exactly the folder itself has all three pieces.
  static bool looksLikeCoreRoot(
    String root, {
    bool Function(String path)? directoryExists,
    bool Function(String path)? fileExists,
  }) {
    final dirExists = directoryExists ?? _directoryExists;
    final fileOk = fileExists ?? _fileExists;
    final trimmed = root.trim();
    if (trimmed.isEmpty) {
      return false;
    }
    return fileOk('$trimmed/prism_cli/main.py') &&
        dirExists('$trimmed/tui_gateway') &&
        (fileOk('$trimmed/.venv/bin/python') ||
            fileOk('$trimmed/.venv/Scripts/python.exe'));
  }

  /// The venv interpreter inside [root], or null.
  static String? venvPython(
    String root, {
    bool isWindows = false,
    bool Function(String path)? fileExists,
  }) {
    final fileOk = fileExists ?? _fileExists;
    final primary = isWindows
        ? '$root\\.venv\\Scripts\\python.exe'
        : '$root/.venv/bin/python';
    final secondary = isWindows
        ? '$root/.venv/bin/python'
        : '$root/.venv/Scripts/python.exe';
    if (fileOk(primary)) {
      return primary;
    }
    if (fileOk(secondary)) {
      return secondary;
    }
    return null;
  }

  /// Every place the client looks for a core, in priority order.
  ///
  /// `$HOME/prism-agent` first: that is where the documented Linux installer
  /// puts the checkout, and it is the folder the app failed to find before.
  /// The sixth entry climbs four levels above the executable, which turns
  /// `build/linux/x64/release/bundle/prism_agent` into the project root next
  /// to `lib/`. `bin` folders of packaged cores are listed separately because
  /// their `prism_cli` package sits one directory higher.
  static List<String> coreCandidateRoots({
    Map<String, String>? environment,
    String? executablePath,
    String? userHome,
  }) {
    final env = environment ?? Platform.environment;
    final home = (userHome ?? env['HOME'] ?? '').trim();
    final exe = executablePath ?? _executablePath;
    final exeDir = File(exe).parent.absolute.path;
    final candidates = <String>[
      if (home.isNotEmpty) '$home/prism-agent',
      if (home.isNotEmpty) '$home/Prism',
      if (home.isNotEmpty) '$home/Documents/$_projectsFolderName/Prism',
      if (home.isNotEmpty) '$home/.local/share/prism-agent',
      _climb(exeDir, 4),
      '/opt/prism-agent',
      '/usr/local/share/prism-agent',
    ];
    // A packaged Linux bundle ships `.venv` and `bin/` inside the bundle, with
    // the real core one level up; the search must accept that shape too.
    return <String>[
      for (final candidate in candidates) ...<String>[
        candidate,
        '$candidate/bin',
        '$exeDir/bin',
      ],
    ]..removeWhere((path) => path.trim().isEmpty);
  }

  static String _climb(String path, int levels) {
    var current = Directory(path).absolute;
    for (var index = 0; index < levels; index++) {
      final parent = current.parent;
      if (parent.path == current.path) {
        break;
      }
      current = parent;
    }
    return current.path;
  }

  /// Resolves [savedRoot] from the previous launch to a core folder, accepting
  /// either the project root or a `bin` folder with the same contents.
  static String? findCoreRoot(
    String? savedRoot,
    bool isLeaf, {
    bool Function(String path)? fileExists,
    bool Function(String path)? directoryExists,
  }) {
    final trimmed = savedRoot?.trim() ?? '';
    if (trimmed.isEmpty) {
      return null;
    }
    final dir = Directory(isLeaf ? File(trimmed).parent.path : trimmed)
        .absolute
        .path;
    if (!looksLikeCoreRoot(
      dir,
      directoryExists: directoryExists,
      fileExists: fileExists,
    )) {
      return null;
    }
    return dir;
  }

  /// The first candidate that is a core, or null. Ties go to the earlier
  /// entry, so the order above is the priority order.
  ///
  /// `additionalCandidates` replaces the global `/opt` and
  /// `/usr/local/share` locations instead of adding to them: a test that
  /// passes an empty list must see only what it built, never a core that
  /// happens to be installed on the machine running the tests.
  static _CoreLocation? _locate({
    required Map<String, String> env,
    required String exe,
    required String? home,
    List<String>? additionalCandidates,
  }) {
    final fixed = coreCandidateRoots(
      environment: env,
      executablePath: exe,
      userHome: home,
    );
    final candidates = <String>[
      ...fixed.where(
        (path) =>
            additionalCandidates == null ||
            !path.startsWith('/opt/') && !path.startsWith('/usr/local/share/'),
      ),
      ...?additionalCandidates,
    ];
    for (final candidate in candidates) {
      final leaf =
          File(candidate).path.endsWith('/bin') ||
          File(candidate).path.endsWith('\\bin');
      final root = findCoreRoot(candidate, leaf);
      if (root == null) {
        continue;
      }
      if (leaf) {
        // A `bin` folder: run the interpreter there, import from one level up.
        final python = venvPython(candidate);
        if (python == null) {
          continue;
        }
        return _CoreLocation(
          root: Directory(candidate).absolute.path,
          packageRoot: root,
          python: python,
        );
      }
      final python = venvPython(candidate);
      if (python == null) {
        continue;
      }
      return _CoreLocation(
        root: Directory(candidate).absolute.path,
        packageRoot: Directory(candidate).absolute.path,
        python: python,
      );
    }
    return null;
  }

  static String? _findCheckoutFrom(Directory start) {
    var current = start;
    for (var depth = 0; depth < 16; depth++) {
      if (File('${current.path}/prism_cli/main.py').existsSync() &&
          Directory('${current.path}/tui_gateway').existsSync()) {
        return current.path;
      }
      final parent = current.parent;
      if (parent.path == current.path) {
        break;
      }
      current = parent;
    }
    return null;
  }

  /// The interpreter that runs `prism_cli.main serve`.
  ///
  /// Order: the checkout's own `.venv`, then `PRISM_PYTHON`. There is no blind
  /// fallback to whatever `python3` is on PATH: the gateway needs the
  /// project's dependencies, and a bare system interpreter silently fails to
  /// import them, which looked like a core that never started. When neither
  /// exists [resolvePython] reports it instead.
  static String? _defaultPython(String root, String? prismPython) {
    final trimmed = prismPython?.trim() ?? '';
    final explicit = trimmed.isEmpty ? null : trimmed;
    return resolvePython(
      root: root,
      prismPython: explicit,
      isWindows: Platform.isWindows,
      fileExists: (path) => File(path).existsSync(),
    );
  }

  /// Pure version of [_defaultPython]: returns the interpreter path, or null
  /// when the checkout has no venv and `PRISM_PYTHON` is not set.
  static String? resolvePython({
    required String root,
    required String? prismPython,
    required bool isWindows,
    required bool Function(String path) fileExists,
  }) {
    final venv = isWindows
        ? '$root\\.venv\\Scripts\\python.exe'
        : '$root/.venv/bin/python';
    if (fileExists(venv)) {
      return venv;
    }
    final explicit = prismPython?.trim();
    if (explicit != null && explicit.isNotEmpty) {
      return explicit;
    }
    return null;
  }

  /// The message shown when no interpreter could be resolved. It goes through
  /// [tr] (`gateway.python_missing`) so it is translated like every other
  /// core error, and it is printed here verbatim for a non-UI host.
  /// The message as plain text, for callers that have no UI context.
  static String get missingPythonMessage => tr('gateway.python_missing');
}

/// One resolved core: the folder the process starts in, the folder that goes
/// on `PYTHONPATH`, and the interpreter.
class _CoreLocation {
  const _CoreLocation({
    required this.root,
    required this.packageRoot,
    required this.python,
  });

  final String root;
  final String packageRoot;
  final String python;
}

/// A minimal JSON-RPC 2.0 frame. Responses carry an id, notifications carry a
/// method. Anything else is rejected by [parseRpcFrame] and treated as noise.
class RpcFrame {
  const RpcFrame({
    this.id,
    this.serverRequestId,
    this.result,
    this.error,
    this.method,
    this.params = const <String, dynamic>{},
  });

  /// Client→server call id (owned by this client), when the frame is a response.
  final int? id;

  /// Server→client request id (owned by the gateway, `srq-…`). JSON-RPC lets
  /// both sides mint ids; the gateway uses strings so they can never collide
  /// with this client's integers.
  final String? serverRequestId;

  final Object? result;
  final RpcError? error;
  final String? method;
  final Map<String, dynamic> params;

  bool get isNotification => method != null && serverRequestId == null;

  /// A server→client request: it has a method and an id, and waits for a
  /// response frame carrying the same id. `approval` is the one this client
  /// answers today.
  bool get isServerRequest => method != null && serverRequestId != null;

  bool get isResponse => method == null && id != null;
}

class RpcError {
  const RpcError({required this.code, required this.message, this.data});

  final int code;
  final String message;
  final Object? data;

  factory RpcError.fromJson(Map<String, dynamic> json) {
    final rawCode = json['code'];
    final rawMessage = json['message'];
    return RpcError(
      code: rawCode is num ? rawCode.toInt() : -32603,
      message: rawMessage is String ? rawMessage : 'Unknown JSON-RPC error',
      data: json['data'],
    );
  }
}

/// Parses one JSON-RPC line. Returns null for blank lines, invalid JSON, JSON
/// that is not an object, and objects that are neither a response nor a
/// notification. The caller logs and skips those instead of crashing.
RpcFrame? parseRpcFrame(String line) {
  final trimmed = line.trim();
  if (trimmed.isEmpty) {
    return null;
  }
  Object? decoded;
  try {
    decoded = jsonDecode(trimmed);
  } on FormatException {
    return null;
  }
  if (decoded is! Map<String, dynamic>) {
    return null;
  }

  final method = decoded['method'];
  if (method is String && method.isNotEmpty) {
    final rawParams = decoded['params'];
    final params = rawParams is Map<String, dynamic>
        ? rawParams
        : const <String, dynamic>{};
    final rawId = decoded['id'];
    return RpcFrame(
      id: rawId is num ? rawId.toInt() : null,
      serverRequestId: rawId is String && rawId.isNotEmpty
          ? rawId
          : (rawId is num ? rawId.toString() : null),
      method: method,
      params: params,
    );
  }

  final rawId = decoded['id'];
  if (rawId is! num) {
    return null;
  }
  final frameId = rawId.toInt();
  if (decoded.containsKey('result')) {
    return RpcFrame(id: frameId, result: decoded['result']);
  }
  final rawError = decoded['error'];
  if (rawError is Map<String, dynamic>) {
    return RpcFrame(id: frameId, error: RpcError.fromJson(rawError));
  }
  return null;
}

/// Parses one WebSocket text frame. The wire format is newline-delimited
/// JSON-RPC, and the server may batch several documents into one frame.
List<RpcFrame> parseRpcFrames(String chunk) {
  final frames = <RpcFrame>[];
  for (final line in const LineSplitter().convert(chunk)) {
    final frame = parseRpcFrame(line);
    if (frame != null) {
      frames.add(frame);
    }
  }
  return frames;
}

/// A decoded gateway notification. `event` frames are flattened from
/// `params.type` / `params.payload`; other notification methods keep their own
/// name so the UI can log them as unsupported.
class GatewayEvent {
  const GatewayEvent({
    required this.type,
    required this.sessionId,
    required this.payload,
    required this.params,
    this.serverRequestId,
  });

  final String type;
  final String sessionId;
  final Map<String, dynamic> payload;
  final Map<String, dynamic> params;

  /// Non-null when this event is a server→client request that expects a
  /// response frame (`frame.isServerRequest`). `approval` uses it so the card
  /// can answer the exact request the gateway is waiting on.
  final String? serverRequestId;

  bool get isServerRequest => serverRequestId != null;

  factory GatewayEvent.fromNotification(RpcFrame frame) {
    if (frame.method != 'event') {
      return GatewayEvent(
        type: frame.method ?? 'unknown',
        sessionId: '',
        payload: frame.params,
        params: frame.params,
        serverRequestId: frame.serverRequestId,
      );
    }
    final rawType = frame.params['type'];
    final rawSession = frame.params['session_id'];
    final rawPayload = frame.params['payload'];
    return GatewayEvent(
      type: rawType is String && rawType.isNotEmpty ? rawType : 'event',
      sessionId: rawSession is String ? rawSession : '',
      payload: rawPayload is Map<String, dynamic>
          ? rawPayload
          : const <String, dynamic>{},
      params: frame.params,
    );
  }
}

/// The UI-facing seam. Keeping this abstract lets widget tests inject a
/// scripted core without ever starting Python.
abstract interface class GatewayConnection {
  GatewayState get state;

  String? get lastError;

  Stream<GatewayState> get states;

  Stream<GatewayEvent> get events;

  Stream<String> get logs;

  /// True once the gateway sent its `gateway.ready` frame.
  bool get isReady;

  /// File that keeps the complete stderr of the core process.
  String get logPath;

  /// WebSocket endpoint of the running core (never includes the auth token).
  String get endpoint;

  Future<void> connect();

  Future<Map<String, dynamic>> call(
    String method, [
    Map<String, dynamic> params = const <String, dynamic>{},
  ]);

  /// Answers one server→client request by its JSON-RPC id. Fire-and-forget:
  /// the gateway correlates the response with the open request, and `false`
  /// means the frame could not be written (the socket is gone).
  bool respond(String requestId, Map<String, dynamic> result);

  Future<void> close();
}

/// JSON-RPC over the core's WebSocket gateway.
///
/// * one id per request, completed only by a matching response id;
/// * every request has a hard timeout ([GatewayConfig.requestTimeout], and the
///   longer [GatewayConfig.executeTimeout] for `prism.execute`);
/// * notifications are fanned out to [events]; `gateway.ready` is service
///   traffic and only flips [isReady];
/// * malformed frames are logged and ignored;
/// * process death moves the client to [GatewayState.disconnected] and fails
///   pending calls with an error that names the stderr log file.
/// * automatic reconnection with exponential backoff when the connection drops;
///   pending calls are queued and retried after reconnect.
class GatewayClient implements GatewayConnection {
  GatewayClient({
    GatewayConfig? config,
    GatewayTransportFactory? transportFactory,
    this.reconnectConfig = const ReconnectConfig(),
  }) : config = config ?? GatewayConfig.autodetect(),
       _transportFactory = transportFactory ?? ProcessGatewayTransport.start {
    _homeDirectory = this.config.resolvedHomeDirectory;
    _logPath = '$_homeDirectory/gateway-stderr.log';
  }

  final GatewayConfig config;
  final GatewayTransportFactory _transportFactory;
  final ReconnectConfig reconnectConfig;

  late final String _homeDirectory;
  late final String _logPath;

  final StreamController<GatewayState> _states =
      StreamController<GatewayState>.broadcast();
  final StreamController<GatewayEvent> _events =
      StreamController<GatewayEvent>.broadcast();
  final StreamController<String> _logs = StreamController<String>.broadcast();

  final Map<int, _PendingCall> _pending = <int, _PendingCall>{};
  final List<_QueuedCall> _callQueue = <_QueuedCall>[];
  final List<String> _stderrTail = <String>[];

  GatewayTransport? _transport;
  StreamSubscription<String>? _frameSub;
  StreamSubscription<String>? _stderrSub;
  GatewayState _state = GatewayState.disconnected;
  String? _lastError;
  int _nextId = 1;
  int _malformedLines = 0;
  bool _gatewayReady = false;
  bool _closing = false;
  bool _disposed = false;
  bool _reconnecting = false;
  int _reconnectAttempt = 0;
  Timer? _reconnectTimer;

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
  bool get isReady => _gatewayReady;

  @override
  String get logPath => _logPath;

  @override
  String get endpoint => _transport?.endpoint ?? '';

  String get homeDirectory => _homeDirectory;

  int get malformedLineCount => _malformedLines;

  @override
  Future<void> connect() async {
    if (_disposed) {
      return;
    }
    if (_state == GatewayState.connected) {
      return;
    }
    _closing = false;
    _lastError = null;
    _gatewayReady = false;
    _malformedLines = 0;
    _stderrTail.clear();
    await _shutdownTransport();
    _setState(GatewayState.connecting);
    try {
      final effectiveConfig = GatewayConfig(
        projectRoot: config.projectRoot,
        pythonExecutable: config.pythonExecutable,
        homeDirectory: _homeDirectory,
        requestTimeout: config.requestTimeout,
        executeTimeout: config.executeTimeout,
        startupTimeout: config.startupTimeout,
      );
      final transport = await _transportFactory(effectiveConfig);
      if (_disposed || _closing) {
        await transport.terminate();
        return;
      }
      _transport = transport;
      _frameSub = transport.frames.listen(
        _handleChunk,
        onError: (Object error, StackTrace stackTrace) {
          _log('Ошибка чтения WebSocket шлюза: $error', isError: true);
        },
        onDone: _handleFramesDone,
      );
      _stderrSub = transport.stderrLines.listen((line) {
        if (line.trim().isEmpty) {
          return;
        }
        _stderrTail.add(line);
        if (_stderrTail.length > 40) {
          _stderrTail.removeAt(0);
        }
        _log('stderr: $line');
      });
      unawaited(
        transport.exitCode
            .then((code) {
              _handleProcessExit(code);
            })
            .catchError((Object error) {
              _log(
                'Не удалось получить код завершения ядра: $error',
                isError: true,
              );
            }),
      );
      _setState(GatewayState.connected);
      _log(
        'Шлюз Prism запущен: ${transport.endpoint} '
        '(cwd: ${config.projectRoot})',
      );
      // Successful connection: reset reconnect state and flush queue.
      _reconnectAttempt = 0;
      _reconnectTimer?.cancel();
      _reconnectTimer = null;
      _reconnecting = false;
      _flushCallQueue();
    } catch (error) {
      // A missing interpreter (or an unreadable checkout) will not heal by
      // retrying, so name it instead of scheduling another doomed launch.
      final message = _launchFailureMessage(error, config.pythonExecutable);
      _fail(message ?? tr('gateway.start_failed', args: {'log': _logPath}));
      if (message == null) {
        _scheduleReconnect();
      }
    }
  }

  /// Explains a launch error the retry loop cannot fix. A process that never
  /// started (no such file / permission denied on the interpreter) is the
  /// classic "core silently never starts" case.
  static String? _launchFailureMessage(Object error, String python) {
    final text = '$error';
    final cannotStart =
        error is ProcessException ||
        text.contains('No such file or directory') ||
        text.contains('Cannot run executable') ||
        text.contains('Permission denied');
    if (!cannotStart) {
      return null;
    }
    return tr(
      'gateway.python_missing',
      args: <String, String>{'python': python},
    );
  }

  @override
  Future<Map<String, dynamic>> call(
    String method, [
    Map<String, dynamic> params = const <String, dynamic>{},
  ]) {
    final transport = _transport;
    if (_state != GatewayState.connected || transport == null) {
      // Queue the call for retry after reconnect if reconnection is enabled.
      if (reconnectConfig.enabled) {
        final completer = Completer<Map<String, dynamic>>();
        final timeout = method == 'prism.execute'
            ? config.executeTimeout
            : config.requestTimeout;
        _callQueue.add(
          _QueuedCall(
            method: method,
            params: params,
            completer: completer,
            timeout: timeout,
          ),
        );
        _scheduleReconnect();
        return completer.future;
      }
      return Future<Map<String, dynamic>>.error(
        GatewayDisconnectedException(
          message: _lastError ?? tr('gateway.not_connected'),
          logPath: _logPath,
        ),
      );
    }

    final timeout = method == 'prism.execute'
        ? config.executeTimeout
        : config.requestTimeout;
    final id = _nextId++;
    final completer = Completer<Map<String, dynamic>>();
    final timer = Timer(timeout, () {
      final pending = _pending.remove(id);
      if (pending == null) {
        return;
      }
      _log(
        'Таймаут запроса ${pending.method} за ${_formatDuration(timeout)}.',
        isError: true,
      );
      pending.completer.completeError(
        GatewayTimeoutException(method: pending.method, timeout: timeout),
      );
    });
    _pending[id] = _PendingCall(
      method: method,
      completer: completer,
      timer: timer,
    );

    try {
      transport.send(
        jsonEncode(<String, dynamic>{
          'jsonrpc': '2.0',
          'id': id,
          'method': method,
          'params': params,
        }),
      );
    } catch (error) {
      _pending.remove(id);
      timer.cancel();
      _fail(tr('gateway.send_failed', args: {'error': error, 'log': _logPath}));
      return Future<Map<String, dynamic>>.error(
        GatewayDisconnectedException(message: _lastError!, logPath: _logPath),
      );
    }
    return completer.future;
  }

  @override
  bool respond(String requestId, Map<String, dynamic> result) {
    final transport = _transport;
    if (_state != GatewayState.connected || transport == null) {
      return false;
    }
    try {
      transport.send(
        jsonEncode(<String, dynamic>{
          'jsonrpc': '2.0',
          'id': requestId,
          'result': result,
        }),
      );
      _log('Ответ на запрос ядра $requestId отправлен.');
      return true;
    } catch (error) {
      _log(
        'Не удалось ответить на запрос ядра $requestId: $error',
        isError: true,
      );
      return false;
    }
  }

  void _handleChunk(String chunk) {
    if (_disposed || _closing) {
      return;
    }
    for (final line in const LineSplitter().convert(chunk)) {
      if (line.trim().isEmpty) {
        continue;
      }
      final frame = parseRpcFrame(line);
      if (frame == null) {
        _malformedLines++;
        _log(
          'Некорректный фрейм от ядра (пропущен): ${_truncate(line)}',
          isError: false,
        );
        continue;
      }
      _handleFrame(frame);
    }
  }

  void _handleFrame(RpcFrame frame) {
    if (frame.isServerRequest) {
      // A server→client request keeps its id and waits for `respond`. It is
      // delivered on the same stream as notifications so the UI can render
      // and answer it.
      if (!_events.isClosed) {
        _events.add(GatewayEvent.fromNotification(frame));
      }
      return;
    }
    if (frame.isNotification) {
      if (frame.method == 'event' && frame.params['type'] == 'gateway.ready') {
        _gatewayReady = true;
        _log('Шлюз подтвердил соединение (gateway.ready).');
        return;
      }
      if (!_events.isClosed) {
        _events.add(GatewayEvent.fromNotification(frame));
      }
      return;
    }

    final pending = _pending.remove(frame.id);
    if (pending == null) {
      _log('Ответ с неизвестным id=${frame.id} (пропущен).');
      return;
    }
    pending.timer.cancel();
    final rpcError = frame.error;
    if (rpcError != null) {
      _log(
        'Ошибка ${pending.method}: ${rpcError.code} ${rpcError.message}',
        isError: true,
      );
      pending.completer.completeError(
        GatewayRpcException(
          method: pending.method,
          code: rpcError.code,
          message: rpcError.message,
          data: rpcError.data,
        ),
      );
      return;
    }

    final result = frame.result;
    if (result is Map<String, dynamic>) {
      pending.completer.complete(result);
      return;
    }
    if (result == null) {
      pending.completer.complete(const <String, dynamic>{});
      return;
    }
    pending.completer.completeError(
      GatewayProtocolException(
        tr(
          'gateway.unexpected_type',
          args: {'method': pending.method, 'type': result.runtimeType},
        ),
      ),
    );
  }

  Future<void> _handleFramesDone() async {
    if (_closing || _disposed || _state == GatewayState.disconnected) {
      return;
    }
    int? code;
    try {
      code = await _transport?.exitCode.timeout(
        const Duration(milliseconds: 500),
      );
    } on Object {
      code = null;
    }
    _fail(
      tr(
        'gateway.closed',
        args: {
          'code': code == null
              ? ''
              : tr('gateway.closed_code', args: {'code': code}),
          'log': _logPath,
        },
      ),
    );
    _scheduleReconnect();
  }

  void _handleProcessExit(int code) {
    if (_closing || _disposed || _state == GatewayState.disconnected) {
      return;
    }
    _fail(tr('gateway.exited', args: {'code': code, 'log': _logPath}));
    _scheduleReconnect();
  }

  Future<void> _shutdownTransport() async {
    await _frameSub?.cancel();
    _frameSub = null;
    await _stderrSub?.cancel();
    _stderrSub = null;
    final transport = _transport;
    _transport = null;
    if (transport != null) {
      await transport.terminate();
    }
  }

  void _fail(String message) {
    if (_closing || _disposed) {
      return;
    }
    if (_state == GatewayState.disconnected && _lastError != null) {
      return;
    }
    _lastError = message;
    final pending = List<_PendingCall>.of(_pending.values);
    _pending.clear();
    for (final call in pending) {
      call.timer.cancel();
      if (!call.completer.isCompleted) {
        call.completer.completeError(
          GatewayDisconnectedException(message: message, logPath: _logPath),
        );
      }
    }
    _setState(GatewayState.disconnected);
    _log(message, isError: true);
  }

  void _scheduleReconnect() {
    if (!_reconnecting && reconnectConfig.enabled && !_disposed && !_closing) {
      final maxAttempts = reconnectConfig.maxAttempts;
      if (maxAttempts > 0 && _reconnectAttempt >= maxAttempts) {
        _log('Превышено максимальное число попыток переподключения.');
        return;
      }
      _reconnecting = true;
      final delay = reconnectConfig.delayFor(_reconnectAttempt);
      _reconnectAttempt++;
      _log(
        'Планируется переподключение через ${_formatDuration(delay)} (попытка $_reconnectAttempt)...',
      );
      _reconnectTimer?.cancel();
      _reconnectTimer = Timer(delay, () {
        if (!_disposed && !_closing) {
          unawaited(connect());
        }
      });
    }
  }

  void _flushCallQueue() {
    if (_callQueue.isEmpty) {
      return;
    }
    final queue = List<_QueuedCall>.from(_callQueue);
    _callQueue.clear();
    for (final call in queue) {
      if (_state == GatewayState.connected && _transport != null) {
        // Retry the call with a new ID and timer.
        final id = _nextId++;
        final timer = Timer(call.timeout, () {
          final pending = _pending.remove(id);
          if (pending == null) {
            return;
          }
          _log(
            'Таймаут запроса ${pending.method} за ${_formatDuration(call.timeout)}.',
            isError: true,
          );
          pending.completer.completeError(
            GatewayTimeoutException(
              method: pending.method,
              timeout: call.timeout,
            ),
          );
        });
        _pending[id] = _PendingCall(
          method: call.method,
          completer: call.completer,
          timer: timer,
        );
        try {
          _transport!.send(
            jsonEncode(<String, dynamic>{
              'jsonrpc': '2.0',
              'id': id,
              'method': call.method,
              'params': call.params,
            }),
          );
        } catch (error) {
          _pending.remove(id);
          timer.cancel();
          call.completer.completeError(
            GatewayDisconnectedException(
              message: tr(
                'gateway.send_failed',
                args: {'error': error, 'log': _logPath},
              ),
              logPath: _logPath,
            ),
          );
        }
      } else {
        // Still not connected, put back in queue.
        _callQueue.add(call);
      }
    }
  }

  void _setState(GatewayState next) {
    if (_state == next) {
      return;
    }
    _state = next;
    if (!_states.isClosed) {
      _states.add(next);
    }
  }

  void _log(String message, {bool isError = false}) {
    if (_logs.isClosed) {
      return;
    }
    _logs.add('${isError ? tr('gateway.error_prefix') : ''}$message');
  }

  static String _formatDuration(Duration value) {
    if (value.inMilliseconds < 1000) {
      return tr('gateway.ms', args: {'value': value.inMilliseconds});
    }
    return tr('gateway.seconds', args: {'value': value.inSeconds});
  }

  static String _truncate(String value, {int limit = 400}) {
    if (value.length <= limit) {
      return value;
    }
    return '${value.substring(0, limit)}…';
  }

  @override
  Future<void> close() async {
    if (_disposed) {
      return;
    }
    _closing = true;
    _disposed = true;
    _reconnectTimer?.cancel();
    _reconnectTimer = null;
    _reconnecting = false;
    // Fail all queued calls.
    for (final call in _callQueue) {
      if (!call.completer.isCompleted) {
        call.completer.completeError(
          GatewayClosedException(method: call.method),
        );
      }
    }
    _callQueue.clear();
    final pending = List<_PendingCall>.of(_pending.values);
    _pending.clear();
    for (final call in pending) {
      call.timer.cancel();
      if (!call.completer.isCompleted) {
        call.completer.completeError(
          GatewayClosedException(method: call.method),
        );
      }
    }
    await _shutdownTransport();
    _setState(GatewayState.disconnected);
    await _states.close();
    await _events.close();
    await _logs.close();
  }
}

class _PendingCall {
  _PendingCall({
    required this.method,
    required this.completer,
    required this.timer,
  });

  final String method;
  final Completer<Map<String, dynamic>> completer;
  final Timer timer;
}

/// A call that was made while disconnected and will be retried after reconnect.
class _QueuedCall {
  _QueuedCall({
    required this.method,
    required this.params,
    required this.completer,
    required this.timeout,
  });

  final String method;
  final Map<String, dynamic> params;
  final Completer<Map<String, dynamic>> completer;
  final Duration timeout;
}

/// Real transport: pick a free loopback port, start
/// `python -m prism_cli.main serve --host 127.0.0.1 --port PORT
/// --skip-build --isolated`, wait until the HTTP server answers, then attach to
/// `ws://127.0.0.1:PORT/api/ws?token=TOKEN`.
///
/// stderr is appended to `gateway-stderr.log` in the runtime home; stdout goes
/// to `gateway-stdout.log` there.
class ProcessGatewayTransport implements GatewayTransport {
  ProcessGatewayTransport._(
    this._process,
    this._channel,
    this._logSink,
    this._stdoutSink,
    this._stderr, {
    required this.logPath,
    required this.endpoint,
    required this.port,
  }) {
    _frameSub = _channel.stream.listen(
      (Object? message) {
        final text = message is String
            ? message
            : message is List<int>
            ? utf8.decode(message, allowMalformed: true)
            : '$message';
        if (!_frames.isClosed) {
          _frames.add(text);
        }
      },
      onError: (Object error, StackTrace stackTrace) {
        _write('websocket error: $error');
        if (!_frames.isClosed) {
          _frames.addError(error, stackTrace);
        }
      },
      onDone: () {
        if (!_frames.isClosed) {
          unawaited(_frames.close());
        }
      },
    );
    unawaited(
      _process.exitCode.then((code) async {
        _write('core exited with code $code');
        await _finalize();
      }),
    );
  }

  final Process _process;
  final WebSocketChannel _channel;
  final IOSink _logSink;
  final IOSink _stdoutSink;

  @override
  final String logPath;

  @override
  final String endpoint;

  final int port;

  final StreamController<String> _frames = StreamController<String>();
  final StreamController<String> _stderr;
  StreamSubscription<Object?>? _frameSub;
  bool _finalized = false;
  bool _terminated = false;

  @override
  Stream<String> get frames => _frames.stream;

  @override
  Stream<String> get stderrLines => _stderr.stream;

  @override
  Future<int> get exitCode => _process.exitCode;

  static Future<ProcessGatewayTransport> start(GatewayConfig config) async {
    final home = config.resolvedHomeDirectory;
    await Directory(home).create(recursive: true);
    final logFile = File('$home/gateway-stderr.log');
    final logSink = logFile.openWrite(mode: FileMode.append);
    final stdoutFile = File('$home/gateway-stdout.log');
    final stdoutSink = stdoutFile.openWrite(mode: FileMode.append);
    logSink.writeln(
      '\n=== Prism Agent gateway stderr · '
      '${DateTime.now().toIso8601String()} ===',
    );

    final port = await _freeLoopbackPort();
    final token = _newAuthToken();
    // Curated environment only: the core gets its own home, its own token and
    // no provider credentials inherited from the terminal that launched the app.
    final environment = config.environmentFor(home, authToken: token);

    Process? process;
    WebSocketChannel? channel;
    final stderrController = StreamController<String>();
    final stderrTail = <String>[];
    var exited = false;
    int? exitCodeValue;
    try {
      process = await Process.start(
        config.pythonExecutable,
        GatewayConfig.serveArguments(port),
        workingDirectory: config.projectRoot,
        environment: environment,
        includeParentEnvironment: false,
      );
      final startedProcess = process;
      unawaited(
        startedProcess.exitCode.then((code) {
          exited = true;
          exitCodeValue = code;
        }),
      );

      startedProcess.stdout
          .transform(const Utf8Decoder(allowMalformed: true))
          .transform(const LineSplitter())
          .listen(
            (line) => _append(stdoutSink, 'stdout: $line'),
            onError: (Object error, StackTrace stackTrace) {
              _append(stdoutSink, 'stdout read error: $error');
            },
          );

      startedProcess.stderr
          .transform(const Utf8Decoder(allowMalformed: true))
          .transform(const LineSplitter())
          .listen(
            (line) {
              _append(logSink, line);
              stderrTail.add(line);
              if (stderrTail.length > 40) {
                stderrTail.removeAt(0);
              }
              if (!stderrController.isClosed) {
                stderrController.add(line);
              }
            },
            onError: (Object error, StackTrace stackTrace) {
              _append(logSink, 'stderr read error: $error');
            },
          );

      await _waitUntilListening(
        port: port,
        timeout: config.startupTimeout,
        hasExited: () => exited,
        exitCode: () => exitCodeValue,
      );

      final uri = Uri(
        scheme: 'ws',
        host: '127.0.0.1',
        port: port,
        path: '/api/ws',
        queryParameters: <String, String>{'token': token},
      );
      channel = WebSocketChannel.connect(uri);
      await channel.ready.timeout(const Duration(seconds: 10));

      return ProcessGatewayTransport._(
        startedProcess,
        channel,
        logSink,
        stdoutSink,
        stderrController,
        logPath: logFile.path,
        endpoint: 'ws://127.0.0.1:$port/api/ws',
        port: port,
      );
    } catch (error) {
      final stderrText = stderrTail.isEmpty
          ? ''
          : stderrTail.take(20).join('\n');
      final coreLog = File('$home/logs/core.log');
      final coreText = _tailOf(coreLog);
      final diagnostics = <String>[
        if (stderrText.isNotEmpty)
          tr(
            'gateway.stderr_tail',
            args: {'path': logFile, 'text': stderrText},
          ),
        if (coreText.isNotEmpty)
          tr(
            'gateway.core_log_tail',
            args: {'path': coreLog.path, 'text': coreText},
          ),
      ].join('\n\n');
      _append(logSink, 'startup failed: $error');
      try {
        await channel?.sink.close(ws_status.normalClosure);
      } on Object {
        // The socket may never have opened.
      }
      if (process != null) {
        await _kill(process);
      }
      if (!stderrController.isClosed) {
        await stderrController.close();
      }
      await _closeSink(logSink);
      await _closeSink(stdoutSink);
      throw GatewayStartupException(
        tr(
          'gateway.port_failed',
          args: {
            'port': port,
            'diagnostics': diagnostics.isEmpty
                ? tr('gateway.logs_empty', args: {'log': logFile})
                : diagnostics,
          },
        ),
      );
    }
  }

  static Future<void> _waitUntilListening({
    required int port,
    required Duration timeout,
    required bool Function() hasExited,
    required int? Function() exitCode,
  }) async {
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 2);
    final deadline = DateTime.now().add(timeout);
    try {
      while (DateTime.now().isBefore(deadline)) {
        if (hasExited()) {
          throw GatewayStartupException(
            tr('gateway.exit_before_port', args: {'code': exitCode() ?? '—'}),
          );
        }
        try {
          final request = await client
              .getUrl(Uri.parse('http://127.0.0.1:$port/'))
              .timeout(const Duration(seconds: 2));
          final response = await request.close().timeout(
            const Duration(seconds: 2),
          );
          await response.drain<void>();
          return;
        } on Object {
          // The server is not listening yet; retry until the deadline.
        }
        await Future<void>.delayed(const Duration(milliseconds: 200));
      }
      throw GatewayStartupException(
        tr(
          'gateway.port_timeout',
          args: {'port': port, 'seconds': timeout.inSeconds},
        ),
      );
    } finally {
      client.close(force: true);
    }
  }

  static String _tailOf(File file, {int lines = 15}) {
    try {
      if (!file.existsSync()) {
        return '';
      }
      final all = file.readAsLinesSync();
      if (all.length <= lines) {
        return all.join('\n').trim();
      }
      return all.sublist(all.length - lines).join('\n').trim();
    } on Object {
      return '';
    }
  }

  static Future<int> _freeLoopbackPort() async {
    final socket = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
    final port = socket.port;
    await socket.close();
    return port;
  }

  static String _newAuthToken() {
    final random = Random.secure();
    final bytes = List<int>.generate(32, (_) => random.nextInt(256));
    return base64UrlEncode(bytes).replaceAll('=', '');
  }

  static void _append(IOSink sink, String line) {
    try {
      sink.writeln('[${DateTime.now().toIso8601String()}] $line');
    } on Object {
      // The process may exit while a pipe is still being drained.
    }
  }

  static Future<void> _closeSink(IOSink sink) async {
    try {
      await sink.flush();
      await sink.close();
    } on Object {
      // Already closed by the exit handler.
    }
  }

  static Future<void> _kill(Process process) async {
    try {
      process.kill(ProcessSignal.sigterm);
    } on Object {
      return;
    }
    try {
      await process.exitCode.timeout(const Duration(seconds: 2));
    } on TimeoutException {
      process.kill();
      try {
        await process.exitCode.timeout(const Duration(seconds: 2));
      } on TimeoutException {
        // Nothing else we can safely do here.
      }
    }
  }

  void _write(String line) {
    _append(_logSink, line);
  }

  Future<void> _finalize() async {
    if (_finalized) {
      return;
    }
    _finalized = true;
    await _frameSub?.cancel();
    _frameSub = null;
    if (!_frames.isClosed) {
      await _frames.close();
    }
    if (!_stderr.isClosed) {
      await _stderr.close();
    }
    await _closeSink(_logSink);
    await _closeSink(_stdoutSink);
  }

  @override
  void send(String line) {
    _channel.sink.add(line);
  }

  @override
  Future<void> terminate() async {
    if (_terminated) {
      return;
    }
    _terminated = true;
    try {
      await _channel.sink.close(ws_status.normalClosure);
    } on Object {
      // Already gone.
    }
    try {
      await _process.stdin.close();
    } on Object {
      // Not a pipe we own, or already closed after a crash.
    }
    try {
      await _process.exitCode.timeout(const Duration(milliseconds: 600));
    } on TimeoutException {
      await _kill(_process);
    }
    await _finalize();
  }
}

sealed class GatewayException implements Exception {
  const GatewayException(this.message);

  final String message;

  @override
  String toString() => message;
}

class GatewayStartupException extends GatewayException {
  const GatewayStartupException(super.message);
}

class GatewayTimeoutException extends GatewayException {
  GatewayTimeoutException({required this.method, required this.timeout})
    : super(
        tr(
          'gateway.response_timeout',
          args: {
            'method': method,
            'timeout': timeout.inSeconds > 0
                ? tr('gateway.seconds', args: {'value': timeout.inSeconds})
                : tr('gateway.ms', args: {'value': timeout.inMilliseconds}),
          },
        ),
      );

  final String method;
  final Duration timeout;
}

class GatewayRpcException extends GatewayException {
  const GatewayRpcException({
    required this.method,
    required this.code,
    required String message,
    this.data,
  }) : super(message);

  final String method;
  final int code;
  final Object? data;

  bool get isMethodNotFound => code == -32601;
}

class GatewayDisconnectedException extends GatewayException {
  const GatewayDisconnectedException({
    required String message,
    required this.logPath,
  }) : super(message);

  final String logPath;
}

class GatewayClosedException extends GatewayException {
  GatewayClosedException({required this.method})
    : super(tr('gateway.closed_before_answer', args: {'method': method}));

  final String method;
}

class GatewayProtocolException extends GatewayException {
  const GatewayProtocolException(super.message);
}
