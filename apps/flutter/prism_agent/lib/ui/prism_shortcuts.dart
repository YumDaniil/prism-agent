import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

/// Which platform the bindings are being built for.
///
/// Injectable so the tests can build both maps without running on both
/// systems. Production always passes [Platform.isMacOS].
typedef PrismPlatformProbe = bool Function();

bool _isMacPlatform() => Platform.isMacOS;

/// Every keyboard binding the workspace owns, in one place.
///
/// The app menu uses the same constants, so a shortcut printed next to a menu
/// item can never drift from the binding that actually fires. Text-editing
/// keys (⌘C, ⌘V, ⌘A) are deliberately absent: they belong to the focused text
/// field and to the native Edit menu, which dispatches the matching Flutter
/// intents itself.
///
/// Modifier mapping follows the owner's rule: ⌘ Command is **Ctrl** and ⌥
/// Option is **Alt** everywhere except macOS. On macOS the chords stay ⌘/⌥.
/// Windows and Linux Meta is the Win/Super key, which nobody expects to drive
/// the app, so no chord there uses it. [chord] is the only place this mapping
/// is written; every binding and menu accelerator goes through it.
abstract final class PrismShortcutKeys {
  /// ⌘N / Ctrl+N.
  static final SingleActivator newChat = _command(LogicalKeyboardKey.keyN);

  /// ⌘T / Ctrl+T. This client used to treat ⌘T as a second «new chat»; it now
  /// opens a new chat in a NEW TAB (⌘N still creates a plain new chat).
  static final SingleActivator newTab = _command(LogicalKeyboardKey.keyT);

  /// ⌘W / Ctrl+W. Closes the active tab while more than one is open; with a
  /// single tab the workspace does not consume the chord, so macOS falls
  /// through to the AppKit «Закрыть окно» item exactly as before.
  static final SingleActivator closeTab = _command(LogicalKeyboardKey.keyW);

  /// ⌘, / Ctrl+,.
  static final SingleActivator settings = _command(LogicalKeyboardKey.comma);

  /// ⇧⌘E / Ctrl+Shift+E.
  static final SingleActivator exportChat = _command(
    LogicalKeyboardKey.keyE,
    shift: true,
  );

  /// ⌘. / Ctrl+.
  static final SingleActivator commandCenter = _command(
    LogicalKeyboardKey.period,
  );

  /// View menu: 10 % per press, exactly the reference's step. `⌘+` on a US
  /// layout is Shift+`=`, so both the plain key and the shifted one are bound;
  /// the menu shows `⌘=` and either chord works.
  static final SingleActivator zoomIn = _command(LogicalKeyboardKey.equal);

  /// ⇧⌘= / Ctrl+Shift+=.
  static final SingleActivator zoomInPlus = _command(
    LogicalKeyboardKey.equal,
    shift: true,
  );

  /// ⌘− / Ctrl+-.
  static final SingleActivator zoomOut = _command(LogicalKeyboardKey.minus);

  /// ⌘0 / Ctrl+0.
  static final SingleActivator actualSize = _command(LogicalKeyboardKey.digit0);

  /// AppKit's own `toggleSidebar:` chord (⌃⌘S).
  ///
  /// On macOS it is literally Control+Command+S. Off macOS Command becomes
  /// Control too, so the chord stays Ctrl+S — one Control press, not two.
  static final SingleActivator toggleSidebar = toggleSidebarFor(
    _isMacPlatform(),
  );

  /// Compact window: ⌘Ж on a Russian layout (the physical `;` key).
  static final SingleActivator compactWindow = _command(
    LogicalKeyboardKey.semicolon,
  );

  /// Puts the caret back into the message composer (⌘L / Ctrl+L).
  static final SingleActivator focusComposer = _command(
    LogicalKeyboardKey.keyL,
  );

  /// ⌘F / Ctrl+F.
  static final SingleActivator focusSearch = _command(LogicalKeyboardKey.keyF);

  /// The pre-existing plain Ctrl+F duplicate; identical to [focusSearch] off
  /// macOS, so it only exists for macOS key-map parity.
  static final SingleActivator focusSearchControl = const SingleActivator(
    LogicalKeyboardKey.keyF,
    control: true,
  );

  /// ⌘K / Ctrl+K.
  static final SingleActivator focusCommandSearch = _command(
    LogicalKeyboardKey.keyK,
  );

  /// Escape, on every platform.
  static const SingleActivator closeOverlay = SingleActivator(
    LogicalKeyboardKey.escape,
  );

  /// 0.1.11.8: ⌘/Ctrl+1 … ⌘/Ctrl+9 switch to the tab at that position (1 is
  /// the leftmost tab). The list always holds nine chords; a workspace with
  /// fewer tabs ignores the extra numbers instead of doing something else.
  static final List<SingleActivator> selectTab = <SingleActivator>[
    for (var number = 1; number <= 9; number++)
      selectTabFor(number, isMac: _isMacPlatform())!,
  ];

  /// The chord for tab [number] (1-based), on [isMac]'s platform. `null` when
  /// the number is outside 1–9: there is deliberately no ⌘0 tab.
  static SingleActivator? selectTabFor(int number, {required bool isMac}) {
    if (number < 1 || number > 9) {
      return null;
    }
    return commandFor(
      LogicalKeyboardKey(LogicalKeyboardKey.digit1.keyId + number - 1),
      isMac: isMac,
    );
  }

  /// ⌘Enter / Ctrl+Enter.
  static final SingleActivator approve = _command(LogicalKeyboardKey.enter);

  /// ⇧⌘⌫ / Ctrl+Shift+Backspace.
  static final SingleActivator deny = _command(
    LogicalKeyboardKey.backspace,
    shift: true,
  );

  /// The one place a chord's modifiers are decided, for [isMac]'s platform.
  ///
  /// [command] is the ⌘ Command key and [option] is ⌥ Option. Off macOS the
  /// reference's glyphs map to the PC keyboard as the owner specified:
  /// Command → **Ctrl** and Option → **Alt**. Meta (Win/Super) is never used
  /// there, so a chord can only differ by which of `control`/`alt` is set.
  static SingleActivator chord(
    LogicalKeyboardKey key, {
    required bool isMac,
    bool command = false,
    bool option = false,
    bool shift = false,
  }) => SingleActivator(
    key,
    meta: isMac && command,
    control: command && !isMac,
    alt: option,
    shift: shift,
  );

  /// Builds the activator for a ⌘ Command chord (with optional ⇧ and ⌥) on
  /// [isMac]'s platform. Every menu item and binding goes through this.
  static SingleActivator command(
    LogicalKeyboardKey key, {
    required bool isMac,
    bool shift = false,
    bool option = false,
    @Deprecated('Use `option`; `alt` is the PC side of ⌥ Option, not the key')
    bool alt = false,
  }) => chord(
    key,
    isMac: isMac,
    command: true,
    option: option || alt,
    shift: shift,
  );

  /// Builds one binding for a Command chord on [isMac]'s platform.
  static SingleActivator commandFor(
    LogicalKeyboardKey key, {
    required bool isMac,
    bool shift = false,
  }) => command(key, isMac: isMac, shift: shift);

  /// AppKit's `toggleSidebar:` chord on [isMac]'s platform: ⌃⌘S on macOS,
  /// Ctrl+S off it. Command becomes Control there, so the chord collapses to
  /// one Control press rather than two.
  static SingleActivator toggleSidebarFor(bool isMac) => isMac
      // ⌃⌘S is literally Control+Command+S on macOS.
      ? const SingleActivator(
          LogicalKeyboardKey.keyS,
          meta: true,
          control: true,
        )
      : chord(LogicalKeyboardKey.keyS, isMac: false, command: true);

  static SingleActivator _command(
    LogicalKeyboardKey key, {
    bool shift = false,
  }) => commandFor(key, isMac: _isMacPlatform(), shift: shift);
}

class PrismNewChatIntent extends Intent {
  const PrismNewChatIntent();
}

/// ⌘/Ctrl+T: a new chat in a new tab. Distinct from [PrismNewChatIntent] so
/// the two chords cannot drift into the same action again.
class PrismNewTabIntent extends Intent {
  const PrismNewTabIntent();
}

class PrismSettingsIntent extends Intent {
  const PrismSettingsIntent();
}

/// ⌘/Ctrl+W: close the active tab. The workspace keeps this chord out of the
/// map while only one tab is open, so macOS closes the window instead.
class PrismCloseTabIntent extends Intent {
  const PrismCloseTabIntent();
}

/// ⌘/Ctrl+1 … ⌘/Ctrl+9: switch to the tab at [index] (0-based, left to right).
class PrismSelectTabIntent extends Intent {
  const PrismSelectTabIntent(this.index);

  final int index;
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
    this.newTab,
    this.closeTab,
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
    this.selectTab,
  });

  final VoidCallback newChat;

  /// ⌘/Ctrl+T. Hosts that do not model tabs fall back to [newChat].
  final VoidCallback? newTab;

  /// ⌘/Ctrl+W. Only called when the host says a tab may be closed, i.e. more
  /// than one tab is open; otherwise the chord is not bound at all.
  final VoidCallback? closeTab;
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

  /// ⌘/Ctrl+[1–9]: switches to the tab at a 0-based [index]. The host decides
  /// what an out-of-range index does; the workspace ignores it.
  final ValueChanged<int>? selectTab;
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
    this.closeTabEnabled = true,
  });

  final PrismShortcutActions actions;
  final Widget child;
  final bool excludeSettingsShortcut;

  /// Whether ⌘/Ctrl+W is mapped at all.
  ///
  /// The workspace turns it off while one tab is left. An unbound chord is not
  /// consumed by Flutter's `Shortcuts`, so macOS lets the key reach the AppKit
  /// «Закрыть окно» item and closes the window exactly as before 0.1.11.9.
  final bool closeTabEnabled;

  /// The full shortcut map for [isMac]'s platform. Production calls it with
  /// [Platform.isMacOS]; tests call it with both values to prove the rule.
  static Map<ShortcutActivator, Intent> bindingsFor(bool isMac) {
    SingleActivator cmd(LogicalKeyboardKey key, {bool shift = false}) =>
        PrismShortcutKeys.commandFor(key, isMac: isMac, shift: shift);
    return <ShortcutActivator, Intent>{
      cmd(LogicalKeyboardKey.keyN): const PrismNewChatIntent(),
      cmd(LogicalKeyboardKey.keyT): const PrismNewTabIntent(),
      cmd(LogicalKeyboardKey.keyW): const PrismCloseTabIntent(),
      cmd(LogicalKeyboardKey.comma): const PrismSettingsIntent(),
      cmd(LogicalKeyboardKey.keyE, shift: true): const PrismExportChatIntent(),
      cmd(LogicalKeyboardKey.period): const PrismCommandCenterIntent(),
      cmd(LogicalKeyboardKey.equal): const PrismZoomInIntent(),
      cmd(LogicalKeyboardKey.equal, shift: true): const PrismZoomInIntent(),
      cmd(LogicalKeyboardKey.minus): const PrismZoomOutIntent(),
      cmd(LogicalKeyboardKey.digit0): const PrismActualSizeIntent(),
      PrismShortcutKeys.toggleSidebarFor(isMac):
          const PrismToggleSidebarIntent(),
      cmd(LogicalKeyboardKey.semicolon): const PrismCompactWindowIntent(),
      cmd(LogicalKeyboardKey.keyL): const PrismFocusComposerIntent(),
      cmd(LogicalKeyboardKey.keyF): const PrismFocusSearchIntent(),
      // The pre-existing Ctrl+F duplicate: on macOS it is a second chord; off
      // macOS Command already *is* Ctrl, so binding it again would overwrite
      // ⌘F → Ctrl+F with a plain Control+F (no Meta) and break ⌘F there.
      if (isMac)
        const SingleActivator(LogicalKeyboardKey.keyF, control: true):
            const PrismFocusSearchIntent(),
      cmd(LogicalKeyboardKey.keyK): const PrismFocusCommandSearchIntent(),
      PrismShortcutKeys.closeOverlay: const PrismCloseOverlayIntent(),
      // ⌘/Ctrl+1 … ⌘/Ctrl+9 — a Map has no stable order, so the numbered
      // chords are built from one loop and each intent carries its tab index.
      for (var number = 1; number <= 9; number++)
        PrismShortcutKeys.selectTabFor(number, isMac: isMac)!:
            PrismSelectTabIntent(number - 1),
      cmd(LogicalKeyboardKey.enter): const PrismApproveIntent(),
      cmd(LogicalKeyboardKey.backspace, shift: true): const PrismDenyIntent(),
    };
  }

  static final Map<ShortcutActivator, Intent> _defaultBindings = bindingsFor(
    Platform.isMacOS,
  );

  /// The default key bindings (without platform-specific exclusions).
  /// Tests use this to verify menu/shortcut consistency.
  static Map<ShortcutActivator, Intent> get bindings => _defaultBindings;

  Map<ShortcutActivator, Intent> get _bindings {
    late Map<ShortcutActivator, Intent> bindings;
    if (excludeSettingsShortcut || !closeTabEnabled) {
      bindings = Map<ShortcutActivator, Intent>.from(_defaultBindings);
    } else {
      return _defaultBindings;
    }
    if (excludeSettingsShortcut) {
      bindings.remove(PrismShortcutKeys.settings);
    }
    if (!closeTabEnabled) {
      // Removed from a copy: the shared [_defaultBindings] map must keep the
      // chord for hosts that still have several tabs.
      bindings.remove(PrismShortcutKeys.closeTab);
    }
    return bindings;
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
          PrismNewTabIntent: CallbackAction<PrismNewTabIntent>(
            onInvoke: (_) {
              (actions.newTab ?? actions.newChat)();
              return null;
            },
          ),
          PrismCloseTabIntent: CallbackAction<PrismCloseTabIntent>(
            onInvoke: (_) {
              // The host's closeTab refuses the last tab; the chord is simply
              // not bound in that state, so this normally has a tab to close.
              actions.closeTab?.call();
              return null;
            },
          ),
          PrismSettingsIntent: CallbackAction<PrismSettingsIntent>(
            onInvoke: (_) {
              actions.openSettings();
              return null;
            },
          ),
          PrismSelectTabIntent: CallbackAction<PrismSelectTabIntent>(
            onInvoke: (intent) {
              // No tab at that number: the chord does nothing, and it is still
              // consumed so it cannot fall through to a text field.
              actions.selectTab?.call(intent.index);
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
