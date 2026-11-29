import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'core/app_info.dart';
import 'core/appearance.dart';
import 'core/chat_controller.dart';
import 'core/gateway_client.dart';
import 'core/mode_store.dart';
import 'i18n/prism_i18n.dart';
import 'ui/chat_screen.dart';
import 'ui/core_picker_screen.dart';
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

  /// Non-null when `GatewayConfig.autodetect` found no core: the app then
  /// shows [PrismCorePickerScreen] instead of a workspace that cannot work.
  String? _configurationError;

  /// Where a hand-picked core folder is remembered; defaults to the file the
  /// rest of the client preferences live in.
  late final PrismCorePathStore _corePathStore;

  late final PrismModeStore _modeStore;

  @override
  void initState() {
    super.initState();
    _ownsController = widget.controller == null;
    _modeStore = widget.modeStore ?? PrismModeStore.standard();
    _corePathStore = PrismCorePathStore(_modeStore.file);
    final gateway = _buildGateway();
    _controller =
        widget.controller ??
        ChatController(
          gateway: gateway ?? _MissingCoreGateway(),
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
    if (gateway == null && _ownsController) {
      // `connect()` clears the previous error before it retries, so a gateway
      // that has no core to reach would erase the explanation and show the
      // generic "no connection". Record it into the controller instead.
      _controller.reportConfigurationError(_configurationError!);
    }
  }

  /// Builds the core client, or `null` when no core folder can be found (see
  /// [_configurationError]). The chosen path is stored, then read back first
  /// on the next launch, ahead of the automatic search.
  GatewayConnection? _buildGateway() {
    final saved = _corePathStore;
    try {
      return GatewayClient(
        config: GatewayConfig.autodetect(
          savedCoreRoot: saved.readRoot(),
          savedCorePython: saved.readPython(),
          savedCoreIsLeaf: saved.readLeaf(),
        ),
      );
    } on GatewayConfigurationException catch (error) {
      _configurationError = error.message;
      return null;
    }
  }

  void _connectWithCore(GatewayConfig config) {
    final previous = _ownsController ? _controller.gateway : null;
    final gateway = GatewayClient(config: config);
    final controller = ChatController(gateway: gateway, modeStore: _modeStore);
    setState(() {
      _configurationError = null;
      _controller = controller;
    });
    unawaited(previous?.close());
    unawaited(controller.hotKey.start());
    unawaited(controller.connect());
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
            home: _configurationError != null
                ? PrismCorePickerScreen(
                    errorMessage: _configurationError!,
                    pathStore: _corePathStore,
                    onConnect: _connectWithCore,
                  )
                : ChatScreen(controller: _controller, showAppMenu: true),
          ),
        ),
      ),
    );
  }
}

/// A placeholder for the controller that is built while no core exists. The
/// app never shows that controller's workspace (the picker screen is up), so
/// this only keeps construction total; the real client replaces it as soon as
/// a folder is chosen.
class _MissingCoreGateway implements GatewayConnection {
  @override
  GatewayState get state => GatewayState.disconnected;

  @override
  String? get lastError => GatewayConfig.missingPythonMessage;

  @override
  Stream<GatewayState> get states => const Stream<GatewayState>.empty();

  @override
  Stream<GatewayEvent> get events => const Stream<GatewayEvent>.empty();

  @override
  Stream<String> get logs => const Stream<String>.empty();

  @override
  bool get isReady => false;

  @override
  String get logPath => '';

  @override
  String get endpoint => '';

  @override
  Future<void> connect() async {}

  @override
  Future<Map<String, dynamic>> call(
    String method, [
    Map<String, dynamic> params = const <String, dynamic>{},
  ]) async => throw StateError(GatewayConfig.missingPythonMessage);

  @override
  bool respond(String requestId, Map<String, dynamic> result) => false;

  @override
  Future<void> close() async {}
}
