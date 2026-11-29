import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:prism_agent/core/release_info.dart';

PrismReleaseInfo _release({
  String name = '',
  String tag = '',
  String body = '',
}) {
  return PrismReleaseInfo.tryParse(<String, dynamic>{
    'name': name,
    'tag_name': tag,
    'body': body,
    'published_at': '2026-11-20T18:34:13Z',
  })!;
}

void main() {
  group('release parsing', () {
    test('reads the version and build from the release title', () {
      final release = _release(
        name: '0.1.10.48 (build 286)',
        tag: 'build-286',
        body: '## Исправлено\n- Проверка версии',
      );
      expect(release.version, '0.1.10.48');
      expect(release.build, 286);
      expect(release.body, contains('Проверка версии'));
      expect(release.displayName, '0.1.10.48 (build 286)');
    });

    test('reads a build tag when the release has no title', () {
      final release = _release(tag: 'build-286');
      expect(release.build, 286);
      expect(release.version, isNull);
      expect(release.displayName, 'build-286');
    });

    test('reads a version tag with +build suffix', () {
      final release = _release(tag: 'v0.1.10.48+build.286');
      expect(release.version, '0.1.10.48');
      expect(release.build, 286);
    });

    test('a broken tag parses but cannot be compared', () {
      final release = _release(name: 'Nightly', tag: 'release-latest');
      expect(release.version, isNull);
      expect(release.build, isNull);
      final check = comparePrismRelease(
        release,
        installedVersion: '0.1.10.47',
        installedBuild: 285,
      );
      expect(check.comparison, PrismReleaseComparison.incomparable);
    });

    test('a payload without tag and name is not a release', () {
      expect(PrismReleaseInfo.tryParse(<String, dynamic>{'body': 'x'}), isNull);
      expect(PrismReleaseInfo.tryParse(null), isNull);
      expect(PrismReleaseInfo.tryParse('text'), isNull);
    });

    test('a missing body is an honest empty string', () {
      final release = PrismReleaseInfo.tryParse(<String, dynamic>{
        'name': '0.1.10.48 (build 286)',
        'tag_name': 'build-286',
      })!;
      expect(release.body, isEmpty);
    });
  });

  group('build comparison', () {
    test('equal build is the latest', () {
      final check = comparePrismRelease(
        _release(name: '0.1.10.47 (build 285)', tag: 'build-285'),
        installedVersion: '0.1.10.47',
        installedBuild: 285,
      );
      expect(check.comparison, PrismReleaseComparison.upToDate);
      expect(check.installedBuild, 285);
    });

    test('a higher build is available', () {
      final check = comparePrismRelease(
        _release(name: '0.1.10.48 (build 286)', tag: 'build-286'),
        installedVersion: '0.1.10.47',
        installedBuild: 285,
      );
      expect(check.comparison, PrismReleaseComparison.updateAvailable);
      expect(check.release.build, 286);
    });

    test('a lower build means the installed build is newer', () {
      final check = comparePrismRelease(
        _release(name: '0.1.10.46 (build 284)', tag: 'build-284'),
        installedVersion: '0.1.10.47',
        installedBuild: 285,
      );
      expect(check.comparison, PrismReleaseComparison.installedNewer);
    });

    test('a version-only release falls back to segment comparison', () {
      final newer = comparePrismRelease(
        _release(name: '0.1.10.49'),
        installedVersion: '0.1.10.47',
        installedBuild: 285,
      );
      final older = comparePrismRelease(
        _release(name: '0.1.10.46'),
        installedVersion: '0.1.10.47',
        installedBuild: 285,
      );
      final equal = comparePrismRelease(
        _release(name: '0.1.10.47'),
        installedVersion: '0.1.10.47',
        installedBuild: 285,
      );
      expect(newer.comparison, PrismReleaseComparison.updateAvailable);
      expect(older.comparison, PrismReleaseComparison.installedNewer);
      expect(equal.comparison, PrismReleaseComparison.upToDate);
    });
  });

  group('GitHub client', () {
    Future<HttpServer> serve(
      Future<void> Function(HttpRequest request) handler,
    ) async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      addTearDown(() => server.close(force: true));
      server.listen((request) {
        unawaited(handler(request));
      });
      return server;
    }

    test('reads the latest release over HTTP', () async {
      final server = await serve((request) async {
        request.response
          ..statusCode = HttpStatus.ok
          ..headers.contentType = ContentType.json
          ..write(
            jsonEncode(<String, dynamic>{
              'name': '0.1.10.48 (build 286)',
              'tag_name': 'build-286',
              'body': 'Заметки к релизу',
            }),
          );
        await request.response.close();
      });
      final client = PrismGitHubReleaseClient(
        endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
      );
      final release = await client.fetchLatest();
      expect(release.version, '0.1.10.48');
      expect(release.build, 286);
      expect(release.body, 'Заметки к релизу');
    });

    test(
      'a 403 rate limit is reported as a limit, not a broken network',
      () async {
        final server = await serve((request) async {
          request.response
            ..statusCode = HttpStatus.forbidden
            ..headers.set('x-ratelimit-remaining', '0')
            ..write('{"message":"API rate limit exceeded"}');
          await request.response.close();
        });
        final client = PrismGitHubReleaseClient(
          endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
        );
        await expectLater(
          client.fetchLatest(),
          throwsA(
            isA<PrismReleaseException>().having(
              (error) => error.kind,
              'kind',
              PrismReleaseFailureKind.rateLimited,
            ),
          ),
        );
      },
    );

    test('a 429 answer is reported as a rate limit', () async {
      final server = await serve((request) async {
        request.response.statusCode = HttpStatus.tooManyRequests;
        await request.response.close();
      });
      final client = PrismGitHubReleaseClient(
        endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
      );
      await expectLater(
        client.fetchLatest(),
        throwsA(
          isA<PrismReleaseException>().having(
            (error) => error.kind,
            'kind',
            PrismReleaseFailureKind.rateLimited,
          ),
        ),
      );
    });

    test('a server error stays an unexpected response', () async {
      final server = await serve((request) async {
        request.response.statusCode = HttpStatus.internalServerError;
        await request.response.close();
      });
      final client = PrismGitHubReleaseClient(
        endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
      );
      await expectLater(
        client.fetchLatest(),
        throwsA(
          isA<PrismReleaseException>().having(
            (error) => error.kind,
            'kind',
            PrismReleaseFailureKind.unexpected,
          ),
        ),
      );
    });

    test('an empty body is an unexpected response, not a release', () async {
      final server = await serve((request) async {
        request.response.statusCode = HttpStatus.ok;
        await request.response.close();
      });
      final client = PrismGitHubReleaseClient(
        endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
      );
      await expectLater(
        client.fetchLatest(),
        throwsA(
          isA<PrismReleaseException>()
              .having(
                (error) => error.kind,
                'kind',
                PrismReleaseFailureKind.unexpected,
              )
              .having((error) => error.detail, 'detail', contains('empty')),
        ),
      );
    });

    test('a redirect to the moved release endpoint is followed', () async {
      var hits = 0;
      final server = await serve((request) async {
        if (request.uri.path == '/latest') {
          request.response
            ..statusCode = HttpStatus.found
            ..headers.set(HttpHeaders.locationHeader, '/real-latest');
          await request.response.close();
          return;
        }
        hits++;
        request.response
          ..statusCode = HttpStatus.ok
          ..headers.contentType = ContentType.json
          ..write(
            jsonEncode(<String, dynamic>{
              'name': '0.1.10.49 (build 287)',
              'tag_name': 'build-287',
              'body': 'Заметки',
            }),
          );
        await request.response.close();
      });
      final client = PrismGitHubReleaseClient(
        endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
      );
      final release = await client.fetchLatest();
      expect(hits, 1);
      expect(release.version, '0.1.10.49');
      expect(release.build, 287);
    });

    test('a release without a tag is still described by its title', () async {
      final server = await serve((request) async {
        request.response
          ..statusCode = HttpStatus.ok
          ..headers.contentType = ContentType.json
          ..write(
            jsonEncode(<String, dynamic>{
              'name': '0.1.10.49 (build 287)',
              'body': 'Заметки',
            }),
          );
        await request.response.close();
      });
      final client = PrismGitHubReleaseClient(
        endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
      );
      final release = await client.fetchLatest();
      expect(release.tag, isEmpty);
      expect(release.displayName, '0.1.10.49 (build 287)');
      expect(release.build, 287);
    });

    test('a very long notes body is kept whole for the reader', () async {
      final body = List<String>.filled(5000, 'строка заметок').join('\n');
      final server = await serve((request) async {
        request.response
          ..statusCode = HttpStatus.ok
          ..headers.contentType = ContentType.json
          ..write(
            jsonEncode(<String, dynamic>{
              'name': '0.1.10.49 (build 287)',
              'tag_name': 'build-287',
              'body': body,
            }),
          );
        await request.response.close();
      });
      final client = PrismGitHubReleaseClient(
        endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
      );
      final release = await client.fetchLatest();
      expect(release.body.length, body.length);
      expect(release.body, endsWith('строка заметок'));
    });

    test('two concurrent checks share one HTTP request', () async {
      var hits = 0;
      final server = await serve((request) async {
        hits++;
        await Future<void>.delayed(const Duration(milliseconds: 40));
        request.response
          ..statusCode = HttpStatus.ok
          ..headers.contentType = ContentType.json
          ..write(
            jsonEncode(<String, dynamic>{
              'name': '0.1.10.49 (build 287)',
              'tag_name': 'build-287',
            }),
          );
        await request.response.close();
      });
      final client = PrismGitHubReleaseClient(
        endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
      );
      final answers = await Future.wait(<Future<PrismReleaseInfo>>[
        client.fetchLatest(),
        client.fetchLatest(),
      ]);
      expect(hits, 1);
      expect(identical(answers.first, answers.last), isTrue);
    });

    test(
      'the default deadline is five seconds on connect and on the body',
      () async {
        HttpClient? opened;
        final server = await serve((request) async {
          request.response
            ..statusCode = HttpStatus.ok
            ..write(
              jsonEncode(<String, dynamic>{
                'name': '0.1.10.49 (build 287)',
                'tag_name': 'build-287',
              }),
            );
          await request.response.close();
        });
        final client = PrismGitHubReleaseClient(
          endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
          httpClientFactory: () => opened = HttpClient(),
        );
        expect(client.timeout, const Duration(seconds: 5));
        await client.fetchLatest();
        expect(opened!.connectionTimeout, const Duration(seconds: 5));
        expect(opened!.userAgent, contains('Prism-Agent/'));
      },
    );

    test('a timed-out request closes its socket', () async {
      // A raw TCP server is the honest witness here: `HttpServer` keeps a
      // connection counted as active until its own response is closed, even
      // after the peer is gone. Reading the socket reports the client's FIN.
      final server = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
      final closed = Completer<void>();
      final sockets = <Socket>{};
      final subscription = server.listen((socket) {
        sockets.add(socket);
        var responded = false;
        socket.listen(
          (data) {
            if (responded) {
              return;
            }
            responded = true;
            socket.write(
              'HTTP/1.1 200 OK\r\n'
              'Content-Type: application/json\r\n'
              'Content-Length: 100\r\n'
              '\r\n'
              '{"name":"0.1.10.49 (build 287)"',
            );
          },
          onError: (Object _) {},
          onDone: () {
            sockets.remove(socket);
            if (!closed.isCompleted) {
              closed.complete();
            }
          },
        );
      });
      addTearDown(() async {
        await subscription.cancel();
        for (final socket in sockets.toList()) {
          socket.destroy();
        }
        await server.close();
      });

      final client = PrismGitHubReleaseClient(
        endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
        timeout: const Duration(milliseconds: 120),
      );
      await expectLater(
        client.fetchLatest(),
        throwsA(
          isA<PrismReleaseException>().having(
            (error) => error.kind,
            'kind',
            PrismReleaseFailureKind.timeout,
          ),
        ),
      );
      // Force-closing the HttpClient must reach the peer, not leave a socket
      // half-open until the process exits.
      await closed.future.timeout(const Duration(seconds: 2));
      expect(sockets, isEmpty);
    });

    test('invalid JSON is an unexpected response', () async {
      final server = await serve((request) async {
        request.response.write('not json');
        await request.response.close();
      });
      final client = PrismGitHubReleaseClient(
        endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
      );
      await expectLater(
        client.fetchLatest(),
        throwsA(
          isA<PrismReleaseException>().having(
            (error) => error.kind,
            'kind',
            PrismReleaseFailureKind.unexpected,
          ),
        ),
      );
    });

    test('a payload without a release is an unexpected response', () async {
      final server = await serve((request) async {
        request.response.write('{}');
        await request.response.close();
      });
      final client = PrismGitHubReleaseClient(
        endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
      );
      await expectLater(
        client.fetchLatest(),
        throwsA(
          isA<PrismReleaseException>().having(
            (error) => error.kind,
            'kind',
            PrismReleaseFailureKind.unexpected,
          ),
        ),
      );
    });

    test('a closed port is a network error', () async {
      // Loopback closes a refused connect at once, so `network` and `timeout`
      // are the same failure well under the two-second deadline — it is a race,
      // and on Windows the timeout arm was winning. A 30-second deadline makes
      // the distinction real: a refused connection must be reported as
      // `network` long before any deadline could fire.
      final probe = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      final port = probe.port;
      await probe.close(force: true);
      final client = PrismGitHubReleaseClient(
        endpoint: Uri.parse('http://127.0.0.1:$port/latest'),
        timeout: const Duration(seconds: 30),
      );
      await expectLater(
        client.fetchLatest(),
        throwsA(
          isA<PrismReleaseException>().having(
            (error) => error.kind,
            'kind',
            PrismReleaseFailureKind.network,
          ),
        ),
      );
    });

    test('a stalled server hits the five-second-style deadline', () async {
      final server = await serve((request) async {
        await Future<void>.delayed(const Duration(seconds: 2));
        try {
          request.response.write('{}');
          await request.response.close();
        } on Object {
          // The client already closed the socket after the deadline.
        }
      });
      final client = PrismGitHubReleaseClient(
        endpoint: Uri.parse('http://127.0.0.1:${server.port}/latest'),
        timeout: const Duration(milliseconds: 120),
      );
      await expectLater(
        client.fetchLatest(),
        throwsA(
          isA<PrismReleaseException>().having(
            (error) => error.kind,
            'kind',
            PrismReleaseFailureKind.timeout,
          ),
        ),
      );
    });
  });
}
