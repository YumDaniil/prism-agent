import 'dart:convert';
import 'dart:io';

import 'appearance.dart';
import 'chat_layout.dart';

/// The client's own memory of the last chosen Prism Core mode.
///
/// The reference keeps its default mode in `UserDefaults`
/// (`App.swift:446–447`, key `prism.defaultMode`) and every new chat starts
/// there. The Flutter client has no preferences plugin, so the same value is a
/// two-key JSON file in a stable per-user directory — outside the checkout, so
/// a rebuild of the runtime profile does not reset it.
///
/// A missing, unreadable or malformed file reads as `null`: a first launch and
/// a corrupted file behave the same, and neither blocks startup.
class PrismModeStore {
  PrismModeStore({required this.file});

  final File file;

  static const String _modeKey = 'default_mode';
  static const String _languageKey = 'language';
  static const String _interfaceScaleKey = 'interface_scale';
  static const String _chatLayoutKey = 'chat_layout';
  static const String _refreshSessionsKey = 'refresh_sessions_on_launch';
  static const String _showSidebarOnLaunchKey = 'show_sidebar_on_launch';
  static const String _defaultChatReasoningKey = 'default_chat_reasoning';
  static const String _settingsPresetsKey = 'settings_presets';
  static const String _modeDefaultModelsKey = 'mode_default_models';
  static const String _toolCapabilitySelectionKey = 'tool_capability_selection';
  static const String _autoApproveAllKey = 'auto_approve_all';
  static const String _autoApproveIrreversibleKey = 'auto_approve_irreversible';
  static const String _appearanceModeKey = 'appearance_mode';
  static const String _accentHexKey = 'accent_hex';
  static const String _compactWindowKey = 'compact_window';
  static const String _composerMaxLinesKey = 'composer_max_lines';
  static const String _controlStyleKey = 'control_style';
  static const String _showPrismCoreKey = 'show_prism_core_section';
  static const String _globalHotKeyEnabledKey = 'global_hotkey_enabled';
  static const String _globalHotKeySpecKey = 'global_hotkey_spec';

  /// `<app support>/Prism Agent/client-state.json` per platform.
  factory PrismModeStore.standard() {
    return PrismModeStore(
      file: File('${_standardDirectory()}/client-state.json'),
    );
  }

  static String _standardDirectory() {
    final env = Platform.environment;
    final home = env['HOME'] ?? '';
    if (Platform.isMacOS) {
      return '$home/Library/Application Support/Prism Agent';
    }
    if (Platform.isWindows) {
      final appData = env['APPDATA'];
      if (appData != null && appData.isNotEmpty) {
        return '$appData\\Prism Agent';
      }
      return '$home\\AppData\\Roaming\\Prism Agent';
    }
    final config = env['XDG_CONFIG_HOME'];
    if (config != null && config.isNotEmpty) {
      return '$config/prism-agent';
    }
    return '$home/.config/prism-agent';
  }

  /// The remembered mode id, or null when nothing valid was ever saved.
  Future<String?> read() async {
    final decoded = await _readMap();
    final value = decoded[_modeKey]?.toString().trim() ?? '';
    return value.isEmpty ? null : value;
  }

  /// The remembered interface language (`ru` / `en`), or null on a first run.
  Future<String?> readLanguage() async {
    final decoded = await _readMap();
    final value = decoded[_languageKey]?.toString().trim().toLowerCase() ?? '';
    return value == 'ru' || value == 'en' ? value : null;
  }

  /// The remembered interface zoom (0.8…1.5), or null when never saved.
  ///
  /// Anything outside the supported range is treated as missing, exactly like
  /// the reference's `PrismInterfaceScale.normalized` fallback: a corrupted
  /// file must not produce a 900 % interface.
  Future<double?> readInterfaceScale() async {
    final decoded = await _readMap();
    final value = decoded[_interfaceScaleKey];
    if (value is! num) {
      return null;
    }
    final scale = value.toDouble();
    if (scale.isNaN || scale < 0.79 || scale > 1.51) {
      return null;
    }
    return scale;
  }

  /// The remembered chat view (`chat` / `expanded`), or null on a first run.
  ///
  /// Only the two strings the reference writes are accepted; anything else is
  /// treated as missing so a corrupted file cannot pick a third layout.
  Future<PrismChatLayout?> readChatLayout() async {
    final decoded = await _readMap();
    final value = decoded[_chatLayoutKey]?.toString().trim() ?? '';
    if (value != PrismChatLayout.chat.storageValue &&
        value != PrismChatLayout.expanded.storageValue) {
      return null;
    }
    return PrismChatLayout.fromStorage(value);
  }

  /// Synchronously reads the remembered chat view from the state file, used to
  /// restore the layout before the first frame (async restore would race with
  /// widget-test expectations).
  PrismChatLayout? readChatLayoutSync() {
    final decoded = _readMapSync();
    final value = decoded[_chatLayoutKey]?.toString().trim() ?? '';
    if (value != PrismChatLayout.chat.storageValue &&
        value != PrismChatLayout.expanded.storageValue) {
      return null;
    }
    return PrismChatLayout.fromStorage(value);
  }

  /// Whether the session list should be requested from Prism Gateway at
  /// startup. A missing or malformed value means the documented default: on.
  Future<bool?> readRefreshSessionsOnLaunch() async {
    final decoded = await _readMap();
    final value = decoded[_refreshSessionsKey];
    return value is bool ? value : null;
  }

  /// Whether the chat sidebar should be visible on the next launch. A missing
  /// or malformed value means the documented default: shown.
  Future<bool?> readShowSidebarOnLaunch() async {
    final decoded = await _readMap();
    final value = decoded[_showSidebarOnLaunchKey];
    return value is bool ? value : null;
  }

  /// The reasoning level new chats start with (`off` until the person picks
  /// another one), or null when nothing was ever saved.
  Future<String?> readDefaultChatReasoning() async {
    final decoded = await _readMap();
    final value = decoded[_defaultChatReasoningKey]?.toString().trim() ?? '';
    return value.isEmpty ? null : value;
  }

  /// The saved settings presets exactly as the settings window wrote them.
  /// Malformed rows are ignored by the caller; an empty or unreadable file
  /// reads as an empty list.
  Future<List<Map<String, dynamic>>> readSettingsPresets() async {
    final decoded = await _readMap();
    final raw = decoded[_settingsPresetsKey];
    if (raw is! List) {
      return const <Map<String, dynamic>>[];
    }
    return <Map<String, dynamic>>[
      for (final row in raw)
        if (row is Map) row.map((key, value) => MapEntry('$key', value)),
    ];
  }

  /// Startup preferences read synchronously once in the controller
  /// constructor. The file is a few hundred bytes, and reading it before
  /// `connect()` is what lets “не обновлять сессии” skip the very first
  /// `session.list` instead of racing it.
  ///
  /// The automatic-approval switches and the per-mode capability selection
  /// travel with the same snapshot so the settings screen can paint the saved
  /// state before the first handshake. Core keeps both only in process memory,
  /// so this file is the durable copy that is re-sent on connect.
  ({
    bool? refreshSessionsOnLaunch,
    bool? showSidebarOnLaunch,
    String? defaultChatReasoning,
    Map<String, List<String>> toolCapabilitySelection,
    ({bool enabled, bool irreversible})? autoApproveSettings,
    PrismAppearanceMode appearanceMode,
    String accentHex,
    bool compactWindow,
    int composerMaxLines,
    PrismControlStyle controlStyle,
    bool showPrismCoreSection,
  })
  readStartupPreferencesSync() {
    final decoded = _readMapSync();
    final refresh = decoded[_refreshSessionsKey];
    final showSidebar = decoded[_showSidebarOnLaunchKey];
    final reasoning =
        decoded[_defaultChatReasoningKey]?.toString().trim() ?? '';
    final composerLines = decoded[_composerMaxLinesKey];
    return (
      refreshSessionsOnLaunch: refresh is bool ? refresh : null,
      showSidebarOnLaunch: showSidebar is bool ? showSidebar : null,
      defaultChatReasoning: reasoning.isEmpty ? null : reasoning,
      toolCapabilitySelection: _parseCapabilitySelection(
        decoded[_toolCapabilitySelectionKey],
      ),
      autoApproveSettings: _parseAutoApproveSettings(decoded),
      appearanceMode: PrismAppearanceMode.fromStorage(
        decoded[_appearanceModeKey],
      ),
      accentHex:
          PrismAccentPalette.normalize(
            decoded[_accentHexKey]?.toString() ?? '',
          ) ??
          PrismAccentPalette.neutralHex,
      compactWindow: decoded[_compactWindowKey] == true,
      composerMaxLines:
          composerLines is int && composerLines >= 1 && composerLines <= 4
          ? composerLines
          : 4,
      controlStyle: PrismControlStyle.fromStorage(decoded[_controlStyleKey]),
      showPrismCoreSection: decoded[_showPrismCoreKey] != false,
    );
  }

  /// Replaces the per-mode selection as one atomic field. Modes whose set was
  /// reset are absent, and an empty map clears the key entirely.
  void writeToolCapabilitySelectionSync(
    Map<String, List<String>> capabilities,
  ) {
    final cleaned = <String, List<String>>{};
    for (final entry in capabilities.entries) {
      final mode = entry.key.trim();
      final values =
          entry.value
              .map((value) => value.trim())
              .where((value) => value.isNotEmpty)
              .toSet()
              .toList()
            ..sort();
      if (mode.isNotEmpty && values.isNotEmpty) {
        cleaned[mode] = values;
      }
    }
    final data = _readMapSync();
    data[_toolCapabilitySelectionKey] = cleaned;
    _writeFieldSync(data);
  }

  /// Saves both switches atomically. They are re-sent to Core on the next
  /// handshake because Core keeps them only in process memory.
  ///
  /// A settings switch must not wait on the event loop to persist a few dozen
  /// bytes: Flutter's widget tests run in a fake-async zone where real file
  /// futures never complete, and in the app the write is short enough that a
  /// blocking atomic rename is cheaper than an unawaited write racing shutdown.
  void writeAutoApproveSettingsSync({
    required bool enabled,
    required bool irreversible,
  }) {
    final data = _readMapSync();
    data[_autoApproveAllKey] = enabled;
    data[_autoApproveIrreversibleKey] = irreversible;
    _writeFieldSync(data);
  }

  /// Persists every appearance choice in one atomic write.
  ///
  /// Theme, accent, compact window, composer limit, control style and the
  /// Prism Core section switch all apply at once; a crash can therefore never
  /// leave a light theme paired with the previous accent. The write is
  /// synchronous for the same reason the approval switches are: a settings
  /// toggle must be durable before the next frame, and the file is tiny.
  void writeAppearanceSettingsSync({
    required PrismAppearanceMode mode,
    required String accentHex,
    required bool compactWindow,
    required int composerMaxLines,
    required PrismControlStyle controlStyle,
    required bool showPrismCoreSection,
  }) {
    final data = _readMapSync();
    data[_appearanceModeKey] = mode.storageValue;
    data[_accentHexKey] =
        PrismAccentPalette.normalize(accentHex) ??
        PrismAccentPalette.neutralHex;
    data[_compactWindowKey] = compactWindow;
    data[_composerMaxLinesKey] = composerMaxLines.clamp(1, 4);
    data[_controlStyleKey] = controlStyle.storageValue;
    data[_showPrismCoreKey] = showPrismCoreSection;
    _writeFieldSync(data);
  }

  void _writeFieldSync(Map<String, dynamic> data) {
    data['saved_at'] = DateTime.now().toIso8601String();
    file.parent.createSync(recursive: true);
    final temporary = File('${file.path}.tmp');
    temporary.writeAsStringSync(jsonEncode(data), flush: true);
    temporary.renameSync(file.path);
  }

  /// The global shortcut as the client remembers it.
  ///
  /// A missing flag means the documented default (on, ⌥⌘P). A malformed spec
  /// is returned as-is; the hotkey controller falls back to the default after
  /// parsing it, so a corrupted file cannot register nonsense.
  ({bool enabled, String? spec}) readGlobalHotKeySync() {
    final decoded = _readMapSync();
    final enabled = decoded[_globalHotKeyEnabledKey];
    final spec = decoded[_globalHotKeySpecKey]?.toString().trim() ?? '';
    return (
      enabled: enabled is bool ? enabled : true,
      spec: spec.isEmpty ? null : spec,
    );
  }

  /// Saves the switch and the chord in one atomic write, so a crash cannot
  /// leave an enabled flag pointing at the previous chord.
  void writeGlobalHotKeySync({required bool enabled, required String spec}) {
    final data = _readMapSync();
    data[_globalHotKeyEnabledKey] = enabled;
    data[_globalHotKeySpecKey] = spec;
    _writeFieldSync(data);
  }

  Map<String, List<String>> _parseCapabilitySelection(Object? raw) {
    if (raw is! Map) {
      return const <String, List<String>>{};
    }
    final result = <String, List<String>>{};
    for (final entry in raw.entries) {
      final mode = entry.key.toString().trim();
      final values = entry.value;
      if (mode.isEmpty || values is! List) {
        continue;
      }
      final ids = <String>{
        for (final value in values)
          if (value.toString().trim().isNotEmpty) value.toString().trim(),
      };
      if (ids.isNotEmpty) {
        result[mode] = ids.toList()..sort();
      }
    }
    return result;
  }

  ({bool enabled, bool irreversible})? _parseAutoApproveSettings(
    Map<String, dynamic> decoded,
  ) {
    if (!decoded.containsKey(_autoApproveAllKey) &&
        !decoded.containsKey(_autoApproveIrreversibleKey)) {
      return null;
    }
    final enabled = decoded[_autoApproveAllKey] == true;
    return (
      enabled: enabled,
      // An armed second switch without the master is not a permission: Core
      // ignores it there. Dropping it on read keeps the next handshake from
      // re-sending a flag the person never sees in the UI.
      irreversible: enabled && decoded[_autoApproveIrreversibleKey] == true,
    );
  }

  Map<String, dynamic> _readMapSync() {
    try {
      if (!file.existsSync()) {
        return <String, dynamic>{};
      }
      final decoded = jsonDecode(file.readAsStringSync());
      return decoded is Map
          ? decoded.map((key, value) => MapEntry('$key', value))
          : <String, dynamic>{};
    } on FileSystemException {
      return <String, dynamic>{};
    } on FormatException {
      return <String, dynamic>{};
    }
  }

  /// Reads the state file. The read itself is synchronous: the file is a few
  /// hundred bytes, and a real IO future never completes inside a fake-async
  /// widget test, so the async form silently answered with an empty map there
  /// while the synchronous form read the real values (0.1.10.60).
  Future<Map<String, dynamic>> _readMap() async => _readMapSync();

  /// Writes [modeId] atomically: a crash mid-write leaves the previous value,
  /// never a half-written file that would read as "no mode".
  Future<void> write(String modeId) async {
    final id = modeId.trim();
    if (id.isEmpty) {
      return;
    }
    await _writeField(_modeKey, id);
  }

  /// Remembers the client-side interface language without disturbing the
  /// remembered mode in the same file.
  Future<void> writeLanguage(String language) async {
    writeLanguageSync(language);
  }

  /// The synchronous form of [writeLanguage]. Every field now reads the file
  /// immediately before its atomic rename, so concurrent saves cannot drop one
  /// another (0.1.10.60).
  void writeLanguageSync(String language) {
    final value = language.trim().toLowerCase();
    if (value != 'ru' && value != 'en') {
      return;
    }
    final data = _readMapSync();
    data[_languageKey] = value;
    _writeFieldSync(data);
  }

  /// Remembers the interface zoom, rounded to the same 10 % grid the View menu
  /// steps through.
  Future<void> writeInterfaceScale(double scale) async {
    writeInterfaceScaleSync(scale);
  }

  /// The synchronous form of [writeInterfaceScale].
  ///
  /// The zoom is written by the View menu and by «Внешний вид» while other
  /// appearance fields may be saving; an async read-modify-write would let the
  /// later rename of a stale copy drop it (0.1.10.60).
  void writeInterfaceScaleSync(double scale) {
    if (scale.isNaN || scale.isInfinite) {
      return;
    }
    final value = double.parse(scale.toStringAsFixed(2));
    final data = _readMapSync();
    data[_interfaceScaleKey] = value;
    _writeFieldSync(data);
  }

  /// Remembers the chat view without disturbing the mode, language or zoom in
  /// the same file.
  Future<void> writeChatLayout(PrismChatLayout layout) async {
    writeChatLayoutSync(layout);
  }

  /// Remembers the chat view synchronously, in the same atomic write style as
  /// the other appearance fields.
  ///
  /// 0.1.10.60: the async write read a copy of the file first and wrote it
  /// back later. A chat-view tap could therefore land between an appearance
  /// save's read and rename and be overwritten by that older copy — the
  /// choice looked applied and vanished on the next launch.
  void writeChatLayoutSync(PrismChatLayout layout) {
    final data = _readMapSync();
    data[_chatLayoutKey] = layout.storageValue;
    _writeFieldSync(data);
  }

  /// Remembers whether startup should request the session list.
  Future<void> writeRefreshSessionsOnLaunch(bool enabled) async {
    final data = _readMapSync();
    data[_refreshSessionsKey] = enabled;
    _writeFieldSync(data);
  }

  /// Remembers whether the chat sidebar opens with the window.
  Future<void> writeShowSidebarOnLaunch(bool visible) async {
    final data = _readMapSync();
    data[_showSidebarOnLaunchKey] = visible;
    _writeFieldSync(data);
  }

  /// Remembers the reasoning level new chats start with.
  Future<void> writeDefaultChatReasoning(String level) async {
    final value = level.trim().toLowerCase();
    if (value.isEmpty) {
      return;
    }
    final data = _readMapSync();
    data[_defaultChatReasoningKey] = value;
    _writeFieldSync(data);
  }

  /// Replaces the preset list as one atomic field, so a preset save can never
  /// leave a half-written list behind.
  Future<void> writeSettingsPresets(List<Map<String, dynamic>> presets) async {
    final data = _readMapSync();
    data[_settingsPresetsKey] = presets;
    _writeFieldSync(data);
  }

  /// The client-owned per-mode default models, used only when this core does
  /// not register `prism.mode.default_model.get/set`. Malformed rows are
  /// dropped by the parser, never trusted as an id.
  Future<Map<String, dynamic>> readModeDefaultModels() async {
    final decoded = await _readMap();
    final raw = decoded[_modeDefaultModelsKey];
    if (raw is! Map) {
      return const <String, dynamic>{};
    }
    return raw.map((key, value) => MapEntry('$key', value));
  }

  /// Replaces the client-owned per-mode map as one atomic field, so a crash
  /// mid-write leaves the previous map rather than a half-written one.
  Future<void> writeModeDefaultModels(Map<String, Object?> models) async {
    final data = _readMapSync();
    data[_modeDefaultModelsKey] = models;
    _writeFieldSync(data);
  }

  /// One field, read and written in the same synchronous turn.
  ///
  /// `await _readMap()` suspended here, so two concurrent saves (appearance,
  /// chat view, zoom) each wrote back a copy read before the other's rename;
  /// the last rename silently dropped the other field.
  Future<void> _writeField(String key, Object value) async {
    final data = _readMapSync();
    data[key] = value;
    _writeFieldSync(data);
  }
}
