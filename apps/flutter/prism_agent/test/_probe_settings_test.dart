import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/theme.dart';
import 'package:prism_agent/ui/widgets/settings_window.dart';

import 'support/fake_gateway.dart';

Future<void> _pump(WidgetTester tester, FakeGateway gateway) async {
  tester.view.physicalSize = const Size(1280, 1000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final controller = ChatController(gateway: gateway);
  addTearDown(controller.dispose);
  await tester.pumpWidget(
    MaterialApp(theme: buildPrismTheme(), home: ChatScreen(controller: controller)),
  );
  await tester.pumpAndSettle();
  await tester.tap(find.byKey(const Key('sidebar_settings')));
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('probe empty text', (tester) async {
    await _pump(tester, FakeGateway(model: 'm', provider: 'p', emptyCoreAnswers: true));
    for (final section in PrismSettingsSection.values) {
      await tester.tap(find.byKey(Key('settings_nav_${section.id}')));
      await tester.pumpAndSettle();
      final scope = find.byKey(const Key('settings_window'));
      final texts = <String>[];
      for (final element in find.descendant(of: scope, matching: find.byType(Text)).evaluate()) {
        final data = (element.widget as Text).data;
        if (data != null && data.trim().isNotEmpty) texts.add(data.trim());
      }
      final heading = tester.widget<Text>(find.byKey(const Key('settings_heading'))).data;
      // ignore: avoid_print
      print('\n### ${section.id} [$heading]: ${texts.skip(17).take(22).join(' | ')}');
    }
  });
}
