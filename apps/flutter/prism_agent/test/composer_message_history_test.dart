import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/composer_message_history.dart';

/// Unit tests for the ↑/↓ recall rules, ported one-for-one from
/// `PrismComposerMessageHistory` (macOS SwiftUI).
void main() {
  group('recordSent', () {
    test('only a non-empty message is remembered, in send order', () {
      final history = ComposerMessageHistory();
      history.recordSent('chat', '   ');
      history.recordSent('chat', 'Первое');
      history.recordSent('chat', '\n\t ');
      history.recordSent('chat', 'Второе');

      expect(history.messagesFor('chat'), <String>['Первое', 'Второе']);
      expect(history.messagesFor('other'), isEmpty);
    });

    test('a send drops navigation, so ↑ starts from the newest message', () {
      final history = ComposerMessageHistory();
      history.recordSent('chat', 'Первое');
      history.recordSent('chat', 'Второе');
      expect(history.moveUp('chat', 'черновик'), 'Второе');
      expect(history.isNavigating('chat'), isTrue);

      history.recordSent('chat', 'Третье');

      expect(history.isNavigating('chat'), isFalse);
      expect(history.moveUp('chat', 'снова черновик'), 'Третье');
    });
  });

  group('replaceSent', () {
    test('replaces the list with user rows and drops blank entries', () {
      final history = ComposerMessageHistory();
      history.recordSent('chat', 'Старое');
      history.replaceSent('chat', <String>['Вопрос 1', '  ', 'Вопрос 2\n']);

      expect(history.messagesFor('chat'), <String>['Вопрос 1', 'Вопрос 2\n']);
    });

    test('a load resets navigation', () {
      final history = ComposerMessageHistory();
      history.recordSent('chat', 'Старое');
      history.moveUp('chat', 'черновик');
      expect(history.isNavigating('chat'), isTrue);

      history.replaceSent('chat', <String>['Вопрос 1', 'Вопрос 2']);

      expect(history.isNavigating('chat'), isFalse);
      expect(history.moveUp('chat', 'черновик'), 'Вопрос 2');
    });
  });

  group('moveUp / moveDown', () {
    ComposerMessageHistory seeded() {
      final history = ComposerMessageHistory();
      history.recordSent('chat', 'Один');
      history.recordSent('chat', 'Два');
      history.recordSent('chat', 'Три');
      return history;
    }

    test('↑ with no history returns null and starts nothing', () {
      final history = ComposerMessageHistory();
      expect(history.moveUp('chat', 'черновик'), isNull);
      expect(history.isNavigating('chat'), isFalse);
    });

    test('first ↑ is the last message, then ↑ walks back', () {
      final history = seeded();
      expect(history.moveUp('chat', 'черновик'), 'Три');
      expect(history.moveUp('chat', 'игнорируется'), 'Два');
      expect(history.moveUp('chat', 'игнорируется'), 'Один');
    });

    test('the first message is the boundary: ↑ no longer moves', () {
      final history = seeded();
      history
        ..moveUp('chat', 'черновик')
        ..moveUp('chat', '')
        ..moveUp('chat', '');
      expect(history.moveUp('chat', ''), 'Один');
    });

    test('↓ walks forward to the newest, then returns the draft', () {
      final history = seeded();
      expect(history.moveDown('chat'), isNull, reason: 'not navigating yet');

      expect(history.moveUp('chat', 'недописанный текст'), 'Три');
      expect(history.moveUp('chat', ''), 'Два');
      expect(history.moveDown('chat'), 'Три');
      expect(history.moveDown('chat'), 'недописанный текст');
      expect(history.isNavigating('chat'), isFalse);
      // Navigation ended: ↓ has nothing to return any more.
      expect(history.moveDown('chat'), isNull);
    });

    test('after the draft comes back, ↑ starts over from the newest', () {
      final history = seeded();
      history.moveUp('chat', 'черновик');
      expect(history.moveDown('chat'), 'черновик');

      expect(history.moveUp('chat', 'новый черновик'), 'Три');
      expect(history.moveDown('chat'), 'новый черновик');
    });

    test('an empty draft is returned as an empty string, not null', () {
      final history = seeded();
      history.moveUp('chat', '');
      expect(history.moveDown('chat'), '');
    });

    test('history is per chat', () {
      final history = seeded();
      history.recordSent('other', 'Чужое');

      expect(history.moveUp('chat', ''), 'Три');
      expect(history.moveUp('other', ''), 'Чужое');
      expect(history.moveDown('chat'), '');
      expect(history.isNavigating('chat'), isFalse);
      expect(history.isNavigating('other'), isTrue);
    });
  });
}
