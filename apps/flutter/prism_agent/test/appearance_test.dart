import 'dart:convert';
import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/app.dart';
import 'package:prism_agent/core/appearance.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/chat_layout.dart';
import 'package:prism_agent/core/mode_store.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/chat_sidebar.dart';
import 'package:prism_agent/ui/widgets/composer.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

Future<Directory> _tempDir() async {
  final dir = await Directory.systemTemp.createTemp('prism-appearance-');
  addTearDown(() async {
    if (await dir.exists()) {
      await dir.delete(recursive: true);
    }
  });
  return dir;
}

PrismModeStore _store(Directory dir) =>
    PrismModeStore(file: File('${dir.path}/client-state.json'));

Future<ChatController> _pumpApp(
  WidgetTester tester, {
  PrismModeStore? store,
  Size size = const Size(1280, 820),
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    ),
    modeStore: store,
    autoConnect: false,
  );
  addTearDown(controller.dispose);
  await tester.pumpWidget(
    PrismAgentApp(controller: controller, modeStore: store),
  );
  await tester.pumpAndSettle();
  return controller;
}

ThemeData _themeAt(WidgetTester tester) {
  final context = tester.element(find.byKey(const Key('composer_input')));
  return Theme.of(context);
}

Future<void> _openAppearance(WidgetTester tester) async {
  // The chat panel floats over the workspace (0.1.11.7): open it,
  // then press the bottom destination.
  await openChatPanel(tester);
  await tester.tap(find.byKey(const Key('sidebar_settings')));
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const Key('settings_nav_appearance')));
  await tester.pumpAndSettle();
}

void main() {
  group('appearance defaults', () {
    test('a new profile is system, neutral and compact-off', () {
      final controller = ChatController(
        gateway: FakeGateway(),
        autoConnect: false,
      );
      addTearDown(controller.dispose);

      expect(controller.appearanceMode, PrismAppearanceMode.system);
      expect(controller.accentHex, '#D6D6D6');
      expect(controller.accentColor, const Color(0xFFD6D6D6));
      expect(controller.compactWindow, isFalse);
      expect(controller.composerMaximumLines, 4);
      expect(controller.controlStyle, PrismControlStyle.system);
      expect(controller.showPrismCoreSection, isTrue);
    });

    test('the palette has the neutral swatch and the 14 reference shades', () {
      expect(PrismAccentPalette.presets, hasLength(15));
      expect(PrismAccentPalette.presets.first.id, 'monochrome');
      expect(PrismAccentPalette.presets.first.hex, '#D6D6D6');
      expect(
        PrismAccentPalette.presets.skip(1).map((preset) => preset.hex),
        containsAll(<String>[
          '#E05252',
          '#ED7748',
          '#D4AE70',
          '#E3CF58',
          '#A7C95C',
          '#57B77B',
          '#45C3A0',
          '#36B5AD',
          '#43B9D1',
          '#568DE8',
          '#6875DF',
          '#9B7BEA',
          '#BF6FDB',
          '#E678A2',
        ]),
      );
      expect(PrismAccentPalette.presets.first.color, const Color(0xFFD6D6D6));
    });

    test('HEX validation accepts six digits and rejects everything else', () {
      expect(PrismAccentPalette.normalize('#4fa3d1'), '#4FA3D1');
      expect(PrismAccentPalette.normalize('4FA3D1'), '#4FA3D1');
      expect(PrismAccentPalette.normalize('  #FFFFFF  '), '#FFFFFF');
      for (final invalid in <String>[
        '',
        '#12345',
        '#1234567',
        '#GGGGGG',
        'blue',
        '#',
      ]) {
        expect(PrismAccentPalette.normalize(invalid), isNull, reason: invalid);
      }
    });

    test('the light theme uses the reference light palette', () {
      final light = buildPrismTheme(brightness: Brightness.light);
      expect(light.brightness, Brightness.light);
      expect(light.scaffoldBackgroundColor, const Color(0xFFF7F7F5));
      expect(light.colorScheme.surface, const Color(0xFFFFFFFF));
      expect(light.colorScheme.onSurface, const Color(0xFF1B1C1A));
      expect(PrismColors.background, const Color(0xFFF7F7F5));
      expect(PrismColors.text, const Color(0xFF1B1C1A));

      final dark = buildPrismTheme(brightness: Brightness.dark);
      expect(dark.scaffoldBackgroundColor, const Color(0xFF101112));
      expect(PrismColors.text, const Color(0xFFF0F0ED));
    });

    test('the default accent is neutral, not violet', () {
      final theme = buildPrismTheme();
      expect(theme.colorScheme.primary, const Color(0xFFD6D6D6));
      expect(theme.colorScheme.primary, isNot(PrismColors.defaultAccent));
    });
  });

  group('theme switching', () {
    testWidgets('light and dark apply immediately without a restart', (
      tester,
    ) async {
      final controller = await _pumpApp(tester);
      final app = tester.widget<MaterialApp>(find.byType(MaterialApp));
      expect(app.themeMode, ThemeMode.system);
      expect(app.theme?.brightness, Brightness.light);
      expect(app.darkTheme?.brightness, Brightness.dark);

      await controller.setAppearanceMode(PrismAppearanceMode.light);
      await tester.pumpAndSettle();
      expect(_themeAt(tester).brightness, Brightness.light);
      expect(
        tester.widget<Scaffold>(find.byType(Scaffold).first).backgroundColor,
        const Color(0xFFF7F7F5),
      );
      expect(
        tester.widget<MaterialApp>(find.byType(MaterialApp)).themeMode,
        ThemeMode.light,
      );

      await controller.setAppearanceMode(PrismAppearanceMode.dark);
      await tester.pumpAndSettle();
      expect(_themeAt(tester).brightness, Brightness.dark);

      await controller.setAppearanceMode(PrismAppearanceMode.system);
      await tester.pumpAndSettle();
      expect(
        tester.widget<MaterialApp>(find.byType(MaterialApp)).themeMode,
        ThemeMode.system,
      );
    });
  });

  group('accent', () {
    testWidgets('the accent repaints every widget immediately', (tester) async {
      final controller = await _pumpApp(tester);
      // The test platform resolves `system` to light; pin dark so the exact
      // chosen hex is compared (light darkens only the interactive ink).
      await controller.setAppearanceMode(PrismAppearanceMode.dark);
      await tester.pumpAndSettle();
      expect(_themeAt(tester).colorScheme.primary, const Color(0xFFD6D6D6));

      expect(await controller.setAccentHex('#4FA3D1'), isTrue);
      await tester.pumpAndSettle();
      expect(_themeAt(tester).colorScheme.primary, const Color(0xFF4FA3D1));
      expect(controller.accentColor, const Color(0xFF4FA3D1));

      expect(
        await controller.setAccentPreset(PrismAccentPalette.presets[12]),
        isTrue,
      );
      await tester.pumpAndSettle();
      expect(controller.accentHex, '#9B7BEA');
      expect(_themeAt(tester).colorScheme.primary, const Color(0xFF9B7BEA));
    });

    testWidgets('invalid HEX changes nothing and the field says why', (
      tester,
    ) async {
      final controller = await _pumpApp(tester);
      await controller.setAppearanceMode(PrismAppearanceMode.dark);
      await tester.pumpAndSettle();
      await _openAppearance(tester);

      final field = find.descendant(
        of: find.byKey(const Key('settings_accent_input')),
        matching: find.byType(TextField),
      );
      await tester.enterText(field, '#12G');
      await tester.ensureVisible(
        find.byKey(const Key('settings_accent_apply')),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_accent_apply')));
      await tester.pumpAndSettle();

      expect(find.byKey(const Key('settings_accent_error')), findsOneWidget);
      expect(controller.accentHex, '#D6D6D6');
      expect(_themeAt(tester).colorScheme.primary, const Color(0xFFD6D6D6));

      await tester.enterText(field, '#112233');
      await tester.tap(find.byKey(const Key('settings_accent_apply')));
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('settings_accent_error')), findsNothing);
      expect(controller.accentHex, '#112233');
      expect(_themeAt(tester).colorScheme.primary, const Color(0xFF112233));
    });

    testWidgets('a preset swatch selects that exact shade', (tester) async {
      final controller = await _pumpApp(tester);
      await _openAppearance(tester);

      await tester.ensureVisible(find.byKey(const Key('settings_accent_blue')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_accent_blue')));
      await tester.pumpAndSettle();

      expect(controller.accentHex, '#568DE8');
      expect(_themeAt(tester).colorScheme.primary, const Color(0xFF568DE8));
    });
  });

  group('persistence', () {
    test(
      'theme, accent, compact, lines, controls and core survive a restart',
      () async {
        final dir = await _tempDir();
        final store = _store(dir);
        final controller = ChatController(
          gateway: FakeGateway(),
          modeStore: store,
          autoConnect: false,
        );
        addTearDown(controller.dispose);

        await controller.setAppearanceMode(PrismAppearanceMode.light);
        await controller.setAccentHex('#E678A2');
        await controller.setCompactWindow(true);
        await controller.setComposerMaximumLines(2);
        await controller.setControlStyle(PrismControlStyle.standard);
        await controller.setShowPrismCoreSection(false);

        final decoded = jsonDecode(
          await File('${dir.path}/client-state.json').readAsString(),
        );
        expect(decoded['appearance_mode'], 'light');
        expect(decoded['accent_hex'], '#E678A2');
        expect(decoded['compact_window'], isTrue);
        expect(decoded['composer_max_lines'], 2);
        expect(decoded['control_style'], 'standard');
        expect(decoded['show_prism_core_section'], isFalse);

        final restarted = ChatController(
          gateway: FakeGateway(),
          modeStore: store,
          autoConnect: false,
        );
        addTearDown(restarted.dispose);
        expect(restarted.appearanceMode, PrismAppearanceMode.light);
        expect(restarted.accentHex, '#E678A2');
        expect(restarted.compactWindow, isTrue);
        expect(restarted.composerMaximumLines, 2);
        expect(restarted.controlStyle, PrismControlStyle.standard);
        expect(restarted.showPrismCoreSection, isFalse);
      },
    );

    test(
      'a corrupted file falls back to system, neutral and four lines',
      () async {
        final dir = await _tempDir();
        final file = File('${dir.path}/client-state.json');
        await file.writeAsString(
          jsonEncode(<String, dynamic>{
            'appearance_mode': 'sepia',
            'accent_hex': '#XYZ',
            'composer_max_lines': 99,
            'control_style': 'fancy',
          }),
        );
        final controller = ChatController(
          gateway: FakeGateway(),
          modeStore: _store(dir),
          autoConnect: false,
        );
        addTearDown(controller.dispose);

        expect(controller.appearanceMode, PrismAppearanceMode.system);
        expect(controller.accentHex, '#D6D6D6');
        expect(controller.composerMaximumLines, 4);
        expect(controller.controlStyle, PrismControlStyle.system);
        expect(controller.showPrismCoreSection, isTrue);
      },
    );
  });

  group('compact window', () {
    testWidgets('hides the sidebar and tightens the composer', (tester) async {
      final controller = await _pumpApp(tester);
      expect(find.byType(ChatSidebar), findsOneWidget);
      expect(
        tester.widget<PrismComposer>(find.byType(PrismComposer)).compact,
        isFalse,
      );

      await controller.setCompactWindow(true);
      await tester.pumpAndSettle();

      expect(find.byType(ChatSidebar), findsNothing);
      expect(controller.compactWindow, isTrue);
      expect(
        tester.widget<PrismComposer>(find.byType(PrismComposer)).compact,
        isTrue,
      );

      // The header's «☰» asks to see the panel; it must not be an appearance
      // edit that silently keeps compact mode off at the next launch. (The
      // panel was closed in setup, so compact correctly shows it nowhere.)
      await tester.tap(find.byKey(const Key('sidebar_toggle')));
      await tester.pumpAndSettle();
      expect(controller.compactWindow, isTrue);
      expect(find.byType(ChatSidebar), findsNothing);

      // Leaving compact is ⌘Ж's job alone.
      await controller.setCompactWindow(false);
      await tester.pumpAndSettle();
      expect(controller.compactWindow, isFalse);

      // ⌘Ж on a Russian layout is the physical semicolon key.
      await tester.sendKeyDownEvent(LogicalKeyboardKey.metaLeft);
      await tester.sendKeyEvent(LogicalKeyboardKey.semicolon);
      await tester.sendKeyUpEvent(LogicalKeyboardKey.metaLeft);
      await tester.pumpAndSettle();
      expect(controller.compactWindow, isTrue);
      expect(find.byType(ChatSidebar), findsNothing);
    });
  });

  group('composer lines', () {
    testWidgets('the limit reaches the field and grows to four lines', (
      tester,
    ) async {
      final controller = await _pumpApp(tester);
      expect(
        tester
            .widget<TextField>(find.byKey(const Key('composer_input')))
            .maxLines,
        4,
      );

      await controller.setComposerMaximumLines(2);
      await tester.pumpAndSettle();
      expect(
        tester
            .widget<TextField>(find.byKey(const Key('composer_input')))
            .maxLines,
        2,
      );

      await controller.setComposerMaximumLines(9);
      expect(controller.composerMaximumLines, 4);
    });

    testWidgets('the settings control changes the limit', (tester) async {
      final controller = await _pumpApp(tester);
      await _openAppearance(tester);

      await tester.ensureVisible(
        find.byKey(const Key('settings_composer_lines')),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_composer_lines')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('2 стр.').last);
      await tester.pumpAndSettle();

      expect(controller.composerMaximumLines, 2);
      expect(
        tester
            .widget<TextField>(find.byKey(const Key('composer_input')))
            .maxLines,
        2,
      );
    });
  });

  group('appearance section', () {
    testWidgets('chat view segments and zoom live here, not in the View menu', (
      tester,
    ) async {
      final controller = await _pumpApp(tester);
      await _openAppearance(tester);

      expect(controller.chatLayout, PrismChatLayout.expanded);
      await tester.ensureVisible(find.byKey(const Key('settings_chat_layout')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Чат'));
      await tester.pumpAndSettle();
      expect(controller.chatLayout, PrismChatLayout.chat);

      expect(controller.interfaceScale, 1.0);
      await tester.ensureVisible(find.byKey(const Key('settings_zoom_in')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_zoom_in')));
      await tester.pumpAndSettle();
      expect(controller.interfaceScale, closeTo(1.1, 1e-9));
      expect(
        tester.widget<Text>(find.byKey(const Key('settings_scale_value'))).data,
        '110%',
      );

      await tester.tap(find.byKey(const Key('settings_zoom_reset')));
      await tester.pumpAndSettle();
      expect(controller.interfaceScale, 1.0);
    });

    testWidgets('the Prism Core section can be hidden from the navigation', (
      tester,
    ) async {
      final controller = await _pumpApp(tester);
      await _openAppearance(tester);
      expect(find.byKey(const Key('settings_nav_core')), findsOneWidget);

      await tester.ensureVisible(
        find.byKey(const Key('settings_show_core_section')),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_show_core_section')));
      await tester.pumpAndSettle();

      expect(controller.showPrismCoreSection, isFalse);
      expect(find.byKey(const Key('settings_nav_core')), findsNothing);
    });

    testWidgets('the Prism Core switch is persisted for the next launch', (
      tester,
    ) async {
      // Synchronous temp I/O: awaiting real file futures inside a
      // `testWidgets` body deadlocks the fake-async clock.
      final dir = Directory.systemTemp.createTempSync('prism-appearance-');
      addTearDown(() {
        if (dir.existsSync()) {
          dir.deleteSync(recursive: true);
        }
      });
      final store = _store(dir);
      final controller = await _pumpApp(tester, store: store);
      await _openAppearance(tester);

      await tester.ensureVisible(
        find.byKey(const Key('settings_show_core_section')),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_show_core_section')));
      await tester.pumpAndSettle();
      expect(controller.showPrismCoreSection, isFalse);
      // This is the snapshot a relaunch reads in the ChatController
      // constructor, so a false here is what hides the section next time.
      expect(store.readStartupPreferencesSync().showPrismCoreSection, isFalse);

      // Switching it back on is durable in the same way, and the rail shows
      // the section again without reopening the window.
      await controller.setShowPrismCoreSection(true);
      await tester.pumpAndSettle();
      expect(controller.showPrismCoreSection, isTrue);
      expect(find.byKey(const Key('settings_nav_core')), findsOneWidget);
      expect(store.readStartupPreferencesSync().showPrismCoreSection, isTrue);
    });

    testWidgets('the theme dropdown applies a mode immediately', (
      tester,
    ) async {
      final controller = await _pumpApp(tester);
      await _openAppearance(tester);

      await tester.tap(find.byKey(const Key('settings_theme_mode')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Светлая').last);
      await tester.pumpAndSettle();

      expect(controller.appearanceMode, PrismAppearanceMode.light);
      expect(_themeAt(tester).brightness, Brightness.light);
    });

    testWidgets('standard controls are a real visual style change', (
      tester,
    ) async {
      final controller = await _pumpApp(tester);
      await _openAppearance(tester);
      await tester.ensureVisible(
        find.byKey(const Key('settings_control_style')),
      );
      await tester.pumpAndSettle();

      await tester.tap(find.text('Стандартные'));
      await tester.pumpAndSettle();
      expect(controller.controlStyle, PrismControlStyle.standard);

      final toggle = tester.getSize(
        find.byKey(const Key('settings_show_core_section')),
      );
      // The standard switch is 42×24; the compact system one is 30×17.
      expect(toggle.width, 42);
      expect(toggle.height, 24);
    });
  });
}
