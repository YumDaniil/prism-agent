import 'dart:io';
import 'package:material_ui/material_ui.dart';
import 'package:flutter/rendering.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/app.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

void main() {
  testWidgets('panel state at launch', (tester) async {
    // ignore: avoid_print
    print('isMac=${Platform.isMacOS} os=${Platform.operatingSystem}');
    tester.view.physicalSize = const Size(1280, 820);
    tester.view.devicePixelRatio = 1.0;
    final controller = ChatController(
      gateway: FakeGateway(model: 'model-a', provider: 'anthropic', modelIds: const <String>['model-a']),
    );
    addTearDown(controller.dispose);
    await tester.pumpWidget(PrismAgentApp(controller: controller));
    await tester.pump();
    final s = find.byKey(const Key('sidebar_settings'));
    final st = tester.state(find.byType(ChatScreen));
    final f = st as dynamic;
    // ignore: avoid_print
    print('Q0 visible=${f.mounted} compact=${controller.compactWindow} launchCC=${controller.clientSettings.launchOpenCommandCenter} loaded=${controller.clientSettingsLoaded}');
    // ignore: avoid_print
    print('A0 connected=${controller.isConnected} panel=${find.byKey(chatPanelKey).evaluate().length} hit=${s.hitTestable().evaluate().length}');
    await tester.pumpAndSettle();
    // ignore: avoid_print
    print('A0b connected=${controller.isConnected} panel=${find.byKey(chatPanelKey).evaluate().length} hit=${s.hitTestable().evaluate().length}');
    final h = HitTestResult();
    tester.binding.hitTestInView(h, tester.getCenter(s), tester.view.viewId);
    // ignore: avoid_print
    print('A connected=${controller.isConnected} panel=${find.byKey(chatPanelKey).evaluate().length} hit=${s.hitTestable().evaluate().length} top=${h.path.take(3).map((e) => e.target.runtimeType).toList()}');
    await controller.connect();
    await tester.pumpAndSettle();
    final h2 = HitTestResult();
    tester.binding.hitTestInView(h2, tester.getCenter(s), tester.view.viewId);
    // ignore: avoid_print
    print('B connected=${controller.isConnected} panel=${find.byKey(chatPanelKey).evaluate().length} hit=${s.hitTestable().evaluate().length} top=${h2.path.take(3).map((e) => e.target.runtimeType).toList()}');
  });
}
