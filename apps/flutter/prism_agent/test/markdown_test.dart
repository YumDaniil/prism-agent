import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/ui/markdown/markdown_model.dart';
import 'package:prism_agent/ui/markdown/markdown_parser.dart';

void main() {
  group('block parser', () {
    test('parses headings, paragraph, lists, quote and a fenced block', () {
      final blocks = MarkdownParser.parse('''
# Заголовок
## Подзаголовок

**важно**
- пункт
1. шаг
> цитата
```swift
let value = 1
```
''');

      expect(blocks, hasLength(7));
      expect(blocks[0], isA<MarkdownHeading>());
      expect((blocks[0] as MarkdownHeading).level, 1);
      expect((blocks[0] as MarkdownHeading).text, 'Заголовок');
      expect((blocks[1] as MarkdownHeading).level, 2);
      expect((blocks[2] as MarkdownParagraph).text, '**важно**');
      expect((blocks[3] as MarkdownUnorderedItem).text, 'пункт');
      expect((blocks[4] as MarkdownOrderedItem).marker, '1.');
      expect((blocks[4] as MarkdownOrderedItem).text, 'шаг');
      expect((blocks[5] as MarkdownQuote).text, 'цитата');
      final code = blocks[6] as MarkdownCodeBlock;
      expect(code.code, 'let value = 1');
      expect(code.language, 'swift');
      expect(code.closed, isTrue);
    });

    test('supports tilde fences and alternating ordered markers', () {
      final blocks = MarkdownParser.parse('''
~~~dart
final value = 1;
~~~

1) first
2) second
''');
      expect(blocks, hasLength(3));
      expect((blocks[0] as MarkdownCodeBlock).language, 'dart');
      expect((blocks[1] as MarkdownOrderedItem).marker, '1)');
      expect((blocks[2] as MarkdownOrderedItem).marker, '2)');
    });

    test('keeps an unfinished fence as a code block while streaming', () {
      final blocks = MarkdownParser.parse(
        'Intro\n\n```dart\nvoid main() {\n  print("hi");',
      );

      expect(blocks, hasLength(2));
      expect((blocks[0] as MarkdownParagraph).text, 'Intro');
      final code = blocks[1] as MarkdownCodeBlock;
      expect(code.closed, isFalse);
      expect(code.language, 'dart');
      expect(code.code, 'void main() {\n  print("hi");');
    });

    test('a closed fence is identical in shape to an open one', () {
      final open = MarkdownParser.parse('```\nline one\nline two');
      final closed = MarkdownParser.parse('```\nline one\nline two\n```');
      expect((open.single as MarkdownCodeBlock).code, 'line one\nline two');
      expect((closed.single as MarkdownCodeBlock).code, 'line one\nline two');
      expect((open.single as MarkdownCodeBlock).closed, isFalse);
      expect((closed.single as MarkdownCodeBlock).closed, isTrue);
    });

    test('parses a pipe table with alignments and escaped pipes', () {
      final blocks = MarkdownParser.parse('''
Before

| Name | Value | Note |
| :--- | :---: | ---: |
| a\\|b | 1 | left |
| long | 22 | right |

After
''');

      expect(blocks, hasLength(3));
      expect((blocks[0] as MarkdownParagraph).text, 'Before');
      final table = blocks[1] as MarkdownTable;
      expect(table.header, <String>['Name', 'Value', 'Note']);
      expect(table.alignments, <MarkdownAlignment>[
        MarkdownAlignment.leading,
        MarkdownAlignment.center,
        MarkdownAlignment.trailing,
      ]);
      expect(table.rows, hasLength(2));
      expect(table.rows.first, <String>['a|b', '1', 'left']);
      expect(table.rows.last, <String>['long', '22', 'right']);
      expect((blocks[2] as MarkdownParagraph).text, 'After');
    });

    test('a streamed table grows row by row without changing its kind', () {
      final header = MarkdownParser.parse('| A | B |\n| --- | --- |\n');
      expect(header, hasLength(1));
      expect((header.single as MarkdownTable).rows, isEmpty);

      final firstRow = MarkdownParser.parse(
        '| A | B |\n| --- | --- |\n| 1 | 2 |',
      );
      expect((firstRow.single as MarkdownTable).rows, hasLength(1));

      final secondRow = MarkdownParser.parse(
        '| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |',
      );
      expect((secondRow.single as MarkdownTable).rows, hasLength(2));
      expect((secondRow.single as MarkdownTable).rows.last, <String>['3', '4']);
    });

    test('a header line alone is still a paragraph, not a broken table', () {
      final blocks = MarkdownParser.parse('| A | B |');
      expect(blocks, hasLength(1));
      expect(blocks.single, isA<MarkdownParagraph>());
    });

    test('tables do not swallow headings, rules or fences', () {
      final blocks = MarkdownParser.parse('''
| A |
| --- |
| 1 |
## Section
---
```dart
code
```
''');
      expect(blocks, hasLength(4));
      expect(blocks[0], isA<MarkdownTable>());
      expect(blocks[1], isA<MarkdownHeading>());
      expect(blocks[2], isA<MarkdownDivider>());
      expect(blocks[3], isA<MarkdownCodeBlock>());
    });

    test('splitRow keeps empty cells and rejects rows without a pipe', () {
      expect(MarkdownParser.splitRow('| a | b |'), <String>['a', 'b']);
      expect(MarkdownParser.splitRow('| a |  |'), <String>['a', '']);
      expect(MarkdownParser.splitRow('a | b'), <String>['a', 'b']);
      expect(MarkdownParser.splitRow('plain text'), isNull);
      expect(MarkdownParser.splitRow(''), isNull);
    });
  });

  group('inline parser', () {
    test('keeps strong, emphasis, strike, code and link marks', () {
      final runs = MarkdownParser.parseInline(
        'plain **bold** *italic* ***both*** ~~gone~~ `code` '
        '[ссылка](https://example.com/docs)',
      );
      String textOf(Set<MarkdownInlineMark> marks) => runs
          .where(
            (run) =>
                run.marks.containsAll(marks) &&
                run.marks.length == marks.length,
          )
          .map((run) => run.text)
          .join();

      expect(textOf(<MarkdownInlineMark>{MarkdownInlineMark.bold}), 'bold');
      expect(textOf(<MarkdownInlineMark>{MarkdownInlineMark.italic}), 'italic');
      expect(
        textOf(<MarkdownInlineMark>{
          MarkdownInlineMark.bold,
          MarkdownInlineMark.italic,
        }),
        'both',
      );
      expect(
        textOf(<MarkdownInlineMark>{MarkdownInlineMark.strikethrough}),
        'gone',
      );
      expect(textOf(<MarkdownInlineMark>{MarkdownInlineMark.code}), 'code');
      final link = runs.firstWhere((run) => run.text == 'ссылка');
      expect(link.href, 'https://example.com/docs');
      expect(link.marks, contains(MarkdownInlineMark.link));
    });

    test('renders the whole source text with markers stripped', () {
      final runs = MarkdownParser.parseInline(
        'a **b** c *d* e `f` g [h](https://e.x) i',
      );
      expect(runs.map((run) => run.text).join(), 'a b c d e f g h i');
    });

    test('never turns javascript or file destinations into links', () {
      for (final url in <String>[
        'javascript:alert(1)',
        'file:///etc/passwd',
        'data:text/html,<script>',
      ]) {
        final runs = MarkdownParser.parseInline('[опасно]($url)');
        expect(
          runs.any((run) => run.marks.contains(MarkdownInlineMark.link)),
          isFalse,
          reason: url,
        );
        expect(runs.map((run) => run.text).join(), 'опасно');
      }
    });

    test('links may contain balanced parentheses', () {
      final runs = MarkdownParser.parseInline(
        '[wiki](https://en.wikipedia.org/wiki/Prism_(disambiguation))',
      );
      final link = runs.firstWhere(
        (run) => run.marks.contains(MarkdownInlineMark.link),
      );
      expect(link.href, 'https://en.wikipedia.org/wiki/Prism_(disambiguation)');
    });

    test('HTML stays literal and never becomes a link or widget', () {
      const source =
          '<b>bold</b> <script>alert(1)</script> <img src=x onerror=y>';
      final runs = MarkdownParser.parseInline(source);
      expect(runs.map((run) => run.text).join(), source);
      expect(
        runs.any((run) => run.marks.contains(MarkdownInlineMark.link)),
        isFalse,
      );
    });

    test('underscores inside words are not emphasis', () {
      final runs = MarkdownParser.parseInline('snake_case_name and _real_');
      expect(runs.map((run) => run.text).join(), 'snake_case_name and real');
      expect(
        runs.any(
          (run) =>
              run.text == 'snake' &&
              run.marks.contains(MarkdownInlineMark.italic),
        ),
        isFalse,
      );
      expect(
        runs.firstWhere((run) => run.text == 'real').marks,
        contains(MarkdownInlineMark.italic),
      );
    });

    test('autolinks only accept absolute destinations', () {
      final link = MarkdownParser.parseInline('<https://example.com>').single;
      expect(link.text, 'https://example.com');
      expect(link.href, 'https://example.com');

      final plain = MarkdownParser.parseInline('<not-a-url>').single;
      expect(plain.text, '<not-a-url>');
      expect(plain.href, isNull);
    });

    test('escaped markers stay literal', () {
      final runs = MarkdownParser.parseInline(r'\*not italic\* and \`code\`');
      expect(runs.map((run) => run.text).join(), '*not italic* and `code`');
      expect(runs.any((run) => run.marks.isNotEmpty), isFalse);
    });

    test('unbalanced markers terminate without hanging', () {
      final runs = MarkdownParser.parseInline('**' * 500);
      expect(runs.map((run) => run.text).join(), '**' * 500);
    });
  });

  group('performance', () {
    test('parses a 10 000+ character answer without a visible delay', () {
      final source = StringBuffer();
      var index = 0;
      while (source.length < 12000) {
        source
          ..writeln('## Раздел $index')
          ..writeln()
          ..writeln(
            'Абзац с **жирным**, *курсивом* и `кодом`, а также '
            '[ссылкой](https://example.com/$index). '
            'Он достаточно длинный, чтобы проверить перенос строк.',
          )
          ..writeln()
          ..writeln('- пункт первый')
          ..writeln('- пункт второй')
          ..writeln()
          ..writeln('```dart')
          ..writeln('final value = $index;')
          ..writeln('```')
          ..writeln();
        index++;
      }
      final text = source.toString();
      expect(text.length, greaterThan(10000));

      /// Mirrors what one render pass does: block parse plus an inline parse
      /// for every block that carries text.
      void renderPass(String value) {
        final blocks = MarkdownParser.parse(value);
        for (final block in blocks) {
          final inline = switch (block) {
            MarkdownHeading(:final text) => text,
            MarkdownParagraph(:final text) => text,
            MarkdownUnorderedItem(:final text) => text,
            MarkdownOrderedItem(:final text) => text,
            MarkdownQuote(:final text) => text,
            MarkdownTable(:final header, :final rows) => <String>[
              ...header,
              ...rows.expand((row) => row),
            ].join(' '),
            _ => '',
          };
          if (inline.isNotEmpty) {
            MarkdownParser.parseInline(inline);
          }
        }
      }

      // Warm up the JIT so the first parse does not dominate the average.
      renderPass(text);
      final stopwatch = Stopwatch()..start();
      const runs = 10;
      for (var i = 0; i < runs; i++) {
        renderPass(text);
      }
      stopwatch.stop();
      final averageMs = stopwatch.elapsedMicroseconds / runs / 1000;
      expect(
        averageMs,
        lessThan(50),
        reason: 'average parse took ${averageMs.toStringAsFixed(2)} ms',
      );
    });

    test('incremental stream prefixes stay linear enough for 60 frames', () {
      final source = StringBuffer();
      for (var i = 0; i < 120; i++) {
        source.writeln('Строка $i с **разметкой** и `кодом`.');
      }
      final text = source.toString();
      final stopwatch = Stopwatch()..start();
      for (var frame = 1; frame <= 60; frame++) {
        MarkdownParser.parse(text.substring(0, text.length * frame ~/ 60));
      }
      stopwatch.stop();
      expect(
        stopwatch.elapsedMilliseconds,
        lessThan(1000),
        reason: '60 streaming parses took ${stopwatch.elapsedMilliseconds} ms',
      );
    });
  });
}
