import 'package:material_ui/material_ui.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/services.dart';

import '../../core/chat_controller.dart';
import '../../i18n/prism_i18n.dart';
import '../markdown/markdown_body.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_stack.dart';
import '../swiftui/prism_text.dart';
import 'attachment_chips.dart';
import 'prism_controls.dart';
import 'process_section.dart';

enum _MessageMenuAction { copy, retry, selectAll }

/// One transcript row in the reference style: a small text label instead of an
/// avatar, a quiet block and a metadata footer that never moves.
///
/// Mirrors `PrismTranscriptMessageRow` in `Views.swift:1737–1895`: 6 pt between
/// label, process cards, body and footer; 12 pt inside the user's block and
/// none around an answer; both span the transcript column (expanded layout);
/// 8 pt radius.
class MessageBubble extends StatefulWidget {
  const MessageBubble({
    super.key,
    required this.message,
    this.onEdit,
    this.onRetry,
    this.onRetryAnswer,
    this.canRetry = false,
    this.showTimestamp = true,
    this.showToolMessages = true,
    this.compact = false,
    this.fontSize = 13,
  });

  final ChatMessage message;

  /// Puts the original text back into the composer (user turns only).
  final ValueChanged<String>? onEdit;

  /// Re-runs the turn behind a failed answer.
  final VoidCallback? onRetry;

  /// Regenerates the newest answer, used by the context menu.
  final VoidCallback? onRetryAnswer;

  /// True only for the newest, finished assistant answer.
  final bool canRetry;

  /// `prism.settings.show_message_timestamps`. Hiding the time keeps the
  /// footer actions where they are.
  final bool showTimestamp;

  /// `prism.settings.show_tool_messages`: false removes tool and command cards
  /// from the process block without touching the answer.
  final bool showToolMessages;

  /// `prism.settings.compact_messages`; only spacing changes.
  final bool compact;

  /// `prism.settings.message_font_size`, 12–18 pt (`Views.swift:4663–4672`).
  final double fontSize;

  @override
  State<MessageBubble> createState() => _MessageBubbleState();
}

class _MessageBubbleState extends State<MessageBubble> {
  bool _copied = false;

  /// Selection anchor for the whole-answer `SelectionArea`.
  final GlobalKey _markdownSelectionKey = GlobalKey(
    debugLabel: 'message-markdown-selection',
  );

  /// Selection anchor for a plain `SelectableText` turn.
  final FocusNode _bodyFocus = FocusNode(debugLabel: 'message-body');

  bool get _isUser => widget.message.role == ChatRole.user;

  bool get _hasText => widget.message.text.trim().isNotEmpty;

  @override
  void dispose() {
    _bodyFocus.dispose();
    super.dispose();
  }

  Future<void> _copy() async {
    await Clipboard.setData(ClipboardData(text: widget.message.text));
    if (!mounted) {
      return;
    }
    setState(() => _copied = true);
    await Future<void>.delayed(const Duration(milliseconds: 1400));
    if (mounted) {
      setState(() => _copied = false);
    }
  }

  /// `SelectAllTextIntent` is the same intent Flutter's ⌘A dispatches: the
  /// editable text handles it, and `SelectionArea` exposes it for Markdown.
  void _selectAllText() {
    if (_isUser || widget.message.isError) {
      _bodyFocus.requestFocus();
    }
    final context = _isUser || widget.message.isError
        ? _bodyFocus.context
        : _markdownSelectionKey.currentContext;
    if (context == null) {
      return;
    }
    Actions.maybeInvoke(
      context,
      const SelectAllTextIntent(SelectionChangedCause.keyboard),
    );
  }

  List<PopupMenuEntry<_MessageMenuAction>> _contextMenuItems() {
    return <PopupMenuEntry<_MessageMenuAction>>[
      if (_hasText)
        _contextItem(
          _MessageMenuAction.copy,
          const Key('message_menu_copy'),
          Icons.copy_rounded,
          tr('common.copy'),
        ),
      if (widget.canRetry && widget.onRetryAnswer != null)
        _contextItem(
          _MessageMenuAction.retry,
          const Key('message_menu_retry'),
          Icons.refresh_rounded,
          tr('common.retry'),
        ),
      if (_hasText)
        _contextItem(
          _MessageMenuAction.selectAll,
          const Key('message_menu_select_all'),
          Icons.select_all_rounded,
          tr('common.select_all'),
        ),
    ];
  }

  Future<void> _showMessageMenu(Offset globalPosition) async {
    final overlay =
        Overlay.of(context).context.findRenderObject() as RenderBox?;
    if (overlay == null) {
      return;
    }
    final items = _contextMenuItems();
    if (items.isEmpty) {
      return;
    }
    final local = overlay.globalToLocal(globalPosition);
    final selected = await showMenu<_MessageMenuAction>(
      context: context,
      position: RelativeRect.fromLTRB(
        local.dx,
        local.dy,
        overlay.size.width - local.dx,
        overlay.size.height - local.dy,
      ),
      color: PrismColors.surfaceRaised,
      elevation: 8,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(8),
        side: BorderSide(color: PrismColors.line),
      ),
      items: items,
    );
    if (!mounted || selected == null) {
      return;
    }
    switch (selected) {
      case _MessageMenuAction.copy:
        await _copy();
      case _MessageMenuAction.retry:
        widget.onRetryAnswer?.call();
      case _MessageMenuAction.selectAll:
        _selectAllText();
    }
  }

  @override
  Widget build(BuildContext context) {
    final message = widget.message;
    final accent = Theme.of(context).colorScheme.primary;
    // Tool and command events are hidden on request, but reasoning fragments
    // and the answer itself stay exactly where they were.
    final timeline = widget.showToolMessages
        ? message.processTimeline
        : message.processTimeline.withoutActivities();
    // A reasoning-only turn is the same block with one fragment; any command
    // or skill turns its body into the numbered chronology.
    final showsProcess = timeline.isNotEmpty;
    // A reasoning-only turn already shows the live block; an ellipsis under it
    // would be a second, invented placeholder. Only a truly empty streaming
    // answer gets the dots.
    final showEllipsis =
        message.text.isEmpty && message.streaming && timeline.isEmpty;
    // Before the first token the reference does not draw an empty bubble: it
    // shows `PrismThinkingIndicator` as a status row under the transcript
    // (Views.swift:1643, 2017–2033). Reusing that row here keeps the message
    // list honest — there is no answer text yet.
    if (showEllipsis) {
      return Align(
        alignment: Alignment.topLeft,
        child: _PreparingAnswer(
          key: const Key('prism_thinking_indicator'),
          accent: accent,
        ),
      );
    }
    final blockPadding = widget.compact
        ? PrismMetrics.messageCompactBlockPadding
        : PrismMetrics.messageBlockPadding;
    final blockSpacing = widget.compact
        ? PrismMetrics.messageCompactBlockSpacing
        : PrismMetrics.messageBlockSpacing;
    final label = _isUser
        ? tr('message.you')
        : message.cancelled
        ? tr('message.stopped')
        : message.streaming
        ? tr('message.streaming')
        : 'Prism';
    final semanticLabel = message.isError
        ? tr('message.semantics_error')
        : _isUser
        ? tr('message.semantics_user')
        : message.cancelled
        ? tr('message.semantics_stopped')
        : message.streaming
        ? tr('message.semantics_streaming')
        : tr('message.semantics_assistant');

    final block = Semantics(
      container: true,
      label: semanticLabel,
      child: Container(
        key: _isUser ? const Key('user_message_block') : null,
        // `Views.swift:1786` — expanded layout: the block spans the whole
        // transcript column instead of a 680/780 pt cap.
        width: double.infinity,
        // `Views.swift:1785` — an answer drops its 12 pt inset and its frame
        // in this layout; the user's turn keeps both.
        padding: _isUser ? EdgeInsets.all(blockPadding) : EdgeInsets.zero,
        decoration: _isUser
            ? BoxDecoration(
                // `Views.swift:1787–1802` — subtleFill plus the 1 pt line
                // border that the expanded layout adds to the user's block.
                color: PrismColors.subtleFill,
                borderRadius: BorderRadius.circular(
                  PrismMetrics.messageBlockRadius,
                ),
                border: Border.all(color: PrismColors.line),
              )
            : null,
        child: PrismVStack(
          alignment: PrismHorizontalAlignment.leading,
          spacing: blockSpacing,
          mainAxisSize: MainAxisSize.min,
          children: [
            PrismHStack(
              spacing: PrismMetrics.messageLabelSpacing,
              children: [
                PrismText(
                  label,
                  size: PrismMetrics.messageLabelSize,
                  weight: FontWeight.w600,
                  color: PrismColors.muted,
                  height: 1.1,
                ),
                const PrismSpacer(),
              ],
            ),
            if (showsProcess)
              ProcessSection(
                timeline: timeline,
                streaming: message.streaming,
                fontSize: widget.fontSize,
              ),
            if (widget.showToolMessages &&
                !timeline.hasActivities &&
                message.toolNotes.isNotEmpty)
              _ProcessCard(
                title: tr(
                  'message.tools',
                  args: {'count': message.toolNotes.length},
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    for (final note in message.toolNotes)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 3),
                        child: SelectableText(
                          note,
                          style: prismMonoStyle(
                            fontSize: 10.5,
                            color: PrismColors.muted,
                          ),
                        ),
                      ),
                  ],
                ),
              ),
            _buildBody(showEllipsis),
            if (_isUser && message.attachments.isNotEmpty)
              PrismMessageAttachments(attachments: message.attachments),
            if (message.isError && widget.onRetry != null)
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton(
                  key: const Key('retry_message'),
                  onPressed: widget.onRetry,
                  style: TextButton.styleFrom(
                    foregroundColor: PrismColors.danger,
                    padding: const EdgeInsets.symmetric(
                      horizontal: 8,
                      vertical: 3,
                    ),
                    minimumSize: const Size(0, 24),
                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                  ),
                  child: Text(
                    tr('common.retry'),
                    style: prismTextStyle(
                      size: 10,
                      weight: FontWeight.w500,
                      color: PrismColors.danger,
                    ),
                  ),
                ),
              ),
            _Footer(
              time: _formatTime(message.createdAt),
              showTime: widget.showTimestamp,
              copied: _copied,
              isUser: _isUser,
              onCopy: _copy,
              onEdit: _isUser && widget.onEdit != null
                  ? () => widget.onEdit!(message.text)
                  : null,
              onMore: () => _showActions(context),
            ),
          ],
        ),
      ),
    );

    return Listener(
      onPointerDown: (event) {
        if ((event.buttons & kSecondaryButton) != 0) {
          _showMessageMenu(event.position);
        }
      },
      child: block,
    );
  }

  Widget _buildBody(bool showEllipsis) {
    final message = widget.message;
    final textStyle = prismTextStyle(
      size: widget.fontSize,
      height: 1.45,
      color: message.isError ? PrismColors.danger : PrismColors.text,
    );
    if (message.isError) {
      return SelectableText(
        message.text,
        key: const Key('assistant_error_text'),
        focusNode: _bodyFocus,
        contextMenuBuilder: _emptyTextMenu,
        style: textStyle,
      );
    }
    if (_isUser) {
      return SelectableText(
        message.text,
        key: const Key('user_message_text'),
        focusNode: _bodyFocus,
        contextMenuBuilder: _emptyTextMenu,
        style: textStyle,
      );
    }
    // Assistant turns are Markdown in the reference
    // (`PrismTranscriptPresentation.contentKind`, Service.swift:187-194).
    // The plain-text fallbacks above stay SelectableText on purpose: a user
    // turn is never parsed as Markdown.
    return MarkdownBody(
      key: const Key('assistant_message_text'),
      source: showEllipsis ? '…' : message.text,
      fontSize: widget.fontSize,
      selectionKey: _markdownSelectionKey,
      contextMenuBuilder: _emptyRegionMenu,
    );
  }

  /// The message owns the right-click menu, so the text widgets must not pop a
  /// second, unrelated selection toolbar on top of it.
  static Widget _emptyTextMenu(BuildContext context, EditableTextState state) {
    return const SizedBox.shrink();
  }

  static Widget _emptyRegionMenu(
    BuildContext context,
    SelectableRegionState state,
  ) {
    return const SizedBox.shrink();
  }

  Future<void> _showActions(BuildContext context) async {
    final box = context.findRenderObject() as RenderBox?;
    final overlay =
        Overlay.of(context).context.findRenderObject() as RenderBox?;
    if (box == null || overlay == null) {
      return;
    }
    final origin = box.localToGlobal(Offset.zero, ancestor: overlay);
    final position = RelativeRect.fromLTRB(
      origin.dx,
      origin.dy,
      overlay.size.width - origin.dx,
      overlay.size.height - origin.dy,
    );
    final selected = await showMenu<String>(
      context: context,
      position: position,
      color: PrismColors.surfaceRaised,
      elevation: 8,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(8),
        side: BorderSide(color: PrismColors.line),
      ),
      items: [
        _menuItem('copy', tr('message.copy_short')),
        if (widget.canRetry && widget.onRetryAnswer != null)
          _menuItem('retry', tr('common.retry')),
        if (_isUser && widget.onEdit != null)
          _menuItem('edit', tr('message.edit_resend')),
      ],
    );
    if (!mounted || selected == null) {
      return;
    }
    if (selected == 'copy') {
      await _copy();
    } else if (selected == 'retry') {
      widget.onRetryAnswer?.call();
    } else if (selected == 'edit') {
      widget.onEdit!(widget.message.text);
    }
  }

  PopupMenuItem<String> _menuItem(String value, String label) {
    return PopupMenuItem<String>(
      value: value,
      height: 30,
      child: Text(
        label,
        style: prismTextStyle(size: 11, color: PrismColors.text),
      ),
    );
  }

  PopupMenuItem<_MessageMenuAction> _contextItem(
    _MessageMenuAction value,
    Key key,
    IconData icon,
    String label,
  ) {
    return PopupMenuItem<_MessageMenuAction>(
      key: key,
      value: value,
      height: 30,
      child: Row(
        mainAxisSize: MainAxisSize.min,
        spacing: 8,
        children: <Widget>[
          Icon(icon, size: 13, color: PrismColors.muted),
          Text(label, style: prismTextStyle(size: 11, color: PrismColors.text)),
        ],
      ),
    );
  }

  static String _formatTime(DateTime value) {
    final local = value.toLocal();
    return '${local.hour.toString().padLeft(2, '0')}:'
        '${local.minute.toString().padLeft(2, '0')}';
  }
}

/// Views.swift:1817–1894: 22 pt row, 1 pt above it, 10 pt between items.
class _Footer extends StatelessWidget {
  const _Footer({
    required this.time,
    required this.showTime,
    required this.copied,
    required this.isUser,
    required this.onCopy,
    required this.onEdit,
    required this.onMore,
  });

  final String time;
  final bool showTime;
  final bool copied;
  final bool isUser;
  final VoidCallback onCopy;
  final VoidCallback? onEdit;
  final VoidCallback onMore;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return Padding(
      padding: const EdgeInsets.only(top: PrismMetrics.messageFooterTopPadding),
      child: SizedBox(
        height: PrismMetrics.messageFooterHeight,
        child: Row(
          spacing: PrismMetrics.messageFooterSpacing,
          children: [
            if (showTime)
              PrismText(
                time,
                key: const Key('message_time'),
                size: PrismMetrics.messageTimeSize,
                monospaced: true,
                color: PrismColors.dim,
              ),
            const PrismSpacer(),
            _FooterAction(
              icon: copied ? Icons.check_rounded : Icons.copy_rounded,
              label: copied ? tr('common.copied') : tr('message.copy_short'),
              color: copied ? accent : PrismColors.muted,
              onPressed: onCopy,
            ),
            if (isUser)
              _FooterAction(
                icon: Icons.edit_outlined,
                label: tr('common.edit'),
                onPressed: onEdit,
              ),
            _FooterAction(
              icon: Icons.more_horiz_rounded,
              tooltip: tr('message.actions'),
              onPressed: onMore,
            ),
          ],
        ),
      ),
    );
  }
}

class _FooterAction extends StatelessWidget {
  const _FooterAction({
    required this.icon,
    required this.onPressed,
    this.label,
    this.tooltip,
    this.color,
  });

  final IconData icon;
  final String? label;
  final String? tooltip;
  final VoidCallback? onPressed;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    final content = Row(
      mainAxisSize: MainAxisSize.min,
      spacing: 3,
      children: [
        Icon(
          icon,
          size: PrismMetrics.messageActionSize,
          color: color ?? PrismColors.muted,
        ),
        if (label != null)
          PrismText(
            label!,
            size: PrismMetrics.messageActionSize,
            weight: FontWeight.w500,
            color: color ?? PrismColors.muted,
          ),
      ],
    );
    final semanticLabel = label ?? tooltip ?? '';
    return Tooltip(
      message: tooltip ?? label ?? '',
      child: Semantics(
        button: true,
        label: semanticLabel,
        child: PrismPressable(
          onPressed: onPressed,
          builder: (context, hovered, focused) => Container(
            foregroundDecoration: focused
                ? BoxDecoration(
                    borderRadius: BorderRadius.circular(3),
                    border: Border.all(
                      color: Theme.of(context).colorScheme.primary
                          .withValues(alpha: 0.9),
                      width: 1.2,
                    ),
                  )
                : null,
            child: content,
          ),
        ),
      ),
    );
  }
}

/// Collapsed process card (reasoning or tools). The reference uses the same
/// boundaries as the terminal card: 7 pt corner, 10 pt padding, 3.5% accent
/// fill, 13% accent border (`PrismReasoningSection.swift:601–606`).
class _ProcessCard extends StatefulWidget {
  const _ProcessCard({required this.title, required this.child});

  final String title;
  final Widget child;

  @override
  State<_ProcessCard> createState() => _ProcessCardState();
}

class _ProcessCardState extends State<_ProcessCard> {
  bool _expanded = false;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return Container(
      key: const Key('process_card'),
      decoration: BoxDecoration(
        color: accent.withValues(alpha: PrismMetrics.processCardFillOpacity),
        borderRadius: BorderRadius.circular(PrismMetrics.processCardRadius),
        border: Border.all(
          color: accent.withValues(
            alpha: PrismMetrics.processCardBorderOpacity,
          ),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          PrismPressable(
            key: const Key('process_card_toggle'),
            onPressed: () => setState(() => _expanded = !_expanded),
            builder: (context, hovered, focused) => Semantics(
              button: true,
              expanded: _expanded,
              label: widget.title,
              child: Container(
                foregroundDecoration: focused
                    ? BoxDecoration(
                        borderRadius: BorderRadius.circular(4),
                        border: Border.all(
                          color: accent.withValues(alpha: 0.9),
                          width: 1.2,
                        ),
                      )
                    : null,
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(
                    PrismMetrics.processCardPadding,
                    8,
                    PrismMetrics.processCardPadding,
                    8,
                  ),
                  child: Row(
                    children: [
                      AnimatedRotation(
                        turns: _expanded ? 0.25 : 0,
                        duration: const Duration(milliseconds: 120),
                        child: Icon(
                          Icons.chevron_right_rounded,
                          size: 13,
                          color: PrismColors.muted,
                        ),
                      ),
                      const SizedBox(width: 5),
                      PrismText(
                        widget.title,
                        size: 10.5,
                        weight: FontWeight.w500,
                        color: PrismColors.muted,
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
          if (_expanded)
            Padding(
              padding: const EdgeInsets.fromLTRB(
                PrismMetrics.processCardPadding,
                0,
                PrismMetrics.processCardPadding,
                PrismMetrics.processCardPadding,
              ),
              child: widget.child,
            ),
        ],
      ),
    );
  }
}

/// `PrismThinkingIndicator` — the row the reference shows between the user
/// turn and the first streamed token (`Views.swift:2017–2033`).
///
/// It is deliberately outside the answer bubble: there is no answer yet, and
/// the accent-tinted strip is the reference's own way of saying so.
class _PreparingAnswer extends StatelessWidget {
  const _PreparingAnswer({super.key, required this.accent});

  final Color accent;

  @override
  Widget build(BuildContext context) {
    return TweenAnimationBuilder<double>(
      tween: Tween<double>(begin: 0, end: 1),
      duration: PrismMetrics.stateTransition,
      curve: Curves.easeOut,
      builder: (context, value, child) => Opacity(opacity: value, child: child),
      child: _content(accent),
    );
  }

  Widget _content(Color accent) {
    return Container(
      padding: const EdgeInsets.symmetric(
        horizontal: PrismMetrics.thinkingIndicatorHorizontalPadding,
        vertical: PrismMetrics.thinkingIndicatorVerticalPadding,
      ),
      decoration: BoxDecoration(
        color: accent.withValues(
          alpha: PrismMetrics.thinkingIndicatorFillOpacity,
        ),
        borderRadius: BorderRadius.circular(
          PrismMetrics.thinkingIndicatorRadius,
        ),
        border: Border.all(
          color: accent.withValues(
            alpha: PrismMetrics.thinkingIndicatorBorderOpacity,
          ),
        ),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        spacing: PrismMetrics.thinkingIndicatorSpacing,
        children: <Widget>[
          SizedBox(
            width: PrismMetrics.thinkingIndicatorSpinnerSize,
            height: PrismMetrics.thinkingIndicatorSpinnerSize,
            child: CircularProgressIndicator(strokeWidth: 1.3, color: accent),
          ),
          Text(
            tr('message.preparing'),
            style: prismTextStyle(
              size: PrismMetrics.thinkingIndicatorTextSize,
              weight: FontWeight.w500,
              color: PrismColors.muted,
            ),
          ),
        ],
      ),
    );
  }
}
