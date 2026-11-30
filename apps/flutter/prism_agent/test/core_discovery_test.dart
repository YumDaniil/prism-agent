import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/file_picker.dart';
import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/i18n/prism_i18n.dart';

/// Builds a real checkout on disk: `prism_cli/main.py`, `tui_gateway/` and a
/// venv python that is never executed by these tests.
///
/// [withWindowsLayout] adds `.venv\Scripts\python.exe` on top of the Unix
/// `.venv/bin/python`; without it the checkout has the Unix venv only.
String _makeCore(String path, {bool withWindowsLayout = false}) {
  Directory('$path/prism_cli').createSync(recursive: true);
  Directory('$path/tui_gateway').createSync(recursive: true);
  File('$path/prism_cli/main.py').writeAsStringSync('# main');
  Directory('$path/.venv/bin').createSync(recursive: true);
  File('$path/.venv/bin/python').writeAsStringSync('#!/bin/sh\n');
  if (withWindowsLayout) {
    Directory('$path\\.venv\\Scripts').createSync(recursive: true);
    File('$path\\.venv\\Scripts\\python.exe').writeAsStringSync('');
  }
  return Directory(path).absolute.path;
}

/// The interpreter autodetect hands the gateway for [core].
///
/// It is laid out for the host: `.venv\Scripts\python.exe` on Windows and
/// `.venv/bin/python` elsewhere. A fake core built here carries the host's venv
/// too, because production prefers the host's layout — a Unix-only checkout is
/// still valid, but Windows then asks for `python.exe` that is not there.
String _pythonIn(String core) => Platform.isWindows
    ? '$core\\.venv\\Scripts\\python.exe'
    : '$core/.venv/bin/python';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Directory sandbox;
  late String home;
  late String exe;
  late Directory stateDir;

  setUp(() {
    PrismI18n.instance.setLanguage(PrismLanguage.russian, notify: false);
    sandbox = Directory.systemTemp.createTempSync('prism_core_search_');
    home = '${sandbox.path}/home';
    Directory(home).createSync(recursive: true);
    // A binary that lives outside every candidate folder.
    exe = '${sandbox.path}/noise/bin/app/prism_agent';
    Directory('${sandbox.path}/noise/bin/app').createSync(recursive: true);
    File(exe).writeAsStringSync('');
    stateDir = Directory('${sandbox.path}/state')..createSync(recursive: true);
    GatewayConfig.executablePathOverride = exe;
  });

  tearDown(() {
    GatewayConfig.executablePathOverride = null;
    if (sandbox.existsSync()) {
      sandbox.deleteSync(recursive: true);
    }
  });

  /// An environment that has no core hints at all: no HOME candidates, no
  /// PRISM_* variables, and a working directory with nothing to climb into.
  Map<String, String> quietEnv() => <String, String>{'HOME': home};

  /// The autodetect the tests exercise: hermetic except for what each test
  /// creates. `additionalCandidates: []` drops the global `/opt` and
  /// `/usr/local/share` locations so a core installed on the test machine can
  /// never decide the outcome.
  GatewayConfig detect({
    String? projectRoot,
    String? savedCoreRoot,
    String? savedCorePython,
    bool savedCoreIsLeaf = false,
    String? executablePath,
    String? currentDirectory,
  }) => GatewayConfig.autodetect(
    projectRoot: projectRoot,
    savedCoreRoot: savedCoreRoot,
    savedCorePython: savedCorePython,
    savedCoreIsLeaf: savedCoreIsLeaf,
    environment: quietEnv(),
    userHome: home,
    executablePath: executablePath ?? exe,
    currentDirectory: currentDirectory ?? '${sandbox.path}/elsewhere',
    additionalCandidates: const <String>[],
  );

  group('automatic core search', () {
    test('finds a core in \$HOME/prism-agent with no environment at all', () {
      final core = _makeCore(
        '$home/prism-agent',
        withWindowsLayout: Platform.isWindows,
      );
      final config = detect();
      expect(config.projectRoot, core);
      expect(config.pythonExecutable, _pythonIn(core));
      expect(config.pythonPath, core);
    });

    test('finds a core in \$HOME/Prism when prism-agent is absent', () {
      final core = _makeCore('$home/Prism');
      final config = detect();
      expect(config.projectRoot, core);
    });

    test('finds the core four levels above the executable', () {
      // build/<os>/<arch>/release/bundle/prism_agent → project root. The four
      // levels are the same on every host; only the folder names differ.
      final root = '${sandbox.path}/bundle-project';
      final core = _makeCore(root, withWindowsLayout: Platform.isWindows);
      final bundle = Directory(
        '$root/build/${Platform.isWindows ? 'windows/x64/runner/Release' : 'linux/x64/release/bundle'}',
      )..createSync(recursive: true);
      final binary = File(
        '${bundle.path}/${Platform.isWindows ? 'prism_agent.exe' : 'prism_agent'}',
      )..writeAsStringSync('');
      final config = detect(
        executablePath: binary.path,
        currentDirectory: bundle.path,
      );
      expect(config.projectRoot, core);
      expect(config.pythonExecutable, _pythonIn(core));
    });

    test('several candidates: the first in priority order wins', () {
      final first = _makeCore('$home/prism-agent');
      _makeCore('$home/Prism');
      final config = detect();
      expect(config.projectRoot, first);
    });

    test('a folder without a core is never accepted', () {
      // prism_cli/main.py and tui_gateway exist, but there is no venv.
      Directory('$home/prism-agent/prism_cli').createSync(recursive: true);
      Directory('$home/prism-agent/tui_gateway').createSync(recursive: true);
      File('$home/prism-agent/prism_cli/main.py').writeAsStringSync('');
      expect(GatewayConfig.looksLikeCoreRoot('$home/prism-agent'), isFalse);
      // `/opt` and `/usr/local/share` are skipped here so a real core installed
      // on the test machine cannot rescue this deliberately empty sandbox.
      expect(
        () => detect(executablePath: '${sandbox.path}/nowhere/app'),
        throwsA(isA<GatewayConfigurationException>()),
      );
    });

    test('the error message names the expected folders', () {
      expect(GatewayConfig.missingPythonMessage, contains('prism_cli'));
      expect(GatewayConfig.missingPythonMessage, contains('tui_gateway'));
      expect(GatewayConfig.missingPythonMessage, contains('.venv'));
    });

    test('an explicit projectRoot still wins over the search', () {
      final explicit = _makeCore('${sandbox.path}/explicit');
      _makeCore('$home/prism-agent');
      final config = detect(projectRoot: explicit);
      expect(config.projectRoot, explicit);
    });
  });

  group('remembered core path', () {
    test('takes priority over a discovered candidate', () {
      final saved = _makeCore(
        '${sandbox.path}/chosen',
        withWindowsLayout: Platform.isWindows,
      );
      final discovered = _makeCore('$home/prism-agent');
      final store = PrismCorePathStore(
        File('${stateDir.path}/client-state.json'),
      );
      store.write(root: saved, python: _pythonIn(saved), leaf: false);

      final config = detect(
        savedCoreRoot: store.readRoot(),
        savedCorePython: store.readPython(),
        savedCoreIsLeaf: store.readLeaf(),
      );
      expect(saved, isNot(discovered));
      expect(config.projectRoot, saved);
      expect(config.pythonExecutable, _pythonIn(saved));
    });

    test('survives a restart through client-state.json', () {
      final saved = _makeCore('${sandbox.path}/chosen');
      final file = File('${stateDir.path}/client-state.json');
      PrismCorePathStore(file)
          .write(root: saved, python: _pythonIn(saved), leaf: false);
      // A fresh reader, exactly like the next launch.
      final reread = PrismCorePathStore(file);
      expect(reread.readRoot(), saved);
      expect(reread.readPython(), _pythonIn(saved));
      expect(reread.readLeaf(), isFalse);
      // Other preferences in the same file are untouched by the write.
      expect(file.readAsStringSync(), contains('core_project_root'));
    });

    test('a stale saved path falls through to the search', () {
      final discovered = _makeCore('$home/prism-agent');
      final store = PrismCorePathStore(File('${stateDir.path}/state.json'));
      store.write(root: '${sandbox.path}/gone', python: '/nope', leaf: false);
      final config = detect(
        savedCoreRoot: store.readRoot(),
        savedCorePython: store.readPython(),
        savedCoreIsLeaf: store.readLeaf(),
      );
      expect(config.projectRoot, discovered);
    });
  });

  group('folder picker screen', () {
    const channel = MethodChannel(attachmentChannelName);

    tearDown(() {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, null);
    });

    test('the Dart side accepts only a non-empty absolute path', () async {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async {
            expect(call.method, 'pickDirectory');
            return '${sandbox.path}/chosen';
          });
      final result = await PrismDirectoryPicker().pickDirectory();
      expect(result.path, '${sandbox.path}/chosen');
      expect(result.isCancelled, isFalse);
    });

    test('a cancelled dialog is neither a path nor an error', () async {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async => '');
      final result = await PrismDirectoryPicker().pickDirectory();
      expect(result.isCancelled, isTrue);
    });

    test('a folder without a core is rejected by the core check', () {
      final empty = Directory('${sandbox.path}/empty')..createSync();
      expect(GatewayConfig.looksLikeCoreRoot(empty.path), isFalse);
      expect(GatewayConfig.venvPython(empty.path), isNull);
      final core = _makeCore('${sandbox.path}/real');
      expect(GatewayConfig.looksLikeCoreRoot(core), isTrue);
      expect(GatewayConfig.venvPython(core), _pythonIn(core));
    });
  });
}
