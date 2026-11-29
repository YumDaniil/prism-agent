import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/settings_search.dart';
import 'package:prism_agent/i18n/prism_i18n.dart';
import 'package:prism_agent/i18n/prism_strings.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/settings_window.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

Future<void> _pumpApp(WidgetTester tester) async {
  tester.view.physicalSize = const Size(1280, 900);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a'],
    ),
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
  // The chat panel floats over the workspace (0.1.11.7): open it,
  // then press the bottom destination.
  await openChatPanel(tester);
  await tester.tap(find.byKey(const Key('sidebar_settings')));
  await tester.pumpAndSettle();
}

Future<void> _search(WidgetTester tester, String query) async {
  await tester.enterText(find.byKey(const Key('settings_search')), query);
  await tester.pumpAndSettle();
}

void main() {
  tearDown(() {
    PrismI18n.instance.setLanguage(PrismLanguage.russian, notify: false);
  });

  group('the index', () {
    test('every section has parameters and every catalog key exists', () {
      for (final section in PrismSettingsSection.values) {
        final entries = prismSettingsSearchIndex
            .where((entry) => entry.sectionId == section.id)
            .toList(growable: false);
        expect(
          entries,
          isNotEmpty,
          reason: 'no parameters indexed for ${section.id}',
        );
        for (final entry in entries) {
          expect(
            PrismStrings.keys,
            contains(entry.titleKey),
            reason: 'missing title ${entry.titleKey}',
          );
          expect(
            PrismStrings.keys,
            contains(entry.keywordsKey),
            reason: 'missing keywords ${entry.keywordsKey}',
          );
        }
      }
    });

    test(
      'a section title and each parameter name answer their own section',
      () {
        for (final language in PrismLanguage.values) {
          PrismI18n.instance.setLanguage(language, notify: false);
          for (final section in PrismSettingsSection.values) {
            expect(
              prismSettingsSectionHasHit(section.title, section.id),
              isTrue,
              reason: '${section.id} title "${section.title}" ($language)',
            );
            for (final entry in prismSettingsSearchIndex.where(
              (entry) => entry.sectionId == section.id,
            )) {
              expect(
                prismSettingsSectionHasHit(entry.title, section.id),
                isTrue,
                reason: '${entry.slug}: "${entry.title}" ($language)',
              );
            }
          }
        }
      },
    );

    test('russian and english parameter words find the owning section', () {
      PrismI18n.instance.setLanguage(PrismLanguage.russian, notify: false);
      const cases = <(String, String)>[
        ('язык', 'general'),
        ('лимиты', 'general'),
        ('пресеты', 'general'),
        ('автоодобрение', 'tools'),
        ('разрешения', 'tools'),
        ('шрифт', 'appearance'),
        ('масштаб', 'appearance'),
        ('акцент', 'appearance'),
        ('почта', 'mail'),
        ('пароль', 'mail'),
        ('тариф', 'costs'),
        ('лимит', 'costs'),
        ('журнал ошибок', 'diagnostics'),
        ('сочетания клавиш', 'shortcuts'),
        ('что нового', 'about'),
        ('методы rpc', 'core'),
        ('навыки', 'skills'),
        ('каталог моделей', 'models'),
        ('маршрут', 'core'),
        ('сеансы', 'sessions'),
      ];
      for (final (word, section) in cases) {
        final hits = prismSettingsHits(word);
        expect(
          hits.any((entry) => entry.sectionId == section),
          isTrue,
          reason: '«$word» must reach $section',
        );
      }

      PrismI18n.instance.setLanguage(PrismLanguage.english, notify: false);
      const english = <(String, String)>[
        ('font size', 'appearance'),
        ('auto approve', 'tools'),
        ('mail password', 'mail'),
        ('spend limit', 'costs'),
        ('errors log', 'diagnostics'),
        ('global hotkey', 'shortcuts'),
        ('release notes', 'about'),
        ('rpc methods', 'core'),
        ('skills catalog', 'skills'),
        ('model catalog', 'models'),
        ('reasoning level', 'generation'),
        ('session list', 'sessions'),
      ];
      for (final (word, section) in english) {
        expect(
          prismSettingsHits(word).any((entry) => entry.sectionId == section),
          isTrue,
          reason: '«$word» must reach $section',
        );
      }
    });

    test('a query with no parameter is an honest miss', () {
      expect(prismSettingsHits('zzz-not-a-setting'), isEmpty);
    });
  });

  group('the search box', () {
    testWidgets('a russian parameter filters the nav and shows the hit', (
      tester,
    ) async {
      await _pumpApp(tester);
      await _search(tester, 'автоодобрение');

      expect(find.byKey(const Key('settings_nav_tools')), findsOneWidget);
      expect(find.byKey(const Key('settings_nav_general')), findsNothing);
      expect(find.byKey(const Key('settings_search_results')), findsOneWidget);
      expect(
        find.byKey(const Key('settings_search_hit_tools_auto_all')),
        findsOneWidget,
      );
      expect(find.text('Инструменты'), findsWidgets);

      await tester.tap(
        find.byKey(const Key('settings_search_open_tools_auto_all')),
      );
      await tester.pumpAndSettle();

      expect(_heading(tester), 'Инструменты');
      expect(find.byKey(const Key('settings_search_results')), findsNothing);
      expect(
        tester
            .widget<TextField>(find.byKey(const Key('settings_search')))
            .controller
            ?.text,
        isEmpty,
      );
    });

    testWidgets('«шрифт» finds the text-size row in Внешний вид', (
      tester,
    ) async {
      await _pumpApp(tester);
      await _search(tester, 'шрифт');

      expect(find.byKey(const Key('settings_nav_appearance')), findsOneWidget);
      expect(
        find.byKey(const Key('settings_search_hit_appearance_font_size')),
        findsOneWidget,
      );
    });

    testWidgets('an english word finds the parameter in the english UI', (
      tester,
    ) async {
      PrismI18n.instance.setLanguage(PrismLanguage.english);
      await _pumpApp(tester);
      await _search(tester, 'font size');

      expect(find.byKey(const Key('settings_nav_appearance')), findsOneWidget);
      expect(
        find.byKey(const Key('settings_search_hit_appearance_font_size')),
        findsOneWidget,
      );
      expect(find.text('Message text'), findsOneWidget);

      await _search(tester, 'auto approve');
      expect(find.byKey(const Key('settings_nav_tools')), findsOneWidget);
      expect(
        find.byKey(const Key('settings_search_hit_tools_auto_all')),
        findsOneWidget,
      );
    });

    testWidgets('an unknown query says nothing was found', (tester) async {
      await _pumpApp(tester);
      await _search(tester, 'zzz-not-a-setting');

      expect(find.byKey(const Key('settings_search_results')), findsNothing);
      expect(find.text('Совпадений в этом разделе нет.'), findsOneWidget);
      expect(find.byKey(const Key('settings_nav_general')), findsNothing);
    });

    testWidgets('clearing the query restores every section', (tester) async {
      await _pumpApp(tester);
      await _search(tester, 'почта');
      expect(find.byKey(const Key('settings_nav_general')), findsNothing);

      await _search(tester, '');
      for (final section in PrismSettingsSection.values) {
        expect(
          find.byKey(Key('settings_nav_${section.id}')),
          findsOneWidget,
          reason: section.id,
        );
      }
    });
  });
}

String _heading(WidgetTester tester) =>
    tester.widget<Text>(find.byKey(const Key('settings_heading'))).data!;
