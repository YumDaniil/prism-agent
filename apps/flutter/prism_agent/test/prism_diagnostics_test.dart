import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/prism_diagnostics.dart';
import 'package:prism_agent/i18n/prism_i18n.dart';

/// The client half of «Диагностика»: the twelve explained kinds, the journal
/// rows and the check report. The core's own rules are pinned in
/// `tests/tui_gateway/test_prism_diagnostics_rpc.py`; this file pins what the
/// window shows and what «Скопировать отчёт» puts on the clipboard.
void main() {
  tearDown(() => PrismI18n.instance.setLanguage(PrismLanguage.russian));

  group('catalog', () {
    test('has the twelve kinds in the reference order', () {
      expect(prismDiagnosticsKinds, hasLength(12));
      expect(prismDiagnosticsKinds.map((kind) => kind.code).toList(), <String>[
        'unauthorized',
        'forbidden',
        'not_found',
        'rate_limit',
        'server_error',
        'timeout',
        'network',
        'missing_key',
        'keychain',
        'core',
        'file_access',
        'catalog',
      ]);
      expect(prismDiagnosticsKinds.map((kind) => kind.label).toList(), <String>[
        '401',
        '403',
        '404',
        '429',
        '500/502/503/504',
        'timeout',
        'network',
        'missing_key',
        'keychain',
        'core',
        'file_access',
        'catalog',
      ]);
    });

    test('every kind has a Russian title and hint', () {
      for (final kind in prismDiagnosticsKinds) {
        expect(kind.title.trim(), isNotEmpty, reason: kind.code);
        expect(kind.hint.trim(), isNotEmpty, reason: kind.code);
        expect(kind.title, isNot(kind.titleKey));
        expect(kind.hint, isNot(kind.hintKey));
      }
      expect(prismDiagnosticsKindFor('unauthorized')!.title, 'Ключ не принят');
      expect(
        prismDiagnosticsKindFor('forbidden')!.title,
        'Доступ заблокирован',
      );
      expect(
        prismDiagnosticsKindFor('server_error')!.title,
        'Сбой на стороне провайдера',
      );
      expect(
        prismDiagnosticsKindFor('catalog')!.title,
        'Список моделей недоступен',
      );
    });

    test('an unknown or empty code resolves to no description', () {
      expect(prismDiagnosticsKindFor(''), isNull);
      expect(prismDiagnosticsKindFor('made_up'), isNull);
    });

    test('the English catalog is complete too', () {
      PrismI18n.instance.setLanguage(PrismLanguage.english);
      for (final kind in prismDiagnosticsKinds) {
        expect(kind.title.trim(), isNotEmpty, reason: kind.code);
        expect(kind.hint.trim(), isNotEmpty, reason: kind.code);
      }
      expect(
        prismDiagnosticsKindFor('unauthorized')!.title,
        'Key not accepted',
      );
    });
  });

  group('period', () {
    test('maps the wire values and falls back to all', () {
      expect(
        PrismDiagnosticsPeriod.fromWire('day'),
        PrismDiagnosticsPeriod.day,
      );
      expect(
        PrismDiagnosticsPeriod.fromWire('week'),
        PrismDiagnosticsPeriod.week,
      );
      expect(
        PrismDiagnosticsPeriod.fromWire('all'),
        PrismDiagnosticsPeriod.all,
      );
      expect(
        PrismDiagnosticsPeriod.fromWire('month'),
        PrismDiagnosticsPeriod.all,
      );
      expect(
        PrismDiagnosticsPeriod.values.map((period) => period.wireValue),
        <String>['all', 'week', 'day'],
      );
    });
  });

  group('journal rows', () {
    test(
      'parse epoch seconds into local time and format like the reference',
      () {
        final moment = DateTime(2026, 11, 20, 9, 5, 7);
        final entry = PrismDiagnosticsError.fromJson(<String, dynamic>{
          'time': moment.millisecondsSinceEpoch / 1000.0,
          'chat': 'Ремонт кухни',
          'message': 'LLM call failed: 500 boom',
          'code': 'server_error',
        });

        expect(entry.time, moment);
        expect(entry.formattedTime, '20.11.2026 09:05:07');
        expect(entry.chatLabel, 'Ремонт кухни');
        expect(entry.code, 'server_error');
      },
    );

    test('a missing chat is labelled instead of left blank', () {
      final entry = PrismDiagnosticsError.fromJson(<String, dynamic>{
        'time': 0,
        'message': 'boom',
      });

      expect(entry.chat, isEmpty);
      expect(entry.chatLabel, 'Без чата');
    });

    test('a broken or absent time is not painted as 1970', () {
      for (final raw in <Object?>[
        null,
        'not-a-number',
        double.nan,
        double.infinity,
        double.negativeInfinity,
        1e300,
        -1,
      ]) {
        final entry = PrismDiagnosticsError.fromJson(<String, dynamic>{
          'time': raw,
          'message': 'boom',
        });

        expect(entry.hasTime, isFalse, reason: '$raw');
        expect(entry.formattedTime, '—', reason: '$raw');
        expect(entry.message, 'boom');
      }
    });

    test('a valid epoch still formats in local time', () {
      final entry = PrismDiagnosticsError.fromJson(<String, dynamic>{
        'time': 1.0,
        'message': 'boom',
      });

      expect(entry.hasTime, isTrue);
      expect(entry.formattedTime, endsWith(':00:01'));
    });

    test(
      'the list keeps the core order (newest first) and drops empty text',
      () {
        final payload = <String, dynamic>{
          'errors': <Map<String, dynamic>>[
            <String, dynamic>{
              'time': 300.0,
              'message': 'newer',
              'code': 'core',
            },
            <String, dynamic>{
              'time': 100.0,
              'message': 'older',
              'code': 'core',
            },
            <String, dynamic>{'time': 200.0, 'message': '   ', 'code': 'core'},
          ],
        };

        final rows = PrismDiagnosticsError.listFromPayload(payload);

        expect(rows.map((row) => row.message), <String>['newer', 'older']);
      },
    );
  });

  group('check report', () {
    Map<String, dynamic> payload({required bool ok}) {
      return <String, dynamic>{
        'checked_at':
            DateTime(2026, 11, 20, 12, 0, 0).millisecondsSinceEpoch / 1000.0,
        'ok': ok,
        'passed': ok ? 3 : 2,
        'total': 3,
        'items': <Map<String, dynamic>>[
          <String, dynamic>{
            'id': 'core',
            'title': 'Prism Core',
            'ok': true,
            'detail': 'Core отвечает, версия 0.21.3.',
          },
          <String, dynamic>{
            'id': 'data_folder',
            'title': 'Папка данных',
            'ok': true,
            'detail': '/Users/prism/.hermes/profiles/work',
          },
          <String, dynamic>{
            'id': 'provider_key',
            'title': 'Ключ активного провайдера',
            'ok': ok,
            'detail': ok
                ? 'Ключ провайдера Test сохранён.'
                : 'Для провайдера Test нет сохранённого ключа.',
          },
        ],
      };
    }

    test('a passing report says so and localizes its titles', () {
      final report = PrismDiagnosticsCheckReport.fromJson(payload(ok: true));

      expect(report.ok, isTrue);
      expect(report.passed, 3);
      expect(report.total, 3);
      expect(report.items, hasLength(3));
      expect(report.items[1].localizedTitle, 'Папка данных');
      expect(report.items[2].stateLabel, 'В порядке');
      expect(report.formattedTime, '20.11.2026 12:00:00');
    });

    test('a failing report keeps the refusal visible', () {
      final report = PrismDiagnosticsCheckReport.fromJson(payload(ok: false));

      expect(report.ok, isFalse);
      expect(report.passed, 2);
      expect(report.items[2].ok, isFalse);
      expect(report.items[2].stateLabel, 'Ошибка');
    });

    test('the copied report carries every point and no secret', () {
      final text = PrismDiagnosticsCheckReport.fromJson(payload(ok: true))
          .toText();

      expect(text, contains('Проверка Prism: 20.11.2026 12:00:00'));
      expect(text, contains('Prism Core: В порядке — Core отвечает'));
      expect(text, contains('Папка данных: В порядке — /Users/prism/'));
      expect(text, contains('Ключ активного провайдера: В порядке'));
      expect(text, contains('Пройдено проверок: 3 / 3'));
      expect(text, isNot(contains('sk-')));
      expect(text, isNot(contains('api_key')));
      expect(text, isNot(contains('••••')));
    });

    test('a malformed report does not crash the window', () {
      final report = PrismDiagnosticsCheckReport.fromJson(<String, dynamic>{
        'checked_at': double.nan,
        'ok': false,
        'passed': -4,
        'total': double.infinity,
        'items': 'not a list',
      });

      expect(report.formattedTime, '—');
      expect(report.passed, 0);
      expect(report.total, 0);
      expect(report.items, isEmpty);
      expect(report.toText(), contains('Пройдено проверок: 0 / 0'));
    });
  });
}
