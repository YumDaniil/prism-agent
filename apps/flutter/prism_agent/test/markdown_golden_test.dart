import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:prism_agent/ui/markdown/markdown_body.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/platform_keys.dart';

Future<void> _loadFont(String family, String path) async {
  final bytes = await File(path).readAsBytes();
  final loader = FontLoader(family)
    ..addFont(Future<ByteData>.value(ByteData.sublistView(bytes)));
  await loader.load();
}

Future<void> _loadMaterialIcons() async {
  final root = Platform.environment['FLUTTER_ROOT'];
  final candidates = <String>[
    if (root != null && root.isNotEmpty)
      '$root/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
    '/opt/homebrew/share/flutter/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
  ];
  for (final path in candidates) {
    if (File(path).existsSync()) {
      await _loadFont('MaterialIcons', path);
      return;
    }
  }
}

ThemeData _goldenTheme() {
  final base = buildPrismTheme();
  return base.copyWith(
    textTheme: base.textTheme.apply(fontFamily: 'SF Pro'),
    primaryTextTheme: base.primaryTextTheme.apply(fontFamily: 'SF Pro'),
  );
}

Future<void> _pumpAnswer(
  WidgetTester tester,
  String source, {
  Size size = const Size(820, 1000),
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: _goldenTheme(),
      home: Scaffold(
        backgroundColor: PrismColors.background,
        body: Align(
          alignment: Alignment.topLeft,
          child: SizedBox(
            width: 760,
            child: SingleChildScrollView(
              child: Container(
                key: const Key('markdown_golden_surface'),
                color: PrismColors.background,
                padding: const EdgeInsets.fromLTRB(24, 20, 24, 24),
                child: MarkdownBody(source: source, fontSize: 13),
              ),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

const String _answer = '''
# Проверка разметки

Обычный абзац с **жирным**, *курсивом*, `встроенным кодом`, ~~зачёркнутым~~ и [ссылкой](https://example.com/docs). Текст переносится по ширине пузыря.

## Списки

- первый пункт списка
- второй пункт с **акцентом**
- третий пункт

1. шаг с маркером `1.`
2. второй шаг

> Цитата с продолжением мысли: оригинал рисует её серым текстом у вертикальной полосы.

---

```dart
final document = MarkdownParser.parse(source);
for (final block in document) {
  print(block.runtimeType);
}
```

| Элемент | Поддержка | Примечание |
| :--- | :---: | ---: |
| Заголовки | да | 1–6 |
| Таблицы | да | прокрутка |
| Код | да | копирование |
''';

const String _streaming = '''
## Ответ в процессе

Разбор идёт по мере поступления текста, и незакрытый блок кода уже рисуется как код.

```dart
void main() {
  final document = MarkdownParser.parse(partial);
  print(document.length);
''';

/// The golden PNGs are rendered with the macOS UI font and were captured on
/// macOS; on another host the pixels differ and the comparison is meaningless.
/// The suites still built their widgets before, because a `skip:` on each test
/// is only read when that test starts and `setUpAll` ran regardless — the first
/// pump then outlived the `testWidgets` timeout on Windows. `main` returns
/// before the suite declares anything, so the runner reports «skipped».
final bool goldenSupportedOnThisHost = hostIsMacOS;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  if (!goldenSupportedOnThisHost) {
    return;
  }

  final supported =
      Platform.isMacOS && File('/System/Library/Fonts/SFNS.ttf').existsSync();

  setUpAll(() async {
    if (!supported) {
      return;
    }
    await _loadFont('SF Pro', '/System/Library/Fonts/SFNS.ttf');
    await _loadFont('SF Mono', '/System/Library/Fonts/SFNSMono.ttf');
    await _loadFont('Apple Symbols', '/System/Library/Fonts/Apple Symbols.ttf');
    await _loadMaterialIcons();
  });

  testWidgets('golden: markdown answer', (tester) async {
    await _pumpAnswer(tester, _answer);
    await expectLater(
      find.byKey(const Key('markdown_golden_surface')),
      matchesGoldenFile('goldens/markdown_answer.png'),
    );
  }, skip: !supported);

  testWidgets('golden: markdown answer while streaming an open code fence', (
    tester,
  ) async {
    await _pumpAnswer(tester, _streaming, size: const Size(820, 560));
    await expectLater(
      find.byKey(const Key('markdown_golden_surface')),
      matchesGoldenFile('goldens/markdown_streaming_code.png'),
    );
  }, skip: !supported);
}
