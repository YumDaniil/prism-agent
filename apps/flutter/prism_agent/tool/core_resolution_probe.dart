// Prints what the shipped autodetect resolves on this machine, when invoked
// the way the Linux bundle invokes it: no PRISM_* variables, executable inside
// `build/linux/x64/release/bundle`.
//
//   dart run tool/core_resolution_probe.dart <absolute-path-to-binary>
import 'dart:io';

import 'package:prism_agent/core/gateway_client.dart';

void main(List<String> args) {
  final binary = args.isNotEmpty
      ? args.first
      : '${Directory.current.path}/build/linux/x64/release/bundle/prism_agent';
  final env = Map<String, String>.of(Platform.environment)
    ..remove('PRISM_PROJECT_ROOT')
    ..remove('PRISM_PYTHON')
    ..remove('PRISM_CHECKOUT');
  stdout.writeln('cwd=${Directory.current.path}');
  stdout.writeln('binary=$binary');
  stdout.writeln('HOME=${env['HOME']}');
  try {
    final config = GatewayConfig.autodetect(
      environment: env,
      executablePath: binary,
      currentDirectory: Directory.current.path,
    );
    stdout.writeln('projectRoot=${config.projectRoot}');
    stdout.writeln('python=${config.pythonExecutable}');
    stdout.writeln('pythonPath=${config.pythonPath}');
    stdout.writeln('coreOk=${GatewayConfig.looksLikeCoreRoot(config.projectRoot)}');
    stdout.writeln('pythonOk=${File(config.pythonExecutable).existsSync()}');
  } on GatewayConfigurationException catch (error) {
    stdout.writeln('CONFIG_ERROR=${error.message}');
    exitCode = 2;
  }
}
