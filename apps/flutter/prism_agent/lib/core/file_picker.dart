import 'dart:io';

import 'package:flutter/services.dart';

import 'attachments.dart';

/// The native macOS side of the picker. `MainFlutterWindow.swift` answers
/// `pickFiles` with a list of `{path, name, size, mime_type}` maps.
const String attachmentChannelName = 'prism/files';

/// What one picker invocation produced: files to attach, a user-facing error,
/// or neither (the panel was cancelled).
class AttachmentPickResult {
  const AttachmentPickResult({this.attachments = const [], this.error});

  const AttachmentPickResult.cancelled() : attachments = const [], error = null;

  final List<PrismAttachment> attachments;
  final AttachmentIssue? error;

  bool get isCancelled => attachments.isEmpty && error == null;
}

/// Opens `NSOpenPanel` through a MethodChannel — no pub dependency, exactly
/// the reference's picker (`Views.swift:2821–2845`).
class PrismFilePicker {
  PrismFilePicker({MethodChannel? channel})
    : _channel = channel ?? const MethodChannel(attachmentChannelName);

  final MethodChannel _channel;

  Future<AttachmentPickResult> pickFiles() async {
    Object? raw;
    try {
      raw = await _channel.invokeMethod<Object?>('pickFiles');
    } on MissingPluginException {
      return const AttachmentPickResult(
        error: AttachmentIssue.pickerUnavailable,
      );
    } on PlatformException catch (error) {
      // `flutter test` and unsupported hosts answer with channel-error rather
      // than MissingPluginException; both mean the native panel is absent.
      return AttachmentPickResult(
        error: error.code == 'channel-error'
            ? AttachmentIssue.pickerUnavailable
            : AttachmentIssue.pickerFailed,
      );
    }
    if (raw == null) {
      return const AttachmentPickResult.cancelled();
    }
    if (raw is! List) {
      return const AttachmentPickResult(error: AttachmentIssue.pickerFailed);
    }
    if (raw.isEmpty) {
      return const AttachmentPickResult.cancelled();
    }
    final picked = <PrismAttachment>[];
    AttachmentIssue? error;
    for (final row in raw) {
      final inspected = _inspect(row);
      if (inspected.error != null) {
        error ??= inspected.error;
        continue;
      }
      picked.add(inspected.attachment!);
    }
    return AttachmentPickResult(attachments: picked, error: error);
  }

  _Inspection _inspect(Object? row) {
    if (row is! Map) {
      return const _Inspection(error: AttachmentIssue.pickerFailed);
    }
    final path = row['path']?.toString() ?? '';
    if (path.isEmpty) {
      return const _Inspection(error: AttachmentIssue.pickerFailed);
    }
    final reportedName = row['name']?.toString() ?? '';
    final fallbackName = path.replaceAll('\\', '/').split('/').last;
    final filename = reportedName.trim().isEmpty ? fallbackName : reportedName;
    if (filename.isEmpty || filename.contains('/') || filename.contains('\\')) {
      return const _Inspection(error: AttachmentIssue.invalidFilename);
    }

    final file = File(path);
    try {
      final stat = file.statSync();
      if (stat.type != FileSystemEntityType.file) {
        return const _Inspection(error: AttachmentIssue.unreadableFile);
      }
      if (stat.size <= 0) {
        return const _Inspection(error: AttachmentIssue.invalidData);
      }
      // Reading one byte proves the file is actually readable; the bytes
      // themselves stay on disk and travel to the core as a path. The check is
      // synchronous on purpose: a handful of NSOpenPanel paths is tiny, and an
      // async stat would let the UI finish a frame before the chips exist.
      final handle = file.openSync();
      try {
        final first = handle.readSync(1);
        if (first.isEmpty) {
          return const _Inspection(error: AttachmentIssue.invalidData);
        }
      } finally {
        handle.closeSync();
      }
      return _Inspection(
        attachment: PrismAttachment.fromFile(
          path: path,
          filename: filename,
          size: stat.size,
          reportedMimeType: row['mime_type']?.toString(),
        ),
      );
    } on FileSystemException {
      return const _Inspection(error: AttachmentIssue.unreadableFile);
    } on ArgumentError {
      return const _Inspection(error: AttachmentIssue.unreadableFile);
    }
  }
}

class _Inspection {
  const _Inspection({this.attachment, this.error});

  final PrismAttachment? attachment;
  final AttachmentIssue? error;
}

/// What one directory-picker invocation produced: an absolute path, or
/// neither (the panel was cancelled).
class DirectoryPickResult {
  const DirectoryPickResult({this.path, this.error});

  const DirectoryPickResult.cancelled() : path = null, error = null;

  final String? path;
  final String? error;

  bool get isCancelled => path == null && error == null;
}

/// Asks the native runner for one folder, through the same `prism/files`
/// channel the attachment picker uses: `pickDirectory` answers with the
/// absolute path or `null` when the person cancelled.
///
/// When the native side has no `pickDirectory` (an older bundle) the call is
/// reported as a failure instead of guessing a path for the person.
class PrismDirectoryPicker {
  PrismDirectoryPicker({MethodChannel? channel})
    : _channel = channel ?? const MethodChannel(attachmentChannelName);

  final MethodChannel _channel;

  Future<DirectoryPickResult> pickDirectory() async {
    Object? raw;
    try {
      raw = await _channel.invokeMethod<Object?>('pickDirectory');
    } on MissingPluginException {
      return const DirectoryPickResult(
        error: 'native folder picker is unavailable',
      );
    } on PlatformException catch (error) {
      return DirectoryPickResult(error: error.message ?? error.code);
    }
    if (raw == null) {
      return const DirectoryPickResult.cancelled();
    }
    final path = raw is String ? raw.trim() : '';
    if (path.isEmpty) {
      return const DirectoryPickResult.cancelled();
    }
    return DirectoryPickResult(path: path);
  }
}
