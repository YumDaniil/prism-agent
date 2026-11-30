import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'sidebar_panel.dart';

/// The modifier that stands for «Command» on the host running the test.
///
/// Production maps ⌘ to Command on macOS and to Ctrl everywhere else
/// (`PrismShortcutKeys`), and `Platform.isMacOS` — not a faked
/// `defaultTargetPlatform` — is what it reads. A test that presses the literal
/// `metaLeft` therefore exercises the macOS chord only: on Windows (and on
/// Linux CI, should it ever run there) Meta is the Win/Super key, the binding
/// never fires, and the failure has nothing to do with the code under test.
///
/// This is a helper library, not a test file: it has no `main`, so the Dart
/// test runner never loads it as a suite.
LogicalKeyboardKey get commandModifier =>
    _fromPlatform(isMac: Platform.isMacOS);

/// Whether the host is macOS, spelled once so every suite agrees.
bool get hostIsMacOS => Platform.isMacOS;

/// The mapping itself, out of the host so it can be read and proved on any host.
LogicalKeyboardKey _fromPlatform({required bool isMac}) =>
    isMac ? LogicalKeyboardKey.metaLeft : LogicalKeyboardKey.controlLeft;

/// Holds [commandModifier] down, sends [key], and releases the modifier again,
/// settling the frame afterwards. The shape 39 tests used to hand-roll.
Future<void> pressCommandKey(
  WidgetTester tester,
  LogicalKeyboardKey key, {
  LogicalKeyboardKey? modifier,
}) async {
  final held = modifier ?? commandModifier;
  await tester.sendKeyDownEvent(held);
  await tester.sendKeyEvent(key);
  await tester.sendKeyUpEvent(held);
  await tester.pumpAndSettle();
}

/// Whether a whole Prism Core checkout exists at [root].
///
/// `flutter test` on a CI runner has the client only: no `.venv`, no Python
/// dependencies, and `GatewayConfig.autodetect` in `PrismAgentApp` therefore
/// shows `PrismCorePickerScreen` instead of a workspace. A suite that pumps the
/// whole app and then looks for chat or settings widgets cannot pass there no
/// matter what the code does. The check reads the disk, not the platform, so a
/// runner that does have a core (a developer machine) still runs the suite.
bool hasPrismCore([String? root]) =>
    findPrismCoreRoot(root ?? Directory.current.path) != null;

/// The first folder at or above [from] that holds a core checkout, or null.
String? findPrismCoreRoot(String from) {
  var current = Directory(from).absolute;
  for (var depth = 0; depth < 16; depth++) {
    if (File('${current.path}/prism_cli/main.py').existsSync() &&
        Directory('${current.path}/tui_gateway').existsSync() &&
        (File('${current.path}/.venv/bin/python').existsSync() ||
            File('${current.path}/.venv/Scripts/python.exe').existsSync())) {
      return current.path;
    }
    final parent = current.parent;
    if (parent.path == current.path) {
      return null;
    }
    current = parent;
  }
  return null;
}

/// Why a whole-app suite must be skipped on this machine, or null to run it.
///
/// Pass it as `skip:` on the test: the message is what the runner prints, so it
/// says «no core here» instead of leaving a silent green.
String? get skipWithoutPrismCore => hasPrismCore()
    ? null
    : 'no Prism Core checkout on this machine: PrismAgentApp would show '
          'the core picker instead of a workspace';

/// Opens Settings from the floating chat panel's bottom destination.
///
/// The panel covers the workspace with its barrier, so it is opened first;
/// then the settings destination is tapped until the settings window appears.
/// The destination sits under the panel's navigator at some viewport heights,
/// so a single tap can land on the panel instead of the button — the first
/// frame after a restart is the fragile one. Idempotent: when Settings is
/// already open it does nothing.
///
/// The header's toggle is only pressed when the panel's destination is not in
/// the tree at all (the launch preference asked for a hidden panel). Pressing
/// it unconditionally closed a panel that was already open: the header reports
/// it as visible from the first frame, before the overlay panel has settled.
///
/// This lives here, not in each suite, because every suite had grown its own
/// retry loop and a Windows-only tap miss then failed a different set of tests.
Future<void> openSettingsPanel(WidgetTester tester) async {
  const settingsWindow = Key('settings_window');
  if (find.byKey(settingsWindow).evaluate().isNotEmpty) {
    return;
  }
  // The shortcut always works; the floating panel and its destination do not
  // exist in a compact window, so try the reliable door first.
  await pressCommandKey(tester, LogicalKeyboardKey.comma);
  if (find.byKey(settingsWindow).evaluate().isNotEmpty) {
    return;
  }
  await openChatPanel(tester);
  const settingsButton = Key('sidebar_settings');
  final button = find.byKey(settingsButton);
  if (button.evaluate().isEmpty) {
    throw StateError('the chat panel has no settings destination');
  }
  for (
    var attempt = 0;
    attempt < 10 && find.byKey(settingsWindow).evaluate().isEmpty;
    attempt++
  ) {
    await tester.ensureVisible(button);
    await tester.pumpAndSettle();
    await tester.tap(button, warnIfMissed: false);
    await tester.pumpAndSettle();
  }
  expect(
    find.byKey(settingsWindow),
    findsOneWidget,
    reason: 'the settings window did not open from the sidebar destination',
  );
}
