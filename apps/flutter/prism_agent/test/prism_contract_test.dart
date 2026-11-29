import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/attachments.dart';
import 'package:prism_agent/core/client_settings.dart';
import 'package:prism_agent/core/debug_log.dart';
import 'package:prism_agent/core/prism_contract.dart';

void main() {
  test('the wire request is exactly the shared core-contract fixture', () {
    final fixture = jsonDecode(
      File('test/fixtures/prism_execute_params.json').readAsStringSync(),
    ) as Map<String, dynamic>;
    final params = PrismExecuteRequest(
      input: 'Проверка контракта',
      storedSessionId: 'stored-1',
      runtimeSessionId: 'runtime-1',
      executionId: 'exec-1',
      modeId: 'universal',
      actionId: 'plan',
      reasoningLevel: 'xhigh',
      workspaceRoot: '/tmp/prism-contract',
      attachments: <PrismAttachment>[
        PrismAttachment.fromFile(
          path: '/tmp/diagram.png',
          filename: 'diagram.png',
          size: 2048,
        ),
      ],
    ).toParams();

    // The same file is validated against `PrismExecuteParams` by
    // tests/tui_gateway/test_prism_execute_client_contract.py. Any key the
    // client adds here (provider/model were the 0.1.10.27 regression) breaks
    // this equality before it can reach a running core.
    expect(params, fixture['params']);
    expect(params.keys, isNot(contains('provider')));
    expect(params.keys, isNot(contains('model')));
  });

  test('prism.execute request carries every correlation field', () {
    final params = const PrismExecuteRequest(
      input: 'hello',
      storedSessionId: 'stored-1',
      runtimeSessionId: 'runtime-1',
      executionId: 'exec-1',
      workspaceRoot: '/tmp/work',
    ).toParams();

    expect(params['mode_id'], 'universal');
    expect(params['input'], 'hello');
    expect(params['session_id'], 'stored-1');
    expect(params['runtime_session_id'], 'runtime-1');
    expect(params['execution_id'], 'exec-1');
    expect(params['capabilities'], isEmpty);
    expect(params['workspace'], <String, dynamic>{
      'workspace_root': '/tmp/work',
    });
  });

  test('empty workspace stays an object, as the core expects', () {
    final params = const PrismExecuteRequest(
      input: 'hello',
      storedSessionId: 'stored-1',
      runtimeSessionId: 'runtime-1',
      executionId: 'exec-1',
    ).toParams();

    expect(params['workspace'], <String, dynamic>{});
  });

  test('an invalid reasoning level is never sent, and is logged honestly', () {
    // 0.1.10.61: a core that reported `none`/`ultra`/junk made every turn
    // answer 4002. The client now refuses to carry a level outside the wire
    // vocabulary and lets the core apply its own default instead.
    final debug = DebugLog();
    for (final level in <String>[
      'nonexistent',
      'ultra',
      'auto',
      'ultra-high',
    ]) {
      final params = PrismExecuteRequest(
        input: 'hello',
        storedSessionId: 'stored-1',
        runtimeSessionId: 'runtime-1',
        executionId: 'exec-1',
        reasoningLevel: level,
        debug: debug,
      ).toParams();

      expect(
        params.containsKey('reasoning_level'),
        isFalse,
        reason: '«$level» must not reach prism.execute',
      );
      expect(debug.entries, hasLength(1));
      expect(debug.entries.single.message, contains('«$level»'));
      expect(debug.entries.single.message, contains('not sent'));
      expect(
        debug.entries.single.message,
        contains('[off, low, medium, high, xhigh, max]'),
      );
      debug.clear();
    }
    expect(PrismExecuteRequest.acceptedReasoningLevels, <String>[
      'off',
      'low',
      'medium',
      'high',
      'xhigh',
      'max',
    ]);
  });

  test('every valid reasoning level is sent verbatim', () {
    for (final level in PrismExecuteRequest.acceptedReasoningLevels) {
      final params = PrismExecuteRequest(
        input: 'hello',
        storedSessionId: 'stored-1',
        runtimeSessionId: 'runtime-1',
        executionId: 'exec-1',
        reasoningLevel: level,
      ).toParams();

      expect(params['reasoning_level'], level);
    }
  });

  test('thinking off travels as off, never as none', () {
    final debug = DebugLog();
    final params = PrismExecuteRequest(
      input: 'hello',
      storedSessionId: 'stored-1',
      runtimeSessionId: 'runtime-1',
      executionId: 'exec-1',
      reasoningLevel: 'none',
      debug: debug,
    ).toParams();

    expect(params['reasoning_level'], 'off');
    expect(debug.entries, isEmpty);
  });

  test('reasoning level travels once, at the top level', () {
    final params = const PrismExecuteRequest(
      input: 'hello',
      storedSessionId: 'stored-1',
      runtimeSessionId: 'runtime-1',
      executionId: 'exec-1',
      reasoningLevel: 'xhigh',
    ).toParams();

    expect(params['reasoning_level'], 'xhigh');
    expect(params.containsKey('generation_settings'), isFalse);
    expect(
      (params['workspace'] as Map).containsKey('model_selection'),
      isFalse,
    );
  });

  test('mode and action ids travel only when they are set', () {
    final plain = const PrismExecuteRequest(
      input: 'hello',
      storedSessionId: 'stored-1',
      runtimeSessionId: 'runtime-1',
      executionId: 'exec-1',
    ).toParams();
    expect(plain['mode_id'], 'universal');
    expect(plain.containsKey('action_id'), isFalse);

    final picked = const PrismExecuteRequest(
      input: 'hello',
      storedSessionId: 'stored-1',
      runtimeSessionId: 'runtime-1',
      executionId: 'exec-1',
      modeId: 'coder',
      actionId: 'test',
    ).toParams();
    expect(picked['mode_id'], 'coder');
    expect(picked['action_id'], 'test');
  });

  test('attachments travel as paths plus metadata, never as bytes', () {
    final params = PrismExecuteRequest(
      input: 'hello',
      storedSessionId: 'stored-1',
      runtimeSessionId: 'runtime-1',
      executionId: 'exec-1',
      attachments: <PrismAttachment>[
        PrismAttachment.fromFile(
          path: '/tmp/diagram.png',
          filename: 'diagram.png',
          size: 2048,
        ),
      ],
    ).toParams();

    expect(params['attachments'], <Map<String, dynamic>>[
      <String, dynamic>{
        'path': '/tmp/diagram.png',
        'filename': 'diagram.png',
        'size': 2048,
        'mime_type': 'image/png',
      },
    ]);
    expect(
      (params['attachments'] as List).first.containsKey('data_base64'),
      isFalse,
    );
  });

  test('the settings payload is exactly the shared core-contract fixture', () {
    final fixture = jsonDecode(
      File('test/fixtures/prism_settings_params.json').readAsStringSync(),
    ) as Map<String, dynamic>;
    final params = const PrismClientSettings(
      showToolMessages: false,
      showLiveResponse: false,
      compactMessages: true,
      autoScrollToLatest: false,
      messageFontSize: 15,
    ).toSetParams();

    // The same file is validated against `PrismSettingsSetParams` by
    // tests/tui_gateway/test_prism_settings_rpc.py. A key the core does not
    // declare would answer 4000 before the handler runs.
    expect(params, fixture['params']);
  });
}
