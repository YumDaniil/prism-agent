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
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await tester.pumpWidget(PrismAgentApp(controller: controller));
    await tester.pumpAndSettle();
    // The app answers the launch overlay only once a core is connected; without
    // this the panel stays under the settings barrier and taps go nowhere.
    await controller.connect();
    await tester.pumpAndSettle();
    await openChatPanel(tester);
    await tester.tap(find.byKey(const Key('sidebar_settings')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('settings_language_menu')), findsOneWidget);
  });
}
