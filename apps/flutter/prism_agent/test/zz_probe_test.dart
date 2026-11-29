import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/app.dart';
import 'package:prism_agent/core/chat_controller.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

void main() {
  testWidgets('probe', (tester) async {
    // ignore: avoid_print
    print('P1 isMac=${Platform.isMacOS} exe=${Platform.resolvedExecutable}');
    tester.view.physicalSize = const Size(1280, 820);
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
    await tester.pump();
    final s = find.byKey(const Key('sidebar_settings'));
    final panel = find.byKey(chatPanelKey);
    final toggle = find.byKey(const Key('sidebar_toggle'));
    // ignore: avoid_print
    print('P2 conn=${controller.isConnected} panel=${panel.evaluate().length} settings=${s.evaluate().length} toggle=${toggle.evaluate().length} toggleHit=${toggle.hitTestable().evaluate().length}');
    await tester.pumpAndSettle();
    // ignore: avoid_print
    print('P3 conn=${controller.isConnected} panel=${panel.evaluate().length} settings=${s.evaluate().length}');
  });
}
