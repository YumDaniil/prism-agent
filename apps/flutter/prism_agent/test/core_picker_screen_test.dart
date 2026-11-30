import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:prism_agent/core/file_picker.dart';
import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/i18n/prism_i18n.dart';
import 'package:prism_agent/ui/core_picker_screen.dart';

/// A native picker that always answers with the next scripted path.
class _ScriptedPicker extends PrismDirectoryPicker {
  _ScriptedPicker(this._answers) : super(channel: const MethodChannel('none'));

  final List<String?> _answers;
  int calls = 0;

  @override
  Future<DirectoryPickResult> pickDirectory() async {
    final answer = _answers[calls++];
    return answer == null
        ? const DirectoryPickResult.cancelled()
        : DirectoryPickResult(path: answer);
  }
}

void main() {
  late Directory sandbox;

  setUp(() {
    PrismI18n.instance.setLanguage(PrismLanguage.russian, notify: false);
    sandbox = Directory.systemTemp.createTempSync('prism_picker_ui_');
  });

  tearDown(() {
    if (sandbox.existsSync()) {
      sandbox.deleteSync(recursive: true);
    }
  });

  /// The venv autodetect hands the gateway for a checkout on this host:
  /// `.venv\Scripts\python.exe` on Windows, `.venv/bin/python` elsewhere.
  String pythonIn(String path) => Platform.isWindows
      ? '$path\\.venv\\Scripts\\python.exe'
      : '$path/.venv/bin/python';

  String makeCore(String name) {
    final path = '${sandbox.path}/$name';
    Directory('$path/prism_cli').createSync(recursive: true);
    Directory('$path/tui_gateway').createSync(recursive: true);
    Directory('$path/.venv/bin').createSync(recursive: true);
    File('$path/prism_cli/main.py').writeAsStringSync('');
    File('$path/.venv/bin/python').writeAsStringSync('');
    if (Platform.isWindows) {
      Directory('$path\\.venv\\Scripts').createSync(recursive: true);
      File('$path\\.venv\\Scripts\\python.exe').writeAsStringSync('');
    }
    return path;
  }

  Future<void> pump(WidgetTester tester, Widget child) async {
    await tester.pumpWidget(
      MaterialApp(
        home: PrismI18nScope(notifier: PrismI18n.instance, child: child),
      ),
    );
    await tester.pump();
  }

  testWidgets('explains what is missing and offers the folder button', (
    tester,
  ) async {
    await pump(
      tester,
      PrismCorePickerScreen(
        errorMessage: 'no core',
        onConnect: (_) {},
        picker: _ScriptedPicker(const <String?>[]),
      ),
    );
    expect(find.byKey(const Key('core_picker_screen')), findsOneWidget);
    expect(find.text('Не найдено ядро Prism'), findsOneWidget);
    expect(find.byKey(const Key('core_picker_choose')), findsOneWidget);
    expect(find.byKey(const Key('core_picker_retry')), findsNothing);
    final hint = tester.widget<SelectableText>(
      find.byKey(const Key('core_picker_hint')),
    );
    expect(hint.data, contains('prism_cli'));
    expect(hint.data, contains('tui_gateway'));
    expect(hint.data, contains('.venv'));
  });

  testWidgets('refuses a folder without a core and keeps the retry hidden', (
    tester,
  ) async {
    final empty = Directory('${sandbox.path}/empty')..createSync();
    await pump(
      tester,
      PrismCorePickerScreen(
        errorMessage: 'no core',
        onConnect: (_) {},
        picker: _ScriptedPicker(<String?>[empty.path]),
      ),
    );
    await tester.tap(find.byKey(const Key('core_picker_choose')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('core_picker_error')), findsOneWidget);
    expect(find.byKey(const Key('core_picker_retry')), findsNothing);
    expect(find.byKey(const Key('core_picker_chosen')), findsNothing);
  });

  testWidgets('accepts a real core, remembers it and can reconnect', (
    tester,
  ) async {
    final core = makeCore('real');
    final stateFile = File('${sandbox.path}/client-state.json');
    GatewayConfig? connected;
    await pump(
      tester,
      PrismCorePickerScreen(
        errorMessage: 'no core',
        onConnect: (config) => connected = config,
        pathStore: PrismCorePathStore(stateFile),
        picker: _ScriptedPicker(<String?>[core]),
      ),
    );
    await tester.tap(find.byKey(const Key('core_picker_choose')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('core_picker_chosen')), findsOneWidget);
    expect(find.byKey(const Key('core_picker_error')), findsNothing);
    final saved = PrismCorePathStore(stateFile);
    expect(saved.readRoot(), core);
    expect(saved.readPython(), pythonIn(core));

    await tester.tap(find.byKey(const Key('core_picker_retry')));
    await tester.pump();
    expect(connected, isNotNull);
    expect(connected!.projectRoot, core);
    expect(connected!.pythonExecutable, pythonIn(core));
  });
}
