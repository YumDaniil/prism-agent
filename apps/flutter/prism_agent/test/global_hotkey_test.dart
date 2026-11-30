import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/global_hotkey.dart';
import 'package:prism_agent/core/global_hotkey_controller.dart';
import 'package:prism_agent/core/mode_store.dart';

import 'support/platform_keys.dart';

/// In-memory runner. Mirrors the native contract, including the important
/// part: a refused chord leaves the previous registration untouched.
class _FakeBridge implements PrismHotKeyBridge {
  PrismHotKeySpec? active;
  final Set<PrismHotKeySpec> taken = <PrismHotKeySpec>{};
  int unregisterCalls = 0;
  int registerCalls = 0;
  bool supported = true;
  bool captureSupported = true;
  final List<bool> captureCalls = <bool>[];
  VoidCallback? _onActivated;

  @override
  set onActivated(VoidCallback? callback) => _onActivated = callback;

  void fire() => _onActivated?.call();

  @override
  Future<PrismHotKeyRegistration> register(PrismHotKeySpec spec) async {
    registerCalls++;
    if (!supported) {
      return const PrismHotKeyRegistration(ok: false, error: 'unsupported');
    }
    if (taken.contains(spec)) {
      return PrismHotKeyRegistration(
        ok: false,
        registered: active != null,
        spec: active,
        error: 'hotkey_taken',
      );
    }
    active = spec;
    return PrismHotKeyRegistration(ok: true, registered: true, spec: spec);
  }

  @override
  Future<void> unregister() async {
    unregisterCalls++;
    active = null;
  }

  @override
  Future<PrismHotKeyRegistration> status() async {
    return PrismHotKeyRegistration(
      ok: true,
      registered: active != null,
      spec: active,
    );
  }

  @override
  Future<bool> setMenuCapture(bool active) async {
    captureCalls.add(active);
    return captureSupported;
  }

  @override
  void dispose() {}
}

PrismModeStore _store(Directory dir) {
  return PrismModeStore(file: File('${dir.path}/client-state.json'));
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('parsing and validation', () {
    test('the default chord is ⌥⌘P on macOS and ⌃⌥P elsewhere', () {
      final parsed = PrismHotKeySpec.parse('alt+cmd+p');

      expect(parsed.isOk, isTrue);
      // Every host parses the macOS spelling; only macOS makes it the default.
      // Off macOS the same press is ⌃⌥P, so the printed chord is the host's.
      final defaultIsMac = hostIsMacOS;
      final hostDefault = PrismHotKeySpec.defaultFor(defaultIsMac);
      expect(parsed.spec, hostDefault);
      expect(hostDefault.displayText, defaultIsMac ? '⌥⌘P' : '⌃⌥P');
      expect(
        hostDefault.storageValue,
        defaultIsMac ? 'alt+cmd+p' : 'ctrl+alt+p',
      );
      expect(
        PrismHotKeySpec.defaultSpec,
        PrismHotKeySpec.defaultFor(hostIsMacOS),
      );
    });

    test('modifier order and aliases do not matter', () {
      // Option plus the host's Command key, spelled every way the recorder and
      // a person can write it: ⇧-free, one Alt, one command modifier.
      final hostCommand = hostIsMacOS ? 'cmd' : 'ctrl';
      for (final raw in <String>[
        '$hostCommand+alt+p',
        '${hostCommand.toUpperCase()}+ALT+P',
        hostIsMacOS ? 'command+option+p' : 'ctrl+option+p',
        hostIsMacOS ? '⌥⌘P' : '⌃⌥P',
      ]) {
        expect(
          PrismHotKeySpec.parse(raw).spec,
          PrismHotKeySpec.defaultFor(hostIsMacOS),
          reason: raw,
        );
      }
    });

    test('a chord without ⌘, ⌥ or ⌃ is rejected', () {
      for (final raw in <String>['p', 'shift+p']) {
        final result = PrismHotKeySpec.parse(raw);
        expect(result.spec, isNull, reason: raw);
        expect(result.error, PrismHotKeyError.missingModifier, reason: raw);
      }
      expect(
        PrismHotKeySpec.parse('ctrl+shift+').error,
        PrismHotKeyError.missingKey,
      );
    });

    test('⌘Q is reserved, ⌥⌘Q is not', () {
      expect(PrismHotKeySpec.parse('cmd+q').error, PrismHotKeyError.reserved);
      expect(
        PrismHotKeySpec.parse('shift+cmd+q').error,
        PrismHotKeyError.reserved,
      );
      expect(PrismHotKeySpec.parse('alt+cmd+q').isOk, isTrue);
    });

    test('an unknown key is refused instead of guessed', () {
      expect(
        PrismHotKeySpec.parse('alt+cmd+hyper').error,
        PrismHotKeyError.unknownKey,
      );
      final capture = PrismHotKeySpec.capture(
        PhysicalKeyboardKey.f20,
        control: false,
        alt: true,
        shift: false,
        meta: true,
      );
      expect(capture.error, PrismHotKeyError.unknownKey);
    });

    test('a recorded physical key becomes the ANSI label', () {
      final capture = PrismHotKeySpec.capture(
        PhysicalKeyboardKey.keyK,
        control: false,
        alt: true,
        shift: false,
        meta: true,
      );

      expect(capture.spec!.key, 'K');
      expect(capture.spec!.displayText, '⌥⌘K');
      expect(capture.spec!.storageValue, 'alt+cmd+k');
    });
  });

  group('client-state.json', () {
    test('writes the exact keys and restores both values', () async {
      final dir = Directory.systemTemp.createTempSync('prism-hotkey-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      final store = _store(dir);

      store.writeGlobalHotKeySync(enabled: false, spec: 'alt+cmd+k');

      final decoded = jsonDecode(
        await File('${dir.path}/client-state.json').readAsString(),
      ) as Map<String, dynamic>;
      expect(decoded['global_hotkey_enabled'], isFalse);
      expect(decoded['global_hotkey_spec'], 'alt+cmd+k');

      final restored = store.readGlobalHotKeySync();
      expect(restored.enabled, isFalse);
      expect(restored.spec, 'alt+cmd+k');
    });

    test('a missing flag means on and the default chord', () {
      final dir = Directory.systemTemp.createTempSync('prism-hotkey-missing-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });

      final restored = _store(dir).readGlobalHotKeySync();
      expect(restored.enabled, isTrue);
      expect(restored.spec, isNull);
    });
  });

  group('controller', () {
    test('starts registered when the saved flag is on', () async {
      final dir = Directory.systemTemp.createTempSync('prism-hotkey-start-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      final store = _store(dir)
        ..writeGlobalHotKeySync(enabled: true, spec: 'alt+cmd+k');
      final bridge = _FakeBridge();
      final controller = PrismGlobalHotKeyController(
        store: store,
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);

      await controller.start();

      expect(bridge.active, PrismHotKeySpec.parse('alt+cmd+k').spec);
      expect(controller.status, PrismHotKeyStatus.active);
      expect(controller.spec.displayText, '⌥⌘K');
    });

    test('a saved off flag does not claim a chord', () async {
      final dir = Directory.systemTemp.createTempSync('prism-hotkey-off-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      final store = _store(dir)
        ..writeGlobalHotKeySync(enabled: false, spec: 'alt+cmd+p');
      final bridge = _FakeBridge();
      final controller = PrismGlobalHotKeyController(
        store: store,
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);

      await controller.start();

      expect(bridge.registerCalls, 0);
      expect(controller.status, PrismHotKeyStatus.off);
    });

    test('toggling off unregisters and persists the switch', () async {
      final dir = Directory.systemTemp.createTempSync('prism-hotkey-toggle-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      final store = _store(dir);
      final bridge = _FakeBridge();
      final controller = PrismGlobalHotKeyController(
        store: store,
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);

      expect(await controller.setEnabled(false), isTrue);
      expect(bridge.unregisterCalls, 1);
      expect(controller.status, PrismHotKeyStatus.off);
      expect(store.readGlobalHotKeySync().enabled, isFalse);

      expect(await controller.setEnabled(true), isTrue);
      expect(bridge.active, PrismHotKeySpec.defaultSpec);
      expect(store.readGlobalHotKeySync().enabled, isTrue);
    });

    test('an occupied chord keeps the previous one working', () async {
      final dir = Directory.systemTemp.createTempSync('prism-hotkey-taken-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      final store = _store(dir);
      final bridge = _FakeBridge();
      final controller = PrismGlobalHotKeyController(
        store: store,
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);
      await controller.start();

      final occupied = PrismHotKeySpec.parse('alt+cmd+k').spec!;
      bridge.taken.add(occupied);

      expect(await controller.applySpec(occupied), isFalse);

      expect(bridge.active, PrismHotKeySpec.defaultSpec);
      expect(controller.spec, PrismHotKeySpec.defaultSpec);
      expect(controller.activeSpec, PrismHotKeySpec.defaultSpec);
      expect(controller.status, PrismHotKeyStatus.error);
      expect(controller.errorCode, 'hotkey_taken');
      expect(store.readGlobalHotKeySync().spec, isNull);
    });

    test('a refused first registration leaves nothing claimed', () async {
      final dir = Directory.systemTemp.createTempSync('prism-hotkey-first-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      // The stored chord is the host's: `defaultSpec` is ⌥⌘P on macOS and
      // ⌃⌥P elsewhere, and a file naming the other platform's chord would be
      // a different (valid) one.
      final store = _store(dir)..writeGlobalHotKeySync(
        enabled: false,
        spec: PrismHotKeySpec.defaultSpec.storageValue,
      );
      final bridge = _FakeBridge()..taken.add(PrismHotKeySpec.defaultSpec);
      final controller = PrismGlobalHotKeyController(
        store: store,
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);

      expect(await controller.setEnabled(true), isFalse);

      expect(controller.enabled, isFalse);
      expect(controller.activeSpec, isNull);
      expect(controller.errorCode, 'hotkey_taken');
      expect(store.readGlobalHotKeySync().enabled, isFalse);
    });

    test('an accepted chord is registered and saved', () async {
      final dir = Directory.systemTemp.createTempSync('prism-hotkey-accept-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      final store = _store(dir);
      final bridge = _FakeBridge();
      final controller = PrismGlobalHotKeyController(
        store: store,
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);
      await controller.start();

      final next = PrismHotKeySpec.parse('ctrl+alt+k').spec!;
      expect(await controller.applySpec(next), isTrue);
      expect(bridge.active, next);
      expect(controller.spec, next);
      expect(store.readGlobalHotKeySync().spec, 'ctrl+alt+k');
    });

    test('reset returns to ⌥⌘P', () async {
      final dir = Directory.systemTemp.createTempSync('prism-hotkey-reset-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      final store = _store(dir);
      final bridge = _FakeBridge();
      final controller = PrismGlobalHotKeyController(
        store: store,
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);
      await controller.start();
      await controller.applySpec(PrismHotKeySpec.parse('alt+cmd+k').spec!);

      expect(await controller.reset(), isTrue);
      expect(controller.spec, PrismHotKeySpec.defaultSpec);
      expect(bridge.active, PrismHotKeySpec.defaultSpec);
    });

    test('the runner activation reaches the listener', () async {
      final bridge = _FakeBridge();
      final controller = PrismGlobalHotKeyController(
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);
      var notifications = 0;
      controller.addListener(() => notifications++);
      expect(controller.activationCount, 0);

      bridge.fire();

      expect(controller.activationCount, 1);
      expect(notifications, 1);
    });

    test('a corrupt saved chord falls back and heals the file', () async {
      final dir = Directory.systemTemp.createTempSync('prism-hotkey-corrupt-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      final store = _store(dir)
        ..writeGlobalHotKeySync(enabled: true, spec: 'alt+cmd+hyper');
      final bridge = _FakeBridge();
      final controller = PrismGlobalHotKeyController(
        store: store,
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);

      expect(controller.spec, PrismHotKeySpec.defaultSpec);
      expect(controller.specRecovered, isTrue);

      await controller.start();

      expect(bridge.active, PrismHotKeySpec.defaultSpec);
      expect(controller.status, PrismHotKeyStatus.active);
      // The healed value is the platform default, not the macOS one.
      expect(
        store.readGlobalHotKeySync().spec,
        PrismHotKeySpec.defaultSpec.storageValue,
      );
      expect(controller.specRecovered, isTrue);
    });

    test('a failed startup registration turns the saved switch off', () async {
      final dir = Directory.systemTemp.createTempSync(
        'prism-hotkey-start-fail-',
      );
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      final spec = PrismHotKeySpec.parse('alt+cmd+k').spec!;
      final store = _store(dir)
        ..writeGlobalHotKeySync(enabled: true, spec: spec.storageValue);
      final bridge = _FakeBridge()..taken.add(spec);
      final controller = PrismGlobalHotKeyController(
        store: store,
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);

      await controller.start();

      expect(controller.status, PrismHotKeyStatus.error);
      expect(controller.errorCode, 'hotkey_taken');
      expect(controller.enabled, isFalse);
      expect(controller.activeSpec, isNull);
      final saved = store.readGlobalHotKeySync();
      expect(saved.enabled, isFalse);
      expect(saved.spec, 'alt+cmd+k');
    });

    test('re-enabling an active shortcut registers it once', () async {
      final dir = Directory.systemTemp.createTempSync('prism-hotkey-twice-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      final store = _store(dir);
      final bridge = _FakeBridge();
      final controller = PrismGlobalHotKeyController(
        store: store,
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);

      await controller.start();
      expect(await controller.setEnabled(true), isTrue);

      expect(bridge.registerCalls, 1);
      expect(controller.status, PrismHotKeyStatus.active);
    });

    test('switching chords leaves only the newest registration', () async {
      final dir = Directory.systemTemp.createTempSync('prism-hotkey-switch-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      final store = _store(dir);
      final bridge = _FakeBridge();
      final controller = PrismGlobalHotKeyController(
        store: store,
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);
      await controller.start();

      final first = PrismHotKeySpec.parse('alt+cmd+k').spec!;
      final second = PrismHotKeySpec.parse('ctrl+alt+j').spec!;
      expect(await controller.applySpec(first), isTrue);
      expect(await controller.applySpec(second), isTrue);

      expect(bridge.active, second);
      expect(controller.activeSpec, second);
      expect(controller.spec, second);
      expect(store.readGlobalHotKeySync().spec, 'ctrl+alt+j');
    });

    test('capture suspends and restores the menu exactly once', () async {
      final bridge = _FakeBridge();
      final controller = PrismGlobalHotKeyController(
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);

      expect(await controller.beginCapture(), isTrue);
      expect(await controller.beginCapture(), isTrue);
      expect(controller.menuCapture.value, isTrue);
      expect(bridge.captureCalls, <bool>[true]);

      await controller.endCapture();
      await controller.endCapture();

      expect(controller.menuCapture.value, isFalse);
      expect(bridge.captureCalls, <bool>[true, false]);
    });

    test('a runner that cannot suspend capture refuses to record', () async {
      final bridge = _FakeBridge()..captureSupported = false;
      final controller = PrismGlobalHotKeyController(
        bridge: bridge,
        supported: true,
      );
      addTearDown(controller.dispose);

      expect(await controller.beginCapture(), isFalse);
      expect(controller.menuCapture.value, isFalse);
      expect(bridge.captureCalls, <bool>[true]);
    });

    test('disposing during capture restores the menu', () async {
      final bridge = _FakeBridge();
      final controller = PrismGlobalHotKeyController(
        bridge: bridge,
        supported: true,
      );

      await controller.beginCapture();
      expect(bridge.captureCalls, <bool>[true]);

      controller.dispose();
      await Future<void>.delayed(Duration.zero);

      expect(bridge.captureCalls, <bool>[true, false]);
    });

    test(
      'refresh reports a lost registration and turns the switch off',
      () async {
        final dir = Directory.systemTemp.createTempSync('prism-hotkey-lost-');
        addTearDown(() {
          if (dir.existsSync()) {
            dir.deleteSync(recursive: true);
          }
        });
        final store = _store(dir);
        final bridge = _FakeBridge();
        final controller = PrismGlobalHotKeyController(
          store: store,
          bridge: bridge,
          supported: true,
        );
        addTearDown(controller.dispose);
        await controller.start();
        expect(controller.enabled, isTrue);

        // The runner lost the chord (for example, the window was closed and
        // reopened without a new registration).
        bridge.active = null;
        await controller.refreshStatus();

        expect(controller.status, PrismHotKeyStatus.error);
        expect(controller.errorCode, 'not_registered');
        expect(controller.enabled, isFalse);
        expect(store.readGlobalHotKeySync().enabled, isFalse);
      },
    );

    test('a non-macOS host reports unsupported, never "assigned"', () async {
      final bridge = _FakeBridge()..supported = false;
      final controller = PrismGlobalHotKeyController(
        bridge: bridge,
        supported: false,
      );
      addTearDown(controller.dispose);

      await controller.start();

      expect(controller.status, PrismHotKeyStatus.unsupported);
      expect(bridge.registerCalls, 0);
    });

    test('the prism/hotkey channel receives register on toggle', () async {
      final dir = Directory.systemTemp.createTempSync('prism-hotkey-channel-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      final store = _store(dir)
        ..writeGlobalHotKeySync(enabled: false, spec: 'alt+cmd+p');
      final calls = <MethodCall>[];
      const channel = MethodChannel('prism/hotkey');
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async {
            calls.add(call);
            if (call.method == 'register') {
              return <String, Object?>{
                'ok': true,
                'registered': true,
                'spec': call.arguments,
              };
            }
            return <String, Object?>{'ok': true, 'registered': false};
          });
      addTearDown(
        () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
            .setMockMethodCallHandler(channel, null),
      );
      final controller = PrismGlobalHotKeyController(
        store: store,
        bridge: PrismMethodChannelHotKeyBridge(),
        supported: true,
      );
      addTearDown(controller.dispose);

      await controller.setEnabled(true);

      final register = calls.firstWhere((call) => call.method == 'register');
      final arguments = (register.arguments as Map).cast<String, Object?>();
      expect(arguments['key'], 'P');
      expect(arguments['alt'], isTrue);
      expect(arguments['meta'], isTrue);
      expect(arguments['control'], isFalse);
      expect(controller.status, PrismHotKeyStatus.active);
    });

    test('the prism/hotkey channel carries begin and end capture', () async {
      final calls = <MethodCall>[];
      const channel = MethodChannel('prism/hotkey');
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async {
            calls.add(call);
            return <String, Object?>{'ok': true, 'registered': false};
          });
      addTearDown(
        () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
            .setMockMethodCallHandler(channel, null),
      );
      final controller = PrismGlobalHotKeyController(
        bridge: PrismMethodChannelHotKeyBridge(),
        supported: true,
      );
      addTearDown(controller.dispose);

      expect(await controller.beginCapture(), isTrue);
      await controller.endCapture();

      expect(calls.map((call) => call.method), <String>[
        'beginCapture',
        'endCapture',
      ]);
    });

    test(
      'a missing channel is a capability gap, not an occupied chord',
      () async {
        final dir = Directory.systemTemp.createTempSync('prism-hotkey-gap-');
        addTearDown(() {
          if (dir.existsSync()) {
            dir.deleteSync(recursive: true);
          }
        });
        final store = _store(dir);
        final controller = PrismGlobalHotKeyController(
          store: store,
          bridge: PrismMethodChannelHotKeyBridge(),
          supported: true,
        );
        addTearDown(controller.dispose);

        await controller.start();

        expect(controller.status, PrismHotKeyStatus.unsupported);
      },
    );
  });
}
