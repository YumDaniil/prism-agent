import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'support/platform_keys.dart';

import 'package:prism_agent/core/composer_message_history.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/composer.dart';

/// ↑/↓ recall inside the composer field (0.1.11.10).
///
/// What a widget test can see is the result: a consumed arrow replaces the
/// field's text, an ignored one leaves the text (and the history) alone. The
/// caret movement of an ignored arrow is the OS binding's work and is verified
/// on the running app, not here.
Future<void> _pump(
  WidgetTester tester,
  ComposerMessageHistory history, {
  String chatId = 'chat',
  TextEditingController? controller,
}) {
  return tester.pumpWidget(
    MaterialApp(
      theme: buildPrismTheme(),
      home: Scaffold(
        body: Align(
          alignment: Alignment.bottomCenter,
          child: PrismComposer(
            isSending: false,
            onSend: (text, _) {},
            controller: controller,
            messageHistory: history,
            chatId: chatId,
          ),
        ),
      ),
    ),
  );
}

Future<void> _press(
  WidgetTester tester,
  LogicalKeyboardKey key, {
  bool shift = false,
  bool meta = false,
}) async {
  // A modifier sent as its own key event keeps marking the next key event as
  // modified, so the arrow itself arrives with ⇧/⌘ — exactly what the field
  // must leave alone. `tester.sendKeyDownEvent(..., physicalKey:)` alone does
  // not clear that mark between tests, which would leak Shift into every
  // later press.
  if (meta || shift) {
    await tester.sendKeyDownEvent(
      meta ? commandModifier : LogicalKeyboardKey.shiftLeft,
    );
    await tester.pump();
  }
  await tester.sendKeyEvent(key);
  if (meta || shift) {
    await tester.sendKeyUpEvent(
      meta ? commandModifier : LogicalKeyboardKey.shiftLeft,
    );
    await tester.pump();
  }
  await tester.pump();
}

TextEditingController _field(WidgetTester tester) => tester
    .widget<TextField>(find.byKey(const Key('composer_input')))
    .controller!;

/// Types [text] into the focused field and puts the caret at [offset].
Future<void> _draft(WidgetTester tester, String text, {int? caret}) async {
  await tester.tap(find.byKey(const Key('composer_input')));
  await tester.enterText(find.byKey(const Key('composer_input')), text);
  final controller = _field(tester);
  controller.value = TextEditingValue(
    text: text,
    selection: TextSelection.collapsed(offset: caret ?? text.length),
  );
  await tester.pump();
}

void main() {
  testWidgets('↑ puts the last sent message in', (tester) async {
    final history = ComposerMessageHistory()
      ..recordSent('chat', 'Первый вопрос')
      ..recordSent('chat', 'Второй вопрос');
    await _pump(tester, history);
    await _draft(tester, 'черновик', caret: 0);

    await _press(tester, LogicalKeyboardKey.arrowUp);

    expect(_field(tester).text, 'Второй вопрос');
    expect(
      _field(tester).selection,
      const TextSelection.collapsed(offset: 'Второй вопрос'.length),
      reason: 'the caret lands at the end of the recalled text',
    );

    // A second ↑ is the message before it.
    await _press(tester, LogicalKeyboardKey.arrowUp);
    expect(_field(tester).text, 'Первый вопрос');

    // Boundary: the first message is as far back as recall goes.
    await _press(tester, LogicalKeyboardKey.arrowUp);
    expect(_field(tester).text, 'Первый вопрос');
  });

  testWidgets('↓ returns the draft that was in the field before ↑', (
    tester,
  ) async {
    final history = ComposerMessageHistory()..recordSent('chat', 'Вопрос');
    await _pump(tester, history);
    await _draft(tester, 'мысли');

    await _press(tester, LogicalKeyboardKey.arrowUp);
    expect(_field(tester).text, 'Вопрос');

    await _press(tester, LogicalKeyboardKey.arrowDown);
    expect(_field(tester).text, 'мысли');
    expect(_field(tester).selection, const TextSelection.collapsed(offset: 5));
  });

  testWidgets('with Shift the history does not take the arrow', (tester) async {
    final history = ComposerMessageHistory()..recordSent('chat', 'Вопрос');
    await _pump(tester, history);
    await _draft(tester, 'строка', caret: 0);

    await _press(tester, LogicalKeyboardKey.arrowUp, shift: true);

    // A caret move (or a selection) is not a recall: the text is untouched
    // and no navigation started.
    expect(_field(tester).text, 'строка');
    expect(history.isNavigating('chat'), isFalse);
  });

  testWidgets('⌘↑ is not ours either', (tester) async {
    final history = ComposerMessageHistory()..recordSent('chat', 'Вопрос');
    await _pump(tester, history);
    await _draft(tester, 'строка', caret: 0);

    await _press(tester, LogicalKeyboardKey.arrowUp, meta: true);

    expect(_field(tester).text, 'строка');
    expect(history.isNavigating('chat'), isFalse);
  });

  testWidgets('a multiline draft: ↑ recalls on the first line only', (
    tester,
  ) async {
    final history = ComposerMessageHistory()
      ..recordSent('chat', 'Раньше отправленное');
    await _pump(tester, history);
    const draft = 'первая строка\nвторая строка';
    await _draft(tester, draft, caret: draft.length);

    // Caret on the second (last) line: ↑ belongs to the text. No recall.
    await _press(tester, LogicalKeyboardKey.arrowUp);
    expect(_field(tester).text, draft);
    expect(history.isNavigating('chat'), isFalse);

    // Caret on the first line: ↑ leaves the text for the history.
    _field(tester).selection = const TextSelection.collapsed(offset: 0);
    await tester.pump();
    expect(_field(tester).text, draft);
    await _press(tester, LogicalKeyboardKey.arrowUp);
    expect(_field(tester).text, 'Раньше отправленное');
  });

  testWidgets('a multiline draft: ↓ hands the draft back on the last line '
      'only', (tester) async {
    final history = ComposerMessageHistory()
      ..recordSent('chat', 'Раньше отправленное');
    await _pump(tester, history);
    const draft = 'первая строка\nвторая строка';
    await _draft(tester, draft, caret: 0);
    await _press(tester, LogicalKeyboardKey.arrowUp);
    expect(_field(tester).text, 'Раньше отправленное');

    // Row 1 of two is not the last row: ↓ never reaches the history. A caret
    // at 3 (after «aaa», before the break) is the row-1 end on screen; 4
    // would be the start of row 2.
    await _draft(tester, 'aaa\nbbb', caret: 3);
    await _press(tester, LogicalKeyboardKey.arrowDown);
    expect(_field(tester).text, 'aaa\nbbb');

    // The very end of the last row: ↓ leaves the text and returns the draft.
    _field(tester).selection = const TextSelection.collapsed(offset: 7);
    await tester.pump();
    expect(_field(tester).text, 'aaa\nbbb');
    await _press(tester, LogicalKeyboardKey.arrowDown);
    expect(_field(tester).text, draft);
  });

  testWidgets('without history the arrows are left alone', (tester) async {
    await _pump(tester, ComposerMessageHistory());
    await _draft(tester, 'текст', caret: 5);

    await _press(tester, LogicalKeyboardKey.arrowUp);

    expect(_field(tester).text, 'текст');
  });

  testWidgets('another chat\'s history is not recalled', (tester) async {
    final history = ComposerMessageHistory()..recordSent('other', 'Чужое');
    await _pump(tester, history, chatId: 'chat');
    await _draft(tester, 'мой', caret: 0);

    await _press(tester, LogicalKeyboardKey.arrowUp);

    expect(_field(tester).text, 'мой');
    expect(history.isNavigating('other'), isFalse);
  });

  testWidgets('a message sent with Enter is recalled right away', (
    tester,
  ) async {
    final history = ComposerMessageHistory();
    final sent = <String>[];
    await tester.pumpWidget(
      MaterialApp(
        theme: buildPrismTheme(),
        home: Scaffold(
          body: Align(
            alignment: Alignment.bottomCenter,
            child: PrismComposer(
              isSending: false,
              onSend: (text, _) {
                history.recordSent('chat', text);
                sent.add(text);
              },
              messageHistory: history,
              chatId: 'chat',
            ),
          ),
        ),
      ),
    );

    await _draft(tester, 'Привет');
    await _press(tester, LogicalKeyboardKey.enter);
    expect(sent, <String>['Привет']);

    await _press(tester, LogicalKeyboardKey.arrowUp);
    expect(_field(tester).text, 'Привет');
  });
}
