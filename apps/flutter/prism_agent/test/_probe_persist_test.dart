import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/app.dart';
import 'package:prism_agent/core/chat_controller.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

void main() {
  testWidgets('probe settings shell', (tester) async {
    tester.view.physicalSize = const Size(1280, 900);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final controller = ChatController(
      gateway: FakeGateway(
        model: 'model-a',
        provider: 'anthropic',
        modelIds: const <String>['model-a'],
      ),
    );
    addTearDown(controller.dispose);
    await tester.pumpWidget(PrismAgentApp(controller: controller));
    await tester.pumpAndSettle();
    // ignore: avoid_print
    print('connected=${controller.isConnected}');
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pump();
    // ignore: avoid_print
    print('settings opened');
    await tester.pump(const Duration(seconds: 1));
    // ignore: avoid_print
    print('pumped 1s');
    await tester.pumpAndSettle();
    // ignore: avoid_print
    print('settled');
    expect(find.byKey(const Key('settings_language_menu')), findsOneWidget);
  });
}
