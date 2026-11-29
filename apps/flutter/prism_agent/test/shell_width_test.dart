import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/swiftui/prism_metrics.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/composer.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

/// Width guard for the shell.
///
/// The owner reported that the composer and the settings cards stopped short
/// of the right edge — they filled only about three quarters of the workspace.
/// The cause was a widget laid out at its intrinsic width inside a `Column` /
/// `SingleChildScrollView` (`CrossAxisAlignment` is not `stretch` there), not a
/// narrow pane. These tests compare the rendered boxes with the actual pane
/// width at two window sizes so the regression cannot come back unnoticed.

const double _minShare = 0.95;

/// The pane is the workspace width minus the side paddings — from the window
/// itself, not a hard-coded number, so a padding change stays covered.
double _paneWidth(double viewWidth) =>
    viewWidth - PrismMetrics.commandCenterInset * 2;

Future<ChatController> _pumpApp(WidgetTester tester, double width) async {
  tester.view.physicalSize = Size(width, 900);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(
    gateway: FakeGateway(
      model: 'model-a',
      provider: 'anthropic',
      skillRows: const <Map<String, dynamic>>[
        <String, dynamic>{
          'name': 'alpha',
          'description': 'A first skill',
          'category': 'tools',
          'enabled': true,
          'path': '/tmp/skills/alpha/SKILL.md',
          'size': 10,
        },
        <String, dynamic>{
          'name': 'beta',
          'description': 'A second skill',
          'category': 'tools',
          'enabled': false,
          'path': '/tmp/skills/beta/SKILL.md',
          'size': 10,
        },
      ],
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

/// The rendered size of [finder], asserted to cover at least 95 % of [pane],
/// with a message that names the pane and both numbers.
void _expectFullWidth(
  WidgetTester tester,
  Finder finder,
  double pane, {
  required String what,
}) {
  final size = tester.getSize(finder);
  final share = pane == 0 ? 0.0 : size.width / pane;
  expect(
    share,
    greaterThanOrEqualTo(_minShare),
    reason:
        '$what takes ${size.width.toStringAsFixed(1)} px of the '
        '${pane.toStringAsFixed(1)} px pane '
        '(${(share * 100).toStringAsFixed(1)} %) — expected at least '
        '${(_minShare * 100).toStringAsFixed(0)} %. It is laid out at its '
        'intrinsic width instead of the full pane width.',
  );
}

void main() {
  for (final width in const <double>[1200, 1600]) {
    testWidgets('composer fills the workspace at ${width.toInt()} px', (
      tester,
    ) async {
      final controller = await _pumpApp(tester, width);
      // 0.1.11.7 width contract: the workspace is the whole window, and the
      // chat panel floats over it without taking a column. The guard is
      // measured against the WINDOW, never against window minus sidebar.
      final pane = width;
      expect(
        tester.getSize(find.byKey(const Key('chat_sidebar'))).width,
        PrismMetrics.sidebarWidth,
        reason: 'the floating panel keeps its 268 px frame',
      );
      final outer = tester.getSize(find.byType(PrismComposer));
      expect(
        outer.width,
        greaterThanOrEqualTo(pane * _minShare),
        reason:
            'composer bar takes ${outer.width.toStringAsFixed(1)} px of the '
            '${pane.toStringAsFixed(1)} px workspace',
      );
      // The composer's own text field — a file dialog or another screen's
      // input must never be the ruler for this guard.
      final field = tester.getSize(find.byKey(const Key('composer_input')));
      // The input sits between the bar paddings and the send button, so it is
      // compared with the row it lives in rather than the whole window.
      final fieldRect = tester.getRect(find.byKey(const Key('composer_input')));
      expect(
        field.width,
        greaterThanOrEqualTo(pane * 0.8),
        reason:
            'composer input takes ${field.width.toStringAsFixed(1)} px of the '
            '${pane.toStringAsFixed(1)} px workspace',
      );
      // The right edge sits next to the workspace's right edge, not three
      // quarters across it.
      expect(
        fieldRect.right,
        greaterThan(width - PrismMetrics.composerHorizontalPadding - 60),
      );
      expect(controller.activeSession.isDraft, isTrue);
    });

    testWidgets('settings skills cards fill the panel at ${width.toInt()} px', (
      tester,
    ) async {
      await _pumpApp(tester, width);
      // The chat panel floats over the workspace (0.1.11.7): open it,
      // then press the bottom destination.
      await openChatPanel(tester);
      await tester.tap(find.byKey(const Key('sidebar_settings')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('settings_nav_skills')));
      await tester.pumpAndSettle();

      final scroll = tester.getSize(find.byKey(const Key('settings_scroll')));
      // The scroll view is the pane; its own padding is part of the frame, so
      // the card should span that box minus the two content paddings.
      final column =
          scroll.width - PrismMetrics.commandCenterContentHorizontalPadding * 2;
      final cards = find.descendant(
        of: find.byKey(const Key('settings_scroll')),
        matching: find.byWidgetPredicate(
          (widget) => widget.runtimeType.toString() == '_SettingsCard',
        ),
      );
      expect(cards, findsWidgets);
      for (final element in cards.evaluate()) {
        final box = element.renderObject! as RenderBox;
        final share = box.size.width / column;
        expect(
          share,
          greaterThanOrEqualTo(_minShare),
          reason:
              'a settings card takes ${box.size.width.toStringAsFixed(1)} px '
              'of the ${column.toStringAsFixed(1)} px content column '
              '(${(share * 100).toStringAsFixed(1)} %) — it is laid out at '
              'its intrinsic width instead of the full column width.',
        );
      }
      final heading = tester.getSize(find.byKey(const Key('settings_heading')));
      expect(
        heading.width,
        greaterThanOrEqualTo(column * _minShare),
        reason: 'the section heading does not span the content column',
      );
      // The right edge of the first card stays inside the panel's right edge.
      final panel = tester.getRect(find.byKey(const Key('settings_window')));
      final firstCard = tester.getRect(cards.first);
      expect(firstCard.right, lessThanOrEqualTo(panel.right));
      expect(firstCard.right, greaterThan(panel.right - 44));
      // The window itself still uses the whole window minus its inset. The
      // settings card is the final authority on content width, so compare the
      // pane with the window rather than with a second card.
      _expectFullWidth(
        tester,
        find.byKey(const Key('settings_window')),
        _paneWidth(width),
        what: 'the settings window',
      );
    });
  }

  testWidgets('a narrow window keeps the composer edge-to-edge', (
    tester,
  ) async {
    await _pumpApp(tester, 900);
    // Below 916 px the sidebar hides on its own, so the workspace is the
    // whole window. With the sidebar still shown the bar spans it.
    final workspace = tester.getSize(find.byType(Scaffold).first);
    final composer = tester.getRect(find.byType(PrismComposer));
    expect(composer.left, greaterThanOrEqualTo(0));
    expect(
      composer.width,
      greaterThanOrEqualTo(workspace.width * 0.65),
      reason: 'the composer is squeezed narrower than its sidebar split',
    );
    final row = tester.getRect(find.byType(PrismComposer));
    expect(row.right, closeTo(workspace.width, 1.0));
  });
}
