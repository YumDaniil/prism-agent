import 'dart:convert';
import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/interface_scale.dart';
import 'package:prism_agent/core/mode_store.dart';
import 'package:prism_agent/ui/chat_screen.dart';
import 'package:prism_agent/ui/prism_interface_scale.dart';
import 'package:prism_agent/ui/theme.dart';

import 'support/fake_gateway.dart';
import 'support/sidebar_panel.dart';

Future<Directory> _tempDir() async {
  final dir = await Directory.systemTemp.createTemp('prism-scale-');
  addTearDown(() async {
    if (await dir.exists()) {
      await dir.delete(recursive: true);
    }
  });
  return dir;
}

Future<void> _pumpWorkspace(
  WidgetTester tester,
  ChatController controller,
) async {
  tester.view.physicalSize = const Size(1280, 820);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  await tester.pumpWidget(
    MaterialApp(
      theme: buildPrismTheme(),
      home: ChatScreen(controller: controller),
    ),
  );
  await tester.pumpAndSettle();
  // The launch may open the floating chat panel; close it so the taps reach
  // the workspace under it (0.1.11.7).
  await closeChatPanel(tester);
}

void main() {
  group('PrismInterfaceScale', () {
    test('is 80…150 % with a 5 % grid and 10 % menu steps', () {
      expect(PrismInterfaceScale.minimum, 0.8);
      expect(PrismInterfaceScale.maximum, 1.5);
      expect(PrismInterfaceScale.step, 0.1);

      expect(PrismInterfaceScale.normalized(1.24), 1.25);
      expect(PrismInterfaceScale.normalized(1.26), 1.25);
      expect(PrismInterfaceScale.normalized(0.7), 0.8);
      expect(PrismInterfaceScale.normalized(2.4), 1.5);
      expect(PrismInterfaceScale.normalized(double.nan), 1.0);
      expect(PrismInterfaceScale.label(1.25), '125%');
      expect(PrismInterfaceScale.percent(0.8), 80);
    });
  });

  group('interface scale persistence', () {
    test('the client state file round-trips the scale', () async {
      final dir = await _tempDir();
      final store = PrismModeStore(file: File('${dir.path}/client-state.json'));

      expect(await store.readInterfaceScale(), isNull);

      await store.writeInterfaceScale(1.25);

      expect(await store.readInterfaceScale(), 1.25);
      final decoded = jsonDecode(
        await File('${dir.path}/client-state.json').readAsString(),
      );
      expect(decoded['interface_scale'], 1.25);
    });

    test('an out-of-range stored value reads as missing', () async {
      final dir = await _tempDir();
      final file = File('${dir.path}/client-state.json');
      await file.writeAsString('{"interface_scale": 9.0}');
      expect(await PrismModeStore(file: file).readInterfaceScale(), isNull);
    });

    test('the controller steps, clamps and survives a restart', () async {
      final dir = await _tempDir();
      final store = PrismModeStore(file: File('${dir.path}/client-state.json'));
      final controller = ChatController(
        gateway: FakeGateway(),
        modeStore: store,
        autoConnect: false,
      );
      addTearDown(controller.dispose);

      await controller.zoomInterfaceIn();
      expect(controller.interfaceScale, closeTo(1.1, 1e-9));
      await controller.zoomInterfaceIn();
      expect(controller.interfaceScale, closeTo(1.2, 1e-9));

      await controller.setInterfaceScale(1.24);
      expect(controller.interfaceScale, 1.25);
      await controller.setInterfaceScale(2.0);
      expect(controller.interfaceScale, 1.5);
      await controller.setInterfaceScale(0.1);
      expect(controller.interfaceScale, 0.8);

      // The last write wins; a new controller reads it back.
      await controller.setInterfaceScale(1.3);
      expect(await store.readInterfaceScale(), 1.3);

      final restarted = ChatController(
        gateway: FakeGateway(),
        modeStore: store,
        autoConnect: false,
      );
      addTearDown(restarted.dispose);
      await restarted.restoreSavedInterfaceScale();
      expect(restarted.interfaceScale, 1.3);
    });

    test('the controller without a store stays at 100 %', () async {
      final controller = ChatController(
        gateway: FakeGateway(),
        autoConnect: false,
      );
      addTearDown(controller.dispose);
      await controller.zoomInterfaceOut();
      expect(controller.interfaceScale, 0.9);
      await controller.resetInterfaceScale();
      expect(controller.interfaceScale, 1.0);
    });
  });

  group('interface scale rendering', () {
    testWidgets('125 % reaches every text through MediaQuery', (tester) async {
      final controller = ChatController(
        gateway: FakeGateway(modelIds: const <String>['model-a']),
        autoConnect: false,
      );
      addTearDown(controller.dispose);
      await controller.setInterfaceScale(1.25);
      await _pumpWorkspace(tester, controller);

      final query = tester.widget<MediaQuery>(
        find.byKey(PrismInterfaceScaleView.mediaQueryKey),
      );
      expect(query.data.textScaler.scale(13), closeTo(16.25, 0.001));
      expect(find.text('PRISM AGENT'), findsOneWidget);
    });

    testWidgets('150 % still lays out without overflow', (tester) async {
      final controller = ChatController(
        gateway: FakeGateway(modelIds: const <String>['model-a']),
        autoConnect: false,
      );
      addTearDown(controller.dispose);
      await controller.setInterfaceScale(1.5);
      await _pumpWorkspace(tester, controller);

      expect(tester.takeException(), isNull);
      expect(find.byKey(const Key('composer_input')), findsOneWidget);
    });
  });
}
