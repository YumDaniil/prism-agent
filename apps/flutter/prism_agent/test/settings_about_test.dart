import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/app_info.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/release_info.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/settings_window.dart';

import 'support/fake_gateway.dart';

class _FakeReleaseSource implements PrismReleaseSource {
  _FakeReleaseSource(this.release, {this.failure, this.gate});

  PrismReleaseInfo release;
  Object? failure;
  final Completer<void>? gate;
  int calls = 0;

  @override
  Future<PrismReleaseInfo> fetchLatest() async {
    calls++;
    if (gate != null) {
      await gate!.future;
    }
    final error = failure;
    if (error != null) {
      throw error;
    }
    return release;
  }
}

PrismReleaseInfo _release({
  String? name,
  String? tag,
  String body = 'Исправлена проверка версии.',
}) {
  final resolvedName = name ?? PrismAppInfo.displayVersion;
  final resolvedTag = tag ?? 'build-${PrismAppInfo.build}';
  return PrismReleaseInfo(
    name: resolvedName,
    tag: resolvedTag,
    body: body,
    version: resolvedName.split(' ').first,
    build: int.parse(
      RegExp(r'build (\d+)').firstMatch(resolvedName)!.group(1)!,
    ),
  );
}

Future<ChatController> _pumpAbout(
  WidgetTester tester, {
  FakeGateway? gateway,
  PrismReleaseSource? releaseSource,
}) async {
  tester.view.physicalSize = const Size(1280, 1100);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway:
        gateway ??
        FakeGateway(
          model: 'anthropic/claude-sonnet-4.5',
          provider: 'anthropic',
          modelIds: const <String>['anthropic/claude-sonnet-4.5'],
          coreVersion: '0.21.3',
          profileHome: '/tmp/prism-agent-test/profile',
        ),
    autoConnect: false,
  );
  addTearDown(controller.dispose);
  await controller.connect();
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: buildPrismTheme(),
      home: PrismSettingsWindow(
        controller: controller,
        onClose: () {},
        initialSection: PrismSettingsSection.about,
        releaseSource: releaseSource,
      ),
    ),
  );
  await tester.pumpAndSettle();
  return controller;
}

String _text(WidgetTester tester, String key) {
  return tester.widget<Text>(find.byKey(Key(key))).data ?? '';
}

void main() {
  testWidgets('about shows identity, feedback and the core route', (
    tester,
  ) async {
    final gateway = FakeGateway(
      model: 'local/model',
      provider: 'local-provider',
      aboutProvider: 'core-provider',
      aboutModel: 'core/model',
      coreVersion: '0.21.3',
      profileHome: '/tmp/prism-agent-test/profile',
    );
    await _pumpAbout(tester, gateway: gateway);

    expect(find.text('${PrismAppInfo.appName} · Flutter'), findsOneWidget);
    expect(
      _text(tester, 'settings_about_app_version'),
      PrismAppInfo.displayVersion,
    );
    expect(_text(tester, 'settings_about_build'), '${PrismAppInfo.build}');
    expect(_text(tester, 'settings_about_core_version'), '0.21.3');
    expect(
      tester
          .widget<SelectableText>(
            find.byKey(const Key('settings_about_feedback')),
          )
          .data,
      PrismAppInfo.supportEmail,
    );
    // The route comes from prism.about.get, never the local settings snapshot.
    expect(_text(tester, 'settings_about_provider'), 'core-provider');
    expect(_text(tester, 'settings_about_model'), 'core/model');
    expect(
      tester
          .widget<SelectableText>(
            find.byKey(const Key('settings_about_profile_path')),
          )
          .data,
      '/tmp/prism-agent-test/profile',
    );
  });

  testWidgets('version check reports the installed build as latest', (
    tester,
  ) async {
    await _pumpAbout(tester, releaseSource: _FakeReleaseSource(_release()));
    await tester.tap(find.byKey(const Key('settings_about_check_version')));
    await tester.pumpAndSettle();

    expect(
      _text(tester, 'settings_about_version_status'),
      'Установлена последняя (build ${PrismAppInfo.build})',
    );
  });

  testWidgets('version check names the available release', (tester) async {
    final nextBuild = PrismAppInfo.build + 1;
    final nextVersion = '0.1.10.49 (build $nextBuild)';
    await _pumpAbout(
      tester,
      releaseSource: _FakeReleaseSource(
        _release(name: nextVersion, tag: 'build-$nextBuild'),
      ),
    );
    await tester.tap(find.byKey(const Key('settings_about_check_version')));
    await tester.pumpAndSettle();

    expect(
      _text(tester, 'settings_about_version_status'),
      'Доступна $nextVersion',
    );
  });

  testWidgets('version check reports a missing network honestly', (
    tester,
  ) async {
    await _pumpAbout(
      tester,
      releaseSource: _FakeReleaseSource(
        _release(),
        failure: const PrismReleaseException(PrismReleaseFailureKind.network),
      ),
    );
    await tester.tap(find.byKey(const Key('settings_about_check_version')));
    await tester.pumpAndSettle();

    expect(
      _text(tester, 'settings_about_version_status'),
      'Не удалось проверить: нет сети',
    );
  });

  testWidgets('version check reports a five-second timeout honestly', (
    tester,
  ) async {
    await _pumpAbout(
      tester,
      releaseSource: _FakeReleaseSource(
        _release(),
        failure: const PrismReleaseException(PrismReleaseFailureKind.timeout),
      ),
    );
    await tester.tap(find.byKey(const Key('settings_about_check_version')));
    await tester.pumpAndSettle();

    expect(
      _text(tester, 'settings_about_version_status'),
      'Не удалось проверить: таймаут 5 с',
    );
  });

  testWidgets('version check reports a broken release as unexpected', (
    tester,
  ) async {
    await _pumpAbout(
      tester,
      releaseSource: _FakeReleaseSource(
        const PrismReleaseInfo(name: 'Nightly', tag: 'latest', body: ''),
      ),
    );
    await tester.tap(find.byKey(const Key('settings_about_check_version')));
    await tester.pumpAndSettle();

    expect(
      _text(tester, 'settings_about_version_status'),
      'Не удалось проверить: неожиданный ответ GitHub',
    );
  });

  testWidgets('what’s new shows the release title and scrollable notes', (
    tester,
  ) async {
    final body = List<String>.generate(
      30,
      (index) => 'Строка заметок ${index + 1}: исправление и проверка.',
    ).join('\n');
    final source = _FakeReleaseSource(
      _release(name: PrismAppInfo.displayVersion, body: body),
    );
    await _pumpAbout(tester, releaseSource: source);
    await tester.tap(find.byKey(const Key('settings_about_whats_new')));
    await tester.pumpAndSettle();

    expect(
      _text(tester, 'settings_about_release_name'),
      PrismAppInfo.displayVersion,
    );
    final notes = tester.widget<SelectableText>(
      find.byKey(const Key('settings_about_release_notes')),
    );
    expect(notes.data, contains('Строка заметок 1'));
    expect(notes.data, contains('Строка заметок 30'));

    final scrollable = tester.state<ScrollableState>(
      find
          .descendant(
            of: find.byKey(const Key('settings_about_release_notes_scroll')),
            matching: find.byType(Scrollable),
          )
          .first,
    );
    expect(scrollable.position.maxScrollExtent, greaterThan(0));
    await tester.drag(
      find.byKey(const Key('settings_about_release_notes_scroll')),
      const Offset(0, -120),
    );
    await tester.pumpAndSettle();
    expect(scrollable.position.pixels, greaterThan(0));
  });

  testWidgets('what’s new without a network says so instead of pretending', (
    tester,
  ) async {
    await _pumpAbout(
      tester,
      releaseSource: _FakeReleaseSource(
        _release(),
        failure: const PrismReleaseException(PrismReleaseFailureKind.timeout),
      ),
    );
    await tester.tap(find.byKey(const Key('settings_about_whats_new')));
    await tester.pumpAndSettle();

    expect(
      _text(tester, 'settings_about_notes_error'),
      'Не удалось загрузить заметки: таймаут 5 с',
    );
    expect(find.byKey(const Key('settings_about_release_notes')), findsNothing);
  });

  testWidgets('one release request serves the check and the notes', (
    tester,
  ) async {
    final source = _FakeReleaseSource(_release(body: 'Заметки'));
    await _pumpAbout(tester, releaseSource: source);
    await tester.tap(find.byKey(const Key('settings_about_check_version')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('settings_about_whats_new')));
    await tester.pumpAndSettle();

    expect(source.calls, 1);
    expect(
      tester
          .widget<SelectableText>(
            find.byKey(const Key('settings_about_release_notes')),
          )
          .data,
      'Заметки',
    );
  });

  testWidgets('core check shows a green connection and the response time', (
    tester,
  ) async {
    await _pumpAbout(tester);
    await tester.tap(find.byKey(const Key('settings_about_check_core')));
    await tester.pumpAndSettle();

    expect(find.text('Подключено'), findsOneWidget);
    expect(find.text('Нет связи'), findsNothing);
    final latency = _text(tester, 'settings_about_core_latency');
    expect(latency, startsWith('Ответ за '));
    expect(latency, endsWith(' мс'));
  });

  testWidgets('core check failure turns the dot red and names the error', (
    tester,
  ) async {
    await _pumpAbout(
      tester,
      gateway: FakeGateway(
        model: 'anthropic/claude-sonnet-4.5',
        provider: 'anthropic',
        aboutError: 'gateway closed',
      ),
    );
    await tester.tap(find.byKey(const Key('settings_about_check_core')));
    await tester.pumpAndSettle();

    expect(find.text('Нет связи'), findsOneWidget);
    expect(find.text('Подключено'), findsNothing);
    expect(
      _text(tester, 'settings_about_core_check_error'),
      contains('gateway closed'),
    );
  });

  testWidgets(
    'a GitHub rate limit is named as a limit, not a missing network',
    (tester) async {
      await _pumpAbout(
        tester,
        releaseSource: _FakeReleaseSource(
          _release(),
          failure: const PrismReleaseException(
            PrismReleaseFailureKind.rateLimited,
          ),
        ),
      );
      await tester.tap(find.byKey(const Key('settings_about_check_version')));
      await tester.pumpAndSettle();

      expect(
        _text(tester, 'settings_about_version_status'),
        'Не удалось проверить: GitHub ограничил частоту запросов — повторите позже',
      );
    },
  );

  testWidgets('the about section is complete without a GitHub connection', (
    tester,
  ) async {
    // The release source fails, but the section never calls it on open: the
    // identity, the core route and the profile must come from the local core.
    await _pumpAbout(
      tester,
      releaseSource: _FakeReleaseSource(
        _release(),
        failure: const PrismReleaseException(PrismReleaseFailureKind.network),
      ),
    );

    expect(
      _text(tester, 'settings_about_app_version'),
      PrismAppInfo.displayVersion,
    );
    expect(_text(tester, 'settings_about_build'), '${PrismAppInfo.build}');
    expect(_text(tester, 'settings_about_provider'), 'anthropic');
    expect(
      _text(tester, 'settings_about_model'),
      'anthropic/claude-sonnet-4.5',
    );
    expect(
      tester
          .widget<SelectableText>(
            find.byKey(const Key('settings_about_profile_path')),
          )
          .data,
      '/tmp/prism-agent-test/profile',
    );
    expect(find.byKey(const Key('settings_about_error')), findsNothing);
    expect(
      _text(tester, 'settings_about_version_status'),
      'Сравним установленную сборку с последним релизом на GitHub.',
    );
  });

  testWidgets('a repeated version tap does not start a second request', (
    tester,
  ) async {
    final gate = Completer<void>();
    final source = _FakeReleaseSource(_release(), gate: gate);
    await _pumpAbout(tester, releaseSource: source);

    await tester.tap(find.byKey(const Key('settings_about_check_version')));
    await tester.tap(find.byKey(const Key('settings_about_check_version')));
    await tester.pump();
    gate.complete();
    await tester.pumpAndSettle();

    expect(source.calls, 1);
    expect(
      _text(tester, 'settings_about_version_status'),
      'Установлена последняя (build ${PrismAppInfo.build})',
    );
  });

  testWidgets('opening the notes during a check joins the same request', (
    tester,
  ) async {
    final gate = Completer<void>();
    final source = _FakeReleaseSource(_release(body: 'Заметки'), gate: gate);
    await _pumpAbout(tester, releaseSource: source);

    await tester.tap(find.byKey(const Key('settings_about_check_version')));
    await tester.pump();
    await tester.tap(find.byKey(const Key('settings_about_whats_new')));
    await tester.pump();
    gate.complete();
    await tester.pumpAndSettle();

    expect(source.calls, 1);
    expect(
      tester
          .widget<SelectableText>(
            find.byKey(const Key('settings_about_release_notes')),
          )
          .data,
      'Заметки',
    );
  });

  testWidgets('long notes are cut at first paint and can be shown in full', (
    tester,
  ) async {
    final body = '${'Заметка о сборке. ' * 2000}КОНЕЦ';
    final source = _FakeReleaseSource(_release(body: body));
    await _pumpAbout(tester, releaseSource: source);
    await tester.tap(find.byKey(const Key('settings_about_whats_new')));
    await tester.pumpAndSettle();

    SelectableText notes() => tester.widget<SelectableText>(
      find.byKey(const Key('settings_about_release_notes')),
    );
    expect(notes().data, hasLength(20000));
    expect(notes().data, isNot(contains('КОНЕЦ')));
    expect(
      _text(tester, 'settings_about_notes_truncated'),
      'Показаны первые 20000 символов.',
    );

    final showAll = find.byKey(const Key('settings_about_notes_show_all'));
    await tester.ensureVisible(showAll);
    await tester.tap(showAll);
    await tester.pumpAndSettle();

    expect(notes().data, body);
    expect(notes().data, endsWith('КОНЕЦ'));
    expect(showAll, findsNothing);
  });

  testWidgets('core latency is the real wall-clock wait, not a constant', (
    tester,
  ) async {
    final gate = Completer<void>();
    addTearDown(() {
      if (!gate.isCompleted) {
        gate.complete();
      }
    });
    await _pumpAbout(
      tester,
      gateway: FakeGateway(
        model: 'anthropic/claude-sonnet-4.5',
        provider: 'anthropic',
        aboutGate: gate,
      ),
    );

    await tester.tap(find.byKey(const Key('settings_about_check_core')));
    await tester.pump();
    await tester.runAsync(() async {
      await Future<void>.delayed(const Duration(milliseconds: 160));
      gate.complete();
    });
    await tester.pumpAndSettle();

    final match = RegExp(r'\d+')
        .firstMatch(_text(tester, 'settings_about_core_latency'));
    expect(match, isNotNull);
    expect(int.parse(match!.group(0)!), greaterThanOrEqualTo(120));
  });

  testWidgets('core check gives up after five seconds and says why', (
    tester,
  ) async {
    final gate = Completer<void>();
    addTearDown(() {
      if (!gate.isCompleted) {
        gate.complete();
      }
    });
    await _pumpAbout(
      tester,
      gateway: FakeGateway(
        model: 'anthropic/claude-sonnet-4.5',
        provider: 'anthropic',
        aboutGate: gate,
      ),
    );

    await tester.tap(find.byKey(const Key('settings_about_check_core')));
    await tester.pump();
    await tester.pump(const Duration(seconds: 5));
    await tester.pump();

    expect(
      _text(tester, 'settings_about_core_check_error'),
      contains('ядро не ответило за 5 с'),
    );
    expect(find.text('Нет связи'), findsOneWidget);
  });

  testWidgets('about stops waiting for a silent core after five seconds', (
    tester,
  ) async {
    final gate = Completer<void>();
    addTearDown(() {
      if (!gate.isCompleted) {
        gate.complete();
      }
    });
    await _pumpAbout(
      tester,
      gateway: FakeGateway(
        model: 'anthropic/claude-sonnet-4.5',
        provider: 'anthropic',
        aboutGate: gate,
      ),
    );

    expect(find.byKey(const Key('settings_about_loading')), findsOneWidget);
    await tester.pump(const Duration(seconds: 5));
    await tester.pump();

    expect(
      _text(tester, 'settings_about_error'),
      contains('ядро не ответило за 5 с'),
    );
    expect(find.byKey(const Key('settings_about_retry')), findsOneWidget);
    // Identity is compiled in, so a silent core leaves a readable section
    // with an honest error instead of an empty pane.
    expect(
      _text(tester, 'settings_about_app_version'),
      PrismAppInfo.displayVersion,
    );
    expect(_text(tester, 'settings_about_build'), '${PrismAppInfo.build}');
  });
}
