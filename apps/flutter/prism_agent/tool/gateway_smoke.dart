// Live smoke run of the Flutter gateway client against the real Prism core.
//
//   dart run tool/gateway_smoke.dart
//
// Starts `python -m prism_cli.main serve` exactly as the app does, performs the
// same handshake, sends one `prism.execute` turn and prints every frame that
// matters (state, gateway.ready, notifications, final JSON-RPC result).
//
// This is a developer tool, not part of `flutter test`: it needs the checkout's
// Python environment and takes as long as a real core boot.

import 'dart:convert';
import 'dart:io';

import 'package:prism_agent/core/gateway_client.dart';
import 'package:prism_agent/core/prism_contract.dart';

Future<void> main() async {
  final stamp = DateTime.now().millisecondsSinceEpoch;
  final home = '${Directory.current.path}/.prism-build-scratch/smoke-home-$stamp';
  final config = GatewayConfig.autodetect(
    homeDirectory: home,
    requestTimeout: const Duration(seconds: 60),
    executeTimeout: const Duration(minutes: 2),
  );
  final gateway = GatewayClient(config: config);
  final events = <String>[];

  gateway.events.listen((event) {
    final payload = jsonEncode(event.payload);
    events.add('${event.type} $payload');
  });
  gateway.logs.listen((line) => stdout.writeln('[log] $line'));

  stdout.writeln('home=$home');
  stdout.writeln('python=${config.pythonExecutable}');
  await gateway.connect();
  stdout.writeln('state=${gateway.state.name}');
  await Future<void>.delayed(const Duration(milliseconds: 500));
  stdout.writeln('isReady=${gateway.isReady}');

  try {
    final caps = await gateway.call('gateway.capabilities');
    stdout.writeln('capabilities=$caps');

    final created = await gateway.call('session.create', <String, dynamic>{
      'title': 'flutter-gateway-smoke',
    });
    final runtimeId = created['session_id'] as String;
    final storedId = created['stored_session_id'] as String;
    stdout.writeln('session runtime=$runtimeId stored=$storedId');

    final request = PrismExecuteRequest(
      input: 'gateway smoke test',
      storedSessionId: storedId,
      runtimeSessionId: runtimeId,
      executionId: 'smoke-$stamp',
    );
    stdout.writeln('prism.execute params=${jsonEncode(request.toParams())}');
    final result = await gateway.call('prism.execute', request.toParams());
    stdout.writeln('result=${jsonEncode(result)}');
  } on GatewayException catch (error) {
    stdout.writeln('error=${error.runtimeType}: $error');
    if (error is GatewayRpcException) {
      stdout.writeln('rpc_code=${error.code} isMethodNotFound=${error.isMethodNotFound}');
    }
  } finally {
    stdout.writeln('events:');
    for (final event in events) {
      stdout.writeln('  $event');
    }
    await gateway.close();
    exit(0);
  }
}
