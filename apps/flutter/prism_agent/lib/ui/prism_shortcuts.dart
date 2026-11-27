import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

/// Every keyboard binding the workspace owns, in one place.
///
/// The app menu uses the same constants, so a shortcut printed next to a menu
/// item can never drift from the binding that actually fires. Text-editing
/// keys (⌘C, ⌘V, ⌘A) are deliberately absent: they belong to the focused text
/// field and to the native Edit menu, which dispatches the matching Flutter
/// intents itself.
abstract final class PrismShortcutKeys {
  static const SingleActivator newChat = SingleActivator(
    LogicalKeyboardKey.keyN,
    meta: true,
  );

  /// The binding this client shipped before ⌘N was added. Both create a chat;
  /// keeping ⌘T means no existing habit breaks.
  static const SingleActivator newChatLegacy = SingleActivator(
    LogicalKeyboardKey.keyT,
    meta: true,
  );

  static const SingleActivator settings = SingleActivator(
    LogicalKeyboardKey.comma,
    meta: true,
  );

  static const SingleActivator exportChat = SingleActivator(
    LogicalKeyboardKey.keyE,
    meta: true,
    shift: true,
  );

  static const SingleActivator commandCenter = SingleActivator(
    LogicalKeyboardKey.period,
    meta: true,
  );

  /// View menu: 10 % per press, exactly the reference's step. `⌘+` on a US
  /// layout is Shift+`=`, so both the plain key and the shifted one are bound;
  /// the menu shows `⌘=` and either chord works.
  static const SingleActivator zoomIn = SingleActivator(
    LogicalKeyboardKey.equal,
    meta: true,
  );

  static const SingleActivator zoomInPlus = SingleActivator(
    LogicalKeyboardKey.equal,
    meta: true,
    shift: true,
  );

  static const SingleActivator zoomOut = SingleActivator(
    LogicalKeyboardKey.minus,
    meta: true,
  );

  static const SingleActivator actualSize = SingleActivator(
    LogicalKeyboardKey.digit0,
    meta: true,
  );

  /// AppKit's own `toggleSidebar:` chord (⌃⌘S).
  static const SingleActivator toggleSidebar = SingleActivator(
    LogicalKeyboardKey.keyS,
    meta: true,
    control: true,
  );

  /// Compact window: ⌘Ж on a Russian layout (the physical `;` key).
  static const SingleActivator compactWindow = SingleActivator(
    LogicalKeyboardKey.semicolon,
    meta: true,
  );

  /// Puts the caret back into the message composer (⌘L).
  static const SingleActivator focusComposer = SingleActivator(
    LogicalKeyboardKey.keyL,
    meta: true,
  );

  static const SingleActivator focusSearch = SingleActivator(
    LogicalKeyboardKey.keyF,
    meta: true,
  );

  static const SingleActivator focusSearchControl = SingleActivator(
    LogicalKeyboardKey.keyF,
    control: true,
  );

  static const SingleActivator focusCommandSearch = SingleActivator(
    LogicalKeyboardKey.keyK,
    meta: true,
  );

  static const SingleActivator closeOverlay = SingleActivator(
    LogicalKeyboardKey.escape,
  );

  static const SingleActivator approve = SingleActivator(
    LogicalKeyboardKey.enter,
    meta: true,
  );

  static const SingleActivator deny = SingleActivator(
    LogicalKeyboardKey.backspace,
    meta: true,
    shift: true,
  );
}

class PrismNewChatIntent extends Intent {
  const PrismNewChatIntent();
}

class PrismSettingsIntent extends Intent {
  const PrismSettingsIntent();
}

class PrismExportChatIntent extends Intent {
  const PrismExportChatIntent();
}

class PrismCommandCenterIntent extends Intent {
  const PrismCommandCenterIntent();
}

class PrismZoomInIntent extends Intent {
  const PrismZoomInIntent();
}

class PrismZoomOutIntent extends Intent {
  const PrismZoomOutIntent();
}

class PrismActualSizeIntent extends Intent {
  const PrismActualSizeIntent();
}

class PrismToggleSidebarIntent extends Intent {
  const PrismToggleSidebarIntent();
}

class PrismCompactWindowIntent extends Intent {
  const PrismCompactWindowIntent();
}

class PrismFocusComposerIntent extends Intent {
  const PrismFocusComposerIntent();
}

class PrismFocusSearchIntent extends Intent {
  const PrismFocusSearchIntent();
}

class PrismFocusCommandSearchIntent extends Intent {
  const PrismFocusCommandSearchIntent();
}

class PrismCloseOverlayIntent extends Intent {
  const PrismCloseOverlayIntent();
}

class PrismApproveIntent extends Intent {
  const PrismApproveIntent();
}

class PrismDenyIntent extends Intent {
  const PrismDenyIntent();
}

/// Callbacks behind [PrismShortcuts]. Keeping them in a value object makes the
/// key map testable without a whole [ChatScreen].
class PrismShortcutActions {
  const PrismShortcutActions({
    required this.newChat,
    required this.openSettings,
    required this.exportChat,
    required this.openCommandCenter,
    required this.focusSearch,
    required this.focusCommandSearch,
    required this.closeOverlay,
    required this.approveOldest,
    required this.denyOldest,
    this.zoomIn,
    this.zoomOut,
    this.actualSize,
    this.toggleSidebar,
    this.focusComposer,
    this.toggleCompactWindow,
  });

  final VoidCallback newChat;
  final VoidCallback openSettings;
  final VoidCallback exportChat;
  final VoidCallback openCommandCenter;
  final VoidCallback focusSearch;
  final VoidCallback focusCommandSearch;
  final VoidCallback closeOverlay;
  final VoidCallback approveOldest;
  final VoidCallback denyOldest;

  /// View-menu commands. Optional so a host that only exercises the original
  /// bindings keeps working; the workspace always passes all five.
  final VoidCallback? zoomIn;
  final VoidCallback? zoomOut;
  final VoidCallback? actualSize;
  final VoidCallback? toggleSidebar;
  final VoidCallback? focusComposer;
  final VoidCallback? toggleCompactWindow;
}

/// Workspace-wide `Shortcuts` + `Actions` layer.
///
/// `Shortcuts` resolves the key, `Actions` runs the named intent; neither the
/// map nor the handlers live in a raw key listener. The inner [Focus] keeps the
/// layer reachable when no field has focus yet.
class PrismShortcuts extends StatelessWidget {
  const PrismShortcuts({
    super.key,
    required this.actions,
    required this.child,
    this.excludeSettingsShortcut = false,
  });

  final PrismShortcutActions actions;
  final Widget child;
  final bool excludeSettingsShortcut;

  static const Map<ShortcutActivator, Intent> _defaultBindings =
      <ShortcutActivator, Intent>{
    PrismShortcutKeys.newChat: PrismNewChatIntent(),
    PrismShortcutKeys.newChatLegacy: PrismNewChatIntent(),
    PrismShortcutKeys.settings: PrismSettingsIntent(),
    PrismShortcutKeys.exportChat: PrismExportChatIntent(),
    PrismShortcutKeys.commandCenter: PrismCommandCenterIntent(),
    PrismShortcutKeys.zoomIn: PrismZoomInIntent(),
    PrismShortcutKeys.zoomInPlus: PrismZoomInIntent(),
    PrismShortcutKeys.zoomOut: PrismZoomOutIntent(),
    PrismShortcutKeys.actualSize: PrismActualSizeIntent(),
    PrismShortcutKeys.toggleSidebar: PrismToggleSidebarIntent(),
    PrismShortcutKeys.compactWindow: PrismCompactWindowIntent(),
    PrismShortcutKeys.focusComposer: PrismFocusComposerIntent(),
    PrismShortcutKeys.focusSearch: PrismFocusSearchIntent(),
    PrismShortcutKeys.focusSearchControl: PrismFocusSearchIntent(),
    PrismShortcutKeys.focusCommandSearch: PrismFocusCommandSearchIntent(),
    PrismShortcutKeys.closeOverlay: PrismCloseOverlayIntent(),
    PrismShortcutKeys.approve: PrismApproveIntent(),
    PrismShortcutKeys.deny: PrismDenyIntent(),
  };

  /// The default key bindings (without platform-specific exclusions).
  /// Tests use this to verify menu/shortcut consistency.
  static Map<ShortcutActivator, Intent> get bindings => _defaultBindings;

  Map<ShortcutActivator, Intent> get _bindings {
    if (!excludeSettingsShortcut) {
      return _defaultBindings;
    }
    return Map<ShortcutActivator, Intent>.from(_defaultBindings)
      ..remove(PrismShortcutKeys.settings);
  }

  @override
  Widget build(BuildContext context) {
    return Shortcuts(
      shortcuts: _bindings,
      child: Actions(
        actions: <Type, Action<Intent>>{
          PrismNewChatIntent: CallbackAction<PrismNewChatIntent>(
            onInvoke: (_) {
              actions.newChat();
              return null;
            },
          ),
          PrismSettingsIntent: CallbackAction<PrismSettingsIntent>(
            onInvoke: (_) {
              actions.openSettings();
              return null;
            },
          ),
          PrismExportChatIntent: CallbackAction<PrismExportChatIntent>(
            onInvoke: (_) {
              actions.exportChat();
              return null;
            },
          ),
          PrismCommandCenterIntent: CallbackAction<PrismCommandCenterIntent>(
            onInvoke: (_) {
              actions.openCommandCenter();
              return null;
            },
          ),
          PrismZoomInIntent: CallbackAction<PrismZoomInIntent>(
            onInvoke: (_) {
              actions.zoomIn?.call();
              return null;
            },
          ),
          PrismZoomOutIntent: CallbackAction<PrismZoomOutIntent>(
            onInvoke: (_) {
              actions.zoomOut?.call();
              return null;
            },
          ),
          PrismActualSizeIntent: CallbackAction<PrismActualSizeIntent>(
            onInvoke: (_) {
              actions.actualSize?.call();
              return null;
            },
          ),
          PrismToggleSidebarIntent: CallbackAction<PrismToggleSidebarIntent>(
            onInvoke: (_) {
              actions.toggleSidebar?.call();
              return null;
            },
          ),
          PrismCompactWindowIntent: CallbackAction<PrismCompactWindowIntent>(
            onInvoke: (_) {
              actions.toggleCompactWindow?.call();
              return null;
            },
          ),
          PrismFocusComposerIntent: CallbackAction<PrismFocusComposerIntent>(
            onInvoke: (_) {
              actions.focusComposer?.call();
              return null;
            },
          ),
          PrismFocusSearchIntent: CallbackAction<PrismFocusSearchIntent>(
            onInvoke: (_) {
              actions.focusSearch();
              return null;
            },
          ),
          PrismFocusCommandSearchIntent:
              CallbackAction<PrismFocusCommandSearchIntent>(
                onInvoke: (_) {
                  actions.focusCommandSearch();
                  return null;
                },
              ),
          PrismCloseOverlayIntent: CallbackAction<PrismCloseOverlayIntent>(
            onInvoke: (_) {
              actions.closeOverlay();
              return null;
            },
          ),
          PrismApproveIntent: CallbackAction<PrismApproveIntent>(
            onInvoke: (_) {
              actions.approveOldest();
              return null;
            },
          ),
          PrismDenyIntent: CallbackAction<PrismDenyIntent>(
            onInvoke: (_) {
              actions.denyOldest();
              return null;
            },
          ),
        },
        child: Focus(autofocus: true, child: child),
      ),
    );
  }
}
