import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

/// Keyboard navigation for a vertical list of focusable rows.
///
/// Owns one [FocusNode] per row so a list can answer arrows and Home/End
/// without each row growing its own traversal bookkeeping. The owner calls
/// [sync] with the current row count on every build, passes [nodeAt] to the row
/// and [handleKeyEvent] to an ancestor [Focus.onKeyEvent].
///
/// Enter/Space are deliberately not handled here: [PrismPressable] maps them
/// to `ActivateIntent`, so the focused row activates itself. This controller
/// only moves the focus.
class PrismKeyboardListController {
  PrismKeyboardListController({this.debugLabel = 'prism-list'});

  final String debugLabel;

  final List<FocusNode> _nodes = <FocusNode>[];

  int get length => _nodes.length;

  FocusNode nodeAt(int index) {
    assert(index >= 0, 'index must be non-negative');
    while (_nodes.length <= index) {
      _nodes.add(FocusNode(debugLabel: '$debugLabel-${_nodes.length}'));
    }
    return _nodes[index];
  }

  /// Drops nodes for rows that no longer exist. Called from build, so it never
  /// disposes a node that is still attached in the current frame.
  void sync(int count) {
    assert(count >= 0, 'count must be non-negative');
    while (_nodes.length > count) {
      _nodes.removeLast().dispose();
    }
  }

  KeyEventResult handleKeyEvent(int index, KeyEvent event) {
    if (event is! KeyDownEvent && event is! KeyRepeatEvent) {
      return KeyEventResult.ignored;
    }
    if (_nodes.isEmpty) {
      return KeyEventResult.ignored;
    }
    final int? target;
    switch (event.logicalKey) {
      case LogicalKeyboardKey.arrowDown:
        target = index + 1;
      case LogicalKeyboardKey.arrowUp:
        target = index - 1;
      case LogicalKeyboardKey.home:
        target = 0;
      case LogicalKeyboardKey.end:
        target = _nodes.length - 1;
      default:
        return KeyEventResult.ignored;
    }
    final clamped = target.clamp(0, _nodes.length - 1);
    if (clamped == index) {
      return KeyEventResult.handled;
    }
    _nodes[clamped].requestFocus();
    return KeyEventResult.handled;
  }

  void dispose() {
    for (final node in _nodes) {
      node.dispose();
    }
    _nodes.clear();
  }
}

/// The 1.2 pt accent ring drawn around a keyboard-focused control.
///
/// Keeping it in one place means every custom control shows the same visible
/// focus state instead of relying on Material's faint `focusColor`.
BoxDecoration? prismFocusRing(
  BuildContext context, {
  required bool focused,
  BorderRadius? borderRadius,
  double opacity = 0.9,
}) {
  if (!focused) {
    return null;
  }
  return BoxDecoration(
    borderRadius: borderRadius,
    border: Border.all(
      color: Theme.of(context).colorScheme.primary.withValues(alpha: opacity),
      width: 1.2,
    ),
  );
}
