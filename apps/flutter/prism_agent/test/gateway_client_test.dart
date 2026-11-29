import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/gateway_client.dart';

import 'support/fake_gateway.dart';

GatewayConfig _testConfig({
  Duration timeout = const Duration(seconds: 30),
  Duration executeTimeout = const Duration(minutes: 15),
}) {
  return GatewayConfig(
    projectRoot: '.',
    pythonExecutable: 'python3',
    homeDirectory: '/tmp/prism-agent-test/runtime-home',
    requestTimeout: timeout,
    executeTimeout: executeTimeout,
  );
}

/// A real core next to this checkout: `prism_cli/`, `tui_gateway/` and a venv.
///
/// Two tests below read the *machine*, not a fixture: they assert that
/// autodetect finds the checkout the test was started from. A VM with the full
/// source tree has that; a bare runner, which checks out only what the build
/// needs, does not — and Android/Windows CI is exactly that. The condition is
/// computed, never hard-coded, so the tests still run wherever a core exists.
bool get _hasRealCore {
  final root = Directory.current.parent.parent.parent.path;
  return Directory('$root/prism_cli').existsSync() &&
      Directory('$root/tui_gateway').existsSync() &&
      (Directory('$root/.venv').existsSync() ||
          File('$root/.venv/pyvenv.cfg').existsSync());
}

void main() {
  group('GatewayConfig', () {
    test('autodetects the checkout, venv python and an isolated home', () {
      final config = GatewayConfig.autodetect();
      expect(
        File('${config.projectRoot}/prism_cli/main.py').existsSync(),
        isTrue,
      );
      expect(
        File('${config.projectRoot}/tui_gateway/entry.py').existsSync(),
        isTrue,
      );
      expect(
        config.pythonExecutable,
        anyOf(contains('.venv/bin/python'), contains(r'.venv\Scripts')),
      );
      expect(config.resolvedHomeDirectory, contains('.prism-build-scratch'));
      expect(config.resolvedHomeDirectory, isNot(contains('.hermes')));
    }, skip: _hasRealCore ? false : 'no Prism Core checkout next to the tests');

    test('default runtime home is stable across launches', () {
      // `session.list`/`resume` only survive a restart when state.db stays at
      // one path; a per-launch temp home would silently lose every chat again.
      final first = GatewayConfig.autodetect();
      final second = GatewayConfig.autodetect();
      expect(second.resolvedHomeDirectory, first.resolvedHomeDirectory);
      expect(
        first.resolvedHomeDirectory,
        endsWith(
          Platform.isWindows
              ? r'.prism-build-scratch\flutter-prism-home\profile'
              : '/flutter-prism-home/profile',
        ),
      );
      expect(first.resolvedHomeDirectory, isNot(contains('.hermes')));
    }, skip: _hasRealCore ? false : 'no Prism Core checkout next to the tests');

    test('starts the real gateway on the same command line as macOS', () {
      expect(GatewayConfig.serveArguments(54321), <String>[
        '-m',
        'prism_cli.main',
        'serve',
        '--host',
        '127.0.0.1',
        '--port',
        '54321',
        '--skip-build',
        '--isolated',
      ]);
    });

    test('hands the child an isolated home and its own WS token', () {
      final config = _testConfig();
      final env = config.environmentFor(
        '/tmp/prism-agent-test/runtime-home',
        authToken: 'secret-token',
      );
      expect(env['HERMES_HOME'], '/tmp/prism-agent-test/runtime-home');
      expect(env['PRISM_HOME'], '/tmp/prism-agent-test/runtime-home');
      expect(env['HERMES_DASHBOARD_SESSION_TOKEN'], 'secret-token');
      expect(env['PYTHONPATH'], '.');
      expect(env['PYTHONUNBUFFERED'], '1');
    });
  });

  group('JSON-RPC parsing', () {
    test('parses responses, notifications and rejects noise', () {
      final response = parseRpcFrame(
        '{"jsonrpc":"2.0","id":7,"result":{"ok":true}}',
      );
      expect(response, isNotNull);
      expect(response!.isResponse, isTrue);
      expect(response.id, 7);
      expect(response.result, <String, dynamic>{'ok': true});

      final notification = parseRpcFrame(
        '{"jsonrpc":"2.0","method":"event","params":'
        '{"type":"prism.execution.delta","payload":{"text":"hi"}}}',
      );
      expect(notification, isNotNull);
      expect(notification!.isNotification, isTrue);
      expect(notification.method, 'event');
      expect(notification.params['type'], 'prism.execution.delta');

      expect(parseRpcFrame('not json at all'), isNull);
      expect(parseRpcFrame('[]'), isNull);
      expect(parseRpcFrame('{"foo":1}'), isNull);
      expect(parseRpcFrame('   '), isNull);
    });

    test('decodes JSON-RPC errors', () {
      final frame = parseRpcFrame(
        '{"jsonrpc":"2.0","id":3,"error":'
        '{"code":-32601,"message":"unknown method"}}',
      );
      expect(frame, isNotNull);
      expect(frame!.error, isNotNull);
      expect(frame.error!.code, -32601);
      expect(frame.error!.message, 'unknown method');
    });

    test('keeps a server→client request id separate from client ids', () {
      final frame = parseRpcFrame(
        '{"jsonrpc":"2.0","id":"srq-abc123","method":"approval","params":'
        '{"session_id":"runtime-1","request_id":"req-1","choices":["once"]}}',
      );
      expect(frame, isNotNull);
      expect(frame!.isServerRequest, isTrue);
      expect(frame.isNotification, isFalse);
      expect(frame.serverRequestId, 'srq-abc123');
      expect(frame.id, isNull);
      expect(frame.params['request_id'], 'req-1');
    });

    test('splits one WebSocket text frame into several JSON-RPC documents', () {
      final frames = parseRpcFrames(
        '{"jsonrpc":"2.0","id":1,"result":{"a":1}}\n'
        '{"jsonrpc":"2.0","id":2,"result":{"b":2}}\n'
        '\n',
      );
      expect(frames, hasLength(2));
      expect(frames.map((frame) => frame.id), <int>[1, 2]);
    });
  });

  group('GatewayClient', () {
    late FakeGatewayTransport transport;

    setUp(() async {
      transport = FakeGatewayTransport();
    });

    GatewayClient client({
      Duration timeout = const Duration(seconds: 30),
      Duration executeTimeout = const Duration(minutes: 15),
    }) {
      return GatewayClient(
        config: _testConfig(timeout: timeout, executeTimeout: executeTimeout),
        transportFactory: (config) async => transport,
        reconnectConfig: const ReconnectConfig(enabled: false),
      );
    }

    test('announces connected and accepts gateway.ready silently', () async {
      final gateway = client();
      final events = <GatewayEvent>[];
      final subscription = gateway.events.listen(events.add);
      final logs = <String>[];
      final logSubscription = gateway.logs.listen(logs.add);

      await gateway.connect();
      expect(gateway.state, GatewayState.connected);
      expect(gateway.isReady, isFalse);

      transport.emit(
        '{"jsonrpc":"2.0","method":"event","params":'
        '{"type":"gateway.ready","payload":{"change_events":true}}}',
      );
      await Future<void>.delayed(Duration.zero);
      expect(gateway.isReady, isTrue);
      expect(events, isEmpty, reason: 'gateway.ready is service traffic');
      expect(logs.any((line) => line.contains('gateway.ready')), isTrue);

      await subscription.cancel();
      await logSubscription.cancel();
      await gateway.close();
    });

    test('matches responses to calls by id, including out of order', () async {
      final gateway = client();
      await gateway.connect();

      final first = gateway.call('first');
      final second = gateway.call('second');
      expect(transport.sentLines, hasLength(2));

      transport.emit('{"jsonrpc":"2.0","id":2,"result":{"value":"second"}}');
      transport.emit('{"jsonrpc":"2.0","id":1,"result":{"value":"first"}}');

      expect((await first)['value'], 'first');
      expect((await second)['value'], 'second');
      await gateway.close();
    });

    test(
      'delivers a server request as an event and answers with its id',
      () async {
        final gateway = client();
        final events = <GatewayEvent>[];
        final subscription = gateway.events.listen(events.add);
        await gateway.connect();

        transport.emit(
          '{"jsonrpc":"2.0","id":"srq-answer","method":"approval","params":'
          '{"session_id":"runtime-1","request_id":"req-1","choices":["once","deny"]}}',
        );
        await Future<void>.delayed(Duration.zero);

        expect(events, hasLength(1));
        expect(events.single.type, 'approval');
        expect(events.single.serverRequestId, 'srq-answer');

        expect(
          gateway.respond('srq-answer', <String, dynamic>{'choice': 'once'}),
          isTrue,
        );
        final line = transport.sentLines.last;
        expect(line, contains('"id":"srq-answer"'));
        expect(line, contains('"choice":"once"'));

        await subscription.cancel();
        await gateway.close();
      },
    );

    test('completes both calls batched into one WebSocket frame', () async {
      final gateway = client();
      await gateway.connect();

      final first = gateway.call('first');
      final second = gateway.call('second');
      transport.emit(
        '{"jsonrpc":"2.0","id":1,"result":{"value":"first"}}\n'
        '{"jsonrpc":"2.0","id":2,"result":{"value":"second"}}\n',
      );

      expect((await first)['value'], 'first');
      expect((await second)['value'], 'second');
      await gateway.close();
    });

    test('forwards streamed execution notifications', () async {
      final gateway = client();
      final events = <GatewayEvent>[];
      final subscription = gateway.events.listen(events.add);
      await gateway.connect();

      transport.emit(
        '{"jsonrpc":"2.0","method":"event","params":{"type":'
        '"prism.execution.delta","session_id":"runtime-1","payload":'
        '{"execution_id":"exec-1","runtime_session_id":"runtime-1",'
        '"text":"Привет"}}}',
      );
      await Future<void>.delayed(Duration.zero);

      expect(events, hasLength(1));
      expect(events.single.type, 'prism.execution.delta');
      expect(events.single.payload['text'], 'Привет');

      await subscription.cancel();
      await gateway.close();
    });

    test(
      'ignores garbage on the socket and still completes the call',
      () async {
        final gateway = client();
        await gateway.connect();
        final logs = <String>[];
        final subscription = gateway.logs.listen(logs.add);

        final call = gateway.call('ping');
        transport.emit('MCP server started: not json');
        transport.emit('{"jsonrpc":"2.0","id":99,"result":{"stray":true}}');
        transport.emit('{"jsonrpc":"2.0","id":1,"result":{"pong":true}}');

        expect((await call)['pong'], isTrue);
        expect(logs.any((line) => line.contains('Некорректный фрейм')), isTrue);
        expect(logs.any((line) => line.contains('неизвестным id=99')), isTrue);
        expect(gateway.malformedLineCount, 1);

        await subscription.cancel();
        await gateway.close();
      },
    );

    test('times out a request that never gets a response', () async {
      final gateway = client(timeout: const Duration(milliseconds: 40));
      await gateway.connect();

      await expectLater(
        gateway.call('slow.method'),
        throwsA(
          isA<GatewayTimeoutException>()
              .having((error) => error.method, 'method', 'slow.method')
              .having((error) => error.message, 'message', contains('мс')),
        ),
      );
      await gateway.close();
    });

    test('gives prism.execute its own long deadline', () async {
      final gateway = client(
        timeout: const Duration(milliseconds: 40),
        executeTimeout: const Duration(seconds: 2),
      );
      await gateway.connect();

      final call = gateway.call('prism.execute', <String, dynamic>{
        'input': 'hi',
      });
      await Future<void>.delayed(const Duration(milliseconds: 120));
      transport.emit(
        '{"jsonrpc":"2.0","id":1,"result":{"status":"success",'
        '"final_answer":"ok","errors":[]}}',
      );

      expect((await call)['final_answer'], 'ok');
      await gateway.close();
    });

    test(
      'reports process death and fails pending calls with the log path',
      () async {
        final gateway = client();
        await gateway.connect();

        final expectation = expectLater(
          gateway.call('work'),
          throwsA(
            isA<GatewayDisconnectedException>()
                .having((error) => error.message, 'message', contains('код 7'))
                .having(
                  (error) => error.logPath,
                  'logPath',
                  contains('gateway-stderr.log'),
                ),
          ),
        );
        transport.die(7);
        await expectation;
        await Future<void>.delayed(Duration.zero);

        expect(gateway.state, GatewayState.disconnected);
        expect(gateway.lastError, contains('gateway-stderr.log'));
        await gateway.close();
      },
    );

    test('restarts the gateway on connect() after a crash', () async {
      final first = FakeGatewayTransport();
      final second = FakeGatewayTransport();
      final transports = <FakeGatewayTransport>[first, second];
      var starts = 0;
      final gateway = GatewayClient(
        config: _testConfig(),
        transportFactory: (config) async => transports[starts++],
      );

      await gateway.connect();
      expect(gateway.state, GatewayState.connected);
      first.die(3);
      await Future<void>.delayed(Duration.zero);
      expect(gateway.state, GatewayState.disconnected);

      await gateway.connect();
      expect(gateway.state, GatewayState.connected);
      expect(starts, 2);
      expect(first.terminated, isTrue);

      await gateway.close();
      expect(second.terminated, isTrue);
    });

    test('rejects calls while disconnected instead of hanging', () async {
      final gateway = client();
      await expectLater(
        gateway.call('anything'),
        throwsA(isA<GatewayDisconnectedException>()),
      );
      await gateway.close();
    });
  });
}
