import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/chat_controller.dart';
import 'package:prism_agent/core/chat_layout.dart';
import 'package:prism_agent/core/mode_store.dart';

import 'support/fake_gateway.dart';

/// `selectMode` writes fire-and-forget (the chip must not wait for the disk),
/// so tests wait for the file instead of guessing a frame count.
Future<String?> _storedMode(PrismModeStore store, String expected) async {
  for (var attempt = 0; attempt < 100; attempt++) {
    final value = await store.read();
    if (value == expected) {
      return value;
    }
    await Future<void>.delayed(const Duration(milliseconds: 5));
  }
  return store.read();
}

Future<Directory> _tempDir() async {
  final dir = await Directory.systemTemp.createTemp('prism-mode-store-');
  addTearDown(() async {
    if (await dir.exists()) {
      await dir.delete(recursive: true);
    }
  });
  return dir;
}

void main() {
  test('the store round-trips one mode id and creates its directory', () async {
    final dir = await _tempDir();
    final store = PrismModeStore(
      file: File('${dir.path}/nested/client-state.json'),
    );

    expect(await store.read(), isNull);

    await store.write('coder');

    expect(await store.read(), 'coder');
    final decoded = jsonDecode(
      await File('${dir.path}/nested/client-state.json').readAsString(),
    );
    expect(decoded['default_mode'], 'coder');
  });

  test('a malformed file reads as no saved mode instead of crashing', () async {
    final dir = await _tempDir();
    final file = File('${dir.path}/client-state.json');
    await file.writeAsString('{not json');

    final store = PrismModeStore(file: file);
    expect(await store.read(), isNull);
  });

  test(
    'the selected mode is restored at startup and inherited by a new chat',
    () async {
      final dir = await _tempDir();
      final store = PrismModeStore(file: File('${dir.path}/client-state.json'));

      final first = ChatController(
        gateway: FakeGateway(),
        modeStore: store,
        autoConnect: false,
      );
      await first.loadModes();
      first.selectMode('coder');
      expect(await _storedMode(store, 'coder'), 'coder');
      first.dispose();

      // A second launch: same store, a fresh controller and a fresh core.
      final second = ChatController(
        gateway: FakeGateway(),
        modeStore: store,
        autoConnect: false,
      );
      addTearDown(second.dispose);
      expect(second.selectedModeId, 'universal');
      await second.restoreSavedMode();
      expect(second.selectedModeId, 'coder');

      second.activeSession.messages.add(
        ChatMessage(role: ChatRole.user, text: 'Есть текст'),
      );
      second.newChat();
      expect(second.selectedModeId, 'coder');
    },
  );

  test('without a store the controller keeps its built-in default', () async {
    final controller = ChatController(
      gateway: FakeGateway(),
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await controller.loadModes();

    expect(controller.selectedModeId, 'universal');
    controller.selectMode('research');
    expect(controller.selectedModeId, 'research');
  });

  test(
    'a saved mode this core does not offer is replaced by an offered one',
    () async {
      final dir = await _tempDir();
      final store = PrismModeStore(file: File('${dir.path}/client-state.json'));
      await store.write('retired-mode');

      final controller = ChatController(
        gateway: FakeGateway(),
        modeStore: store,
        autoConnect: false,
      );
      addTearDown(controller.dispose);
      await controller.loadModes();
      await controller.restoreSavedMode();

      expect(controller.selectedModeId, isNot('retired-mode'));
      expect(controller.selectedModeId, 'universal');
      expect(await _storedMode(store, 'universal'), 'universal');
    },
  );

  test('a late restore does not overwrite a choice made in this launch', () async {
    final dir = await _tempDir();
    final store = PrismModeStore(file: File('${dir.path}/client-state.json'));
    await store.write('coder');

    final controller = ChatController(
      gateway: FakeGateway(),
      modeStore: store,
      autoConnect: false,
    );
    addTearDown(controller.dispose);
    await controller.loadModes();
    controller.selectMode('research');

    // What the constructor's fire-and-forget restore lands after a fast click.
    await controller.restoreSavedMode();

    expect(controller.selectedModeId, 'research');
    expect(await _storedMode(store, 'research'), 'research');
  });

  group('chat layout preference', () {
    test('the store round-trips the layout beside the other fields', () async {
      final dir = await _tempDir();
      final store = PrismModeStore(file: File('${dir.path}/client-state.json'));

      expect(await store.readChatLayout(), isNull);

      await store.write('coder');
      await store.writeLanguage('en');
      await store.writeInterfaceScale(1.1);
      await store.writeChatLayout(PrismChatLayout.chat);

      expect(await store.readChatLayout(), PrismChatLayout.chat);
      // Writing one field must not erase the others.
      expect(await store.read(), 'coder');
      expect(await store.readLanguage(), 'en');
      expect(await store.readInterfaceScale(), 1.1);
    });

    test('an unknown layout value is ignored, not guessed', () async {
      final dir = await _tempDir();
      final file = File('${dir.path}/client-state.json');
      await file.writeAsString('{"chat_layout":"wide"}');

      final store = PrismModeStore(file: file);
      expect(await store.readChatLayout(), isNull);
    });

    test(
      'the controller restores the saved layout on the next launch',
      () async {
        final dir = await _tempDir();
        final store = PrismModeStore(
          file: File('${dir.path}/client-state.json'),
        );

        final first = ChatController(
          gateway: FakeGateway(),
          modeStore: store,
          autoConnect: false,
        );
        expect(first.chatLayout, PrismChatLayout.expanded);
        await first.setChatLayout(PrismChatLayout.chat);
        expect(await store.readChatLayout(), PrismChatLayout.chat);
        first.dispose();

        final second = ChatController(
          gateway: FakeGateway(),
          modeStore: store,
          autoConnect: false,
        );
        addTearDown(second.dispose);
        await second.restoreSavedChatLayout();
        expect(second.chatLayout, PrismChatLayout.chat);
      },
    );

    test('without a store the shipped default is expanded', () {
      final controller = ChatController(
        gateway: FakeGateway(),
        autoConnect: false,
      );
      addTearDown(controller.dispose);
      expect(controller.chatLayout, PrismChatLayout.expanded);
    });
  });

  group('sidebar launch preference', () {
    test('the store round-trips it beside the other fields', () async {
      final dir = await _tempDir();
      final file = File('${dir.path}/client-state.json');
      final store = PrismModeStore(file: file);

      expect(await store.readShowSidebarOnLaunch(), isNull);

      await store.write('coder');
      await store.writeShowSidebarOnLaunch(false);

      expect(await store.readShowSidebarOnLaunch(), isFalse);
      // Writing one field must not erase the others.
      expect(await store.read(), 'coder');
    });

    test('the controller restores it before the first frame', () async {
      final dir = await _tempDir();
      final store = PrismModeStore(file: File('${dir.path}/client-state.json'));
      await store.writeShowSidebarOnLaunch(false);

      final controller = ChatController(
        gateway: FakeGateway(),
        modeStore: store,
        autoConnect: false,
      );
      addTearDown(controller.dispose);

      // Read synchronously in the constructor, so ChatScreen can build the
      // first frame without the list.
      expect(controller.showSidebarOnLaunch, isFalse);
    });

    test('without a store the sidebar is shown', () {
      final controller = ChatController(
        gateway: FakeGateway(),
        autoConnect: false,
      );
      addTearDown(controller.dispose);
      expect(controller.showSidebarOnLaunch, isTrue);
    });
  });
}
