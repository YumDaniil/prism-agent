import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/app.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/mode_store.dart';
import 'package:prism_agent/i18n/prism_i18n.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

PrismModeStore _tempStore() {
  final dir = Directory.systemTemp.createTempSync('prism-i18n-');
  addTearDown(() {
    if (dir.existsSync()) {
      dir.deleteSync(recursive: true);
    }
  });
  return PrismModeStore(file: File('${dir.path}/client-state.json'));
}

Future<ChatController> _pumpChat(
  WidgetTester tester,
  PrismModeStore store,
) async {
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'test/model-a',
      modelIds: const <String>['model-a', 'model-b'],
    ),
    autoConnect: false,
    modeStore: store,
  );
  addTearDown(controller.dispose);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
  return controller;
}

Future<void> _chooseLanguage(WidgetTester tester, String label) async {
  await tester.tap(find.byKey(const Key('settings_language_menu')));
  await tester.pumpAndSettle();
  await tester.tap(find.text(label).last);
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    PrismI18n.instance.setLanguage(PrismLanguage.russian, notify: false);
  });

  tearDown(() {
    PrismI18n.instance.setLanguage(PrismLanguage.russian, notify: false);
  });

  testWidgets('the interface starts in Russian', (tester) async {
    final store = _tempStore();
    await _pumpChat(tester, store);

    expect(find.text('Новый чат'), findsWidgets);
    expect(find.text('Сообщение для Prism…'), findsOneWidget);
    expect(PrismI18n.instance.isEnglish, isFalse);
  });

  testWidgets('the General switch repaints the open window in English', (
    tester,
  ) async {
    final store = _tempStore();
    await _pumpChat(tester, store);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    expect(
      tester.widget<Text>(find.byKey(const Key('settings_heading'))).data,
      'Общие',
    );

    await _chooseLanguage(tester, 'English');

    expect(
      tester.widget<Text>(find.byKey(const Key('settings_heading'))).data,
      'General',
    );
    expect(find.text('Interface language'), findsOneWidget);
    expect(find.text('Sessions'), findsWidgets);
    expect(find.text('General'), findsWidgets);

    await tester.tap(find.byKey(const Key('settings_close')));
    await tester.pumpAndSettle();

    expect(find.text('New Chat'), findsWidgets);
    expect(find.text('Message Prism…'), findsOneWidget);
  });

  testWidgets('switching back to Russian is immediate and persisted', (
    tester,
  ) async {
    final store = _tempStore();
    await tester.runAsync(() => store.writeLanguage('en'));
    await tester.runAsync(() => restoreSavedLanguage(store));
    await _pumpChat(tester, store);
    expect(find.text('New Chat'), findsWidgets);

    // The chat panel floats over the workspace (0.1.11.7): open it,
    // then press the bottom destination.
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    await _chooseLanguage(tester, 'Russian');

    expect(
      tester.widget<Text>(find.byKey(const Key('settings_heading'))).data,
      'Общие',
    );
  });

  test(
    'the saved language is restored at startup, defaulting to Russian',
    () async {
      final store = _tempStore();
      expect(await store.readLanguage(), isNull);

      PrismI18n.instance.setLanguage(PrismLanguage.english, notify: false);
      await store.writeLanguage('ru');
      await restoreSavedLanguage(store);
      expect(PrismI18n.instance.language, PrismLanguage.russian);

      PrismI18n.instance.setLanguage(PrismLanguage.russian, notify: false);
      await store.writeLanguage('en');
      await restoreSavedLanguage(store);
      expect(PrismI18n.instance.language, PrismLanguage.english);

      // A missing file and an unknown value both fall back to Russian.
      final missing = _tempStore();
      await restoreSavedLanguage(missing);
      expect(PrismI18n.instance.language, PrismLanguage.russian);
    },
  );

  test('rememberLanguage writes the client state file', () async {
    final store = _tempStore();
    final controller = ChatController(
      gateway: FakeGateway(model: 'test/model-a'),
      autoConnect: false,
      modeStore: store,
    );
    addTearDown(controller.dispose);
    await controller.rememberLanguage('en');
    expect(await store.readLanguage(), 'en');
    await controller.rememberLanguage('ru');
    expect(await store.readLanguage(), 'ru');
  });

  test('language and mode share the client state file', () async {
    final store = _tempStore();
    await store.write('coder');
    await store.writeLanguage('en');
    expect(await store.read(), 'coder');
    expect(await store.readLanguage(), 'en');

    await store.write('research');
    expect(await store.readLanguage(), 'en');
    expect(await store.read(), 'research');
  });
}
