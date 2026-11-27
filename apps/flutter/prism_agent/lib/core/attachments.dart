/// File attachments accepted by the Prism composer.
///
/// The limits and formats are the reference's, not invented:
/// `ComposerAttachments.swift:59–64` and `:28–57` in
/// `apps/macos/Sources/PrismMacOS/`. They also match the core's own validation
/// (`prism_core/attachments.py:16–19`), so the client never offers a file the
/// core would reject for a reason the user cannot see.
library;

import 'dart:io';

import '../i18n/prism_i18n.dart';

/// `ComposerAttachmentLimits` from the SwiftUI reference.
abstract final class AttachmentLimits {
  /// `ComposerAttachments.swift:60`
  static const int maxFiles = 8;

  /// `ComposerAttachments.swift:61` — 8 MiB.
  static const int maxImageBytes = 8 * 1024 * 1024;

  /// `ComposerAttachments.swift:62` — 2 MiB.
  static const int maxTextBytes = 2 * 1024 * 1024;

  /// `ComposerAttachments.swift:63` — 16 MiB.
  static const int maxTotalBytes = 16 * 1024 * 1024;
}

/// `ComposerAttachmentFormats.imageMimeType(for:)` — `ComposerAttachments.swift:35–43`.
const Map<String, String> _imageMimeByExtension = <String, String>{
  'png': 'image/png',
  'jpg': 'image/jpeg',
  'jpeg': 'image/jpeg',
  'gif': 'image/gif',
  'webp': 'image/webp',
};

/// `ComposerAttachmentFormats.textExtensions` — `ComposerAttachments.swift:29–33`.
const Set<String> _textExtensions = <String>{
  'txt',
  'md',
  'csv',
  'json',
  'html',
  'htm',
  'xml',
  'yaml',
  'yml',
  'toml',
  'ini',
  'log',
  'py',
  'swift',
  'js',
  'jsx',
  'ts',
  'tsx',
  'c',
  'h',
  'cc',
  'cpp',
  'hpp',
  'rs',
  'go',
  'java',
  'kt',
  'sh',
  'sql',
  'css',
};

/// The extension of [filename], lower-cased, without the dot.
String attachmentExtension(String filename) {
  final dot = filename.lastIndexOf('.');
  if (dot < 0 || dot == filename.length - 1) {
    return '';
  }
  return filename.substring(dot + 1).toLowerCase();
}

/// The canonical MIME the core accepts, or null for an unsupported extension.
String? attachmentMimeType(String filename) {
  final extension = attachmentExtension(filename);
  final image = _imageMimeByExtension[extension];
  if (image != null) {
    return image;
  }
  if (_textExtensions.contains(extension)) {
    return 'text/plain';
  }
  return null;
}

/// One file the user attached, with the metadata the core receives.
class PrismAttachment {
  const PrismAttachment({
    required this.path,
    required this.filename,
    required this.size,
    required this.mimeType,
  });

  /// Builds an attachment from a path and its measured size, deriving the MIME
  /// type from the extension. An unsupported format keeps an empty [mimeType];
  /// [AttachmentDraft.add] rejects it with a visible error.
  factory PrismAttachment.fromFile({
    required String path,
    required String filename,
    required int size,
    String? reportedMimeType,
  }) {
    final canonical = attachmentMimeType(filename);
    final reported = reportedMimeType?.trim().toLowerCase();
    final fallback = reported == null || reported.isEmpty
        ? 'application/octet-stream'
        : reported;
    return PrismAttachment(
      path: path,
      filename: filename,
      size: size,
      mimeType: canonical ?? fallback,
    );
  }

  final String path;
  final String filename;
  final int size;
  final String mimeType;

  bool get isImage => _imageMimeByExtension.containsValue(mimeType);

  String get extension => attachmentExtension(filename);

  /// The `attachments` entry of `prism.execute`.
  Map<String, dynamic> toJson() {
    return <String, dynamic>{
      'path': path,
      'filename': filename,
      'size': size,
      'mime_type': mimeType,
    };
  }

  @override
  bool operator ==(Object other) {
    return other is PrismAttachment && other.path == path;
  }

  @override
  int get hashCode => path.hashCode;
}

/// A reason a file was not attached. The texts are the reference's
/// (`ComposerAttachments.swift:76–119`), so the wording stays consistent with
/// the macOS client.
enum AttachmentIssue {
  tooManyFiles('attach.error.too_many'),
  imageTooLarge('attach.error.image_large'),
  textTooLarge('attach.error.text_large'),
  totalTooLarge('attach.error.total_large'),
  unsupportedFormat('attach.error.unsupported'),
  invalidData('attach.error.empty'),
  invalidFilename('attach.error.filename'),
  unreadableFile('attach.error.unreadable'),
  pickerUnavailable('attach.error.picker_unavailable'),
  pickerFailed('attach.error.picker_failed');

  const AttachmentIssue(this.messageKey);

  final String messageKey;

  /// Ready-to-show message in the active language. Never a raw exception.
  String get text => tr(messageKey);
}

/// The draft list behind the chips: de-duplicates paths, enforces the count,
/// per-file and total limits before a file reaches the composer.
class AttachmentDraft {
  AttachmentDraft({Iterable<PrismAttachment> initial = const []}) {
    for (final attachment in initial) {
      if (!_items.any((item) => item.path == attachment.path)) {
        _items.add(attachment);
      }
    }
  }

  final List<PrismAttachment> _items = <PrismAttachment>[];

  List<PrismAttachment> get items => List<PrismAttachment>.unmodifiable(_items);

  bool get isEmpty => _items.isEmpty;

  int get totalBytes {
    var total = 0;
    for (final item in _items) {
      total += item.size;
    }
    return total;
  }

  /// Adds [attachment] or returns the first limit that rejects it. A duplicate
  /// path is a no-op: the same file is never shown twice.
  AttachmentIssue? add(PrismAttachment attachment) {
    if (!_isValidFilename(attachment.filename)) {
      return AttachmentIssue.invalidFilename;
    }
    if (_items.any((item) => item.path == attachment.path)) {
      return null;
    }
    if (_items.length >= AttachmentLimits.maxFiles) {
      return AttachmentIssue.tooManyFiles;
    }
    final mime = attachmentMimeType(attachment.filename);
    if (mime == null) {
      return AttachmentIssue.unsupportedFormat;
    }
    if (attachment.size <= 0) {
      return AttachmentIssue.invalidData;
    }
    if (mime.startsWith('image/')) {
      if (attachment.size > AttachmentLimits.maxImageBytes) {
        return AttachmentIssue.imageTooLarge;
      }
    } else if (attachment.size > AttachmentLimits.maxTextBytes) {
      return AttachmentIssue.textTooLarge;
    }
    if (totalBytes + attachment.size > AttachmentLimits.maxTotalBytes) {
      return AttachmentIssue.totalTooLarge;
    }
    _items.add(attachment);
    return null;
  }

  bool remove(PrismAttachment attachment) {
    final index = _items.indexWhere((item) => item.path == attachment.path);
    if (index < 0) {
      return false;
    }
    _items.removeAt(index);
    return true;
  }

  void clear() => _items.clear();

  /// `ComposerAttachmentCollection.isValidFilename` —
  /// `ComposerAttachments.swift:244–252`.
  static bool _isValidFilename(String filename) {
    return filename.isNotEmpty &&
        filename != '.' &&
        filename != '..' &&
        filename.runes.length <= 160 &&
        !filename.contains('/') &&
        !filename.contains('\\') &&
        !filename.contains('\x00');
  }
}

/// Human-readable size for a chip: `842 КБ`, `1,4 МБ`, `12 Б`.
String formatAttachmentSize(int bytes) {
  if (bytes < 1024) {
    return tr('attach.bytes', args: {'bytes': bytes});
  }
  final kilobytes = bytes / 1024;
  if (kilobytes < 1024) {
    return tr('attach.kb', args: {'value': _oneDecimal(kilobytes)});
  }
  return tr('attach.mb', args: {'value': _oneDecimal(kilobytes / 1024)});
}

String _oneDecimal(double value) {
  final text = value.toStringAsFixed(1).replaceAll('.', ',');
  return text.endsWith(',0') ? text.substring(0, text.length - 2) : text;
}

/// Reads the bytes of [attachment] only to prove the file is readable; the
/// content itself is sent by path and read by the core.
Future<AttachmentIssue?> verifyAttachmentReadable(
  PrismAttachment attachment,
) async {
  final file = File(attachment.path);
  try {
    final stat = await file.stat();
    if (stat.type != FileSystemEntityType.file) {
      return AttachmentIssue.unreadableFile;
    }
    if (stat.size <= 0) {
      return AttachmentIssue.invalidData;
    }
    final handle = await file.open();
    try {
      final first = await handle.read(1);
      if (first.isEmpty) {
        return AttachmentIssue.invalidData;
      }
    } finally {
      await handle.close();
    }
    return null;
  } on FileSystemException {
    return AttachmentIssue.unreadableFile;
  } catch (_) {
    return AttachmentIssue.unreadableFile;
  }
}
