import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import 'global_hotkey.dart';
import 'mode_store.dart';

/// What the macOS runner answered for `register` / `status`.
class PrismHotKeyRegistration {
  const PrismHotKeyRegistration({
    required this.ok,
    this.registered = false,
    this.spec,
    this.error,
    this.detail,
  });

  final bool ok;
  final bool registered;
  final PrismHotKeySpec? spec;

  /// `hotkey_taken`, `unsupported_key`, `unsupported`, `registration_failed`.
  final String? error;
  final String? detail;

  static PrismHotKeyRegistration fromChannel(Object? raw) {
    if (raw is! Map) {
      return const PrismHotKeyRegistration(
        ok: false,
        error: 'registration_failed',
      );
    }
    final map = raw.map((key, value) => MapEntry('$key', value));
    final specMap = map['spec'];
    final spec = specMap is Map
        ? PrismHotKeySpec(
            key: '${specMap['key'] ?? ''}'.toUpperCase(),
            control: specMap['control'] == true,
            alt: specMap['alt'] == true,
            shift: specMap['shift'] == true,
            meta: specMap['meta'] == true,
          )
        : null;
    return PrismHotKeyRegistration(
      ok: map['ok'] != false,
      registered: map['registered'] == true,
      spec: spec != null && spec.key.isNotEmpty ? spec : null,
      error: map['error']?.toString(),
      detail: map['detail']?.toString(),
    );
  }
}

/// The native half of the shortcut. Split from the controller so unit tests
/// can script an occupied chord without a window or a platform channel.
abstract class PrismHotKeyBridge {
  /// Called from the runner when the registered chord fires.
  set onActivated(VoidCallback? callback);

  Future<PrismHotKeyRegistration> register(PrismHotKeySpec spec);
  Future<void> unregister();
  Future<PrismHotKeyRegistration> status();

  /// Temporarily removes the key equivalents of the Prism menus while the
  /// recorder waits for a chord. `true` enters capture, `false` restores the
  /// previous menu state. Returns whether the runner acknowledged it.
  Future<bool> setMenuCapture(bool active);
  void dispose();
}

/// `prism/hotkey` over the Flutter macOS runner.
class PrismMethodChannelHotKeyBridge implements PrismHotKeyBridge {
  PrismMethodChannelHotKeyBridge({MethodChannel? channel})
    : _channel = channel ?? const MethodChannel('prism/hotkey');

  final MethodChannel _channel;
  VoidCallback? _onActivated;
  bool _handlerInstalled = false;

  @override
  set onActivated(VoidCallback? callback) => _onActivated = callback;

  Future<Object?> _handleNativeCall(MethodCall call) async {
    if (call.method == 'focusComposer') {
      _onActivated?.call();
    }
    return null;
  }

  /// Installed on first use, not in the constructor: a pure unit test may build
  /// a `ChatController` before any Flutter binding exists, and the handler is
  /// only needed once the runner can actually answer.
  void _ensureHandler() {
    if (_handlerInstalled) {
      return;
    }
    _handlerInstalled = true;
    _channel.setMethodCallHandler(_handleNativeCall);
  }

  @override
  Future<PrismHotKeyRegistration> register(PrismHotKeySpec spec) async {
    _ensureHandler();
    return _invoke('register', spec.toChannelMap());
  }

  @override
  Future<void> unregister() async {
    _ensureHandler();
    await _invoke('unregister', null);
  }

  @override
  Future<PrismHotKeyRegistration> status() async {
    _ensureHandler();
    final raw = await _call('status', null);
    return PrismHotKeyRegistration.fromChannel(raw);
  }

  @override
  Future<bool> setMenuCapture(bool active) async {
    _ensureHandler();
    final raw = await _call(active ? 'beginCapture' : 'endCapture', null);
    return raw is Map && raw['ok'] != false;
  }

  Future<PrismHotKeyRegistration> _invoke(
    String method,
    Object? arguments,
  ) async {
    final raw = await _call(method, arguments);
    return PrismHotKeyRegistration.fromChannel(raw);
  }

  Future<Object?> _call(String method, Object? arguments) async {
    try {
      return await _channel.invokeMethod<Object?>(method, arguments);
    } on MissingPluginException {
      // Widget tests and builds whose runner registers no `prism/hotkey`
      // channel have no native half. That is a missing capability, not an
      // occupied chord: the Linux runner answers `unsupported` itself on
      // Wayland, and the Windows runner does the same when the message-only
      // hotkey window could not be created, so a session kind always comes
      // with an explicit reason.
      return const <String, Object?>{'ok': false, 'error': 'unsupported'};
    } on PlatformException catch (error) {
      return <String, Object?>{
        'ok': false,
        'error': error.code,
        'detail': error.message,
      };
    }
  }

  @override
  void dispose() {
    _onActivated = null;
    if (_handlerInstalled) {
      _channel.setMethodCallHandler(null);
      _handlerInstalled = false;
    }
  }
}

/// The state the settings block paints.
enum PrismHotKeyStatus { off, active, error, unsupported }

/// Owns the one system-wide shortcut and its durable flag.
///
/// Registration is deliberately not optimistic: the controller only reports
/// [PrismHotKeyStatus.active] after the runner accepted the chord. When a new
/// chord is taken, the runner keeps the old registration and the controller
/// keeps the old spec, so the previous shortcut continues to work.
class PrismGlobalHotKeyController extends ChangeNotifier {
  PrismGlobalHotKeyController({
    this.store,
    PrismHotKeyBridge? bridge,
    bool? supported,
  }) : _bridge = bridge ?? PrismMethodChannelHotKeyBridge(),
       // macOS (Carbon `RegisterEventHotKey`), Linux (the GTK runner's X11
       // `XGrabKey`) and Windows (the Win32 runner's `RegisterHotKey`) all
       // answer `prism/hotkey`. On Windows the true answer is still the
       // runner's: a chord owned by another program comes back as
       // `hotkey_taken`, not as «supported».
       supported =
           supported ??
           (Platform.isMacOS || Platform.isLinux || Platform.isWindows) {
    _bridge.onActivated = _handleNativeActivation;
    final saved = store?.readGlobalHotKeySync();
    _enabled = saved?.enabled ?? true;
    final savedSpec = saved?.spec;
    if (savedSpec == null) {
      _spec = PrismHotKeySpec.defaultSpec;
    } else {
      final parsed = PrismHotKeySpec.tryParse(savedSpec);
      if (parsed == null) {
        // A corrupt value must not block launch. Fall back to ⌥⌘P and keep a
        // flag so the settings row can say the stored chord was replaced
        // instead of presenting the default as if the person had chosen it.
        _spec = PrismHotKeySpec.defaultSpec;
        _specRecovered = true;
      } else {
        _spec = parsed;
      }
    }
    if (!this.supported) {
      _status = PrismHotKeyStatus.unsupported;
    } else if (!_enabled) {
      _status = PrismHotKeyStatus.off;
    } else {
      // Until the runner answers, the default chord is what the window shows.
      _status = PrismHotKeyStatus.active;
    }
  }

  final PrismHotKeyBridge _bridge;
  final PrismModeStore? store;

  /// False in hosts whose runner registers no `prism/hotkey` channel (widget
  /// tests, and any desktop the runner does not cover).
  final bool supported;

  late bool _enabled;
  late PrismHotKeySpec _spec;
  PrismHotKeySpec? _activeSpec;
  PrismHotKeyStatus _status = PrismHotKeyStatus.off;
  String? _errorCode;
  int _activationCount = 0;
  bool _disposed = false;
  bool _specRecovered = false;

  /// True while the settings recorder is waiting for a chord and the native
  /// menu key equivalents are suspended. The menu bar listens to this so a
  /// rebuild during recording cannot put the accelerators back.
  final ValueNotifier<bool> menuCapture = ValueNotifier<bool>(false);

  bool get enabled => _enabled;
  PrismHotKeySpec get spec => _spec;
  PrismHotKeyStatus get status => _status;
  String? get errorCode => _errorCode;

  /// The stored chord was unreadable at launch and ⌥⌘P replaced it. The
  /// settings row uses this to say so instead of silently showing the default.
  bool get specRecovered => _specRecovered;

  /// The chord the runner currently holds, or null when nothing is claimed.
  /// After a refused chord this still names the previous, working shortcut.
  PrismHotKeySpec? get activeSpec => _activeSpec;

  /// Increases every time the registered chord fires. `ChatScreen` compares it
  /// to focus the composer after the runner brings the window forward.
  int get activationCount => _activationCount;

  /// Reads the saved flag and, when it is on, claims the chord. Called once per
  /// process by `PrismAgentApp` after the Flutter binding exists.
  Future<void> start() async {
    if (!supported) {
      _set(status: PrismHotKeyStatus.unsupported);
      return;
    }
    if (!_enabled) {
      // Heal a corrupt stored chord even while the feature is off, so the next
      // launch does not have to repeat the same recovery.
      if (_specRecovered) {
        store?.writeGlobalHotKeySync(enabled: false, spec: _spec.storageValue);
      }
      _set(status: PrismHotKeyStatus.off);
      return;
    }
    final result = await _bridge.register(_spec);
    if (!result.ok) {
      // Nothing is claimed in the system, so the switch must not stay on. The
      // status still explains the failure; the flag is persisted as off so a
      // restart does not claim the same broken state again.
      _enabled = false;
      _applyRegistration(result);
      store?.writeGlobalHotKeySync(enabled: false, spec: _spec.storageValue);
      return;
    }
    _applyRegistration(result);
    if (_specRecovered) {
      store?.writeGlobalHotKeySync(enabled: true, spec: _spec.storageValue);
    }
  }

  /// Turns the global shortcut on or off. Turning it on only succeeds after
  /// the runner registered the chord; a taken chord leaves the switch off.
  Future<bool> setEnabled(bool value) async {
    await endCapture();
    if (!value) {
      _enabled = false;
      await _bridge.unregister();
      _activeSpec = null;
      _errorCode = null;
      _set(status: PrismHotKeyStatus.off);
      store?.writeGlobalHotKeySync(enabled: false, spec: _spec.storageValue);
      return true;
    }
    if (!supported) {
      _set(status: PrismHotKeyStatus.unsupported);
      return false;
    }
    // Re-enabling an already registered chord is a no-op: a second
    // `RegisterEventHotKey` for the same key would either fail or leave a
    // second reference that no later switch knows about.
    if (_enabled &&
        _activeSpec == _spec &&
        _status == PrismHotKeyStatus.active) {
      return true;
    }
    final result = await _bridge.register(_spec);
    if (result.ok) {
      _enabled = true;
      _activeSpec = _spec;
      _errorCode = null;
      _set(status: PrismHotKeyStatus.active);
      store?.writeGlobalHotKeySync(enabled: true, spec: _spec.storageValue);
      return true;
    }
    _enabled = false;
    _applyRegistration(result);
    // The system holds nothing for this switch; persist that instead of
    // leaving an "on" flag that disagrees with `status`.
    store?.writeGlobalHotKeySync(enabled: false, spec: _spec.storageValue);
    return false;
  }

  /// Applies a newly recorded chord.
  ///
  /// On failure nothing changes locally: [spec] stays at the chord the runner
  /// still holds, and [errorCode] explains why the new one was rejected.
  Future<bool> applySpec(PrismHotKeySpec next) async {
    await endCapture();
    final invalid = next.validate();
    if (invalid != null) {
      _errorCode = invalid.name;
      _set(status: PrismHotKeyStatus.error);
      return false;
    }
    if (!_enabled) {
      _spec = next;
      _errorCode = null;
      _specRecovered = false;
      _set(
        status: supported
            ? PrismHotKeyStatus.off
            : PrismHotKeyStatus.unsupported,
      );
      store?.writeGlobalHotKeySync(enabled: false, spec: next.storageValue);
      return true;
    }
    if (!supported) {
      _spec = next;
      _set(status: PrismHotKeyStatus.unsupported);
      return false;
    }
    // Switching to the chord that is already claimed must not register a
    // second reference; the runner's no-op path is only a fallback.
    if (_activeSpec == next) {
      _spec = next;
      _errorCode = null;
      _specRecovered = false;
      _set(status: PrismHotKeyStatus.active);
      store?.writeGlobalHotKeySync(enabled: true, spec: next.storageValue);
      return true;
    }
    final result = await _bridge.register(next);
    if (result.ok) {
      _spec = next;
      _activeSpec = next;
      _errorCode = null;
      _specRecovered = false;
      _set(status: PrismHotKeyStatus.active);
      store?.writeGlobalHotKeySync(enabled: true, spec: next.storageValue);
      return true;
    }
    _applyRegistration(result);
    return false;
  }

  /// The platform default: ⌥⌘P on macOS, Ctrl+Alt+P elsewhere.
  Future<bool> reset() => applySpec(PrismHotKeySpec.defaultSpec);

  /// Suspends the native menu key equivalents while the recorder is waiting.
  ///
  /// The Dart menu model is rebuilt without accelerators at the same time (see
  /// `PrismAppMenuBar`), so a menu rebuild during recording cannot restore a
  /// chord that the recorder needs to see. Returns false when the runner has no
  /// support; the recorder then refuses to start instead of risking ⌘Q.
  Future<bool> beginCapture() async {
    if (!supported || _disposed) {
      return false;
    }
    if (menuCapture.value) {
      return true;
    }
    // Suppress the Dart menu before the channel round-trip so a key pressed
    // between the tap and the native acknowledgement cannot run a menu action.
    menuCapture.value = true;
    final acknowledged = await _bridge.setMenuCapture(true);
    if (_disposed || !menuCapture.value) {
      // The recorder was closed or cancelled while the runner was answering;
      // make sure the native side does not stay suspended.
      if (acknowledged) {
        await _bridge.setMenuCapture(false);
      }
      return false;
    }
    if (!acknowledged) {
      menuCapture.value = false;
      return false;
    }
    return true;
  }

  /// Restores the menu. Safe to call more than once and from every exit path
  /// (Escape, focus loss, accepted chord, settings closed, controller disposed).
  Future<void> endCapture() async {
    if (!menuCapture.value || _disposed) {
      return;
    }
    menuCapture.value = false;
    await _bridge.setMenuCapture(false);
  }

  /// Re-reads the runner's state. Opening the settings section calls this so a
  /// chord claimed by another program after launch is reported honestly.
  Future<void> refreshStatus() async {
    if (!supported) {
      _set(status: PrismHotKeyStatus.unsupported);
      return;
    }
    final result = await _bridge.status();
    if (result.error == 'unsupported') {
      _set(status: PrismHotKeyStatus.unsupported);
      return;
    }
    if (result.error != null) {
      // The runner still names the chord it holds, if any. Showing the
      // attempted one here was the mismatch between settings and the system.
      if (result.registered) {
        _activeSpec = result.spec;
        if (result.spec != null) {
          _spec = result.spec!;
        }
        if (!_enabled) {
          _enabled = true;
          store?.writeGlobalHotKeySync(enabled: true, spec: _spec.storageValue);
        }
      } else {
        _activeSpec = null;
        if (_enabled) {
          _enabled = false;
          store?.writeGlobalHotKeySync(
            enabled: false,
            spec: _spec.storageValue,
          );
        }
      }
      _errorCode = result.error;
      _set(status: PrismHotKeyStatus.error);
      return;
    }
    if (result.registered) {
      final active = result.spec;
      if (active != null) {
        _spec = active;
      }
      _activeSpec = active ?? _spec;
      if (!_enabled) {
        // The system holds a chord while the saved switch says off (for
        // example, the runner re-registered it). Align both sides.
        _enabled = true;
        store?.writeGlobalHotKeySync(
          enabled: true,
          spec: _activeSpec!.storageValue,
        );
      }
      _errorCode = null;
      _set(status: PrismHotKeyStatus.active);
      return;
    }
    _activeSpec = null;
    if (_enabled) {
      // The flag says on but the runner holds nothing. Turning the saved flag
      // off keeps the settings switch and the system in the same state; the
      // error explains what happened.
      _enabled = false;
      _errorCode = 'not_registered';
      store?.writeGlobalHotKeySync(enabled: false, spec: _spec.storageValue);
      _set(status: PrismHotKeyStatus.error);
      return;
    }
    _set(status: PrismHotKeyStatus.off);
  }

  void _applyRegistration(PrismHotKeyRegistration result) {
    if (result.ok) {
      _errorCode = null;
      if (result.spec != null) {
        _spec = result.spec!;
      }
      _activeSpec = result.spec ?? _spec;
      _set(status: PrismHotKeyStatus.active);
      return;
    }
    _errorCode = result.error ?? 'registration_failed';
    _set(
      status: result.error == 'unsupported'
          ? PrismHotKeyStatus.unsupported
          : PrismHotKeyStatus.error,
    );
  }

  void _handleNativeActivation() {
    if (_disposed) {
      return;
    }
    _activationCount++;
    notifyListeners();
  }

  void _set({required PrismHotKeyStatus status}) {
    if (_disposed) {
      return;
    }
    _status = status;
    notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    if (menuCapture.value) {
      menuCapture.value = false;
      unawaited(_bridge.setMenuCapture(false));
    }
    _bridge.onActivated = null;
    _bridge.dispose();
    menuCapture.dispose();
    super.dispose();
  }
}
