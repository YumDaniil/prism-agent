import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/swiftui/prism_metrics.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/composer.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

/// 0.1.11.8 right-edge contract, measured in pixels.
///
/// The owner reported three times that the composer's right-hand controls and
/// the settings controls stop ~20 % short of the edge. An `Align` inside a
/// `SizedBox.expand` gave the toolbar `Row` its free (content) width, so the
/// last chip never reached the padded edge. These tests print and assert the
/// actual `tester.getRect()` numbers, so a regression fails with the numbers
/// rather than a vague share.

const double _tolerance = 4;

Future<ChatController> _pumpApp(WidgetTester tester, double width) async {
  tester.view.physicalSize = Size(width, 900);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      modelIds: const <String>['model-a', 'model-b'],
    ),
  );
  addTearDown(controller.dispose);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
  return controller;
}

void main() {
  for (final width in const <double>[1200, 1600]) {
    testWidgets('composer send button sits at the right edge at $width px', (
      tester,
    ) async {
      await _pumpApp(tester, width);
      final outer = tester.getRect(find.byType(PrismComposer));
      final inner = tester.getRect(find.byKey(const Key('composer_container')));
      final send = tester.getRect(find.byKey(const Key('send_message')));
      final expectedRight =
          inner.right - PrismMetrics.composerToolbarHorizontalPadding;
      // ignore: avoid_print
      print(
        'WIDTH $width: composer=${outer.width.toStringAsFixed(1)} '
        'inner=${inner.width.toStringAsFixed(1)} '
        'send.right=${send.right.toStringAsFixed(1)} '
        'expected>=${expectedRight.toStringAsFixed(1)}',
      );
      expect(
        send.right,
        greaterThanOrEqualTo(expectedRight - _tolerance),
        reason:
            'send button right edge ${send.right.toStringAsFixed(1)} px is '
            '${(expectedRight - send.right).toStringAsFixed(1)} px short of '
            'the composer inner edge minus its toolbar padding '
            '${expectedRight.toStringAsFixed(1)} px '
            '(composer width ${inner.width.toStringAsFixed(1)} px).',
      );
      // Left controls stay at the left edge.
      final attach = tester.getRect(find.byKey(const Key('composer_attach')));
      expect(
        attach.left,
        lessThanOrEqualTo(
          inner.left +
              PrismMetrics.composerToolbarHorizontalPadding +
              _tolerance,
        ),
        reason:
            'attach button left edge ${attach.left.toStringAsFixed(1)} px is '
            'not at the composer left edge ${inner.left.toStringAsFixed(1)} px.',
      );
    });

    testWidgets('settings toggle sits at the right edge at $width px', (
      tester,
    ) async {
      await _pumpApp(tester, width);
      await openChatPanel(tester);
      await tester.tap(find.byKey(const Key('sidebar_settings')));
      await tester.pumpAndSettle();
      final window = tester.getRect(find.byKey(const Key('settings_window')));
      final scroll = tester
          .getRect(find.byKey(const Key('settings_scroll')))
          .width;
      final cardRect = tester.getRect(
        find.ancestor(
          of: find.byKey(const Key('settings_refresh_sessions_launch')),
          matching: find.byWidgetPredicate(
            (widget) => widget.runtimeType.toString() == '_SettingsCard',
          ),
        ),
      );
      final toggle = tester.getRect(
        find.byKey(const Key('settings_refresh_sessions_launch')),
      );
      final expectedRight =
          cardRect.right - PrismMetrics.controlRowHorizontalPadding;
      // ignore: avoid_print
      print(
        'SETTINGS $width: window=${window.width.toStringAsFixed(1)} '
        'scroll=$scroll '
        'card.right=${cardRect.right.toStringAsFixed(1)} '
        'toggle.right=${toggle.right.toStringAsFixed(1)} '
        'expected>=${expectedRight.toStringAsFixed(1)}',
      );
      expect(
        toggle.right,
        greaterThanOrEqualTo(expectedRight - _tolerance),
        reason:
            'settings toggle right edge ${toggle.right.toStringAsFixed(1)} px '
            'is ${(expectedRight - toggle.right).toStringAsFixed(1)} px short '
            'of the card right edge minus its row padding '
            '${expectedRight.toStringAsFixed(1)} px.',
      );
    });
  }
}
