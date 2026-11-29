// One-shot device check for `prism/hotkey` on Linux.
//
// It runs the real app (and therefore the real GTK runner, which answers
// `prism/hotkey` with the shipping XGrabKey code) in an X11 session and prints
// live answers on stdout, one per line, so the transcript itself is the
// evidence:
//
//   STATE register ok=true registered=true spec=ctrl+alt+p
//   STATE status   ok=true registered=true spec=ctrl+alt+p
//   STATE taken    ok=false registered=false error=hotkey_taken
//   STATE restore  ok=true registered=true
//   STATE off      ok=true registered=true|false
//
// Step `taken` needs a competing program to hold Ctrl+Alt+P first; the
// launcher script on the server starts such an occupier between phases.
import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:prism_agent/core/global_hotkey.dart';
import 'package:prism_agent/core/global_hotkey_controller.dart';

Future<void> main(List<String> args) async {
  WidgetsFlutterBinding.ensureInitialized();
  final bridge = PrismMethodChannelHotKeyBridge();
  final spec = PrismHotKeySpec.defaultSpec;
  final phases = <String>[
    if (!args.contains('--hold')) 'off',
    'register',
    'status',
    'taken',
    'restore',
    if (!args.contains('--hold')) 'off',
  ];
  final log = File('${Directory.systemTemp.path}/prism_hotkey_device.log');

  Future<void> state(String phase, PrismHotKeyRegistration answer) async {
    final line =
        'STATE $phase ok=${answer.ok} registered=${answer.registered} '
        'error=${answer.error ?? '-'} '
        'spec=${answer.spec?.storageValue ?? '-'} '
        'detail=${answer.detail ?? '-'}';
    stdout.writeln(line);
    await log.writeAsString('$line\n', mode: FileMode.append, flush: true);
  }

  Process? syncOccupier;
  await log.writeAsString('START platform=${Platform.operatingSystem}\n');
  // Right after `register`, hand the chord to a competing client so the next
  // `register` hits the real X BadAccess path.
  Future<void> runOccupier() async {
    // A child process is a separate X client capture: it holds the chord while
    // it lives, and its exit releases the grab before the next phase.
    // A copy of the session's Xauthority: a competing client must be a real
    // second X connection, otherwise Xlib reuses this process's connection and
    // Xwayland absorbs the duplicate grab instead of raising BadAccess.
    final occupier = await Process.start(
        'python3', ['/tmp/xprobe.py', 'occupy', '30'],
        environment: {
          'DISPLAY': Platform.environment['DISPLAY'] ?? ':0',
          'XAUTHORITY': '/tmp/own-xauth/Xauthority',
        });
    await Future<void>.delayed(const Duration(milliseconds: 1200));
    syncOccupier = occupier;
  }

  for (final phase in phases) {
    switch (phase) {
      case 'register':
        await state(phase, await bridge.register(spec));
        await runOccupier();
      case 'status':
        await state(phase, await bridge.status());
      case 'taken':
        await state(phase, await bridge.register(spec));
        syncOccupier?.kill();
        syncOccupier = null;
        await Future<void>.delayed(const Duration(milliseconds: 800));
      case 'restore':
        // The occupier is gone; the same chord must come back without leaving
        // a half-grab behind.
        await state(phase, await bridge.register(spec));
        // Leave Prism's own grab behind so a launcher can send Ctrl+Alt+P with
        // XTEST and observe the window being raised (`restore` holds it).
      case 'off':
        await bridge.unregister();
        await state(phase, await bridge.status());
    }
    await Future<void>.delayed(const Duration(milliseconds: 400));
  }
  // `--hold=N` keeps the window alive with the chord registered so a
  // launcher can press it from outside and observe the raise.
  final hold = args
      .where((arg) => arg.startsWith('--hold='))
      .map((arg) => int.tryParse(arg.substring(7)) ?? 0)
      .fold<int>(60, (a, b) => b);
  stdout.writeln('HOLD $hold s');
  await Future<void>.delayed(Duration(seconds: hold));
  stdout.writeln('DONE');
  exit(0);
}
