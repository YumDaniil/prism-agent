import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import '../core/app_info.dart';
import '../i18n/prism_i18n.dart';
import '../core/chat_export.dart';
import 'prism_shortcuts.dart';
import 'swiftui/prism_colors.dart';
import 'swiftui/prism_text.dart';

/// Callbacks the macOS main menu is allowed to run.
///
/// Only actions the client can really perform are listed: there is no placeholder
/// item, so a menu entry and a working code path are the same thing.
class PrismAppMenuActions {
  const PrismAppMenuActions({
    required this.openAbout,
    required this.openSettings,
    required this.newChat,
    this.newTab,
    required this.openCommandCenter,
    required this.openTraining,
    required this.exportChat,
    this.exportChatAs,
    required this.copySelection,
    required this.paste,
    required this.selectAll,
    required this.zoomIn,
    required this.zoomOut,
    required this.actualSize,
    required this.toggleSidebar,
    required this.focusComposer,
    required this.sidebarVisible,
    required this.closeWindow,
    this.closeTab,
    this.hasMultipleTabs = false,
    required this.openFeedback,
  });

  final VoidCallback openAbout;
  final VoidCallback openSettings;
  final VoidCallback newChat;

  /// ⌘T. Null in hosts that do not model tabs.
  final VoidCallback? newTab;
  final VoidCallback openCommandCenter;
  final VoidCallback openTraining;
  final VoidCallback exportChat;

  /// Writes the same chat in another format. Absent on hosts/tests that only
  /// exercise the Markdown command, so the two extra items are not drawn then.
  final void Function(ChatExportFormat format)? exportChatAs;

  final VoidCallback copySelection;
  final VoidCallback paste;
  final VoidCallback selectAll;

  /// View menu. [sidebarVisible] picks «Показать» or «Скрыть» for the same
  /// toggle, exactly like the reference's label follows the state.
  final VoidCallback zoomIn;
  final VoidCallback zoomOut;
  final VoidCallback actualSize;
  final VoidCallback toggleSidebar;
  final VoidCallback focusComposer;
  final bool sidebarVisible;

  /// Window and Help menu. macOS answers both through AppKit
  /// (`performClose:`, `NSWorkspace`); Linux answers them through the GTK
  /// runner and Windows through the Win32 runner, both on the same
  /// `prism/system` channel (`closeWindow`, `openFeedbackEmail`), so every
  /// item drawn for Windows has a working handler.
  final VoidCallback closeWindow;

  /// ⌘W in the Window menu. Closing a tab and closing the window are one
  /// AppKit accelerator, so the item is labelled and wired from the tab count:
  /// several tabs → «Закрыть вкладку» + [closeTab]; one tab → «Закрыть окно» +
  /// [closeWindow]. The last tab can never be closed this way.
  final VoidCallback? closeTab;
  final bool hasMultipleTabs;
  final VoidCallback openFeedback;
}

/// What [buildPrismAppMenus] may draw: a platform menu bar needs macOS,
/// Linux or Windows. The Windows runner answers `prism/system` too
/// (`prism_native_platform.cpp`), so the Window and Help items work there;
/// only the AppKit-provided entries (hide, quit, zoom) stay absent, which
/// [buildPrismAppMenus] already guards with `PlatformProvidedMenuItem`.
bool prismMenuSupportedFor(String platform) =>
    platform == 'macos' || platform == 'linux' || platform == 'windows';

/// The current host, read once so the rule is testable for every platform on
/// one machine.
String get _currentMenuPlatform => Platform.isLinux
    ? 'linux'
    : (Platform.isMacOS ? 'macos' : Platform.operatingSystem);

/// Top-level menus, in AppKit order.
///
/// `hide`/`quit` are the AppKit-provided items: a Flutter callback cannot hide
/// or terminate the process, so they are copied from the running MainMenu.
/// They are omitted on hosts where AppKit does not provide them.
List<PlatformMenuItem> buildPrismAppMenus(
  PrismAppMenuActions actions, {
  bool includePlatformItems = true,
  bool includeShortcuts = true,
}) {
  // ⌘ Command → Ctrl, ⌥ Option → Alt off macOS (see `prism_shortcuts.dart`).
  // On macOS every chord below is exactly the ⌘ one it always was.
  final isMac = Platform.isMacOS;
  SingleActivator cmd(LogicalKeyboardKey key) =>
      PrismShortcutKeys.commandFor(key, isMac: isMac);
  final appItems = <PlatformMenuItem>[
    PlatformMenuItem(
      label: tr('app.menu.about'),
      onSelected: actions.openAbout,
    ),
    PlatformMenuItemGroup(
      members: <PlatformMenuItem>[
        PlatformMenuItem(
          label: tr('app.menu.settings'),
          shortcut: includeShortcuts ? PrismShortcutKeys.settings : null,
          onSelected: actions.openSettings,
        ),
      ],
    ),
  ];

  final systemItems = <PlatformMenuItem>[
    if (includePlatformItems &&
        PlatformProvidedMenuItem.hasMenu(PlatformProvidedMenuItemType.hide))
      const PlatformProvidedMenuItem(type: PlatformProvidedMenuItemType.hide),
    if (includePlatformItems &&
        PlatformProvidedMenuItem.hasMenu(PlatformProvidedMenuItemType.quit))
      const PlatformProvidedMenuItem(type: PlatformProvidedMenuItemType.quit),
  ];
  if (systemItems.isNotEmpty) {
    appItems.add(PlatformMenuItemGroup(members: systemItems));
  }

  PlatformMenuItem? systemItem(PlatformProvidedMenuItemType type) {
    if (!includePlatformItems || !PlatformProvidedMenuItem.hasMenu(type)) {
      return null;
    }
    return PlatformProvidedMenuItem(type: type);
  }

  final minimize = systemItem(PlatformProvidedMenuItemType.minimizeWindow);
  // One ⌘W, two meanings — and never both menu items claiming it at once.
  // AppKit lets the first registered item win, so the window's own «Закрыть
  // окно» keeps its accelerator only while the tab cannot be closed (one tab,
  // or a workspace overlay owner). Several tabs → the tab item owns it.
  final closeTabActive = actions.closeTab != null && actions.hasMultipleTabs;
  final closeWindowShortcut = !closeTabActive;
  final zoomWindow = systemItem(PlatformProvidedMenuItemType.zoomWindow);
  final fullScreen = systemItem(PlatformProvidedMenuItemType.toggleFullScreen);
  final arrangeFront = systemItem(
    PlatformProvidedMenuItemType.arrangeWindowsInFront,
  );

  return <PlatformMenuItem>[
    PlatformMenu(label: PrismAppInfo.appName, menus: appItems),
    PlatformMenu(
      label: tr('app.menu.file'),
      menus: <PlatformMenuItem>[
        PlatformMenuItem(
          label: tr('app.menu.new_chat'),
          shortcut: includeShortcuts ? PrismShortcutKeys.newChat : null,
          onSelected: actions.newChat,
        ),
        if (actions.newTab != null)
          PlatformMenuItem(
            label: tr('app.menu.new_tab'),
            shortcut: includeShortcuts ? PrismShortcutKeys.newTab : null,
            onSelected: actions.newTab,
          ),
        PlatformMenuItemGroup(
          members: <PlatformMenuItem>[
            PlatformMenuItem(
              label: tr('app.menu.export_chat'),
              shortcut: includeShortcuts ? PrismShortcutKeys.exportChat : null,
              onSelected: actions.exportChat,
            ),
            if (actions.exportChatAs != null) ...<PlatformMenuItem>[
              PlatformMenuItem(
                label: tr('app.menu.export_txt'),
                onSelected: () => actions.exportChatAs!(ChatExportFormat.txt),
              ),
              PlatformMenuItem(
                label: tr('app.menu.export_json'),
                onSelected: () => actions.exportChatAs!(ChatExportFormat.json),
              ),
            ],
          ],
        ),
      ],
    ),
    PlatformMenu(
      label: tr('app.menu.edit'),
      menus: <PlatformMenuItem>[
        PlatformMenuItem(
          label: tr('app.menu.copy'),
          shortcut: includeShortcuts ? cmd(LogicalKeyboardKey.keyC) : null,
          onSelected: actions.copySelection,
        ),
        PlatformMenuItem(
          label: tr('app.menu.paste'),
          shortcut: includeShortcuts ? cmd(LogicalKeyboardKey.keyV) : null,
          onSelected: actions.paste,
        ),
        PlatformMenuItem(
          label: tr('app.menu.select_all'),
          shortcut: includeShortcuts ? cmd(LogicalKeyboardKey.keyA) : null,
          onSelected: actions.selectAll,
        ),
      ],
    ),
    PlatformMenu(
      label: tr('app.menu.view'),
      menus: <PlatformMenuItem>[
        // Zoom lives only in «Внешний вид» now; two homes for the same value
        // were the defect this section fixes. Keyboard shortcuts stay.
        PlatformMenuItemGroup(
          members: <PlatformMenuItem>[
            PlatformMenuItem(
              label: actions.sidebarVisible
                  ? tr('app.menu.hide_sidebar')
                  : tr('app.menu.show_sidebar'),
              shortcut: includeShortcuts
                  ? PrismShortcutKeys.toggleSidebar
                  : null,
              onSelected: actions.toggleSidebar,
            ),
            PlatformMenuItem(
              label: tr('app.menu.focus_composer'),
              shortcut: includeShortcuts
                  ? PrismShortcutKeys.focusComposer
                  : null,
              onSelected: actions.focusComposer,
            ),
          ],
        ),
      ],
    ),
    PlatformMenu(
      label: 'Prism',
      menus: <PlatformMenuItem>[
        PlatformMenuItem(
          // ⌘, belongs to the App menu item above; a second item advertising
          // the same accelerator made AppKit choose between two identical
          // chords. The Prism menu entry stays clickable, without a duplicate.
          label: tr('app.menu.settings'),
          onSelected: actions.openSettings,
        ),
        PlatformMenuItem(
          label: tr('app.menu.command_center'),
          shortcut: includeShortcuts ? PrismShortcutKeys.commandCenter : null,
          onSelected: actions.openCommandCenter,
        ),
        PlatformMenuItemGroup(
          members: <PlatformMenuItem>[
            PlatformMenuItem(
              label: tr('app.menu.training'),
              onSelected: actions.openTraining,
            ),
          ],
        ),
      ],
    ),
    PlatformMenu(
      label: tr('app.menu.window'),
      menus: <PlatformMenuItem>[
        ?minimize,
        PlatformMenuItem(
          label: tr('app.menu.close_window'),
          shortcut: includeShortcuts && closeWindowShortcut
              ? cmd(LogicalKeyboardKey.keyW)
              : null,
          onSelected: actions.closeWindow,
        ),
        if (actions.closeTab != null)
          PlatformMenuItem(
            // §П1: the same ⌘W. With several tabs open the person means «this
            // tab»; the last tab cannot be closed this way, so that menu item
            // stays the window's own close and takes the accelerator back.
            label: actions.hasMultipleTabs
                ? tr('app.menu.close_tab')
                : tr('app.menu.close_window'),
            shortcut: includeShortcuts && closeTabActive
                ? PrismShortcutKeys.closeTab
                : null,
            onSelected: actions.hasMultipleTabs
                ? actions.closeTab
                : actions.closeWindow,
          ),
        if (zoomWindow != null || fullScreen != null)
          PlatformMenuItemGroup(
            members: <PlatformMenuItem>[?zoomWindow, ?fullScreen],
          ),
        if (arrangeFront != null)
          PlatformMenuItemGroup(members: <PlatformMenuItem>[arrangeFront]),
      ],
    ),
    PlatformMenu(
      label: tr('app.menu.help'),
      menus: <PlatformMenuItem>[
        PlatformMenuItem(
          label: tr(
            'app.menu.feedback',
            args: <String, Object?>{'email': PrismAppInfo.supportEmail},
          ),
          onSelected: actions.openFeedback,
        ),
        PlatformMenuItemGroup(
          members: <PlatformMenuItem>[
            PlatformMenuItem(
              label: tr('app.menu.about'),
              onSelected: actions.openAbout,
            ),
          ],
        ),
      ],
    ),
  ];
}

/// Installs the real macOS menu bar; elsewhere the child is untouched.
///
/// Widget tests that do not exercise the menu never see a platform channel,
/// because [ChatScreen.showAppMenu] keeps this widget out of the tree by
/// default.
class PrismAppMenuBar extends StatelessWidget {
  const PrismAppMenuBar({
    super.key,
    required this.actions,
    required this.child,
    this.shortcutCapture,
  });

  final PrismAppMenuActions actions;
  final Widget child;

  /// `true` while the shortcut recorder waits for a chord. The menu is rebuilt
  /// without accelerators, so AppKit never consumes ⌘N/⌘,/⌘. before Flutter
  /// sees them. Restoring is the same rebuild with the shortcuts back.
  final ValueListenable<bool>? shortcutCapture;

  @override
  Widget build(BuildContext context) {
    if (!prismMenuSupportedFor(_currentMenuPlatform)) {
      return child;
    }
    final capture = shortcutCapture;
    if (capture == null) {
      return PlatformMenuBar(menus: buildPrismAppMenus(actions), child: child);
    }
    return ValueListenableBuilder<bool>(
      valueListenable: capture,
      child: child,
      builder: (context, capturing, child) {
        return PlatformMenuBar(
          menus: buildPrismAppMenus(actions, includeShortcuts: !capturing),
          child: child!,
        );
      },
    );
  }
}

/// The real About sheet. Shows the version compiled into [PrismAppInfo] rather
/// than the bundle's short version, which pubspec cannot carry as four digits.
class PrismAboutDialog extends StatelessWidget {
  const PrismAboutDialog({super.key});

  @override
  Widget build(BuildContext context) {
    final accent = Theme.of(context).colorScheme.primary;
    return AlertDialog(
      key: const Key('about_dialog'),
      backgroundColor: PrismColors.surfaceRaised,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(10),
        side: BorderSide(color: PrismColors.line),
      ),
      title: Text(
        tr('app.menu.about'),
        style: prismTextStyle(
          size: 14,
          weight: FontWeight.w600,
          color: PrismColors.textStrong,
        ),
      ),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        spacing: 6,
        children: <Widget>[
          Text(
            PrismAppInfo.appName,
            style: prismTextStyle(
              size: 12,
              weight: FontWeight.w600,
              color: accent,
            ),
          ),
          Text(
            PrismAppInfo.displayVersion,
            key: const Key('about_dialog_version'),
            style: prismMonoStyle(fontSize: 10.5, color: PrismColors.muted),
          ),
          Text(
            tr('app.menu.footer', args: {'platform': PrismAppInfo.platform}),
            style: prismTextStyle(size: 10.5, color: PrismColors.muted),
          ),
        ],
      ),
      actions: <Widget>[
        TextButton(
          key: const Key('about_dialog_close'),
          onPressed: () => Navigator.of(context).pop(),
          child: Text(
            tr('common.close'),
            style: prismTextStyle(size: 10.5, color: accent),
          ),
        ),
      ],
    );
  }
}
