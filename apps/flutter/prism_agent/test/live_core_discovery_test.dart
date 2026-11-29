// Live-filesystem check of the 0.1.11.6 core discovery on a real machine.
//
//   flutter test test/live_core_discovery_test.dart
//
// Unlike the sandboxed tests, this reads the actual `$HOME` and the actual
// release bundle path, proving what the shipped Linux build resolves when it
// starts with no PRISM_* variables set. It skips itself on machines that have
// no core in `$HOME/prism-agent`.
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/gateway_client.dart';

void main() {
  test('a shipped bundle resolves \$HOME/prism-agent with no env hints', () {
    final home = Platform.environment['HOME'] ?? '';
    final installed = Directory('$home/prism-agent');
    if (!GatewayConfig.looksLikeCoreRoot(installed.path)) {
      return; // Not the Linux installer machine.
    }
    final bundle =
        '${Directory.current.path}/build/linux/x64/release/bundle/prism_agent';
    final env = Map<String, String>.of(Platform.environment)
      ..remove('PRISM_PROJECT_ROOT')
      ..remove('PRISM_PYTHON')
      ..remove('PRISM_CHECKOUT');

    final config = GatewayConfig.autodetect(
      environment: env,
      executablePath: bundle,
      currentDirectory: Directory.current.path,
    );

    // ignore: avoid_print
    print(
      <String>[
        'RESOLVED projectRoot=${config.projectRoot}',
        'RESOLVED python=${config.pythonExecutable}',
        'RESOLVED pythonPath=${config.pythonPath}',
      ].join('\n'),
    );

    expect(config.projectRoot, installed.resolveSymbolicLinksSync());
    expect(config.pythonExecutable, '$home/prism-agent/.venv/bin/python');
    expect(File(config.pythonExecutable).existsSync(), isTrue);
    expect(
      File('${config.projectRoot}/prism_cli/main.py').existsSync(),
      isTrue,
    );
    expect(Directory('${config.projectRoot}/tui_gateway').existsSync(), isTrue);
  });
}
