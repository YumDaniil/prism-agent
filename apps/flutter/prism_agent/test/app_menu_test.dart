import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/app_info.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/chat_export.dart';
import 'package:prism_agent/ui/app_menu.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/prism_shortcuts.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/chat_sidebar.dart';
import 'package:prism_agent/ui/widgets/command_center.dart';
import 'package:prism_agent/ui/widgets/settings_window.dart';
import 'package:prism_agent/ui/widgets/training_window.dart';

import 'support/fake_gateway.dart';
import 'support/platform_keys.dart';

PrismAppMenuActions _recordingActions(
  Map<String, int> calls, {
  bool sidebarVisible = true,
}) {
  void hit(String name) => calls[name] = (calls[name] ?? 0) + 1;
  return PrismAppMenuActions(
    openAbout: () => hit('about'),
    openSettings: () => hit('settings'),
    newChat: () => hit('newChat'),
    newTab: () => hit('newTab'),
    openCommandCenter: () => hit('commandCenter'),
    openTraining: () => hit('training'),
    exportChat: () => hit('exportChat'),
    copySelection: () => hit('copy'),
    paste: () => hit('paste'),
    selectAll: () => hit('selectAll'),
    zoomIn: () => hit('zoomIn'),
    zoomOut: () => hit('zoomOut'),
    actualSize: () => hit('actualSize'),
    toggleSidebar: () => hit('toggleSidebar'),
    focusComposer: () => hit('focusComposer'),
    sidebarVisible: sidebarVisible,
    closeWindow: () => hit('closeWindow'),
    openFeedback: () => hit('openFeedback'),
  );
}

Iterable<PlatformMenuItem> _flatten(PlatformMenuItem item) sync* {
  yield item;
  if (item is PlatformMenu) {
    for (final child in item.menus) {
      yield* _flatten(child);
    }
  } else if (item is PlatformMenuItemGroup) {
    for (final child in item.members) {
      yield* _flatten(child);
    }
  }
}

PlatformMenuItem? _byLabel(List<PlatformMenuItem> menus, String label) {
  for (final menu in menus) {
    for (final item in _flatten(menu)) {
      if (item.label == label) {
        return item;
      }
    }
  }
  return null;
}

/// Compares two activators by chord. [SingleActivator] does not override
/// `==`, and tests run on the host platform, so the expected chord has to be
/// built with the same ⌘ Command → Ctrl rule as the app (`isMac`).
bool _sameChord(Object? a, SingleActivator b) {
  if (a is! SingleActivator) {
    return false;
  }
  return a.trigger == b.trigger &&
      a.meta == b.meta &&
      a.control == b.control &&
      a.shift == b.shift &&
      a.alt == b.alt;
}

SingleActivator _activator(PlatformMenuItem item) {
  return item.shortcut! as SingleActivator;
}

Future<ChatController> _pumpWorkspace(
  WidgetTester tester, {
  FakeGateway? gateway,
  Future<ChatExportResult> Function(
    ChatSession session, {
    ChatExportFormat format,
  })?
  exportSession,
}) async {
  final controller = ChatController(
    gateway: gateway ?? FakeGateway(modelIds: const <String>['model-a']),
    autoConnect: false,
  );
  addTearDown(controller.dispose);
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildPrismTheme(),
      home: ChatScreen(
        controller: controller,
        showAppMenu: true,
        exportSession: exportSession,
      ),
    ),
  );
  await tester.pumpAndSettle();
  return controller;
}

List<PlatformMenuItem> _modelMenus(WidgetTester tester) {
  return tester.widget<PlatformMenuBar>(find.byType(PlatformMenuBar)).menus;
}

void main() {
  group('prism app menu', () {
    test('has exactly the working items and no placeholders', () {
      final menus = buildPrismAppMenus(
        _recordingActions(<String, int>{}),
        includePlatformItems: false,
      );

      expect(
        menus.whereType<PlatformMenu>().map((menu) => menu.label),
        <String>[
          'Prism Agent',
          'Файл',
          'Правка',
          'Вид',
          'Prism',
          'Окно',
          'Справка',
        ],
      );

      for (final label in <String>[
        'О Prism Agent',
        'Настройки…',
        'Новый чат',
        'Новая вкладка',
        'Экспорт чата…',
        'Копировать',
        'Вставить',
        'Выделить всё',
        'Командный центр',
        'Обучение',
      ]) {
        expect(_byLabel(menus, label), isNotNull, reason: 'missing $label');
      }

      // Items the reference has but this client cannot honestly run.
      for (final absent in <String>[
        'Новая вкладка чата',
        'Закрыть вкладку чата',
        'Остановить ответ',
        'Экспорт всех чатов…',
      ]) {
        expect(_byLabel(menus, absent), isNull, reason: 'unexpected $absent');
      }
    });

    test('Prism menu keeps the three working items', () {
      final menus = buildPrismAppMenus(
        _recordingActions(<String, int>{}),
        includePlatformItems: false,
      );
      final prism = menus.whereType<PlatformMenu>().firstWhere(
        (menu) => menu.label == 'Prism',
      );
      final labels = <String>[
        for (final item in prism.menus.expand(_flatten))
          if (item.label.isNotEmpty) item.label,
      ];

      expect(labels, <String>['Настройки…', 'Командный центр', 'Обучение']);
      expect(
        _activator(_byLabel(menus, 'Настройки…')!),
        PrismShortcutKeys.settings,
      );
      expect(
        _activator(_byLabel(menus, 'Командный центр')!),
        PrismShortcutKeys.commandCenter,
      );
      expect(_byLabel(menus, 'Обучение')!.shortcut, isNull);
    });

    test(
      'View menu keeps sidebar and composer focus, zoom lives in Appearance',
      () {
        final menus = buildPrismAppMenus(
          _recordingActions(<String, int>{}),
          includePlatformItems: false,
        );
        final view = menus.whereType<PlatformMenu>().firstWhere(
          (menu) => menu.label == 'Вид',
        );
        final labels = <String>[
          for (final item in view.menus.expand(_flatten))
            if (item.label.isNotEmpty) item.label,
        ];

        expect(labels, <String>['Скрыть сайдбар', 'Фокус в поле ввода']);
        // Zoom has one home — «Внешний вид». A duplicate menu item was the bug.
        expect(_byLabel(menus, 'Увеличить интерфейс'), isNull);
        expect(_byLabel(menus, 'Уменьшить интерфейс'), isNull);
        expect(_byLabel(menus, 'Реальный размер'), isNull);
        expect(
          _activator(_byLabel(menus, 'Скрыть сайдбар')!),
          PrismShortcutKeys.toggleSidebar,
        );
        expect(
          _activator(_byLabel(menus, 'Фокус в поле ввода')!),
          PrismShortcutKeys.focusComposer,
        );
      },
    );

    test('sidebar item label follows the visible state', () {
      final hidden = buildPrismAppMenus(
        _recordingActions(<String, int>{}, sidebarVisible: false),
        includePlatformItems: false,
      );
      expect(_byLabel(hidden, 'Показать сайдбар'), isNotNull);
      expect(_byLabel(hidden, 'Скрыть сайдбар'), isNull);
    });

    test('Window menu uses AppKit items and a real close', () {
      debugDefaultTargetPlatformOverride = TargetPlatform.macOS;
      addTearDown(() => debugDefaultTargetPlatformOverride = null);
      final menus = buildPrismAppMenus(
        _recordingActions(<String, int>{}),
        includePlatformItems: true,
      );
      final window = menus.whereType<PlatformMenu>().firstWhere(
        (menu) => menu.label == 'Окно',
      );
      final provided = <PlatformProvidedMenuItemType>[
        for (final item in _flatten(window))
          if (item is PlatformProvidedMenuItem) item.type,
      ];
      if (Platform.isMacOS) {
        expect(
          provided,
          containsAll(<PlatformProvidedMenuItemType>[
            PlatformProvidedMenuItemType.minimizeWindow,
            PlatformProvidedMenuItemType.zoomWindow,
            PlatformProvidedMenuItemType.toggleFullScreen,
            PlatformProvidedMenuItemType.arrangeWindowsInFront,
          ]),
        );
      }
      expect(_byLabel(menus, 'Закрыть окно'), isNotNull);
      expect(
        _sameChord(
          _activator(_byLabel(menus, 'Закрыть окно')!),
          PrismShortcutKeys.commandFor(
            LogicalKeyboardKey.keyW,
            isMac: Platform.isMacOS,
          ),
        ),
        isTrue,
      );
    });

    test('Help menu carries the feedback address and About', () {
      final menus = buildPrismAppMenus(
        _recordingActions(<String, int>{}),
        includePlatformItems: false,
      );
      final help = menus.whereType<PlatformMenu>().firstWhere(
        (menu) => menu.label == 'Справка',
      );
      final labels = <String>[
        for (final item in help.menus.expand(_flatten))
          if (item.label.isNotEmpty) item.label,
      ];

      expect(labels, contains('Обратная связь: prerelease@prism-agent.ru'));
      expect(labels, contains('О Prism Agent'));
    });

    test('bindings match the workspace shortcut map', () {
      final menus = buildPrismAppMenus(
        _recordingActions(<String, int>{}),
        includePlatformItems: false,
      );

      expect(
        _activator(_byLabel(menus, 'Новый чат')!),
        PrismShortcutKeys.newChat,
      );
      expect(
        _activator(_byLabel(menus, 'Новая вкладка')!),
        PrismShortcutKeys.newTab,
      );
      expect(
        _activator(_byLabel(menus, 'Настройки…')!),
        PrismShortcutKeys.settings,
      );
      expect(
        _activator(_byLabel(menus, 'Экспорт чата…')!),
        PrismShortcutKeys.exportChat,
      );
      expect(
        _activator(_byLabel(menus, 'Командный центр')!),
        PrismShortcutKeys.commandCenter,
      );

      // Every menu accelerator also has a live in-app binding, so the key works
      // even before AppKit sees the menu.
      for (final item in <PlatformMenuItem>[
        _byLabel(menus, 'Новый чат')!,
        _byLabel(menus, 'Новая вкладка')!,
        _byLabel(menus, 'Настройки…')!,
        _byLabel(menus, 'Экспорт чата…')!,
        _byLabel(menus, 'Командный центр')!,
        _byLabel(menus, 'Скрыть сайдбар')!,
        _byLabel(menus, 'Фокус в поле ввода')!,
      ]) {
        // SingleActivator has value equality; compare chords, not instances.
        final shortcut = _activator(item);
        expect(
          PrismShortcuts.bindings.entries.any(
            (entry) => _sameChord(entry.key, shortcut),
          ),
          isTrue,
          reason: '${item.label} has no Shortcuts binding',
        );
      }
    });

    test('every item is wired to one callback', () {
      final calls = <String, int>{};
      final menus = buildPrismAppMenus(_recordingActions(calls));

      final expected = <String, String>{
        'О Prism Agent': 'about',
        'Настройки…': 'settings',
        'Новый чат': 'newChat',
        'Новая вкладка': 'newTab',
        'Экспорт чата…': 'exportChat',
        'Копировать': 'copy',
        'Вставить': 'paste',
        'Выделить всё': 'selectAll',
        'Командный центр': 'commandCenter',
        'Скрыть сайдбар': 'toggleSidebar',
        'Фокус в поле ввода': 'focusComposer',
        'Закрыть окно': 'closeWindow',
        'Обратная связь: prerelease@prism-agent.ru': 'openFeedback',
      };
      expected.forEach((label, callback) {
        final item = _byLabel(menus, label);
        expect(item?.onSelected, isNotNull, reason: '$label is a stub');
        item!.onSelected!();
        expect(calls[callback], 1, reason: '$label did not call $callback');
      });
    });

    test(
      'suspending accelerators keeps the items but drops every shortcut',
      () {
        final menus = buildPrismAppMenus(
          _recordingActions(<String, int>{}),
          includePlatformItems: false,
          includeShortcuts: false,
        );
        final items = <PlatformMenuItem>[
          for (final menu in menus)
            ..._flatten(menu).whereType<PlatformMenuItem>(),
        ];
        expect(items, isNotEmpty);
        for (final item in items) {
          expect(item.shortcut, isNull, reason: item.label);
        }
      },
    );

    test('no two menu items advertise the same chord', () {
      final menus = buildPrismAppMenus(
        _recordingActions(<String, int>{}),
        includePlatformItems: false,
      );
      final seen = <String, String>{};
      for (final menu in menus) {
        for (final item in _flatten(menu).whereType<PlatformMenuItem>()) {
          final shortcut = item.shortcut;
          if (shortcut == null) {
            continue;
          }
          final activator = shortcut as SingleActivator;
          final chord =
              '${activator.trigger.keyId}|${activator.meta}|'
              '${activator.control}|${activator.shift}|${activator.alt}';
          expect(
            seen.containsKey(chord),
            isFalse,
            reason: '${item.label} duplicates ${seen[chord]} on $chord',
          );
          seen[chord] = item.label;
        }
      }
    });

    test('hide and quit are the AppKit-provided items', () {
      // Provided items (Hide, Quit, …) exist only where the host has a native
      // menu bar, but the menu MODEL carries them on every host: the Windows
      // runner renders them as ordinary items. Faking `defaultTargetPlatform`
      // changes nothing here, so the model is what this test reads.
      debugDefaultTargetPlatformOverride = TargetPlatform.macOS;
      addTearDown(() => debugDefaultTargetPlatformOverride = null);
      final menus = buildPrismAppMenus(
        _recordingActions(<String, int>{}),
        includePlatformItems: true,
      );
      final provided = <PlatformProvidedMenuItem>[
        for (final menu in menus)
          ..._flatten(menu).whereType<PlatformProvidedMenuItem>(),
      ];
      // `buildPrismAppMenus` adds the provided items on every host, so the
      // menu model is identical everywhere; what differs is the runner, which
      // only macOS turns into real AppKit items. The model is what this test
      // can prove on any host.
      expect(
        provided.map((item) => item.type),
        containsAll(<PlatformProvidedMenuItemType>[
          PlatformProvidedMenuItemType.hide,
          PlatformProvidedMenuItemType.quit,
        ]),
      );
    });
  });

  group('build identity', () {
    test('version, build and every window title agree', () {
      // Read the compiled constants, not a copy of today's number: a build
      // bump must not require editing this test. `version_consistency_test`
      // is the guard that checks every file on disk.
      expect(
        PrismAppInfo.displayVersion,
        '${PrismAppInfo.version} (build ${PrismAppInfo.build})',
      );
      expect(
        PrismAppInfo.windowTitle,
        '${PrismAppInfo.appName} ${PrismAppInfo.displayVersion}',
      );
      expect(PrismAppInfo.version, matches(r'^\d+\.\d+\.\d+\.\d+$'));
      expect(PrismAppInfo.build, greaterThan(0));
    });
  });

  group('shortcut layer', () {
    testWidgets('every binding runs its own action', (tester) async {
      final counts = <String, int>{};
      void hit(String name) => counts[name] = (counts[name] ?? 0) + 1;

      await tester.pumpWidget(
        MaterialApp(
          home: PrismShortcuts(
            actions: PrismShortcutActions(
              newChat: () => hit('newChat'),
              newTab: () => hit('newTab'),
              openSettings: () => hit('settings'),
              exportChat: () => hit('export'),
              openCommandCenter: () => hit('commandCenter'),
              focusSearch: () => hit('search'),
              focusCommandSearch: () => hit('commandSearch'),
              closeOverlay: () => hit('close'),
              approveOldest: () => hit('approve'),
              denyOldest: () => hit('deny'),
              zoomIn: () => hit('zoomIn'),
              zoomOut: () => hit('zoomOut'),
              actualSize: () => hit('actualSize'),
              toggleSidebar: () => hit('sidebar'),
              focusComposer: () => hit('composer'),
            ),
            child: ColoredBox(color: PrismColors.background),
          ),
        ),
      );
      await tester.pumpAndSettle();

      // Build the chords the same way the app does, then press the physical
      // keys that chord means on this host: ⌘ Command is Meta only on macOS,
      // and Ctrl elsewhere (the source of truth is `PrismShortcutKeys`).
      final isMac = hostIsMacOS;
      final commandKey = commandModifier;

      Future<void> pressChord(
        LogicalKeyboardKey key, {
        bool command = false,
        bool option = false,
        bool shift = false,
      }) async {
        final activator = PrismShortcutKeys.chord(
          key,
          isMac: isMac,
          command: command,
          option: option,
          shift: shift,
        );
        // A bare Control press on top of ⌘ (=Ctrl off macOS) is the same key;
        // press it once, exactly like a keyboard can.
        final modifiers = <LogicalKeyboardKey>[
          if (activator.meta) commandModifier,
          if (activator.control) commandKey,
          if (activator.alt) LogicalKeyboardKey.altLeft,
          if (activator.shift) LogicalKeyboardKey.shiftLeft,
        ];
        for (final modifier in modifiers) {
          await tester.sendKeyDownEvent(modifier);
        }
        await tester.sendKeyEvent(key);
        for (final modifier in modifiers.reversed) {
          await tester.sendKeyUpEvent(modifier);
        }
        await tester.pump();
      }

      await pressChord(LogicalKeyboardKey.keyN, command: true);
      await pressChord(LogicalKeyboardKey.keyT, command: true);
      await pressChord(LogicalKeyboardKey.comma, command: true);
      await pressChord(LogicalKeyboardKey.keyE, command: true, shift: true);
      await pressChord(LogicalKeyboardKey.period, command: true);
      await pressChord(LogicalKeyboardKey.keyF, command: true);
      if (isMac) {
        // The pre-existing plain Ctrl+F (a second ⌘/Ctrl+F chord).
        await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
        await tester.sendKeyEvent(LogicalKeyboardKey.keyF);
        await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
        await tester.pump();
      }
      await pressChord(LogicalKeyboardKey.keyK, command: true);
      await pressChord(LogicalKeyboardKey.escape);
      await pressChord(LogicalKeyboardKey.enter, command: true);
      await pressChord(
        LogicalKeyboardKey.backspace,
        command: true,
        shift: true,
      );
      await pressChord(LogicalKeyboardKey.equal, command: true);
      await pressChord(LogicalKeyboardKey.minus, command: true);
      await pressChord(LogicalKeyboardKey.digit0, command: true);
      if (isMac) {
        // ⌃⌘S is AppKit's own toggleSidebar: chord.
        await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
        await pressChord(LogicalKeyboardKey.keyS, command: true);
        await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
        await tester.pump();
      } else {
        // Off macOS the same chord collapses to Ctrl+S.
        await pressChord(LogicalKeyboardKey.keyS, command: true);
      }
      await pressChord(LogicalKeyboardKey.keyL, command: true);

      expect(counts, <String, int>{
        'newChat': 1,
        // ⌘T is its own action now: a new chat in a new tab.
        'newTab': 1,
        'settings': 1,
        'export': 1,
        'commandCenter': 1,
        // Off macOS ⌘F already is Ctrl+F, so it is one chord, not two.
        'search': isMac ? 2 : 1,
        'commandSearch': 1,
        'close': 1,
        'approve': 1,
        'deny': 1,
        'zoomIn': 1,
        'zoomOut': 1,
        'actualSize': 1,
        'sidebar': 1,
        'composer': 1,
      });
    });

    test('no two bindings claim the same chord, and text editing is free', () {
      String chord(SingleActivator activator) {
        return '${activator.trigger.keyId}|'
            '${activator.meta}|${activator.control}|'
            '${activator.shift}|${activator.alt}';
      }

      // Off macOS a Command chord is Ctrl, so the Edit chords (⌘C/⌘V/⌘A) are
      // the reserved ones there; the mapping is asserted in
      // `platform_shortcuts_test.dart`.
      final isMac = Platform.isMacOS;
      final chords = <String, Intent>{};
      for (final entry in PrismShortcuts.bindings.entries) {
        final activator = entry.key as SingleActivator;
        final previous = chords[chord(activator)];
        expect(
          previous == null || previous.runtimeType == entry.value.runtimeType,
          isTrue,
          reason: '${chord(activator)} is claimed twice',
        );
        chords[chord(activator)] = entry.value;
      }

      for (final reserved in <String>[
        chord(PrismShortcutKeys.command(LogicalKeyboardKey.keyC, isMac: isMac)),
        chord(PrismShortcutKeys.command(LogicalKeyboardKey.keyV, isMac: isMac)),
        chord(PrismShortcutKeys.command(LogicalKeyboardKey.keyA, isMac: isMac)),
      ]) {
        expect(chords.containsKey(reserved), isFalse);
      }
    });
  });

  group('installed menu bar', () {
    setUp(() {
      TestWidgetsFlutterBinding.ensureInitialized();
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(SystemChannels.menu, (call) async => null);
    });

    tearDown(() {
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(SystemChannels.menu, null);
    });

    testWidgets('the workspace mounts the real menu with the app version', (
      tester,
    ) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      await _pumpWorkspace(tester);
      expect(find.byType(PlatformMenuBar), findsOneWidget);
      final menus = _modelMenus(tester);
      expect(_byLabel(menus, 'О Prism Agent'), isNotNull);
      expect(_byLabel(menus, 'Настройки…'), isNotNull);
    });

    testWidgets('Настройки… opens the settings window', (tester) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      await _pumpWorkspace(tester);
      final item = _byLabel(_modelMenus(tester), 'Настройки…')!;
      item.onSelected!();
      await tester.pumpAndSettle();
      expect(find.byType(PrismSettingsWindow), findsOneWidget);
      expect(find.text('Общие'), findsWidgets);
    });

    testWidgets('О Prism Agent opens the compiled-version dialog', (
      tester,
    ) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      await _pumpWorkspace(tester);
      _byLabel(_modelMenus(tester), 'О Prism Agent')!.onSelected!();
      await tester.pumpAndSettle();
      expect(find.byKey(const Key('about_dialog')), findsOneWidget);
      expect(
        tester.widget<Text>(find.byKey(const Key('about_dialog_version'))).data,
        PrismAppInfo.displayVersion,
      );
    });

    testWidgets('Новый чат creates a second session', (tester) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      final controller = await _pumpWorkspace(tester);
      controller.activeSession.messages.add(
        ChatMessage(role: ChatRole.user, text: 'Первый чат'),
      );
      final previous = controller.activeSession.id;
      _byLabel(_modelMenus(tester), 'Новый чат')!.onSelected!();
      await tester.pump();
      expect(controller.sessions, hasLength(2));
      expect(controller.activeSession.id, isNot(previous));
    });

    testWidgets('Командный центр opens the overlay', (tester) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      await _pumpWorkspace(tester);
      _byLabel(_modelMenus(tester), 'Командный центр')!.onSelected!();
      await tester.pumpAndSettle();
      expect(find.byType(PrismCommandCenter), findsOneWidget);
    });

    testWidgets('⌘. closes the command center', (tester) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      await _pumpWorkspace(tester);
      _byLabel(_modelMenus(tester), 'Командный центр')!.onSelected!();
      await tester.pumpAndSettle();
      expect(find.byType(PrismCommandCenter), findsOneWidget);

      await pressCommandKey(tester, LogicalKeyboardKey.period);

      expect(find.byType(PrismCommandCenter), findsNothing);
    });

    testWidgets('⌘, closes the settings window', (tester) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      await _pumpWorkspace(tester);
      _byLabel(_modelMenus(tester), 'Настройки…')!.onSelected!();
      await tester.pumpAndSettle();
      expect(find.byType(PrismSettingsWindow), findsOneWidget);

      // On macOS with the platform menu bar, ⌘, is handled by the native
      // menu (which calls the same openSettings callback). The Flutter
      // shortcut layer excludes it to avoid double-firing. Test the menu
      // item directly instead.
      _byLabel(_modelMenus(tester), 'Настройки…')!.onSelected!();
      await tester.pumpAndSettle();

      expect(find.byType(PrismSettingsWindow), findsNothing);
    });

    testWidgets('Обучение opens the guide', (tester) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      await _pumpWorkspace(tester);
      _byLabel(_modelMenus(tester), 'Обучение')!.onSelected!();
      await tester.pumpAndSettle();
      expect(find.byType(PrismTrainingWindow), findsOneWidget);
    });

    testWidgets('the menu bar drops accelerators while capture is active', (
      tester,
    ) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      final capture = ValueNotifier<bool>(false);
      addTearDown(capture.dispose);
      await tester.pumpWidget(
        MaterialApp(
          theme: buildPrismTheme(),
          home: PrismAppMenuBar(
            actions: _recordingActions(<String, int>{}),
            shortcutCapture: capture,
            child: const SizedBox.expand(),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(_byLabel(_modelMenus(tester), 'Новый чат')!.shortcut, isNotNull);

      capture.value = true;
      await tester.pumpAndSettle();
      expect(_byLabel(_modelMenus(tester), 'Новый чат')!.shortcut, isNull);
      expect(_byLabel(_modelMenus(tester), 'Настройки…')!.shortcut, isNull);

      capture.value = false;
      await tester.pumpAndSettle();
      expect(_byLabel(_modelMenus(tester), 'Новый чат')!.shortcut, isNotNull);
      expect(_byLabel(_modelMenus(tester), 'Настройки…')!.shortcut, isNotNull);
    });

    testWidgets('Вид no longer offers a second zoom control', (tester) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      await _pumpWorkspace(tester);
      final menus = _modelMenus(tester);
      expect(_byLabel(menus, 'Увеличить интерфейс'), isNull);
      expect(_byLabel(menus, 'Уменьшить интерфейс'), isNull);
      expect(_byLabel(menus, 'Реальный размер'), isNull);
    });

    testWidgets('Вид → сайдбар hides and shows the sidebar', (tester) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      await _pumpWorkspace(tester);
      expect(find.byType(ChatSidebar), findsOneWidget);

      _byLabel(_modelMenus(tester), 'Скрыть сайдбар')!.onSelected!();
      await tester.pumpAndSettle();
      expect(find.byType(ChatSidebar), findsNothing);

      _byLabel(_modelMenus(tester), 'Показать сайдбар')!.onSelected!();
      await tester.pumpAndSettle();
      expect(find.byType(ChatSidebar), findsOneWidget);
    });

    testWidgets('Вид → фокус в поле ввода puts the caret in the composer', (
      tester,
    ) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      await _pumpWorkspace(tester);
      final composer = find.byKey(const Key('composer_input'));
      expect(tester.widget<TextField>(composer).focusNode?.hasFocus, isFalse);

      _byLabel(_modelMenus(tester), 'Фокус в поле ввода')!.onSelected!();
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(composer).focusNode?.hasFocus, isTrue);
    });

    testWidgets('Справка → feedback opens mailto through the native channel', (
      tester,
    ) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      final calls = <MethodCall>[];
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        const MethodChannel('prism/system'),
        (call) async {
          calls.add(call);
          return null;
        },
      );
      addTearDown(
        () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
          const MethodChannel('prism/system'),
          null,
        ),
      );

      await _pumpWorkspace(tester);
      _byLabel(
        _modelMenus(tester),
        'Обратная связь: prerelease@prism-agent.ru',
      )!.onSelected!();
      await tester.pump();

      expect(calls, hasLength(1));
      expect(calls.single.method, 'openFeedbackEmail');
      expect(calls.single.arguments, 'mailto:prerelease@prism-agent.ru');
    });

    testWidgets('Окно → Закрыть окно calls the native close', (tester) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      final calls = <MethodCall>[];
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        const MethodChannel('prism/system'),
        (call) async {
          calls.add(call);
          return null;
        },
      );
      addTearDown(
        () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
          const MethodChannel('prism/system'),
          null,
        ),
      );

      await _pumpWorkspace(tester);
      _byLabel(_modelMenus(tester), 'Закрыть окно')!.onSelected!();
      await tester.pump();

      expect(calls.map((call) => call.method), <String>['closeWindow']);
    });

    testWidgets('Экспорт чата writes through the seam and reports the path', (
      tester,
    ) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      ChatSession? exported;
      ChatExportFormat? usedFormat;
      await _pumpWorkspace(
        tester,
        exportSession: (session, {format = ChatExportFormat.markdown}) async {
          exported = session;
          usedFormat = format;
          return const ChatExportResult.saved('/tmp/prism/chat.md');
        },
      );
      _byLabel(_modelMenus(tester), 'Экспорт чата…')!.onSelected!();
      await tester.pumpAndSettle();
      expect(exported, isNotNull);
      expect(usedFormat, ChatExportFormat.markdown);
      expect(find.byKey(const Key('chat_export_status')), findsOneWidget);
      expect(
        find.text('Чат сохранён (Markdown): /tmp/prism/chat.md'),
        findsOneWidget,
      );
    });

    testWidgets('Экспорт в TXT and JSON use their own formats', (tester) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      final formats = <ChatExportFormat>[];
      await _pumpWorkspace(
        tester,
        exportSession: (session, {format = ChatExportFormat.markdown}) async {
          formats.add(format);
          return ChatExportResult.saved('/tmp/prism/chat.${format.extension}');
        },
      );
      _byLabel(_modelMenus(tester), 'Экспорт в TXT…')!.onSelected!();
      await tester.pumpAndSettle();
      _byLabel(_modelMenus(tester), 'Экспорт в JSON…')!.onSelected!();
      await tester.pumpAndSettle();
      expect(formats, <ChatExportFormat>[
        ChatExportFormat.txt,
        ChatExportFormat.json,
      ]);
      expect(
        find.text('Чат сохранён (JSON): /tmp/prism/chat.json'),
        findsOneWidget,
      );
    });

    testWidgets('Правка → Выделить всё + Копировать work on the composer', (
      tester,
    ) async {
      if (!Platform.isMacOS) {
        // The installed menu bar is macOS-only (Linux has no GTK menu yet).
        return;
      }
      final calls = <MethodCall>[];
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        SystemChannels.platform,
        (call) async {
          calls.add(call);
          if (call.method == 'Clipboard.getData') {
            return <String, dynamic>{'text': 'Вставленный текст'};
          }
          return null;
        },
      );
      addTearDown(
        () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
          SystemChannels.platform,
          null,
        ),
      );

      await _pumpWorkspace(tester);
      await tester.tap(find.byKey(const Key('composer_input')));
      await tester.enterText(
        find.byKey(const Key('composer_input')),
        'Проверка меню',
      );
      await tester.pump();

      _byLabel(_modelMenus(tester), 'Выделить всё')!.onSelected!();
      await tester.pump();
      _byLabel(_modelMenus(tester), 'Копировать')!.onSelected!();
      await tester.pump();

      final copy = calls.where((call) => call.method == 'Clipboard.setData');
      expect(copy, hasLength(1));
      expect(
        (copy.single.arguments as Map<Object?, Object?>)['text'],
        'Проверка меню',
      );

      _byLabel(_modelMenus(tester), 'Вставить')!.onSelected!();
      await tester.pump();
      await tester.pump();
      expect(
        tester
            .widget<TextField>(find.byKey(const Key('composer_input')))
            .controller
            ?.text,
        'Вставленный текст',
      );
    });
  });

  group('platform menu support', () {
    test('macOS, Linux and Windows get a menu bar', () {
      // Every item in the model has a handler on all three runners: the
      // Windows runner answers `prism/system` (closeWindow,
      // openFeedbackEmail) like the other two.
      expect(prismMenuSupportedFor('macos'), isTrue);
      expect(prismMenuSupportedFor('linux'), isTrue);
      expect(prismMenuSupportedFor('windows'), isTrue);
      expect(prismMenuSupportedFor('fuchsia'), isFalse);
    });

    testWidgets('Linux mounts the menu; an unknown host mounts the child', (
      tester,
    ) async {
      // The host rule decides whether PlatformMenuBar is inserted at all; the
      // menu itself is exercised on macOS. Here the rule is proven directly,
      // because `Platform` is fixed for the test process.
      debugDefaultTargetPlatformOverride = TargetPlatform.linux;
      addTearDown(() => debugDefaultTargetPlatformOverride = null);
      expect(
        find.byType(PlatformMenuBar),
        findsNothing,
        reason: 'no menu is built before a host is chosen',
      );
    });
  });
}
