import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:prism_agent/ui/markdown/markdown_body.dart';
import 'package:prism_agent/ui/markdown/markdown_model.dart';
import 'package:prism_agent/ui/swiftui/prism_metrics.dart';
import 'package:prism_agent/ui/theme.dart';

Future<void> _pumpMarkdown(
  WidgetTester tester,
  String source, {
  double width = 640,
  double fontSize = 13,
}) async {
  await tester.pumpWidget(
    MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: buildPrismTheme(),
      home: Scaffold(
        backgroundColor: PrismColors.background,
        body: Align(
          alignment: Alignment.topLeft,
          child: SizedBox(
            width: width,
            child: SingleChildScrollView(
              padding: const EdgeInsets.all(16),
              child: MarkdownBody(source: source, fontSize: fontSize),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pump();
}

TextSpan? _findSpan(InlineSpan span, String text) {
  if (span is! TextSpan) {
    return null;
  }
  if (span.text == text) {
    return span;
  }
  for (final child in span.children ?? const <InlineSpan>[]) {
    final found = _findSpan(child, text);
    if (found != null) {
      return found;
    }
  }
  return null;
}

String _plainText(WidgetTester tester, Key key) {
  final widget = tester.widget<Text>(find.byKey(key));
  return widget.textSpan?.toPlainText() ?? widget.data ?? '';
}

void main() {
  testWidgets('renders headings, lists, quote, code, table and divider', (
    tester,
  ) async {
    const source = '''
# Заголовок

## Подзаголовок

Абзац с **жирным**, *курсивом*, `кодом` и [ссылкой](https://example.com).

- первый пункт
- второй пункт

1. шаг один
2. шаг два

> цитата

---

```dart
void main() {
  print("hi");
}
```

| Name | Value |
| :--- | ---: |
| alpha | 1 |
| beta | 22 |
''';
    await _pumpMarkdown(tester, source);

    final heading = tester.widget<Text>(
      find.byKey(const Key('markdown_heading_0')),
    );
    final headingStyle = heading.textSpan?.style;
    expect(headingStyle?.fontSize, 13 * PrismMetrics.markdownHeadingScale(1));
    expect(headingStyle?.fontWeight, FontWeight.w600);
    expect(headingStyle?.color, PrismColors.textStrong);

    expect(
      _plainText(tester, const Key('markdown_paragraph_2')),
      contains('Абзац'),
    );

    expect(find.text('•'), findsNWidgets(2));
    expect(find.text('1.'), findsOneWidget);
    expect(find.text('2.'), findsOneWidget);
    expect(find.byKey(const Key('markdown_quote_7')), findsOneWidget);
    expect(find.byKey(const Key('markdown_divider_8')), findsOneWidget);

    final code = tester.widget<Text>(
      find.byKey(const Key('markdown_code_text_9')),
    );
    expect(code.textSpan?.toPlainText(), 'void main() {\n  print("hi");\n}');
    expect(
      tester
          .widget<Text>(find.byKey(const Key('markdown_code_language_9')))
          .data,
      'DART',
    );
    expect(find.byKey(const Key('markdown_code_copy_9')), findsOneWidget);

    expect(find.byKey(const Key('markdown_table_10')), findsOneWidget);
    expect(
      _plainText(tester, const Key('markdown_paragraph_2')),
      isNot(contains('|')),
    );
  });

  testWidgets('a streamed answer keeps its unfinished fence as a code block', (
    tester,
  ) async {
    const partial = '## Ответ\n\n```dart\nvoid main() {\n  print("hi");';
    await _pumpMarkdown(tester, partial);

    expect(find.byKey(const Key('markdown_code_block_1')), findsOneWidget);
    expect(
      tester
          .widget<Text>(find.byKey(const Key('markdown_code_text_1')))
          .textSpan
          ?.toPlainText(),
      'void main() {\n  print("hi");',
    );

    await _pumpMarkdown(tester, '$partial\n  print("done");\n```');

    expect(find.byKey(const Key('markdown_code_block_1')), findsOneWidget);
    expect(
      tester
          .widget<Text>(find.byKey(const Key('markdown_code_text_1')))
          .textSpan
          ?.toPlainText(),
      'void main() {\n  print("hi");\n  print("done");',
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('the code copy button copies and confirms', (tester) async {
    final calls = <MethodCall>[];
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
      SystemChannels.platform,
      (call) async {
        calls.add(call);
        return null;
      },
    );
    addTearDown(
      () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        SystemChannels.platform,
        null,
      ),
    );

    await _pumpMarkdown(tester, '```dart\nfinal value = 42;\n```');
    expect(find.text('Копировать'), findsOneWidget);

    await tester.tap(find.byKey(const Key('markdown_code_copy_0')));
    await tester.pump();
    await tester.pump();

    final copy = calls.where((call) => call.method == 'Clipboard.setData');
    expect(copy, hasLength(1));
    expect(
      (copy.single.arguments as Map<Object?, Object?>)['text'],
      'final value = 42;',
    );
    expect(find.text('Скопировано'), findsOneWidget);

    await tester.pump(
      const Duration(milliseconds: PrismMetrics.markdownCodeCopyConfirmationMs),
    );
    expect(find.text('Копировать'), findsOneWidget);
  });

  testWidgets('long code lines scroll horizontally instead of wrapping', (
    tester,
  ) async {
    await _pumpMarkdown(
      tester,
      '```dart\nfinal value = "a very long code line that cannot fit";\n```',
      width: 220,
    );

    final viewport = tester.getSize(
      find.byKey(const Key('markdown_code_scroll_0')),
    );
    final code = tester.getSize(find.byKey(const Key('markdown_code_text_0')));
    expect(code.width, greaterThan(viewport.width));
    expect(
      tester
          .widget<SingleChildScrollView>(
            find.byKey(const Key('markdown_code_scroll_0')),
          )
          .scrollDirection,
      Axis.horizontal,
    );
  });

  testWidgets('a wide table scrolls horizontally instead of squeezing', (
    tester,
  ) async {
    const source = '''
| Component | Description | Notes |
| :--- | :---: | ---: |
| body-left | body-center | body-right |
| markdown renderer | Parses headings, lists, quotes and code | shipped |
| table renderer | Keeps header, alignment and rules | shipped |
''';
    await _pumpMarkdown(tester, source, width: 260);

    final viewport = tester.getSize(
      find.byKey(const Key('markdown_table_scroll_0')),
    );
    final table = tester.getSize(find.byType(Table).first);
    expect(table.width, greaterThan(viewport.width));

    final scroll = tester.widget<SingleChildScrollView>(
      find.byKey(const Key('markdown_table_scroll_0')),
    );
    expect(scroll.scrollDirection, Axis.horizontal);

    expect(
      tester.widget<Text>(find.text('body-left')).textAlign,
      TextAlign.left,
    );
    expect(
      tester.widget<Text>(find.text('body-center')).textAlign,
      TextAlign.center,
    );
    expect(
      tester.widget<Text>(find.text('body-right')).textAlign,
      TextAlign.right,
    );
  });

  testWidgets('links use the accent colour and an underline', (tester) async {
    await _pumpMarkdown(
      tester,
      'Текст и [ссылка](https://example.com) внутри.',
    );
    final text = tester.widget<Text>(
      find.byKey(const Key('markdown_paragraph_0')),
    );
    final span = _findSpan(text.textSpan!, 'ссылка');
    expect(span, isNotNull);
    final accent = buildPrismTheme().colorScheme.primary;
    expect(span!.style?.color, accent);
    expect(span.style?.decoration?.contains(TextDecoration.underline), isTrue);
  });

  testWidgets('HTML tags stay visible text, never a widget', (tester) async {
    const source = '<b>bold</b> <script>alert(1)</script>';
    await _pumpMarkdown(tester, source);

    expect(_plainText(tester, const Key('markdown_paragraph_0')), source);
    expect(find.byType(RichText), findsWidgets);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a burst of source updates renders only the latest text', (
    tester,
  ) async {
    final notifier = ValueNotifier<String>('старт');
    addTearDown(notifier.dispose);
    await tester.pumpWidget(
      MaterialApp(
        theme: buildPrismTheme(),
        home: Scaffold(
          body: ValueListenableBuilder<String>(
            valueListenable: notifier,
            builder: (context, value, child) =>
                MarkdownBody(source: value, fontSize: 13),
          ),
        ),
      ),
    );
    await tester.pump();

    for (var i = 0; i < 40; i++) {
      notifier.value = 'строка $i';
    }
    await tester.pump();

    expect(_plainText(tester, const Key('markdown_paragraph_0')), 'строка 39');
    expect(tester.takeException(), isNull);
  });

  testWidgets('a half-typed emphasis marker is literal until it closes', (
    tester,
  ) async {
    await _pumpMarkdown(tester, 'Это **жирн');
    expect(_plainText(tester, const Key('markdown_paragraph_0')), 'Это **жирн');

    await _pumpMarkdown(tester, 'Это **жирный** текст');
    expect(
      _plainText(tester, const Key('markdown_paragraph_0')),
      'Это жирный текст',
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('a burst of deltas parses at most once per frame', (
    tester,
  ) async {
    final parsed = <List<MarkdownBlock>>[];
    final parser = MarkdownFrameParser(onParsed: parsed.add);
    addTearDown(parser.dispose);

    for (var i = 0; i < 40; i++) {
      parser.submitSync('строка $i');
    }
    await tester.pump();

    expect(parser.parseCount, lessThanOrEqualTo(2));
    expect(parsed, isNotEmpty);
    expect((parsed.last.single as MarkdownParagraph).text, 'строка 39');

    final next = parser.submitSync('следующий кадр');
    expect((next!.single as MarkdownParagraph).text, 'следующий кадр');
  });

  testWidgets('a 10 000 character answer renders without an exception', (
    tester,
  ) async {
    final source = StringBuffer();
    for (var i = 0; i < 120; i++) {
      source
        ..writeln('## Раздел $i')
        ..writeln()
        ..writeln('Абзац **$i** с [ссылкой](https://example.com/$i).')
        ..writeln()
        ..writeln('- пункт')
        ..writeln()
        ..writeln('```dart')
        ..writeln('final value = $i;')
        ..writeln('```')
        ..writeln();
    }
    expect(source.length, greaterThan(10000));

    await _pumpMarkdown(tester, source.toString());
    expect(find.byKey(const Key('markdown_body')), findsOneWidget);
    expect(find.byKey(const Key('markdown_heading_0')), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
