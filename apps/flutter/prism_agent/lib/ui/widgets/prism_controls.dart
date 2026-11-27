import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

import '../theme.dart';

/// A mouse-over region with no Material splash: the reference chrome has flat
/// rows and quiet hover fills, never ink ripples.
class PrismHoverBuilder extends StatefulWidget {
  const PrismHoverBuilder({super.key, required this.builder});

  final Widget Function(BuildContext context, bool hovered) builder;

  @override
  State<PrismHoverBuilder> createState() => _PrismHoverBuilderState();
}

class _PrismHoverBuilderState extends State<PrismHoverBuilder> {
  bool _hovered = false;

  @override
  Widget build(BuildContext context) {
    return MouseRegion(
      cursor: SystemMouseCursors.click,
      onEnter: (_) => setState(() => _hovered = true),
      onExit: (_) => setState(() => _hovered = false),
      child: widget.builder(context, _hovered),
    );
  }
}

/// Clickable region that also answers the keyboard.
///
/// `GestureDetector` alone is invisible to Tab traversal, which leaves the
/// custom chrome buttons and chat rows unreachable without a pointer. This
/// wrapper supplies the hover state, the focus state and Enter/Space
/// activation while keeping the reference's flat, splash-free fill.
class PrismPressable extends StatefulWidget {
  const PrismPressable({
    super.key,
    required this.builder,
    this.onPressed,
    this.cursor = SystemMouseCursors.click,
    this.focusNode,
    this.autofocus = false,
  });

  final Widget Function(BuildContext context, bool hovered, bool focused)
  builder;
  final VoidCallback? onPressed;
  final MouseCursor cursor;

  /// Optional external node, used by list controllers that move focus between
  /// rows with the arrow keys.
  final FocusNode? focusNode;
  final bool autofocus;

  @override
  State<PrismPressable> createState() => _PrismPressableState();
}

class _PrismPressableState extends State<PrismPressable> {
  bool _hovered = false;
  bool _focused = false;

  @override
  Widget build(BuildContext context) {
    final enabled = widget.onPressed != null;
    return FocusableActionDetector(
      enabled: enabled,
      autofocus: widget.autofocus,
      focusNode: widget.focusNode,
      mouseCursor: enabled ? widget.cursor : MouseCursor.defer,
      onShowHoverHighlight: (value) => setState(() => _hovered = value),
      onShowFocusHighlight: (value) => setState(() => _focused = value),
      shortcuts: const <ShortcutActivator, Intent>{
        SingleActivator(LogicalKeyboardKey.enter): ActivateIntent(),
        SingleActivator(LogicalKeyboardKey.space): ActivateIntent(),
      },
      actions: <Type, Action<Intent>>{
        ActivateIntent: CallbackAction<ActivateIntent>(
          onInvoke: (_) {
            widget.onPressed?.call();
            return null;
          },
        ),
      },
      child: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onTap: widget.onPressed,
        child: widget.builder(context, _hovered, _focused),
      ),
    );
  }
}

/// Square chrome icon: 28–30 px hit area, the glyph itself small and muted.
class PrismIconButton extends StatelessWidget {
  const PrismIconButton({
    super.key,
    required this.icon,
    required this.tooltip,
    this.onPressed,
    this.size = 28,
    this.width,
    this.height,
    this.iconSize = 15,
    this.color,
    this.hoverColor,
    this.active = false,
    this.activeColor,
  });

  final IconData icon;
  final String tooltip;
  final VoidCallback? onPressed;
  final double size;
  final double? width;
  final double? height;
  final double iconSize;
  final Color? color;
  final Color? hoverColor;
  final bool active;
  final Color? activeColor;

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    final foreground = active
        ? (activeColor ?? accent)
        : (color ?? PrismColors.muted);
    return Tooltip(
      message: tooltip,
      child: Semantics(
        button: true,
        enabled: onPressed != null,
        label: tooltip,
        child: PrismPressable(
          onPressed: onPressed,
          builder: (context, hovered, focused) {
            return AnimatedContainer(
              duration: const Duration(milliseconds: 90),
              width: width ?? size,
              height: height ?? size,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                color: hovered && onPressed != null
                    ? (hoverColor ?? PrismColors.surfaceRaised)
                    : Colors.transparent,
                borderRadius: BorderRadius.circular(6),
                border: focused
                    ? Border.all(
                        color: accent.withValues(alpha: 0.9),
                        width: 1.2,
                      )
                    : null,
              ),
              child: Icon(icon, size: iconSize, color: foreground),
            );
          },
        ),
      ),
    );
  }
}

/// Small pill used by the header and the composer for model/mode labels.
class PrismChip extends StatelessWidget {
  const PrismChip({
    super.key,
    required this.label,
    this.leading,
    this.trailing,
    this.height = 21,
    this.padding = const EdgeInsets.symmetric(horizontal: 8),
    this.background,
    this.border,
  });

  final String label;
  final Widget? leading;
  final Widget? trailing;
  final double height;
  final EdgeInsets padding;
  final Color? background;
  final Color? border;

  @override
  Widget build(BuildContext context) {
    return Container(
      height: height,
      padding: padding,
      decoration: BoxDecoration(
        color: background ?? PrismColors.surfaceRaised,
        borderRadius: BorderRadius.circular(6),
        border: Border.all(color: border ?? PrismColors.line),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (leading != null) ...[leading!, const SizedBox(width: 5)],
          Flexible(
            child: Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: prismTextStyle(
                size: 10,
                weight: FontWeight.w500,
                color: PrismColors.muted,
              ),
            ),
          ),
          if (trailing != null) ...[const SizedBox(width: 5), trailing!],
        ],
      ),
    );
  }
}
