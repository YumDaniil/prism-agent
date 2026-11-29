import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

import '../../core/attachments.dart';
import '../../core/composer_message_history.dart';
import '../../i18n/prism_i18n.dart';
import '../../core/file_picker.dart';
import '../../core/mode_catalog.dart';
import '../../core/model_catalog.dart';
import '../swiftui/prism_colors.dart';
import '../swiftui/prism_metrics.dart';
import '../swiftui/prism_text.dart';
import 'attachment_chips.dart';
import 'mode_actions_menu.dart';
import 'model_picker.dart';
import 'prism_controls.dart';
import 'reasoning_picker.dart';

/// Composer submit: the text plus the files the turn carries.
typedef PrismComposerSend = void Function(
  String text,
  List<PrismAttachment> attachments,
);

/// Multiline composer: composer surface band with a hairline top border, an
/// 8 pt rounded outline, the "+" on the left, model/effort chips and the round
/// send button on the right.
///
/// Mirrors `Composer` in `Views.swift:2596–2736`. Enter sends;
/// Shift+Enter inserts a newline (the reference's `handleReturn`,
/// `PrismComposerTextView.swift:250–263`). ⌘/Ctrl+Enter stay bound as the
/// previous way to send. An active IME composition swallows Enter: the
/// unfinished reading must be committed, never sent. The model and level chips
/// are real menus fed by `config.get` / `prism.model.select`, never a hardcoded
/// model.
class PrismComposer extends StatefulWidget {
  const PrismComposer({
    super.key,
    required this.isSending,
    required this.onSend,
    this.isCancelling = false,
    this.canCancel = true,
    this.onCancel,
    this.modelName,
    this.modelLabel,
    this.models = const <ModelOption>[],
    this.modelCount,
    this.currentProvider,
    this.currentProviderLabel,
    this.catalogError,
    this.isRefreshingCatalog = false,
    this.onSelectModel,
    this.onRefreshCatalog,
    this.onManageModels,
    this.reasoningLevel,
    this.onSelectReasoningLevel,
    this.modeLabel = '',
    this.modeActions = const <PrismModeAction>[],
    this.selectedActionId,
    this.modeActionsFailure,
    this.isLoadingModeActions = false,
    this.onSelectModeAction,
    this.onClearModeAction,
    this.onRetryModeActions,
    this.controller,
    this.focusNode,
    this.maxLines = 6,
    this.compact = false,
    this.filePicker,
    this.initialAttachments = const <PrismAttachment>[],
    this.messageHistory,
    this.chatId,
  });

  final bool isSending;
  final PrismComposerSend onSend;

  /// A stop request is already travelling to Core.
  final bool isCancelling;

  /// Core has a live execution id to interrupt.
  final bool canCancel;

  final VoidCallback? onCancel;

  final String? modelName;

  /// The core's `model_label`; falls back to [modelName].
  final String? modelLabel;

  final List<ModelOption> models;
  final Future<bool> Function(ModelOption option)? onSelectModel;

  /// `model_count` from the core; null means it did not report one.
  final int? modelCount;

  final String? currentProvider;

  /// Human label of [currentProvider]; the chip shows it beside the model.
  final String? currentProviderLabel;

  /// Set when `prism.model.catalog` / `config.get` failed, so the picker can
  /// name the reason instead of claiming an empty catalog.
  final String? catalogError;

  final bool isRefreshingCatalog;
  final Future<bool> Function()? onRefreshCatalog;
  final VoidCallback? onManageModels;

  final String? reasoningLevel;
  final Future<bool> Function(String level)? onSelectReasoningLevel;

  /// The open chat's mode label, shown in the action panel heading.
  final String modeLabel;

  /// Actions Core returned for that mode; empty means an honest empty state.
  final List<PrismModeAction> modeActions;

  final String? selectedActionId;
  final PrismActionCatalogFailure? modeActionsFailure;
  final bool isLoadingModeActions;
  final ValueChanged<PrismModeAction>? onSelectModeAction;
  final VoidCallback? onClearModeAction;
  final VoidCallback? onRetryModeActions;

  /// Optional externally owned draft controller, used by "edit message".
  final TextEditingController? controller;
  final FocusNode? focusNode;
  final int maxLines;

  /// Compact window mode: tighter outer padding around the composer.
  final bool compact;

  /// Injectable picker for widget tests; production uses the MethodChannel.
  final PrismFilePicker? filePicker;

  /// Preloaded chips, used by previews and the golden test. The chat screen
  /// never passes this: a real session starts with an empty draft.
  final List<PrismAttachment> initialAttachments;

  /// Per-chat sent messages that ↑/↓ recall, the port of
  /// `PrismComposerMessageHistory`. Null (previews, goldens) means the arrows
  /// keep their ordinary caret behaviour.
  final ComposerMessageHistory? messageHistory;

  /// The chat the field belongs to; ↑/↓ recall that chat's messages only.
  final String? chatId;

  @override
  State<PrismComposer> createState() => _PrismComposerState();
}

class _PrismComposerState extends State<PrismComposer> {
  TextEditingController? _ownedController;
  FocusNode? _ownedFocus;
  FocusOnKeyEventCallback? _inheritedKeyHandler;
  late final AttachmentDraft _draft;
  late final PrismFilePicker _picker;
  AttachmentIssue? _attachmentError;
  bool _picking = false;
  final GlobalKey _inputKey = GlobalKey(debugLabel: 'composer_input_box');

  /// The field's own text style: line geometry for the ↑/↓ boundary comes
  /// from it, so the check cannot drift from what the field draws.
  late final TextStyle _fieldStyle;

  TextEditingController get _text => widget.controller ?? _ownedController!;
  FocusNode get _focus => widget.focusNode ?? _ownedFocus!;

  /// True while an IME (Chinese/Japanese/Korean) owns part of the field. Enter
  /// belongs to the composition then: it commits the reading, it never sends.
  bool get _isComposing => _text.value.composing.isValid;

  bool get _canSend =>
      !widget.isSending && !_isComposing && _text.text.trim().isNotEmpty;

  @override
  void initState() {
    super.initState();
    _draft = AttachmentDraft(initial: widget.initialAttachments);
    _picker = widget.filePicker ?? PrismFilePicker();
    if (widget.controller == null) {
      _ownedController = TextEditingController();
    }
    if (widget.focusNode == null) {
      _ownedFocus = FocusNode();
    }
    // The handler must sit on the field's own node: EditableText consumes
    // Enter before an ancestor Focus sees it.
    _inheritedKeyHandler = _focus.onKeyEvent;
    _focus.onKeyEvent = _handleKeyEvent;
    _text.addListener(_onTextChanged);
    _fieldStyle = prismTextStyle(
      size: PrismMetrics.composerTextSize,
      height: 1.45,
      color: PrismColors.text,
    );
  }

  @override
  void didUpdateWidget(covariant PrismComposer oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.isSending != widget.isSending ||
        oldWidget.models != widget.models ||
        oldWidget.reasoningLevel != widget.reasoningLevel ||
        oldWidget.modelLabel != widget.modelLabel) {
      setState(() {});
    }
  }

  void _onTextChanged() {
    if (mounted) {
      setState(() {});
    }
  }

  /// Enter sends, Shift+Enter inserts a newline, ⌘/Ctrl+Enter keeps sending.
  ///
  /// Returning [KeyEventResult.handled] keeps `EditableText` from also
  /// inserting a newline for a submitting press. A composition that is still
  /// open is left to the IME: Enter must commit the reading, not send it.
  KeyEventResult _handleKeyEvent(FocusNode node, KeyEvent event) {
    final key = event.logicalKey;
    if (key == LogicalKeyboardKey.arrowUp ||
        key == LogicalKeyboardKey.arrowDown) {
      return _handleHistoryKey(event);
    }
    if (key != LogicalKeyboardKey.enter &&
        key != LogicalKeyboardKey.numpadEnter) {
      return KeyEventResult.ignored;
    }
    if (event is! KeyDownEvent && event is! KeyRepeatEvent) {
      return KeyEventResult.ignored;
    }
    if (_isComposing) {
      return KeyEventResult.ignored;
    }
    final keyboard = HardwareKeyboard.instance;
    final shift = keyboard.isShiftPressed;
    final alt = keyboard.isAltPressed;
    final command = keyboard.isMetaPressed || keyboard.isControlPressed;
    if (shift && !command && !alt) {
      if (event is KeyDownEvent) {
        _insertLineBreak();
      }
      return KeyEventResult.handled;
    }
    if (alt && !command) {
      return KeyEventResult.ignored;
    }
    // While an answer streams the send button is a stop button; Enter keeps
    // its editing meaning so the next draft can still take paragraphs.
    if (widget.isSending) {
      return KeyEventResult.ignored;
    }
    // Holding Enter must not fire a burst of sends.
    if (event is KeyDownEvent) {
      _submit();
    }
    return KeyEventResult.handled;
  }

  /// Shift+Enter's newline, placed at the caret with the selection replaced.
  /// The field has no active composition here, so writing the value directly
  /// cannot disturb an IME buffer.
  void _insertLineBreak() {
    final value = _text.value;
    final selection = value.selection;
    if (!selection.isValid) {
      _text.value = TextEditingValue(
        text: '${value.text}\n',
        selection: TextSelection.collapsed(offset: value.text.length + 1),
      );
      return;
    }
    final start = selection.start;
    final text = value.text.replaceRange(start, selection.end, '\n');
    _text.value = TextEditingValue(
      text: text,
      selection: TextSelection.collapsed(offset: start + 1),
    );
  }

  /// ↑/↓ recall of what was sent in this chat — `handleHistory` in the
  /// reference (`PrismComposerKeyboard.swift`).
  ///
  /// Only a bare arrow is ours: with ⌘/⌃/⌥/⇧ held the arrow keeps its normal
  /// meaning (⇧↑ selects a line, ⌘↑ jumps to the top). A multiline draft
  /// keeps its caret movement too — ↑ only leaves the text when the caret is
  /// on the FIRST line, ↓ only when it is on the LAST one; in the middle of a
  /// paragraph the arrow belongs to the text, not to the history. With no
  /// chat history (or nothing to recall) the event is ignored as well.
  KeyEventResult _handleHistoryKey(KeyEvent event) {
    final history = widget.messageHistory;
    if (history == null) {
      return KeyEventResult.ignored;
    }
    if (event is! KeyDownEvent && event is! KeyRepeatEvent) {
      return KeyEventResult.ignored;
    }
    if (_isComposing) {
      return KeyEventResult.ignored;
    }
    final keyboard = HardwareKeyboard.instance;
    if (keyboard.isMetaPressed ||
        keyboard.isControlPressed ||
        keyboard.isAltPressed ||
        keyboard.isShiftPressed) {
      return KeyEventResult.ignored;
    }
    final chatId = widget.chatId;
    if (chatId == null || chatId.isEmpty) {
      return KeyEventResult.ignored;
    }
    final up = event.logicalKey == LogicalKeyboardKey.arrowUp;
    if (!_caretOnHistoryBoundary(up: up)) {
      return KeyEventResult.ignored;
    }
    final recalled = up
        ? history.moveUp(chatId, _text.text)
        : history.moveDown(chatId);
    if (recalled == null) {
      return KeyEventResult.ignored;
    }
    if (event is KeyDownEvent) {
      _applyRecalled(recalled);
    }
    return KeyEventResult.handled;
  }

  /// True when ↑/↓ may leave the text: the caret must be on a caret boundary
  /// (no selection), and inside the FIRST row for ↑ or the LAST row for ↓.
  /// A draft without line breaks always passes — there is nowhere for the
  /// caret to go vertically, so the history may take the arrow.
  bool _caretOnHistoryBoundary({required bool up}) {
    final value = _text.value;
    final selection = value.selection;
    if (!selection.isValid || !selection.isCollapsed) {
      return true;
    }
    if (!value.text.contains('\n')) {
      return true;
    }
    final rows = _visibleRows(value.text);
    if (rows.length <= 1) {
      return true;
    }
    final offset = selection.extentOffset;
    if (up) {
      return offset <= rows[1].start;
    }
    return offset >= rows.last.start && offset <= rows.last.end;
  }

  /// The visible rows of [text]: a hard `\n` starts one, and a long sentence
  /// wraps into another measured with the field's own style and width, so
  /// «первая строка» is the top row on screen even when it wraps. Each row
  /// carries the offsets a caret at its start and at its end can have.
  List<_ComposerRow> _visibleRows(String text) {
    final painter = TextPainter(
      text: TextSpan(text: text, style: _fieldStyle),
      textDirection: TextDirection.ltr,
    )..layout(maxWidth: _textBoxWidth());
    final rows = <_ComposerRow>[];
    var start = 0;
    for (final metrics in painter.computeLineMetrics()) {
      if (start > text.length) {
        break;
      }
      final boundary = painter.getLineBoundary(TextPosition(offset: start));
      if (metrics.hardBreak) {
        // A hard break ends at its own `\n`: the caret can sit before it but
        // never after it on this row, and the next row starts one past.
        final newline = _nextHardBreak(text, start) ?? text.length;
        rows.add(_ComposerRow(start, newline));
        start = newline + 1;
        continue;
      }
      rows.add(_ComposerRow(start, boundary.end));
      start = boundary.end;
    }
    painter.dispose();
    if (rows.isEmpty) {
      rows.add(const _ComposerRow(0, 0));
    }
    return rows;
  }

  /// Offset of the first `\n` at or after [from].
  int? _nextHardBreak(String text, int from) {
    final index = text.indexOf('\n', from);
    return index < 0 ? null : index;
  }

  /// Width the field lays text out in; the window width is only a first-frame
  /// fallback, before the field has been laid out.
  double _textBoxWidth() {
    final box = _inputKey.currentContext?.findRenderObject();
    if (box is RenderBox && box.hasSize && box.size.width.isFinite) {
      return box.size.width;
    }
    return MediaQuery.maybeSizeOf(context)?.width ?? 800;
  }

  /// Puts a recalled message (or the draft) into the field with the caret at
  /// its end, as the reference's `onChange` does.
  void _applyRecalled(String text) {
    _text.value = TextEditingValue(
      text: text,
      selection: TextSelection.collapsed(offset: text.length),
    );
  }

  void _submit() {
    if (!_canSend) {
      return;
    }
    final text = _text.text;
    final attachments = _draft.items;
    _text.clear();
    _draft.clear();
    setState(() => _attachmentError = null);
    widget.onSend(text, attachments);
    _focus.requestFocus();
  }

  Future<void> _pickFiles() async {
    if (_picking || widget.isSending) {
      return;
    }
    setState(() {
      _picking = true;
      _attachmentError = null;
    });
    final result = await _picker.pickFiles();
    if (!mounted) {
      return;
    }
    var error = result.error;
    for (final attachment in result.attachments) {
      final issue = _draft.add(attachment);
      error ??= issue;
    }
    setState(() {
      _picking = false;
      _attachmentError = error;
    });
  }

  void _removeAttachment(PrismAttachment attachment) {
    setState(() {
      _draft.remove(attachment);
      _attachmentError = null;
    });
  }

  @override
  void dispose() {
    _text.removeListener(_onTextChanged);
    if (_focus.onKeyEvent == _handleKeyEvent) {
      _focus.onKeyEvent = _inheritedKeyHandler;
    }
    _ownedController?.dispose();
    _ownedFocus?.dispose();
    super.dispose();
  }

  String get _modelText {
    final label = (widget.modelLabel ?? widget.modelName)?.trim();
    if (label == null || label.isEmpty) {
      return tr('composer.no_model');
    }
    return label;
  }

  PrismModeAction? get _selectedAction {
    final id = widget.selectedActionId;
    if (id == null) {
      return null;
    }
    for (final action in widget.modeActions) {
      if (action.id == id) {
        return action;
      }
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return Container(
      // The composer is the width of the workspace: a `Column` parent lays a
      // non-stretch child out at its intrinsic width, which made the bar (and
      // every control in it) stop short of the right edge.
      width: double.infinity,
      decoration: BoxDecoration(
        color: PrismColors.composerSurface,
        border: Border(
          top: BorderSide(
            color: PrismColors.line,
            width: PrismMetrics.composerBorderWidth,
          ),
        ),
      ),
      padding: EdgeInsets.fromLTRB(
        widget.compact
            ? PrismMetrics.composerHorizontalPadding / 2
            : PrismMetrics.composerHorizontalPadding,
        widget.compact
            ? PrismMetrics.composerTopPadding / 2
            : PrismMetrics.composerTopPadding,
        widget.compact
            ? PrismMetrics.composerHorizontalPadding / 2
            : PrismMetrics.composerHorizontalPadding,
        widget.compact
            ? PrismMetrics.composerBottomPadding / 2
            : PrismMetrics.composerBottomPadding,
      ),
      child: ListenableBuilder(
        listenable: _focus,
        builder: (context, _) => Container(
          key: const Key('composer_container'),
          width: double.infinity,
          decoration: BoxDecoration(
            color: PrismColors.composerSurface,
            borderRadius: BorderRadius.circular(PrismMetrics.composerRadius),
            border: Border.all(
              color: _focus.hasFocus
                  ? accent.withValues(alpha: PrismMetrics.focusRingOpacity)
                  : PrismColors.line,
              width: PrismMetrics.composerBorderWidth,
            ),
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (!_draft.isEmpty)
                PrismComposerAttachments(
                  attachments: _draft.items,
                  onRemove: _removeAttachment,
                ),
              if (_attachmentError != null)
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    PrismMetrics.composerAttachmentRowPadding,
                    PrismMetrics.composerAttachmentErrorTopPadding,
                    PrismMetrics.composerAttachmentRowPadding,
                    0,
                  ),
                  child: Align(
                    alignment: Alignment.centerLeft,
                    child: Text(
                      _attachmentError!.text,
                      key: const Key('composer_attachment_error'),
                      style: prismTextStyle(
                        size: PrismMetrics.composerAttachmentErrorSize,
                        height: 1.3,
                        color: PrismColors.danger,
                      ),
                    ),
                  ),
                ),
              if (_selectedAction != null)
                Padding(
                  padding: const EdgeInsets.fromLTRB(
                    PrismMetrics.composerAttachmentRowPadding,
                    4,
                    PrismMetrics.composerAttachmentRowPadding,
                    0,
                  ),
                  child: Row(
                    children: [
                      PrismComposerActionChip(
                        title: _selectedAction!.title,
                        hint: _selectedAction!.hint,
                        onClear: () => widget.onClearModeAction?.call(),
                      ),
                    ],
                  ),
                ),
              // Previous send bindings stay as a fallback for focus that is
              // inside the composer but not in the text field. The field's own
              // node handles Enter/Shift+Enter before this layer.
              CallbackShortcuts(
                bindings: <ShortcutActivator, VoidCallback>{
                  const SingleActivator(LogicalKeyboardKey.enter, meta: true):
                      _submit,
                  const SingleActivator(
                    LogicalKeyboardKey.enter,
                    control: true,
                  ): _submit,
                  const SingleActivator(
                    LogicalKeyboardKey.numpadEnter,
                    meta: true,
                  ): _submit,
                  const SingleActivator(
                    LogicalKeyboardKey.numpadEnter,
                    control: true,
                  ): _submit,
                },
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: PrismMetrics.composerFieldHorizontalPadding,
                    vertical: PrismMetrics.composerFieldVerticalPadding,
                  ),
                  child: ConstrainedBox(
                    key: _inputKey,
                    constraints: const BoxConstraints(
                      minHeight: PrismMetrics.composerFieldMinHeight,
                    ),
                    child: Semantics(
                      textField: true,
                      label: tr('composer.input_label'),
                      child: TextField(
                        key: const Key('composer_input'),
                        controller: _text,
                        focusNode: _focus,
                        minLines: 1,
                        maxLines: widget.maxLines,
                        keyboardType: TextInputType.multiline,
                        textInputAction: TextInputAction.newline,
                        cursorColor: accent,
                        cursorWidth: 1.2,
                        style: _fieldStyle,
                        decoration: InputDecoration(
                          isDense: true,
                          filled: false,
                          border: InputBorder.none,
                          enabledBorder: InputBorder.none,
                          focusedBorder: InputBorder.none,
                          contentPadding: EdgeInsets.zero,
                          hintText: tr('composer.hint'),
                          hintStyle: prismTextStyle(
                            size: PrismMetrics.composerTextSize,
                            height: 1.45,
                            color: PrismColors.dim,
                          ),
                        ),
                      ),
                    ),
                  ),
                ),
              ),
              SizedBox(
                height: PrismMetrics.composerToolbarHeight,
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: PrismMetrics.composerToolbarHorizontalPadding,
                  ),
                  // The round send/stop button sits at the BOTTOM of the 34 pt
                  // toolbar. A `Row` that stretch-aligns floats a 22 pt child
                  // above it, where the rounded composer clips its lower half
                  // and the press lands on nothing — «нажать отправить нельзя».
                  //
                  // 0.1.11.8 right-edge contract: the `Row` must get the FULL
                  // toolbar width. `Align(center)` handed it its intrinsic
                  // (content) width, so every chip bunched at the end of the
                  // content and the send button stopped ~20 % short of the
                  // padded right edge. `Align(bottomLeft)` keeps the bottom
                  // alignment and, with a max-width child `Row`, lets the
                  // trailing controls sit flush against the right edge.
                  child: Align(
                    alignment: Alignment.bottomLeft,
                    child: Row(
                      mainAxisSize: MainAxisSize.max,
                      crossAxisAlignment: CrossAxisAlignment.end,
                      spacing: PrismMetrics.composerToolbarSpacing,
                      children: [
                        PrismIconButton(
                          key: const Key('composer_attach'),
                          icon: Icons.add_rounded,
                          iconSize: 14,
                          size: PrismMetrics.composerSendSize,
                          color: PrismColors.muted,
                          tooltip: _picking
                              ? tr('composer.picking_files')
                              : tr('composer.add_attachments'),
                          onPressed: _picking ? null : _pickFiles,
                        ),
                        PrismModeActionsButton(
                          modeLabel: widget.modeLabel,
                          actions: widget.modeActions,
                          selectedActionId: widget.selectedActionId,
                          failure: widget.modeActionsFailure,
                          isLoading: widget.isLoadingModeActions,
                          enabled: !widget.isSending,
                          onSelect: (action) =>
                              widget.onSelectModeAction?.call(action),
                          onRetry: () => widget.onRetryModeActions?.call(),
                        ),
                        const Spacer(),
                        // 0.1.11.8: the right group hugs the edge. A bare
                        // `Flexible` let the model chip grow only as far as its
                        // own text, and the last chip then stopped short of the
                        // right edge. Bottom-right, never loose.
                        Flexible(
                          child: Align(
                            alignment: Alignment.bottomRight,
                            child: PrismModelPickerChip(
                              label: _modelText,
                              models: widget.models,
                              currentModel: widget.modelName,
                              currentProvider: widget.currentProvider,
                              providerLabel: widget.currentProviderLabel,
                              reasoningLevel: widget.reasoningLevel,
                              modelCount: widget.modelCount,
                              catalogError: widget.catalogError,
                              enabled: !widget.isSending,
                              isRefreshing: widget.isRefreshingCatalog,
                              onSelected: (option) =>
                                  widget.onSelectModel?.call(option) ??
                                  Future<bool>.value(false),
                              onRefresh: widget.onRefreshCatalog,
                              onManageModels: widget.onManageModels,
                            ),
                          ),
                        ),
                        PrismReasoningChip(
                          level: widget.reasoningLevel,
                          enabled: !widget.isSending,
                          onSelected: (level) =>
                              widget.onSelectReasoningLevel?.call(level) ??
                              Future<bool>.value(false),
                        ),
                        if (widget.isSending)
                          _StopButton(
                            canCancel: widget.canCancel,
                            cancelling: widget.isCancelling,
                            onPressed: widget.onCancel,
                          )
                        else
                          _SendButton(
                            enabled: _canSend,
                            accent: accent,
                            onPressed: _submit,
                          ),
                      ],
                    ),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _StopButton extends StatelessWidget {
  const _StopButton({
    required this.canCancel,
    required this.cancelling,
    required this.onPressed,
  });

  final bool canCancel;
  final bool cancelling;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final active = canCancel && !cancelling && onPressed != null;
    return Tooltip(
      message: cancelling
          ? tr('composer.stopping')
          : canCancel
          ? tr('composer.stop')
          : tr('composer.stop_unavailable'),
      child: Semantics(
        button: true,
        enabled: active,
        label: tr('composer.stop'),
        child: PrismPressable(
          onPressed: active ? onPressed : null,
          builder: (context, hovered, focused) {
            return AnimatedContainer(
              key: const Key('composer_cancel'),
              duration: const Duration(milliseconds: 100),
              width: PrismMetrics.composerSendSize,
              height: PrismMetrics.composerSendSize,
              decoration: BoxDecoration(
                color: active
                    ? accent.withValues(alpha: hovered ? 0.95 : 0.85)
                    : accent.withValues(alpha: 0.25),
                shape: BoxShape.circle,
                border: focused
                    ? Border.all(
                        color: PrismColors.text.withValues(alpha: 0.9),
                        width: 1.2,
                      )
                    : null,
              ),
              alignment: Alignment.center,
              child: cancelling
                  ? SizedBox(
                      width: 9,
                      height: 9,
                      child: CircularProgressIndicator(
                        strokeWidth: 1.2,
                        color: PrismColors.muted,
                      ),
                    )
                  : Icon(
                      Icons.stop_rounded,
                      size: PrismMetrics.composerSendIconSize,
                      color: active
                          ? Theme.of(context).colorScheme.onPrimary
                          : PrismColors.text,
                    ),
            );
          },
        ),
      ),
    );
  }
}

class _SendButton extends StatelessWidget {
  const _SendButton({
    required this.enabled,
    required this.accent,
    required this.onPressed,
  });

  final bool enabled;
  final Color accent;
  final VoidCallback onPressed;

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: tr('composer.send_hint'),
      child: Semantics(
        button: true,
        enabled: enabled,
        label: tr('composer.send'),
        hint: enabled ? tr('composer.send_hint') : tr('composer.send_disabled'),
        child: PrismPressable(
          key: const Key('send_message'),
          onPressed: enabled ? onPressed : null,
          builder: (context, hovered, focused) {
            return SizedBox(
              width: PrismMetrics.composerSendSize,
              height: PrismMetrics.composerSendSize,
              child: AnimatedContainer(
                duration: const Duration(milliseconds: 100),
                width: PrismMetrics.composerSendSize,
                height: PrismMetrics.composerSendSize,
                decoration: BoxDecoration(
                  color: enabled ? accent : accent.withValues(alpha: 0.35),
                  shape: BoxShape.circle,
                  border: focused
                      ? Border.all(
                          color: PrismColors.text.withValues(alpha: 0.9),
                          width: 1.2,
                        )
                      : null,
                ),
                alignment: Alignment.center,
                child: Icon(
                  Icons.arrow_upward_rounded,
                  size: PrismMetrics.composerSendIconSize,
                  color: enabled
                      ? Theme.of(context).colorScheme.onPrimary
                      : PrismColors.text,
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}

/// One visible row of the composer text: the caret offsets it can hold.
class _ComposerRow {
  const _ComposerRow(this.start, this.end);

  final int start;
  final int end;
}
