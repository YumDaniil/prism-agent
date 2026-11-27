import 'package:material_ui/material_ui.dart';

import '../../i18n/prism_i18n.dart';
import '../../core/attachments.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import 'prism_controls.dart';

/// Icon for an attachment's type. The composer chip and the transcript chip
/// use the same mapping, so a `.json` file never changes glyph after sending.
IconData attachmentIcon(String filename) {
  final extension = attachmentExtension(filename);
  if (attachmentMimeType(filename)?.startsWith('image/') ?? false) {
    return Icons.image_outlined;
  }
  if (const <String>{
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
    'html',
    'htm',
  }.contains(extension)) {
    return Icons.code_rounded;
  }
  if (const <String>{
    'csv',
    'json',
    'yaml',
    'yml',
    'toml',
    'xml',
    'ini',
  }.contains(extension)) {
    return Icons.data_object_rounded;
  }
  return Icons.description_outlined;
}

/// Capsule row above the text field.
///
/// Metrics are the reference's (`Views.swift:2781–2819`): 27 pt row, 6 pt
/// between capsules, 8/4 pt inside one, 9 pt name, 11 pt remove glyph. The
/// size label is this client's addition, required by the 0.1.10.11 brief.
class PrismComposerAttachments extends StatelessWidget {
  const PrismComposerAttachments({
    super.key,
    required this.attachments,
    required this.onRemove,
  });

  final List<PrismAttachment> attachments;
  final ValueChanged<PrismAttachment> onRemove;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      key: const Key('composer_attachments'),
      height: PrismMetrics.composerAttachmentRowHeight,
      child: ScrollConfiguration(
        behavior: ScrollConfiguration.of(context).copyWith(scrollbars: false),
        child: SingleChildScrollView(
          scrollDirection: Axis.horizontal,
          padding: const EdgeInsets.symmetric(
            horizontal: PrismMetrics.composerAttachmentRowPadding,
          ),
          child: Row(
            spacing: PrismMetrics.composerAttachmentChipGap,
            children: [
              for (var index = 0; index < attachments.length; index++)
                _ComposerAttachmentChip(
                  key: Key('composer_attachment_$index'),
                  attachment: attachments[index],
                  onRemove: () => onRemove(attachments[index]),
                  removeKey: Key('composer_attachment_remove_$index'),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ComposerAttachmentChip extends StatelessWidget {
  const _ComposerAttachmentChip({
    super.key,
    required this.attachment,
    required this.onRemove,
    required this.removeKey,
  });

  final PrismAttachment attachment;
  final VoidCallback onRemove;
  final Key removeKey;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: PrismMetrics.composerAttachmentChipHorizontalPadding,
        vertical: PrismMetrics.composerAttachmentChipVerticalPadding,
      ),
      decoration: BoxDecoration(
        color: PrismColors.ink(alpha: 0.06),
        borderRadius: BorderRadius.circular(999),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        spacing: PrismMetrics.composerAttachmentChipSpacing,
        children: [
          Icon(
            attachmentIcon(attachment.filename),
            size: PrismMetrics.composerAttachmentIconSize,
            color: PrismColors.muted,
          ),
          ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 190),
            child: Text(
              _middleTruncate(attachment.filename, 34),
              maxLines: 1,
              softWrap: false,
              overflow: TextOverflow.clip,
              style: prismTextStyle(
                size: PrismMetrics.composerAttachmentTextSize,
                color: PrismColors.text,
              ),
            ),
          ),
          Text(
            formatAttachmentSize(attachment.size),
            maxLines: 1,
            style: prismTextStyle(
              size: PrismMetrics.composerAttachmentSizeTextSize,
              color: PrismColors.muted,
            ),
          ),
          Tooltip(
            message: tr('attachments.remove'),
            child: Semantics(
              button: true,
              label: tr(
                'attachments.remove_named',
                args: {'name': attachment.filename},
              ),
              child: PrismPressable(
                key: removeKey,
                onPressed: onRemove,
                builder: (context, hovered, focused) => Container(
                  foregroundDecoration: focused
                      ? BoxDecoration(
                          shape: BoxShape.circle,
                          border: Border.all(
                            color: Theme.of(context).colorScheme.primary
                                .withValues(alpha: 0.9),
                            width: 1.2,
                          ),
                        )
                      : null,
                  child: Icon(
                    Icons.cancel_rounded,
                    size: PrismMetrics.composerAttachmentRemoveSize,
                    color: hovered ? PrismColors.text : PrismColors.muted,
                  ),
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

/// Attachments under a sent user message.
///
/// Mirrors `PrismTranscriptAttachmentsView` (`PrismTranscriptAttachments.swift`):
/// caption text, paperclip-style glyph, capsule with a quiet fill. The size is
/// kept here too, so a sent turn names the same facts as the composer did.
class PrismMessageAttachments extends StatelessWidget {
  const PrismMessageAttachments({super.key, required this.attachments});

  final List<PrismAttachment> attachments;

  @override
  Widget build(BuildContext context) {
    if (attachments.isEmpty) {
      return const SizedBox.shrink();
    }
    return Padding(
      padding: const EdgeInsets.only(top: 2),
      child: Wrap(
        key: const Key('message_attachments'),
        spacing: 6,
        runSpacing: 4,
        children: [
          for (final attachment in attachments)
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
              decoration: BoxDecoration(
                color: PrismColors.muted.withValues(alpha: 0.1),
                borderRadius: BorderRadius.circular(999),
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                spacing: 4,
                children: [
                  Icon(
                    Icons.attach_file_rounded,
                    size: 11,
                    color: PrismColors.muted,
                  ),
                  ConstrainedBox(
                    constraints: const BoxConstraints(maxWidth: 260),
                    child: Text(
                      _middleTruncate(attachment.filename, 44),
                      maxLines: 1,
                      softWrap: false,
                      overflow: TextOverflow.clip,
                      style: prismTextStyle(size: 11, color: PrismColors.muted),
                    ),
                  ),
                  if (attachment.size >= 0)
                    Text(
                      formatAttachmentSize(attachment.size),
                      maxLines: 1,
                      style: prismTextStyle(size: 10, color: PrismColors.dim),
                    ),
                ],
              ),
            ),
        ],
      ),
    );
  }
}

/// SwiftUI's `.truncationMode(.middle)`, which Flutter's TextOverflow lacks.
String _middleTruncate(String value, int limit) {
  final runes = value.runes.toList(growable: false);
  if (runes.length <= limit) {
    return value;
  }
  final keep = limit - 1;
  final head = keep - (keep ~/ 3);
  final tail = keep - head;
  return '${String.fromCharCodes(runes.take(head))}…'
      '${String.fromCharCodes(runes.skip(runes.length - tail))}';
}
