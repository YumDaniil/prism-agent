import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

import 'support/platform_keys.dart';

import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/composer.dart';

/// Events that reached a [Focus] ancestor: an event our composer handled never
/// bubbles this far, an ignored one does.
final List<KeyEvent> _bubbled = <KeyEvent>[];

Future<void> _pumpComposer(WidgetTester tester, void Function(String) onSend) {
  _bubbled.clear();
  return tester.pumpWidget(
    MaterialApp(
      theme: buildPrismTheme(),
      home: Scaffold(
        body: Align(
          alignment: Alignment.bottomCenter,
          child: Focus(
            canRequestFocus: false,
            onKeyEvent: (node, event) {
              _bubbled.add(event);
              return KeyEventResult.ignored;
            },
            child: PrismComposer(
              isSending: false,
              onSend: (text, _) => onSend(text),
            ),
          ),
        ),
      ),
    ),
  );
}

bool _sawEnter() => _bubbled.any(
  (event) =>
      event is KeyDownEvent &&
      (event.logicalKey == LogicalKeyboardKey.enter ||
          event.logicalKey == LogicalKeyboardKey.numpadEnter),
);

Future<void> _press(
  WidgetTester tester,
  LogicalKeyboardKey key, {
  bool shift = false,
  bool meta = false,
  bool control = false,
}) async {
  if (meta) {
    await tester.sendKeyDownEvent(commandModifier);
  }
  if (control) {
    await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
  }
  if (shift) {
    await tester.sendKeyDownEvent(LogicalKeyboardKey.shiftLeft);
  }
  await tester.sendKeyEvent(key);
  if (shift) {
    await tester.sendKeyUpEvent(LogicalKeyboardKey.shiftLeft);
  }
  if (control) {
    await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
  }
  if (meta) {
    await tester.sendKeyUpEvent(commandModifier);
  }
  await tester.pump();
}

void main() {
  testWidgets('Enter sends the draft and is consumed', (tester) async {
    final sent = <String>[];
    await _pumpComposer(tester, sent.add);

    await tester.tap(find.byKey(const Key('composer_input')));
    await tester.enterText(find.byKey(const Key('composer_input')), 'Привет');
    await tester.pump();
    await _press(tester, LogicalKeyboardKey.enter);

    expect(sent, <String>['Привет']);
    expect(_sawEnter(), isFalse);
  });

  testWidgets('numpad Enter sends too', (tester) async {
    final sent = <String>[];
    await _pumpComposer(tester, sent.add);

    await tester.tap(find.byKey(const Key('composer_input')));
    await tester.enterText(find.byKey(const Key('composer_input')), 'Итог');
    await tester.pump();
    await _press(tester, LogicalKeyboardKey.numpadEnter);

    expect(sent, <String>['Итог']);
  });

  testWidgets('Shift+Enter adds a line and does not send', (tester) async {
    final sent = <String>[];
    await _pumpComposer(tester, sent.add);

    await tester.tap(find.byKey(const Key('composer_input')));
    await tester.enterText(find.byKey(const Key('composer_input')), 'Строка');
    await tester.pump();
    await _press(tester, LogicalKeyboardKey.enter, shift: true);

    expect(sent, isEmpty);
    expect(
      tester
          .widget<TextField>(find.byKey(const Key('composer_input')))
          .controller
          ?.text,
      'Строка\n',
    );
  });

  testWidgets('⌘/Ctrl+Enter remain a way to send', (tester) async {
    final sent = <String>[];
    await _pumpComposer(tester, sent.add);

    await tester.tap(find.byKey(const Key('composer_input')));
    await tester.enterText(find.byKey(const Key('composer_input')), 'Раз');
    await tester.pump();
    await _press(tester, LogicalKeyboardKey.enter, meta: true);
    expect(sent, <String>['Раз']);

    await tester.enterText(find.byKey(const Key('composer_input')), 'Два');
    await tester.pump();
    await _press(tester, LogicalKeyboardKey.enter, control: true);
    expect(sent, <String>['Раз', 'Два']);
  });

  testWidgets('an IME composition leaves Enter to the input method', (
    tester,
  ) async {
    final sent = <String>[];
    await _pumpComposer(tester, sent.add);

    final field = tester.widget<TextField>(
      find.byKey(const Key('composer_input')),
    );
    await tester.tap(find.byKey(const Key('composer_input')));
    await tester.pump();
    field.controller!.value = const TextEditingValue(
      text: 'nihao',
      selection: TextSelection.collapsed(offset: 5),
      composing: TextRange(start: 0, end: 5),
    );
    await tester.pump();

    await _press(tester, LogicalKeyboardKey.enter);

    expect(sent, isEmpty);
    expect(field.controller?.text, 'nihao');
    // Ignored, not handled: the IME receives Enter and can commit.
    expect(_sawEnter(), isTrue);

    field.controller!.value = const TextEditingValue(
      text: '你好',
      selection: TextSelection.collapsed(offset: 2),
    );
    await tester.pump();
    await _press(tester, LogicalKeyboardKey.enter);
    expect(sent, <String>['你好']);
  });
}
