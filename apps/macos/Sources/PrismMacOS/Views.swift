import AppKit
import SwiftUI
import Darwin
import UniformTypeIdentifiers

enum PrismColors {
    static let background = PrismThemePalette.color(PrismThemePalette.background)
    static let chrome = PrismThemePalette.color(PrismThemePalette.chrome)
    static let sidebar = PrismThemePalette.color(PrismThemePalette.sidebar)
    static let surface = PrismThemePalette.color(PrismThemePalette.surface)
    static let surfaceRaised = PrismThemePalette.color(PrismThemePalette.surfaceRaised)
    static let composer = PrismThemePalette.color(PrismThemePalette.composerSurface)
    static let line = PrismThemePalette.color(PrismThemePalette.line)
    static let muted = PrismThemePalette.color(PrismThemePalette.muted)
    static let dim = PrismThemePalette.color(PrismThemePalette.dim)
    static let text = PrismThemePalette.color(PrismThemePalette.text)
    static let textStrong = PrismThemePalette.color(PrismThemePalette.textStrong)
    static let subtleFill = PrismThemePalette.color(PrismThemePalette.subtleFill)
}

/// Side insets of the conversation list.
///
/// The expanded layout used to hug the sidebar and the window edge at 16 pt,
/// which read as a different screen from the centered chat column. 24 pt keeps
/// a deliberate gutter on both sides while still filling the workspace.
enum PrismChatLayoutMetrics {
    static let expandedHorizontalPadding: CGFloat = 24
    static let compactHorizontalPadding: CGFloat = 16
    static let centeredHorizontalPadding: CGFloat = 30

    static func transcriptHorizontalPadding(
        for layout: PrismChatLayout,
        isCompactWindow: Bool
    ) -> CGFloat {
        switch layout {
        case .expanded:
            return expandedHorizontalPadding
        case .chat:
            return isCompactWindow ? compactHorizontalPadding : centeredHorizontalPadding
        }
    }
}


private struct PrismInterfaceScaleKey: EnvironmentKey {
    static let defaultValue = 1.0
}

extension EnvironmentValues {
    var prismInterfaceScale: Double {
        get { self[PrismInterfaceScaleKey.self] }
        set { self[PrismInterfaceScaleKey.self] = newValue }
    }
}

private struct PrismScaledFontModifier: ViewModifier {
    @Environment(\.prismInterfaceScale) private var scale
    let size: CGFloat
    let weight: Font.Weight
    let design: Font.Design

    func body(content: Content) -> some View {
        content.font(.system(size: PrismInterfaceScale.metric(size, at: scale), weight: weight, design: design))
    }
}

private struct PrismScaledPaddingModifier: ViewModifier {
    @Environment(\.prismInterfaceScale) private var scale
    let edges: Edge.Set
    let length: CGFloat?

    func body(content: Content) -> some View {
        content.padding(edges, PrismInterfaceScale.metric(length ?? 16, at: scale))
    }
}

private struct PrismScaledFixedFrameModifier: ViewModifier {
    @Environment(\.prismInterfaceScale) private var scale
    let width: CGFloat?
    let height: CGFloat?
    let alignment: Alignment

    private func scaled(_ value: CGFloat?) -> CGFloat? {
        guard let value, value.isFinite else { return value }
        return PrismInterfaceScale.metric(value, at: scale)
    }

    func body(content: Content) -> some View {
        content.frame(width: scaled(width), height: scaled(height), alignment: alignment)
    }
}

private struct PrismScaledFlexibleFrameModifier: ViewModifier {
    @Environment(\.prismInterfaceScale) private var scale
    let minWidth: CGFloat?
    let idealWidth: CGFloat?
    let maxWidth: CGFloat?
    let minHeight: CGFloat?
    let idealHeight: CGFloat?
    let maxHeight: CGFloat?
    let alignment: Alignment

    private func scaled(_ value: CGFloat?) -> CGFloat? {
        guard let value, value.isFinite else { return value }
        return PrismInterfaceScale.metric(value, at: scale)
    }

    func body(content: Content) -> some View {
        content.frame(
            minWidth: scaled(minWidth), idealWidth: scaled(idealWidth), maxWidth: scaled(maxWidth),
            minHeight: scaled(minHeight), idealHeight: scaled(idealHeight), maxHeight: scaled(maxHeight),
            alignment: alignment
        )
    }
}

struct PrismScaledHStack<Content: View>: View {
    @Environment(\.prismInterfaceScale) private var scale
    let alignment: VerticalAlignment
    let spacing: CGFloat?
    let content: Content

    init(alignment: VerticalAlignment = .center, spacing: CGFloat? = nil, @ViewBuilder content: () -> Content) {
        self.alignment = alignment
        self.spacing = spacing
        self.content = content()
    }

    var body: some View {
        HStack(alignment: alignment, spacing: spacing.map { PrismInterfaceScale.metric($0, at: scale) }) { content }
    }
}

struct PrismScaledVStack<Content: View>: View {
    @Environment(\.prismInterfaceScale) private var scale
    let alignment: HorizontalAlignment
    let spacing: CGFloat?
    let content: Content

    init(alignment: HorizontalAlignment = .center, spacing: CGFloat? = nil, @ViewBuilder content: () -> Content) {
        self.alignment = alignment
        self.spacing = spacing
        self.content = content()
    }

    var body: some View {
        VStack(alignment: alignment, spacing: spacing.map { PrismInterfaceScale.metric($0, at: scale) }) { content }
    }
}

private struct PrismScaledLazyVStack<Content: View>: View {
    @Environment(\.prismInterfaceScale) private var scale
    let alignment: HorizontalAlignment
    let spacing: CGFloat?
    let pinnedViews: PinnedScrollableViews
    let content: Content

    init(
        alignment: HorizontalAlignment = .center,
        spacing: CGFloat? = nil,
        pinnedViews: PinnedScrollableViews = [],
        @ViewBuilder content: () -> Content
    ) {
        self.alignment = alignment
        self.spacing = spacing
        self.pinnedViews = pinnedViews
        self.content = content()
    }

    var body: some View {
        LazyVStack(
            alignment: alignment,
            spacing: spacing.map { PrismInterfaceScale.metric($0, at: scale) },
            pinnedViews: pinnedViews
        ) { content }
    }
}

private struct PrismScaledLazyHStack<Content: View>: View {
    @Environment(\.prismInterfaceScale) private var scale
    let alignment: VerticalAlignment
    let spacing: CGFloat?
    let pinnedViews: PinnedScrollableViews
    let content: Content

    init(
        alignment: VerticalAlignment = .center,
        spacing: CGFloat? = nil,
        pinnedViews: PinnedScrollableViews = [],
        @ViewBuilder content: () -> Content
    ) {
        self.alignment = alignment
        self.spacing = spacing
        self.pinnedViews = pinnedViews
        self.content = content()
    }

    var body: some View {
        LazyHStack(
            alignment: alignment,
            spacing: spacing.map { PrismInterfaceScale.metric($0, at: scale) },
            pinnedViews: pinnedViews
        ) { content }
    }
}

struct PrismScaledSpacer: View {
    @Environment(\.prismInterfaceScale) private var scale
    let minLength: CGFloat?

    var body: some View {
        Spacer(minLength: minLength.map { PrismInterfaceScale.metric($0, at: scale) })
    }
}

extension View {
    func prismFont(size: CGFloat, weight: Font.Weight = .regular, design: Font.Design = .default) -> some View {
        modifier(PrismScaledFontModifier(size: size, weight: weight, design: design))
    }

    func prismPadding(_ edges: Edge.Set = .all, _ length: CGFloat? = nil) -> some View {
        modifier(PrismScaledPaddingModifier(edges: edges, length: length))
    }

    func prismPadding(_ length: CGFloat) -> some View {
        modifier(PrismScaledPaddingModifier(edges: .all, length: length))
    }

    func prismFrame(width: CGFloat? = nil, height: CGFloat? = nil, alignment: Alignment = .center) -> some View {
        modifier(PrismScaledFixedFrameModifier(width: width, height: height, alignment: alignment))
    }

    func prismFrame(
        minWidth: CGFloat? = nil, idealWidth: CGFloat? = nil, maxWidth: CGFloat? = nil,
        minHeight: CGFloat? = nil, idealHeight: CGFloat? = nil, maxHeight: CGFloat? = nil,
        alignment: Alignment = .center
    ) -> some View {
        modifier(PrismScaledFlexibleFrameModifier(
            minWidth: minWidth, idealWidth: idealWidth, maxWidth: maxWidth,
            minHeight: minHeight, idealHeight: idealHeight, maxHeight: maxHeight,
            alignment: alignment
        ))
    }

    func prismFrame(alignment: Alignment) -> some View {
        frame(alignment: alignment)
    }
}

struct ContentView: View {
    @ObservedObject var model: PrismAppModel
    /// Observed directly so the sidebar toggle unlocks the moment the tour ends.
    @ObservedObject private var onboarding: PrismOnboardingController
    /// Pins, recent files, compact mode and the global shortcut are UI state.
    @StateObject private var ui = PrismWorkspacePreferences()
    @StateObject private var appearance = PrismAppearanceStore()
    @ObservedObject private var updates = PrismUpdateCenter.shared
    @ObservedObject private var hotKeys = PrismGlobalHotKeyCenter.shared
    @State private var sidebarCollapsed = false
    @State private var sessionSearch = ""
    @State private var showModePicker = false
    @State private var showConnectionDetails = false
    @State private var toastText: String?
    @State private var isTranscriptSearchVisible = false

    init(model: PrismAppModel) {
        self.model = model
        self._onboarding = ObservedObject(wrappedValue: model.onboarding)
    }

    var body: some View {
        ZStack {
            PrismScaledHStack(spacing: 0) {
                if !sidebarCollapsed {
                    Sidebar(
                        model: model,
                        searchText: $sessionSearch,
                        onCommandCenter: { model.openCommandCenter() },
                        onSettings: { model.openSettings() }
                    )
                    .prismOnboardingAnchor(.sessions)
                    Rectangle().fill(PrismColors.line).prismFrame(width: 1)
                }
                WorkspaceView(
                    model: model,
                    isTranscriptSearchVisible: $isTranscriptSearchVisible,
                    canToggleSidebar: model.canCollapseSidebar,
                    onToggleSidebar: {
                        guard model.canCollapseSidebar else { return }
                        withAnimation(.easeInOut(duration: 0.16)) { sidebarCollapsed.toggle() }
                        model.showSidebarOnLaunch = !sidebarCollapsed
                    },
                    onOpenModePicker: { showModePicker = true },
                    onOpenSettings: { model.openSettings() },
                    onConnection: { showConnectionDetails = true },
                    onToast: showToast
                )
            }
            .background(PrismColors.background)

            if showModePicker {
                ModePickerOverlay(model: model) { showModePicker = false }
                    .transition(.opacity)
                    .zIndex(10)
            }
            if model.activeOverlay == .settings {
                SettingsView(model: model) { model.closeOverlay() }
                    .transition(.opacity)
                    .zIndex(20)
            }
            if model.activeOverlay == .commandCenter {
                CommandCenterView(model: model) { model.closeOverlay() }
                    .transition(.opacity)
                    .zIndex(20)
            }
            if showConnectionDetails {
                ConnectionDetailsOverlay(model: model) { showConnectionDetails = false }
                    .transition(.opacity)
                    .zIndex(30)
            }
#if PRISM_PRIVATE_BETA
            PrismProviderSetupOverlay(
                controller: model.providerSetup,
                language: $model.language,
                accent: Color(hex: model.theme.accent)
            )
            .zIndex(45)
#endif
            if let toastText {
                Text(toastText)
                    .prismFont(size: 11, weight: .medium)
                    .foregroundStyle(.primary)
                    .prismPadding(.horizontal, 14)
                    .prismPadding(.vertical, 9)
                    .background(PrismColors.surfaceRaised, in: Capsule())
                    .overlay(Capsule().stroke(PrismColors.line, lineWidth: 1))
                    .shadow(color: .black.opacity(0.35), radius: 16, y: 7)
                    .prismFrame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
                    .prismPadding(.bottom, 82)
                    .transition(.opacity.combined(with: .move(edge: .bottom)))
                    .zIndex(40)
            }

            // ⌘F opens find-in-conversation from anywhere in the window.
            Button("") { isTranscriptSearchVisible = true }
                .keyboardShortcut("f", modifiers: .command)
                .opacity(0)
                .prismFrame(width: 0, height: 0)
                .accessibilityHidden(true)
        }
        .frame(minWidth: minimumWindowSize.width, minHeight: minimumWindowSize.height)
        .environment(\.prismInterfaceScale, model.interfaceScale)
        .environmentObject(ui)
        .environmentObject(appearance)
        .environmentObject(updates)
        .prismControlAppearance(model.controlPreferences)
        .prismControlTint(Color(hex: model.theme.accent))
        .background(PrismColors.background)
        // Launch focus needs the real window: `onAppear` can run before
        // `NSApp.keyWindow` exists, and the composer text view is registered
        // only once it joins that window.
        .background(
            PrismWindowAccessor { window in
                PrismComposerFocusCenter.shared.windowDidAppear(window)
            }
        )
        // Appearance is applied through AppKit (NSApp + every window) in
        // `PrismAppearanceRefresh`. Keeping `.preferredColorScheme` here made
        // SwiftUI re-assert the old scheme after "Match system" was selected,
        // so the already-open Settings panel stayed on the previous tone.
        .onChange(of: appearance.mode) { _, mode in
            // The store's `didSet` already applies the mode; repeating it here
            // keeps a window created after the change in sync as well.
            PrismAppearanceRefresh.apply(mode)
        }
        .tint(Color(hex: model.theme.accent))
        .prismOnboardingOverlay(
            controller: onboarding,
            language: $model.language,
            accent: Color(hex: model.theme.accent)
        )
        #if PRISM_PRIVATE_BETA
        .sheet(isPresented: $model.isKeychainAccessPromptPresented) {
            PrismKeychainAccessPromptView(
                language: model.language,
                state: model.keychainAccessState,
                failure: model.keychainAccessFailure,
                onRetry: { Task { await model.retryKeychainAccess() } },
                onDismiss: { model.dismissKeychainAccessPrompt() }
            )
        }
        #endif
        .onAppear {
            // First launch always opens the sidebar so the "sessions" step has an anchor.
            sidebarCollapsed = model.canCollapseSidebar && !ui.isCompactWindow
                ? !model.showSidebarOnLaunch
                : ui.isCompactWindow
            ui.prunePins(keeping: model.sessions)
            configureGlobalHotKey()
            // The macOS appearance may have changed while the window was closed.
            PrismAppearanceRefresh.apply(appearance.mode)
            PrismComposerFocusCenter.shared.setAmbientFocusSuppressed(
                model.activeOverlay != nil || onboarding.isPresented
            )
            Task { await model.refreshStartupStatus() }
        }
        .onChange(of: model.activeOverlay) { _, overlay in
            // Settings covers the composer: do not collect keystrokes behind it,
            // and give the caret back to the message field when it closes.
            PrismComposerFocusCenter.shared.setAmbientFocusSuppressed(
                overlay != nil || onboarding.isPresented
            )
            if overlay == nil, !onboarding.isPresented {
                PrismComposerFocusCenter.shared.requestComposerFocus(reason: .windowActivation)
            }
        }
        .onChange(of: onboarding.isPresented) { _, isPresented in
            PrismComposerFocusCenter.shared.setAmbientFocusSuppressed(
                model.activeOverlay != nil || isPresented
            )
            if !isPresented, model.activeOverlay == nil {
                PrismComposerFocusCenter.shared.requestComposerFocus(reason: .windowActivation)
            }
            // Restarting the tour from the menu must reopen the panel for the sessions step.
            guard isPresented, sidebarCollapsed else { return }
            withAnimation(.easeInOut(duration: 0.16)) { sidebarCollapsed = false }
        }
        .onChange(of: ui.isCompactWindow) { _, compact in
            withAnimation(.easeInOut(duration: 0.16)) {
                sidebarCollapsed = compact
            }
            PrismWindowLayout.applyCompact(compact)
        }
        .onChange(of: ui.isGlobalHotKeyEnabled) { _, _ in configureGlobalHotKey() }
        .onChange(of: ui.hotKeySpec) { _, _ in configureGlobalHotKey() }
        .animation(.easeInOut(duration: 0.18), value: showModePicker)
        .animation(.easeInOut(duration: 0.18), value: model.activeOverlay)
        .animation(.easeInOut(duration: 0.18), value: showConnectionDetails)
        .task {
            #if PRISM_PRIVATE_BETA
            // Read provider keys off the main thread before Core needs them.
            // The window is already visible, so a Keychain prompt cannot leave
            // the app running without any UI.
            await model.prepareProviderCredentialsAtLaunch()
            #endif
            let arguments = ProcessInfo.processInfo.arguments
            do {
                try await PrismCoreStartupCoordinator.connectIfNeeded(
                    runtime: PrismGatewayRuntime.shared,
                    model: model,
                    arguments: arguments
                )
            } catch {
                #if PRISM_PRIVATE_BETA
                // The Keychain sheet already explains why Core has no key;
                // a second raw transport error underneath it is noise.
                guard model.keychainAccessState != .accessDenied else { return }
                #endif
                let connectionMessage = model.language.localized(
                    russian: "Не удалось подключиться к Prism Core",
                    english: "Could not connect to Prism Core"
                ) + ": \(error.localizedDescription)"
                model.errorText = connectionMessage
                if let staged = error as? PrismActivationStageError {
                    let providerInfo: (id: String, name: String) = {
                        #if PRISM_PRIVATE_BETA
                        if let provider = model.activeProviderDiagnosticsInfo {
                            return (provider.id, provider.name)
                        }
                        #endif
                        return ("prism-core", "Prism Core")
                    }()
                    model.recordProviderActivationFailure(PrismProviderActivationFailure(
                        stage: staged.activationStage,
                        providerID: providerInfo.id,
                        providerName: providerInfo.name,
                        reason: String(describing: error),
                        startupError: staged.activationStartupError ?? PrismGatewayRuntime.shared.startupError,
                        durationSeconds: staged.activationDuration
                    ))
                } else {
                    model.recordDiagnostic(connectionMessage)
                }
            }
            let isLocalSmoke = await PrismSmokeRunner.prepareNativeUILaunch(model, arguments: arguments)
            if isLocalSmoke {
                print("NATIVE_UI_LAUNCH_OK")
                fflush(stdout)
                exit(0)
            }
        }
        .task {
            // Launch check plus a quiet re-check every few hours. The only visible
            // result is the update banner; a failed check stays silent.
            PrismUpdateScheduler.shared.startIfAppropriate()
        }
    }

    private var minimumWindowSize: CGSize {
        PrismWindowLayout.minimumSize(compact: ui.isCompactWindow)
    }

    private func configureGlobalHotKey() {
        // A test runner must not claim a system-wide shortcut.
        guard !PrismProcessEnvironment.isRunningTests else { return }
        guard ui.isGlobalHotKeyEnabled else {
            hotKeys.unregister()
            return
        }
        _ = hotKeys.register(ui.hotKeySpec) {
            PrismWindowLayout.bringApplicationToFront()
        }
    }

    private func showToast(_ message: String) {
        withAnimation { toastText = message }
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 2_300_000_000)
            if toastText == message {
                withAnimation { toastText = nil }
            }
        }
    }
}

enum PrismChatContextMenuAction: String, CaseIterable, Identifiable {
    case openInNewTab
    case rename
    case delete

    var id: String { rawValue }

    var symbolName: String {
        switch self {
        case .openInNewTab: return "plus.square.on.square"
        case .rename: return "pencil"
        case .delete: return "trash"
        }
    }

    func title(language: AppLanguage) -> String {
        switch self {
        case .openInNewTab:
            return language.localized(russian: "Открыть в новой вкладке", english: "Open in new tab")
        case .rename:
            return language.localized(russian: "Переименовать", english: "Rename")
        case .delete:
            return language.localized(russian: "Удалить чат…", english: "Delete chat…")
        }
    }
}

enum PrismSidebarSessionRows {
    static func visibleSessions(_ sessions: [Session], query: String = "") -> [Session] {
        PrismSessionSearch.filter(sessions, query: query)
            .filter { $0.storedID != nil || !$0.messages.isEmpty }
    }
}

@MainActor
enum PrismLoadedChatSelection {
    static func select(id: UUID, in model: PrismAppModel) {
        guard !(model.selectedSessionID == id && model.isLoadingSession) else { return }
        model.selectSession(id: id)
    }

    static func selectTab(number: Int, in model: PrismAppModel) {
        guard number > 0, number <= model.openChatTabIDs.count else { return }
        select(id: model.openChatTabIDs[number - 1], in: model)
    }
}

private struct Sidebar: View {
    @ObservedObject var model: PrismAppModel
    @EnvironmentObject private var ui: PrismWorkspacePreferences
    @Binding var searchText: String
    let onCommandCenter: () -> Void
    let onSettings: () -> Void
    @State private var renamingSessionID: UUID?
    @State private var renameTitle = ""
    @State private var isRenameAlertPresented = false
    @State private var deletingSessionID: UUID?
    @State private var isDeleteConfirmationPresented = false

    private var filteredSessions: [Session] {
        PrismSidebarSessionRows.visibleSessions(model.sessions, query: searchText)
    }

    private var sessionGroups: (pinned: [Session], others: [Session]) {
        PrismChatPins.partition(filteredSessions, pinnedKeys: ui.pinnedChatKeys)
    }

    var body: some View {
        PrismScaledVStack(alignment: .leading, spacing: 0) {
            PrismScaledHStack(spacing: 10) {
                Text("◇")
                    .prismFont(size: 19, weight: .medium)
                    .foregroundStyle(Color(hex: model.theme.accent))
                    .prismFrame(width: 30, height: 30)
                    .background(Color(hex: model.theme.accent).opacity(0.12), in: RoundedRectangle(cornerRadius: 8))
                PrismScaledVStack(alignment: .leading, spacing: 2) {
                    Text("Prism").prismFont(size: 14, weight: .semibold).foregroundStyle(Color(hex: model.theme.accent))
                    Text(model.language.localized(russian: "рабочее пространство", english: "workspace"))
                        .prismFont(size: 10).foregroundStyle(PrismColors.dim)
                }
                PrismScaledSpacer(minLength: 0)
            }
            .prismPadding(.horizontal, 17)
            .prismFrame(height: 66)

            Button { model.addSession() } label: {
                PrismScaledHStack(spacing: 8) {
                    Text("＋").prismFont(size: 16, weight: .regular).foregroundStyle(Color(hex: model.theme.accent))
                    Text(model.language.localized(russian: "Новый чат", english: "New Chat"))
                        .prismFont(size: 11, weight: .medium)
                    Spacer()
                }
                .prismPadding(.horizontal, 10)
                .prismFrame(height: 36)
                .background(PrismColors.surfaceRaised, in: RoundedRectangle(cornerRadius: 7))
                .overlay(RoundedRectangle(cornerRadius: 7).stroke(Color.white.opacity(0.11), lineWidth: 1))
                .contentShape(Rectangle())
            }
            .prismButtonStyle(.plain)
            .disabled(!model.canCreateNewChat)
            .opacity(model.canCreateNewChat ? 1 : 0.55)
            .prismPadding(.horizontal, 12)
            .prismPadding(.bottom, 12)

            PrismScaledHStack(spacing: 7) {
                Image(systemName: "magnifyingglass").prismFont(size: 10).foregroundStyle(PrismColors.dim)
                TextField(
                    model.language.localized(russian: "Найти сессию…", english: "Find a session…"),
                    text: $searchText
                )
                .textFieldStyle(.plain)
                .prismFont(size: 10)
                .accessibilityIdentifier("prism-session-search")
                .accessibilityLabel(model.language.localized(russian: "Найти сессию", english: "Find a session"))
                Text("⌘F").prismFont(size: 9, design: .monospaced).foregroundStyle(PrismColors.dim)
            }
            .prismPadding(.horizontal, 9)
            .prismFrame(height: 33)
            .background(PrismColors.surface, in: RoundedRectangle(cornerRadius: 6))
            .overlay(RoundedRectangle(cornerRadius: 6).stroke(PrismColors.line, lineWidth: 1))
            .prismPadding(.horizontal, 12)
            .prismPadding(.bottom, 14)

            HStack {
                Text(model.language.localized(russian: "ЧАТЫ", english: "CHATS"))
                    .prismFont(size: 9, weight: .bold)
                    .tracking(1.3)
                    .foregroundStyle(PrismColors.dim)
                Spacer()
                Button {
                    Task { await model.refreshSessions() }
                } label: {
                    if model.isRefreshingSessions {
                        ProgressView().controlSize(.small)
                    } else {
                        Image(systemName: "arrow.clockwise")
                    }
                }
                .prismButtonStyle(.plain)
                .foregroundStyle(PrismColors.muted)
                .disabled(model.isRefreshingSessions)
                .help(model.language.localized(russian: "Обновить список сессий", english: "Refresh sessions"))
            }
            .prismPadding(.horizontal, 16)
            .prismFrame(height: 25)

            ScrollView {
                PrismScaledLazyVStack(spacing: 3) {
                    if !sessionGroups.pinned.isEmpty {
                        sidebarSectionLabel(
                            model.language.localized(russian: "ЗАКРЕПЛЁННЫЕ", english: "PINNED")
                        )
                        ForEach(sessionGroups.pinned) { session in
                            sessionRow(session, isPinned: true)
                        }
                        if !sessionGroups.others.isEmpty {
                            sidebarSectionLabel(
                                model.language.localized(russian: "ОСТАЛЬНЫЕ", english: "OTHERS")
                            )
                        }
                    }
                    ForEach(sessionGroups.others) { session in
                        sessionRow(session, isPinned: false)
                    }
                    if filteredSessions.isEmpty {
                        Text(model.language.localized(russian: "Сессии не найдены", english: "No sessions found"))
                            .prismFont(size: 10)
                            .foregroundStyle(PrismColors.dim)
                            .prismFrame(maxWidth: .infinity, alignment: .leading)
                            .prismPadding(12)
                    }
                }
                .prismPadding(.horizontal, 8)
                .prismPadding(.top, 4)
                .prismPadding(.bottom, 10)
            }

            PrismScaledSpacer(minLength: 8)
            PrismScaledVStack(spacing: 3) {
                SidebarAction(
                    title: model.language.localized(russian: "Командный центр", english: "Command Center"),
                    symbol: "rectangle.split.3x1",
                    accent: model.theme.accent,
                    action: onCommandCenter
                )
                SidebarAction(
                    title: model.language.localized(russian: "Настройки", english: "Settings"),
                    symbol: "gearshape",
                    accent: model.theme.accent,
                    action: onSettings
                )

            }
            .prismPadding(12)
        }
        .prismFrame(width: 268)
        .background(PrismColors.sidebar)
        .alert(
            model.language.localized(russian: "Переименовать чат", english: "Rename chat"),
            isPresented: $isRenameAlertPresented
        ) {
            TextField(
                model.language.localized(russian: "Название чата", english: "Chat title"),
                text: $renameTitle
            )
            Button(model.language.localized(russian: "Сохранить", english: "Save")) {
                saveRenamedSession()
            }
            Button(model.language.localized(russian: "Отмена", english: "Cancel"), role: .cancel) {}
        } message: {
            Text(model.language.localized(
                russian: "Введите новое название для этого чата.",
                english: "Enter a new title for this chat."
            ))
        }
        .confirmationDialog(
            model.language.localized(
                russian: "Удалить этот чат и его сохранённую переписку?",
                english: "Delete this chat and its saved history?"
            ),
            isPresented: $isDeleteConfirmationPresented,
            titleVisibility: .visible
        ) {
            Button(model.language.localized(russian: "Удалить чат", english: "Delete chat"), role: .destructive) {
                deleteSelectedSession()
            }
            Button(model.language.localized(russian: "Отмена", english: "Cancel"), role: .cancel) {}
        } message: {
            Text(model.language.localized(
                russian: "Активная сессия будет закрыта, а сохранённая переписка удалена.",
                english: "The active session will be closed and its saved history removed."
            ))
        }
    }

    private func sidebarSectionLabel(_ title: String) -> some View {
        Text(title)
            .prismFont(size: 8.5, weight: .bold)
            .tracking(1.1)
            .foregroundStyle(PrismColors.dim)
            .prismFrame(maxWidth: .infinity, alignment: .leading)
            .prismPadding(.horizontal, 9)
            .prismPadding(.top, 7)
            .prismPadding(.bottom, 2)
    }

    private func sessionRow(_ session: Session, isPinned: Bool) -> some View {
        Button { PrismLoadedChatSelection.select(id: session.id, in: model) } label: {
            PrismScaledHStack(alignment: .top, spacing: 9) {
                Circle()
                    .fill(session.id == model.selectedSessionID ? Color(hex: model.theme.accent) : Color(hex: "666865"))
                    .prismFrame(width: 7, height: 7)
                    .prismPadding(.top, 4)
                PrismScaledVStack(alignment: .leading, spacing: 4) {
                    PrismScaledHStack(spacing: 4) {
                        if isPinned {
                            Image(systemName: "pin.fill")
                                .prismFont(size: 7.5)
                                .foregroundStyle(Color(hex: model.theme.accent))
                        }
                        Text(session.title)
                            .prismFont(size: 11, weight: .medium)
                            .foregroundStyle(session.id == model.selectedSessionID ? Color(hex: model.theme.accent) : Color.primary)
                            .lineLimit(1)
                    }
                    Text(session.mode.title)
                        .prismFont(size: 9)
                        .foregroundStyle(PrismColors.dim)
                }
                PrismScaledSpacer(minLength: 0)
            }
            .prismPadding(.horizontal, 9)
            .prismPadding(.vertical, 8)
            .prismFrame(maxWidth: .infinity, alignment: .leading)
            .background(
                session.id == model.selectedSessionID ? Color(hex: model.theme.accent).opacity(0.11) : .clear,
                in: RoundedRectangle(cornerRadius: 6)
            )
            .overlay {
                RoundedRectangle(cornerRadius: 6)
                    .stroke(session.id == model.selectedSessionID ? Color(hex: model.theme.accent).opacity(0.13) : .clear, lineWidth: 1)
            }
            .contentShape(Rectangle())
        }
        .prismButtonStyle(.plain)
        .accessibilityIdentifier("session-row-\(session.id.uuidString)")
        .contextMenu {
            Button {
                ui.togglePin(session)
            } label: {
                Label(
                    isPinned
                        ? model.language.localized(russian: "Открепить", english: "Unpin")
                        : model.language.localized(russian: "Закрепить", english: "Pin"),
                    systemImage: isPinned ? "pin.slash" : "pin"
                )
            }
            .accessibilityIdentifier("session-context-pin")
            Divider()
            ForEach(PrismChatContextMenuAction.allCases) { action in
                Button(role: action == .delete ? .destructive : nil) {
                    performContextMenuAction(action, for: session)
                } label: {
                    Label(action.title(language: model.language), systemImage: action.symbolName)
                }
                .accessibilityIdentifier("session-context-\(action.rawValue)")
                .disabled(action == .delete && !model.canStartNewSession)
            }
        }
    }

    private func performContextMenuAction(_ action: PrismChatContextMenuAction, for session: Session) {
        switch action {
        case .openInNewTab:
            model.openSessionInNewTab(id: session.id)
        case .rename:
            renamingSessionID = session.id
            renameTitle = session.title
            isRenameAlertPresented = true
        case .delete:
            deletingSessionID = session.id
            isDeleteConfirmationPresented = true
        }
    }

    private func saveRenamedSession() {
        guard let id = renamingSessionID else { return }
        let title = renameTitle
        renamingSessionID = nil
        Task { @MainActor in
            do {
                try await model.renameSession(id: id, title: title)
            } catch {
                model.sessionStateError = String(describing: error)
            }
        }
    }

    private func deleteSelectedSession() {
        guard let id = deletingSessionID else { return }
        deletingSessionID = nil
        Task { @MainActor in
            do {
                try await model.deleteSession(id: id)
            } catch {
                model.sessionStateError = String(describing: error)
            }
        }
    }
}

private struct SidebarAction: View {
    let title: String
    let symbol: String
    let accent: String
    let action: () -> Void
    @State private var isHovered = false

    var body: some View {
        Button(action: action) {
            PrismScaledHStack(spacing: 9) {
                Image(systemName: symbol).prismFont(size: 11).prismFrame(width: 14)
                Text(title).prismFont(size: 10.5)
                Spacer()
            }
            .foregroundStyle(isHovered ? Color(hex: accent) : PrismColors.muted)
            .prismPadding(.horizontal, 9)
            .prismFrame(height: 32)
            .contentShape(Rectangle())
        }
        .prismButtonStyle(.plain)
        .background(isHovered ? Color(hex: accent).opacity(0.11) : .clear, in: RoundedRectangle(cornerRadius: 6))
        .onHover { isHovered = $0 }
        .help(title)
        .accessibilityLabel(title)
    }
}

private struct WorkspaceView: View {
    @ObservedObject var model: PrismAppModel
    @EnvironmentObject private var ui: PrismWorkspacePreferences
    @EnvironmentObject private var updates: PrismUpdateCenter
    @Binding var isTranscriptSearchVisible: Bool
    let canToggleSidebar: Bool
    let onToggleSidebar: () -> Void
    let onOpenModePicker: () -> Void
    let onOpenSettings: () -> Void
    let onConnection: () -> Void
    let onToast: (String) -> Void

    @StateObject private var drafts = PrismComposerDraftStore()
    @StateObject private var subagentActivity = PrismSubagentActivityCenter.shared
    @State private var searchQuery = ""
    @State private var currentMatchIndex = 0
    @State private var scrollTarget: Int?
    @State private var editingMessageIndex: Int?
    @State private var editingText = ""
    @State private var isDropTargeted = false
    /// Scroll-follow policy for the live answer. Not an observable object on
    /// purpose: scroll notifications must never invalidate the transcript.
    @State private var scrollDriver = PrismTranscriptScrollDriver()

    private var transcriptMessages: [PrismTranscriptMessage] {
        model.selectedSession?.messages ?? []
    }

    /// Saved messages plus every presentation input of the list. The streaming
    /// answer is excluded on purpose: it is drawn by a sibling view, so a token
    /// cannot invalidate this value (and with it every row).
    private var transcriptSnapshot: PrismTranscriptSnapshot {
        PrismTranscriptSnapshot(
            messages: transcriptMessages,
            showToolMessages: model.showToolMessages,
            accent: model.theme.accent,
            language: model.language,
            fontSize: model.messageFontSize,
            showsTimestamp: model.showMessageTimestamps,
            chatLayout: ui.chatLayout,
            searchQuery: searchQuery,
            searchMatches: searchMatches,
            activeMatch: activeMatch,
            editingIndex: editingMessageIndex,
            canStartNewSession: model.canStartNewSession
        )
    }

    private var searchMatches: [PrismTranscriptSearchMatch] {
        PrismTranscriptSearch.matches(
            in: transcriptMessages,
            query: searchQuery,
            showsToolMessages: model.showToolMessages
        )
    }

    private var activeMatch: PrismTranscriptSearchMatch? {
        guard !searchMatches.isEmpty else { return nil }
        return searchMatches[min(max(currentMatchIndex, 0), searchMatches.count - 1)]
    }

    var body: some View {
        PrismScaledVStack(spacing: 0) {
            PrismScaledHStack(spacing: 11) {
                Button(action: onToggleSidebar) {
                    Image(systemName: "line.3.horizontal")
                        .prismFont(size: 14)
                        .foregroundStyle(PrismColors.muted)
                        .prismFrame(width: 30, height: 30)
                        .contentShape(Rectangle())
                }
                .prismButtonStyle(.plain)
                .disabled(!canToggleSidebar)
                .accessibilityLabel(model.language.localized(russian: "Показать или скрыть сессии", english: "Show or hide sessions"))

                PrismScaledVStack(alignment: .leading, spacing: 3) {
                    Text(model.selectedSession?.title ?? model.language.localized(russian: "Рабочая сессия", english: "Workspace"))
                        .prismFont(size: 16, weight: .semibold)
                        .tracking(-0.25)
                        .lineLimit(1)
                    Button(action: onOpenModePicker) {
                        PrismScaledHStack(spacing: 6) {
                            Text(model.selectedMode.title).foregroundStyle(Color(hex: model.theme.accent))
                            Text("· Prism Core").foregroundStyle(Color(hex: "#C3C4C1"))
                            Image(systemName: "chevron.down").prismFont(size: 9, weight: .semibold).foregroundStyle(PrismColors.muted)
                        }
                        .prismFont(size: 12, weight: .medium)
                        .prismPadding(.horizontal, 9)
                        .prismFrame(height: 30)
                        .background(Color.white.opacity(0.055), in: RoundedRectangle(cornerRadius: 6))
                        .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.white.opacity(0.14), lineWidth: 1))
                        .contentShape(Rectangle())
                    }
                    .prismButtonStyle(.plain)
                    .disabled(!model.canStartNewSession)
                    .prismOnboardingAnchor(.modes)
                    .help(model.language.localized(russian: "Выбрать режим Prism Core", english: "Choose a Prism Core mode"))
                }
                PrismScaledSpacer(minLength: 8)
                if let startupStatus = model.startupStatus {
                    let chip = PrismStartupStatusChipPresentation(status: startupStatus, language: model.language)
                    Button {
                        PrismSettingsRoute.open(.diagnostics, in: model)
                    } label: {
                        PrismScaledHStack(spacing: 6) {
                            Image(systemName: chip.symbol).prismFont(size: 8.5, weight: .semibold)
                            Text(chip.title).prismFont(size: 9, weight: .medium).lineLimit(1)
                        }
                        .foregroundStyle(startupTint(chip.tone))
                        .prismPadding(.horizontal, 9)
                        .prismFrame(height: 27)
                        .background(Color.white.opacity(0.035), in: RoundedRectangle(cornerRadius: 6))
                        .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.white.opacity(0.085), lineWidth: 1))
                    }
                    .prismButtonStyle(.plain)
                    .help(chip.detail)
                    .accessibilityLabel(chip.detail)
                    .accessibilityIdentifier("prism-startup-status-chip")
                }
                Button(action: onConnection) {
                    PrismScaledHStack(spacing: 6) {
                        Circle().fill(model.service.status.isConnected ? Color.green : Color(hex: "#D4AE70")).prismFrame(width: 6, height: 6)
                        Text(connectionLabel)
                    }
                    .prismFont(size: 9, weight: .medium)
                    .foregroundStyle(model.service.status.isConnected ? Color(hex: "#C7D7C7") : Color(hex: "#CBB58D"))
                    .prismPadding(.horizontal, 9)
                    .prismFrame(height: 27)
                    .background(Color.white.opacity(0.035), in: RoundedRectangle(cornerRadius: 6))
                    .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.white.opacity(0.085), lineWidth: 1))
                }
                .prismButtonStyle(.plain)
                .help(model.language.localized(russian: "Состояние подключения Core", english: "Core connection status"))
                Button {
                    withAnimation(.easeOut(duration: 0.14)) {
                        isTranscriptSearchVisible.toggle()
                    }
                    if !isTranscriptSearchVisible {
                        searchQuery = ""
                    }
                } label: {
                    Image(systemName: "magnifyingglass")
                        .prismFont(size: 13)
                        .foregroundStyle(isTranscriptSearchVisible ? Color(hex: model.theme.accent) : PrismColors.muted)
                        .prismFrame(width: 28, height: 30)
                        .contentShape(Rectangle())
                }
                .prismButtonStyle(.plain)
                .help(model.language.localized(russian: "Поиск по переписке (⌘F)", english: "Search this conversation (⌘F)"))
                .accessibilityLabel(model.language.localized(russian: "Поиск по переписке", english: "Search this conversation"))
                .accessibilityIdentifier("prism-transcript-search-toggle")

                Button {
                    ui.isCompactWindow.toggle()
                } label: {
                    Image(systemName: ui.isCompactWindow ? "rectangle.expand.vertical" : "rectangle.compress.vertical")
                        .prismFont(size: 13)
                        .foregroundStyle(ui.isCompactWindow ? Color(hex: model.theme.accent) : PrismColors.muted)
                        .prismFrame(width: 28, height: 30)
                        .contentShape(Rectangle())
                }
                .prismButtonStyle(.plain)
                .keyboardShortcut("c", modifiers: [.command, .shift])
                .help(model.language.localized(russian: "Компактный режим окна (⇧⌘C)", english: "Compact window mode (⇧⌘C)"))
                .accessibilityLabel(model.language.localized(russian: "Компактный режим окна", english: "Compact window mode"))
                .accessibilityIdentifier("prism-compact-window-toggle")

                Button(action: onOpenSettings) {
                    Image(systemName: "gearshape")
                        .prismFont(size: 14)
                        .foregroundStyle(PrismColors.muted)
                        .prismFrame(width: 30, height: 30)
                        .contentShape(Rectangle())
                }
                .prismButtonStyle(.plain)
                .accessibilityLabel(model.language.localized(russian: "Открыть настройки", english: "Open settings"))
            }
            .prismPadding(.horizontal, 22)
            .prismFrame(height: 72)
            .background(PrismColors.background)
            .overlay(alignment: .bottom) { PrismColors.line.prismFrame(height: 1) }

            if model.showsChatTabsBar {
                ScrollView(.horizontal, showsIndicators: false) {
                    PrismScaledHStack(spacing: 6) {
                        ForEach(model.openChatTabIDs.indices, id: \.self) { index in
                            let tabID = model.openChatTabIDs[index]
                            if let session = model.sessions.first(where: { $0.id == tabID }) {
                                PrismScaledHStack(spacing: 7) {
                                    Button {
                                        PrismLoadedChatSelection.selectTab(number: index + 1, in: model)
                                    } label: {
                                        Text(session.title)
                                            .prismFont(size: 10, weight: model.selectedSessionID == tabID ? .semibold : .regular)
                                            .lineLimit(1)
                                            .foregroundStyle(model.selectedSessionID == tabID ? Color(hex: model.theme.accent) : PrismColors.muted)
                                    }
                                    .prismButtonStyle(.plain)
                                    Button {
                                        model.closeChatTab(tabID)
                                    } label: {
                                        Image(systemName: "xmark").prismFont(size: 8, weight: .semibold)
                                    }
                                    .prismButtonStyle(.plain)
                                    .foregroundStyle(PrismColors.dim)
                                    .accessibilityLabel(model.language.localized(russian: "Закрыть вкладку", english: "Close tab"))
                                }
                                .prismPadding(.horizontal, 10)
                                .prismFrame(height: 28)
                                .background(
                                    model.selectedSessionID == tabID ? Color(hex: model.theme.accent).opacity(0.12) : PrismColors.surface,
                                    in: RoundedRectangle(cornerRadius: 6)
                                )
                            }
                        }
                    }
                    .prismPadding(.horizontal, 16)
                }
                .prismFrame(height: 38)
                .background(PrismColors.background)
                .overlay(alignment: .bottom) { PrismColors.line.prismFrame(height: 1) }
            }

            if isTranscriptSearchVisible {
                PrismTranscriptSearchBar(
                    query: $searchQuery,
                    matchCount: searchMatches.count,
                    currentIndex: currentMatchIndex,
                    language: model.language,
                    accent: model.theme.accent,
                    onPrevious: { moveSearch(forward: false) },
                    onNext: { moveSearch(forward: true) },
                    onClose: {
                        isTranscriptSearchVisible = false
                        searchQuery = ""
                    }
                )
                .transition(.move(edge: .top).combined(with: .opacity))
                .onChange(of: searchQuery) { _, _ in
                    currentMatchIndex = 0
                    jumpToActiveMatch()
                }
            }

            // Automatic approval skips every card, so the chat says so on every
            // conversation until the switch is turned off. The strip sits in the
            // shared workspace chrome, outside the per-chat transcript, and stays
            // out of the composer's way.
            if model.showsAutoApproveBanner {
                PrismAutoApproveBanner(
                    language: model.language,
                    accent: Color(hex: model.theme.accent),
                    autoApproveIrreversible: model.autoApproveIrreversibleActions,
                    onDisable: { model.disableAutoApproveAllActions() },
                    onOpenSettings: { model.openAutoApproveSettings() }
                )
                .prismPadding(.horizontal, ui.isCompactWindow ? 16 : 30)
                .prismPadding(.top, 10)
            }

            GeometryReader { geometry in
                ScrollViewReader { proxy in
                    ScrollView {
                        if shouldShowBrand {
                            Text("PRISM AGENT")
                                .prismFont(size: min(88, max(40, geometry.size.width * 0.058)), weight: .medium)
                                .tracking(min(14, max(6, geometry.size.width * 0.0093)))
                                .foregroundStyle(Color(hex: model.theme.accent))
                                .prismFrame(maxWidth: .infinity, maxHeight: .infinity)
                                .prismPadding(24)
                                .prismFrame(minHeight: geometry.size.height)
                        } else {
                            PrismScaledVStack(alignment: .leading, spacing: 16) {
                                if model.isLoadingSession {
                                    ProgressView(model.language.localized(russian: "Загружаю сессию…", english: "Loading session…"))
                                        .tint(Color(hex: model.theme.accent))
                                }
                                if let sessionStateError = model.sessionStateError {
                                    Text(model.language.localized(russian: "Ошибка загрузки сессий: ", english: "Could not load sessions: ") + sessionStateError)
                                        .prismFont(size: 11).foregroundStyle(.red).textSelection(.enabled)
                                }
                                PrismTranscriptMessageList(
                                    snapshot: transcriptSnapshot,
                                    editingText: $editingText,
                                    onCancelEditing: { editingMessageIndex = nil },
                                    onSubmitEditing: { commitEditedMessage(at: $0) },
                                    onRetry: { retryAnswer(at: $0) },
                                    onEdit: { beginEditing(at: $0) },
                                    onBranch: { branch(from: $0) },
                                    onExport: { message, format in export(message: message, as: format) }
                                )
                                .equatable()
                                PrismStreamingAnswerSection(model: model)
                                PrismTranscriptStatusSection(model: model)
                                Color.clear.prismFrame(height: 1).id("conversation-bottom")
                            }
                            .prismFrame(maxWidth: ui.chatLayout == .expanded ? .infinity : (ui.isCompactWindow ? .infinity : 820), alignment: .leading)
                            .prismFrame(maxWidth: .infinity, alignment: ui.chatLayout == .expanded ? .leading : .center)
                            .prismPadding(.horizontal, PrismChatLayoutMetrics.transcriptHorizontalPadding(
                                for: ui.chatLayout,
                                isCompactWindow: ui.isCompactWindow
                            ))
                            .prismPadding(.vertical, ui.isCompactWindow ? 18 : 28)
                            .background(
                                PrismTranscriptScrollObserver { distance in
                                    scrollDriver.noteScroll(distanceFromBottom: distance)
                                }
                            )
                        }
                    }
                    .onChange(of: model.streamingAnswer) { _, _ in
                        // A token may arrive many times per second. The policy
                        // follows only while the user is at the bottom and
                        // collapses the burst into ten scrolls per second, so a
                        // user who scrolls up is never pulled back down.
                        guard model.autoScrollToLatest, scrollDriver.shouldAutoScroll() else { return }
                        var transaction = Transaction()
                        transaction.animation = nil
                        withTransaction(transaction) {
                            proxy.scrollTo("conversation-bottom", anchor: .bottom)
                        }
                    }
                    .onChange(of: transcriptMessages.count) { _, _ in
                        guard model.autoScrollToLatest else { return }
                        // The user's own message is an explicit request to see
                        // the end of the chat; an answer only follows when the
                        // user is already there.
                        if let last = transcriptMessages.last,
                           PrismMessageActions.isUserMessage(last) {
                            scrollDriver.pinToBottom()
                        }
                        guard scrollDriver.isFollowing else { return }
                        proxy.scrollTo("conversation-bottom", anchor: .bottom)
                    }
                    .onChange(of: model.selectedSessionID) { _, _ in
                        scrollDriver.pinToBottom()
                        proxy.scrollTo("conversation-bottom", anchor: .bottom)
                    }
                    .onChange(of: scrollTarget) { _, target in
                        guard let target else { return }
                        withAnimation(.easeInOut(duration: 0.18)) {
                            proxy.scrollTo("message-\(target)", anchor: .center)
                        }
                    }
                }
            }
            .background(PrismColors.background)

#if PRISM_PRIVATE_BETA
            PrismProviderKeyBannerHost(
                controller: model.providerSetup,
                language: model.language,
                accent: Color(hex: model.theme.accent),
                isEnabled: model.allowsProviderSetupUI,
                onAddKey: { model.openProviderSetup() }
            )
            if model.keychainAccessState == .loading {
                PrismKeychainStatusStrip(
                    language: model.language,
                    accent: Color(hex: model.theme.accent)
                )
                .prismPadding(.horizontal, ui.isCompactWindow ? 16 : 30)
                .prismPadding(.bottom, 8)
            }
#endif

            PrismUpdateBannerHost(
                center: updates,
                language: model.language,
                accent: Color(hex: model.theme.accent)
            )

            if let warning = model.usageCostWarning {
                PrismUsageWarningBanner(
                    message: warning.message,
                    level: warning.level,
                    language: model.language
                )
                .prismPadding(.horizontal, ui.isCompactWindow ? 16 : 30)
                .prismPadding(.bottom, 8)
                .accessibilityIdentifier("prism-composer-usage-warning")
            }

            PrismSubagentStatusBar(
                center: subagentActivity,
                language: model.language,
                accent: model.theme.accent
            )
            .prismPadding(.horizontal, ui.isCompactWindow ? 14 : 22)
            .prismPadding(.bottom, 6)

            // The live approval card is pinned above the composer, outside the
            // transcript's ScrollView. Inside the transcript it was laid out at
            // the end of the content: in a long chat that position is below the
            // clipped viewport (and under the floating composer), so the card
            // never became visible or clickable and Core denied after its
            // 180-second window. A pending decision must always be on screen.
            if model.showApproval,
               !model.approvalRequests.isEmpty || !model.pendingApprovals.isEmpty {
                ApprovalCard(model: model)
                    .prismPadding(.horizontal, ui.isCompactWindow ? 14 : 30)
                    .prismPadding(.bottom, 8)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
                    .accessibilityIdentifier("prism.approval.card")
            }

            Composer(
                model: model,
                drafts: drafts,
                onToast: onToast,
                onDropTargeted: { isDropTargeted = $0 }
            )
        }
        .prismFrame(maxWidth: .infinity, maxHeight: .infinity)
        .background(PrismColors.background)
        .overlay {
            if isDropTargeted {
                PrismDropOverlay(language: model.language, accent: model.theme.accent)
                    .allowsHitTesting(false)
            }
        }
        .onDrop(
            of: PrismFileDropDelegate.acceptedTypes,
            delegate: PrismFileDropDelegate(isTargeted: $isDropTargeted) { providers in
                _ = handleFileDrop(providers)
            }
        )
        .animation(.easeOut(duration: 0.12), value: isDropTargeted)
        .animation(.easeOut(duration: 0.16), value: model.showsAutoApproveBanner)
    }

    // MARK: - Find in conversation

    private func moveSearch(forward: Bool) {
        guard let next = PrismTranscriptSearch.advancedIndex(
            currentMatchIndex,
            count: searchMatches.count,
            forward: forward
        ) else { return }
        currentMatchIndex = next
        jumpToActiveMatch()
    }

    private func jumpToActiveMatch() {
        guard let match = activeMatch else {
            scrollTarget = nil
            return
        }
        let target = match.messageIndex
        // A repeated jump to the same row must still scroll, so the value is
        // cleared before it is set again.
        scrollTarget = nil
        DispatchQueue.main.async { scrollTarget = target }
    }

    private func searchRanges(for index: Int) -> [NSRange] {
        guard !searchQuery.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return [] }
        return searchMatches.filter { $0.messageIndex == index }.map(\.range)
    }

    // MARK: - Message actions

    private func beginEditing(at index: Int) {
        guard transcriptMessages.indices.contains(index) else { return }
        let message = transcriptMessages[index]
        guard PrismMessageActions.isUserMessage(message) else { return }
        editingText = PrismMessageActions.editingDraft(for: message)
        editingMessageIndex = index
    }

    private func commitEditedMessage(at index: Int) {
        guard let session = model.selectedSession,
              model.selectedSessionID == session.id,
              let sessionIndex = model.sessions.firstIndex(where: { $0.id == session.id }) else { return }
        let newText = editingText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !newText.isEmpty else { return }
        editingMessageIndex = nil
        // submit() appends the user message itself, so the edited row and
        // everything after it leave the transcript first.
        model.sessions[sessionIndex].messages = PrismMessageActions.historyBeforeResend(
            session.messages,
            editingAt: index
        )
        model.sendText = newText
        model.submit()
    }

    private func retryAnswer(at index: Int) {
        let messages = transcriptMessages
        guard PrismMessageActions.canRetryAnswer(in: messages, at: index) else { return }
        if model.canRetry {
            model.retryLastRequest()
            return
        }
        guard let text = PrismMessageActions.precedingUserText(in: messages, before: index) else { return }
        model.sendText = text
        model.submit()
    }

    private func branch(from index: Int) {
        guard let session = model.selectedSession else { return }
        let branch = PrismMessageActions.makeBranch(
            of: session,
            upTo: index,
            language: model.language
        )
        model.sessions.insert(branch, at: 0)
        model.openSessionInNewTab(id: branch.id)
        onToast(model.language.localized(
            russian: "Ветка создана: контекст скопирован до выбранного сообщения.",
            english: "Branch created with the context up to the selected message."
        ))
    }

    private func export(message: PrismTranscriptMessage, as format: PrismResponseExportFormat) {
        let chatTitle = model.selectedSession?.title ?? "Prism"
        let paragraphs = PrismResponseExport.paragraphs(
            chatTitle: chatTitle,
            message: message,
            language: model.language
        )
        let data: Data
        switch format {
        case .pdf:
            data = PrismPDFExporter.data(title: chatTitle, paragraphs: paragraphs)
        case .docx:
            data = PrismDOCXExporter.data(title: chatTitle, paragraphs: paragraphs)
        }
        guard !data.isEmpty else {
            model.errorText = model.language.localized(
                russian: "Не удалось подготовить файл экспорта.",
                english: "Could not prepare the export file."
            )
            return
        }
        PrismResponseExport.presentSavePanel(
            data: data,
            suggestedName: PrismResponseExport.suggestedFileName(chatTitle: chatTitle, format: format),
            format: format,
            title: format.actionTitle(in: model.language)
        )
    }

    // MARK: - Drag and drop

    private func handleFileDrop(_ providers: [NSItemProvider]) -> Bool {
        Task { @MainActor in
            var urls: [URL] = []
            for provider in providers {
                guard let item = try? await provider.loadItem(
                    forTypeIdentifier: UTType.fileURL.identifier,
                    options: nil
                ) else { continue }
                if let url = item as? URL {
                    urls.append(url)
                } else if let data = item as? Data,
                          let string = String(data: data, encoding: .utf8),
                          let url = URL(string: string) {
                    urls.append(url)
                }
            }

            applyDroppedFiles(urls)
        }
        return true
    }

    /// Shared attachment path for the window drop target and the text view's
    /// own drop handling.
    private func applyDroppedFiles(_ urls: [URL]) {
        PrismFileDropHandler.apply(
            urls,
            to: model.selectedSessionID,
            drafts: drafts,
            language: model.language,
            recordRecentFiles: { ui.recordRecentFiles($0) },
            toast: onToast
        )
    }

    private func startupTint(_ tone: PrismStartupStatusChipPresentation.Tone) -> Color {
        prismStartupTint(tone)
    }

    private var shouldShowBrand: Bool {
        (model.selectedSession?.messages.isEmpty ?? true)
            && model.streamingAnswer.isEmpty
            && model.errorText == nil
            && !model.isLoadingSession
            && !model.showApproval
    }

    private var connectionLabel: String {
        if model.service.status.isConnected {
            return model.language.localized(russian: "Core подключён", english: "Core connected")
        }
        return model.language.localized(russian: "Core не подключён", english: "Core not connected")
    }

}

/// Shared tint for the launch-status chip and its Diagnostics row.
private func prismStartupTint(_ tone: PrismStartupStatusChipPresentation.Tone) -> Color {
    switch tone {
    case .ready: return Color(hex: "#C7D7C7")
    case .attention: return Color(hex: "#CBB58D")
    case .problem: return Color(hex: "#E3A79E")
    }
}

/// The saved part of the transcript.
///
/// `Equatable` plus `.equatable()` is the contract that a streamed token and a
/// keystroke in the composer never rebuild this list: SwiftUI compares
/// `snapshot` first and skips the body (and every `TranscriptMessage` body,
/// which re-parses markdown) while it is unchanged.
struct PrismTranscriptMessageList: View, Equatable {
    let snapshot: PrismTranscriptSnapshot
    @Binding var editingText: String
    let onCancelEditing: () -> Void
    let onSubmitEditing: (Int) -> Void
    let onRetry: (Int) -> Void
    let onEdit: (Int) -> Void
    let onBranch: (Int) -> Void
    let onExport: (PrismTranscriptMessage, PrismResponseExportFormat) -> Void

    static func == (lhs: Self, rhs: Self) -> Bool {
        lhs.snapshot == rhs.snapshot
    }

    var body: some View {
        let _ = PrismTranscriptRenderMetrics.noteListBody()
        // One scan instead of one `canRetryAnswer` scan per row.
        let lastAssistantIndex = PrismMessageActions.lastAssistantIndex(in: snapshot.messages)
        // Saved messages are never rewritten: the grouping is a pure projection
        // that moves preceding tool/reasoning rows into the answer's process card.
        let rows = PrismTranscriptProcessGrouper.rows(
            from: snapshot.messages,
            showsToolActivity: snapshot.showToolMessages
        )
        LazyVStack(alignment: .leading, spacing: 16) {
            ForEach(rows) { row in
                let index = row.sourceIndex
                let message = row.message
                let isVisible = snapshot.showToolMessages || !message.presentationKind.isToolActivity
                let text = message.terminalCommand ?? message.text ?? message.context ?? ""
                if isVisible, !text.isEmpty || !message.attachmentNames.isEmpty {
                    if snapshot.editingIndex == index {
                        PrismMessageEditorRow(
                            text: $editingText,
                            language: snapshot.language,
                            accent: snapshot.accent,
                            canSubmit: snapshot.canStartNewSession,
                            onCancel: onCancelEditing,
                            onSubmit: { onSubmitEditing(index) }
                        )
                        .id("message-\(index)")
                    } else {
                        TranscriptMessage(
                            role: message.role,
                            name: message.name,
                            text: text,
                            attachmentNames: message.attachmentNames,
                            presentationKind: message.presentationKind,
                            terminalCommand: message.terminalCommand,
                            terminalOutput: message.terminalCommand == nil ? nil : (message.context ?? message.text),
                            process: row.process,
                            processIdentity: row.process == nil
                                ? ""
                                : "saved-\(message.rowID.map(String.init) ?? "none")-\(message.timestamp.map { String($0) } ?? "0")-\(index)",
                            accent: snapshot.accent,
                            language: snapshot.language,
                            fontSize: snapshot.fontSize,
                            timestamp: message.timestamp,
                            showsTimestamp: snapshot.showsTimestamp,
                            chatLayout: snapshot.chatLayout,
                            responseDurationSeconds: message.responseDurationSeconds,
                            responseCompletedAt: message.responseCompletedAt,
                            searchQuery: snapshot.searchQuery,
                            searchRanges: ranges(for: index),
                            activeSearchRange: snapshot.activeMatch?.messageIndex == index
                                ? snapshot.activeMatch?.range
                                : nil,
                            isSearchCurrent: snapshot.activeMatch?.messageIndex == index,
                            canRetry: lastAssistantIndex == index && snapshot.canStartNewSession,
                            canEdit: PrismMessageActions.isUserMessage(message)
                                && snapshot.canStartNewSession,
                            onRetry: { onRetry(index) },
                            onEdit: { onEdit(index) },
                            onBranch: { onBranch(index) },
                            onExport: { format in onExport(message, format) }
                        )
                        .id("message-\(index)")
                    }
                }
            }
        }
    }

    private func ranges(for index: Int) -> [NSRange] {
        guard !snapshot.searchQuery.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            return []
        }
        return snapshot.searchMatches.filter { $0.messageIndex == index }.map(\.range)
    }
}

/// The live answer. It observes the model on its own, so a token re-renders
/// this row only — never the saved messages above it.
struct PrismStreamingAnswerSection: View {
    @ObservedObject var model: PrismAppModel
    @EnvironmentObject private var ui: PrismWorkspacePreferences

    var body: some View {
        let process = model.streamingProcess
        if !model.visibleStreamingAnswer.isEmpty || process != nil {
            TranscriptMessage(
                role: "assistant",
                name: nil,
                text: model.visibleStreamingAnswer,
                process: process,
                processIdentity: "streaming-\(model.selectedSessionID.uuidString)",
                accent: model.theme.accent,
                language: model.language,
                fontSize: model.messageFontSize,
                chatLayout: ui.chatLayout,
                streaming: true
            )
            .id("streaming-answer")
        }
    }
}

/// Thinking indicator, errors, result status and approval notices: small rows
/// that follow the model directly.
private struct PrismTranscriptStatusSection: View {
    @ObservedObject var model: PrismAppModel

    var body: some View {
        if model.showsThinkingIndicator {
            PrismThinkingIndicator(language: model.language, accent: model.theme.accent)
        }
        if let errorText = model.errorText {
            PrismScaledHStack(alignment: .top, spacing: 12) {
                Text(errorText).prismFont(size: 12).foregroundStyle(.red).textSelection(.enabled)
                PrismScaledSpacer(minLength: 0)
                if model.canRetry {
                    Button {
                        model.retryLastRequest()
                    } label: {
                        Label(
                            model.language.localized(russian: "Отправить ещё раз", english: "Send again"),
                            systemImage: "arrow.clockwise"
                        )
                    }
                    .prismButtonStyle(.bordered)
                    .tint(Color(hex: model.theme.accent))
                    .help(model.language.localized(
                        russian: "Это новый запрос; предыдущая отправка могла уже дойти до Core.",
                        english: "This creates a new request; the previous submission may already have reached Core."
                    ))
                }
            }
        }
        if let status = model.resultStatus {
            Label(status.displayName(in: model.language), systemImage: status == .success ? "checkmark.circle" : "info.circle")
                .prismFont(size: 10).foregroundStyle(status == .success ? Color.green : PrismColors.muted)
        }
        if let preview = model.approvalPreviewRequest {
            PrismExpiredApprovalCard(
                request: preview,
                language: model.language,
                accent: model.theme.accent,
                onDismiss: { model.dismissApprovalPreview() }
            )
        }
        ForEach(model.approvalNotices) { notice in
            PrismApprovalNoticeRow(
                notice: notice,
                language: model.language,
                accent: model.theme.accent,
                onShowAgain: { model.showApprovalAgain(noticeID: notice.id) }
            )
        }
    }
}

private struct TranscriptMessage: View {
    let role: String
    let name: String?
    let text: String
    var attachmentNames: [String] = []
    var presentationKind: PrismTranscriptPresentationKind? = nil
    var terminalCommand: String? = nil
    var terminalOutput: String? = nil
    var process: PrismAnswerProcess? = nil
    var processIdentity: String = ""
    let accent: String
    let language: AppLanguage
    var fontSize: Double = 13
    var timestamp: Double? = nil
    var showsTimestamp = false
    var chatLayout: PrismChatLayout = .chat
    var streaming = false
    var responseDurationSeconds: Double? = nil
    var responseCompletedAt: Double? = nil
    var searchQuery: String = ""
    var searchRanges: [NSRange] = []
    var activeSearchRange: NSRange? = nil
    var isSearchCurrent = false
    var canRetry = false
    var canEdit = false
    var onRetry: (() -> Void)? = nil
    var onEdit: (() -> Void)? = nil
    var onBranch: (() -> Void)? = nil
    var onExport: ((PrismResponseExportFormat) -> Void)? = nil

    @State private var didCopy = false
    @State private var processState = PrismReasoningSectionState()

    private var isExpandedLayout: Bool {
        chatLayout == .expanded
    }

    private var messageKind: PrismTranscriptPresentationKind {
        presentationKind ?? PrismTranscriptMessage(role: role, text: nil, terminalCommand: terminalCommand).presentationKind
    }
    private var horizontalPlacement: PrismTranscriptHorizontalPlacement {
        PrismTranscriptPresentation.horizontalPlacement(for: messageKind)
    }
    private var isUser: Bool { horizontalPlacement == .trailing }
    private var isAssistant: Bool { messageKind == .assistant }

    var body: some View {
        let _ = PrismTranscriptRenderMetrics.noteRowBody(streaming: streaming)
        PrismScaledHStack(alignment: .top, spacing: 0) {
            if isUser && !isExpandedLayout { PrismScaledSpacer(minLength: 28) }
            PrismScaledVStack(alignment: .leading, spacing: 6) {
                PrismScaledHStack(spacing: 8) {
                    Text(isUser ? language.localized(russian: "Вы", english: "You") : (name ?? (streaming ? "Prism · " + language.localized(russian: "ответ поступает", english: "response streaming") : "Prism")))
                        .prismFont(size: 10, weight: .semibold)
                        .foregroundStyle(PrismColors.muted)
                    PrismScaledSpacer(minLength: 0)
                }
                if let process, !process.isEmpty {
                    PrismReasoningSectionView(
                        process: process,
                        language: language,
                        accent: accent,
                        fontSize: fontSize,
                        state: $processState
                    )
                }
                if !text.isEmpty {
                    transcriptContent
                }
                if !searchRanges.isEmpty,
                   isSearchCurrent,
                   messageKind == .assistant,
                   let firstRange = searchRanges.first,
                   let excerpt = PrismTranscriptSearch.excerpt(text, around: firstRange) {
                    PrismScaledHStack(alignment: .firstTextBaseline, spacing: 4) {
                        Text(language.localized(russian: "Найдено:", english: "Found:"))
                            .foregroundStyle(PrismColors.dim)
                        Text(PrismTranscriptSearch.highlighted(
                            excerpt.text,
                            matches: [excerpt.range],
                            active: excerpt.range
                        ))
                    }
                    .prismFont(size: 9.5)
                    .foregroundStyle(PrismColors.muted)
                    .lineLimit(2)
                    .prismPadding(.top, 2)
                    .accessibilityIdentifier("prism-search-excerpt")
                }
                if isUser && !attachmentNames.isEmpty {
                    PrismTranscriptAttachmentsView(names: attachmentNames)
                }
                messageFooter
            }
            .prismPadding(isExpandedLayout && isAssistant ? 0 : 12)
            .prismFrame(maxWidth: isExpandedLayout ? .infinity : (isUser ? 680 : 780), alignment: .leading)
            .background(
                isExpandedLayout && isAssistant
                    ? Color.clear
                    : (isUser ? PrismColors.subtleFill : Color(hex: accent).opacity(0.06)),
                in: RoundedRectangle(cornerRadius: 8)
            )
            .overlay {
                if !searchRanges.isEmpty {
                    RoundedRectangle(cornerRadius: 8)
                        .stroke(
                            Color(hex: accent).opacity(isSearchCurrent ? 0.9 : 0.35),
                            lineWidth: isSearchCurrent ? 1.6 : 1
                        )
                } else if isUser && isExpandedLayout {
                    RoundedRectangle(cornerRadius: 8)
                        .stroke(PrismColors.line, lineWidth: 1)
                }
            }
            if !isUser && !isExpandedLayout { PrismScaledSpacer(minLength: 28) }
        }
        .prismFrame(maxWidth: .infinity, alignment: horizontalPlacement == .trailing ? .trailing : .leading)
        .onChange(of: processIdentity) { _, _ in
            // A different answer reuses this row id after a chat switch or a
            // history refresh: the new process starts collapsed again.
            processState = PrismReasoningSectionState()
        }
    }

    /// Always-visible metadata and action row. It is part of the message layout
    /// (not a hover overlay), so revealing it cannot shift the transcript.
    private var messageFooter: some View {
        PrismScaledHStack(spacing: 10) {
            if let timestamp {
                Text(Date(timeIntervalSince1970: timestamp), style: .time)
                    .prismFont(size: 9, design: .monospaced)
                    .monospacedDigit()
                    .foregroundStyle(PrismColors.dim)
                    .accessibilityIdentifier("prism-message-time")
            }
            if let responseDurationSeconds, isAssistant {
                PrismScaledHStack(spacing: 5) {
                    Text(language.localized(russian: "Ответ за", english: "Answered in"))
                    Text(PrismResponseTimingPresentation.durationText(responseDurationSeconds, language: language))
                }
                .prismFont(size: 9, design: .monospaced)
                .foregroundStyle(PrismColors.dim)
            }
            PrismScaledSpacer(minLength: 0)

            Button(action: copyResponse) {
                Label(
                    language.localized(
                        russian: didCopy ? "Скопировано" : "Скопировать",
                        english: didCopy ? "Copied" : "Copy"
                    ),
                    systemImage: didCopy ? "checkmark" : "doc.on.doc"
                )
                .labelStyle(.titleAndIcon)
                .prismFont(size: 9, weight: .medium)
                .foregroundStyle(didCopy ? Color(hex: accent) : PrismColors.muted)
            }
            .prismButtonStyle(.plain)
            .help(language.localized(russian: "Скопировать сообщение", english: "Copy message"))
            .accessibilityIdentifier("assistant-copy-response")

            if canRetry && isAssistant {
                Button { onRetry?() } label: {
                    Label(
                        language.localized(russian: "Повторить", english: "Retry"),
                        systemImage: "arrow.clockwise"
                    )
                    .labelStyle(.titleAndIcon)
                    .prismFont(size: 9, weight: .medium)
                    .foregroundStyle(PrismColors.muted)
                }
                .prismButtonStyle(.plain)
                .help(language.localized(russian: "Отправить последний запрос ещё раз", english: "Send the last request again"))
                .accessibilityIdentifier("prism-message-retry-button")
            }

            if canEdit && isUser {
                Button { onEdit?() } label: {
                    Label(
                        language.localized(russian: "Изменить", english: "Edit"),
                        systemImage: "pencil"
                    )
                    .labelStyle(.titleAndIcon)
                    .prismFont(size: 9, weight: .medium)
                    .foregroundStyle(PrismColors.muted)
                }
                .prismButtonStyle(.plain)
                .help(language.localized(russian: "Изменить и отправить заново", english: "Edit and send again"))
                .accessibilityIdentifier("prism-message-edit-button")
            }

            PrismMessageActionMenu(
                language: language,
                canRetry: canRetry && isAssistant,
                canEdit: canEdit && isUser,
                onRetry: onRetry ?? {},
                onEdit: onEdit ?? {},
                onBranch: onBranch ?? {},
                onExport: onExport ?? { _ in }
            )
        }
        .prismFrame(height: 22)
        .prismPadding(.top, 1)
        .accessibilityIdentifier("prism-message-footer")
    }

    @ViewBuilder
    private var transcriptContent: some View {
        switch PrismTranscriptPresentation.contentKind(
            for: messageKind,
            hasTerminalCommand: terminalCommand != nil
        ) {
        case .terminalCommand:
            if let terminalCommand {
                PrismTerminalTranscriptCard(
                    command: terminalCommand,
                    output: terminalOutput,
                    accent: accent,
                    language: language,
                    fontSize: fontSize
                )
            } else {
                PrismSelectableMessageText(
                    text: text,
                    format: .plain,
                    fontSize: fontSize,
                    accent: Color(hex: accent),
                    highlights: searchRanges,
                    activeHighlight: activeSearchRange
                )
                .prismFrame(maxWidth: .infinity, alignment: .leading)
            }
        case .markdown:
            PrismSelectableMessageText(
                text: text,
                format: .markdown,
                fontSize: fontSize,
                accent: Color(hex: accent),
                highlightQuery: searchQuery
            )
            .prismFrame(maxWidth: .infinity, alignment: .leading)
        case .plainText:
            PrismSelectableMessageText(
                text: text,
                format: .plain,
                fontSize: fontSize,
                accent: Color(hex: accent),
                highlights: searchRanges,
                activeHighlight: activeSearchRange
            )
            .prismFrame(maxWidth: .infinity, alignment: .leading)
        }
    }

    private func copyResponse() {
        NSPasteboard.general.clearContents()
        guard NSPasteboard.general.setString(text, forType: .string) else { return }
        didCopy = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
            didCopy = false
        }
    }
}

private struct PrismTerminalTranscriptCard: View {
    let command: String
    let output: String?
    let accent: String
    let language: AppLanguage
    let fontSize: Double

    private var visibleOutput: String? {
        guard let output else { return nil }
        let trimmed = output.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty || trimmed == command ? nil : trimmed
    }

    var body: some View {
        PrismScaledVStack(alignment: .leading, spacing: 8) {
            Label(
                language.localized(russian: "Команда терминала", english: "Terminal command"),
                systemImage: "terminal"
            )
            .prismFont(size: 9, weight: .semibold, design: .monospaced)
            .foregroundStyle(Color(hex: accent))

            ScrollView(.horizontal) {
                Text(command)
                    .font(.system(size: max(10, fontSize - 1), design: .monospaced))
                    .textSelection(.enabled)
                    .fixedSize(horizontal: true, vertical: false)
                    .prismPadding(9)
            }
            .background(Color.black.opacity(0.22), in: RoundedRectangle(cornerRadius: 6))

            if let visibleOutput {
                PrismScaledVStack(alignment: .leading, spacing: 5) {
                    Text(language.localized(russian: "Вывод команды", english: "Command output"))
                        .prismFont(size: 9, weight: .semibold)
                        .foregroundStyle(PrismColors.muted)
                    ScrollView(.vertical) {
                        Text(visibleOutput)
                            .font(.system(size: max(10, fontSize - 1), design: .monospaced))
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                            .prismFrame(maxWidth: .infinity, alignment: .leading)
                            .prismPadding(9)
                    }
                    .prismFrame(maxHeight: 150)
                    .background(Color.black.opacity(0.16), in: RoundedRectangle(cornerRadius: 6))
                }
            }
        }
        .prismPadding(PrismProcessCardMetrics.padding)
        .prismFrame(maxWidth: .infinity, alignment: .leading)
        .background(
            Color(hex: accent).opacity(PrismProcessCardMetrics.backgroundOpacity),
            in: RoundedRectangle(cornerRadius: PrismProcessCardMetrics.cornerRadius)
        )
        .overlay(
            RoundedRectangle(cornerRadius: PrismProcessCardMetrics.cornerRadius)
                .stroke(Color(hex: accent).opacity(PrismProcessCardMetrics.borderOpacity), lineWidth: 1)
        )
    }
}

private struct PrismThinkingIndicator: View {
    let language: AppLanguage
    let accent: String

    var body: some View {
        PrismScaledHStack(spacing: 9) {
            ProgressView()
                .controlSize(.small)
                .tint(Color(hex: accent))
            Text(language.localized(russian: "Prism готовит ответ…", english: "Prism is preparing a response…"))
                .prismFont(size: 10, weight: .medium)
                .foregroundStyle(PrismColors.muted)
        }
        .prismPadding(.horizontal, 12)
        .prismPadding(.vertical, 9)
        .background(Color(hex: accent).opacity(0.045), in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color(hex: accent).opacity(0.12), lineWidth: 1))
        .prismFrame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct ApprovalCard: View {
    @ObservedObject var model: PrismAppModel

    var body: some View {
        PrismScaledHStack(alignment: .top, spacing: 10) {
            Image(systemName: "checkmark.shield").foregroundStyle(Color(hex: model.theme.accent))
            PrismScaledVStack(alignment: .leading, spacing: 6) {
                Text(model.language.localized(russian: "Prism Core запросил подтверждение", english: "Prism Core requested approval"))
                    .prismFont(size: 12, weight: .semibold)
                if model.approvalRequests.isEmpty {
                    ForEach(model.pendingApprovals.indices, id: \.self) { index in
                        Text(model.pendingApprovals[index]).prismFont(size: 10).textSelection(.enabled)
                    }
                    Text(model.language.localized(russian: "Детали запроса не получены; действие не одобрено.", english: "Request details are unavailable; the action was not approved."))
                        .prismFont(size: 10).foregroundStyle(.secondary)
                    Button(model.language.localized(russian: "Скрыть уведомление", english: "Dismiss notice")) {
                        model.showApproval = false
                    }
                    .prismButtonStyle(.borderless)
                    .foregroundStyle(.secondary)
                } else {
                    ForEach(model.approvalRequests) { request in
                        PrismScaledVStack(alignment: .leading, spacing: 7) {
                            if !request.description.isEmpty {
                                Text(request.description)
                                    .prismFont(size: 10)
                                    .textSelection(.enabled)
                                    .lineLimit(4)
                            }
                            if !request.command.isEmpty {
                                // A skill/connector preview can be thousands of characters.
                                // Left unbounded, the card grows past the window, hides the
                                // buttons and pushes the composer away — the same "no card"
                                // failure the pinned placement fixes.
                                ScrollView(.vertical) {
                                    Text(request.command)
                                        .prismFont(size: 10, design: .monospaced)
                                        .textSelection(.enabled)
                                        .prismFrame(maxWidth: .infinity, alignment: .leading)
                                }
                                .prismFrame(maxHeight: 180)
                                .prismPadding(6)
                                .background(
                                    PrismColors.surfaceRaised.opacity(0.6),
                                    in: RoundedRectangle(cornerRadius: 6)
                                )
                            }
                            if let toolName = request.toolName {
                                Text(toolName).prismFont(size: 9).foregroundStyle(.secondary)
                            }
                            if request.replayed {
                                Text(model.language.localized(russian: "Запрос восстановлен после переподключения.", english: "Request restored after reconnect."))
                                    .prismFont(size: 9).foregroundStyle(.secondary)
                            }
                            PrismScaledHStack(spacing: 8) {
                                ForEach(request.choices, id: \.rawValue) { choice in
                                    Button(choice.title(in: model.language)) {
                                        model.respondToApproval(serverRequestID: request.serverRequestID, choice: choice)
                                    }
                                    .prismButtonStyle(.borderedProminent)
                                    .prismControlTint(choice == .deny ? .red : Color(hex: model.theme.accent))
                                }
                            }
                        }
                        .prismPadding(.top, 4)
                    }
                    Text(model.language.localized(russian: "Выбор отправляется Prism Core для этого запроса.", english: "Your choice is sent to Prism Core for this request."))
                        .prismFont(size: 9).foregroundStyle(.secondary)
                }
            }
            PrismScaledSpacer(minLength: 0)
        }
        .prismPadding(13)
        .background(Color(hex: model.theme.accent).opacity(0.08), in: RoundedRectangle(cornerRadius: 9))
        .overlay(RoundedRectangle(cornerRadius: 9).stroke(Color(hex: model.theme.accent).opacity(0.18), lineWidth: 1))
    }
}

private struct ModelProviderSearchField: View {
    @Binding var text: String
    let language: AppLanguage
    let accessibilityID: String

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass")
                .prismFont(size: 11)
                .foregroundStyle(PrismColors.dim)
            TextField(
                language.localized(russian: "Поиск моделей и провайдеров", english: "Search models and providers"),
                text: $text
            )
            .textFieldStyle(.plain)
            .prismFont(size: 10)
            .accessibilityLabel(language.localized(russian: "Поиск моделей и провайдеров", english: "Search models and providers"))
            .accessibilityIdentifier(accessibilityID)
            if !text.isEmpty {
                Button {
                    text = ""
                } label: {
                    Image(systemName: "xmark.circle.fill")
                        .prismFont(size: 10)
                        .foregroundStyle(PrismColors.dim)
                }
                .prismButtonStyle(.plain)
                .accessibilityLabel(language.localized(russian: "Очистить поиск", english: "Clear search"))
            }
        }
        .prismPadding(.horizontal, 9)
        .prismPadding(.vertical, 8)
        .background(PrismColors.background, in: RoundedRectangle(cornerRadius: 6))
        .overlay(RoundedRectangle(cornerRadius: 6).stroke(PrismColors.line, lineWidth: 1))
    }
}

private struct ModelPickerMenu: View {
    @ObservedObject var model: PrismAppModel
    @State private var isPickerPresented = false
    @State private var isModelVisibilityEditorPresented = false
    @State private var expandedProviderIDs: Set<String> = []
    @State private var searchText = ""

    private var filteredProviders: [PrismModelProvider] {
        PrismModelProviderSearch.filter(model.availableModelProviders, query: searchText)
    }

    var body: some View {
        Button {
            isPickerPresented.toggle()
        } label: {
            PrismScaledHStack(spacing: 6) {
                Image(systemName: "cpu")
                Text(model.modelPickerTitle)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .fixedSize(horizontal: true, vertical: false)
                Image(systemName: "chevron.down")
                    .prismFont(size: 8, weight: .semibold)
                    .foregroundStyle(PrismColors.muted)
            }
            .fixedSize(horizontal: true, vertical: false)
            .prismFont(size: 10, weight: .medium)
            .foregroundStyle(Color(hex: "#D6D6D6"))
            .prismPadding(.horizontal, 9)
            .prismFrame(height: 30)
            .background(Color.white.opacity(0.055), in: RoundedRectangle(cornerRadius: 6))
            .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.white.opacity(0.14), lineWidth: 1))
            .contentShape(Rectangle())
        }
        .prismButtonStyle(.plain)
        .fixedSize(horizontal: true, vertical: false)
        .popover(isPresented: $isPickerPresented, arrowEdge: .bottom) {
            pickerPopover
                .prismFrame(width: 340, height: 420)
                .background(PrismColors.surface)
                .overlay(RoundedRectangle(cornerRadius: 10).stroke(PrismColors.line, lineWidth: 1))
        }
        .help(model.language.localized(russian: "Выбрать модель", english: "Choose model"))
        .accessibilityLabel(model.language.localized(russian: "Выбрать модель", english: "Choose model"))
        .accessibilityIdentifier("prism-model-picker")
    }

    private var pickerPopover: some View {
        VStack(alignment: .leading, spacing: 8) {
            ModelProviderSearchField(
                text: $searchText,
                language: model.language,
                accessibilityID: "prism-model-picker-search"
            )
            if model.modelCatalogError != nil {
                Text(model.language.localized(
                    russian: "Не удалось загрузить список моделей из Prism Core.",
                    english: "Could not load the model list from Prism Core."
                ))
                .prismFont(size: 10).foregroundStyle(PrismColors.muted)
            } else if model.availableModelProviders.isEmpty {
                Text(model.language.localized(
                    russian: "Нет доступных моделей. Настройте поставщика, затем обновите список.",
                    english: "No models are available. Configure a provider, then refresh the list."
                ))
                .prismFont(size: 10).foregroundStyle(PrismColors.muted)
            } else if filteredProviders.isEmpty {
                Text(model.language.localized(
                    russian: "Модели и провайдеры не найдены.",
                    english: "No matching providers or models."
                ))
                .prismFont(size: 10).foregroundStyle(PrismColors.muted)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 5) {
                        ForEach(filteredProviders) { provider in
                            providerSection(provider)
                        }
                    }
                }
                .frame(maxHeight: .infinity)
            }

            Divider()
            Button {
                Task { await model.refreshModelCatalog(refresh: true) }
            } label: {
                HStack(spacing: 8) {
                    if model.isRefreshingModelCatalog {
                        ProgressView().controlSize(.small)
                    } else {
                        Image(systemName: "arrow.clockwise")
                    }
                    Text(model.language.localized(russian: "Обновить список", english: "Refresh list"))
                    Spacer(minLength: 0)
                }
                .prismFont(size: 10, weight: .medium)
                .contentShape(Rectangle())
            }
            .prismButtonStyle(.plain)
            .disabled(model.isRefreshingModelCatalog)

            Button {
                isModelVisibilityEditorPresented = true
            } label: {
                HStack(spacing: 8) {
                    Image(systemName: "slider.horizontal.3")
                    Text(model.language.localized(russian: "Изменить модели", english: "Edit models"))
                    Spacer(minLength: 0)
                }
                .prismFont(size: 10, weight: .medium)
                .contentShape(Rectangle())
            }
            .prismButtonStyle(.plain)
            .popover(isPresented: $isModelVisibilityEditorPresented, arrowEdge: .trailing) {
                ModelVisibilityEditor(model: model)
                    .prismFrame(width: 360, height: 480)
                    .background(PrismColors.surface)
                    .overlay(RoundedRectangle(cornerRadius: 10).stroke(PrismColors.line, lineWidth: 1))
            }
        }
        .prismPadding(12)
    }

    private func providerSection(_ provider: PrismModelProvider) -> some View {
        let isExpanded = !searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            || expandedProviderIDs.contains(provider.id)
        return VStack(alignment: .leading, spacing: 3) {
            Button {
                if isExpanded { expandedProviderIDs.remove(provider.id) }
                else { expandedProviderIDs.insert(provider.id) }
            } label: {
                HStack(spacing: 8) {
                    Text(provider.name).lineLimit(1)
                    Spacer(minLength: 0)
                    Image(systemName: isExpanded ? "chevron.down" : "chevron.right")
                        .prismFont(size: 9, weight: .semibold)
                }
                .prismFont(size: 10, weight: .semibold)
                .foregroundStyle(Color(hex: "#D6D6D6"))
                .prismPadding(.horizontal, 9)
                .prismPadding(.vertical, 8)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(PrismColors.background, in: RoundedRectangle(cornerRadius: 6))
                .contentShape(Rectangle())
            }
            .prismButtonStyle(.plain)
            .accessibilityIdentifier("prism-model-provider-\(provider.id)")

            if isExpanded {
                ForEach(provider.models, id: \.self) { modelID in
                    ModelPickerRow(
                        model: model,
                        providerID: provider.id,
                        modelID: modelID,
                        isSelected: isModelSelected(providerID: provider.id, modelID: modelID),
                        onSelect: {
                            model.selectModel(providerID: provider.id, modelID: modelID)
                            isPickerPresented = false
                        }
                    )
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func isModelSelected(providerID: String, modelID: String) -> Bool {
        if let selection = model.selectedModelSelection {
            return selection.providerID == providerID && selection.modelID == modelID
        }
        return model.modelCatalog.currentProvider == providerID && model.modelCatalog.currentModel == modelID
    }
}

/// One model row in the picker. Resting the pointer on the row for about a second
/// reveals the level panel for that model only; the row itself still selects the model.
private struct ModelPickerRow: View {
    @ObservedObject var model: PrismAppModel
    let providerID: String
    let modelID: String
    let isSelected: Bool
    let onSelect: () -> Void

    @StateObject private var hover = PrismReasoningHoverController()

    private var key: PrismModelKey {
        PrismModelKey(providerID: providerID, modelID: modelID)
    }

    private var level: PrismReasoningLevel { model.reasoningLevel(for: key) }
    private var hasOverride: Bool { model.hasReasoningOverride(for: key) }

    private var isPanelPresented: Binding<Bool> {
        Binding(
            get: { hover.isPresented },
            set: { presented in
                if !presented { hover.dismiss() }
            }
        )
    }

    var body: some View {
        Button(action: onSelect) {
            HStack(spacing: 8) {
                Text(modelID).lineLimit(1).truncationMode(.middle)
                Spacer(minLength: 0)
                Text(level.shortTitle)
                    .prismFont(size: 9, weight: .medium)
                    .foregroundStyle(hasOverride ? Color(hex: model.theme.accent) : PrismColors.dim)
                    .prismPadding(.horizontal, 5)
                    .prismPadding(.vertical, 1)
                    .background(
                        (hasOverride ? Color(hex: model.theme.accent).opacity(0.14) : Color.white.opacity(0.05)),
                        in: RoundedRectangle(cornerRadius: 4)
                    )
                    .help(model.language.localized(
                        russian: "Уровень размышления этой модели в текущем чате.",
                        english: "This model's reasoning level in the current chat."
                    ))
                    .accessibilityIdentifier("prism-model-reasoning-\(providerID)-\(modelID)")
                if isSelected {
                    Image(systemName: "checkmark")
                }
            }
            .prismFont(size: 10)
            .foregroundStyle(isSelected ? Color(hex: model.theme.accent) : PrismColors.muted)
            .prismPadding(.horizontal, 10)
            .prismPadding(.vertical, 6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .prismButtonStyle(.plain)
        .onHover { hovering in
            hover.setHovering(hovering, in: .row)
        }
        .popover(isPresented: isPanelPresented, arrowEdge: .trailing) {
            PrismReasoningPanel(
                model: model,
                modelKey: key,
                onSelect: { hover.dismiss() }
            )
            .prismFrame(width: 236)
            .background(PrismColors.surface)
            .overlay(RoundedRectangle(cornerRadius: 10).stroke(PrismColors.line, lineWidth: 1))
            .onHover { hovering in
                hover.setHovering(hovering, in: .panel)
            }
        }
        .accessibilityIdentifier("prism-model-choice-\(providerID)-\(modelID)")
    }
}

private struct ModelVisibilityEditor: View {
    @ObservedObject var model: PrismAppModel
    @Environment(\.dismiss) private var dismiss
    @State private var expandedProviderIDs: Set<String> = []
    @State private var searchText = ""

    private var filteredProviders: [PrismModelProvider] {
        PrismModelProviderSearch.filter(model.modelProvidersForManagement, query: searchText)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(model.language.localized(russian: "Видимость моделей", english: "Model visibility"))
                .prismFont(size: 13, weight: .semibold)
                .foregroundStyle(Color(hex: "#D6D6D6"))

            Text(model.language.localized(
                russian: "Выберите модели, которые будут показаны в переключателе.",
                english: "Choose which models appear in the model selector."
            ))
            .prismFont(size: 9)
            .foregroundStyle(PrismColors.dim)
            .fixedSize(horizontal: false, vertical: true)

            ModelProviderSearchField(
                text: $searchText,
                language: model.language,
                accessibilityID: "prism-model-visibility-search"
            )

            if model.modelProvidersForManagement.isEmpty {
                Text(model.language.localized(
                    russian: "Пока нет подключённых провайдеров со списком моделей. Сначала обновите список.",
                    english: "No connected providers have loaded a model list yet. Refresh the list first."
                ))
                .prismFont(size: 10)
                .foregroundStyle(PrismColors.muted)
                .frame(maxWidth: .infinity, alignment: .leading)
            } else if filteredProviders.isEmpty {
                Text(model.language.localized(
                    russian: "Модели и провайдеры не найдены.",
                    english: "No matching providers or models."
                ))
                .prismFont(size: 10)
                .foregroundStyle(PrismColors.muted)
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                ScrollView {
                    VStack(alignment: .leading, spacing: 8) {
                        ForEach(filteredProviders) { provider in
                            providerSection(provider)
                        }
                    }
                }
                .frame(maxHeight: .infinity)
            }

            Divider()
            HStack {
                Spacer()
                Button(model.language.localized(russian: "Готово", english: "Done")) {
                    dismiss()
                }
                .prismButtonStyle(.borderedProminent)
                .controlSize(.small)
            }
        }
        .prismPadding(14)
        .onAppear {
            if expandedProviderIDs.isEmpty {
                expandedProviderIDs = Set(model.modelProvidersForManagement.map(\.id))
            }
        }
    }

    private func providerSection(_ provider: PrismModelProvider) -> some View {
        let isExpanded = !searchText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            || expandedProviderIDs.contains(provider.id)
        return VStack(alignment: .leading, spacing: 4) {
            Button {
                if isExpanded { expandedProviderIDs.remove(provider.id) }
                else { expandedProviderIDs.insert(provider.id) }
            } label: {
                HStack(spacing: 8) {
                    Text(provider.name).lineLimit(1)
                    Spacer(minLength: 0)
                    Image(systemName: isExpanded ? "minus" : "plus")
                        .prismFont(size: 10, weight: .semibold)
                }
                .prismFont(size: 10, weight: .semibold)
                .foregroundStyle(Color(hex: "#D6D6D6"))
                .prismPadding(.horizontal, 8)
                .prismPadding(.vertical, 6)
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
            }
            .prismButtonStyle(.plain)
            .accessibilityIdentifier("prism-model-visibility-provider-\(provider.id)")

            if isExpanded {
                ForEach(provider.models, id: \.self) { modelID in
                    Toggle(isOn: Binding(
                        get: { model.isModelVisible(providerID: provider.id, modelID: modelID) },
                        set: { model.setModelVisible($0, providerID: provider.id, modelID: modelID) }
                    )) {
                        Text(modelID)
                            .lineLimit(1)
                            .truncationMode(.middle)
                            .accessibilityLabel(modelID)
                    }
                    .prismToggleStyle()
                    .controlSize(.small)
                    .prismFont(size: 10)
                    .prismPadding(.horizontal, 6)
                    .accessibilityIdentifier("prism-model-visibility-\(provider.id)-\(modelID)")
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The message field. The only view that follows the draft while typing.
private struct ComposerTextField: View {
    @ObservedObject var input: PrismComposerDraftState
    let language: AppLanguage
    let fontSize: CGFloat
    let textColor: NSColor
    let minHeight: CGFloat
    let maxHeight: CGFloat
    let onSubmit: () -> Void
    let onCancel: () -> Void
    let onFilesDropped: ([URL]) -> Void
    let onDragTargeted: (Bool) -> Void
    let onMoveUp: ((String) -> String?)?
    let onMoveDown: ((String) -> String?)?

    var body: some View {
        PrismComposerTextView(
            text: Binding(get: { input.text }, set: { input.type($0) }),
            fontSize: fontSize,
            textColor: textColor,
            minHeight: minHeight,
            maxHeight: maxHeight,
            onSubmit: onSubmit,
            onCancel: onCancel,
            onFilesDropped: onFilesDropped,
            onDragTargeted: onDragTargeted,
            onMoveUp: onMoveUp,
            onMoveDown: onMoveDown,
            accessibilityLabel: language.localized(
                russian: "Сообщение Prism",
                english: "Message to Prism"
            ),
            accessibilityIdentifier: "prism-message-input"
        )
    }
}

/// Send button. Its enabled state reads the local draft, so it turns active on
/// the first character instead of waiting for the debounced model write.
private struct ComposerSendButton: View {
    @ObservedObject var model: PrismAppModel
    @ObservedObject var input: PrismComposerDraftState
    let onSubmit: () -> Void

    var body: some View {
        Button(action: onSubmit) {
            if model.isSendingForSelectedSession {
                ProgressView().controlSize(.small).prismFrame(width: 22, height: 22)
            } else {
                Image(systemName: "arrow.up").prismFont(size: 12, weight: .semibold).prismFrame(width: 22, height: 22)
            }
        }
        .prismButtonStyle(.borderedProminent)
        .tint(Color(hex: model.theme.accent))
        .controlSize(.small)
        .disabled(!canSend)
        .accessibilityLabel(model.language.localized(russian: model.isSendingForSelectedSession ? "Отправка запроса" : "Отправить запрос", english: model.isSendingForSelectedSession ? "Sending request" : "Send request"))
        .help(model.language.localized(
            russian: "Отправить сообщение с выбранными вложениями",
            english: "Send the message with selected attachments"
        ))
    }

    private var canSend: Bool {
        model.canStartNewSession && input.hasSendableText
    }
}

private struct Composer: View {
    @ObservedObject var model: PrismAppModel
    @ObservedObject var drafts: PrismComposerDraftStore
    let onToast: (String) -> Void
    /// Mirrors the composer's own file drag into the window-wide drop overlay.
    let onDropTargeted: (Bool) -> Void
    @EnvironmentObject private var ui: PrismWorkspacePreferences
    @Environment(\.prismInterfaceScale) private var interfaceScale
    @State private var messageHistory = PrismComposerMessageHistory()
    /// The draft lives here, not in the app model: typing must not publish to
    /// the transcript. `@State` (not `@StateObject`) on purpose — this view
    /// never reads the text, so a keystroke does not re-evaluate the composer
    /// chrome or the menus; only the field and the send button observe it.
    @State private var input = PrismComposerDraftState()

    var body: some View {
        PrismScaledVStack(spacing: 0) {
            PrismScaledHStack(alignment: .bottom, spacing: 10) {
                PrismScaledVStack(spacing: 0) {
                    if !drafts.items(for: model.selectedSessionID).isEmpty {
                        attachmentChips
                    }
                    PrismScaledHStack(alignment: .bottom, spacing: 8) {
                        ComposerTextField(
                            input: input,
                            language: model.language,
                            fontSize: PrismInterfaceScale.metric(13, at: interfaceScale),
                            textColor: PrismThemePalette.resolution(PrismThemePalette.text),
                            minHeight: PrismInterfaceScale.metric(30, at: interfaceScale),
                            maxHeight: PrismInterfaceScale.metric(
                                CGFloat(model.composerMaximumLines * 18 + 6),
                                at: interfaceScale
                            ),
                            onSubmit: { submitCurrentMessage() },
                            onCancel: {
                                PrismComposerKeyboard.handleEscape(canCancel: model.canCancelExecution) {
                                    PrismKeyboardCommand.stopGeneration.perform(on: model)
                                }
                            },
                            onFilesDropped: { urls in applyDroppedFiles(urls) },
                            onDragTargeted: { onDropTargeted($0) },
                            onMoveUp: { current in
                                messageHistory.moveUp(
                                    in: model.selectedSessionID,
                                    currentDraft: current
                                )
                            },
                            onMoveDown: { _ in
                                messageHistory.moveDown(in: model.selectedSessionID)
                            }
                        )
                        .prismPadding(.horizontal, 12)
                        .prismPadding(.vertical, 3)
                        .prismFrame(maxWidth: .infinity, alignment: .topLeading)
                    }

                    if let action = model.selectedAction {
                        PrismScaledHStack(spacing: 8) {
                            PrismComposerActionChip(
                                action: action,
                                language: model.language,
                                onClear: { model.clearSelectedAction() }
                            )
                            PrismScaledSpacer(minLength: 8)
                        }
                        .prismPadding(.horizontal, 12)
                        .prismFrame(minHeight: 22)
                    }

                    PrismScaledHStack(spacing: 7) {
                        PrismCompactAttachmentMenu(
                            language: model.language,
                            actions: model.currentModeActions,
                            selectedActionID: model.selectedAction?.id,
                            failure: model.modeActionsFailure,
                            isLoadingActions: model.isLoadingModeActions,
                            recentFiles: ui.availableRecentFiles,
                            onRequestActions: {
                                let mode = model.selectedMode
                                Task { await model.loadModeActions(for: mode) }
                            },
                            onSelectRecent: { file in
                                attachRecentFile(file)
                            },
                            onRetryActions: {
                                let mode = model.selectedMode
                                Task { await model.retryModeActions(for: mode) }
                            },
                            onSelectAction: { action in
                                model.select(action: action)
                            },
                            onSelect: { kind in
                                openFilePicker(for: kind)
                            }
                        )
                        .accessibilityIdentifier("prism-composer-attachment-menu")
                        .prismOnboardingAnchor(.actions)

                        PrismScaledSpacer(minLength: 8)
                        Text("\(model.selectedMode.title) · Prism Core")
                            .prismFont(size: 9).foregroundStyle(PrismColors.dim)
                            .lineLimit(1)
                        PrismScaledHStack(spacing: 7) {
                            ModelPickerMenu(model: model)
                            PrismReasoningControl(model: model)
                        }
                        .prismOnboardingAnchor(.reasoning)
                        if model.canCancelExecution || model.isCancelling || model.cancellationAcknowledged {
                            Button { model.cancelCurrentExecution() } label: {
                                if model.isCancelling || model.cancellationAcknowledged {
                                    ProgressView().controlSize(.small).prismFrame(width: 21, height: 21)
                                } else {
                                    Image(systemName: "stop.fill").prismFont(size: 10).prismFrame(width: 21, height: 21)
                                }
                            }
                            .prismButtonStyle(.bordered)
                            .controlSize(.small)
                            .disabled(!model.canCancelExecution)
                            .accessibilityLabel(model.language.localized(russian: "Остановить выполнение", english: "Stop execution"))
                            .help(model.language.localized(russian: "Отправить запрос остановки текущего Prism-выполнения", english: "Request cancellation of the current Prism execution"))
                        }
                        ComposerSendButton(model: model, input: input) {
                            submitCurrentMessage()
                        }
                    }
                    .prismPadding(.horizontal, 7)
                    .prismFrame(height: 30)
                }
            }
            .prismPadding(.horizontal, ui.isCompactWindow ? 14 : 22)
            .prismPadding(.top, 6)
            .prismPadding(.bottom, 5)
        }
        .background(PrismColors.composer)
        .overlay(alignment: .top) { PrismColors.line.prismFrame(height: 1) }
        .overlay(alignment: .center) {
            RoundedRectangle(cornerRadius: 8)
                .stroke(PrismColors.line, lineWidth: 1)
                .prismPadding(.horizontal, ui.isCompactWindow ? 14 : 22)
                .allowsHitTesting(false)
        }
        .onAppear {
            bindDraft()
            syncMessageHistory()
        }
        .onChange(of: model.selectedSessionID) { _, _ in
            // A chat switch must show that chat's draft and persist the one the
            // user just left.
            input.flush()
            input.activate(sessionID: model.selectedSessionID, modelText: model.sendText)
            syncMessageHistory()
        }
        .onChange(of: model.sendText) { _, text in
            // Retry, a restored failed submission and the post-send clear write
            // the model directly; the field must follow them.
            input.adoptExternalText(text)
        }
        .onDisappear { input.flush() }
        .onChange(of: sentMessageHistorySnapshot) { _, _ in syncMessageHistory() }
        .task(id: model.selectedMode) {
            // The action list always comes from Prism Core for the mode that is open right now.
            await model.loadModeActions(for: model.selectedMode, force: true)
        }
    }

    /// Connects the local draft to the app model. The model is written on a
    /// debounce, never on every keystroke: its `@Published` storage invalidates
    /// the whole workspace, transcript included.
    private func bindDraft() {
        input.onCommit = { sessionID, text in
            guard model.selectedSessionID == sessionID else { return false }
            model.sendText = text
            return true
        }
        input.activate(sessionID: model.selectedSessionID, modelText: model.sendText)
    }

    private var sentMessageHistorySnapshot: [String] {
        PrismComposerMessageHistorySnapshot.sentMessages(from: model.selectedSession?.messages ?? [])
    }

    private func syncMessageHistory() {
        messageHistory.replaceSentMessages(sentMessageHistorySnapshot, in: model.selectedSessionID)
    }

    private var attachmentChips: some View {
        let sessionID = model.selectedSessionID
        return PrismScaledVStack(alignment: .leading, spacing: 2) {
            ScrollView(.horizontal, showsIndicators: false) {
                PrismScaledHStack(spacing: 6) {
                    ForEach(drafts.items(for: sessionID)) { attachment in
                        PrismScaledHStack(spacing: 5) {
                            Image(systemName: "paperclip")
                                .prismFont(size: 10)
                                .foregroundStyle(PrismColors.muted)
                            Text(attachment.url.lastPathComponent)
                                .prismFont(size: 9)
                                .lineLimit(1)
                                .truncationMode(.middle)
                                .foregroundStyle(PrismColors.text)
                            Button {
                                drafts.remove(id: attachment.id, from: sessionID)
                            } label: {
                                Image(systemName: "xmark.circle.fill")
                                    .prismFont(size: 11)
                                    .foregroundStyle(PrismColors.muted)
                            }
                            .prismButtonStyle(.plain)
                            .accessibilityLabel(model.language.localized(russian: "Убрать вложение", english: "Remove attachment"))
                            .accessibilityIdentifier("prism-remove-attachment-\(attachment.id.uuidString)")
                        }
                        .prismPadding(.horizontal, 8)
                        .prismPadding(.vertical, 4)
                        .background(Color.white.opacity(0.06), in: Capsule())
                        .accessibilityElement(children: .contain)
                        .accessibilityIdentifier("prism-composer-attachment-\(attachment.id.uuidString)")
                    }
                }
                .prismPadding(.horizontal, 7)
            }
            .prismFrame(height: 27)
        }
        .accessibilityIdentifier("prism-composer-attachments")
    }

    private func openFilePicker(for kind: ComposerAttachmentKind) {
        let sessionID = model.selectedSessionID
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = true
        panel.allowedContentTypes = kind.allowedContentTypes
        panel.directoryURL = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask).first
        panel.prompt = model.language.localized(russian: "Добавить", english: "Add")
        switch kind {
        case .photoOrVideo:
            panel.title = model.language.localized(russian: "Выберите изображения", english: "Choose images")
        case .document:
            panel.title = model.language.localized(russian: "Выберите документ", english: "Choose a document")
        }

        guard panel.runModal() == .OK else { return }
        drafts.add(fileURLs: panel.urls, to: sessionID)
        guard !panel.urls.isEmpty else { return }
        ui.recordRecentFiles(panel.urls)
        onToast(model.language.localized(
            russian: "Файлы готовы к отправке вместе с сообщением.",
            english: "Files are ready to send with your message."
        ))
    }

    /// Files dropped straight onto the composer's text view.
    private func applyDroppedFiles(_ urls: [URL]) {
        PrismFileDropHandler.apply(
            urls,
            to: model.selectedSessionID,
            drafts: drafts,
            language: model.language,
            recordRecentFiles: { ui.recordRecentFiles($0) },
            toast: onToast
        )
    }

    /// A file from the "+" menu's recent list. A stale path is reported instead
    /// of silently attaching nothing.
    private func attachRecentFile(_ file: PrismRecentFile) {
        guard file.exists() else {
            ui.removeRecentFile(path: file.path)
            onToast(model.language.localized(
                russian: "Файл больше недоступен: \(file.displayName).",
                english: "The file is no longer available: \(file.displayName)."
            ))
            return
        }
        drafts.add(fileURLs: [file.url], to: model.selectedSessionID)
        ui.recordRecentFile(file.url)
        onToast(model.language.localized(
            russian: "Файл прикреплён: \(file.displayName).",
            english: "Attached: \(file.displayName)."
        ))
    }

    private func submitCurrentMessage() {
        // The model must see the exact text before `canSubmit` / `submit()`
        // read it, even if the debounce has not fired yet.
        input.flush()
        guard model.canSubmit else { return }
        let sessionID = model.selectedSessionID
        guard !drafts.items(for: sessionID).isEmpty else {
            ComposerAttachmentExecutionContext.$payloads.withValue([]) { model.submit() }
            return
        }

        do {
            let submission = try drafts.prepareSubmission(for: sessionID)
            Task { @MainActor in
                drafts.submit(submission, ifSelected: model.selectedSessionID) { payloads in
                    guard model.canSubmit else { return false }
                    ComposerAttachmentExecutionContext.$payloads.withValue(payloads) {
                        model.submit()
                    }
                    return true
                }
            }
        } catch let error as ComposerAttachmentError {
            model.errorText = error.localizedMessage(in: model.language)
        } catch {
            model.errorText = model.language.localized(
                russian: "Не удалось подготовить вложения. Запрос не отправлен.",
                english: "Could not prepare attachments. The request was not sent."
            )
        }
    }
}

/// One-shot label under the input line: the mode action is sent with the next message.
private struct PrismComposerActionChip: View {
    let action: PrismModeAction
    let language: AppLanguage
    let onClear: () -> Void

    var body: some View {
        PrismScaledHStack(spacing: 5) {
            Image(systemName: "sparkle")
                .prismFont(size: 9)
                .foregroundStyle(PrismColors.muted)
            Text(action.title)
                .prismFont(size: 10)
                .lineLimit(1)
                .truncationMode(.tail)
                .foregroundStyle(PrismColors.text)
            Button(action: onClear) {
                Image(systemName: "xmark.circle.fill")
                    .prismFont(size: 10)
                    .foregroundStyle(PrismColors.muted)
            }
            .prismButtonStyle(.plain)
            .accessibilityLabel(language.localized(russian: "Снять действие", english: "Clear action"))
            .accessibilityIdentifier("prism-composer-action-clear")
        }
        .prismPadding(.horizontal, 8)
        .prismPadding(.vertical, 3)
        .background(Color.white.opacity(0.06), in: Capsule())
        .help(action.hint.isEmpty
            ? language.localized(russian: "Действие режима", english: "Mode action")
            : action.hint)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("prism-composer-action-chip")
    }
}

/// Chat-level reasoning control: a single button that shows the level applying to
/// the current model. The on/off switch lives inside the popover, above the levels.
private struct PrismReasoningControl: View {
    @ObservedObject var model: PrismAppModel
    @State private var isLevelPickerPresented = false

    private var state: PrismReasoningState { model.reasoningState }

    var body: some View {
        PrismScaledHStack(spacing: 6) {
            Button {
                isLevelPickerPresented.toggle()
            } label: {
                PrismScaledHStack(spacing: 5) {
                    Text(state.effectiveLevel.shortTitle)
                        .lineLimit(1)
                    Image(systemName: "chevron.down")
                        .prismFont(size: 8, weight: .semibold)
                        .foregroundStyle(PrismColors.muted)
                }
                .prismFont(size: 10, weight: .medium)
                .foregroundStyle(state.isOn ? Color(hex: "#D6D6D6") : PrismColors.dim)
                .prismPadding(.horizontal, 8)
                .prismFrame(height: 30)
                .background(Color.white.opacity(0.055), in: RoundedRectangle(cornerRadius: 6))
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.white.opacity(0.14), lineWidth: 1))
                .contentShape(Rectangle())
            }
            .prismButtonStyle(.plain)
            .fixedSize(horizontal: true, vertical: false)
            .popover(isPresented: $isLevelPickerPresented, arrowEdge: .bottom) {
                PrismReasoningPanel(
                    model: model,
                    modelKey: model.currentReasoningModelKey,
                    onSelect: { isLevelPickerPresented = false }
                )
                .prismFrame(width: 248)
                .background(PrismColors.surface)
                .overlay(RoundedRectangle(cornerRadius: 10).stroke(PrismColors.line, lineWidth: 1))
            }
            .help(model.language.localized(
                russian: "Насколько глубоко Prism обдумывает ответ этой модели.",
                english: "How deeply Prism reasons when this model answers."
            ))
            .accessibilityLabel(model.language.localized(russian: "Уровень размышления", english: "Reasoning level"))
            .accessibilityValue(state.effectiveLevel.shortTitle)
            .accessibilityIdentifier("prism-reasoning-level")

            if let replaced = state.replacedLevel {
                PrismScaledHStack(spacing: 3) {
                    Image(systemName: "arrow.down.right")
                        .prismFont(size: 8)
                    Text(model.language.localized(russian: "вместо", english: "instead of"))
                        .prismFont(size: 9)
                    Text(replaced.shortTitle)
                        .prismFont(size: 9, weight: .semibold)
                }
                .foregroundStyle(PrismColors.dim)
                .lineLimit(1)
                .help(model.language.localized(
                    russian: "Модель не поддерживает выбранный уровень — Prism Core применил ближайший доступный.",
                    english: "The model does not support the chosen level; Prism Core applied the nearest available one."
                ))
                .accessibilityIdentifier("prism-reasoning-replacement")
            }
        }
    }
}

/// Popover body shared by the composer level button and the per-model panels
/// in the model picker. `PrismReasoningPopoverLayout` fixes the order: the
/// switch is the first row, the level list follows and is inert while off.
private struct PrismReasoningPanel: View {
    @ObservedObject var model: PrismAppModel
    let modelKey: PrismModelKey?
    var onSelect: (() -> Void)?

    private var state: PrismReasoningState { model.reasoningState(for: modelKey) }
    private var layout: PrismReasoningPopoverLayout { PrismReasoningPopoverLayout(state: state) }

    private var ceilingRank: Int {
        state.supportedLevels.last?.rank ?? PrismReasoningLevel.ultra.rank
    }

    private var enabled: Binding<Bool> {
        Binding(
            get: { state.isOn },
            set: { model.setReasoningEnabled($0, forModel: modelKey) }
        )
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            VStack(alignment: .leading, spacing: 3) {
                Text(model.language.localized(russian: "Глубина размышления", english: "Reasoning depth"))
                    .prismFont(size: 9, weight: .bold)
                    .tracking(1.1)
                    .foregroundStyle(PrismColors.muted)
                Text(model.language.localized(
                    russian: "Уровень этой модели в текущем чате.",
                    english: "This model's level in the current chat."
                ))
                    .prismFont(size: 9)
                    .foregroundStyle(PrismColors.dim)
            }

            ForEach(layout.rows, id: \.self) { row in
                switch row {
                case .toggle:
                    toggleRow
                case .level(let level):
                    levelRow(level)
                }
            }

            if state.replacedLevel != nil {
                Divider()
                Text(model.language.localized(
                    russian: "Модель не поддерживает выбранный уровень — Prism Core применил ближайший доступный.",
                    english: "The model does not support the chosen level; Prism Core applied the nearest available one."
                ))
                .prismFont(size: 9)
                .foregroundStyle(PrismColors.muted)
                .fixedSize(horizontal: false, vertical: true)
            }
        }
        .prismPadding(12)
    }

    private var toggleRow: some View {
        PrismScaledHStack(spacing: 8) {
            PrismToggle(isOn: enabled) {
                Text(model.language.localized(russian: "Размышление", english: "Reasoning"))
                    .prismFont(size: 10)
                    .foregroundStyle(PrismColors.muted)
                    .lineLimit(1)
            }
            .prismToggleStyle()
            .controlSize(.mini)
            .help(model.language.localized(
                russian: "Включить или выключить размышление для этой модели в этом чате.",
                english: "Turn reasoning on or off for this model in this chat."
            ))
            .accessibilityLabel(model.language.localized(russian: "Размышление", english: "Reasoning"))
            .accessibilityIdentifier("prism-reasoning-enabled")
            PrismScaledSpacer(minLength: 0)
        }
        .prismPadding(.horizontal, 8)
        .prismPadding(.vertical, 5)
        .background(Color.white.opacity(0.055), in: RoundedRectangle(cornerRadius: 6))
        .accessibilityIdentifier("prism-reasoning-toggle-row")
    }

    private func levelRow(_ level: PrismReasoningLevel) -> some View {
        Button {
            model.setReasoningLevel(level, forModel: modelKey)
            onSelect?()
        } label: {
            HStack(spacing: 8) {
                Text(level.shortTitle)
                    .prismFont(size: 11, weight: level == layout.selectedLevel ? .semibold : .regular)
                    .foregroundStyle(level.rank > ceilingRank
                        ? PrismColors.dim
                        : Color(hex: "#E8E8E4"))
                if level == layout.selectedLevel {
                    Spacer(minLength: 0)
                    Image(systemName: "checkmark")
                        .prismFont(size: 10, weight: .semibold)
                        .foregroundStyle(Color(hex: model.theme.accent))
                }
            }
            .prismPadding(.horizontal, 8)
            .prismPadding(.vertical, 5)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                level == layout.selectedLevel ? Color.white.opacity(0.06) : Color.clear,
                in: RoundedRectangle(cornerRadius: 5)
            )
            .contentShape(Rectangle())
        }
        .prismButtonStyle(.plain)
        .disabled(!layout.isLevelListActive)
        .opacity(layout.isLevelListActive ? 1 : 0.45)
        .accessibilityIdentifier("prism-reasoning-level-\(level.rawValue)")
    }
}

private struct ModePickerOverlay: View {
    @ObservedObject var model: PrismAppModel
    let onClose: () -> Void
    @State private var searchText = ""

    private var columns: [GridItem] {
        let gap = PrismInterfaceScale.metric(8, at: model.interfaceScale)
        return [GridItem(.flexible(), spacing: gap), GridItem(.flexible(), spacing: gap), GridItem(.flexible(), spacing: gap)]
    }

    private var filteredModes: [CoreMode] {
        let query = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else { return PrismAppModel.coreModes }
        return PrismAppModel.coreModes.filter {
            $0.id.title.localizedCaseInsensitiveContains(query) || $0.id.rawValue.localizedCaseInsensitiveContains(query)
        }
    }

    var body: some View {
        ZStack {
            Color.black.opacity(0.64).ignoresSafeArea().onTapGesture(perform: onClose)
            PrismScaledVStack(alignment: .leading, spacing: 15) {
                HStack(alignment: .top) {
                    PrismScaledVStack(alignment: .leading, spacing: 7) {
                        Text(model.language.localized(russian: "PRISM CORE · ВЫБОР РЕЖИМА", english: "PRISM CORE · MODE SELECTOR"))
                            .prismFont(size: 9, weight: .bold).tracking(1.3).foregroundStyle(PrismColors.muted)
                        Text(model.language.localized(russian: "Выберите режим для сессии", english: "Choose a mode for this session"))
                            .prismFont(size: 21, weight: .semibold).tracking(-0.3)
                    }
                    Spacer()
                    CloseButton(language: model.language, onClose: onClose)
                }
                Text(model.language.localized(
                    russian: "Режим применяется к запросам текущей сессии. Список сессий остаётся отдельным.",
                    english: "The mode applies to requests in the current session. The session list stays separate."
                ))
                .prismFont(size: 11).foregroundStyle(PrismColors.muted)
                PrismScaledHStack(spacing: 9) {
                    Image(systemName: "magnifyingglass").foregroundStyle(PrismColors.muted)
                    TextField(model.language.localized(russian: "Поиск режимов…", english: "Search modes…"), text: $searchText)
                        .textFieldStyle(.plain).prismFont(size: 11)
                    Text("ESC").prismFont(size: 9, design: .monospaced).foregroundStyle(PrismColors.dim)
                }
                .prismPadding(.horizontal, 11).prismFrame(height: 38)
                .background(PrismColors.surface, in: RoundedRectangle(cornerRadius: 7))
                .overlay(RoundedRectangle(cornerRadius: 7).stroke(PrismColors.line, lineWidth: 1))

                ScrollView {
                    LazyVGrid(columns: columns, spacing: 8) {
                        ForEach(filteredModes) { mode in
                            let selected = model.selectedMode == mode.id
                            Button {
                                model.select(mode: mode.id)
                                onClose()
                            } label: {
                                PrismScaledHStack(alignment: .top, spacing: 11) {
                                    Text(String(mode.id.title.prefix(1)))
                                        .prismFont(size: 12, weight: .semibold)
                                        .foregroundStyle(Color(hex: model.theme.accent))
                                        .prismFrame(width: 29, height: 29)
                                        .background(Color(hex: model.theme.accent).opacity(0.1), in: RoundedRectangle(cornerRadius: 7))
                                    PrismScaledVStack(alignment: .leading, spacing: 6) {
                                        Text(mode.id.title).prismFont(size: 12, weight: .semibold)
                                            .foregroundStyle(selected ? Color(hex: model.theme.accent) : Color.primary)
                                        Text(modeDescription(mode.id))
                                            .prismFont(size: 10).foregroundStyle(PrismColors.muted)
                                            .multilineTextAlignment(.leading)
                                            .fixedSize(horizontal: false, vertical: true)
                                    }
                                    PrismScaledSpacer(minLength: 0)
                                    if selected { Image(systemName: "checkmark.circle.fill").prismFont(size: 12).foregroundStyle(Color(hex: model.theme.accent)) }
                                }
                                .prismPadding(13)
                                .prismFrame(maxWidth: .infinity, minHeight: 94, alignment: .leading)
                                .background(selected ? Color(hex: model.theme.accent).opacity(0.11) : PrismColors.surface, in: RoundedRectangle(cornerRadius: 8))
                                .overlay(RoundedRectangle(cornerRadius: 8).stroke(selected ? Color(hex: model.theme.accent) : PrismColors.line, lineWidth: 1))
                                .contentShape(Rectangle())
                            }
                            .prismButtonStyle(.plain)
                            .accessibilityAddTraits(selected ? .isSelected : [])
                        }
                    }
                    if filteredModes.isEmpty {
                        Text(model.language.localized(russian: "Нет подходящих режимов", english: "No matching modes"))
                            .prismFont(size: 11).foregroundStyle(PrismColors.muted).prismPadding(24)
                    }
                }
                HStack {
                    Text(model.language.localized(russian: "Coder Max — отдельное приложение, не входит в пять режимов Prism Core.", english: "Coder Max is a separate app and is not one of the five Prism Core modes."))
                    Spacer()
                    Text("⌘⇧M · Esc").prismFont(size: 9, design: .monospaced)
                }
                .prismFont(size: 9).foregroundStyle(PrismColors.dim)
            }
            .prismPadding(23)
            .prismFrame(maxWidth: 900, maxHeight: 790)
            .background(PrismColors.sidebar)
            .clipShape(RoundedRectangle(cornerRadius: 13))
            .overlay(RoundedRectangle(cornerRadius: 13).stroke(Color.white.opacity(0.11), lineWidth: 1))
            .shadow(color: .black.opacity(0.7), radius: 34, y: 16)
            .prismPadding(22)
        }
        .prismFrame(maxWidth: .infinity, maxHeight: .infinity)
        .onExitCommand(perform: onClose)
    }

    private func modeDescription(_ id: CoreModeID) -> String {
        switch id {
        case .universal: return model.language.localized(russian: "Общие вопросы, объяснения и планирование.", english: "General questions, explanations, and planning.")
        case .coderMini: return model.language.localized(russian: "Планирование, реализация, тестирование и обзор кода.", english: "Plan, implement, test, and review code.")
        case .research: return model.language.localized(russian: "Поиск по источникам и сверка фактов.", english: "Source-based research and fact checking.")
        case .automation: return model.language.localized(russian: "План, предпросмотр и подтверждение действий.", english: "Plan, preview, and approve actions.")
        case .documents: return model.language.localized(russian: "Извлечение содержания и сравнение документов.", english: "Extract and compare document content.")
        }
    }
}

private struct ControlSection: Identifiable, Hashable {
    let id: String
    let title: String
    let symbol: String
}

enum PrismSettingsSectionID: String, CaseIterable, Identifiable {
    case general
    case sessions
    case messages
    case mail
    case appearance
    case modes
    case tools
    case providers
    case models
    case generation
    case costs
    case diagnostics
    case shortcuts
    case about
    case core

    var id: String { rawValue }

    static func visibleSections(showCoreSettings: Bool) -> [PrismSettingsSectionID] {
        allCases.filter { $0 != .core || showCoreSettings }
    }

    var title: String {
        switch self {
        case .general: return "Общие"
        case .sessions: return "Сеансы"
        case .messages: return "Сообщения"
        case .mail: return "Почта"
        case .appearance: return "Внешний вид"
        case .modes: return "Режимы Core"
        case .tools: return "Инструменты"
        case .providers: return "Провайдеры"
        case .models: return "Модели"
        case .generation: return "Генерация"
        case .costs: return "Расход"
        case .diagnostics: return "Диагностика"
        case .shortcuts: return "Сочетания клавиш"
        case .about: return "О программе"
        case .core: return "Prism Core"
        }
    }

    var englishTitle: String {
        switch self {
        case .general: return "General"
        case .sessions: return "Sessions"
        case .messages: return "Messages"
        case .mail: return "Mail"
        case .appearance: return "Appearance"
        case .modes: return "Core modes"
        case .tools: return "Tools"
        case .providers: return "Providers"
        case .models: return "Models"
        case .generation: return "Generation"
        case .costs: return "Spend"
        case .diagnostics: return "Diagnostics"
        case .shortcuts: return "Keyboard shortcuts"
        case .about: return "About"
        case .core: return "Prism Core"
        }
    }

    func localizedTitle(in language: AppLanguage) -> String {
        language.localized(russian: title, english: englishTitle)
    }

    func description(in language: AppLanguage) -> String {
        switch self {
        case .general:
            return language.localized(russian: "Язык, режим по умолчанию и поведение приложения при запуске.", english: "Language, default mode, and launch behavior.")
        case .sessions:
            return language.localized(russian: "Поведение списка сеансов и прокрутки диалога.", english: "Session list and conversation scrolling behavior.")
        case .messages:
            return language.localized(russian: "Показ времени сообщений, действий инструментов и поступающих ответов.", english: "Message timestamps, tool activity, and live-response display.")
        case .mail:
            return language.localized(russian: "Учётная запись для инструмента «Почта»: IMAP, SMTP и пароль в Связке ключей.", english: "The account for the Mail tool: IMAP, SMTP, and a Keychain-stored password.")
        case .appearance:
            return language.localized(russian: "Настройте масштаб интерфейса, цвет акцента, размер текста и поле сообщения.", english: "Adjust interface scale, accent, message text size, and composer.")
        case .modes:
            return language.localized(russian: "Пять режимов, поддерживаемых Prism Core. Coder Max — отдельное приложение.", english: "The five modes supported by Prism Core. Coder Max is a separate app.")
        case .tools:
            return language.localized(russian: "Настройки доступа к инструментам задаются отдельно для каждого режима.", english: "Tool access is configured separately for each mode.")
        case .providers:
            return language.localized(russian: "Ключи провайдеров хранятся в Связке ключей; их значения здесь не показываются.", english: "Provider keys are stored in Keychain and are never shown here.")
        case .models:
            return language.localized(russian: "Обновите список из Core и выберите модель для новых запросов.", english: "Refresh the catalog from Core and choose a model for new requests.")
        case .generation:
            return language.localized(russian: "Задайте уровень рассуждений и необязательные ограничения ответа.", english: "Set reasoning effort and optional response limits for new requests.")
        case .costs:
            return language.localized(russian: "Лимит расхода за сессию и предупреждение при его приближении.", english: "Per-session spend limit and the warning when it is approached.")
        case .diagnostics:
            return language.localized(russian: "Записанные ошибки и простые объяснения к ним.", english: "Recorded errors with plain-language explanations.")
        case .shortcuts:
            return language.localized(russian: "Сочетания клавиш, подключённые в текущем интерфейсе.", english: "Keyboard shortcuts currently wired in this interface.")
        case .about:
            return language.localized(russian: "Сведения о текущей сборке Prism.", english: "Information about this Prism build.")
        case .core:
            return language.localized(russian: "Подключение Prism Core и локальная статистика текущего сеанса.", english: "Prism Core connectivity and local usage for the current session.")
        }
    }
    var symbol: String {
        switch self {
        case .general: return "slider.horizontal.3"
        case .sessions: return "clock"
        case .messages: return "text.bubble"
        case .mail: return "envelope"
        case .appearance: return "circle.lefthalf.filled"
        case .modes: return "square.grid.2x2"
        case .tools: return "wrench.and.screwdriver"
        case .providers: return "key"
        case .models: return "cpu"
        case .generation: return "slider.horizontal.3"
        case .costs: return "dollarsign.circle"
        case .diagnostics: return "stethoscope"
        case .shortcuts: return "keyboard"
        case .about: return "info.circle"
        case .core: return "wave.3.right"
        }
    }

    var searchKeywords: String {
        switch self {
        case .general: return "общие general язык language запуск launch режим mode по умолчанию default обновлять обновление refresh sidebar боковая панель"
        case .sessions: return "сеансы sessions сессии прокрутка scroll автопрокрутка auto scroll список list обновить refresh"
        case .messages: return "сообщения messages время timestamp инструмент tools ответ response live поступающий streaming"
        case .mail: return "почта mail email imap smtp сервер host порт port логин username пароль password связка ключей keychain отправитель from ящик mailbox"
        case .appearance: return "внешний вид appearance масштаб zoom scale акцент accent цвет color hex текст font размер size сообщение composer строки lines"
        case .modes: return "режимы modes universal coder mini research automation documents исследование документы"
        case .tools: return "инструменты tools доступ access capability permissions разрешения режим mode web terminal files память memory подтверждение подтверждения одобрение approval approve auto автоматическое автоматически безопасность security"
        case .providers: return "провайдеры поставщики providers api ключ key credentials учётные данные активный маршрут route"
        case .models: return "модели models каталог catalog выбор select provider провайдер маршрут refresh обновить"
        case .generation: return "генерация generation рассуждения reasoning effort токены tokens шаги steps ответ response"
        case .costs: return "расход стоимость cost spend лимит limit бюджет budget деньги usd токены tokens предупреждение warning"
        case .diagnostics: return "диагностика diagnostics ошибки errors журнал log причина cause описание description"
        case .shortcuts: return "клавиши shortcuts keyboard command settings настройки центр center отправить send"
        case .about: return "программа about версия version сборка build prism"
        case .core: return "prism core gateway состояние connection status usage использование счётчик tokens статистика local session"
        }
    }
}

private struct ControlCenterWindow<Content: View>: View {
    let title: String
    let searchPlaceholder: String
    let footerLeft: String
    let footerRight: String
    let sections: [ControlSection]
    let selectedSection: String
    @Binding var searchText: String
    let onSelect: (String) -> Void
    let onClose: () -> Void
    let content: Content

    init(
        title: String,
        searchPlaceholder: String,
        footerLeft: String,
        footerRight: String,
        sections: [ControlSection],
        selectedSection: String,
        searchText: Binding<String>,
        onSelect: @escaping (String) -> Void,
        onClose: @escaping () -> Void,
        @ViewBuilder content: () -> Content
    ) {
        self.title = title
        self.searchPlaceholder = searchPlaceholder
        self.footerLeft = footerLeft
        self.footerRight = footerRight
        self.sections = sections
        self.selectedSection = selectedSection
        self._searchText = searchText
        self.onSelect = onSelect
        self.onClose = onClose
        self.content = content()
    }

    var body: some View {
        ZStack {
            Color.black.opacity(0.68).ignoresSafeArea().onTapGesture(perform: onClose)
            PrismScaledVStack(spacing: 0) {
                PrismScaledHStack(spacing: 12) {
                    PrismScaledHStack(spacing: 8) {
                        Text("◇").prismFont(size: 17).foregroundStyle(Color(hex: "#D6D6D6"))
                        Text(title).prismFont(size: 11, weight: .semibold).foregroundStyle(Color(hex: "#D7D8D5"))
                    }
                    PrismScaledSpacer(minLength: 10)
                    PrismScaledHStack(spacing: 8) {
                        Image(systemName: "magnifyingglass").prismFont(size: 12).foregroundStyle(PrismColors.muted)
                        TextField(searchPlaceholder, text: $searchText)
                            .textFieldStyle(.plain).prismFont(size: 10)
                        Text("⌘K").prismFont(size: 9, design: .monospaced).foregroundStyle(PrismColors.dim)
                    }
                    .prismPadding(.horizontal, 10).prismFrame(width: 300, height: 32)
                    .background(PrismColors.background, in: Capsule())
                    .overlay(Capsule().stroke(Color.white.opacity(0.12), lineWidth: 1))
                    PrismScaledSpacer(minLength: 10)
                    CloseButton(language: .russian, onClose: onClose)
                }
                .prismPadding(.horizontal, 14)
                .prismFrame(height: 48)
                .background(PrismColors.sidebar)
                .overlay(alignment: .bottom) { PrismColors.line.prismFrame(height: 1) }

                PrismScaledHStack(spacing: 0) {
                    PrismScaledVStack(alignment: .leading, spacing: 3) {
                        ForEach(sections) { section in
                            Button { onSelect(section.id) } label: {
                                PrismScaledHStack(spacing: 9) {
                                    Image(systemName: section.symbol).prismFont(size: 11).prismFrame(width: 14)
                                    Text(section.title).prismFont(size: 10.5)
                                    PrismScaledSpacer(minLength: 0)
                                }
                                .foregroundStyle(selectedSection == section.id ? Color(hex: "#D6D6D6") : PrismColors.muted)
                                .prismPadding(.horizontal, 9)
                                .prismFrame(height: 34)
                                .background(selectedSection == section.id ? Color(hex: "#D6D6D6").opacity(0.11) : .clear, in: RoundedRectangle(cornerRadius: 6))
                                .contentShape(Rectangle())
                            }
                            .prismButtonStyle(.plain)
                        }
                        PrismScaledSpacer(minLength: 0)
                    }
                    .prismPadding(.horizontal, 10)
                    .prismPadding(.top, 14)
                    .prismFrame(width: 235)
                    .background(PrismColors.sidebar)
                    Rectangle().fill(PrismColors.line).prismFrame(width: 1)
                    ScrollView {
                        PrismScaledVStack(alignment: .leading, spacing: 18) {
                            PrismScaledHStack(spacing: 7) {
                                Text(title).foregroundStyle(PrismColors.muted)
                                Text("›").foregroundStyle(PrismColors.dim)
                                Text(sections.first(where: { $0.id == selectedSection })?.title ?? "")
                                    .foregroundStyle(Color(hex: "#D6D6D6"))
                            }
                            .prismFont(size: 9, weight: .medium)
                            content
                        }
                        .prismFrame(maxWidth: .infinity, alignment: .leading)
                        .prismPadding(.horizontal, 40)
                        .prismPadding(.top, 25)
                        .prismPadding(.bottom, 32)
                    }
                    .background(PrismColors.background)
                    .prismFrame(maxWidth: .infinity, maxHeight: .infinity)
                }
                .prismFrame(maxWidth: .infinity, maxHeight: .infinity)

                HStack {
                    Text(footerLeft)
                    Spacer()
                    Text(footerRight).lineLimit(1)
                }
                .prismFont(size: 8).foregroundStyle(PrismColors.dim)
                .prismPadding(.horizontal, 13)
                .prismFrame(height: 28)
                .background(PrismColors.composer)
                .overlay(alignment: .top) { PrismColors.line.prismFrame(height: 1) }
            }
            .background(PrismColors.background)
            .clipShape(RoundedRectangle(cornerRadius: 13))
            .overlay(RoundedRectangle(cornerRadius: 13).stroke(Color.white.opacity(0.11), lineWidth: 1))
            .shadow(color: .black.opacity(0.72), radius: 34, y: 16)
            .prismPadding(24)
        }
        .prismFrame(maxWidth: .infinity, maxHeight: .infinity)
        .onExitCommand(perform: onClose)
    }
}

private struct CloseButton: View {
    let language: AppLanguage
    let onClose: () -> Void

    var body: some View {
        Button(action: onClose) {
            Image(systemName: "xmark")
                .prismFont(size: 11, weight: .medium)
                .foregroundStyle(PrismColors.muted)
                .prismFrame(width: 29, height: 29)
                .contentShape(Rectangle())
                .background(Color.clear, in: RoundedRectangle(cornerRadius: 6))
        }
        .prismButtonStyle(.plain)
        .accessibilityLabel(language.localized(russian: "Закрыть", english: "Close"))
    }
}

/// Amber/red strip used by the Command Center, Settings and the composer.
private struct PrismUsageWarningBanner: View {
    let message: String
    let level: PrismUsageWarningLevel
    let language: AppLanguage

    static func tint(for level: PrismUsageWarningLevel, accent: String) -> Color {
        switch level {
        case .normal: return Color(hex: accent)
        case .approaching: return Color(hex: "#D4AE70")
        case .exceeded: return Color(hex: "#D9635A")
        }
    }

    private var color: Color { Self.tint(for: level, accent: "#D6D6D6") }

    private var symbol: String {
        level == .exceeded ? "exclamationmark.octagon" : "exclamationmark.triangle"
    }

    var body: some View {
        PrismScaledHStack(alignment: .top, spacing: 8) {
            Image(systemName: symbol)
                .prismFont(size: 11, weight: .semibold)
                .foregroundStyle(color)
            Text(message)
                .prismFont(size: 10, weight: .medium)
                .foregroundStyle(color)
                .fixedSize(horizontal: false, vertical: true)
            PrismScaledSpacer(minLength: 0)
        }
        .prismPadding(11)
        .prismFrame(maxWidth: .infinity, alignment: .leading)
        .background(color.opacity(0.10), in: RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(color.opacity(0.28), lineWidth: 1))
    }
}

struct ControlCard<Content: View>: View {
    let title: String
    let content: Content

    init(_ title: String, @ViewBuilder content: () -> Content) {
        self.title = title
        self.content = content()
    }

    var body: some View {
        PrismScaledVStack(alignment: .leading, spacing: 0) {
            Text(title).prismFont(size: 11, weight: .semibold).prismPadding(.horizontal, 13).prismPadding(.top, 13).prismPadding(.bottom, 7)
            content
        }
        .background(PrismColors.sidebar)
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color.white.opacity(0.07), lineWidth: 1))
    }
}

struct ControlSettingRow<Control: View>: View {
    let title: String
    let description: String
    let control: Control

    init(_ title: String, _ description: String, @ViewBuilder control: () -> Control) {
        self.title = title
        self.description = description
        self.control = control()
    }

    var body: some View {
        PrismScaledHStack(alignment: .center, spacing: 18) {
            PrismScaledVStack(alignment: .leading, spacing: 4) {
                Text(title).prismFont(size: 10.5, weight: .medium)
                Text(description).prismFont(size: 9).foregroundStyle(PrismColors.dim).fixedSize(horizontal: false, vertical: true)
            }
            PrismScaledSpacer(minLength: 8)
            control
        }
        .prismPadding(.horizontal, 13)
        .prismPadding(.vertical, 11)
        .overlay(alignment: .bottom) { Rectangle().fill(Color.white.opacity(0.055)).prismFrame(height: 1).prismPadding(.horizontal, 13) }
    }
}

/// Numeric field with a stepper for an optional limit.
///
/// An empty field means "no limit" (`nil`) when `allowsEmpty` is true; typing a
/// value clamps it to `range`, so a saved limit is always valid for Core.
private struct PrismOptionalLimitField: View {
    let range: ClosedRange<Int>
    @Binding var value: Int?
    let placeholder: String
    let resetTitle: String?
    var allowsEmpty = true
    @State private var draft: String
    @FocusState private var isFocused: Bool

    init(
        range: ClosedRange<Int>,
        value: Binding<Int?>,
        placeholder: String,
        resetTitle: String? = nil,
        allowsEmpty: Bool = true
    ) {
        self.range = range
        _value = value
        self.placeholder = placeholder
        self.resetTitle = resetTitle
        self.allowsEmpty = allowsEmpty
        _draft = State(initialValue: value.wrappedValue.map(String.init) ?? "")
    }

    var body: some View {
        PrismScaledHStack(spacing: 6) {
            TextField(placeholder, text: $draft)
                .textFieldStyle(.plain)
                .prismFont(size: 10, design: .monospaced)
                .prismPadding(.horizontal, 8)
                .prismFrame(width: 84, height: 26)
                .background(PrismColors.background, in: RoundedRectangle(cornerRadius: 6))
                .overlay(RoundedRectangle(cornerRadius: 6).stroke(PrismColors.line, lineWidth: 1))
                .onSubmit(commit)
                .focused($isFocused)
                .accessibilityLabel(placeholder)
            Stepper("", value: stepperValue, in: range)
                .labelsHidden()
                .controlSize(.small)
            if let resetTitle {
                Button(resetTitle) {
                    value = nil
                    draft = ""
                }
                .prismButtonStyle(.bordered).controlSize(.small)
                .disabled(value == nil)
            }
        }
        .onChange(of: value) { _, newValue in
            let text = newValue.map(String.init) ?? ""
            if draft != text { draft = text }
        }
        .onChange(of: isFocused) { _, focused in
            if !focused { commit() }
        }
    }

    private var stepperValue: Binding<Int> {
        Binding(
            get: { value ?? range.lowerBound },
            set: { setValue($0) }
        )
    }

    private func commit() {
        let trimmed = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty {
            if allowsEmpty {
                value = nil
            } else {
                draft = value.map(String.init) ?? ""
            }
            return
        }
        guard let parsed = Int(trimmed) else {
            draft = value.map(String.init) ?? ""
            return
        }
        setValue(parsed)
    }

    private func setValue(_ raw: Int) {
        let clamped = min(max(raw, range.lowerBound), range.upperBound)
        value = clamped
        draft = String(clamped)
    }
}


#if PRISM_PRIVATE_BETA
private struct PrivateBetaProviderSettingsView: View {
    @ObservedObject var settings: PrivateBetaProviderSettingsModel
    let language: AppLanguage
    @State private var accordionState = PrivateBetaProviderAccordionState()
    @State private var providerPendingDeletion: String?
    @State private var isDeletionConfirmationPresented = false

    var body: some View {
        ControlCard(language.localized(russian: "Провайдеры моделей", english: "Model providers")) {
            PrismScaledVStack(alignment: .leading, spacing: 9) {
                Text(language.localized(
                    russian: "Ключ хранится в Связке ключей. После сохранения загружается список моделей; запрос для проверки ответа модели не отправляется.",
                    english: "Keys stay in macOS Keychain. Saving requests the model list; no model-generation request is sent to verify the key."
                ))
                .prismFont(size: 9).foregroundStyle(PrismColors.dim).fixedSize(horizontal: false, vertical: true)
                .prismPadding(12)

                if settings.distribution.visiblePrivateBetaProviderCards.isEmpty {
                    Text(language.localized(russian: "В этой сборке нет доступных провайдеров с API-ключом.", english: "No API-key providers are enabled in this build."))
                        .prismFont(size: 10).foregroundStyle(PrismColors.muted).prismPadding(12)
                }

                ForEach(settings.distribution.visiblePrivateBetaProviderCards) { provider in
                    let isExpanded = accordionState.isExpanded(providerID: provider.id)
                    VStack(alignment: .leading, spacing: 4) {
                        Button {
                            accordionState.toggle(providerID: provider.id)
                        } label: {
                            PrismScaledHStack(spacing: 10) {
                                Text(provider.title).prismFont(size: 10.5, weight: .medium)
                                PrismScaledSpacer(minLength: 8)
                                Text(providerStatusDescription(provider.id))
                                    .prismFont(size: 9).foregroundStyle(PrismColors.muted).lineLimit(1)
                                Image(systemName: isExpanded ? "chevron.down" : "chevron.right")
                                    .prismFont(size: 9, weight: .semibold)
                                    .foregroundStyle(PrismColors.dim)
                            }
                            .foregroundStyle(Color(hex: "#D6D6D6"))
                            .prismFrame(maxWidth: .infinity, alignment: .leading)
                            .contentShape(Rectangle())
                        }
                        .prismButtonStyle(.plain)
                        .accessibilityIdentifier("prism-provider-card-toggle-\(provider.id)")
                        .accessibilityValue(language.localized(
                            russian: isExpanded ? "Развернуто" : "Свернуто",
                            english: isExpanded ? "Expanded" : "Collapsed"
                        ))

                        if isExpanded {
                            providerFields(provider)
                        }
                    }
                    .prismPadding(10)
                    .background(PrismColors.background, in: RoundedRectangle(cornerRadius: 7))
                    .overlay(RoundedRectangle(cornerRadius: 7).stroke(PrismColors.line, lineWidth: 1))
                }
            }
            .prismPadding(12)
        }
        .confirmationDialog(
            language.localized(russian: "Удалить сохранённый ключ?", english: "Delete the saved key?"),
            isPresented: $isDeletionConfirmationPresented,
            titleVisibility: .visible
        ) {
            Button(language.localized(russian: "Удалить ключ", english: "Delete key"), role: .destructive) {
                guard let providerID = providerPendingDeletion else { return }
                Task { await settings.deleteSavedAPIKey(providerID: providerID) }
                providerPendingDeletion = nil
            }
            Button(language.localized(russian: "Отмена", english: "Cancel"), role: .cancel) {
                providerPendingDeletion = nil
            }
        } message: {
            Text(language.localized(
                russian: "Будет удалён только ключ Prism для выбранного провайдера.",
                english: "Only Prism's saved key for this provider will be removed."
            ))
        }
    }

    @ViewBuilder
    private func providerFields(_ provider: PrismPrivateBetaProviderCardDescriptor) -> some View {
        PrismScaledVStack(alignment: .leading, spacing: 0) {
            if settings.distribution.providerBaseURLEnvironmentName(for: provider.id) != nil {
                ControlSettingRow(
                    language.localized(russian: "Адрес сервера", english: "Base URL"),
                    language.localized(russian: "Защищённый адрес API этого провайдера.", english: "HTTPS address for this provider's API.")
                ) {
                    TextField("https://…", text: Binding(
                        get: { settings.baseURLDrafts[provider.id] ?? "" },
                        set: { settings.baseURLDrafts[provider.id] = $0 }
                    ))
                    .textFieldStyle(.roundedBorder).prismFrame(width: 230)
                }
            }

            if provider.authentication == .apiKey {
                ControlSettingRow(
                    language.localized(russian: "Ключ API", english: "API key"),
                    settings.hasSavedAPIKey(providerID: provider.id)
                        ? language.localized(russian: "Ключ сохранён; его значение скрыто.", english: "A key is saved; its value is hidden.")
                        : language.localized(russian: "Введите ключ для сохранения в Связке ключей.", english: "Enter a key to store it in macOS Keychain.")
                ) {
                    SecureField(language.localized(russian: "Вставьте ключ API", english: "Paste API key"), text: Binding(
                        get: { settings.apiKeyDrafts[provider.id] ?? "" },
                        set: { settings.apiKeyDrafts[provider.id] = $0 }
                    ))
                    .textFieldStyle(.roundedBorder).prismFrame(width: 230)
                }
            }

            Text(providerStatusDescription(provider.id))
                .prismFont(size: 9).foregroundStyle(PrismColors.muted).fixedSize(horizontal: false, vertical: true)
                .prismPadding(.horizontal, 12).prismPadding(.vertical, 8)

            if let checkText = providerCheckDescription(provider.id) {
                Text(checkText)
                    .prismFont(size: 9)
                    .foregroundStyle(PrismColors.muted)
                    .fixedSize(horizontal: false, vertical: true)
                    .prismPadding(.horizontal, 12).prismPadding(.bottom, 8)
            }

            PrismScaledHStack(spacing: 8) {
                Button {
                    Task { await settings.saveAndUse(providerID: provider.id) }
                } label: {
                    if settings.applyingProviderIDs.contains(provider.id) {
                        ProgressView().controlSize(.small)
                    } else {
                        Text(language.localized(russian: "Сохранить и выбрать", english: "Save and activate"))
                    }
                }
                .prismButtonStyle(.borderedProminent).controlSize(.small)
                .disabled(settings.applyingProviderIDs.contains(provider.id))

                Button {
                    Task { await settings.checkKey(providerID: provider.id) }
                } label: {
                    if settings.checkingProviderIDs.contains(provider.id) {
                        ProgressView().controlSize(.small)
                    } else {
                        Text(language.localized(russian: "Проверить ключ", english: "Check key"))
                    }
                }
                .prismButtonStyle(.bordered).controlSize(.small)
                .disabled(settings.checkingProviderIDs.contains(provider.id)
                          || settings.applyingProviderIDs.contains(provider.id))

                if settings.isActive(providerID: provider.id) {
                    Button(language.localized(russian: "Отключить", english: "Disable provider")) {
                        Task { await settings.deactivate(providerID: provider.id) }
                    }
                    .prismButtonStyle(.bordered).controlSize(.small)
                    .disabled(settings.applyingProviderIDs.contains(provider.id))
                }

                if settings.hasSavedAPIKey(providerID: provider.id) {
                    Button(language.localized(russian: "Удалить ключ…", english: "Delete saved key…"), role: .destructive) {
                        providerPendingDeletion = provider.id
                        isDeletionConfirmationPresented = true
                    }
                    .prismButtonStyle(.bordered).controlSize(.small)
                    .disabled(settings.applyingProviderIDs.contains(provider.id))
                }
                PrismScaledSpacer(minLength: 0)
            }
            .prismPadding(.horizontal, 12).prismPadding(.bottom, 12)
        }
    }

    private func providerCheckDescription(_ providerID: String) -> String? {
        if settings.checkingProviderIDs.contains(providerID) {
            return language.localized(russian: "Проверяем ключ и связь с сервером…", english: "Checking the key and the provider endpoint…")
        }
        guard let result = settings.checkResults[providerID] else { return nil }
        switch result.status {
        case "ok":
            return language.localized(
                russian: "Сервер отвечает, доступно моделей: \(result.models).",
                english: "The endpoint responded; models available: \(result.models)."
            )
        case "unauthorized":
            return language.localized(russian: "Сервер отклонил ключ (нет доступа).", english: "The provider rejected the key (unauthorized).")
        case "unreachable":
            return language.localized(russian: "Сервер не ответил: нет связи или запрос заблокирован.", english: "No response: the endpoint is unreachable or the request was blocked.")
        case "no_key":
            return language.localized(russian: "Ключ не введён.", english: "No key was provided.")
        default:
            return language.localized(russian: "Проверка для этого провайдера недоступна.", english: "This provider cannot be checked.")
        }
    }

    private func providerStatusDescription(_ providerID: String) -> String {
        if settings.applyingProviderIDs.contains(providerID) {
            return language.localized(russian: "Обновляются локальные настройки Core…", english: "Updating local Core settings…")
        }
        if let status = settings.status[providerID] {
            switch status {
            case .keyRequired:
                return language.localized(russian: "Для выбора провайдера сначала сохраните ключ API.", english: "Save an API key before activating this provider.")
            case .configuredUnverified:
                return language.localized(russian: "Провайдер выбран; реальный запрос к модели не выполнялся.", english: "Provider is active; no live model request has verified it.")
            case .invalidConfiguration:
                return language.localized(russian: "Проверьте адрес API: требуется безопасный HTTPS-адрес.", english: "The API address is invalid; use a secure HTTPS address.")
            case .deactivated:
                return language.localized(russian: "Провайдер отключён; ключ остался в Связке ключей.", english: "Provider disabled; the saved key remains in Keychain.")
            case .keyRemoved:
                return language.localized(russian: "Ключ удалён из Связки ключей.", english: "The provider key was removed from Keychain.")
            case .activationFailed:
                return language.localized(russian: "Не удалось выбрать провайдера; прежний выбор восстановлен.", english: "Activation failed; the previous provider was restored.")
            case .restartFailed:
                return language.localized(russian: "Core не перезапущен; прежний выбор восстановлен.", english: "Gateway restart failed; the previous provider was restored.")
            case .storageFailed:
                return language.localized(russian: "Не удалось безопасно обновить ключ в Связке ключей.", english: "Could not safely update the key in macOS Keychain.")
            }
        }
        if settings.isActive(providerID: providerID) {
            return language.localized(russian: "Провайдер выбран; реальный запрос к модели не выполнялся.", english: "Provider is active; no live model request has verified it.")
        }
        return settings.hasSavedAPIKey(providerID: providerID)
            ? language.localized(russian: "Ключ сохранён; провайдер не выбран.", english: "API key saved; provider is not active.")
            : language.localized(russian: "Ключ API ещё не сохранён.", english: "No API key has been saved.")
    }
}
#endif

/// Opens Settings on a specific section.
///
/// The Command Center promises "Change" next to the spend limit, so the panel
/// has to land on that card instead of the general tab.
enum PrismSettingsRoute {
    /// Read only from the settings view's initializer, which runs on the main
    /// thread; the value is consumed once and cleared.
    private(set) static var pendingSection: PrismSettingsSectionID?

    @MainActor
    static func open(_ section: PrismSettingsSectionID, in model: PrismAppModel) {
        pendingSection = section
        if model.activeOverlay == .settings {
            model.closeOverlay()
        }
        model.openSettings()
    }

    static func takePendingSection() -> PrismSettingsSectionID? {
        defer { pendingSection = nil }
        return pendingSection
    }
}

struct SettingsView: View {
    @ObservedObject var model: PrismAppModel
    @EnvironmentObject private var appearance: PrismAppearanceStore
    @EnvironmentObject private var ui: PrismWorkspacePreferences
    @ObservedObject private var hotKeys = PrismGlobalHotKeyCenter.shared
    var onClose: () -> Void = {}
    @State private var selectedSection = PrismSettingsRoute.takePendingSection()?.rawValue ?? "general"
    @State private var searchText = ""
    @State private var selectedCoreCapabilityMode: CoreModeID = .universal
    @State private var customAccentDraft = ""
    // Pending picks for the new-chat defaults: nothing is saved until Apply is
    // pressed, so a stray menu click cannot change every future chat.
    @State private var draftDefaultChatModel: PrismModelSelection?
    @State private var draftDefaultChatReasoning: PrismReasoningLevel?
    @State private var defaultChatDraftSeeded = false
    @State private var presetNameDraft = ""
    @State private var customAccentError = false
    @State private var diagnosticsErrorsExpanded = true
    @State private var diagnosticsDescriptionsExpanded = false
    @State private var diagnosticsPeriod: PrismDiagnosticsPeriod = .all
    @State private var diagnosticsSearch = ""
    @State private var showsVersionSheet = false
    @State private var showsReleaseNotesSheet = false
    @State private var versionCheckMessage: String?
    @State private var releaseNotesText: String?
    @State private var usageLimitDraft = ""
    @State private var usageLimitError: String?

    private var sections: [ControlSection] {
        PrismSettingsSectionID.visibleSections(showCoreSettings: model.showsPrismCoreSettings).map { section in
            ControlSection(id: section.rawValue, title: section.localizedTitle(in: model.language), symbol: section.symbol)
        }
    }

    var body: some View {
        ControlCenterWindow(
            title: model.language.localized(russian: "Настройки", english: "Settings"),
            searchPlaceholder: model.language.localized(russian: "Поиск в настройках…", english: "Search settings…"),
            footerLeft: model.language.localized(russian: "Настройки Prism", english: "Prism settings"),
            footerRight: model.language.localized(russian: "Язык и акцент сохраняются локально", english: "Language and accent are saved locally"),
            sections: sections,
            selectedSection: selectedSection,
            searchText: $searchText,
            onSelect: {
                let section = PrismSettingsSectionID(rawValue: $0) ?? .general
                selectedSection = section.rawValue
                searchText = ""
                switch section {
                case .core:
                    Task {
                        await model.refreshSessions()
                        await model.refreshUsageSnapshot()
                    }
                case .tools:
                    selectedCoreCapabilityMode = model.selectedMode
                    let mode = selectedCoreCapabilityMode
                    Task { await model.refreshAvailableToolCapabilities(for: mode) }
                case .providers:
#if PRISM_PRIVATE_BETA
                    model.preparePrivateBetaProviderSettings()
#endif
                    break
                default:
                    break
                }
            },
            onClose: onClose
        ) {
            PrismScaledVStack(alignment: .leading, spacing: 15) {
                Text(sectionHeading).prismFont(size: 21, weight: .semibold).tracking(-0.3)
                Text(sectionDescription).prismFont(size: 10.5).foregroundStyle(PrismColors.muted).fixedSize(horizontal: false, vertical: true)
                if shouldShowNoSearchResult {
                    Text(model.language.localized(russian: "Совпадений в этом разделе нет.", english: "No matches in this section."))
                        .prismFont(size: 10).foregroundStyle(PrismColors.muted).prismPadding(.vertical, 20)
                } else {
                    settingsContent
                        // Rebuilds the card layer when the theme flips back to
                        // "Match system" instead of reusing the light layers.
                        .id(PrismAppearanceRefresh.identity(appearance.mode))
                }
            }
            .onAppear {
                if customAccentDraft.isEmpty { customAccentDraft = model.customAccentHex.isEmpty ? model.theme.accent : model.customAccentHex }
            }
            .sheet(isPresented: $showsVersionSheet) {
                versionSheetContent
            }
            .sheet(isPresented: $showsReleaseNotesSheet) {
                releaseNotesSheetContent
            }
        }
        .onAppear { seedDefaultChatDraft() }
    }

    /// Keeps the pending picks in step with what is actually saved until the
    /// person presses Apply. `force` also resets a dirty draft (Cancel).
    private func seedDefaultChatDraft(force: Bool = false) {
        guard force || !defaultChatDraftSeeded else { return }
        draftDefaultChatModel = model.defaultChatSettings.modelSelection
        draftDefaultChatReasoning = model.defaultChatSettings.reasoningLevel
        defaultChatDraftSeeded = true
    }

    private func presetSummaryText(_ preset: PrismSettingsPreset) -> String {
        var parts: [String] = []
        if let selection = preset.modelSelection { parts.append(selection.modelID) }
        if let level = preset.reasoningLevel { parts.append(reasoningLevelTitle(level)) }
        if let steps = preset.maxToolSteps { parts.append("\(steps)") }
        if let tokens = preset.maxResponseTokens { parts.append("\(tokens)") }
        return parts.isEmpty
            ? model.language.localized(russian: "Настройки по умолчанию", english: "Default settings")
            : parts.joined(separator: " · ")
    }

    private var defaultChatDraftDirty: Bool {
        draftDefaultChatModel != model.defaultChatSettings.modelSelection
            || draftDefaultChatReasoning != model.defaultChatSettings.reasoningLevel
    }

    private func applyDefaultChatDraft() {
        if let selection = draftDefaultChatModel {
            _ = model.setDefaultChatModel(
                providerID: selection.providerID,
                modelID: selection.modelID
            )
        } else {
            model.clearDefaultChatModel()
        }
        model.setDefaultChatReasoningLevel(draftDefaultChatReasoning)
        seedDefaultChatDraft(force: true)
    }

    private var selectedSettingsSectionID: PrismSettingsSectionID {
        PrismSettingsSectionID(rawValue: selectedSection) ?? .general
    }

    private var sectionHeading: String {
        selectedSettingsSectionID.localizedTitle(in: model.language)
    }

    private var sectionDescription: String {
        selectedSettingsSectionID.description(in: model.language)
    }

    private var currentVersionInfo: PrismVersionInfo { PrismVersionInfo.current }

    /// Live threshold of the long-task notifier, persisted under the key the
    /// model reads at launch so the choice survives a restart.
    private var longTaskThresholdSeconds: Binding<Int?> {
        Binding(
            get: { Int(model.longTaskNotifications.threshold.rounded()) },
            set: { newValue in
                let seconds = min(max(newValue ?? Int(PrismLongTaskMonitor.defaultThreshold), 5), 3_600)
                model.longTaskNotifications.setThreshold(TimeInterval(seconds))
                PrismDistributionConfiguration.applicationPreferences.set(
                    TimeInterval(seconds),
                    forKey: PrismAppModel.longTaskNotificationThresholdKey
                )
            }
        )
    }


    private var versionSheetContent: some View {
        PrismScaledVStack(alignment: .leading, spacing: 12) {
            Text(model.language.localized(russian: "Версия", english: "Version"))
                .prismFont(size: 16, weight: .semibold)
            Text(model.language.localized(russian: "Текущая версия Prism Agent", english: "Current Prism Agent version"))
                .prismFont(size: 9).foregroundStyle(PrismColors.muted)
            Text(currentVersionInfo.displayText)
                .prismFont(size: 13, weight: .medium, design: .monospaced)
                .textSelection(.enabled)
            PrismScaledHStack(spacing: 8) {
                Button(model.language.localized(russian: "Проверить обновления", english: "Check for updates")) {
                    versionCheckMessage = PrismUpdateChecker.message(
                        for: PrismUpdateChecker.check(current: currentVersionInfo),
                        language: model.language
                    )
                }
                .prismButtonStyle(.bordered).controlSize(.small)
                PrismScaledSpacer(minLength: 0)
            }
            if let versionCheckMessage {
                Text(versionCheckMessage)
                    .prismFont(size: 10, weight: .medium).foregroundStyle(PrismColors.muted)
                    .textSelection(.enabled)
            }
            Text(model.language.localized(
                russian: "Проверка обновлений работает без сети: приложение не скачивает и не устанавливает новые версии.",
                english: "The update check works offline: the app does not download or install new versions."
            ))
            .prismFont(size: 9).foregroundStyle(PrismColors.dim)
            .fixedSize(horizontal: false, vertical: true)
            PrismScaledHStack {
                PrismScaledSpacer(minLength: 0)
                Button(model.language.localized(russian: "Закрыть", english: "Close")) {
                    showsVersionSheet = false
                }
                .prismButtonStyle(.bordered).controlSize(.small)
            }
        }
        .prismPadding(20)
        .prismFrame(width: 480, alignment: .leading)
        .background(PrismColors.background)
    }

    private var releaseNotesSheetContent: some View {
        PrismScaledVStack(alignment: .leading, spacing: 10) {
            Text(model.language.localized(russian: "Что нового", english: "What's new"))
                .prismFont(size: 16, weight: .semibold)
            Text(currentVersionInfo.releaseNotesFileName)
                .prismFont(size: 9, design: .monospaced).foregroundStyle(PrismColors.dim)
            if let releaseNotesText {
                ScrollView {
                    Text(releaseNotesText)
                        .prismFont(size: 10)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                        .prismFrame(maxWidth: .infinity, alignment: .leading)
                }
                .prismFrame(height: 360)
            } else {
                Text(model.language.localized(russian: "Описание версии не найдено", english: "Version notes not found"))
                    .prismFont(size: 11).foregroundStyle(PrismColors.muted)
            }
            PrismScaledHStack {
                PrismScaledSpacer(minLength: 0)
                Button(model.language.localized(russian: "Закрыть", english: "Close")) {
                    showsReleaseNotesSheet = false
                }
                .prismButtonStyle(.bordered).controlSize(.small)
            }
        }
        .prismPadding(20)
        .prismFrame(width: 560, alignment: .leading)
        .background(PrismColors.background)
    }

    private var shouldShowNoSearchResult: Bool {
        let query = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else { return false }
        return !selectedSettingsSectionID.searchKeywords.localizedCaseInsensitiveContains(query)
    }

    @ViewBuilder
    private var settingsContent: some View {
        switch selectedSettingsSectionID {
        case .general:
            ControlCard(model.language.localized(russian: "Язык интерфейса", english: "Interface language")) {
                ControlSettingRow(
                    model.language.localized(russian: "Язык", english: "Language"),
                    model.language.localized(russian: "Применяется ко всему интерфейсу.", english: "Applies throughout the interface.")
                ) {
                    Picker(model.language.localized(russian: "Язык", english: "Language"), selection: $model.language) {
                        ForEach(AppLanguage.allCases) { language in Text(language.rawValue).tag(language) }
                    }
                    .labelsHidden().pickerStyle(.menu).prismFrame(width: 130, alignment: .trailing)
                }
            }
            ControlCard(model.language.localized(russian: "Запуск и поведение", english: "Startup and behavior")) {
                ControlSettingRow(
                    model.language.localized(russian: "Режим по умолчанию", english: "Default mode"),
                    model.language.localized(russian: "Применяется к новой сессии.", english: "Used for new sessions.")
                ) {
                    Picker(model.language.localized(russian: "Режим по умолчанию", english: "Default mode"), selection: $model.defaultMode) {
                        ForEach(CoreModeID.allCases) { mode in Text(mode.title).tag(mode) }
                    }
                    .labelsHidden().pickerStyle(.menu).prismFrame(width: 150, alignment: .trailing)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Обновлять сессии при запуске", english: "Refresh sessions on launch"),
                    model.language.localized(russian: "Запрашивать список у Prism Gateway при старте.", english: "Request the session list from Prism Gateway at startup.")
                ) {
                    Toggle(model.language.localized(russian: "Обновлять сессии при запуске", english: "Refresh sessions on launch"), isOn: $model.refreshSessionsOnLaunch)
                        .labelsHidden().prismToggleStyle().controlSize(.small)
                }
            }
            let defaultChatOptions = PrismModeDefaultModelOptions(
                providers: model.availableModelProviders,
                language: model.language
            )
            ControlCard(model.language.localized(russian: "Модель для новых чатов", english: "Model for new chats")) {
                ControlSettingRow(
                    model.language.localized(russian: "Модель по умолчанию", english: "Default model"),
                    defaultChatOptions.isEmpty
                        ? model.language.localized(
                            russian: "Сначала загрузите список моделей в разделе «Модели».",
                            english: "Load the model list in the Models section first."
                        )
                        : model.language.localized(
                            russian: "Модель, с которой начинается новый чат.",
                            english: "The model a new chat starts with."
                        )
                ) {
                    if !defaultChatOptions.isEmpty {
                        Menu {
                            Button {
                                draftDefaultChatModel = nil
                            } label: {
                                Text(model.language.localized(russian: "Не задана", english: "Not set"))
                            }
                            Divider()
                            ForEach(defaultChatOptions.options) { option in
                                Button {
                                    draftDefaultChatModel = PrismModelSelection(
                                        providerID: option.providerID,
                                        modelID: option.modelID,
                                        providerName: option.providerName
                                    )
                                } label: {
                                    HStack {
                                        Text(option.title)
                                        PrismScaledSpacer(minLength: 8)
                                        Text(option.subtitle)
                                    }
                                }
                            }
                        } label: {
                            Label(
                                defaultChatOptions.label(
                                    for: draftDefaultChatModel,
                                    language: model.language
                                ),
                                systemImage: "chevron.up.chevron.down"
                            )
                            .lineLimit(1)
                        }
                        .menuStyle(.borderlessButton)
                        .prismFrame(width: 220, alignment: .trailing)
                        .accessibilityIdentifier("prism-default-chat-model")
                    }
                }
                ControlSettingRow(
                    model.language.localized(russian: "Уровень размышления", english: "Reasoning level"),
                    model.language.localized(
                        russian: "Уровень рассуждений для новых чатов.",
                        english: "Reasoning effort for new chats."
                    )
                ) {
                    Picker(
                        model.language.localized(russian: "Уровень размышления", english: "Reasoning level"),
                        selection: Binding<PrismReasoningLevel?>(
                            get: { draftDefaultChatReasoning },
                            set: { draftDefaultChatReasoning = $0 }
                        )
                    ) {
                        Text(model.language.localized(
                            russian: "Как в настройках генерации",
                            english: "Same as generation settings"
                        ))
                        .tag(PrismReasoningLevel?.none)
                        ForEach(PrismReasoningLevel.allCases) { level in
                            Text(reasoningLevelTitle(level)).tag(PrismReasoningLevel?.some(level))
                        }
                    }
                    .labelsHidden().pickerStyle(.menu).prismFrame(width: 170, alignment: .trailing)
                    .accessibilityIdentifier("prism-default-chat-reasoning")
                }
                ControlSettingRow(
                    model.language.localized(russian: "Применение", english: "Apply"),
                    defaultChatDraftDirty
                        ? model.language.localized(
                            russian: "Выбор ещё не применён: новые чаты откроются с прежними значениями.",
                            english: "The selection is not applied yet: new chats still open with the previous values."
                        )
                        : model.language.localized(
                            russian: "Сохранённые значения действуют для новых чатов.",
                            english: "Saved values are used for new chats."
                        )
                ) {
                    PrismScaledHStack(spacing: 8) {
                        Button(model.language.localized(russian: "Отменить", english: "Cancel")) {
                            seedDefaultChatDraft(force: true)
                        }
                        .prismButtonStyle(.bordered).controlSize(.small)
                        .disabled(!defaultChatDraftDirty)
                        Button(model.language.localized(russian: "Применить", english: "Apply")) {
                            applyDefaultChatDraft()
                        }
                        .prismButtonStyle(.borderedProminent).controlSize(.small)
                        .disabled(!defaultChatDraftDirty)
                        .accessibilityIdentifier("prism-default-chat-apply")
                    }
                }
                Text(model.language.localized(
                    russian: "Настройка применяется только к новым чатам. Уже открытые и сохранённые чаты сохраняют выбранную в них модель и уровень.",
                    english: "This setting applies only to new chats. Open and saved chats keep the model and level chosen in them."
                ))
                .prismFont(size: 9).foregroundStyle(PrismColors.dim)
                .fixedSize(horizontal: false, vertical: true)
                .prismPadding(.horizontal, 13).prismPadding(.top, 2).prismPadding(.bottom, 12)
            }
            ControlCard(model.language.localized(russian: "Ограничения и уведомления", english: "Limits and notifications")) {
                ControlSettingRow(
                    model.language.localized(russian: "Максимум шагов инструментов", english: "Maximum tool steps"),
                    model.language.localized(
                        russian: "Необязательный предел; пустое поле означает отсутствие ограничения.",
                        english: "Optional limit; an empty field means no limit."
                    )
                ) {
                    PrismOptionalLimitField(
                        range: 1...100,
                        value: $model.generationSettings.maxToolSteps,
                        placeholder: model.language.localized(russian: "Без ограничения", english: "No limit"),
                        resetTitle: model.language.localized(russian: "Сбросить", english: "Reset")
                    )
                    .accessibilityIdentifier("prism-max-tool-steps")
                }
                ControlSettingRow(
                    model.language.localized(russian: "Максимум токенов ответа", english: "Maximum response tokens"),
                    model.language.localized(
                        russian: "Необязательный предел; пустое поле означает отсутствие ограничения.",
                        english: "Optional limit; an empty field means no limit."
                    )
                ) {
                    PrismOptionalLimitField(
                        range: 128...32_768,
                        value: $model.generationSettings.maxResponseTokens,
                        placeholder: model.language.localized(russian: "Без ограничения", english: "No limit"),
                        resetTitle: model.language.localized(russian: "Сбросить", english: "Reset")
                    )
                    .accessibilityIdentifier("prism-max-response-tokens")
                }
                ControlSettingRow(
                    model.language.localized(russian: "Порог уведомления о долгой задаче", english: "Long-task notification threshold"),
                    model.language.localized(
                        russian: "Значение в секундах. Уведомление приходит, если задача выполняется дольше указанного времени.",
                        english: "Value in seconds. A notification arrives when a task runs longer than this."
                    )
                ) {
                    PrismOptionalLimitField(
                        range: 5...3_600,
                        value: longTaskThresholdSeconds,
                        placeholder: model.language.localized(russian: "Секунды", english: "Seconds"),
                        resetTitle: nil,
                        allowsEmpty: false
                    )
                    .accessibilityIdentifier("prism-long-task-threshold")
                }
            }
            ControlCard(model.language.localized(russian: "Пресеты настроек", english: "Settings presets")) {
                ControlSettingRow(
                    model.language.localized(russian: "Название", english: "Name"),
                    model.language.localized(
                        russian: "Сохранит модель, уровень и лимиты из этого блока под указанным именем.",
                        english: "Saves the model, level and limits from this block under the given name."
                    )
                ) {
                    PrismScaledHStack(spacing: 8) {
                        TextField(model.language.localized(russian: "Например, Работа", english: "For example, Work"), text: $presetNameDraft)
                            .textFieldStyle(.roundedBorder)
                            .prismFrame(width: 180)
                        Button(model.language.localized(russian: "Сохранить", english: "Save")) {
                            if model.saveCurrentSettingsAsPreset(named: presetNameDraft) != nil {
                                presetNameDraft = ""
                            }
                        }
                        .prismButtonStyle(.bordered).controlSize(.small)
                        .disabled(presetNameDraft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    }
                }
                if model.settingsPresets.isEmpty {
                    Text(model.language.localized(russian: "Пресетов пока нет.", english: "No presets yet."))
                        .prismFont(size: 9).foregroundStyle(PrismColors.muted)
                        .prismPadding(.horizontal, 13).prismPadding(.vertical, 6)
                } else {
                    ForEach(model.settingsPresets) { preset in
                        ControlSettingRow(preset.name, presetSummaryText(preset)) {
                            PrismScaledHStack(spacing: 6) {
                                Button(model.language.localized(russian: "Применить", english: "Apply")) {
                                    model.applySettingsPreset(id: preset.id)
                                    seedDefaultChatDraft(force: true)
                                }
                                .prismButtonStyle(.bordered).controlSize(.small)
                                Button(model.language.localized(russian: "Удалить", english: "Delete")) {
                                    model.deleteSettingsPreset(id: preset.id)
                                }
                                .prismButtonStyle(.borderless).controlSize(.small)
                            }
                        }
                    }
                }
            }
        case .sessions:
            ControlCard(model.language.localized(russian: "Отображение сессий", english: "Session display")) {
                ControlSettingRow(
                    model.language.localized(russian: "Показывать боковую панель при запуске", english: "Show sidebar on launch"),
                    model.language.localized(russian: "Список сессий останется свёрнутым, если выключить.", english: "The session list starts collapsed when this is off.")
                ) {
                    Toggle(model.language.localized(russian: "Показывать боковую панель", english: "Show sidebar"), isOn: $model.showSidebarOnLaunch)
                        .labelsHidden().prismToggleStyle().controlSize(.small)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Автопрокрутка к последнему сообщению", english: "Auto-scroll to the latest message"),
                    model.language.localized(russian: "При выключении новые фрагменты ответа не меняют позицию прокрутки.", english: "When off, arriving response chunks do not move the scroll position.")
                ) {
                    Toggle(model.language.localized(russian: "Автопрокрутка", english: "Auto-scroll"), isOn: $model.autoScrollToLatest)
                        .labelsHidden().prismToggleStyle().controlSize(.small)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Загружено сессий", english: "Loaded sessions"),
                    model.language.localized(russian: "Число записей в текущем списке приложения.", english: "Entries currently loaded in the app.")
                ) {
                    Text("\(model.sessions.count)").prismFont(size: 10, weight: .semibold).monospacedDigit()
                }
                ControlSettingRow(
                    model.language.localized(russian: "Обновить список сейчас", english: "Refresh the list now"),
                    model.language.localized(russian: "Запросить актуальные сессии у Gateway.", english: "Request current sessions from Gateway.")
                ) {
                    Button {
                        Task { await model.refreshSessions() }
                    } label: {
                        if model.isRefreshingSessions { ProgressView().controlSize(.small) }
                        else { Text(model.language.localized(russian: "Обновить", english: "Refresh")) }
                    }
                    .prismButtonStyle(.bordered).controlSize(.small).disabled(model.isRefreshingSessions)
                }
            }
            if let error = model.sessionStateError {
                Text(model.language.localized(russian: "Ошибка списка сессий: ", english: "Session list error: ") + error)
                    .prismFont(size: 10).foregroundStyle(.red).textSelection(.enabled)
            }
        case .messages:
            ControlCard(model.language.localized(russian: "Показ сообщений", english: "Message display")) {
                ControlSettingRow(
                    model.language.localized(russian: "Показывать сообщения инструментов", english: "Show tool messages"),
                    model.language.localized(russian: "Включает строки активности инструментов и выполненных команд.", english: "Includes tool activity and executed-command rows.")
                ) {
                    Toggle(model.language.localized(russian: "Сообщения инструментов", english: "Tool messages"), isOn: $model.showToolMessages)
                        .labelsHidden().prismToggleStyle().controlSize(.small)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Показывать время сообщений", english: "Show message times"),
                    model.language.localized(russian: "Отображает время, если оно предоставлено историей сеанса.", english: "Shows time when supplied by session history.")
                ) {
                    Toggle(model.language.localized(russian: "Время сообщений", english: "Message times"), isOn: $model.showMessageTimestamps)
                        .labelsHidden().prismToggleStyle().controlSize(.small)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Показывать ответ по мере поступления", english: "Show live response"),
                    model.language.localized(russian: "При выключении текст появляется только после завершения ответа.", english: "When off, text appears only after the response completes.")
                ) {
                    Toggle(model.language.localized(russian: "Живой ответ", english: "Live response"), isOn: $model.showLiveResponse)
                        .labelsHidden().prismToggleStyle().controlSize(.small)
                }
            }
        case .mail:
            PrismMailSettingsView(service: model.service, language: model.language)
        case .appearance:
            ControlCard(model.language.localized(russian: "Тема и окно", english: "Theme and window")) {
                ControlSettingRow(
                    model.language.localized(russian: "Тема оформления", english: "Appearance"),
                    model.language.localized(
                        russian: "«Как в системе» следует оформлению macOS, включая светлую тему.",
                        english: "“Match system” follows the macOS appearance, including Light."
                    )
                ) {
                    Picker(
                        model.language.localized(russian: "Тема оформления", english: "Appearance"),
                        selection: $appearance.mode
                    ) {
                        ForEach(PrismAppearanceMode.allCases) { mode in
                            Text(mode.title(in: model.language)).tag(mode)
                        }
                    }
                    .labelsHidden().pickerStyle(.menu).prismFrame(width: 150, alignment: .trailing)
                    .accessibilityIdentifier("prism-appearance-mode")
                }
                ControlSettingRow(
                    model.language.localized(russian: "Компактный режим окна", english: "Compact window mode"),
                    model.language.localized(
                        russian: "Сужает окно, скрывает список чатов и уменьшает отступы. ⇧⌘C.",
                        english: "Narrows the window, hides the chat list and tightens spacing. ⇧⌘C."
                    )
                ) {
                    Toggle(model.language.localized(russian: "Компактный режим", english: "Compact mode"), isOn: $ui.isCompactWindow)
                        .labelsHidden().prismToggleStyle().controlSize(.small)
                        .accessibilityIdentifier("prism-compact-window-setting")
                }
            }
            ControlCard(model.language.localized(russian: "Рабочая область", english: "Chat workspace")) {
                ControlSettingRow(
                    model.language.localized(russian: "Вид чата", english: "Chat view"),
                    ui.chatLayout.detail(in: model.language)
                ) {
                    Picker(
                        model.language.localized(russian: "Вид чата", english: "Chat view"),
                        selection: $ui.chatLayout
                    ) {
                        ForEach(PrismChatLayout.allCases) { layout in
                            Text(layout.title(in: model.language)).tag(layout)
                        }
                    }
                    .labelsHidden()
                    .pickerStyle(.segmented)
                    .prismFrame(width: 210)
                    .accessibilityIdentifier("prism-chat-layout-setting")
                }
            }
            ControlCard(model.language.localized(russian: "Масштаб интерфейса", english: "Interface scale")) {
                ControlSettingRow(
                    model.language.localized(russian: "Размер элементов", english: "Interface size"),
                    model.language.localized(
                        russian: "Отдельно меняет размеры текста, отступов и элементов.",
                        english: "Adjusts text, spacing, and controls individually instead of scaling one page layer."
                    )
                ) {
                    PrismScaledHStack(spacing: 6) {
                        Button { model.zoomOut() } label: {
                            Image(systemName: "minus").prismFrame(width: 18, height: 18)
                        }
                        .prismButtonStyle(.bordered).controlSize(.small)
                        .disabled(model.interfaceScale <= PrismInterfaceScale.minimum + 0.001)
                        .accessibilityLabel(model.language.localized(russian: "Уменьшить интерфейс", english: "Zoom Out"))
                        Text("\(Int((model.interfaceScale * 100).rounded()))%")
                            .prismFont(size: 9, design: .monospaced).monospacedDigit().prismFrame(width: 40)
                        Button { model.zoomIn() } label: {
                            Image(systemName: "plus").prismFrame(width: 18, height: 18)
                        }
                        .prismButtonStyle(.bordered).controlSize(.small)
                        .disabled(model.interfaceScale >= PrismInterfaceScale.maximum - 0.001)
                        .accessibilityLabel(model.language.localized(russian: "Увеличить интерфейс", english: "Zoom In"))
                        Button(model.language.localized(russian: "Сбросить", english: "Reset")) {
                            model.interfaceScale = 1.0
                        }
                        .prismButtonStyle(.bordered).controlSize(.small)
                    }
                }
            }
            ControlCard(model.language.localized(russian: "Цвет акцента", english: "Accent color")) {
                PrismScaledVStack(alignment: .leading, spacing: 12) {
                    Text(model.language.localized(russian: "Готовые оттенки", english: "Preset colors"))
                        .prismFont(size: 9, weight: .medium).foregroundStyle(PrismColors.muted)
                    LazyVGrid(columns: Array(repeating: GridItem(.fixed(PrismInterfaceScale.metric(34, at: model.interfaceScale)), spacing: PrismInterfaceScale.metric(8, at: model.interfaceScale)), count: 8), alignment: .leading, spacing: PrismInterfaceScale.metric(9, at: model.interfaceScale)) {
                        ForEach(AccentPreset.allCases) { preset in
                            let color = Color(hex: ThemeTokens.forPreset(preset).accent)
                            let selected = model.customAccentHex.isEmpty && model.accent == preset
                            Button {
                                model.accent = preset
                                model.customAccentHex = ""
                                customAccentDraft = ThemeTokens.forPreset(preset).accent
                                customAccentError = false
                            } label: {
                                ZStack {
                                    Circle().fill(color).prismFrame(width: 25, height: 25)
                                    Circle().stroke(selected ? color : Color.white.opacity(0.20), lineWidth: selected ? 2 : 1)
                                        .prismFrame(width: selected ? 32 : 27, height: selected ? 32 : 27)
                                }
                                .prismFrame(width: 34, height: 34)
                                .contentShape(Rectangle())
                            }
                            .prismButtonStyle(.plain)
                            .help(preset.title(in: model.language) + " · " + ThemeTokens.forPreset(preset).accent)
                            .accessibilityLabel(preset.title(in: model.language))
                            .accessibilityAddTraits(selected ? .isSelected : [])
                        }
                    }
                    Rectangle().fill(PrismColors.line).prismFrame(height: 1).prismPadding(.vertical, 2)
                    Text(model.language.localized(russian: "Свой цвет · HEX", english: "Custom color · HEX"))
                        .prismFont(size: 10, weight: .medium)
                    PrismScaledHStack(spacing: 10) {
                        RoundedRectangle(cornerRadius: 6).fill(Color(hex: model.theme.accent))
                            .prismFrame(width: 27, height: 27)
                            .overlay(RoundedRectangle(cornerRadius: 6).stroke(Color.white.opacity(0.18), lineWidth: 1))
                        TextField("#D6D6D6", text: $customAccentDraft)
                            .textFieldStyle(.plain)
                            .prismFont(size: 10, design: .monospaced)
                            .prismPadding(.horizontal, 8).prismFrame(width: 100, height: 30)
                            .background(PrismColors.background, in: RoundedRectangle(cornerRadius: 6))
                            .overlay(RoundedRectangle(cornerRadius: 6).stroke(customAccentError ? Color.red : PrismColors.line, lineWidth: 1))
                            .onSubmit(applyCustomAccent)
                        Button(model.language.localized(russian: "Применить", english: "Apply"), action: applyCustomAccent)
                            .prismButtonStyle(.borderedProminent)
                            .tint(Color(hex: model.theme.accent))
                            .controlSize(.small)
                        PrismScaledSpacer(minLength: 0)
                    }
                    if customAccentError {
                        Text(model.language.localized(russian: "Введите цвет в формате #AABBCC.", english: "Enter a color in #AABBCC format."))
                            .prismFont(size: 9).foregroundStyle(.red)
                    }
                }
                .prismPadding(13)
            }
            PrismAppControlsSettingsSection(preferences: model.controlPreferences, language: model.language)
                .accessibilityIdentifier("appearance-button-switch-controls")
            ControlCard(model.language.localized(russian: "Размер текста", english: "Text size")) {
                ControlSettingRow(
                    model.language.localized(russian: "Текст сообщений", english: "Message text"),
                    model.language.localized(russian: "Размер текста в истории: от 12 до 18 пунктов.", english: "Conversation text size: 12 to 18 points.")
                ) {
                    PrismScaledHStack(spacing: 8) {
                        Slider(value: $model.messageFontSize, in: 12...18, step: 1)
                            .prismFrame(width: 142)
                        Text("\(Int(model.messageFontSize)) pt")
                            .prismFont(size: 9, design: .monospaced).monospacedDigit().prismFrame(width: 38, alignment: .trailing)
                    }
                }
                ControlSettingRow(
                    model.language.localized(russian: "Максимум строк в поле сообщения", english: "Maximum composer lines"),
                    model.language.localized(russian: "Поле расширяется по мере ввода, но не выше заданного предела.", english: "The composer grows while typing, up to this limit.")
                ) {
                    Picker(model.language.localized(russian: "Максимум строк", english: "Maximum lines"), selection: $model.composerMaximumLines) {
                        ForEach(1...4, id: \.self) { count in Text("\(count)").tag(count) }
                    }
                    .labelsHidden().pickerStyle(.menu).prismFrame(width: 90, alignment: .trailing)
                }
            }
            ControlCard(model.language.localized(russian: "Разделы настроек", english: "Settings sections")) {
                ControlSettingRow(
                    model.language.localized(russian: "Раздел настроек «Prism Core»", english: "Prism Core settings section"),
                    model.language.localized(
                        russian: "Показывать раздел Prism Core в списке настроек.",
                        english: "Show the Prism Core section in the settings list."
                    )
                ) {
                    Toggle(
                        model.language.localized(russian: "Раздел настроек Prism Core", english: "Prism Core settings section"),
                        isOn: $model.showsPrismCoreSettings
                    )
                    .labelsHidden().prismToggleStyle().controlSize(.small)
                    .accessibilityLabel(model.language.localized(russian: "Раздел настроек «Prism Core»", english: "Prism Core settings section"))
                }
            }
        case .modes:
            let defaultModelOptions = PrismModeDefaultModelOptions(
                providers: model.availableModelProviders,
                language: model.language
            )
            ControlCard(model.language.localized(russian: "Режимы Prism Core", english: "Prism Core modes")) {
                ForEach(PrismAppModel.coreModes) { mode in
                    ControlSettingRow(mode.id.title, modeDescription(mode.id)) {
                        if model.selectedMode == mode.id {
                            Text(model.language.localized(russian: "Текущая сессия", english: "Current session"))
                                .prismFont(size: 9, weight: .medium).foregroundStyle(Color(hex: model.theme.accent))
                        } else {
                            Button(model.language.localized(russian: "Выбрать", english: "Select")) {
                                model.select(mode: mode.id)
                            }
                            .prismButtonStyle(.bordered).controlSize(.small)
                        }
                    }
                    ControlSettingRow(
                        model.language.localized(russian: "Модель по умолчанию", english: "Default model"),
                        PrismModeDefaultModelHint.text(
                            mode: mode.id,
                            selection: model.defaultModel(for: mode.id),
                            hasCatalog: !defaultModelOptions.isEmpty,
                            language: model.language
                        )
                    ) {
                        Menu {
                            Button {
                                model.clearDefaultModel(for: mode.id)
                            } label: {
                                Text(model.language.localized(russian: "Не задана", english: "Not set"))
                            }
                            if !defaultModelOptions.isEmpty {
                                Divider()
                                ForEach(defaultModelOptions.options) { option in
                                    Button {
                                        _ = model.setDefaultModel(
                                            providerID: option.providerID,
                                            modelID: option.modelID,
                                            for: mode.id
                                        )
                                    } label: {
                                        HStack {
                                            Text(option.title)
                                            PrismScaledSpacer(minLength: 8)
                                            Text(option.subtitle)
                                        }
                                    }
                                }
                            }
                        } label: {
                            Label(
                                defaultModelOptions.label(
                                    for: model.defaultModel(for: mode.id),
                                    language: model.language
                                ),
                                systemImage: "chevron.up.chevron.down"
                            )
                            .lineLimit(1)
                        }
                        .menuStyle(.borderlessButton)
                        .prismFrame(width: 220, alignment: .trailing)
                        .disabled(defaultModelOptions.isEmpty)
                        .accessibilityIdentifier("prism-mode-default-model-\(mode.id.rawValue)")
                    }
                }
                ControlSettingRow("Coder Max", model.language.localized(russian: "Отдельное приложение; не входит в режимы Prism Core.", english: "Separate app; not a Prism Core mode.")) {
                    Text(model.language.localized(russian: "В разработке", english: "In development"))
                        .prismFont(size: 9).foregroundStyle(PrismColors.dim)
                }
            }
            if defaultModelOptions.isEmpty {
                PrismScaledVStack(alignment: .leading, spacing: 4) {
                    Text(defaultModelOptions.emptyMessage ?? "")
                        .prismFont(size: 9).foregroundStyle(PrismColors.dim)
                        .fixedSize(horizontal: false, vertical: true)
                    Button(model.language.localized(russian: "Открыть раздел «Модели»", english: "Open the Models section")) {
                        selectedSection = PrismSettingsSectionID.models.rawValue
                        Task { await model.refreshModelCatalog(refresh: true) }
                    }
                    .prismButtonStyle(.bordered).controlSize(.small)
                }
            }
        case .tools:
            toolsSettingsContent
        case .providers:
            providersSettingsContent
        case .models:
            modelSettingsContent
        case .generation:
            generationSettingsContent
        case .costs:
            costsSettingsContent
        case .diagnostics:
            diagnosticsSettingsContent
        case .core:
            coreSettingsContent
        case .shortcuts:
            ControlCard(model.language.localized(russian: "Сочетания клавиш", english: "Keyboard shortcuts")) {
                shortcutRow(model.language.localized(russian: "Открыть настройки", english: "Open Settings"), "⌘ ,")
                shortcutRow(model.language.localized(russian: "Открыть командный центр", english: "Open Command Center"), "⌘ .")
                shortcutRow(model.language.localized(russian: "Отправить сообщение", english: "Send message"), "↵")
                shortcutRow(model.language.localized(russian: "Поиск по переписке", english: "Search this conversation"), "⌘ F")
                shortcutRow(model.language.localized(russian: "Компактный режим окна", english: "Compact window mode"), "⇧ ⌘ C")
                shortcutRow(
                    model.language.localized(russian: "Показать окно Prism", english: "Show the Prism window"),
                    ui.isGlobalHotKeyEnabled ? ui.hotKeySpec.displayText : model.language.localized(russian: "выключено", english: "off")
                )
                Text(model.language.localized(russian: "Другие сочетания появятся после подключения соответствующих команд.", english: "More shortcuts will appear when their commands are implemented."))
                    .prismFont(size: 9).foregroundStyle(PrismColors.dim).prismPadding(13)
            }
            ControlCard(model.language.localized(russian: "Глобальная горячая клавиша", english: "Global shortcut")) {
                ControlSettingRow(
                    model.language.localized(russian: "Вызывать окно из любого приложения", english: "Bring the window forward from any app"),
                    model.language.localized(
                        russian: "Работает, когда Prism не в фокусе. Система не требует разрешения универсального доступа.",
                        english: "Works while another app is frontmost and needs no Accessibility permission."
                    )
                ) {
                    Toggle(
                        model.language.localized(russian: "Глобальная горячая клавиша", english: "Global shortcut"),
                        isOn: $ui.isGlobalHotKeyEnabled
                    )
                    .labelsHidden().prismToggleStyle().controlSize(.small)
                    .accessibilityIdentifier("prism-global-hotkey-toggle")
                }
                ControlSettingRow(
                    model.language.localized(russian: "Сочетание", english: "Shortcut"),
                    hotKeyStatusText
                ) {
                    Picker(
                        model.language.localized(russian: "Сочетание", english: "Shortcut"),
                        selection: $ui.hotKeySpec
                    ) {
                        ForEach(PrismGlobalHotKeySpec.choices, id: \.displayText) { spec in
                            Text(spec.displayText).tag(spec)
                        }
                    }
                    .labelsHidden().pickerStyle(.menu).prismFrame(width: 110, alignment: .trailing)
                    .disabled(!ui.isGlobalHotKeyEnabled)
                    .accessibilityIdentifier("prism-global-hotkey-spec")
                }
            }
        case .about:
            ControlCard(model.language.localized(russian: "Сведения", english: "Information")) {
                ControlSettingRow(
                    model.language.localized(russian: "Приложение", english: "Application"),
                    "Prism Agent · macOS"
                ) {
                    Text(Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? model.language.localized(russian: "Сборка разработки", english: "Development build"))
                        .prismFont(size: 9, design: .monospaced).foregroundStyle(PrismColors.muted)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Версия", english: "Version"),
                    model.language.localized(russian: "Текущая сборка и проверка обновлений без сети.", english: "The current build and an offline update check.")
                ) {
                    Button(model.language.localized(russian: "Версия", english: "Version")) {
                        versionCheckMessage = nil
                        showsVersionSheet = true
                    }
                    .prismButtonStyle(.bordered).controlSize(.small)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Что нового", english: "What's new"),
                    model.language.localized(russian: "Описание изменений текущей версии.", english: "Release notes for the current version.")
                ) {
                    Button(model.language.localized(russian: "Что нового", english: "What's new")) {
                        releaseNotesText = PrismReleaseNotes.textForCurrentVersion()
                        showsReleaseNotesSheet = true
                    }
                    .prismButtonStyle(.bordered).controlSize(.small)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Подключение к Core", english: "Core connection"),
                    model.language.localized(russian: "Сетевые действия отображаются только после ответа Gateway.", english: "Network state is shown only after a Gateway response.")
                ) { connectionStatus }
            }
        }
    }

    @ViewBuilder
    private var providersSettingsContent: some View {
#if PRISM_PRIVATE_BETA
        if let settings = model.privateBetaProviderSettings {
            PrivateBetaProviderSettingsView(settings: settings, language: model.language)
        } else {
            ControlCard(model.language.localized(russian: "Провайдеры моделей", english: "Model providers")) {
                Text(model.language.localized(russian: "Настройки провайдеров недоступны в этой сборке.", english: "Provider settings are unavailable in this build."))
                    .prismFont(size: 10).foregroundStyle(PrismColors.muted).prismPadding(12)
            }
        }
#else
        ControlCard(model.language.localized(russian: "Провайдеры моделей", english: "Model providers")) {
            Text(model.language.localized(russian: "Настройки API-ключей доступны в частной бета-сборке.", english: "API-key settings are available in the private beta build."))
                .prismFont(size: 10).foregroundStyle(PrismColors.muted).prismPadding(12)
        }
#endif
    }

    private var modelSettingsContent: some View {
        ControlCard(model.language.localized(russian: "Каталог моделей", english: "Model catalog")) {
            ControlSettingRow(
                model.language.localized(russian: "Текущая модель", english: "Current model"),
                model.language.localized(russian: "Модель будет передаваться в новые запросы Prism Core.", english: "This model is sent with new Prism Core requests.")
            ) {
                Text(model.modelPickerTitle).prismFont(size: 9, weight: .medium).foregroundStyle(PrismColors.muted).lineLimit(1)
            }
            ControlSettingRow(
                model.language.localized(russian: "Список моделей", english: "Model list"),
                model.language.localized(russian: "Запросить у Prism Core доступные варианты; проверка ответа модели не выполняется.", english: "Load choices from Prism Core; this does not test a model response.")
            ) {
                Button {
                    Task { await model.refreshModelCatalog(refresh: true) }
                } label: {
                    if model.isRefreshingModelCatalog { ProgressView().controlSize(.small) }
                    else { Text(model.language.localized(russian: "Обновить список", english: "Refresh list")) }
                }
                .prismButtonStyle(.bordered).controlSize(.small).disabled(model.isRefreshingModelCatalog)
            }
            if model.modelCatalogError != nil {
                Text(model.language.localized(russian: "Не удалось загрузить список моделей из Prism Core.", english: "Could not load the model list from Prism Core."))
                    .prismFont(size: 9).foregroundStyle(.red).prismPadding(12)
            }
            if model.availableModelProviders.isEmpty {
                Text(model.language.localized(
                    russian: "Нет доступных моделей. Настройте поставщика, затем обновите список.",
                    english: "No models are available. Configure a provider, then refresh the list."
                ))
                .prismFont(size: 10).foregroundStyle(PrismColors.muted).fixedSize(horizontal: false, vertical: true)
                .prismPadding(12)
            } else {
                ForEach(model.availableModelProviders) { provider in
                    ControlSettingRow(
                        provider.name,
                        provider.isCurrent
                            ? model.language.localized(russian: "Текущий маршрут Core.", english: "Current Core route.")
                            : model.language.localized(russian: "Список предоставлен Prism Core.", english: "Listed by Prism Core.")
                    ) {
                        Menu {
                            ForEach(provider.models, id: \.self) { modelID in
                                Button {
                                    model.selectModel(providerID: provider.id, modelID: modelID)
                                } label: {
                                    HStack {
                                        Text(modelID)
                                        PrismScaledSpacer(minLength: 8)
                                        if isModelSelected(providerID: provider.id, modelID: modelID) {
                                            Image(systemName: "checkmark")
                                        }
                                    }
                                }
                            }
                        } label: {
                            Label(modelMenuTitle(for: provider), systemImage: "chevron.up.chevron.down")
                                .lineLimit(1)
                        }
                        .menuStyle(.borderlessButton)
                    }
                }
            }
        }
    }

    private var generationSettingsContent: some View {
        ControlCard(model.language.localized(russian: "Параметры генерации", english: "Generation settings")) {
            ControlSettingRow(
                model.language.localized(russian: "Уровень рассуждений", english: "Reasoning effort"),
                model.language.localized(
                    russian: "Уровень по умолчанию для чатов; выбранный в чате уровень важнее.",
                    english: "Default for chats; a level chosen in a chat wins."
                )
            ) {
                Picker(model.language.localized(russian: "Уровень рассуждений", english: "Reasoning effort"), selection: $model.generationSettings.reasoningLevel) {
                    ForEach(PrismReasoningLevel.allCases) { level in
                        Text(reasoningLevelTitle(level)).tag(level)
                    }
                }
                .labelsHidden().pickerStyle(.menu).prismFrame(width: 130, alignment: .trailing)
            }
            ControlSettingRow(
                model.language.localized(russian: "Предел ответа", english: "Response token limit"),
                model.language.localized(russian: "Необязательный предел; без него действует настройка поставщика.", english: "Optional limit; without it, the provider default is used.")
            ) {
                Picker(model.language.localized(russian: "Предел ответа", english: "Response token limit"), selection: $model.generationSettings.maxResponseTokens) {
                    Text(model.language.localized(russian: "Без ограничения", english: "No limit")).tag(Int?.none)
                    ForEach([128, 256, 512, 1_024, 2_048, 4_096, 8_192, 16_384, 32_768], id: \.self) { count in
                        Text(count.formatted()).tag(Int?.some(count))
                    }
                }
                .labelsHidden().pickerStyle(.menu).prismFrame(width: 130, alignment: .trailing)
            }
            ControlSettingRow(
                model.language.localized(russian: "Максимум шагов инструментов", english: "Maximum tool steps"),
                model.language.localized(russian: "Необязательный предел для выполнения инструментов Core.", english: "Optional limit for Core tool execution.")
            ) {
                Picker(model.language.localized(russian: "Максимум шагов", english: "Maximum tool steps"), selection: $model.generationSettings.maxToolSteps) {
                    Text(model.language.localized(russian: "Без ограничения", english: "No limit")).tag(Int?.none)
                    ForEach([1, 2, 4, 8, 16, 32, 64, 100], id: \.self) { count in
                        Text("\(count)").tag(Int?.some(count))
                    }
                }
                .labelsHidden().pickerStyle(.menu).prismFrame(width: 130, alignment: .trailing)
            }
        }
    }

    private var costsSettingsContent: some View {
        PrismScaledVStack(alignment: .leading, spacing: 12) {
            if let warning = model.usageCostWarning {
                PrismUsageWarningBanner(
                    message: warning.message,
                    level: warning.level,
                    language: model.language
                )
                .accessibilityIdentifier("prism-settings-usage-warning")
            }
            ControlCard(model.language.localized(russian: "Лимит расхода за сессию", english: "Session spend limit")) {
                ControlSettingRow(
                    model.language.localized(russian: "Лимит, USD", english: "Limit, USD"),
                    model.language.localized(
                        russian: "Пустое поле выключает предупреждение. Стоимость считается по тарифу выбранной модели.",
                        english: "An empty field disables the warning. Cost uses the selected model’s rate."
                    )
                ) {
                    PrismScaledHStack(spacing: 8) {
                        TextField(
                            model.language.localized(russian: "Например, 5", english: "For example, 5"),
                            text: $usageLimitDraft
                        )
                        .textFieldStyle(.plain)
                        .prismFont(size: 10, design: .monospaced)
                        .prismPadding(.horizontal, 8).prismFrame(width: 92, height: 26)
                        .background(PrismColors.background, in: RoundedRectangle(cornerRadius: 6))
                        .overlay(RoundedRectangle(cornerRadius: 6).stroke(
                            usageLimitError == nil ? PrismColors.line : Color(hex: "#D9635A"),
                            lineWidth: 1
                        ))
                        .onSubmit(applyUsageLimit)
                        .accessibilityIdentifier("prism-usage-limit-field")
                        Button(model.language.localized(russian: "Применить", english: "Apply"), action: applyUsageLimit)
                            .prismButtonStyle(.bordered).controlSize(.small)
                            .accessibilityIdentifier("prism-usage-limit-apply")
                    }
                }
                if let usageLimitError {
                    Text(usageLimitError)
                        .prismFont(size: 9).foregroundStyle(Color(hex: "#D9635A"))
                        .prismFrame(maxWidth: .infinity, alignment: .leading)
                        .prismPadding(.horizontal, 13).prismPadding(.bottom, 8)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Предупреждать о расходе", english: "Warn about spending"),
                    model.language.localized(
                        russian: "Баннер появляется при 80% лимита и меняет цвет после его превышения.",
                        english: "A banner appears at 80% of the limit and changes colour once it is exceeded."
                    )
                ) {
                    Toggle(
                        model.language.localized(russian: "Предупреждать о расходе", english: "Warn about spending"),
                        isOn: $model.usageCostWarningsEnabled
                    )
                    .labelsHidden().prismToggleStyle().controlSize(.small)
                    .accessibilityIdentifier("prism-usage-warning-toggle")
                }
            }
            ControlCard(model.language.localized(russian: "Текущая сессия", english: "Current session")) {
                ControlSettingRow(
                    model.language.localized(russian: "Расход", english: "Spent"),
                    PrismUsageSpendLine.text(
                        summary: model.usageCostSummary,
                        limitUSD: model.usageCostLimitUSD,
                        language: model.language
                    )
                ) {
                    Text(model.usageCostSummary.formattedCost)
                        .prismFont(size: 12, weight: .semibold, design: .monospaced)
                        .monospacedDigit()
                        .foregroundStyle(PrismUsageWarningBanner.tint(
                            for: model.usageCostWarning?.level ?? .normal,
                            accent: model.theme.accent
                        ))
                }
                if let limit = model.usageCostLimitUSD, limit > 0 {
                    let progress = min(max(model.usageCostSummary.totalCostUSD / limit, 0), 1)
                    PrismScaledHStack(spacing: 8) {
                        ProgressView(value: progress)
                            .progressViewStyle(.linear)
                            .tint(PrismUsageWarningBanner.tint(
                                for: model.usageCostWarning?.level ?? .normal,
                                accent: model.theme.accent
                            ))
                        Text("\(Int((progress * 100).rounded()))%")
                            .prismFont(size: 9, design: .monospaced).monospacedDigit()
                            .foregroundStyle(PrismColors.muted)
                            .prismFrame(width: 38, alignment: .trailing)
                    }
                    .prismPadding(.horizontal, 13).prismPadding(.bottom, 10)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Токены", english: "Tokens"),
                    model.language.localized(russian: "Входящие и исходящие по этой сессии.", english: "Input and output for this session.")
                ) {
                    Text("\(PrismUsageCenterPresentation.grouped(model.usageCostSummary.inputTokens)) / \(PrismUsageCenterPresentation.grouped(model.usageCostSummary.outputTokens))")
                        .prismFont(size: 10, design: .monospaced).monospacedDigit()
                        .foregroundStyle(PrismColors.muted)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Обновить счётчики", english: "Refresh counters"),
                    model.language.localized(russian: "Читаются только данные текущей локальной сессии.", english: "Reads only this local runtime session.")
                ) {
                    Button {
                        Task { await model.refreshUsageSnapshot() }
                    } label: {
                        if model.isRefreshingUsage { ProgressView().controlSize(.small) }
                        else { Text(model.language.localized(russian: "Обновить", english: "Refresh")) }
                    }
                    .prismButtonStyle(.bordered).controlSize(.small)
                    .disabled(model.isRefreshingUsage)
                }
            }
            Text(model.language.localized(
                russian: "Стоимость — оценка: Prism умножает токены на приблизительный тариф модели. Точную сумму выставляет провайдер.",
                english: "Cost is an estimate: Prism multiplies tokens by an approximate model rate. Your provider bills the exact amount."
            ))
            .prismFont(size: 9).foregroundStyle(PrismColors.dim)
            .fixedSize(horizontal: false, vertical: true)
        }
        .onAppear { syncUsageLimitDraft() }
    }

    private func applyUsageLimit() {
        switch PrismUsageLimitParser.parse(usageLimitDraft) {
        case .success(let value):
            model.usageCostLimitUSD = value
            usageLimitDraft = PrismUsageLimitParser.text(for: value)
            usageLimitError = nil
        case .failure(let error):
            usageLimitError = PrismUsageLimitParser.message(for: error, language: model.language)
        }
    }

    private func syncUsageLimitDraft() {
        usageLimitDraft = PrismUsageLimitParser.text(for: model.usageCostLimitUSD)
        usageLimitError = nil
    }

    private func modelMenuTitle(for provider: PrismModelProvider) -> String {
        if let selection = model.selectedModelSelection, selection.providerID == provider.id {
            return selection.modelID
        }
        if provider.id == model.modelCatalog.currentProvider,
           provider.models.contains(model.modelCatalog.currentModel) {
            return model.modelCatalog.currentModel
        }
        return model.language.localized(russian: "Выбрать модель…", english: "Choose a model…")
    }

    private func isModelSelected(providerID: String, modelID: String) -> Bool {
        if let selection = model.selectedModelSelection {
            return selection.providerID == providerID && selection.modelID == modelID
        }
        return model.modelCatalog.currentProvider == providerID && model.modelCatalog.currentModel == modelID
    }

    private func reasoningLevelTitle(_ level: PrismReasoningLevel) -> String {
        switch level {
        case .off: return model.language.localized(russian: "Выключено", english: "Off")
        case .low: return model.language.localized(russian: "Низкий", english: "Low")
        case .medium: return model.language.localized(russian: "Средний", english: "Medium")
        case .high: return model.language.localized(russian: "Высокий", english: "High")
        case .xhigh, .max, .ultra: return level.shortTitle
        }
    }

    private var toolsSettingsContent: some View {
        ControlCard(model.language.localized(russian: "Доступ к инструментам", english: "Tool access")) {
            ControlSettingRow(
                model.language.localized(
                    russian: "Автоматически одобрять все действия модели",
                    english: "Automatically approve all model actions"
                ),
                model.language.localized(
                    russian: "Все подтверждения — файлы, навыки, память, терминал и браузер — будут одобряться без спроса. Это снижает безопасность: модель сможет менять файлы и выполнять команды без вашего контроля.",
                    english: "All confirmations — files, skills, memory, terminal, and browser — will be approved without asking. This lowers security: the model can change files and run commands without your control."
                )
            ) {
                Toggle(
                    model.language.localized(
                        russian: "Автоматически одобрять все действия модели",
                        english: "Automatically approve all model actions"
                    ),
                    isOn: $model.autoApproveAllActions
                )
                .labelsHidden().prismToggleStyle().controlSize(.small)
                .accessibilityIdentifier("prism-auto-approve-all-actions-toggle")
            }
            ControlSettingRow(
                model.language.localized(
                    russian: "Автоодобрять и необратимые действия (удаление, kill, откат)",
                    english: "Also auto-approve irreversible actions (deletion, kill, rollback)"
                ),
                model.language.localized(
                    russian: "Действует только вместе с автоодобрением выше. Удаление файлов, kill процессов и откат git будут выполняться без карточки подтверждения.",
                    english: "Works only together with automatic approval above. Deleting files, killing processes, and git rollback will run without a confirmation card."
                )
            ) {
                Toggle(
                    model.language.localized(
                        russian: "Автоодобрять и необратимые действия (удаление, kill, откат)",
                        english: "Also auto-approve irreversible actions (deletion, kill, rollback)"
                    ),
                    isOn: $model.autoApproveIrreversibleActions
                )
                .labelsHidden().prismToggleStyle().controlSize(.small)
                .disabled(!model.autoApproveAllActions)
                .accessibilityIdentifier("prism-auto-approve-irreversible-toggle")
            }
            Text(model.language.localized(
                russian: "⚠️ Удаление файлов, kill процессов и откат git будут выполняться без подтверждения. Эти действия нельзя отменить.",
                english: "⚠️ Deleting files, killing processes, and git rollback will run without confirmation. These actions cannot be undone."
            ))
            .prismFont(size: 9)
            .foregroundStyle(PrismAutoApprovePalette.tint)
            .fixedSize(horizontal: false, vertical: true)
            .prismPadding(.horizontal, 13)
            .prismPadding(.bottom, 8)
            .accessibilityIdentifier("prism-auto-approve-irreversible-warning")
            PrismAutoApproveSettingsNotice(
                language: model.language,
                isEnabled: model.autoApproveAllActions,
                isIrreversibleEnabled: model.autoApproveIrreversibleActions
            )
            .animation(.easeOut(duration: 0.16), value: model.autoApproveAllActions)
            .animation(.easeOut(duration: 0.16), value: model.autoApproveIrreversibleActions)
            if let error = model.autoApproveSyncError {
                Text(error)
                    .prismFont(size: 8).foregroundStyle(.red).fixedSize(horizontal: false, vertical: true)
                    .prismPadding(.horizontal, 13).prismPadding(.bottom, 8)
            }
            Text(model.language.localized(
                russian: "Локальные инструменты используют корень устройства в пределах разрешений macOS. Для защищённых данных может потребоваться включить полный доступ к диску в настройках «Конфиденциальность и безопасность». По умолчанию запись, удаление и команды терминала требуют вашего подтверждения.",
                english: "Local tools use the device root within macOS permissions. Protected files may require enabling Full Disk Access in Privacy & Security. By default, writing, deleting, and terminal commands require your approval."
            ))
            .prismFont(size: 9).foregroundStyle(PrismColors.dim).fixedSize(horizontal: false, vertical: true)
            .prismPadding(13)
            ControlSettingRow(
                model.language.localized(russian: "Режим", english: "Mode"),
                model.language.localized(russian: "Разрешения задаются отдельно для каждого режима.", english: "Permissions are configured separately for each mode.")
            ) {
                Picker(model.language.localized(russian: "Режим", english: "Mode"), selection: $selectedCoreCapabilityMode) {
                    ForEach(CoreModeID.allCases) { mode in Text(mode.title).tag(mode) }
                }
                .labelsHidden().pickerStyle(.menu).prismFrame(width: 150, alignment: .trailing)
            }
            ControlSettingRow(
                model.language.localized(russian: "Список возможностей Core", english: "Core capability list"),
                model.language.localized(russian: "Запросить, какие инструменты поддерживает текущий Core.", english: "Ask the current Core which tools it supports.")
            ) {
                Button {
                    Task { await model.refreshAvailableToolCapabilities(for: selectedCoreCapabilityMode) }
                } label: {
                    if model.isRefreshingAvailableToolCapabilities { ProgressView().controlSize(.small) }
                    else { Text(model.language.localized(russian: "Обновить", english: "Refresh")) }
                }
                .prismButtonStyle(.bordered).controlSize(.small).disabled(model.isRefreshingAvailableToolCapabilities)
            }
            ForEach(PrismToolCapabilityOption.options(for: selectedCoreCapabilityMode)) { option in
                ControlSettingRow(
                    option.title(in: model.language),
                    capabilityStatusDescription(option.id)
                ) {
                    Toggle(option.title(in: model.language), isOn: Binding(
                        get: { model.isToolCapabilityEnabled(option.id, for: selectedCoreCapabilityMode) },
                        set: { model.setToolCapabilityEnabled($0, capabilityID: option.id, for: selectedCoreCapabilityMode) }
                    ))
                    .labelsHidden().prismToggleStyle().controlSize(.small)
                }
            }
            ControlSettingRow(
                model.language.localized(russian: "Вернуть исходные разрешения", english: "Restore default permissions"),
                model.language.localized(russian: "Сбросить изменения только для выбранного режима.", english: "Reset changes for the selected mode only.")
            ) {
                Button(model.language.localized(russian: "Сбросить", english: "Reset")) {
                    model.resetToolCapabilities(for: selectedCoreCapabilityMode)
                }
                .prismButtonStyle(.bordered).controlSize(.small)
            }
            Text(model.language.localized(
                russian: "Переключатели сохраняют разрешения только в Prism и сами не обращаются к сайтам. Чтобы проверить интернет-доступ, отправьте сообщение в чате с включённым веб-инструментом.",
                english: "These switches only save Prism permissions and do not contact websites. To test Internet access, send a chat message with a web tool enabled."
            ))
            .prismFont(size: 9).foregroundStyle(PrismColors.dim).fixedSize(horizontal: false, vertical: true)
            .prismPadding(13)
        }
        .onChange(of: selectedCoreCapabilityMode) { _, mode in
            Task { await model.refreshAvailableToolCapabilities(for: mode) }
        }
    }

    private var diagnosticsSettingsContent: some View {
        PrismScaledVStack(alignment: .leading, spacing: 12) {
            ControlCard(model.language.localized(russian: "Статус при запуске", english: "Launch status")) {
                if let status = model.startupStatus {
                    let chip = PrismStartupStatusChipPresentation(status: status, language: model.language)
                    ControlSettingRow(chip.title, chip.detail) {
                        PrismScaledHStack(spacing: 8) {
                            Circle()
                                .fill(prismStartupTint(chip.tone))
                                .prismFrame(width: 8, height: 8)
                            Button(model.language.localized(russian: "Проверить снова", english: "Check again")) {
                                Task { await model.refreshStartupStatus(verifyKey: true) }
                            }
                            .prismButtonStyle(.bordered).controlSize(.small)
                            .disabled(model.isCheckingStartupStatus)
                            .accessibilityIdentifier("prism-startup-status-recheck")
                        }
                    }
                    Text(model.language.localized(
                        russian: "Проверка выполняется при запуске: ключ активного провайдера и загруженный список моделей.",
                        english: "Checked at launch: the active provider key and the loaded model catalog."
                    ))
                    .prismFont(size: 9).foregroundStyle(PrismColors.dim)
                    .prismFrame(maxWidth: .infinity, alignment: .leading)
                    .prismPadding(.horizontal, 13).prismPadding(.bottom, 10)
                    .accessibilityIdentifier("prism-startup-status-summary")
                } else {
                    Text(model.language.localized(
                        russian: "Статус ещё не получен. Он появится после подключения к Prism Core.",
                        english: "No status yet. It appears after Prism Core connects."
                    ))
                    .prismFont(size: 9).foregroundStyle(PrismColors.dim)
                    .prismFrame(maxWidth: .infinity, alignment: .leading)
                    .prismPadding(13)
                }
            }
            ControlCard(model.language.localized(russian: "Диагностика", english: "Diagnostics")) {
                ControlSettingRow(
                    model.language.localized(russian: "Проверить всё", english: "Check everything"),
                    model.language.localized(
                        russian: "Проверить Core, папку данных и ключ активного провайдера. Запрос к модели не отправляется.",
                        english: "Check Core, the data folder, and the active provider key. No model request is sent."
                    )
                ) {
                    Button {
                        Task { await model.runFullDiagnosticsCheck() }
                    } label: {
                        if model.isRunningDiagnosticsCheck { ProgressView().controlSize(.small) }
                        else { Text(model.language.localized(russian: "Проверить всё", english: "Check everything")) }
                    }
                    .prismButtonStyle(.bordered).controlSize(.small)
                    .disabled(model.isRunningDiagnosticsCheck)
                }
                if let report = model.diagnosticsCheckReport {
                    diagnosticsCheckReportView(report)
                } else {
                    Text(model.language.localized(
                        russian: "Отчёт появится после проверки.",
                        english: "The report appears after the check."
                    ))
                    .prismFont(size: 9).foregroundStyle(PrismColors.dim)
                    .prismPadding(13)
                }
                DisclosureGroup(isExpanded: $diagnosticsErrorsExpanded) {
                    diagnosticsErrorList
                } label: {
                    Text(model.language.localized(russian: "Список ошибок", english: "Error list"))
                        .prismFont(size: 12, weight: .medium)
                }
                .prismPadding(13)

                DisclosureGroup(isExpanded: $diagnosticsDescriptionsExpanded) {
                    diagnosticsDescriptionList
                } label: {
                    Text(model.language.localized(russian: "Описание ошибок", english: "Error descriptions"))
                        .prismFont(size: 12, weight: .medium)
                }
                .prismPadding(13)
            }
        }
    }

    private func diagnosticsCheckReportView(_ report: PrismDiagnosticsCheckReport) -> some View {
        PrismScaledVStack(alignment: .leading, spacing: 6) {
            Text(PrismDiagnosticsReportRenderer.text(report, language: model.language))
                .prismFont(size: 9, design: .monospaced)
                .foregroundStyle(PrismColors.muted)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
                .prismFrame(maxWidth: .infinity, alignment: .leading)
            PrismScaledHStack(spacing: 8) {
                PrismScaledSpacer(minLength: 0)
                Button(model.language.localized(russian: "Скопировать отчёт", english: "Copy report")) {
                    PrismDiagnosticsReportRenderer.copyToPasteboard(report, language: model.language)
                }
                .prismButtonStyle(.bordered).controlSize(.small)
            }
        }
        .prismPadding(.horizontal, 13)
        .prismPadding(.vertical, 6)
    }

    private var diagnosticsErrorList: some View {
        PrismScaledVStack(alignment: .leading, spacing: 8) {
            PrismScaledHStack(spacing: 8) {
                Picker("", selection: $diagnosticsPeriod) {
                    Text(model.language.localized(russian: "За все время", english: "All time")).tag(PrismDiagnosticsPeriod.all)
                    Text(model.language.localized(russian: "За 7 дней", english: "Last 7 days")).tag(PrismDiagnosticsPeriod.week)
                    Text(model.language.localized(russian: "За 24 часа", english: "Last 24 hours")).tag(PrismDiagnosticsPeriod.day)
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .controlSize(.small)
                .tint(Color(hex: model.theme.accent))
                .prismFrame(width: 225)
                PrismScaledSpacer(minLength: 0)
            }
            .prismPadding(.horizontal, 13)

            let entries = PrismDiagnosticsStore.filter(model.diagnostics, period: diagnosticsPeriod).reversed()
            if entries.isEmpty {
                Text(model.language.localized(russian: "Ошибок пока нет.", english: "No errors recorded yet."))
                    .prismFont(size: 10).foregroundStyle(PrismColors.dim)
                    .prismPadding(.horizontal, 13).prismPadding(.bottom, 8)
            } else {
                ForEach(Array(entries)) { entry in
                    PrismScaledVStack(alignment: .leading, spacing: 2) {
                        PrismScaledHStack(spacing: 6) {
                            Text(Self.diagnosticsFormatter.string(from: entry.date))
                                .prismFont(size: 9).foregroundStyle(PrismColors.dim)
                            Text(entry.chatTitle)
                                .prismFont(size: 9).foregroundStyle(PrismColors.muted).lineLimit(1)
                        }
                        Text(entry.plainTitle).prismFont(size: 10, weight: .medium)
                        if let stageLine = diagnosticsStageLine(for: entry) {
                            Text(stageLine)
                                .prismFont(size: 9)
                                .foregroundStyle(PrismColors.muted)
                                .textSelection(.enabled)
                        }
                        if let startupError = entry.startupError, !startupError.isEmpty {
                            Text(model.language.localized(
                                russian: "Ошибка запуска Core: \(startupError)",
                                english: "Core startup error: \(startupError)"
                            ))
                            .prismFont(size: 9)
                            .foregroundStyle(PrismColors.dim)
                            .lineLimit(3)
                            .textSelection(.enabled)
                        }
                        Text(entry.rawMessage)
                            .prismFont(size: 9).foregroundStyle(PrismColors.dim)
                            .lineLimit(3).textSelection(.enabled)
                    }
                    .prismPadding(.horizontal, 13).prismPadding(.vertical, 4)
                }
            }
        }
        .prismPadding(.vertical, 6)
    }

    /// "Этап: Перезапуск Prism Core · Длительность: 3.2 с" for activation entries.
    private func diagnosticsStageLine(for entry: PrismDiagnosticEntry) -> String? {
        guard let rawStage = entry.stage,
              let stage = PrismProviderActivationStage(rawValue: rawStage) else { return nil }
        let stageTitle = stage.title(in: model.language)
        var line = model.language.localized(
            russian: "Этап: \(stageTitle)",
            english: "Stage: \(stageTitle)"
        )
        if let duration = entry.durationSeconds {
            let formatted = PrismProviderActivationFailure.format(duration)
            line += " · " + model.language.localized(
                russian: "Длительность: \(formatted) с",
                english: "Duration: \(formatted) s"
            )
        }
        return line
    }

    private var diagnosticsDescriptionList: some View {
        PrismScaledVStack(alignment: .leading, spacing: 8) {
            TextField(model.language.localized(russian: "Поиск по описаниям", english: "Search descriptions"), text: $diagnosticsSearch)
                .textFieldStyle(.roundedBorder)
                .prismPadding(.horizontal, 13)
            ForEach(filteredErrorKinds) { kind in
                PrismScaledVStack(alignment: .leading, spacing: 2) {
                    Text(kind.title).prismFont(size: 10, weight: .medium)
                    Text(kind.hint).prismFont(size: 9).foregroundStyle(PrismColors.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .prismPadding(.horizontal, 13).prismPadding(.vertical, 4)
            }
        }
        .prismPadding(.vertical, 6)
    }

    private var filteredErrorKinds: [PrismErrorKind] {
        let needle = diagnosticsSearch.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !needle.isEmpty else { return PrismErrorCatalog.all }
        return PrismErrorCatalog.all.filter {
            $0.title.lowercased().contains(needle) || $0.hint.lowercased().contains(needle)
        }
    }

    private static let diagnosticsFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "ru_RU")
        formatter.dateFormat = "dd.MM.yyyy HH:mm:ss"
        return formatter
    }()

    private var coreSettingsContent: some View {
        PrismScaledVStack(alignment: .leading, spacing: 18) {
            ControlCard(model.language.localized(russian: "Связь с Prism Core", english: "Prism Core connection")) {
                ControlSettingRow(
                    "Prism Core / Gateway",
                    model.language.localized(russian: "Состояние после ответа локального сервиса.", english: "Status after a response from the local service.")
                ) { connectionStatus }
                ControlSettingRow(
                    model.language.localized(russian: "Проверить соединение", english: "Check connection"),
                    model.language.localized(russian: "Запрос только к Core; обращение к модели не выполняется.", english: "Checks Core only; does not contact a model.")
                ) {
                    Button {
                        Task { await model.refreshSessions() }
                    } label: {
                        if model.isRefreshingSessions { ProgressView().controlSize(.small) }
                        else { Text(model.language.localized(russian: "Проверить", english: "Check")) }
                    }
                    .prismButtonStyle(.bordered).controlSize(.small).disabled(model.isRefreshingSessions)
                }
            }

            ControlCard(model.language.localized(russian: "Счётчик использования", english: "Usage counters")) {
                ControlSettingRow(
                    model.language.localized(russian: "Стоимость сессии", english: "Session cost"),
                    PrismUsageSpendLine.text(
                        summary: model.usageCostSummary,
                        limitUSD: model.usageCostLimitUSD,
                        language: model.language
                    )
                ) {
                    Text(model.usageCostSummary.formattedCost)
                        .prismFont(size: 12, weight: .semibold, design: .monospaced)
                        .monospacedDigit()
                        .foregroundStyle(Color(hex: model.theme.accent))
                        .accessibilityIdentifier("prism-core-usage-cost")
                }

                if model.usageSnapshot.available {
                    let counters = PrismUsageCountersPresentation(snapshot: model.usageSnapshot)
                    ControlSettingRow(
                        model.language.localized(russian: "Модель", english: "Model"),
                        model.language.localized(russian: "Модель текущей сессии.", english: "Model used in the current session.")
                    ) {
                        Text(model.usageSnapshot.model.isEmpty ? "—" : model.usageSnapshot.model)
                            .prismFont(size: 9).foregroundStyle(PrismColors.muted).lineLimit(1)
                    }
                    ControlSettingRow(
                        model.language.localized(russian: "Входящие токены", english: "Input tokens"),
                        model.language.localized(russian: "Входная часть запросов этой сессии.", english: "Input counted for this session.")
                    ) {
                        Text(counters.inputTokens).prismFont(size: 10, weight: .semibold, design: .monospaced).monospacedDigit()
                    }
                    ControlSettingRow(
                        model.language.localized(russian: "Исходящие токены", english: "Output tokens"),
                        model.language.localized(russian: "Выходная часть ответов этой сессии.", english: "Output counted for this session.")
                    ) {
                        Text(counters.outputTokens).prismFont(size: 10, weight: .semibold, design: .monospaced).monospacedDigit()
                    }
                    ControlSettingRow(
                        model.language.localized(russian: "Всего токенов", english: "Total tokens"),
                        model.language.localized(russian: "Сумма, сообщённая локальным счётчиком.", english: "Total reported by the local counter.")
                    ) {
                        Text("\(model.usageSnapshot.totalTokens)").prismFont(size: 10, weight: .semibold, design: .monospaced).monospacedDigit()
                    }
                    ControlSettingRow(
                        model.language.localized(russian: "Вызовы API", english: "API calls"),
                        model.language.localized(russian: "Количество вызовов в этой сессии.", english: "Calls recorded in this session.")
                    ) {
                        Text("\(model.usageSnapshot.apiCalls)").prismFont(size: 10, weight: .semibold, design: .monospaced).monospacedDigit()
                    }
                } else {
                    Text(model.language.localized(
                        russian: "Счётчик появится после ответа модели в текущей сессии.",
                        english: "Counters appear after a model reply in the current session."
                    ))
                    .prismFont(size: 10).foregroundStyle(PrismColors.muted)
                    .prismFrame(maxWidth: .infinity, alignment: .leading)
                    .prismPadding(13)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Обновить счётчик", english: "Refresh counters"),
                    model.language.localized(russian: "Читаются локальные данные текущей сессии; баланс у провайдера не запрашивается.", english: "Reads local data for this session; the provider balance is not requested.")
                ) {
                    Button {
                        Task { await model.refreshUsageSnapshot() }
                    } label: {
                        if model.isRefreshingUsage { ProgressView().controlSize(.small) }
                        else { Text(model.language.localized(russian: "Обновить", english: "Refresh")) }
                    }
                    .prismButtonStyle(.bordered).controlSize(.small).disabled(model.isRefreshingUsage)
                }
            }

        }
    }

    private func capabilityStatusDescription(_ capabilityID: String) -> String {
        guard model.availableToolCapabilitiesMode == selectedCoreCapabilityMode else {
            return model.language.localized(russian: "Обновите список, чтобы проверить поддержку Core.", english: "Refresh the list to check Core support.")
        }
        if model.availableToolCapabilitiesError != nil {
            return model.language.localized(russian: "Не удалось получить список от Core.", english: "Could not load the list from Core.")
        }
        guard model.availableToolCapabilities.contains(capabilityID) else {
            return model.language.localized(russian: "Текущий Core не сообщил эту возможность.", english: "Not reported by the current Core.")
        }
        return model.language.localized(russian: "Возможность объявлена текущим Core.", english: "Reported by the current Core.")
    }

    private var hotKeyStatusText: String {
        if let error = hotKeys.registrationError {
            return model.language.localized(russian: "Не удалось зарегистрировать: ", english: "Could not register: ") + error
        }
        guard ui.isGlobalHotKeyEnabled else {
            return model.language.localized(russian: "Выключена", english: "Off")
        }
        if PrismProcessEnvironment.isRunningTests {
            return model.language.localized(russian: "Сочетание не занимается в тестах", english: "Not claimed while testing")
        }
        return model.language.localized(russian: "Назначено: ", english: "Assigned: ") + ui.hotKeySpec.displayText
    }

    private func shortcutRow(_ title: String, _ shortcut: String) -> some View {
        HStack {
            Text(title).prismFont(size: 10.5)
            PrismScaledSpacer(minLength: 8)
            Text(shortcut).prismFont(size: 10, design: .monospaced).foregroundStyle(PrismColors.muted)
        }
        .prismPadding(.horizontal, 13)
        .prismPadding(.vertical, 11)
        .overlay(alignment: .bottom) { Rectangle().fill(Color.white.opacity(0.055)).prismFrame(height: 1).prismPadding(.horizontal, 13) }
    }

    private var connectionStatus: some View {
        PrismScaledHStack(spacing: 6) {
            Circle().fill(model.service.status.isConnected ? Color.green : Color(hex: "#D4AE70")).prismFrame(width: 7, height: 7)
            Text(model.service.status.isConnected
                 ? model.language.localized(russian: "Подключено", english: "Connected")
                 : model.language.localized(russian: "Не подключено", english: "Not connected"))
                .prismFont(size: 9, weight: .medium)
                .foregroundStyle(model.service.status.isConnected ? Color.green : Color(hex: "#CBB58D"))
        }
    }

    private func applyCustomAccent() {
        guard ThemeTokens.custom(hex: customAccentDraft) != nil else {
            customAccentError = true
            return
        }
        model.customAccentHex = customAccentDraft.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
        customAccentError = false
    }

    private func modeDescription(_ id: CoreModeID) -> String {
        switch id {
        case .universal: return model.language.localized(russian: "Общие вопросы и планирование", english: "General questions and planning")
        case .coderMini: return model.language.localized(russian: "Работа с кодом", english: "Coding workflow")
        case .research: return model.language.localized(russian: "Исследования по источникам", english: "Source-based research")
        case .automation: return model.language.localized(russian: "Планирование действий", english: "Action planning")
        case .documents: return model.language.localized(russian: "Работа с документами", english: "Document work")
        }
    }
}

enum PrismCommandCenterSectionID: String, CaseIterable {
    case sessions
    case actions
    case memory
    case system
    case usage

    var title: String {
        switch self {
        case .sessions: return "Сеансы"
        case .actions: return "Действия"
        case .memory: return "Память"
        case .system: return "Система"
        case .usage: return "Использование"
        }
    }

    var englishTitle: String {
        switch self {
        case .sessions: return "Sessions"
        case .actions: return "Actions"
        case .memory: return "Memory"
        case .system: return "System"
        case .usage: return "Usage"
        }
    }

    var symbol: String {
        switch self {
        case .sessions: return "clock"
        case .actions: return "bolt"
        case .memory: return "brain"
        case .system: return "wave.3.right"
        case .usage: return "chart.bar"
        }
    }
}

private struct CommandCenterView: View {
    @ObservedObject var model: PrismAppModel
    @ObservedObject private var usageHistory = PrismUsageHistoryStore.shared
    let onClose: () -> Void
    @State private var selectedSection = "sessions"
    @State private var searchText = ""
    @State private var memorySnapshot: PrismChatMemorySnapshot?
    @State private var showsClearMemoryConfirmation = false
    @State private var presetNameDraft = ""

    private var sections: [ControlSection] {
        PrismCommandCenterSectionID.allCases.map { section in
            ControlSection(
                id: section.rawValue,
                title: model.language.localized(russian: section.title, english: section.englishTitle),
                symbol: section.symbol
            )
        }
    }

    var body: some View {
        ControlCenterWindow(
            title: model.language.localized(russian: "Командный центр", english: "Command Center"),
            searchPlaceholder: model.language.localized(russian: "Поиск в текущем разделе…", english: "Search this section…"),
            footerLeft: model.language.localized(russian: "Prism Core · состояние из текущего процесса", english: "Prism Core · current process state"),
            footerRight: model.language.localized(russian: "Неизвестные данные не подменяются демо-значениями", english: "Unavailable data is not replaced with demo values"),
            sections: sections,
            selectedSection: selectedSection,
            searchText: $searchText,
            onSelect: {
                selectedSection = $0
                searchText = ""
                if $0 == "usage" {
                    Task { await model.refreshUsageSnapshot() }
                }
            },
            onClose: onClose
        ) {
            PrismScaledVStack(alignment: .leading, spacing: 15) {
                Text(sectionHeading).prismFont(size: 21, weight: .semibold).tracking(-0.3)
                Text(sectionDescription).prismFont(size: 10.5).foregroundStyle(PrismColors.muted).fixedSize(horizontal: false, vertical: true)
                if shouldShowNoSearchResult {
                    Text(model.language.localized(russian: "Совпадений в этом разделе нет.", english: "No matches in this section."))
                        .prismFont(size: 10).foregroundStyle(PrismColors.muted).prismPadding(.vertical, 20)
                } else {
                    commandContent
                }
            }
        }
    }

    private var sectionHeading: String { sections.first(where: { $0.id == selectedSection })?.title ?? "" }

    private func commandReasoningTitle(_ level: PrismReasoningLevel) -> String {
        switch level {
        case .off: return model.language.localized(russian: "Выключено", english: "Off")
        case .low: return model.language.localized(russian: "Низкий", english: "Low")
        case .medium: return model.language.localized(russian: "Средний", english: "Medium")
        case .high: return model.language.localized(russian: "Высокий", english: "High")
        case .xhigh, .max, .ultra: return level.shortTitle
        }
    }

    private func presetSummary(_ preset: PrismSettingsPreset) -> String {
        var parts: [String] = []
        if let model = preset.modelSelection { parts.append(model.modelID) }
        if let level = preset.reasoningLevel { parts.append(commandReasoningTitle(level)) }
        if let steps = preset.maxToolSteps { parts.append("\(steps) " + self.model.language.localized(russian: "шагов", english: "steps")) }
        if let tokens = preset.maxResponseTokens { parts.append("\(tokens) " + self.model.language.localized(russian: "токенов", english: "tokens")) }
        return parts.isEmpty
            ? self.model.language.localized(russian: "Настройки по умолчанию", english: "Default settings")
            : parts.joined(separator: " · ")
    }

    @ViewBuilder
    private var memorySection: some View {
        if let snapshot = memorySnapshot {
            ControlCard(model.language.localized(russian: "Хранилище", english: "Storage")) {
                ControlSettingRow(
                    model.language.localized(russian: "Записей", english: "Entries"),
                    model.language.localized(russian: "Сколько фрагментов сохранено в памяти.", english: "How many fragments are stored.")
                ) {
                    Text("\(snapshot.totalEntries)").prismFont(size: 10, weight: .semibold).monospacedDigit()
                }
                ControlSettingRow(
                    model.language.localized(russian: "Чатов", english: "Chats"),
                    model.language.localized(russian: "Сколько разговоров оставили записи.", english: "How many conversations left entries.")
                ) {
                    Text("\(snapshot.sessionCount)").prismFont(size: 10, weight: .semibold).monospacedDigit()
                }
                ControlSettingRow(
                    model.language.localized(russian: "Размер базы", english: "Database size"),
                    snapshot.databaseExists
                        ? model.language.localized(russian: "Файл памяти существует.", english: "The memory file exists.")
                        : model.language.localized(russian: "Файл ещё не создан.", english: "The file is not created yet.")
                ) {
                    Text(ByteCountFormatter.string(fromByteCount: snapshot.databaseSizeBytes, countStyle: .file))
                        .prismFont(size: 9).foregroundStyle(PrismColors.muted)
                }
                if snapshot.totalEntries > 0 {
                    ControlSettingRow(
                        model.language.localized(russian: "Очистить всю память", english: "Clear all memory"),
                        model.language.localized(russian: "Удаляет все записи без возможности отмены.", english: "Deletes every entry with no undo.")
                    ) {
                        Button(model.language.localized(russian: "Очистить", english: "Clear")) {
                            showsClearMemoryConfirmation = true
                        }
                        .prismButtonStyle(.bordered).controlSize(.small)
                    }
                }
            }
            ControlCard(model.language.localized(russian: "Записи", english: "Entries")) {
                if snapshot.entries.isEmpty {
                    Text(model.language.localized(
                        russian: "Ничего не найдено. Память заполнится по мере разговоров.",
                        english: "Nothing found. Memory fills up as you talk."
                    ))
                    .prismFont(size: 9).foregroundStyle(PrismColors.muted)
                    .prismPadding(.horizontal, 13).prismPadding(.vertical, 8)
                } else {
                    ForEach(snapshot.entries) { entry in
                        ControlSettingRow(
                            Self.memoryDateFormatter.string(from: entry.createdAt),
                            entry.text
                        ) {
                            Button(model.language.localized(russian: "Удалить", english: "Delete")) {
                                _ = PrismChatMemoryStore().deleteEntry(id: entry.id)
                                memorySnapshot = PrismChatMemoryStore().snapshot(limit: 100, query: searchText)
                            }
                            .prismButtonStyle(.bordered).controlSize(.small)
                        }
                    }
                }
            }
            .task(id: searchText) {
                memorySnapshot = PrismChatMemoryStore().snapshot(limit: 100, query: searchText)
            }
            .confirmationDialog(
                model.language.localized(russian: "Удалить всю память чата?", english: "Delete all chat memory?"),
                isPresented: $showsClearMemoryConfirmation
            ) {
                Button(model.language.localized(russian: "Удалить всё", english: "Delete all"), role: .destructive) {
                    _ = PrismChatMemoryStore().deleteAll()
                    memorySnapshot = PrismChatMemoryStore().snapshot(limit: 100, query: searchText)
                }
                Button(model.language.localized(russian: "Отмена", english: "Cancel"), role: .cancel) {}
            }
        } else {
            Text(model.language.localized(russian: "Чтение памяти…", english: "Reading memory…"))
                .prismFont(size: 10).foregroundStyle(PrismColors.muted)
                .task { memorySnapshot = PrismChatMemoryStore().snapshot(limit: 100, query: searchText) }
        }
    }

    private static let memoryDateFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.dateFormat = "dd.MM.yyyy HH:mm"
        return formatter
    }()

    private var sectionDescription: String {
        switch selectedSection {
        case "sessions": return model.language.localized(russian: "Список сессий, загруженных или созданных в этом приложении.", english: "Sessions loaded or created by this app.")
        case "actions": return model.language.localized(russian: "Быстрые действия: новый чат, экспорт, настройки и пресеты.", english: "Quick actions: a new chat, export, settings and presets.")
        case "memory": return model.language.localized(russian: "Записи памяти чата: сколько сохранено, поиск и удаление.", english: "Chat memory entries: how much is stored, search and deletion.")
        case "system": return model.language.localized(russian: "Состояние подключения Prism Core/Gateway.", english: "Prism Core/Gateway connection status.")
        case "usage": return model.language.localized(russian: "Локальные счётчики выбранной сессии из Prism Gateway.", english: "Local counters for the selected session from Prism Gateway.")
        default: return ""
        }
    }

    private var shouldShowNoSearchResult: Bool {
        let query = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else { return false }
        let keywords: [String: String] = [
            "sessions": "сессии sessions session title universal coder research automation documents",
            "actions": "действия actions быстро quick новый чат new chat экспорт export настройки settings пресеты presets",
            "memory": "память memory записи entries база database очистка clear",
            "system": "система system prism core gateway подключение connection status",
            "usage": "использование usage статистика metrics данные стоимость cost лимит limit токены tokens"
        ]
        if selectedSection == "memory" { return false }
        if selectedSection == "sessions" {
            return !model.sessions.contains { $0.title.localizedCaseInsensitiveContains(query) || $0.mode.title.localizedCaseInsensitiveContains(query) }
        }
        return !(keywords[selectedSection] ?? "").localizedCaseInsensitiveContains(query)
    }

    @ViewBuilder
    private var commandContent: some View {
        switch selectedSection {
        case "sessions":
            ControlCard(model.language.localized(russian: "Сессии", english: "Sessions")) {
                ForEach(model.sessions.filter { session in
                    searchText.isEmpty || session.title.localizedCaseInsensitiveContains(searchText) || session.mode.title.localizedCaseInsensitiveContains(searchText)
                }) { session in
                    ControlSettingRow(session.title, session.mode.title) {
                        if session.id == model.selectedSessionID {
                            Image(systemName: "checkmark.circle.fill").foregroundStyle(Color(hex: model.theme.accent))
                        } else {
                            Button(model.language.localized(russian: "Открыть", english: "Open")) {
                                PrismLoadedChatSelection.select(id: session.id, in: model)
                                onClose()
                            }
                            .prismButtonStyle(.bordered).controlSize(.small)
                        }
                    }
                }
            }
        case "actions":
            ControlCard(model.language.localized(russian: "Быстрые действия", english: "Quick actions")) {
                ControlSettingRow(
                    model.language.localized(russian: "Новый чат", english: "New chat"),
                    model.language.localized(russian: "Чистый чат с моделью по умолчанию.", english: "A clean chat with the default model.")
                ) {
                    Button(model.language.localized(russian: "Создать", english: "Create")) {
                        model.newChatInNewTab()
                        onClose()
                    }
                    .prismButtonStyle(.borderedProminent).controlSize(.small)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Экспорт текущего чата", english: "Export current chat"),
                    model.language.localized(russian: "Сохранить переписку в файл.", english: "Save the conversation to a file.")
                ) {
                    Button(model.language.localized(russian: "Экспорт", english: "Export")) {
                        model.exportCurrentChat()
                    }
                    .prismButtonStyle(.bordered).controlSize(.small)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Модели", english: "Models"),
                    model.language.localized(russian: "Список моделей и ключей провайдеров.", english: "The model list and provider keys.")
                ) {
                    Button(model.language.localized(russian: "Открыть", english: "Open")) {
                        PrismSettingsRoute.open(.models, in: model)
                        onClose()
                    }
                    .prismButtonStyle(.bordered).controlSize(.small)
                }
                ControlSettingRow(
                    model.language.localized(russian: "Общие настройки", english: "General settings"),
                    model.language.localized(russian: "Модель по умолчанию, лимиты и уведомления.", english: "Default model, limits and notifications.")
                ) {
                    Button(model.language.localized(russian: "Открыть", english: "Open")) {
                        PrismSettingsRoute.open(.general, in: model)
                        onClose()
                    }
                    .prismButtonStyle(.bordered).controlSize(.small)
                }
            }
            ControlCard(model.language.localized(russian: "Пресеты", english: "Presets")) {
                if model.settingsPresets.isEmpty {
                    Text(model.language.localized(
                        russian: "Пресетов пока нет. Сохраните текущие настройки в «Общих».",
                        english: "No presets yet. Save the current settings in General."
                    ))
                    .prismFont(size: 9).foregroundStyle(PrismColors.muted)
                    .prismPadding(.horizontal, 13).prismPadding(.vertical, 8)
                } else {
                    ForEach(model.settingsPresets) { preset in
                        ControlSettingRow(preset.name, presetSummary(preset)) {
                            Button(model.language.localized(russian: "Применить", english: "Apply")) {
                                model.applySettingsPreset(id: preset.id)
                            }
                            .prismButtonStyle(.bordered).controlSize(.small)
                        }
                    }
                }
            }
        case "memory":
            memorySection
                case "system":
            ControlCard(model.language.localized(russian: "Состояние компонентов", english: "Component status")) {
                ControlSettingRow("Prism Core / Gateway", model.service.status.label) { connectionIndicator }
                if let status = model.startupStatus {
                    let chip = PrismStartupStatusChipPresentation(status: status, language: model.language)
                    ControlSettingRow(
                        model.language.localized(russian: "Ключ и модели", english: "Key and models"),
                        chip.detail
                    ) {
                        PrismScaledHStack(spacing: 6) {
                            Circle().fill(prismStartupTint(chip.tone)).prismFrame(width: 7, height: 7)
                            Text(chip.title).prismFont(size: 9).foregroundStyle(PrismColors.muted)
                        }
                        .accessibilityIdentifier("prism-command-center-startup-status")
                    }
                }
                ControlSettingRow(model.language.localized(russian: "Локальные сессии", english: "Loaded sessions"), "\(model.sessions.count)") {
                    Text("\(model.sessions.count)").prismFont(size: 10, weight: .semibold).foregroundStyle(Color(hex: model.theme.accent))
                }
                ControlSettingRow(model.language.localized(russian: "Текущий режим", english: "Current mode"), model.selectedMode.title) {
                    Text(model.selectedMode.title).prismFont(size: 9).foregroundStyle(PrismColors.muted)
                }
            }
        case "usage":
            let presentation = PrismUsageCenterPresentation(
                snapshot: model.usageSnapshot,
                summary: model.usageCostSummary,
                limitUSD: model.usageCostLimitUSD,
                warning: model.usageCostWarning,
                readError: model.usageError != nil,
                language: model.language
            )
            if let warningMessage = presentation.warningMessage {
                PrismUsageWarningBanner(
                    message: warningMessage,
                    level: presentation.warningLevel,
                    language: model.language
                )
                .accessibilityIdentifier("prism-command-center-usage-warning")
            }
            PrismUsageHistoryCard(
                history: usageHistory,
                accent: model.theme.accent,
                language: model.language
            )
            ControlCard(model.language.localized(russian: "Токены и стоимость", english: "Tokens and cost")) {
                if presentation.hasData {
                    ControlSettingRow(
                        model.language.localized(russian: "Модель", english: "Model"),
                        model.usageSnapshot.model.isEmpty ? model.language.localized(russian: "Не указана", english: "Not reported") : model.usageSnapshot.model
                    ) {
                        Text(presentation.modelName.isEmpty ? "—" : presentation.modelName)
                            .prismFont(size: 9).foregroundStyle(PrismColors.muted).lineLimit(1)
                    }
                    ControlSettingRow(model.language.localized(russian: "Входящие токены", english: "Input tokens"), model.language.localized(russian: "Входная часть запросов этой сессии.", english: "Input counted for this session.")) {
                        Text(presentation.inputTokens).prismFont(size: 10, weight: .semibold, design: .monospaced).monospacedDigit()
                    }
                    ControlSettingRow(model.language.localized(russian: "Исходящие токены", english: "Output tokens"), model.language.localized(russian: "Выходная часть ответов этой сессии.", english: "Output counted for this session.")) {
                        Text(presentation.outputTokens).prismFont(size: 10, weight: .semibold, design: .monospaced).monospacedDigit()
                    }
                    ControlSettingRow(model.language.localized(russian: "Всего токенов", english: "Total tokens"), model.language.localized(russian: "Итоговое значение источника для сессии.", english: "Session total reported by the source.")) {
                        Text(presentation.totalTokens).prismFont(size: 10, weight: .semibold, design: .monospaced).monospacedDigit()
                    }
                    if let reasoning = presentation.reasoningTokens {
                        ControlSettingRow(model.language.localized(russian: "Токены рассуждений", english: "Reasoning tokens"), model.language.localized(russian: "Если источник сообщает это значение.", english: "When reported by the local source.")) {
                            Text(reasoning).prismFont(size: 10, weight: .semibold, design: .monospaced).monospacedDigit()
                        }
                    }
                    ControlSettingRow(model.language.localized(russian: "Вызовы API", english: "API calls"), model.language.localized(russian: "Количество вызовов в локальной сессии.", english: "Calls recorded in the local session.")) {
                        Text(presentation.requestCount).prismFont(size: 10, weight: .semibold, design: .monospaced).monospacedDigit()
                    }
                    ControlSettingRow(model.language.localized(russian: "Стоимость", english: "Cost"), presentation.costCaption) {
                        Text(presentation.cost)
                            .prismFont(size: 12, weight: .semibold, design: .monospaced)
                            .monospacedDigit()
                            .foregroundStyle(Color(hex: model.theme.accent))
                            .accessibilityIdentifier("prism-command-center-usage-cost")
                    }
                }
                if let unavailableMessage = presentation.unavailableMessage {
                    Text(unavailableMessage)
                        .prismFont(size: 10).foregroundStyle(PrismColors.muted)
                        .prismFrame(maxWidth: .infinity, alignment: .leading)
                        .prismPadding(13)
                }
            }
            ControlCard(model.language.localized(russian: "Лимит расхода", english: "Spend limit")) {
                ControlSettingRow(
                    model.language.localized(russian: "Текущий лимит", english: "Current limit"),
                    presentation.limitText
                ) {
                    PrismScaledHStack(spacing: 8) {
                        if let progress = presentation.progress {
                            ProgressView(value: progress)
                                .progressViewStyle(.linear)
                                .tint(PrismUsageWarningBanner.tint(for: presentation.warningLevel, accent: model.theme.accent))
                                .prismFrame(width: 110)
                        }
                        Button(model.language.localized(russian: "Изменить", english: "Change")) {
                            PrismSettingsRoute.open(.costs, in: model)
                        }
                        .prismButtonStyle(.bordered).controlSize(.small)
                        .accessibilityIdentifier("prism-command-center-usage-limit-button")
                    }
                }
                if presentation.warningMessage == nil {
                    Text(PrismUsageSpendLine.text(
                        summary: model.usageCostSummary,
                        limitUSD: model.usageCostLimitUSD,
                        language: model.language
                    ))
                    .prismFont(size: 9).foregroundStyle(PrismColors.dim)
                    .prismFrame(maxWidth: .infinity, alignment: .leading)
                    .prismPadding(.horizontal, 13).prismPadding(.bottom, 10)
                }
            }
            ControlCard(model.language.localized(russian: "Обновление", english: "Refresh")) {
                ControlSettingRow(
                    model.language.localized(russian: "Обновить счётчик", english: "Refresh counters"),
                    model.language.localized(russian: "Читаются только данные текущей локальной сессии.", english: "Reads only this local runtime session.")
                ) {
                    Button {
                        Task { await model.refreshUsageSnapshot() }
                    } label: {
                        if model.isRefreshingUsage { ProgressView().controlSize(.small) }
                        else { Text(model.language.localized(russian: "Обновить", english: "Refresh")) }
                    }
                    .prismButtonStyle(.bordered).controlSize(.small).disabled(model.isRefreshingUsage)
                }
            }
        default:
            EmptyView()
        }
    }

    private var connectionIndicator: some View {
        PrismScaledHStack(spacing: 6) {
            Circle().fill(model.service.status.isConnected ? Color.green : Color(hex: "#D4AE70")).prismFrame(width: 7, height: 7)
            Text(model.service.status.isConnected
                 ? model.language.localized(russian: "Подключено", english: "Connected")
                 : model.language.localized(russian: "Не подключено", english: "Not connected"))
                .prismFont(size: 9).foregroundStyle(PrismColors.muted)
        }
    }
}

private struct ConnectionDetailsOverlay: View {
    @ObservedObject var model: PrismAppModel
    let onClose: () -> Void

    var body: some View {
        ZStack {
            Color.black.opacity(0.68).ignoresSafeArea().onTapGesture(perform: onClose)
            PrismScaledVStack(alignment: .leading, spacing: 13) {
                HStack {
                    PrismScaledVStack(alignment: .leading, spacing: 6) {
                        Text(model.language.localized(russian: "СОСТОЯНИЕ ПОДКЛЮЧЕНИЯ", english: "CONNECTION STATUS"))
                            .prismFont(size: 9, weight: .bold).tracking(1.2).foregroundStyle(PrismColors.muted)
                        Text(model.service.status.isConnected
                             ? model.language.localized(russian: "Core подключён", english: "Core connected")
                             : model.language.localized(russian: "Core не подключён", english: "Core not connected"))
                            .prismFont(size: 17, weight: .semibold)
                    }
                    Spacer()
                    CloseButton(language: model.language, onClose: onClose)
                }
                Text(model.language.localized(
                    russian: "Подключение подтверждается только ответом Prism Gateway. Открытие этого окна не отправляет запрос.",
                    english: "Connectivity is confirmed only by a Prism Gateway response. Opening this panel sends no request."
                ))
                .prismFont(size: 10.5).foregroundStyle(PrismColors.muted).fixedSize(horizontal: false, vertical: true)
                PrismScaledHStack(spacing: 8) {
                    Circle().fill(model.service.status.isConnected ? Color.green : Color(hex: "#D4AE70")).prismFrame(width: 7, height: 7)
                    Text(model.service.status.label).prismFont(size: 10)
                }
                .foregroundStyle(PrismColors.muted)
            }
            .prismPadding(18)
            .prismFrame(maxWidth: 430)
            .background(PrismColors.sidebar)
            .clipShape(RoundedRectangle(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10).stroke(Color.white.opacity(0.12), lineWidth: 1))
            .shadow(color: .black.opacity(0.7), radius: 26, y: 12)
            .prismPadding(20)
        }
        .prismFrame(maxWidth: .infinity, maxHeight: .infinity)
        .onExitCommand(perform: onClose)
    }
}

extension Color {
    init(hex: String) {
        let normalized = hex.hasPrefix("#") ? String(hex.dropFirst()) : hex
        let value = UInt64(normalized, radix: 16) ?? 0xD6D6D6
        self.init(
            .sRGB,
            red: Double((value >> 16) & 0xFF) / 255,
            green: Double((value >> 8) & 0xFF) / 255,
            blue: Double(value & 0xFF) / 255
        )
    }
}
