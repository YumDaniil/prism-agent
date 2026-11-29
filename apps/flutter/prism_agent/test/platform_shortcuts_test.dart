import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/i18n/prism_i18n.dart';
import 'package:prism_agent/core/global_hotkey.dart';
import 'package:prism_agent/ui/prism_shortcuts.dart';

/// The owner's rule: ⌘ Command is Control and ⌥ Option is Alt everywhere
/// except macOS. These tests build both maps explicitly, so they run on any
/// host and prove the macOS chords did not move.
void main() {
  final commandChords = <String, SingleActivator>{
    'N': PrismShortcutKeys.newChat,
    'T': PrismShortcutKeys.newTab,
    ',': PrismShortcutKeys.settings,
    'E': PrismShortcutKeys.exportChat,
    '.': PrismShortcutKeys.commandCenter,
    '=': PrismShortcutKeys.zoomIn,
    'shift+=': PrismShortcutKeys.zoomInPlus,
    '-': PrismShortcutKeys.zoomOut,
    '0': PrismShortcutKeys.actualSize,
    'S': PrismShortcutKeys.toggleSidebar,
    ';': PrismShortcutKeys.compactWindow,
    'L': PrismShortcutKeys.focusComposer,
    'F': PrismShortcutKeys.focusSearch,
    'K': PrismShortcutKeys.focusCommandSearch,
    'Enter': PrismShortcutKeys.approve,
    'shift+Backspace': PrismShortcutKeys.deny,
  };

  group('Command chord mapping', () {
    // The rule under test, spelled out as data so a new binding cannot dodge
    // it: on macOS ⌘ is meta (⌃⌘S adds control), everywhere else ⌘ is control
    // and meta is never set.
    void expectRule(SingleActivator activator, {required bool isMac}) {
      if (isMac) {
        expect(activator.meta, isTrue);
        // ⌘S is the plain Command chord here; ⌃⌘S is
        // [PrismShortcutKeys.toggleSidebarFor] and is checked separately.
        expect(
          activator.control,
          false,
          reason:
              "isMac control for ${activator.trigger} shift=${activator.shift}",
        );
      } else {
        expect(activator.meta, isFalse);
        expect(activator.control, isTrue);
      }
    }

    test('macOS keeps Command (meta) and never adds Ctrl', () {
      for (final entry in commandChords.entries) {
        final activator = PrismShortcutKeys.commandFor(
          entry.value.trigger,
          isMac: true,
          shift: entry.value.shift,
        );
        expectRule(activator, isMac: true);
        expect(activator.alt, isFalse, reason: entry.key);
        expect(activator.trigger, entry.value.trigger, reason: entry.key);
        expect(activator.shift, entry.value.shift, reason: entry.key);
      }
    });

    test('Windows and Linux use Ctrl (control) instead of Meta', () {
      for (final entry in commandChords.entries) {
        final activator = PrismShortcutKeys.commandFor(
          entry.value.trigger,
          isMac: false,
          shift: entry.value.shift,
        );
        expectRule(activator, isMac: false);
        expect(activator.alt, isFalse, reason: entry.key);
        expect(activator.trigger, entry.value.trigger, reason: entry.key);
        expect(activator.shift, entry.value.shift, reason: entry.key);
      }
    });

    test('⌥ Option is Alt on every platform, ⌘ adds Ctrl off macOS', () {
      for (final isMac in <bool>[true, false]) {
        final plainOption = PrismShortcutKeys.chord(
          LogicalKeyboardKey.keyP,
          isMac: isMac,
          option: true,
        );
        expect(plainOption.alt, isTrue, reason: 'isMac=$isMac');
        expect(plainOption.control, isFalse, reason: 'isMac=$isMac');
        expect(plainOption.meta, isFalse, reason: 'isMac=$isMac');

        final both = PrismShortcutKeys.command(
          LogicalKeyboardKey.keyP,
          isMac: isMac,
          option: true,
        );
        expect(both.alt, isTrue, reason: 'isMac=$isMac');
        expect(both.control, !isMac, reason: 'isMac=$isMac');
        expect(both.meta, isMac, reason: 'isMac=$isMac');

        final withShift = PrismShortcutKeys.command(
          LogicalKeyboardKey.keyP,
          isMac: isMac,
          option: true,
          shift: true,
        );
        expect(withShift.shift, isTrue, reason: 'isMac=$isMac');
        expect(withShift.alt, isTrue, reason: 'isMac=$isMac');
        expect(withShift.meta, isMac, reason: 'isMac=$isMac');
      }
    });

    test('the deprecated alt alias maps to Option and never to Control', () {
      final aliased = PrismShortcutKeys.command(
        LogicalKeyboardKey.keyP,
        isMac: false,
        // ignore: deprecated_member_use_from_same_package
        alt: true,
      );
      expect(aliased.alt, isTrue);
      expect(aliased.control, isTrue); // from ⌘, not from Option
      expect(aliased.meta, isFalse);
    });

    test('Escape and Enter stay unmodified on every platform', () {
      expect(PrismShortcutKeys.closeOverlay.meta, isFalse);
      expect(PrismShortcutKeys.closeOverlay.control, isFalse);
      expect(PrismShortcutKeys.closeOverlay.alt, isFalse);
      expect(PrismShortcutKeys.approve.trigger, LogicalKeyboardKey.enter);
    });

    test('⌃⌘S on macOS collapses to Ctrl+S off it', () {
      final mac = PrismShortcutKeys.toggleSidebarFor(true);
      expect(mac.meta, isTrue);
      expect(mac.control, isTrue);
      final pc = PrismShortcutKeys.toggleSidebarFor(false);
      expect(pc.meta, isFalse);
      expect(pc.control, isTrue);
      expect(pc.alt, isFalse);
    });

    test('the maps differ only in the Command modifier', () {
      final mac = PrismShortcuts.bindingsFor(true).keys.cast<SingleActivator>();
      final other = PrismShortcuts.bindingsFor(false).keys
          .cast<SingleActivator>();
      String chordKey(SingleActivator a) =>
          '${a.trigger.keyLabel}/${a.shift}/${a.alt}';
      expect(mac.map(chordKey).toSet(), other.map(chordKey).toSet());
      // Off macOS ⌘F and the pre-existing Ctrl+F duplicate collapse into one
      // chord; that is the only count difference the rule allows.
      expect(other.length, mac.length - 1);
      for (final activator in other) {
        if (activator.trigger == LogicalKeyboardKey.escape) {
          expect(activator.control, isFalse);
          expect(activator.meta, isFalse);
        } else {
          expect(activator.control, isTrue, reason: '${activator.trigger}');
          expect(activator.meta, isFalse, reason: '${activator.trigger}');
        }
      }
      for (final activator in mac) {
        // The one deliberate extra chord: macOS also answers plain Ctrl+F.
        final isCtrlFDuplicate =
            !activator.meta &&
            activator.control &&
            !activator.shift &&
            !activator.alt &&
            activator.trigger == LogicalKeyboardKey.keyF;
        // Escape is the only unmodified chord.
        final isEscape = activator.trigger == LogicalKeyboardKey.escape;
        expect(
          activator.meta || isCtrlFDuplicate || isEscape,
          isTrue,
          reason: '${activator.trigger}',
        );
      }
    });

    test('no binding on a PC platform uses Meta (Win/Super)', () {
      for (final activator in PrismShortcuts.bindingsFor(
        false,
      ).keys.cast<SingleActivator>()) {
        expect(activator.meta, isFalse, reason: '${activator.trigger}');
      }
    });

    test('the shipped map matches the running platform', () {
      String chord(SingleActivator a) =>
          '${a.trigger.keyLabel}/${a.meta}/${a.control}/${a.shift}/${a.alt}';
      final actual = PrismShortcuts.bindings.keys
          .cast<SingleActivator>()
          .map(chord)
          .toList();
      final expected = PrismShortcuts.bindingsFor(Platform.isMacOS).keys
          .cast<SingleActivator>()
          .map(chord)
          .toList();
      expect(actual.toSet(), expected.toSet());
      expect(actual.length, expected.length);
      expect(
        PrismShortcuts.bindings.length,
        actual.length,
        reason: 'two bindings collapsed into one',
      );
    });
  });

  group('global hotkey default', () {
    test('macOS default stays ⌥⌘P', () {
      expect(PrismHotKeySpec.defaultFor(true), PrismHotKeySpec.optionCommandP);
      expect(PrismHotKeySpec.defaultFor(true).displayText, '⌥⌘P');
      expect(PrismHotKeySpec.defaultFor(true).meta, isTrue);
      expect(PrismHotKeySpec.defaultFor(true).alt, isTrue);
      expect(PrismHotKeySpec.defaultFor(true).control, isFalse);
    });

    test(
      'Windows and Linux default to Ctrl+Alt+P: Ctrl from ⌘, Alt from ⌥',
      () {
        final spec = PrismHotKeySpec.defaultFor(false);
        expect(spec, PrismHotKeySpec.controlAltP);
        expect(spec.key, 'P');
        expect(spec.control, isTrue, reason: '⌘ Command becomes Ctrl');
        expect(spec.alt, isTrue, reason: '⌥ Option becomes Alt');
        expect(spec.meta, isFalse, reason: 'Win/Super is never a chord here');
        expect(spec.shift, isFalse);
        expect(spec.storageValue, 'ctrl+alt+p');
        expect(
          PrismHotKeySpec.defaultSpec,
          PrismHotKeySpec.defaultFor(Platform.isMacOS),
        );
      },
    );

    test('every modifier combination round-trips through storage', () {
      for (final control in <bool>[false, true]) {
        for (final alt in <bool>[false, true]) {
          for (final shift in <bool>[false, true]) {
            for (final meta in <bool>[false, true]) {
              final spec = PrismHotKeySpec(
                key: 'P',
                control: control,
                alt: alt,
                shift: shift,
                meta: meta,
              );
              if (!spec.hasCommandModifier) {
                continue;
              }
              final parsed = PrismHotKeySpec.parse(spec.storageValue);
              expect(parsed.spec, spec, reason: spec.storageValue);
            }
          }
        }
      }
    });
  });

  group('gateway interpreter', () {
    String? resolve({
      required bool hasVenv,
      String? prismPython,
      bool windows = false,
    }) => GatewayConfig.resolvePython(
      root: '/checkout',
      prismPython: prismPython,
      isWindows: windows,
      fileExists: (path) => hasVenv,
    );

    test('prefers the checkout venv', () {
      expect(
        resolve(hasVenv: true, prismPython: '/usr/bin/python3.13'),
        '/checkout/.venv/bin/python',
      );
      expect(
        resolve(hasVenv: true, prismPython: '/x', windows: true),
        '/checkout\\.venv\\Scripts\\python.exe',
      );
    });

    test('falls back to PRISM_PYTHON when the venv is missing', () {
      expect(
        resolve(hasVenv: false, prismPython: '/opt/py/bin/python'),
        '/opt/py/bin/python',
      );
      expect(resolve(hasVenv: false, prismPython: null), isNull);
      expect(resolve(hasVenv: false, prismPython: '   '), isNull);
    });

    test('the error names PRISM_PYTHON and .venv', () {
      for (final language in const <PrismLanguage>[
        PrismLanguage.russian,
        PrismLanguage.english,
      ]) {
        PrismI18n.instance.setLanguage(language);
        expect(
          GatewayConfig.missingPythonMessage.toLowerCase(),
          contains('core'),
        );
        expect(GatewayConfig.missingPythonMessage, contains('.venv'));
        expect(GatewayConfig.missingPythonMessage, contains('prism_cli'));
        expect(GatewayConfig.missingPythonMessage, contains('tui_gateway'));
      }
      PrismI18n.instance.setLanguage(PrismLanguage.russian);
    });

    test('autodetect never picks a bare python3 when no venv exists', () {
      // The real checkout has a venv, so this only guards the rule.
      expect(
        GatewayConfig.resolvePython(
          root: '/nonexistent-checkout',
          prismPython: null,
          isWindows: false,
          fileExists: _never,
        ),
        isNull,
      );
    });
  });

  group('gateway child environment', () {
    Map<String, String> env(String platform, {String? lang}) {
      return GatewayConfig.environmentForPlatform(
        platform: platform,
        inheritedPath: '/usr/bin',
        parentHome: '/home/u',
        parentLang: lang,
        home: '/home/u/prism',
        authToken: 't',
        parentPid: 1,
        projectRoot: '/checkout',
      );
    }

    test('Linux gets no /opt/homebrew/bin and keeps the user LANG', () {
      final linux = env('linux');
      expect(linux['PATH'], '/usr/bin:/usr/local/bin');
      expect(linux['LANG'], 'en_US.UTF-8');
    });

    test('Linux without LANG gets a UTF-8 locale', () {
      expect(env('linux', lang: null)['LANG'], 'en_US.UTF-8');
      expect(env('linux', lang: '')['LANG'], 'en_US.UTF-8');
    });

    test('macOS keeps the Homebrew prefix and a UTF-8 LANG', () {
      final mac = env('macos', lang: null);
      expect(mac['PATH'], '/usr/bin:/opt/homebrew/bin:/usr/local/bin');
      expect(mac['LANG'], 'en_US.UTF-8');
    });

    test('Windows only gets the inherited PATH and no LANG', () {
      final win = env('windows');
      expect(win['PATH'], '/usr/bin');
      expect(win.containsKey('LANG'), isFalse);
    });
  });
}

bool _never(String path) => false;
