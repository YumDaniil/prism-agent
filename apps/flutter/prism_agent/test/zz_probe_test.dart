import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/app.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/widgets/chat_header.dart';
import 'package:prism_agent/ui/widgets/chat_sidebar.dart';
import 'package:prism_agent/ui/widgets/settings_window.dart';

import 'support/fake_gateway.dart';

void main() {
  testWidgets('probe', (tester) async {
    // ignore: avoid_print
    print('PROBE isMac=${Platform.isMacOS}');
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
    await tester.pumpAndSettle();
    String dump(String tag) {
      return 'PROBE $tag connected=${controller.isConnected} '
          'compact=${controller.compactWindow} '
          'chat=${find.byType(ChatScreen).evaluate().length} '
          'header=${find.byType(PrismChatHeader).evaluate().length} '
          'sidebar=${find.byType(ChatSidebar).evaluate().length} '
          'settingsWin=${find.byType(PrismSettingsWindow).evaluate().length} '
          'composer=${find.byKey(const Key('composer_input')).evaluate().length} '
          'texts=${find.byType(Text).evaluate().length}';
    }
    // ignore: avoid_print
    print(dump('launch'));
    await tester.sendKeyDownEvent(LogicalKeyboardKey.controlLeft);
    await tester.sendKeyEvent(LogicalKeyboardKey.comma);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.controlLeft);
    await tester.pumpAndSettle();
    // ignore: avoid_print
    print(dump('afterCtrlComma'));
    final labels = find.byType(Text).evaluate().take(12).map((e) => (e.widget as Text).data).toList();
    // ignore: avoid_print
    print('PROBE texts=$labels');
  });
}
