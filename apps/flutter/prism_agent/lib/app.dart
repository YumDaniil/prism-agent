import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'core/app_info.dart';
import 'core/appearance.dart';
import 'core/chat_controller.dart';
import 'core/gateway_client.dart';
import 'core/mode_store.dart';
import 'i18n/prism_i18n.dart';
import 'ui/chat_screen.dart';
import 'ui/prism_interface_scale.dart';
import 'ui/theme.dart';

/// Applies the language saved in the client state file before the first frame.
/// Called by `main`; tests call it with a temporary store to exercise restore.
Future<void> restoreSavedLanguage(PrismModeStore? store) async {
  final saved = await store?.readLanguage();
  PrismI18n.instance.setLanguage(PrismLanguage.fromCode(saved), notify: false);
}

/// Root widget. Tests inject a controller whose gateway is scripted; the real
/// app creates a process-backed client pointed at the current checkout.
class PrismAgentApp extends StatefulWidget {
  const PrismAgentApp({super.key, this.controller, this.modeStore});

  final ChatController? controller;
  final PrismModeStore? modeStore;

  @override
  State<PrismAgentApp> createState() => _PrismAgentAppState();
}

class _PrismAgentAppState extends State<PrismAgentApp> {
  late final ChatController _controller;
  late final bool _ownsController;

  @override
  void initState() {
    super.initState();
    _ownsController = widget.controller == null;
    _controller =
        widget.controller ??
        ChatController(
          gateway: GatewayClient(config: GatewayConfig.autodetect()),
          // The chosen mode and interface language survive a restart in the
          // client's own state file, not in the disposable gateway profile.
          modeStore: widget.modeStore,
        );
    // The runner needs a live Flutter binding before `prism/hotkey` can carry
    // a handler. Startup registration therefore lives here, after the app is
    // mounted, instead of in `ChatController` — whose unit tests run without a
    // binding and must never claim a system shortcut.
    if (_ownsController && widget.modeStore != null) {
      unawaited(_controller.hotKey.start());
    }
  }

  @override
  void dispose() {
    if (_ownsController) {
      _controller.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return PrismI18nScope(
      notifier: PrismI18n.instance,
      child: ListenableBuilder(
        listenable: PrismI18n.instance,
        builder: (context, _) => ListenableBuilder(
          listenable: _controller,
          builder: (context, _) => MaterialApp(
            title: PrismAppInfo.windowTitle,
            debugShowCheckedModeBanner: false,
            // Both tones are built from the same palette and accent; the
            // saved mode only chooses which one Flutter resolves. A change
            // rebuilds this MaterialApp, so the accent reaches every widget
            // without a restart.
            theme: buildPrismTheme(
              accent: _controller.accentColor,
              brightness: Brightness.light,
            ),
            darkTheme: buildPrismTheme(
              accent: _controller.accentColor,
              brightness: Brightness.dark,
            ),
            themeMode: _controller.appearanceMode.themeMode,
            builder: (context, child) {
              // `themeMode: system` is resolved by Flutter, so the active
              // palette has to follow the resolved brightness rather than the
              // last `buildPrismTheme` call (which would be the dark twin).
              PrismColors.use(PrismPalette.of(Theme.of(context).brightness));
              return PrismControlStyleScope(
                style: _controller.controlStyle,
                child: PrismInterfaceScaleView(
                  scale: _controller.interfaceScale,
                  child: child ?? const SizedBox.shrink(),
                ),
              );
            },
            home: ChatScreen(controller: _controller, showAppMenu: true),
          ),
        ),
      ),
    );
  }
}
