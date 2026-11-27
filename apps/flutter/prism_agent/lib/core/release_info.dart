import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'app_info.dart';

/// One published GitHub release, reduced to what the About section shows.
///
/// `tag` and `name` are separate because this repository tags builds as
/// `build-285` while the release title carries the human version
/// (`0.1.10.47 (build 285)`). Either may be the only place a number lives, so
/// [build] and [version] are parsed from both, name first.
class PrismReleaseInfo {
  const PrismReleaseInfo({
    required this.name,
    required this.tag,
    required this.body,
    this.version,
    this.build,
    this.publishedAt,
  });

  final String name;
  final String tag;
  final String body;
  final String? version;
  final int? build;
  final DateTime? publishedAt;

  /// Title for the notes card. A release without a name still has a tag worth
  /// showing instead of an empty heading.
  String get displayName => name.isNotEmpty ? name : tag;

  /// Builds a release from the GitHub `releases/latest` payload.
  ///
  /// Returns `null` when the object carries neither a tag nor a name: that is
  /// not a release this client can describe, and pretending otherwise would
  /// paint an empty "what's new" window.
  static PrismReleaseInfo? tryParse(Object? payload) {
    if (payload is! Map<String, dynamic>) {
      return null;
    }
    final tag = _string(payload['tag_name']);
    final name = _string(payload['name']);
    if (tag.isEmpty && name.isEmpty) {
      return null;
    }
    final body = _string(payload['body']);
    final version = _versionFrom(name) ?? _versionFrom(tag);
    // The tag is machine-written (`build-286`) while the title is typed by a
    // person; if they ever disagree, the tag is the build that was published.
    final build = _buildFrom(tag) ?? _buildFrom(name);
    return PrismReleaseInfo(
      name: name,
      tag: tag,
      body: body,
      version: version,
      build: build,
      publishedAt: DateTime.tryParse(_string(payload['published_at'])),
    );
  }

  static String _string(Object? value) => value is String ? value.trim() : '';

  /// `v0.1.10.48`, `0.1.10.48+build.286` and `0.1.10.47 (build 285)` all carry
  /// a four-segment display version. Three segments are accepted too, because
  /// older tags used them.
  static String? _versionFrom(String text) {
    final match = RegExp(r'(?:^|[^\w.])v?(\d+\.\d+\.\d+(?:\.\d+)?)\b')
        .firstMatch(text);
    return match?.group(1);
  }

  /// The repository tags a release `build-286`; titles say `(build 286)` and
  /// some tools append `+build.286`. All of them name the build explicitly.
  /// A bare version never guesses a build: pubspec build numbers are separate.
  static int? _buildFrom(String text) {
    final match = RegExp(
      r'build[\s._-]*(\d+)',
      caseSensitive: false,
    ).firstMatch(text);
    if (match != null) {
      return int.tryParse(match.group(1)!);
    }
    return null;
  }
}

/// How the installed build relates to the latest published release.
enum PrismReleaseComparison {
  /// The installed build is the one GitHub calls latest.
  upToDate,

  /// A newer build exists.
  updateAvailable,

  /// The installed build is ahead of the latest release (a local or unpublished
  /// build). Saying "installed is the latest" would be false.
  installedNewer,

  /// Neither side carries a build or a usable version.
  incomparable,
}

class PrismReleaseCheck {
  const PrismReleaseCheck({
    required this.comparison,
    required this.release,
    required this.installedBuild,
  });

  final PrismReleaseComparison comparison;
  final PrismReleaseInfo release;
  final int installedBuild;
}

/// Compares by build number first, as the brief requires: build numbers are
/// monotonic across the 0.1.10.x line, while four-segment versions can repeat
/// a prefix. A release with only a version falls back to segment comparison.
PrismReleaseCheck comparePrismRelease(
  PrismReleaseInfo release, {
  required String installedVersion,
  required int installedBuild,
}) {
  final releaseBuild = release.build;
  if (releaseBuild != null) {
    if (releaseBuild > installedBuild) {
      return PrismReleaseCheck(
        comparison: PrismReleaseComparison.updateAvailable,
        release: release,
        installedBuild: installedBuild,
      );
    }
    if (releaseBuild < installedBuild) {
      return PrismReleaseCheck(
        comparison: PrismReleaseComparison.installedNewer,
        release: release,
        installedBuild: installedBuild,
      );
    }
    return PrismReleaseCheck(
      comparison: PrismReleaseComparison.upToDate,
      release: release,
      installedBuild: installedBuild,
    );
  }
  final releaseVersion = release.version;
  final order = releaseVersion == null
      ? null
      : _compareVersions(releaseVersion, installedVersion);
  final comparison = switch (order) {
    null => PrismReleaseComparison.incomparable,
    > 0 => PrismReleaseComparison.updateAvailable,
    < 0 => PrismReleaseComparison.installedNewer,
    _ => PrismReleaseComparison.upToDate,
  };
  return PrismReleaseCheck(
    comparison: comparison,
    release: release,
    installedBuild: installedBuild,
  );
}

/// Numeric segment comparison; missing segments count as zero so
/// `0.1.10` equals `0.1.10.0`. Returns `null` when either side is not a
/// dotted numeric version.
int? _compareVersions(String left, String right) {
  final a = _segments(left);
  final b = _segments(right);
  if (a == null || b == null) {
    return null;
  }
  for (var index = 0; index < 4; index++) {
    final delta = a[index] - b[index];
    if (delta != 0) {
      return delta;
    }
  }
  return 0;
}

List<int>? _segments(String value) {
  final match = RegExp(r'^v?(\d+)\.(\d+)\.(\d+)(?:\.(\d+))?$')
      .firstMatch(value.trim());
  if (match == null) {
    return null;
  }
  return <int>[
    int.parse(match.group(1)!),
    int.parse(match.group(2)!),
    int.parse(match.group(3)!),
    int.parse(match.group(4) ?? '0'),
  ];
}

/// Why a release lookup failed. The UI maps these to fixed honest sentences;
/// raw HTTP and socket text never reaches the window.
enum PrismReleaseFailureKind {
  network,
  timeout,

  /// GitHub answered 403/429: this machine hit the unauthenticated request
  /// limit. It is not a broken connection, and saying "no network" would send
  /// the person to check Wi-Fi instead of waiting for the window to reset.
  rateLimited,

  unexpected,
}

class PrismReleaseException implements Exception {
  const PrismReleaseException(this.kind, {this.detail});

  final PrismReleaseFailureKind kind;

  /// Diagnostic only: status code or parser message. Never shown verbatim.
  final String? detail;

  @override
  String toString() => 'PrismReleaseException(${kind.name}: $detail)';
}

/// The seam widget tests replace; production uses [PrismGitHubReleaseClient].
abstract interface class PrismReleaseSource {
  Future<PrismReleaseInfo> fetchLatest();
}

/// Reads the public `releases/latest` endpoint with `dart:io`.
///
/// No token is sent: this is a read-only public repository, and a token would
/// be one more credential in the process. GitHub still requires a User-Agent.
/// [timeout] is a hard deadline for the whole exchange (connect, headers,
/// body), so a stalled server cannot leave the button spinning.
class PrismGitHubReleaseClient implements PrismReleaseSource {
  PrismGitHubReleaseClient({
    Uri? endpoint,
    this.timeout = const Duration(seconds: 5),
    HttpClient Function()? httpClientFactory,
  }) : endpoint =
           endpoint ??
           Uri.parse(
             'https://api.github.com/repos/YumDaniil/prism-agent/releases/latest',
           ),
       _httpClientFactory = httpClientFactory ?? HttpClient.new;

  final Uri endpoint;
  final Duration timeout;
  final HttpClient Function() _httpClientFactory;

  /// One exchange at a time. The version button and the notes card share the
  /// same source, and a person can open the notes while a check is still in
  /// flight; a second socket would spend another rate-limit slot for the same
  /// answer.
  Future<PrismReleaseInfo>? _inFlight;

  @override
  Future<PrismReleaseInfo> fetchLatest() {
    final pending = _inFlight;
    if (pending != null) {
      return pending;
    }
    late final Future<PrismReleaseInfo> request;
    request = _fetch().whenComplete(() {
      if (identical(_inFlight, request)) {
        _inFlight = null;
      }
    });
    _inFlight = request;
    return request;
  }

  Future<PrismReleaseInfo> _fetch() async {
    final client = _httpClientFactory()
      ..connectionTimeout = timeout
      ..userAgent = 'Prism-Agent/${PrismAppInfo.version}';
    try {
      return await _read(client).timeout(timeout);
    } on TimeoutException {
      throw const PrismReleaseException(PrismReleaseFailureKind.timeout);
    } on PrismReleaseException {
      rethrow;
    } on SocketException catch (error) {
      throw PrismReleaseException(
        PrismReleaseFailureKind.network,
        detail: error.message,
      );
    } on HttpException catch (error) {
      throw PrismReleaseException(
        PrismReleaseFailureKind.network,
        detail: error.message,
      );
    } on HandshakeException catch (error) {
      throw PrismReleaseException(
        PrismReleaseFailureKind.network,
        detail: error.message,
      );
    } on FormatException catch (error) {
      throw PrismReleaseException(
        PrismReleaseFailureKind.unexpected,
        detail: error.message,
      );
    } finally {
      // Also runs after a timeout: closing the client aborts the socket that
      // is still waiting, so no request outlives the five-second deadline.
      client.close(force: true);
    }
  }

  Future<PrismReleaseInfo> _read(HttpClient client) async {
    final request = await client.getUrl(endpoint);
    request.headers.set(
      HttpHeaders.acceptHeader,
      'application/vnd.github+json',
    );
    final response = await request.close();
    final status = response.statusCode;
    if (status != HttpStatus.ok) {
      // Drain the error page before closing so the connection is reusable and
      // no bytes are left on the socket; GitHub's limit page can be large.
      await response.drain<void>();
      if (status == HttpStatus.forbidden ||
          status == HttpStatus.tooManyRequests) {
        throw PrismReleaseException(
          PrismReleaseFailureKind.rateLimited,
          detail: 'HTTP $status',
        );
      }
      throw PrismReleaseException(
        PrismReleaseFailureKind.unexpected,
        detail: 'HTTP $status',
      );
    }
    final text = await response.transform(utf8.decoder).join();
    if (text.trim().isEmpty) {
      throw const PrismReleaseException(
        PrismReleaseFailureKind.unexpected,
        detail: 'empty response',
      );
    }
    final decoded = jsonDecode(text);
    final release = PrismReleaseInfo.tryParse(decoded);
    if (release == null) {
      throw const PrismReleaseException(
        PrismReleaseFailureKind.unexpected,
        detail: 'no release in payload',
      );
    }
    return release;
  }
}
