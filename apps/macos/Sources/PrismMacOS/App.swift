import AppKit
import Combine
import SwiftUI
import Darwin

@MainActor
enum PrismApplicationComposition {
    static func makeModel(
        service: any PrismCoreService,
        distribution: PrismDistributionConfiguration,
        isUIPreview: Bool,
        bundleIdentifier: String?,
        processIdentifier: Int
    ) -> PrismAppModel {
#if PRISM_PRIVATE_BETA
        return makeModel(
            service: service,
            distribution: distribution,
            isUIPreview: isUIPreview,
            bundleIdentifier: bundleIdentifier,
            processIdentifier: processIdentifier,
            providerCredentialStore: PrismGatewayRuntime.shared.providerCredentialStore
        )
#else
        let preferences = PrismDistributionConfiguration.applicationPreferences(
            distribution: distribution,
            isUIPreview: isUIPreview,
            bundleIdentifier: bundleIdentifier,
            processIdentifier: processIdentifier
        )
        return PrismAppModel(service: service, preferences: preferences)
#endif
    }

#if PRISM_PRIVATE_BETA
    static func makeModel(
        service: any PrismCoreService,
        distribution: PrismDistributionConfiguration,
        isUIPreview: Bool,
        bundleIdentifier: String?,
        processIdentifier: Int,
        providerCredentialStore: any PrismProviderCredentialStore
    ) -> PrismAppModel {
        let preferences = PrismDistributionConfiguration.applicationPreferences(
            distribution: distribution,
            isUIPreview: isUIPreview,
            bundleIdentifier: bundleIdentifier,
            processIdentifier: processIdentifier
        )
        return PrismAppModel(
            service: service,
            preferences: preferences,
            distribution: distribution,
            providerCredentialStore: providerCredentialStore,
            isUIPreview: isUIPreview
        )
    }
#endif
}

@MainActor
enum PrismCoreStartupCoordinator {
    static func refreshSessionsOnLaunchIfNeeded(
        model: PrismAppModel,
        arguments: [String]
    ) async {
        guard model.refreshSessionsOnLaunch,
              !PrismGatewayRuntime.usesIsolatedPreviewStores(arguments: arguments),
              !arguments.contains("--ui-smoke"),
              !arguments.contains("--smoke") else { return }
        await model.refreshSessionsOnLaunchOnce()
    }

    static func connectIfNeeded(
        runtime: PrismGatewayRuntime,
        model: PrismAppModel,
        arguments: [String]
    ) async throws {
        let runtimeResourcesURL = runtime.bundledLayout?.resourcesURL ?? Bundle.main.resourceURL
        guard PrismGatewayRuntime.shouldStartBundledCore(
            arguments: arguments,
            resourcesURL: runtimeResourcesURL
        ) else {
            await refreshSessionsOnLaunchIfNeeded(model: model, arguments: arguments)
            return
        }
        guard runtime.launchConfiguration != nil else {
            throw PrismCoreServiceError.transport(
                "Prism Core не найден внутри приложения. Перенесите приложение в /Applications "
                + "или проверьте целостность сборки."
            )
        }
        let startStart = Date()
        guard runtime.start() else {
            let message = runtime.startupError ?? "Prism Core did not start"
            runtime.appendCoreLog("launch: Core failed to start: \(message)")
            throw PrismProviderStageFailure(
                stage: .coreRestart,
                reason: message,
                startupError: runtime.startupError,
                durationSeconds: Date().timeIntervalSince(startStart)
            )
        }
        let readyStart = Date()
        do {
            try await runtime.waitUntilReady()
        } catch {
            runtime.appendCoreLog(
                "launch: Core readiness failed: \(String(describing: error)); "
                + "core_startup_error=\(runtime.startupError ?? "none")"
            )
            throw PrismProviderStageFailure(
                stage: .coreRestart,
                reason: String(describing: error),
                startupError: runtime.startupError,
                durationSeconds: Date().timeIntervalSince(readyStart)
            )
        }
        try await model.connectToCore()
        model.startOnboardingIfNeeded()
        // The catalog is part of "Core is ready": Core may still be starting its
        // provider route and answering with an empty list, so the load retries
        // instead of trusting a single answer.
        _ = await model.loadModelCatalogAtStartup()
        await refreshSessionsOnLaunchIfNeeded(model: model, arguments: arguments)
    }
}

@main
struct PrismMacOSApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @StateObject private var model: PrismAppModel

    init() {
        let runtime = PrismGatewayRuntime.shared
        let endpoint = PrismGatewayRuntime.serviceEndpoint(
            arguments: ProcessInfo.processInfo.arguments,
            bundledEndpoint: runtime.launchConfiguration?.endpoint,
            developmentEndpoint: PrismGatewayRuntime.developmentEndpoint
        )
        let isUIPreview = PrismGatewayRuntime.usesIsolatedPreviewStores(
            arguments: ProcessInfo.processInfo.arguments
        )
        #if PRISM_PRIVATE_BETA
        let composedModel = PrismApplicationComposition.makeModel(
            service: PrismCoreServiceClient(endpoint: endpoint),
            distribution: PrismDistributionConfiguration.current,
            isUIPreview: isUIPreview,
            bundleIdentifier: Bundle.main.bundleIdentifier,
            processIdentifier: Int(ProcessInfo.processInfo.processIdentifier),
            providerCredentialStore: runtime.providerCredentialStore
        )
        _model = StateObject(wrappedValue: composedModel)
        #else
        let composedModel = PrismApplicationComposition.makeModel(
            service: PrismCoreServiceClient(endpoint: endpoint),
            distribution: PrismDistributionConfiguration.current,
            isUIPreview: isUIPreview,
            bundleIdentifier: Bundle.main.bundleIdentifier,
            processIdentifier: Int(ProcessInfo.processInfo.processIdentifier)
        )
        _model = StateObject(wrappedValue: composedModel)
        #endif
        // The ⌘V monitor needs the model (open chat) outside the view tree.
        PrismComposerPasteRouter.shared.register(model: composedModel)
    }

    var body: some Scene {
        WindowGroup("Prism") {
            ContentView(model: model)
                // Only the absolute floor lives here. The standard 980×620 floor is
                // applied by `ContentView` for the non-compact mode, so ⇧⌘C can
                // really shrink the window to `PrismWindowLayout.compactMinimumSize`.
                .frame(
                    minWidth: PrismWindowLayout.launchMinimumSize.width,
                    minHeight: PrismWindowLayout.launchMinimumSize.height
                )
                .task {
                    // Ask before the first turn can finish: a permission sheet that
                    // appears after a task is done is a sheet nobody asked for.
                    await model.prepareNotificationsAtLaunch()
                }
                .onAppear {
                    // The live `@StateObject` instance, not the one built in `init`
                    // (SwiftUI may discard an init-time value).
                    PrismComposerPasteRouter.shared.register(model: model)
                }
        }
        .defaultSize(width: 1180, height: 760)
        .windowResizability(.contentMinSize)
        .commands {
            CommandGroup(replacing: .appSettings) {
                Button(model.language.localized(russian: "Настройки…", english: "Settings…")) {
                    model.openSettings()
                }
                .keyboardShortcut(",", modifiers: .command)
            }
            CommandGroup(replacing: .newItem) {
                Button(model.language.localized(russian: "Новый чат", english: "New Chat")) {
                    PrismKeyboardCommand.newChat.perform(on: model)
                }
                .keyboardShortcut(PrismKeyboardCommand.newChat.shortcut)
                Button(model.language.localized(russian: "Новая вкладка чата", english: "New Chat Tab")) {
                    PrismKeyboardCommand.newChatTab.perform(on: model)
                }
                .keyboardShortcut(PrismKeyboardCommand.newChatTab.shortcut)
            }
            CommandGroup(after: .newItem) {
                Button(model.language.localized(russian: "Закрыть вкладку чата", english: "Close Chat Tab")) {
                    PrismKeyboardCommand.closeChatTab.perform(on: model)
                }
                .keyboardShortcut(PrismKeyboardCommand.closeChatTab.shortcut)
                Button(model.language.localized(russian: "Остановить ответ", english: "Stop Response")) {
                    PrismKeyboardCommand.stopGeneration.perform(on: model)
                }
                .keyboardShortcut(PrismKeyboardCommand.stopGeneration.shortcut)
                ForEach(1...9, id: \.self) { number in
                    Button(model.language.localized(
                        russian: "Перейти к вкладке \(number)",
                        english: "Select Chat Tab \(number)"
                    )) {
                        PrismKeyboardCommand.selectChatTab(number).perform(on: model)
                    }
                    .keyboardShortcut(PrismKeyboardCommand.selectChatTab(number).shortcut)
                }
            }
            CommandMenu("Prism") {
                Button(model.language.localized(russian: "Командный центр", english: "Command Center")) {
                    model.openCommandCenter()
                }
                .keyboardShortcut(".", modifiers: .command)
                Button(model.language.localized(russian: "Экспорт чата…", english: "Export Chat…")) {
                    model.exportCurrentChat()
                }
                .keyboardShortcut("e", modifiers: [.command, .shift])
                Button(model.language.localized(russian: "Экспорт всех чатов…", english: "Export all chats…")) {
                    model.exportAllChats()
                }
                .keyboardShortcut("e", modifiers: [.command, .shift, .option])
                Divider()
                Button(model.language.localized(russian: "Обучение", english: "Getting Started")) {
                    model.restartOnboarding()
                }
            }
            CommandMenu(model.language.localized(russian: "Вид", english: "View")) {
                Button(model.language.localized(russian: "Увеличить интерфейс", english: "Zoom In")) {
                    PrismKeyboardCommand.zoomIn.perform(on: model)
                }
                .keyboardShortcut(PrismKeyboardCommand.zoomIn.shortcut)
                Button(model.language.localized(russian: "Уменьшить интерфейс", english: "Zoom Out")) {
                    PrismKeyboardCommand.zoomOut.perform(on: model)
                }
                .keyboardShortcut(PrismKeyboardCommand.zoomOut.shortcut)
            }
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ notification: Notification) {
        if CommandLine.arguments.contains("--smoke") {
            NSApp.setActivationPolicy(.prohibited)
            Task {
                let code = await PrismSmokeRunner.run()
                exit(code)
            }
            return
        }
        // Honour the stored appearance from the first frame: forcing dark here
        // used to override "Match system" (and a saved light theme) until the
        // window's `onAppear` ran.
        NSApp.appearance = PrismAppearanceMode.stored(in: .standard).nsAppearance
        // ⌘V with an image on the clipboard belongs to the composer; the field
        // editor inside TextEditor would otherwise swallow it as a text paste.
        PrismComposerPasteMonitor.install()
        // Keeps the caret in the composer on launch and whenever the window
        // becomes key again, while respecting a field the user picked.
        PrismComposerFocusCenter.shared.install()
    }

    func applicationWillTerminate(_ notification: Notification) {
        PrismGatewayRuntime.shared.stop()
    }
}

enum PrismOverlayDestination: Equatable {
    case settings
    case commandCenter
}

enum PrismInterfaceScale {
    static let minimum = 0.8
    static let maximum = 1.5
    static let step = 0.1

    static func normalized(_ value: Double) -> Double {
        let stepped = (value / step).rounded() * step
        return min(max(stepped, minimum), maximum)
    }

    static func metric(_ value: CGFloat, at scale: Double) -> CGFloat {
        value * CGFloat(normalized(scale))
    }
}

@MainActor
final class PrismAppModel: ObservableObject {
    struct DevelopmentDestination {
        let title: String
        let isExecutable: Bool
        let note: String
    }

    struct ExecutionBookkeepingSnapshot: Equatable {
        let hasRetryableSubmission: Bool
        let hasExecutionRevision: Bool
        let coordinatorState: ChatExecutionState
    }

    private struct RetryableSubmission {
        let text: String
        let mode: CoreModeID
        let sessionID: UUID
        let modelSelection: PrismModelSelection?
        let generationSettings: PrismGenerationSettings
        let attachmentPayloads: [ComposerAttachmentPayload]
        var actionID: String?
        let reasoningLevel: PrismReasoningLevel
        let reasoningModelKey: PrismModelKey?
    }

    private struct ActiveExecution {
        let localSessionID: UUID
        let runtimeSessionID: String
        let executionID: String
        let token: ChatExecutionToken
        var hasBeenSubmittedToCore = false
    }

    private struct SavedSessionIdentifiers: Sendable {
        let storedID: String
        let runtimeID: String
    }

    private struct SavedSessionResume {
        let requestID: UUID
        let storedID: String
        let task: Task<SavedSessionIdentifiers, Error>
    }

    private struct ChatPresentationState {
        var answerText = ""
        var errorText: String?
        var resultStatus: PrismExecutionStatus?
        var lastCoreResult: PrismCoreResult?
        var sessionStateError: String?
        var pendingApprovals: [String] = []
    }

    static let coreModes = CoreModeID.allCases.map { CoreMode(id: $0) }
    static let developmentDestination = DevelopmentDestination(title: "Coder Max", isExecutable: false, note: "In development")

    private let preferences: UserDefaults
    private let usageSessionStore = PrismUsageSessionStore(history: PrismUsageHistoryStore.shared)
    private let transcriptAttachmentStore: PrismTranscriptAttachmentStore
    let controlPreferences: PrismControlPreferences
#if PRISM_PRIVATE_BETA
    private var distribution: PrismDistributionConfiguration
    private var providerCredentialStore: any PrismProviderCredentialStore
    private let isUIPreview: Bool
    @Published private(set) var privateBetaProviderSettings: PrivateBetaProviderSettingsModel?
    /// Launch-time Keychain read. It runs off the main thread with a timeout,
    /// so the window appears even when macOS is showing an access prompt.
    @Published private(set) var keychainAccessState: PrismKeychainAccessState = .idle
    @Published private(set) var keychainAccessFailure: PrismKeychainAccessError?
    @Published var isKeychainAccessPromptPresented = false
    /// Test seam: how long one Keychain read may take before it is reported.
    var keychainAccessTimeout: TimeInterval = PrismKeychainKeyLoader.defaultTimeout
    private var didPrepareProviderCredentials = false
#endif
    private var retryableSubmissions: [UUID: RetryableSubmission] = [:]
    /// Chats whose last turn ended in a failure the user may resend as a new request.
    /// It is explicit because a transport failure also needs the "Send again" button.
    private var failedSubmissionChatIDs: Set<UUID> = []
    private let executionCoordinator = PerChatExecutionCoordinator()
    private var activeExecutionsByChat: [UUID: ActiveExecution] = [:]
    private var cancellationStatesByChat: [UUID: GenerationCancellationState] = [:]
    private var chatPresentations: [UUID: ChatPresentationState] = [:]
    private var savedSessionResumeTasksByChat: [UUID: SavedSessionResume] = [:]
    private var executionRevisionsByChat: [UUID: UInt64] = [:]
    private var cancellationRequestedExecutionIDs: Set<String> = []
    private var modelCatalogRefreshTask: Task<Bool, Never>?
    /// Bumped whenever Core is replaced (provider switch, restart). A catalog
    /// answer that arrives after the bump belongs to the previous Core process
    /// and must never overwrite the new one.
    private var coreEpisode: UInt64 = 0
    /// Identity of the refresh currently stored in `modelCatalogRefreshTask`, so
    /// a late `defer` from an abandoned task cannot clear a newer one.
    private var modelCatalogRefreshTicket: UUID?
    private var isEnsuringModelCatalog = false
    private var didAttemptStartupCatalogLoad = false
    private var didAttemptProviderRecovery = false
    private var didReportNotificationPermission = false
    /// Attempts the launch-time catalog load made in this app run (diagnostics/tests).
    private(set) var modelCatalogStartupAttempts = 0
    /// Test seam: the launch loader sleeps through this closure.
    var catalogRetrySleep: (TimeInterval) async -> Void = { seconds in
        guard seconds > 0 else { return }
        try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
    }
    private var approvalContinuations: [String: [CheckedContinuation<PrismApprovalDecision, Never>]] = [:]
    private var approvalSessionIDs: [String: UUID] = [:]
    private var approvalTimeoutTasks: [String: Task<Void, Never>] = [:]
    private var cancelledApprovalRequestIDs: Set<String> = []
    /// Requests that expired or could not be presented, shown under the chat.
    @Published private var allApprovalNotices: [PrismApprovalNotice] = []
    /// A timed-out request reopened read-only by «Показать снова».
    @Published private(set) var approvalPreviewRequest: PrismApprovalRequest?
    /// Test seam: the confirmation card waits this long before it denies.
    var approvalTimeoutSeconds: TimeInterval = PrismApprovalPolicy.timeoutSeconds
    /// Test seam: the app window activator used when a card appears.
    var approvalWindowActivator: any PrismAppWindowActivating = PrismAppKitWindowActivator()
    private var didAttemptLaunchSessionRefresh = false
    private let diagnosticsStore: PrismDiagnosticsStore
    @Published private(set) var diagnostics: [PrismDiagnosticEntry] = []
    @Published private(set) var diagnosticsCheckReport: PrismDiagnosticsCheckReport?
    @Published private(set) var isRunningDiagnosticsCheck = false

    @Published var destination: Destination = .workspace
    @Published var activeOverlay: PrismOverlayDestination?
    @Published var selectedMode: CoreModeID
    @Published var selectedSessionID: UUID
    @Published var sessions: [Session]
    @Published var accent: AccentPreset {
        didSet { preferences.set(accent.rawValue, forKey: "prism.accent") }
    }
    @Published var customAccentHex: String {
        didSet { preferences.set(customAccentHex, forKey: "prism.customAccentHex") }
    }
    @Published var language: AppLanguage {
        didSet {
            preferences.set(language.rawValue, forKey: "prism.language")
            refreshUsageCostWarning()
        }
    }
    @Published var defaultMode: CoreModeID {
        didSet { preferences.set(defaultMode.rawValue, forKey: "prism.defaultMode") }
    }
    @Published var refreshSessionsOnLaunch: Bool {
        didSet { preferences.set(refreshSessionsOnLaunch, forKey: "prism.refreshSessionsOnLaunch") }
    }
    @Published var showSidebarOnLaunch: Bool {
        didSet { preferences.set(showSidebarOnLaunch, forKey: "prism.showSidebarOnLaunch") }
    }
    /// The sidebar stays expanded until the welcome tour is finished or skipped,
    /// so the "sessions" step always has a visible anchor.
    var canCollapseSidebar: Bool {
        suppressesOnboarding || onboarding.hasCompleted
    }
    @Published var showsPrismCoreSettings: Bool {
        didSet { preferences.set(showsPrismCoreSettings, forKey: Self.showsPrismCoreSettingsPreferenceKey) }
    }
    @Published private(set) var openChatTabIDs: [UUID]
    @Published var interfaceScale: Double {
        didSet { preferences.set(interfaceScale, forKey: "prism.interfaceScale") }
    }
    @Published var autoScrollToLatest: Bool {
        didSet { preferences.set(autoScrollToLatest, forKey: "prism.autoScrollToLatest") }
    }
    @Published var showMessageTimestamps: Bool {
        didSet { preferences.set(showMessageTimestamps, forKey: "prism.showMessageTimestamps") }
    }
    @Published var showToolMessages: Bool {
        didSet { preferences.set(showToolMessages, forKey: "prism.showToolMessages") }
    }
    @Published var generationSettings: PrismGenerationSettings {
        didSet {
            guard let data = try? JSONEncoder().encode(generationSettings) else {
                preferences.removeObject(forKey: Self.generationSettingsPreferenceKey)
                return
            }
            preferences.set(data, forKey: Self.generationSettingsPreferenceKey)
            applyDefaultReasoningLevelIfNeeded(previousLevel: oldValue.reasoningLevel)
        }
    }
    /// Seeds every chat created after the change. Open and saved chats keep the
    /// model and reasoning level stored on the chat itself.
    @Published var defaultChatSettings: PrismDefaultChatSettings {
        didSet { defaultChatSettings.save(to: preferences) }
    }
    /// Named snapshots of the new-chat defaults. Applying one changes only the
    /// defaults; every open or saved chat keeps its own model and level.
    @Published var settingsPresets: [PrismSettingsPreset] {
        didSet { PrismSettingsPresetsStore.save(settingsPresets, to: preferences) }
    }
    @Published var showLiveResponse: Bool {
        didSet { preferences.set(showLiveResponse, forKey: "prism.showLiveResponse") }
    }
    @Published var composerMaximumLines: Int {
        didSet { preferences.set(composerMaximumLines, forKey: "prism.composerMaximumLines") }
    }
    @Published var messageFontSize: Double {
        didSet { preferences.set(messageFontSize, forKey: "prism.messageFontSize") }
    }
    @Published private var sendTextsByChat: [UUID: String] = [:]
    /// When the last draft chat was created; the repeat interval is measured
    /// against this value. Kept out of `@Published` because it must not redraw.
    private var lastNewChatCreation: Date?
    /// Test seams for the creation rules. Production uses the wall clock and
    /// the 0.3 s repeat interval from `PrismNewChatPolicy`.
    var newChatClock: () -> Date = Date.init
    var newChatRepeatInterval: TimeInterval = PrismNewChatPolicy.repeatInterval
    var sendText: String {
        get { sendTextsByChat[selectedSessionID] ?? "" }
        set { sendTextsByChat[selectedSessionID] = newValue }
    }
    @Published var showApproval = false
    @Published var answerText = ""
    @Published private var streamingAnswers: [UUID: String] = [:]
    /// Reasoning is a parallel channel: a token here can never appear in the
    /// answer body or trigger the answer's auto-scroll observation.
    @Published private var streamingReasonings: [UUID: String] = [:]
    @Published private var streamingToolActivities: [UUID: [PrismToolActivity]] = [:]
    /// Chronology of the live turn. Reasoning and tool events arrive on
    /// separate callbacks; this log is the one place that preserves their
    /// real order for the process section and for the saved message.
    @Published private var streamingProcessEventLogs: [UUID: PrismProcessEventLog] = [:]
    @Published var errorText: String?
    @Published var sessionStateError: String?
    @Published private(set) var selectedWorkspaceURL: URL?
    @Published private var sendingChatIDs: Set<UUID> = []
    @Published private var creatingChatIDs: Set<UUID> = []
    @Published private var cancellingChatIDs: Set<UUID> = []
    @Published private var cancellationAcknowledgedChatIDs: Set<UUID> = []
    @Published private var loadingChatIDs: Set<UUID> = []
    @Published private var compatibilityIsLoadingSession = false
    @Published private var compatibilityIsSending = false
    @Published private var compatibilitySendingSessionID: UUID?
    @Published private var compatibilityIsCancelling = false
    @Published private var compatibilityCancellationAcknowledged = false
    @Published private var compatibilityIsCreatingSession = false
    @Published var isRefreshingSessions = false
    @Published var resultStatus: PrismExecutionStatus?
    @Published var lastCoreResult: PrismCoreResult?
    @Published var usageSnapshot: PrismUsageSnapshot = .unavailable
    @Published var usageError: String?
    @Published var isRefreshingUsage = false
    /// Cumulative token/cost estimate for the open chat.
    @Published private(set) var usageCostSummary: PrismUsageCostSummary = .zero
    /// Non-nil once the chat cost reaches the configured limit.
    @Published private(set) var usageCostWarning: PrismUsageWarning?
    /// User-configurable session cost limit in USD; `nil` disables the warning.
    @Published var usageCostLimitUSD: Double? {
        didSet {
            var settings = PrismUsageCostSettings.load(from: preferences)
            settings.limitUSD = usageCostLimitUSD.map { max(0, $0) }
            settings.save(to: preferences)
            refreshUsageCostWarning()
        }
    }
    @Published var usageCostWarningsEnabled: Bool {
        didSet {
            var settings = PrismUsageCostSettings.load(from: preferences)
            settings.warningEnabled = usageCostWarningsEnabled
            settings.save(to: preferences)
            refreshUsageCostWarning()
        }
    }
    /// Short launch-time answer to “is the app ready to answer?”.
    @Published private(set) var startupStatus: PrismStartupStatus?
    @Published private(set) var isCheckingStartupStatus = false
    @Published var availableToolCapabilities: [String] = []
    @Published var availableToolCapabilitiesMode: CoreModeID?
    @Published var availableToolCapabilitiesError: String?
    @Published var isRefreshingAvailableToolCapabilities = false
    @Published private(set) var hasCompletedCoreHandshake = false
    @Published private var toolCapabilitySettingsRevision = 0
    /// Owner's explicit global switch: every Prism confirmation card is skipped.
    /// The value lives in UserDefaults and is pushed to Core on connect/change.
    @Published var autoApproveAllActions: Bool {
        didSet {
            guard autoApproveAllActions != oldValue else { return }
            preferences.set(
                autoApproveAllActions,
                forKey: Self.autoApproveAllActionsPreferenceKey
            )
            Task { await syncAutoApproveAllActionsToCore() }
        }
    }
    /// Second, off-by-default switch (0.1.6.6): with the master switch also on,
    /// deletion, process kills, and git rollback skip the card too.
    @Published var autoApproveIrreversibleActions: Bool {
        didSet {
            guard autoApproveIrreversibleActions != oldValue else { return }
            preferences.set(
                autoApproveIrreversibleActions,
                forKey: Self.autoApproveIrreversibleActionsPreferenceKey
            )
            Task { await syncAutoApproveAllActionsToCore() }
        }
    }
    /// Last Core refusal to apply the switch; the Tools card shows it.
    @Published private(set) var autoApproveSyncError: String?
    /// True only when both switches are on: the sole state where an
    /// irreversible action may run without a card.
    var hasFullAutoApproval: Bool {
        autoApproveAllActions && autoApproveIrreversibleActions
    }
    /// The chat strip mirrors the saved switch directly: there is no separate
    /// "dismissed" state, so a Settings toggle updates every chat at once.
    var showsAutoApproveBanner: Bool {
        PrismAutoApproveBannerPresentation.isVisible(
            autoApproveAllActions: autoApproveAllActions,
            autoApproveIrreversible: autoApproveIrreversibleActions
        )
    }
    @Published var pendingApprovals: [String] = []
    @Published private var allApprovalRequests: [PrismApprovalRequest] = []
    var approvalRequests: [PrismApprovalRequest] {
        allApprovalRequests.filter { approvalSessionIDs[$0.serverRequestID] == selectedSessionID }
    }
    /// Expired/unshown approvals of the open chat, newest last.
    var approvalNotices: [PrismApprovalNotice] {
        allApprovalNotices.filter { $0.localSessionID == selectedSessionID }
    }
    @Published private(set) var modelCatalog: PrismModelCatalog = .empty
    @Published private(set) var hiddenModelIDsByProvider: [String: [String]] = [:]
    @Published var modelCatalogError: String? = nil
    @Published var isRefreshingModelCatalog = false

    /// Mode actions returned by `prism.actions.catalog`, keyed by mode. The native client keeps no
    /// copy of the action list itself; it only caches what Core just returned.
    @Published private(set) var modeActionsByMode: [CoreModeID: [PrismModeAction]] = [:]
    @Published private(set) var modeActionFailuresByMode: [CoreModeID: PrismActionCatalogFailure] = [:]
    @Published private(set) var loadingModeActionModes: Set<CoreModeID> = []
    @Published private var selectedActionsByChat: [UUID: PrismModeAction] = [:]
    /// Model chosen for the next new chat; the chat itself always stores its own choice.
    private var defaultModelSelection: PrismModelSelection?
    /// Per-mode defaults from Settings, applied when a new chat is created.
    private var modeDefaultModels: PrismModeDefaultModels
    /// Notification authorization, asked once at launch and never re-prompted.
    let notificationPermission: PrismNotificationPermissionController
    /// Completion notifications for turns that run longer than 30 seconds.
    let longTaskNotifications: PrismLongTaskMonitor

    let service: any PrismCoreService

    /// Guided first-run tour. The "already shown" flag lives in `UserDefaults`
    /// (see `PrismOnboardingController.completedPreferenceKey`).
    let onboarding: PrismOnboardingController
    /// UI previews (`--ui-preview` / `--core-preview`) render without the tour.
    private let suppressesOnboarding: Bool
#if PRISM_PRIVATE_BETA
    /// Mandatory provider step that follows the tour and gates the chat.
    private(set) var providerSetup: PrismProviderSetupController
    private var onboardingCascade: AnyCancellable?
#endif

    init(
        service: any PrismCoreService = PrismCoreServiceClient(endpoint: URL(string: "ws://127.0.0.1:9119/api/ws")!),
        preferences: UserDefaults = .standard,
        isUIPreview: Bool = PrismGatewayRuntime.usesIsolatedPreviewStores(
            arguments: ProcessInfo.processInfo.arguments
        )
    ) {
        self.service = service
        self.preferences = preferences
        let arguments = ProcessInfo.processInfo.arguments
        self.suppressesOnboarding = isUIPreview
            || arguments.contains("--ui-preview")
            || arguments.contains("--core-preview")
        self.onboarding = PrismOnboardingController(preferences: preferences)
        self.diagnosticsStore = PrismDiagnosticsStore(preferences: preferences)
        self.transcriptAttachmentStore = PrismTranscriptAttachmentStore(preferences: preferences)
        self.controlPreferences = PrismControlPreferences(defaults: preferences)
        let notificationPermission = PrismNotificationPermissionController()
        self.notificationPermission = notificationPermission
        self.longTaskNotifications = PrismLongTaskMonitor(
            threshold: preferences.object(forKey: Self.longTaskNotificationThresholdKey) as? Double
                ?? PrismLongTaskMonitor.defaultThreshold,
            permissions: notificationPermission
        )
        preferences.removeObject(forKey: Self.workspaceFolderPreferenceKey)
        _selectedWorkspaceURL = Published(initialValue: URL(fileURLWithPath: "/"))
#if PRISM_PRIVATE_BETA
        self.distribution = .current
        let credentialStore = PrismProviderCredentialStoreFactory.make(isUIPreview: isUIPreview)
        self.providerCredentialStore = credentialStore
        self.isUIPreview = isUIPreview
        self.providerSetup = PrismProviderSetupController(
            distribution: .current,
            preferences: preferences,
            credentialStore: credentialStore
        )
#endif
        let restoredDefaultMode = CoreModeID(rawValue: preferences.string(forKey: "prism.defaultMode") ?? "") ?? .universal
        let restoredModeDefaults = PrismModeDefaultModels.load(from: preferences)
        modeDefaultModels = restoredModeDefaults
        let restoredDefaultChatSettings = PrismDefaultChatSettings.load(from: preferences)
        let legacyModelSelection = preferences.data(forKey: Self.modelSelectionPreferenceKey)
            .flatMap { try? JSONDecoder().decode(PrismModelSelection.self, from: $0) }
        defaultModelSelection = legacyModelSelection
        let initialModelSelection = restoredDefaultChatSettings.modelSelection
            ?? restoredModeDefaults.selection(for: restoredDefaultMode)
            ?? legacyModelSelection
        let restoredHiddenModelIDs = preferences.dictionary(forKey: Self.modelVisibilityPreferenceKey) as? [String: [String]] ?? [:]
        _hiddenModelIDsByProvider = Published(initialValue: restoredHiddenModelIDs.compactMapValues { modelIDs in
            let normalized = Array(Set(modelIDs)).sorted()
            return normalized.isEmpty ? nil : normalized
        })
        let restoredGenerationSettings = preferences.data(forKey: Self.generationSettingsPreferenceKey)
            .flatMap { try? JSONDecoder().decode(PrismGenerationSettings.self, from: $0) }
        let initialGenerationSettings = restoredGenerationSettings.map {
            PrismGenerationSettings(
                reasoningLevel: $0.reasoningLevel,
                maxResponseTokens: $0.maxResponseTokens,
                maxToolSteps: $0.maxToolSteps
            )
        } ?? PrismGenerationSettings()
        _generationSettings = Published(initialValue: initialGenerationSettings)
        _defaultChatSettings = Published(initialValue: restoredDefaultChatSettings)
        _settingsPresets = Published(initialValue: PrismSettingsPresetsStore.load(from: preferences))
        // The launch draft is a chat like any other, so it carries the same
        // untitled name instead of a numbered placeholder.
        let initialLanguage = PrismLanguageResolver.initialLanguage(preferences: preferences)
        let initial = Session(
            title: PrismNewChatTitle.title(for: initialLanguage),
            mode: restoredDefaultMode,
            reasoningLevel: restoredDefaultChatSettings.reasoningLevel
                ?? initialGenerationSettings.reasoningLevel,
            modelSelection: initialModelSelection
        )
        sessions = [initial]
        selectedSessionID = initial.id
        _openChatTabIDs = Published(initialValue: [initial.id])
        _selectedMode = Published(initialValue: restoredDefaultMode)
        _accent = Published(initialValue: AccentPreset(rawValue: preferences.string(forKey: "prism.accent") ?? "") ?? .monochrome)
        _customAccentHex = Published(initialValue: preferences.string(forKey: "prism.customAccentHex") ?? "")
        _language = Published(initialValue: initialLanguage)
        _defaultMode = Published(initialValue: restoredDefaultMode)
        _refreshSessionsOnLaunch = Published(initialValue: preferences.object(forKey: "prism.refreshSessionsOnLaunch") as? Bool ?? true)
        _showSidebarOnLaunch = Published(initialValue: preferences.object(forKey: "prism.showSidebarOnLaunch") as? Bool ?? true)
        _showsPrismCoreSettings = Published(initialValue: preferences.object(forKey: Self.showsPrismCoreSettingsPreferenceKey) as? Bool ?? false)
        _autoApproveAllActions = Published(initialValue: preferences.bool(forKey: Self.autoApproveAllActionsPreferenceKey))
        _autoApproveIrreversibleActions = Published(
            initialValue: preferences.bool(forKey: Self.autoApproveIrreversibleActionsPreferenceKey)
        )
        _interfaceScale = Published(initialValue: PrismInterfaceScale.normalized(
            preferences.object(forKey: "prism.interfaceScale") as? Double ?? 1.0
        ))
        _autoScrollToLatest = Published(initialValue: preferences.object(forKey: "prism.autoScrollToLatest") as? Bool ?? true)
        _showMessageTimestamps = Published(initialValue: preferences.object(forKey: "prism.showMessageTimestamps") as? Bool ?? false)
        _showToolMessages = Published(initialValue: preferences.object(forKey: "prism.showToolMessages") as? Bool ?? true)
        _showLiveResponse = Published(initialValue: preferences.object(forKey: "prism.showLiveResponse") as? Bool ?? true)
        _composerMaximumLines = Published(initialValue: min(max(preferences.object(forKey: "prism.composerMaximumLines") as? Int ?? 2, 1), 4))
        _messageFontSize = Published(initialValue: min(max(preferences.object(forKey: "prism.messageFontSize") as? Double ?? 13, 12), 18))
        let usageCostSettings = PrismUsageCostSettings.load(from: preferences)
        _usageCostLimitUSD = Published(initialValue: usageCostSettings.limitUSD)
        _usageCostWarningsEnabled = Published(initialValue: usageCostSettings.warningEnabled)
        diagnostics = diagnosticsStore.load()
#if PRISM_PRIVATE_BETA
        self.providerSetup.setCheckProvider { [weak self] providerID, apiKey in
            guard let self else { return nil }
            return try? await self.service.checkProviderKey(providerID: providerID, apiKey: apiKey)
        }
        subscribeToOnboardingCompletion()
#endif
    }

#if PRISM_PRIVATE_BETA
    convenience init(
        service: any PrismCoreService,
        preferences: UserDefaults,
        distribution: PrismDistributionConfiguration,
        providerCredentialStore: any PrismProviderCredentialStore,
        isUIPreview: Bool = PrismGatewayRuntime.usesIsolatedPreviewStores(
            arguments: ProcessInfo.processInfo.arguments
        )
    ) {
        self.init(service: service, preferences: preferences, isUIPreview: isUIPreview)
        self.distribution = distribution
        self.providerCredentialStore = providerCredentialStore
        self.providerSetup = PrismProviderSetupController(
            distribution: distribution,
            preferences: preferences,
            credentialStore: providerCredentialStore
        )
        self.providerSetup.setCheckProvider { [weak self] providerID, apiKey in
            guard let self else { return nil }
            return try? await self.service.checkProviderKey(providerID: providerID, apiKey: apiKey)
        }
        subscribeToOnboardingCompletion()
    }

    /// The provider step follows every close of the tour: finish, skip, or a tour
    /// that was already completed on an earlier launch.
    ///
    /// `@Published` fires in `willSet`, so `isPresented` still reports the old value
    /// while `skip()` runs. The completion flag is the reliable edge: it turns true
    /// only after the tour has actually closed.
    private func subscribeToOnboardingCompletion() {
        onboardingCascade = onboarding.$hasCompleted
            .removeDuplicates()
            .sink { [weak self] hasCompleted in
                guard hasCompleted, let self else { return }
                MainActor.assumeIsolated {
                    guard !self.suppressesOnboarding else { return }
                    self.providerSetup.startIfNeeded()
                }
            }
    }

    /// Reads provider keys once, off the main thread, before Core is started.
    ///
    /// The window is already on screen here. If macOS refuses the Keychain (or
    /// the prompt never answers), the model keeps the error and shows the
    /// «Разрешите доступ к Связке ключей» sheet instead of freezing.
    func prepareProviderCredentialsAtLaunch() async {
        guard !didPrepareProviderCredentials else { return }
        didPrepareProviderCredentials = true
        await loadProviderCredentials(presentPromptOnFailure: true)
    }

    func retryKeychainAccess() async {
        await loadProviderCredentials(presentPromptOnFailure: true)
        guard keychainAccessState == .ready,
              !hasCompletedCoreHandshake,
              PrismGatewayRuntime.shared.launchConfiguration != nil else { return }
        // Core refused to start while the key was unreadable; retry the same
        // launch handshake once the user has allowed access.
        try? await PrismCoreStartupCoordinator.connectIfNeeded(
            runtime: .shared,
            model: self,
            arguments: ProcessInfo.processInfo.arguments
        )
    }

    func dismissKeychainAccessPrompt() {
        isKeychainAccessPromptPresented = false
    }

    private func loadProviderCredentials(presentPromptOnFailure: Bool) async {
        guard distribution.isPrivateBeta else {
            keychainAccessState = .ready
            return
        }
        keychainAccessState = .loading
        let providerIDs = distribution.configurablePrivateBetaProviderIDs
        guard let priming = providerCredentialStore as? PrismProviderCredentialPriming else {
            // In-memory/preview stores answer immediately and cannot block.
            providerSetup.refreshStoredKeys()
            privateBetaProviderSettings?.refreshStoredCredentialFlags()
            keychainAccessFailure = nil
            keychainAccessState = .ready
            return
        }
        let report = await priming.prime(providerIDs: providerIDs, timeout: keychainAccessTimeout)
        providerSetup.refreshStoredKeys()
        privateBetaProviderSettings?.refreshStoredCredentialFlags()
        if let failure = report.firstAccessError {
            keychainAccessFailure = failure
            keychainAccessState = failure.isAccessProblem ? .accessDenied : .failed
            isKeychainAccessPromptPresented = presentPromptOnFailure && failure.isAccessProblem
        } else {
            keychainAccessFailure = nil
            keychainAccessState = .ready
            isKeychainAccessPromptPresented = false
        }
    }

    func preparePrivateBetaProviderSettings() {
        guard privateBetaProviderSettings == nil else { return }
        if isUIPreview {
            privateBetaProviderSettings = PrivateBetaProviderSettingsModelFactory.make(
                distribution: distribution,
                applicationPreferences: preferences,
                isUIPreview: true,
                previewPreferences: preferences,
                credentialStore: providerCredentialStore,
                restartGateway: { [weak self] in
                    guard let self else { return }
                    try await self.restartCoreForProviderSwitch()
                },
                onProviderActivated: { [weak self] in
                    guard let self else { return }
                    await self.recordModelCatalogRefreshAfterActivation()
                },
                checkProvider: { [weak self] providerID, key in
                    guard let self else { return nil }
                    return try? await self.service.checkProviderKey(providerID: providerID, apiKey: key)
                },
                reportActivationFailure: { [weak self] failure in
                    self?.recordProviderActivationFailure(failure)
                }
            )
        } else {
            privateBetaProviderSettings = PrivateBetaProviderSettingsModel(
                distribution: distribution,
                preferences: preferences,
                credentialStore: providerCredentialStore,
                restartGateway: { [weak self] in
                    guard let self else { return }
                    try await self.restartCoreForProviderSwitch()
                },
                onProviderActivated: { [weak self] in
                    guard let self else { return }
                    await self.recordModelCatalogRefreshAfterActivation()
                },
                checkProvider: { [weak self] providerID, key in
                    guard let self else { return nil }
                    return try? await self.service.checkProviderKey(providerID: providerID, apiKey: key)
                },
                reportActivationFailure: { [weak self] failure in
                    self?.recordProviderActivationFailure(failure)
                }
            )
        }
    }

    /// Refresh the catalog after a switch. A Core that has just restarted can
    /// still answer with an empty list, so this uses the same bounded retry loop
    /// as the launch path; the loop records the failure diagnostic itself.
    private func recordModelCatalogRefreshAfterActivation() async {
        let started = Date()
        let refreshed = await ensureModelCatalogLoaded(reason: "provider-switch")
        guard !refreshed else {
            PrismGatewayRuntime.shared.appendCoreLog(
                "provider switch: model catalog loaded in "
                    + "\(PrismProviderActivationFailure.format(Date().timeIntervalSince(started))) s"
            )
            return
        }
        PrismGatewayRuntime.shared.appendCoreLog(
            "provider switch: model catalog refresh failed: \(modelCatalogError ?? "unknown error")"
        )
    }
#endif

    func disabledToolCapabilityIDs(for mode: CoreModeID) -> [String] {
        let key = toolCapabilityPreferenceKey(for: mode)
        let allowed = Set(PrismToolCapabilityOption.options(for: mode).map(\.id))
        return (preferences.stringArray(forKey: key) ?? [])
            .filter { allowed.contains($0) }
            .sorted()
    }

    func isToolCapabilityEnabled(_ capabilityID: String, for mode: CoreModeID) -> Bool {
        guard PrismToolCapabilityOption.options(for: mode).contains(where: { $0.id == capabilityID }) else {
            return false
        }
        return !disabledToolCapabilityIDs(for: mode).contains(capabilityID)
    }

    func setToolCapabilityEnabled(_ enabled: Bool, capabilityID: String, for mode: CoreModeID) {
        guard PrismToolCapabilityOption.options(for: mode).contains(where: { $0.id == capabilityID }) else { return }
        var disabled = Set(disabledToolCapabilityIDs(for: mode))
        if enabled {
            disabled.remove(capabilityID)
        } else {
            disabled.insert(capabilityID)
        }
        preferences.set(disabled.sorted(), forKey: toolCapabilityPreferenceKey(for: mode))
        toolCapabilitySettingsRevision += 1
    }

    /// Push both saved automatic-approval switches to Core.
    ///
    /// Core keeps the values only in process memory, so this runs after every
    /// successful handshake (including a Core restart) and after each toggle.
    /// A refusal is recorded for the Settings card instead of failing the chat.
    ///
    /// Two quick toggles can complete out of order. Re-reading the values after
    /// each round-trip and re-sending them makes the final Core state match the
    /// switches the owner sees, including a late "on" answer arriving after "off".
    func syncAutoApproveAllActionsToCore() async {
        for _ in 0..<3 {
            let desired = PrismAutoApproveSettings(
                enabled: autoApproveAllActions,
                irreversible: autoApproveIrreversibleActions
            )
            do {
                let applied = try await service.setAutoApproveSettings(
                    enabled: desired.enabled,
                    irreversible: desired.irreversible
                )
                guard applied == desired else {
                    autoApproveSyncError = "Prism Core did not apply the automatic-approval setting"
                    return
                }
                autoApproveSyncError = nil
            } catch {
                autoApproveSyncError = String(describing: error)
                return
            }
            if autoApproveAllActions == desired.enabled,
               autoApproveIrreversibleActions == desired.irreversible {
                return
            }
        }
    }

    /// The banner's «Выключить» button.
    ///
    /// It changes the same published value the Settings switch uses, so the
    /// `didSet` persists it and Core is told at once; the strip disappears on
    /// the next render.
    func disableAutoApproveAllActions() {
        guard autoApproveAllActions else { return }
        autoApproveAllActions = false
    }

    /// The banner's «Настройки…» button: land on the card that owns the switch.
    func openAutoApproveSettings() {
        PrismSettingsRoute.open(.tools, in: self)
    }

    /// Starts the welcome tour once per installation, after Core has connected.
    func startOnboardingIfNeeded() {
        guard !suppressesOnboarding else { return }
        onboarding.startIfNeeded()
#if PRISM_PRIVATE_BETA
        // A tour that was already finished must not hide the mandatory provider step.
        if !onboarding.isPresented {
            providerSetup.startIfNeeded()
        }
#endif
    }

    /// Reopens the tour from the first step and clears the stored "already shown" mark.
    func restartOnboarding() {
#if PRISM_PRIVATE_BETA
        providerSetup.dismiss()
#endif
        onboarding.restart()
    }

#if PRISM_PRIVATE_BETA
    /// Opens the mandatory provider step from the chat banner.
    func openProviderSetup() {
        guard !suppressesOnboarding else { return }
        providerSetup.presentSetup()
    }

    /// UI previews never show provider setup or its chat banner.
    var allowsProviderSetupUI: Bool { !suppressesOnboarding }

    /// The banner is part of the chat area and follows the deferred/completed state.
    var showsProviderKeyBanner: Bool {
        allowsProviderSetupUI && providerSetup.showsMissingKeyBanner
    }
#endif

    // MARK: - Workspace

    /// Core works against the whole disk by default. `/` is the intended root
    /// for the file tools, not a missing folder, so the chat never asks for a
    /// workspace and never hides file actions behind a banner.
    var hasUsableWorkspaceFolder: Bool {
        PrismWorkspaceFolderPolicy.isUsable(selectedWorkspaceURL)
    }

    func connectToCore() async throws {
        hasCompletedCoreHandshake = false
        // A restarted Core can support a method the previous process refused.
        invalidateModeActionCache()
        let started = Date()
        let startupError = PrismGatewayRuntime.shared.startupError
        do {
            let capabilities: [String]
            do {
                capabilities = try await service.availableCapabilities(for: .universal)
            } catch let failure as PrismActivationStageError {
                throw failure
            } catch {
                throw PrismProviderStageFailure(
                    stage: .capabilities,
                    reason: "Не удалось получить возможности Prism Core: \(String(describing: error))",
                    startupError: startupError,
                    durationSeconds: Date().timeIntervalSince(started)
                )
            }
            guard !capabilities.isEmpty else {
                throw PrismProviderStageFailure(
                    stage: .capabilities,
                    reason: "Prism Core вернул пустой список возможностей Universal.",
                    startupError: startupError,
                    durationSeconds: Date().timeIntervalSince(started)
                )
            }
            guard service.status.isConnected else {
                throw PrismProviderStageFailure(
                    stage: .coreReconnect,
                    reason: "Prism Core не подтвердил WebSocket-подключение после перезапуска.",
                    startupError: startupError,
                    durationSeconds: Date().timeIntervalSince(started)
                )
            }
            hasCompletedCoreHandshake = true
            // The preference is the source of truth and Core keeps no copy
            // across restarts, so every successful handshake re-applies it.
            await syncAutoApproveAllActionsToCore()
        } catch {
            hasCompletedCoreHandshake = false
            throw error
        }
    }

    /// Drop the connection to the previous Core process and hand-shake with the new one.
    func reconnectToCore() async throws {
        await service.resetTransport()
        coreEpisode &+= 1
        modelCatalogRefreshTask = nil
        modelCatalogRefreshTicket = nil
        isRefreshingModelCatalog = false
        isEnsuringModelCatalog = false
        modelCatalog = .empty
        modelCatalogError = nil
        try await connectToCore()
    }

#if PRISM_PRIVATE_BETA
    /// Restart the bundled Core and re-handshake for a provider switch.
    ///
    /// Every stage is timed, thrown as `PrismProviderStageFailure`, written to
    /// `<runtimeHome>/logs/core.log`, and — when it fails — recorded in «Диагностика».
    func restartCoreForProviderSwitch() async throws {
        let runtime = PrismGatewayRuntime.shared
        let totalStart = Date()
        do {
            let timings = try await runtime.restartAndWait()
            runtime.appendCoreLog(
                "provider switch: Core restart ok in "
                    + "\(PrismProviderActivationFailure.format(timings.total)) s "
                    + "(stop \(PrismProviderActivationFailure.format(timings.stop)) s, "
                    + "spawn \(PrismProviderActivationFailure.format(timings.start)) s, "
                    + "readiness \(PrismProviderActivationFailure.format(timings.readiness)) s)"
            )
        } catch let failure as PrismProviderStageFailure {
            throw failure
        } catch {
            throw PrismProviderStageFailure(
                stage: .coreRestart,
                reason: String(describing: error),
                startupError: runtime.startupError,
                durationSeconds: Date().timeIntervalSince(totalStart)
            )
        }

        let reconnectStart = Date()
        do {
            try await reconnectToCore()
        } catch let failure as PrismProviderStageFailure {
            runtime.appendCoreLog(
                "provider switch: reconnect failed at stage \(failure.stage.rawValue): \(failure.reason)"
            )
            throw failure
        } catch {
            throw PrismProviderStageFailure(
                stage: .coreReconnect,
                reason: String(describing: error),
                startupError: runtime.startupError,
                durationSeconds: Date().timeIntervalSince(reconnectStart),
                stageTimings: runtime.lastRestartTimings?.summary
            )
        }
        runtime.appendCoreLog(
            "provider switch: reconnected in "
                + "\(PrismProviderActivationFailure.format(Date().timeIntervalSince(reconnectStart))) s"
        )
    }

    /// The provider that is currently selected, for diagnostics (never a key).
    var activeProviderDiagnosticsInfo: (id: String, name: String)? {
        guard let id = preferences.string(
            forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey
        ) else { return nil }
        let name = distribution.visiblePrivateBetaProviderCards.first(where: { $0.id == id })?.title ?? id
        return (id, name)
    }
#endif

    func resetToolCapabilities(for mode: CoreModeID) {
        preferences.removeObject(forKey: toolCapabilityPreferenceKey(for: mode))
        toolCapabilitySettingsRevision += 1
    }

    func refreshAvailableToolCapabilities(for mode: CoreModeID) async {
        guard !isRefreshingAvailableToolCapabilities else { return }
        isRefreshingAvailableToolCapabilities = true
        defer { isRefreshingAvailableToolCapabilities = false }
        do {
            availableToolCapabilities = Array(Set(try await service.availableCapabilities(for: mode))).sorted()
            availableToolCapabilitiesMode = mode
            availableToolCapabilitiesError = nil
        } catch {
            availableToolCapabilities = []
            availableToolCapabilitiesMode = mode
            availableToolCapabilitiesError = String(describing: error)
        }
    }

    func filteredToolCapabilities(_ serverCapabilities: [String], for mode: CoreModeID) -> [String] {
        let available = Set(serverCapabilities)
        let disabled = Set(disabledToolCapabilityIDs(for: mode))
        return PrismToolCapabilityOption.options(for: mode)
            .map(\.id)
            .filter { available.contains($0) && !disabled.contains($0) }
    }

    private func toolCapabilityPreferenceKey(for mode: CoreModeID) -> String {
        "prism.disabledToolCapabilities.\(mode.coreModeID)"
    }


    static let modelSelectionPreferenceKey = "prism.modelSelection"
    static let modelVisibilityPreferenceKey = "prism.modelVisibility.hiddenModelIDsByProvider"
    static let chatModesPreferenceKey = "prism.chatModesByStoredID"
    static let generationSettingsPreferenceKey = "prism.generationSettings"
    static let showsPrismCoreSettingsPreferenceKey = "prism.settings.showsPrismCore"
    static let autoApproveAllActionsPreferenceKey = "prism.settings.autoApproveAllActions"
    static let autoApproveIrreversibleActionsPreferenceKey = "prism.settings.autoApproveIrreversibleActions"
    static let workspaceFolderPreferenceKey = "prism.workspaceFolder"
    static let longTaskNotificationThresholdKey = "prism.longTaskNotifications.thresholdSeconds"

    var availableModelProviders: [PrismModelProvider] {
        modelProvidersForManagement.compactMap { provider in
            let visibleModels = provider.models.filter { isModelVisible(providerID: provider.id, modelID: $0) }
            guard !visibleModels.isEmpty else { return nil }
            return PrismModelProvider(
                id: provider.id,
                name: provider.name,
                models: visibleModels,
                isCurrent: provider.isCurrent
            )
        }
    }

    var modelProvidersForManagement: [PrismModelProvider] {
#if PRISM_PRIVATE_BETA
        if distribution.channel == "private-beta" {
            guard let activeProviderID = activePrivateBetaProviderID else { return [] }
            return modelCatalog.providers.compactMap { provider in
                guard distribution.privateBetaProviderID(forRouteProviderID: provider.id) == activeProviderID else {
                    return nil
                }
                let allowedModels = distribution.allowedModels(for: activeProviderID, discovered: provider.models)
                guard !allowedModels.isEmpty else { return nil }
                return PrismModelProvider(
                    id: provider.id,
                    name: provider.name,
                    models: allowedModels,
                    isCurrent: provider.isCurrent
                )
            }
        }
#endif
        return modelCatalog.providers
    }

    func isModelVisible(providerID: String, modelID: String) -> Bool {
        !(hiddenModelIDsByProvider[providerID]?.contains(modelID) ?? false)
    }

    func setModelVisible(_ visible: Bool, providerID: String, modelID: String) {
        guard modelProvidersForManagement.contains(where: {
            $0.id == providerID && $0.models.contains(modelID)
        }) else { return }

        var hiddenModelsByProvider = hiddenModelIDsByProvider
        var hiddenModelIDs = Set(hiddenModelsByProvider[providerID] ?? [])
        if visible {
            hiddenModelIDs.remove(modelID)
        } else {
            hiddenModelIDs.insert(modelID)
        }

        if hiddenModelIDs.isEmpty {
            hiddenModelsByProvider.removeValue(forKey: providerID)
        } else {
            hiddenModelsByProvider[providerID] = hiddenModelIDs.sorted()
        }
        hiddenModelIDsByProvider = hiddenModelsByProvider
        preferences.set(hiddenModelsByProvider, forKey: Self.modelVisibilityPreferenceKey)

        if !visible,
           selectedModelSelection?.providerID == providerID,
           selectedModelSelection?.modelID == modelID {
            persistModelSelection(nil)
        }
    }

#if PRISM_PRIVATE_BETA
    private var activePrivateBetaProviderID: String? {
        guard distribution.isPrivateBeta,
              let activeProviderID = preferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey),
              distribution.configurablePrivateBetaProviderIDs.contains(activeProviderID),
              let savedKey = try? providerCredentialStore.loadAPIKey(for: activeProviderID),
              !savedKey.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return nil }
        return activeProviderID
    }
#endif

    var modelPickerTitle: String {
        if let selection = selectedModelSelection, isModelSelectionAvailable(selection) {
            return selection.modelID
        }
        if let current = availableModelProviders.first(where: {
            $0.id == modelCatalog.currentProvider && $0.models.contains(modelCatalog.currentModel)
        }) {
            return current.models.first(where: { $0 == modelCatalog.currentModel }) ?? modelCatalog.currentModel
        }
        return availableModelProviders.first?.models.first
            ?? language.localized(russian: "Модель не выбрана", english: "No model selected")
    }

    @discardableResult
    func refreshModelCatalog(refresh: Bool = false) async -> Bool {
        let episode = coreEpisode
        if let refreshTask = modelCatalogRefreshTask {
            return await refreshTask.value
        }
        isRefreshingModelCatalog = true
        let ticket = UUID()
        modelCatalogRefreshTicket = ticket
        let refreshTask = Task { @MainActor [weak self] in
            guard let self else { return false }
            defer {
                // Only the task that still owns the slot may clear it: a Core
                // restart replaces the slot, and the abandoned task must not
                // wipe the new one or flip the spinner.
                if self.modelCatalogRefreshTicket == ticket {
                    self.isRefreshingModelCatalog = false
                    self.modelCatalogRefreshTask = nil
                    self.modelCatalogRefreshTicket = nil
                }
            }
            do {
                let catalog = try await self.service.modelOptions(refresh: refresh)
                // The answer may have crossed a Core restart; the new process is
                // the authority for what the picker offers.
                guard self.coreEpisode == episode else { return false }
                self.modelCatalog = catalog
                self.modelCatalogError = nil
                if let selection = self.selectedModelSelection,
                   self.catalogRejects(selection) {
                    // Only a catalog that names the selection's provider (or
                    // makes it the current one) may retire the choice. A
                    // catalog for a different provider can arrive before the
                    // saved provider's list is ready; clearing on it reset the
                    // model to the first entry and produced the first HTTP 400
                    // after a restart.
                    self.persistModelSelection(nil)
                }
                await self.refreshStartupStatus(loadCatalogIfEmpty: false)
                return true
            } catch {
                if self.coreEpisode == episode {
                    self.modelCatalogError = String(describing: error)
                }
                return false
            }
        }
        modelCatalogRefreshTask = refreshTask
        return await refreshTask.value
    }

    /// Launch/provider-switch entry point: keeps asking Core until the catalog
    /// actually lists models for the active provider.
    ///
    /// Returns false when no provider is configured (onboarding owns that case)
    /// or when the retry budget is spent; the caller decides whether to restart
    /// Core once with the stored provider selection.
    @discardableResult
    func ensureModelCatalogLoaded(providerID explicitProviderID: String? = nil, reason: String) async -> Bool {
        let providerID = explicitProviderID ?? catalogStartupProviderID
        guard let providerID, !providerID.isEmpty else { return false }
        if PrismModelCatalogStartupPolicy.isUsable(modelCatalog, providerID: providerID) {
            return true
        }
        guard !isEnsuringModelCatalog else { return false }
        isEnsuringModelCatalog = true
        defer { isEnsuringModelCatalog = false }

        let loader = PrismModelCatalogStartupLoader(
            providerID: { providerID },
            load: { [weak self] refresh in
                guard let self else { throw PrismCoreServiceError.transport("app model released") }
                let loaded = await self.refreshModelCatalog(refresh: refresh)
                if !loaded, let error = self.modelCatalogError {
                    throw PrismCoreServiceError.transport(error)
                }
                return self.modelCatalog
            },
            sleep: catalogRetrySleep
        )
        let outcome = await loader.run()
        modelCatalogStartupAttempts = outcome.attempts
        let usable = PrismModelCatalogStartupPolicy.isUsable(outcome.catalog, providerID: providerID)
        if usable {
            PrismGatewayRuntime.shared.appendCoreLog(
                "\(reason): model catalog loaded after \(outcome.attempts) attempt(s), "
                    + "models \(PrismModelCatalogStartupPolicy.usableModelCount(in: outcome.catalog, providerID: providerID))"
            )
        } else {
            PrismGatewayRuntime.shared.appendCoreLog(
                "\(reason): model catalog still empty after \(outcome.attempts) attempt(s): "
                    + "\(outcome.lastError ?? "no models for \(providerID)")"
            )
            recordDiagnostic(PrismDiagnosticRecord(
                chatTitle: currentDiagnosticChatTitle,
                message: "Каталог моделей пуст после \(outcome.attempts) попыток загрузки. "
                    + "Провайдер: \(providerID). \(outcome.lastError ?? "")",
                plainTitle: "Список моделей не загрузился",
                plainHint: "Повторите обновление списка моделей или проверьте ключ провайдера.",
                stage: PrismProviderActivationStage.modelCatalog.rawValue,
                providerID: providerID,
                providerName: activeProviderDisplayName(for: providerID),
                startupError: PrismGatewayRuntime.shared.startupError
            ))
        }
        return usable
    }

    /// Startup wrapper: one catalog load per app run, plus a single Core restart
    /// when Core itself came up without the provider route (a key that was saved
    /// but not visible to the child process is the known failure mode).
    @discardableResult
    func loadModelCatalogAtStartup() async -> Bool {
        guard !didAttemptStartupCatalogLoad else {
            return PrismModelCatalogStartupPolicy.isUsable(modelCatalog, providerID: catalogStartupProviderID)
        }
        didAttemptStartupCatalogLoad = true
        let providerID = catalogStartupProviderID
        guard let providerID, !providerID.isEmpty else { return false }
        if await ensureModelCatalogLoaded(providerID: providerID, reason: "launch") { return true }
        guard !didAttemptProviderRecovery, hasStoredProviderKey(providerID) else { return false }
        didAttemptProviderRecovery = true
        PrismGatewayRuntime.shared.appendCoreLog(
            "launch: Core came up without models for \(providerID); restarting Core once with the saved provider"
        )
#if PRISM_PRIVATE_BETA
        do {
            try await restartCoreForProviderSwitch()
        } catch {
            PrismGatewayRuntime.shared.appendCoreLog(
                "launch: provider recovery restart failed: \(String(describing: error))"
            )
            return false
        }
        return await ensureModelCatalogLoaded(providerID: providerID, reason: "launch-recovery")
#else
        return false
#endif
    }

    /// Display name for the active provider, when the build knows one.
    private func activeProviderDisplayName(for providerID: String) -> String {
#if PRISM_PRIVATE_BETA
        return activeProviderDiagnosticsInfo?.name ?? providerID
#else
        return providerID
#endif
    }

    /// The route a send uses when the chat itself has no explicit model. It is a
    /// read-only fallback, not a hidden selection: the picker keeps showing "no
    /// model chosen" until the user (or a mode default) picks one, but the request
    /// still names a model instead of failing inside Core with `provider_error`.
    var catalogDefaultSelection: PrismModelSelection? {
        guard let preferred = PrismModelCatalogStartupPolicy.preferredModel(
            in: modelCatalog,
            providerID: catalogStartupProviderID
        ) else { return nil }
        let name = modelCatalog.providers.first { $0.id == preferred.providerID }?.name
            ?? preferred.providerID
        return PrismModelSelection(
            providerID: preferred.providerID,
            modelID: preferred.modelID,
            providerName: name
        )
    }

    /// Asks for the notification permission before the first long turn can end,
    /// so the system sheet never races a finished task. A refusal is reported in
    /// diagnostics once and is never turned into a repeated prompt.
    func prepareNotificationsAtLaunch() async {
#if PRISM_PRIVATE_BETA
        guard !isUIPreview else { return }
#endif
        guard !PrismProcessEnvironment.isRunningTests else { return }
        let state = await notificationPermission.requestIfNeeded()
        guard state == .denied, !didReportNotificationPermission else { return }
        didReportNotificationPermission = true
        let hint = notificationPermission.hint(in: language) ?? ""
        recordDiagnostic(PrismDiagnosticRecord(
            chatTitle: currentDiagnosticChatTitle,
            message: hint,
            plainTitle: language.localized(
                russian: "Уведомления о завершении задач выключены",
                english: "Task completion notifications are off"
            ),
            plainHint: language.localized(
                russian: "Долгие задачи завершатся, но система не покажет уведомление.",
                english: "Long tasks still complete; the system just will not show a notification."
            )
        ))
        PrismGatewayRuntime.shared.appendCoreLog("notifications: permission denied; completion alerts are off")
    }

    private var catalogStartupProviderID: String? {
#if PRISM_PRIVATE_BETA
        return activePrivateBetaProviderID
#else
        return modelCatalog.currentProvider.isEmpty ? nil : modelCatalog.currentProvider
#endif
    }

    private func hasStoredProviderKey(_ providerID: String) -> Bool {
#if PRISM_PRIVATE_BETA
        if let settings = privateBetaProviderSettings {
            return settings.hasSavedAPIKey(providerID: providerID)
        }
        if let stored = try? providerCredentialStore.loadAPIKey(for: providerID) {
            return !stored.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        }
#endif
        return false
    }

    /// Record a failure together with the chat that was open at that moment.
    func recordDiagnostic(_ message: String) {
        let trimmed = message.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        let described = PrismErrorCatalog.describe(trimmed)
        recordDiagnostic(PrismDiagnosticRecord(
            chatTitle: currentDiagnosticChatTitle,
            message: trimmed,
            plainTitle: described.title,
            plainHint: described.hint
        ))
    }

    /// Record a fully described failure (stage, provider, timing, startup text).
    func recordDiagnostic(_ record: PrismDiagnosticRecord) {
        guard !record.message.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        let entry = diagnosticsStore.record(record)
        diagnostics.append(entry)
        if diagnostics.count > PrismDiagnosticsStore.limit {
            diagnostics.removeFirst(diagnostics.count - PrismDiagnosticsStore.limit)
        }
    }

    var currentDiagnosticChatTitle: String {
        sessions.first(where: { $0.id == selectedSessionID })?.title ?? "—"
    }

    /// Record a failed provider switch in both journals: the Core log file and «Диагностика».
    func recordProviderActivationFailure(_ failure: PrismProviderActivationFailure) {
        PrismGatewayRuntime.shared.appendCoreLog(failure.journalLine)
        recordDiagnostic(failure.diagnosticRecord(chatTitle: currentDiagnosticChatTitle))
    }

    func clearDiagnostics() {
        diagnostics.removeAll()
        diagnosticsStore.clear()
    }

    func exportCurrentChat() {
        guard let session = sessions.first(where: { $0.id == selectedSessionID }) else { return }
        let markdown = PrismChatExporter.markdown(
            title: session.title,
            mode: session.mode.rawValue,
            messages: session.messages
        )
        PrismChatExporter.presentSavePanel(
            markdown: markdown,
            suggestedName: PrismChatExporter.suggestedFileName(title: session.title)
        )
    }

    func exportAllChats() {
        let markdown = PrismChatExporter.allChatsMarkdown(sessions: sessions)
        PrismChatExporter.presentSavePanel(
            markdown: markdown,
            suggestedName: PrismChatExporter.suggestedAllChatsFileName(),
            title: language.localized(russian: "Экспорт всех чатов", english: "Export all chats")
        )
    }

    /// Checks Core, the data folder, and the active provider key without a model request.
    func runFullDiagnosticsCheck() async {
        guard !isRunningDiagnosticsCheck else { return }
        isRunningDiagnosticsCheck = true
        defer { isRunningDiagnosticsCheck = false }

        var results: [PrismDiagnosticsCheckResult] = []

        let coreConnected = service.status.isConnected
        results.append(PrismDiagnosticsCheckResult(
            id: .core,
            state: coreConnected ? .passed : .failed,
            detail: coreConnected
                ? language.localized(russian: "Core отвечает.", english: "Core is responding.")
                : language.localized(russian: "Нет связи с Core.", english: "Core is not connected.")
        ))

        if let runtimeHomeURL = PrismGatewayRuntime.shared.launchConfiguration?.runtimeHomeURL {
            do {
                try PrismGatewayRuntime.verifyRuntimeHomeAccess(runtimeHomeURL)
                results.append(PrismDiagnosticsCheckResult(
                    id: .dataFolder,
                    state: .passed,
                    detail: runtimeHomeURL.path
                ))
            } catch {
                results.append(PrismDiagnosticsCheckResult(
                    id: .dataFolder,
                    state: .failed,
                    detail: error.localizedDescription
                ))
            }
        } else {
            results.append(PrismDiagnosticsCheckResult(
                id: .dataFolder,
                state: .skipped,
                detail: language.localized(russian: "Папка данных ещё не создана.", english: "The data folder has not been created yet.")
            ))
        }

        results.append(await activeProviderKeyCheckResult())
        diagnosticsCheckReport = PrismDiagnosticsCheckReport(results: results)
    }

    private func activeProviderKeyCheckResult() async -> PrismDiagnosticsCheckResult {
#if PRISM_PRIVATE_BETA
        preparePrivateBetaProviderSettings()
        guard let settings = privateBetaProviderSettings,
              let providerID = preferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey),
              settings.providerIDs.contains(providerID) else {
            return PrismDiagnosticsCheckResult(
                id: .providerKey,
                state: .skipped,
                detail: language.localized(russian: "Активный провайдер не выбран.", english: "No active provider is selected.")
            )
        }
        await settings.checkKey(providerID: providerID)
        guard let check = settings.checkResults[providerID] else {
            return PrismDiagnosticsCheckResult(
                id: .providerKey,
                state: .skipped,
                detail: language.localized(russian: "Проверка ключа не выполнялась.", english: "The key was not checked.")
            )
        }
        switch check.status {
        case "ok":
            return PrismDiagnosticsCheckResult(
                id: .providerKey,
                state: .passed,
                detail: language.localized(russian: "Ключ принят, моделей: ", english: "The key was accepted, models: ") + "\(check.models)"
            )
        case "no_key":
            return PrismDiagnosticsCheckResult(
                id: .providerKey,
                state: .failed,
                detail: language.localized(russian: "Ключ не задан.", english: "No key is configured.")
            )
        case "unauthorized", "invalid":
            return PrismDiagnosticsCheckResult(
                id: .providerKey,
                state: .failed,
                detail: language.localized(russian: "Провайдер отклонил ключ.", english: "The provider rejected the key.")
            )
        case "unreachable":
            return PrismDiagnosticsCheckResult(
                id: .providerKey,
                state: .failed,
                detail: language.localized(
                    russian: "Сервер не ответил: нет связи или запрос заблокирован.",
                    english: "No response: the endpoint is unreachable or the request was blocked."
                )
            )
        default:
            return PrismDiagnosticsCheckResult(
                id: .providerKey,
                state: .failed,
                detail: language.localized(russian: "Проверка вернула неожиданный результат.", english: "The check returned an unexpected result.")
            )
        }
#else
        return PrismDiagnosticsCheckResult(
            id: .providerKey,
            state: .skipped,
            detail: language.localized(russian: "Проверка ключа доступна в частной бета-сборке.", english: "The key check is available in the private beta build.")
        )
#endif
    }

    /// The model chosen for the chat that is currently open.
    var selectedModelSelection: PrismModelSelection? {
        selectedSession?.modelSelection
    }

    func modelSelection(for sessionID: UUID) -> PrismModelSelection? {
        sessions.first(where: { $0.id == sessionID })?.modelSelection
    }

    func selectModel(providerID: String, modelID: String) {
        guard let provider = availableModelProviders.first(where: { $0.id == providerID }),
              provider.models.contains(modelID) else { return }
        persistModelSelection(PrismModelSelection(
            providerID: providerID,
            modelID: modelID,
            providerName: provider.name
        ))
    }

    /// Default model for a mode, used by every chat created after this call.
    func defaultModel(for mode: CoreModeID) -> PrismModelSelection? {
        modeDefaultModels.selection(for: mode)
    }

    var modeDefaultModelSelections: [CoreModeID: PrismModelSelection] {
        modeDefaultModels.allSelections
    }

    /// Stores the default without catalog validation; the settings screen passes
    /// selections that came from the current catalog.
    func setDefaultModel(_ selection: PrismModelSelection, for mode: CoreModeID) {
        modeDefaultModels.set(selection, for: mode)
        modeDefaultModels.save(to: preferences)
    }

    /// Convenience for UI pickers: rejects a provider/model pair that is not in
    /// the current catalog, so a stale picker cannot persist a dead route.
    @discardableResult
    func setDefaultModel(providerID: String, modelID: String, for mode: CoreModeID) -> Bool {
        guard let provider = availableModelProviders.first(where: { $0.id == providerID }),
              provider.models.contains(modelID) else { return false }
        setDefaultModel(
            PrismModelSelection(providerID: providerID, modelID: modelID, providerName: provider.name),
            for: mode
        )
        return true
    }

    func clearDefaultModel(for mode: CoreModeID) {
        modeDefaultModels.set(nil, for: mode)
        modeDefaultModels.save(to: preferences)
    }

    /// Default model for chats created from now on, independent of the mode.
    /// Validated against the current catalog so a stale picker cannot save a
    /// dead route; the provider name comes from the catalog entry.
    @discardableResult
    func setDefaultChatModel(providerID: String, modelID: String) -> Bool {
        guard let provider = availableModelProviders.first(where: { $0.id == providerID }),
              provider.models.contains(modelID) else { return false }
        defaultChatSettings.modelSelection = PrismModelSelection(
            providerID: providerID,
            modelID: modelID,
            providerName: provider.name
        )
        return true
    }

    /// Clears only the model part; a configured reasoning level is kept.
    func clearDefaultChatModel() {
        defaultChatSettings.modelSelection = nil
    }

    /// `nil` means "use the generation settings" for chats created later.
    func setDefaultChatReasoningLevel(_ level: PrismReasoningLevel?) {
        defaultChatSettings.reasoningLevel = level
    }

    /// Captures the current new-chat defaults as a named preset.
    ///
    /// The name is trimmed; a blank name is refused. An existing preset whose
    /// name matches in any case is replaced in place, keeping its identity and
    /// original creation date, so the preset list never grows duplicates.
    @discardableResult
    func saveCurrentSettingsAsPreset(named name: String) -> PrismSettingsPreset? {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return nil }

        var updated = settingsPresets
        let existingIndex = updated.firstIndex {
            $0.name.caseInsensitiveCompare(trimmed) == .orderedSame
        }
        let preset = PrismSettingsPreset(
            id: existingIndex.map { updated[$0].id } ?? UUID(),
            name: trimmed,
            modelSelection: defaultChatSettings.modelSelection,
            reasoningLevel: defaultChatSettings.reasoningLevel,
            maxToolSteps: generationSettings.maxToolSteps,
            maxResponseTokens: generationSettings.maxResponseTokens,
            createdAt: existingIndex.map { updated[$0].createdAt } ?? Date()
        )
        if let existingIndex {
            updated[existingIndex] = preset
        } else {
            updated.append(preset)
        }
        settingsPresets = updated
        return preset
    }

    /// Applies a preset to the defaults for chats created from now on.
    /// A `nil` model or level clears that default. Open and saved chats keep
    /// their own model and reasoning level untouched.
    func applySettingsPreset(id: UUID) {
        guard let preset = settingsPresets.first(where: { $0.id == id }) else { return }
        defaultChatSettings.modelSelection = preset.modelSelection
        defaultChatSettings.reasoningLevel = preset.reasoningLevel
        generationSettings = PrismGenerationSettings(
            reasoningLevel: generationSettings.reasoningLevel,
            maxResponseTokens: preset.maxResponseTokens,
            maxToolSteps: preset.maxToolSteps
        )
    }

    func deleteSettingsPreset(id: UUID) {
        settingsPresets.removeAll { $0.id == id }
    }

    private func isModelSelectionAvailable(_ selection: PrismModelSelection) -> Bool {
        availableModelProviders.contains {
            $0.id == selection.providerID && $0.models.contains(selection.modelID)
        }
    }

    /// True only when the current catalog is authoritative for this provider and
    /// does not offer the model.
    ///
    /// A catalog for another provider (an early answer while the saved
    /// provider's list is still loading) is *not* authoritative: absence there
    /// says nothing about the saved model. Treating it as a removal reset the
    /// choice to the first catalog entry and made the next request fail with
    /// HTTP 400.
    private func catalogRejects(_ selection: PrismModelSelection) -> Bool {
        if let provider = modelCatalog.providers.first(where: { $0.id == selection.providerID }) {
            return !provider.models.contains(selection.modelID)
        }
        return modelCatalog.currentProvider == selection.providerID
    }

    /// Store the model on the open chat; the persisted value only seeds the next new chat.
    private func persistModelSelection(_ selection: PrismModelSelection?) {
        persistModelSelection(selection, for: selectedSessionID)
    }

    private func persistModelSelection(_ selection: PrismModelSelection?, for sessionID: UUID) {
        if let index = sessions.firstIndex(where: { $0.id == sessionID }) {
            sessions[index].modelSelection = selection
            // The learned reasoning ceiling belongs to the previous model.
            sessions[index].reasoningCeiling = nil
            sessions[index].appliedReasoningLevel = nil
            sessions[index].reasoningDowngraded = false
        }
        defaultModelSelection = selection
        guard let selection,
              let data = try? JSONEncoder().encode(selection) else {
            preferences.removeObject(forKey: Self.modelSelectionPreferenceKey)
            return
        }
        preferences.set(data, forKey: Self.modelSelectionPreferenceKey)
    }

    var selectedSession: Session? { sessions.first { $0.id == selectedSessionID } }
    var showsChatTabsBar: Bool { openChatTabIDs.count > 1 }
    var streamingAnswer: String {
        get { streamingAnswers[selectedSessionID] ?? "" }
        set { streamingAnswers[selectedSessionID] = newValue }
    }
    var streamingReasoning: String {
        get { streamingReasonings[selectedSessionID] ?? "" }
        set {
            let previous = streamingReasonings[selectedSessionID] ?? ""
            streamingReasonings[selectedSessionID] = newValue
            // Keep the chronological log in step when a caller writes the
            // whole buffer (tests do this to simulate a token stream). The
            // production path appends through `appendStreamingReasoning`.
            var log = streamingProcessEventLogs[selectedSessionID] ?? PrismProcessEventLog()
            if newValue.isEmpty {
                log = PrismProcessEventLog()
            } else if newValue.hasPrefix(previous) {
                log.appendReasoning(String(newValue.dropFirst(previous.count)))
            } else {
                log = PrismProcessEventLog()
                log.appendReasoning(newValue)
            }
            streamingProcessEventLogs[selectedSessionID] = log
        }
    }
    var streamingActivities: [PrismToolActivity] {
        get { streamingToolActivities[selectedSessionID] ?? [] }
        set { streamingToolActivities[selectedSessionID] = newValue }
    }
    var visibleStreamingReasoning: String { showLiveResponse ? streamingReasoning : "" }
    var visibleStreamingToolActivities: [PrismToolActivity] {
        showLiveResponse ? streamingActivities : []
    }
    var streamingProcess: PrismAnswerProcess? {
        guard showLiveResponse else { return nil }
        if let log = streamingProcessEventLogs[selectedSessionID], !log.isEmpty {
            return PrismAnswerProcess(events: log.events)
        }
        return PrismAnswerProcessBuilder.make(
            reasoning: visibleStreamingReasoning,
            activities: visibleStreamingToolActivities
        )
    }
    var isSendingForSelectedSession: Bool {
        if sendingChatIDs.contains(selectedSessionID) { return true }
        guard compatibilityIsSending else { return false }
        return compatibilitySendingSessionID.map { $0 == selectedSessionID } ?? true
    }
    var isLoadingSession: Bool {
        get { compatibilityIsLoadingSession || loadingChatIDs.contains(selectedSessionID) }
        set { compatibilityIsLoadingSession = newValue }
    }
    var isSending: Bool {
        get { compatibilityIsSending || !sendingChatIDs.isEmpty }
        set { compatibilityIsSending = newValue }
    }
    var sendingSessionID: UUID? {
        if sendingChatIDs.contains(selectedSessionID) { return selectedSessionID }
        return sendingChatIDs.sorted { $0.uuidString < $1.uuidString }.first ?? compatibilitySendingSessionID
    }
    var isCancelling: Bool {
        get { compatibilityIsCancelling || cancellingChatIDs.contains(selectedSessionID) }
        set { compatibilityIsCancelling = newValue }
    }
    var cancellationAcknowledged: Bool {
        get { compatibilityCancellationAcknowledged || cancellationAcknowledgedChatIDs.contains(selectedSessionID) }
        set { compatibilityCancellationAcknowledged = newValue }
    }
    var isCreatingSession: Bool {
        get { compatibilityIsCreatingSession || !creatingChatIDs.isEmpty }
        set { compatibilityIsCreatingSession = newValue }
    }
    var visibleStreamingAnswer: String { showLiveResponse ? streamingAnswer : "" }
    var showsThinkingIndicator: Bool {
        isSendingForSelectedSession
            && visibleStreamingAnswer.isEmpty
            && visibleStreamingReasoning.isEmpty
            && visibleStreamingToolActivities.isEmpty
            && !isCancelling
            && !cancellationAcknowledged
            && !showApproval
            && pendingApprovals.isEmpty
            && resultStatus == nil
            && errorText == nil
    }
    var theme: ThemeTokens { ThemeTokens.custom(hex: customAccentHex) ?? .forPreset(accent) }
    /// A draft with neither messages nor a typed character. A turn that is
    /// still in flight also counts as content: the local transcript only gets
    /// the user message back from Core history after the answer completes.
    var isSelectedChatEmpty: Bool {
        let hasInFlightTurn = isSendingForSelectedSession
            || !(streamingAnswers[selectedSessionID] ?? "").isEmpty
            || !(streamingReasonings[selectedSessionID] ?? "").isEmpty
            || !(streamingToolActivities[selectedSessionID] ?? []).isEmpty
        let hasSubmittedTurn = retryableSubmissions[selectedSessionID] != nil
            || failedSubmissionChatIDs.contains(selectedSessionID)
        return PrismNewChatPolicy.isEmpty(
            messages: selectedSession?.messages ?? [],
            draft: sendText,
            hasActivity: hasInFlightTurn || hasSubmittedTurn
        )
    }
    var canCreateNewChat: Bool {
        !isLoadingSession && PrismNewChatPolicy.canCreate(
            isEmpty: isSelectedChatEmpty,
            lastCreation: lastNewChatCreation,
            now: newChatClock(),
            repeatInterval: newChatRepeatInterval
        )
    }
    var canStartNewSession: Bool {
        !isLoadingSession
            && !isSendingForSelectedSession
            && !creatingChatIDs.contains(selectedSessionID)
            && !compatibilityIsCreatingSession
    }
    var canSubmit: Bool {
        canStartNewSession && !sendText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
    var canRetry: Bool {
        guard let request = retryableSubmissions[selectedSessionID],
              request.sessionID == selectedSessionID,
              request.mode == selectedMode,
              failedSubmissionChatIDs.contains(selectedSessionID) else { return false }
        // A transport failure puts the message back into the composer. Retry stays
        // available while the draft is untouched and disappears once it is edited.
        let draft = sendText.trimmingCharacters(in: .whitespacesAndNewlines)
        let draftMatchesStoredMessage = draft.isEmpty
            || draft == request.text.trimmingCharacters(in: .whitespacesAndNewlines)
        return draftMatchesStoredMessage && canStartNewSession
    }
    var canCancelExecution: Bool {
        activeExecutionsByChat[selectedSessionID] != nil
            && !isCancelling
            && !cancellationAcknowledged
    }

    // MARK: - Mode actions and reasoning depth (chat-scoped)

    /// Actions Core returned for the open mode. This is a cache of the last `prism.actions.catalog`
    /// answer, never a built-in list.
    var currentModeActions: [PrismModeAction] {
        modeActionsByMode[selectedMode] ?? []
    }

    var modeActionsFailure: PrismActionCatalogFailure? {
        modeActionFailuresByMode[selectedMode]
    }

    var isLoadingModeActions: Bool {
        loadingModeActionModes.contains(selectedMode)
    }

    /// The one action picked for the open chat, and only while it still belongs to the open mode.
    var selectedAction: PrismModeAction? {
        guard let action = selectedActionsByChat[selectedSessionID] else { return nil }
        return currentModeActions.first(where: { $0.id == action.id })
    }

    func loadModeActions(for mode: CoreModeID? = nil, force: Bool = false) async {
        let target = mode ?? selectedMode
        if !force {
            // A successful answer is reused. A refusal from an older Core is not retried
            // automatically, but a timeout/unavailable answer is: the guard never turns
            // into a permanent block, and the explicit retry button always forces.
            if modeActionsByMode[target] != nil && modeActionFailuresByMode[target] == nil { return }
            if modeActionFailuresByMode[target] == .unsupported { return }
        }
        guard !loadingModeActionModes.contains(target) else { return }
        loadingModeActionModes.insert(target)
        defer { loadingModeActionModes.remove(target) }
        do {
            let actions = try await service.modeActions(mode: target)
            modeActionFailuresByMode.removeValue(forKey: target)
            modeActionsByMode[target] = actions
        } catch is PrismActionCatalogUnsupported {
            // Keep the last successful list: a Core that changed its mind must not
            // erase the only actions the user can still pick from.
            modeActionFailuresByMode[target] = .unsupported
        } catch let error where PrismActionCatalogSupport.isTimeout(error) {
            modeActionFailuresByMode[target] = .timedOut
        } catch {
            modeActionFailuresByMode[target] = .unavailable
        }
    }

    /// Explicit retry after a timeout or a transport failure.
    func retryModeActions(for mode: CoreModeID? = nil) async {
        await loadModeActions(for: mode, force: true)
    }

    /// A new Core process may know `prism.actions.catalog` even when the previous
    /// one answered `unsupported`. Both the refusal and the cached list are dropped
    /// on every (re)connect so the menu reflects the Core that is running now.
    func invalidateModeActionCache() {
        modeActionFailuresByMode.removeAll()
        modeActionsByMode.removeAll()
        loadingModeActionModes.removeAll()
    }

    func select(action: PrismModeAction) {
        guard currentModeActions.contains(where: { $0.id == action.id }) else { return }
        selectedActionsByChat[selectedSessionID] = action
    }

    func clearSelectedAction() {
        selectedActionsByChat.removeValue(forKey: selectedSessionID)
    }

    /// Reasoning settings for the model that will run the next request in the open chat.
    var reasoningState: PrismReasoningState {
        reasoningState(for: currentReasoningModelKey)
    }

    /// Reasoning settings for one model of the open chat.
    /// The model ceiling is only known for the model that already answered here.
    func reasoningState(for model: PrismModelKey?) -> PrismReasoningState {
        PrismReasoningState(
            level: reasoningLevel(for: model),
            ceiling: model == currentReasoningModelKey ? selectedSession?.reasoningCeiling : nil
        )
    }

    /// The model the next request will use. Before the first explicit choice this is
    /// the Core route reported by the catalog, so the chat still has one clear answer.
    var currentReasoningModelKey: PrismModelKey? {
        guard let session = selectedSession else { return fallbackReasoningModelKey }
        return reasoningModelKey(for: session)
    }

    private var fallbackReasoningModelKey: PrismModelKey? {
        guard !modelCatalog.currentModel.isEmpty else { return nil }
        return PrismModelKey(providerID: modelCatalog.currentProvider, modelID: modelCatalog.currentModel)
    }

    private func reasoningModelKey(for session: Session) -> PrismModelKey? {
        if let selection = session.modelSelection {
            return PrismModelKey(selection)
        }
        return fallbackReasoningModelKey
    }

    /// Level for one model: its entry in this chat, otherwise the level from Settings.
    /// A chat-level choice made inside the chat (when no model was known) still wins.
    func reasoningLevel(for model: PrismModelKey?) -> PrismReasoningLevel {
        guard let session = selectedSession else { return generationSettings.reasoningLevel }
        if let model, let level = session.reasoningLevelsByModel[model] {
            return level
        }
        if session.hasCustomReasoningLevel {
            return session.reasoningLevel
        }
        return generationSettings.reasoningLevel
    }

    /// The Settings level is the default for every chat that has not stored its own.
    /// Changing it updates the open chats immediately; a level picked in a chat,
    /// for a model or for the chat itself, is never overwritten.
    private func applyDefaultReasoningLevelIfNeeded(previousLevel: PrismReasoningLevel) {
        let level = generationSettings.reasoningLevel
        guard previousLevel != level else { return }
        for index in sessions.indices where !sessions[index].hasCustomReasoningLevel {
            guard sessions[index].reasoningLevel != level else { continue }
            sessions[index].reasoningLevel = level
            sessions[index].appliedReasoningLevel = nil
            sessions[index].reasoningDowngraded = false
        }
    }

    /// True when the open chat stores a level for this model instead of using the chat default.
    func hasReasoningOverride(for model: PrismModelKey?) -> Bool {
        selectedSession?.hasReasoningOverride(for: model) ?? false
    }

    var reasoningLevel: PrismReasoningLevel {
        get { reasoningLevel(for: currentReasoningModelKey) }
        set { setReasoningLevel(newValue, forModel: currentReasoningModelKey) }
    }

    /// Level Core reported for the latest turn, if any.
    var appliedReasoningLevel: PrismReasoningLevel? {
        selectedSession?.appliedReasoningLevel
    }

    var reasoningDowngraded: Bool {
        selectedSession?.reasoningDowngraded ?? false
    }

    /// Mirrors the "Размышление" switch: off stores `.off`, on starts from `.medium`.
    var isReasoningEnabled: Bool { reasoningLevel.isReasoning }

    func setReasoningEnabled(_ enabled: Bool) {
        setReasoningEnabled(enabled, forModel: currentReasoningModelKey)
    }

    func setReasoningEnabled(_ enabled: Bool, forModel model: PrismModelKey?) {
        let current = reasoningLevel(for: model)
        guard enabled != current.isReasoning else { return }
        setReasoningLevel(enabled ? .medium : .off, forModel: model)
    }

    /// Store a level for one model in a chat. Passing `nil` writes the chat default,
    /// which every model without its own entry keeps using.
    func setReasoningLevel(
        _ level: PrismReasoningLevel,
        forModel model: PrismModelKey?,
        in sessionID: UUID? = nil
    ) {
        let target = sessionID ?? selectedSessionID
        guard let index = sessions.firstIndex(where: { $0.id == target }) else { return }
        if let model {
            sessions[index].reasoningLevelsByModel[model] = level
        } else {
            sessions[index].reasoningLevel = level
            sessions[index].hasCustomReasoningLevel = true
        }
        sessions[index].appliedReasoningLevel = nil
        sessions[index].reasoningDowngraded = false
    }

    /// Chat-wide default level; models with their own stored level keep it.
    func setReasoningLevel(_ level: PrismReasoningLevel, for sessionID: UUID? = nil) {
        setReasoningLevel(level, forModel: nil, in: sessionID)
    }

    /// Remember the level Core actually ran with. A downgrade teaches the chat
    /// the model's ceiling, so the next `ultra` choice shows `max` right away.
    private func recordAppliedReasoningLevel(
        _ result: PrismCoreResult,
        requested: PrismReasoningLevel,
        model: PrismModelKey?,
        for sessionID: UUID
    ) {
        guard let index = sessions.firstIndex(where: { $0.id == sessionID }),
              reasoningModelKey(for: sessions[index]) == model,
              sessions[index].reasoningLevel(for: model) == requested,
              let applied = result.appliedReasoningLevel else { return }
        sessions[index].appliedReasoningLevel = applied
        let downgraded = applied.rank < requested.rank || (result.reasoningDowngraded ?? false)
        sessions[index].reasoningDowngraded = downgraded
        if downgraded {
            sessions[index].reasoningCeiling = applied
        } else if let ceiling = sessions[index].reasoningCeiling, applied.rank > ceiling.rank {
            // Core accepted a level above the remembered ceiling: the ceiling was stale.
            sessions[index].reasoningCeiling = applied
        }
    }

    func openSettings() {
        activeOverlay = activeOverlay == .settings ? nil : .settings
    }

    func openCommandCenter() {
        activeOverlay = activeOverlay == .commandCenter ? nil : .commandCenter
    }

    func closeOverlay() {
        activeOverlay = nil
#if PRISM_PRIVATE_BETA
        // A key saved in Settings must drop the chat banner without a relaunch.
        providerSetup.refreshStoredKeys()
#endif
    }

    // MARK: - Per-chat mode persistence

    /// Stored chats keep their mode across launches. Drafts are not restored, so only
    /// a saved chat needs an entry.
    private var persistedChatModes: [String: String] {
        preferences.dictionary(forKey: Self.chatModesPreferenceKey) as? [String: String] ?? [:]
    }

    func persistedMode(forStoredID storedID: String) -> CoreModeID? {
        guard let raw = persistedChatModes[storedID] else { return nil }
        return CoreModeID(rawValue: raw)
    }

    private func persistChatMode(_ mode: CoreModeID, for session: Session) {
        guard let storedID = session.storedID, !storedID.isEmpty else { return }
        var modes = persistedChatModes
        guard modes[storedID] != mode.rawValue else { return }
        modes[storedID] = mode.rawValue
        preferences.set(modes, forKey: Self.chatModesPreferenceKey)
    }

    private func removePersistedChatMode(forStoredID storedID: String?) {
        guard let storedID, !storedID.isEmpty else { return }
        var modes = persistedChatModes
        guard modes.removeValue(forKey: storedID) != nil else { return }
        preferences.set(modes, forKey: Self.chatModesPreferenceKey)
    }

    func select(mode: CoreModeID) {
        if selectedMode != mode {
            // Mode actions belong to a single mode, so a mode switch clears the attached action.
            selectedActionsByChat.removeValue(forKey: selectedSessionID)
        }
        selectedMode = mode
        if let index = sessions.firstIndex(where: { $0.id == selectedSessionID }) {
            sessions[index].mode = mode
            persistChatMode(mode, for: sessions[index])
        }
    }

    /// A new chat starts at the level from the global default chat settings (or
    /// the generation settings when it is unset), uses the global default model
    /// first, then the model configured for its mode, and falls back to the last
    /// choice when neither is set.
    private func makeSession(title: String, mode: CoreModeID) -> Session {
        // A level configured in Settings belongs to this chat: without the flag the
        // chat silently falls back to the *generation* level, which is exactly how a
        // chosen default kept showing the old "high" in 0.1.9.1.
        let chatLevel = defaultChatSettings.reasoningLevel
        return Session(
            title: title,
            mode: mode,
            reasoningLevel: chatLevel ?? generationSettings.reasoningLevel,
            hasCustomReasoningLevel: chatLevel != nil,
            modelSelection: defaultChatSettings.modelSelection
                ?? modeDefaultModels.selection(for: mode)
                ?? defaultModelSelection
        )
    }

    /// Creates the draft that replaces the current tab (`opensNewTab == false`)
    /// or opens beside it. Both entry points obey the same rules: the current
    /// chat must have content, and a second command within 0.3 s is ignored.
    @discardableResult
    private func createNewChat(opensNewTab: Bool) -> Session? {
        guard canCreateNewChat else { return nil }
        let session = makeSession(
            title: PrismNewChatTitle.title(for: language),
            mode: defaultMode
        )
        sessions.insert(session, at: 0)
        lastNewChatCreation = newChatClock()
        if opensNewTab {
            openChatTabIDs.append(session.id)
        } else if let index = openChatTabIDs.firstIndex(of: selectedSessionID) {
            openChatTabIDs[index] = session.id
        } else {
            openChatTabIDs.append(session.id)
        }
        activateDraftSession(session)
        // A new chat exists to be typed into. The sidebar's search field is the
        // first text field AppKit finds after the chat list is rebuilt, so
        // without this request the next keystrokes land in search.
        PrismComposerFocusCenter.shared.requestComposerFocus(reason: .newChat)
        return session
    }

    func addSession() {
        _ = createNewChat(opensNewTab: true)
    }

    func newChatInCurrentTab() {
        _ = createNewChat(opensNewTab: false)
    }

    func newChatInNewTab() {
        _ = createNewChat(opensNewTab: true)
    }

    func selectChatTab(number: Int) {
        guard number > 0, number <= openChatTabIDs.count else { return }
        selectSession(id: openChatTabIDs[number - 1])
    }

    func closeChatTab(_ id: UUID) {
        guard openChatTabIDs.count > 1,
              let index = openChatTabIDs.firstIndex(of: id) else { return }
        openChatTabIDs.remove(at: index)
        if selectedSessionID == id {
            let replacementIndex = min(index, openChatTabIDs.count - 1)
            selectSession(id: openChatTabIDs[replacementIndex])
        }
    }

    func openSessionInNewTab(id: UUID) {
        guard sessions.contains(where: { $0.id == id }) else { return }
        if !openChatTabIDs.contains(id) {
            openChatTabIDs.append(id)
        }
        selectSession(id: id)
    }

    func renameSession(id: UUID, title: String) async throws {
        let normalizedTitle = title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalizedTitle.isEmpty,
              let index = sessions.firstIndex(where: { $0.id == id }) else {
            throw PrismCoreServiceError.invalidResponse("a chat and non-empty title are required")
        }
        let current = sessions[index]
        if current.runtimeID == nil && current.storedID == nil {
            sessions[index].title = normalizedTitle
            sessionStateError = nil
            return
        }
        let savedTitle = try await service.renameSession(
            runtimeID: current.runtimeID,
            storedID: current.storedID,
            title: normalizedTitle
        )
        guard let updatedIndex = sessions.firstIndex(where: { $0.id == id }) else {
            throw PrismCoreServiceError.invalidResponse("chat disappeared while its title was being saved")
        }
        sessions[updatedIndex].title = savedTitle
        sessionStateError = nil
    }

    func deleteSession(id: UUID) async throws {
        guard canStartNewSession,
              !sendingChatIDs.contains(id),
              let session = sessions.first(where: { $0.id == id }) else {
            throw PrismCoreServiceError.invalidResponse("the chat cannot be deleted right now")
        }
        if let runtimeID = session.runtimeID {
            try await service.closeSession(runtimeID: runtimeID)
        }
        if let storedID = session.storedID {
            try await service.deleteSession(storedID: storedID)
            let remainingSessions = try await service.listSessions(limit: 500)
            guard !remainingSessions.contains(where: { $0.storedID == storedID }) else {
                throw PrismCoreServiceError.invalidResponse("deleted chat still appears in the saved session list")
            }
            transcriptAttachmentStore.removeSession(storedSessionID: storedID)
        }

        let wasSelected = selectedSessionID == id
        let formerTabIndex = openChatTabIDs.firstIndex(of: id) ?? 0
        await executionCoordinator.forget(chatID: id.uuidString)
        retryableSubmissions.removeValue(forKey: id)
        failedSubmissionChatIDs.remove(id)
        executionRevisionsByChat.removeValue(forKey: id)
        removePersistedChatMode(forStoredID: session.storedID)
        cancellingChatIDs.remove(id)
        cancellationAcknowledgedChatIDs.remove(id)
        sessions.removeAll { $0.id == id }
        sendTextsByChat.removeValue(forKey: id)
        streamingAnswers.removeValue(forKey: id)
        streamingReasonings.removeValue(forKey: id)
        streamingToolActivities.removeValue(forKey: id)
        streamingProcessEventLogs.removeValue(forKey: id)
        chatPresentations.removeValue(forKey: id)
        failClosedApprovals(forLocalSessionIDs: [id])
        if wasSelected {
            pendingApprovals = []
            showApproval = false
        }
        cancellationStatesByChat.removeValue(forKey: id)
        openChatTabIDs.removeAll { $0 == id }
        if selectedSessionID == id { sessionStateError = nil }
        if wasSelected {
            if openChatTabIDs.isEmpty {
                let replacement = makeSession(
                    title: PrismNewChatTitle.title(for: language),
                    mode: defaultMode
                )
                sessions.insert(replacement, at: 0)
                openChatTabIDs = [replacement.id]
                activateDraftSession(replacement)
            } else {
                selectSession(id: openChatTabIDs[min(formerTabIndex, openChatTabIDs.count - 1)])
            }
        }
    }

    func executionBookkeepingSnapshot(forChatID id: UUID) async -> ExecutionBookkeepingSnapshot {
        ExecutionBookkeepingSnapshot(
            hasRetryableSubmission: retryableSubmissions[id] != nil,
            hasExecutionRevision: executionRevisionsByChat[id] != nil,
            coordinatorState: await executionCoordinator.state(for: id.uuidString)
        )
    }

    func zoomIn() {
        interfaceScale = PrismInterfaceScale.normalized(interfaceScale + PrismInterfaceScale.step)
    }

    func zoomOut() {
        interfaceScale = PrismInterfaceScale.normalized(interfaceScale - PrismInterfaceScale.step)
    }

    private func activateDraftSession(_ session: Session) {
        storeVisiblePresentation()
        selectedSessionID = session.id
        selectedMode = session.mode
        destination = .workspace
        approvalPreviewRequest = nil
        updateApprovalVisibility()
        setPresentation(ChatPresentationState(), for: session.id)
        streamingAnswers[session.id] = ""
        streamingReasonings[session.id] = ""
        streamingToolActivities[session.id] = []
        streamingProcessEventLogs[session.id] = PrismProcessEventLog()
        usageSnapshot = .unavailable
        usageError = nil
        isRefreshingUsage = false
        usageCostSummary = .zero
        usageCostWarning = nil
    }

    func refreshSessionsOnLaunchOnce() async {
        guard !didAttemptLaunchSessionRefresh else { return }
        didAttemptLaunchSessionRefresh = true
        await refreshSessions()
        await loadModelCatalogAtStartup()
        await refreshStartupStatus()
    }

    /// Launch-time readiness summary. Reads the Keychain and the already-loaded
    /// catalog only; `verifyKey` additionally asks Core to validate the key.
    ///
    /// `loadCatalogIfEmpty` keeps the nested call from `refreshModelCatalog`
    /// from re-entering the load loop.
#if PRISM_PRIVATE_BETA
    func refreshStartupStatus(verifyKey: Bool = false, loadCatalogIfEmpty: Bool = true) async {
        guard !isCheckingStartupStatus else { return }
        isCheckingStartupStatus = true
        defer { isCheckingStartupStatus = false }

        let providerID = preferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey)
        let providerName = providerID.flatMap { id in
            distribution.visiblePrivateBetaProviderCards.first(where: { $0.id == id })?.title
        }
        var hasKey = false
        var check: PrismProviderCheck?
        if let providerID {
            if let settings = privateBetaProviderSettings {
                hasKey = settings.hasSavedAPIKey(providerID: providerID)
            } else if let stored = try? providerCredentialStore.loadAPIKey(for: providerID) {
                hasKey = !stored.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            }
            if verifyKey, hasKey, let key = try? providerCredentialStore.loadAPIKey(for: providerID) {
                check = try? await service.checkProviderKey(providerID: providerID, apiKey: key)
            }
        }
        // Availability of models is part of the launch answer. A provider that is
        // configured but has no catalog is exactly the restart blocker, so the
        // status is only computed after the load loop had its chance.
        if loadCatalogIfEmpty, providerID != nil, !PrismModelCatalogStartupPolicy.isUsable(modelCatalog, providerID: providerID) {
            _ = await ensureModelCatalogLoaded(providerID: providerID, reason: "startup-status")
        }
        startupStatus = PrismStartupStatusEvaluator.evaluate(
            providerID: providerID,
            providerName: providerName,
            hasSavedKey: hasKey,
            check: check,
            catalog: modelCatalog
        )
    }
#else
    func refreshStartupStatus(verifyKey: Bool = false, loadCatalogIfEmpty: Bool = true) async {
        _ = verifyKey
        _ = loadCatalogIfEmpty
        startupStatus = PrismStartupStatusEvaluator.evaluate(
            providerID: nil,
            providerName: nil,
            hasSavedKey: false,
            check: nil,
            catalog: modelCatalog
        )
    }
#endif

    func refreshSessions() async {
        isRefreshingSessions = true
        defer { isRefreshingSessions = false }
        do {
            let remoteSessions = try await service.listSessions(limit: 200)
            let previous = sessions
            let previousSessionIDs = Set(previous.map(\.id))
            let hydrated = remoteSessions.map { remote -> Session in
                if var cached = previous.first(where: { $0.storedID == remote.storedID }) {
                    if !remote.title.isEmpty { cached.title = remote.title }
                    return cached
                }
                // The saved list does not carry a mode; the local preference does.
                // Without it a Coder chat reopened as Universal and offered Universal actions.
                let restoredMode = persistedMode(forStoredID: remote.storedID) ?? .universal
                return Session(title: remote.title.isEmpty ? "Без названия" : remote.title,
                               mode: restoredMode,
                               storedID: remote.storedID,
                               reasoningLevel: generationSettings.reasoningLevel)
            }
            let localDrafts = previous.filter { $0.storedID == nil }
            sessions = localDrafts + hydrated
            let retainedSessionIDs = Set(sessions.map(\.id))
            let removedSessionIDs = previousSessionIDs.subtracting(retainedSessionIDs)
            for sessionID in removedSessionIDs {
                chatPresentations.removeValue(forKey: sessionID)
            }
            failClosedApprovals(forLocalSessionIDs: removedSessionIDs)
            if !sessions.contains(where: { $0.id == selectedSessionID }), let first = sessions.first {
                storeVisiblePresentation()
                selectedSessionID = first.id
                selectedMode = first.mode
                setPresentation(chatPresentations[first.id] ?? ChatPresentationState(), for: first.id)
            }
            if sessions.contains(where: { $0.id == selectedSessionID }) {
                updatePresentation(for: selectedSessionID) { $0.sessionStateError = nil }
            } else {
                pendingApprovals = []
                updateApprovalVisibility()
            }
        } catch {
            sessionStateError = String(describing: error)
        }
    }

    func refreshUsageSnapshot() async {
        await refreshUsageSnapshot(for: selectedSessionID)
    }

    /// Recomputes the token/cost estimate for the open chat from the latest
    /// cumulative snapshot. Safe to call at any time; a hidden chat keeps zero.
    func refreshUsageCost() {
        let selection = selectedSession?.modelSelection
        let modelID = selection?.modelID ?? (modelCatalog.currentModel.isEmpty ? nil : modelCatalog.currentModel)
        let providerID = selection?.providerID ?? (modelCatalog.currentProvider.isEmpty ? nil : modelCatalog.currentProvider)
        usageCostSummary = PrismModelPricingCatalog.summary(
            for: usageSnapshot,
            modelID: modelID,
            providerID: providerID
        )
        refreshUsageCostWarning()
    }

    private func refreshUsageCostWarning() {
        guard usageCostWarningsEnabled else {
            usageCostWarning = nil
            return
        }
        let budget = PrismUsageBudget(limitUSD: usageCostLimitUSD)
        usageCostWarning = budget.warning(for: usageCostSummary, language: language)
    }

    private func refreshUsageSnapshot(for localSessionID: UUID) async {
        guard let session = sessions.first(where: { $0.id == localSessionID }),
              let storedID = session.storedID else {
            if selectedSessionID == localSessionID {
                usageSnapshot = .unavailable
                usageError = nil
                isRefreshingUsage = false
                usageCostSummary = .zero
                usageCostWarning = nil
            }
            return
        }

        await publishUsageState(for: localSessionID)
        guard sessions.contains(where: {
            $0.id == localSessionID && $0.storedID == storedID
        }) else { return }
        if selectedSessionID == localSessionID {
            isRefreshingUsage = true
            usageError = nil
        }

        await usageSessionStore.refresh(chatID: localSessionID.uuidString, historyKey: storedID) { [weak self] in
            guard let self else {
                throw PrismCoreServiceError.transport("Prism app closed during usage refresh")
            }
            return try await self.loadUsageSnapshot(
                for: localSessionID,
                expectedStoredID: storedID
            )
        }
        await publishUsageState(for: localSessionID)
    }

    private func publishUsageState(for localSessionID: UUID) async {
        let state = await usageSessionStore.state(for: localSessionID.uuidString)
        guard selectedSessionID == localSessionID else { return }
        usageSnapshot = state.snapshot ?? .unavailable
        usageError = state.errorMessage
        isRefreshingUsage = state.isLoading
        refreshUsageCost()
    }

    private func loadUsageSnapshot(
        for localSessionID: UUID,
        expectedStoredID: String
    ) async throws -> PrismUsageSnapshot {
        let identifiers = try await gatewaySessionIdentifiers(
            for: localSessionID,
            storedID: expectedStoredID
        )
        return try await service.usageSnapshot(
            storedSessionID: identifiers.storedID,
            runtimeSessionID: identifiers.runtimeID
        )
    }

    private func gatewaySessionIdentifiers(
        for localSessionID: UUID,
        storedID: String
    ) async throws -> SavedSessionIdentifiers {
        guard let session = sessions.first(where: { $0.id == localSessionID }),
              session.storedID == storedID else {
            throw PrismCoreServiceError.invalidResponse("saved chat no longer exists")
        }
        if let runtimeID = session.runtimeID {
            return SavedSessionIdentifiers(storedID: storedID, runtimeID: runtimeID)
        }

        let requestID: UUID
        let resumeTask: Task<SavedSessionIdentifiers, Error>
        if let existing = savedSessionResumeTasksByChat[localSessionID], existing.storedID == storedID {
            requestID = existing.requestID
            resumeTask = existing.task
        } else {
            requestID = UUID()
            let task = Task { @MainActor [weak self] () throws -> SavedSessionIdentifiers in
                guard let self else {
                    throw PrismCoreServiceError.transport("Prism app closed during saved chat resume")
                }
                let resumed = try await self.service.resumeSession(
                    storedID: storedID,
                    onApproval: { [weak self] request in
                        guard let self else { return PrismApprovalDecision(choice: .deny) }
                        return await self.awaitApproval(request, localSessionID: localSessionID)
                    },
                    onApprovalCancelled: { [weak self] serverRequestID, reason in
                        guard let self else { return }
                        await self.cancelApproval(serverRequestID: serverRequestID, reason: reason)
                    }
                )
                guard !resumed.runtimeID.isEmpty,
                      let index = self.sessions.firstIndex(where: { $0.id == localSessionID }),
                      self.sessions[index].storedID == storedID else {
                    throw PrismCoreServiceError.invalidResponse("saved chat could not be resumed")
                }
                self.sessions[index].runtimeID = resumed.runtimeID
                self.sessions[index].storedID = resumed.storedID
                self.persistChatMode(self.sessions[index].mode, for: self.sessions[index])
                return SavedSessionIdentifiers(storedID: resumed.storedID, runtimeID: resumed.runtimeID)
            }
            savedSessionResumeTasksByChat[localSessionID] = SavedSessionResume(
                requestID: requestID,
                storedID: storedID,
                task: task
            )
            resumeTask = task
        }

        do {
            let identifiers = try await resumeTask.value
            if savedSessionResumeTasksByChat[localSessionID]?.requestID == requestID {
                savedSessionResumeTasksByChat.removeValue(forKey: localSessionID)
            }
            return identifiers
        } catch {
            if savedSessionResumeTasksByChat[localSessionID]?.requestID == requestID {
                savedSessionResumeTasksByChat.removeValue(forKey: localSessionID)
            }
            throw error
        }
    }

    func selectSession(id: UUID) {
        guard let session = sessions.first(where: { $0.id == id }) else { return }
        storeVisiblePresentation()
        if !openChatTabIDs.contains(id) {
            if let tabIndex = openChatTabIDs.firstIndex(of: selectedSessionID) {
                openChatTabIDs[tabIndex] = id
            } else {
                openChatTabIDs.append(id)
            }
        }
        selectedSessionID = id
        selectedMode = session.mode
        destination = .workspace
        approvalPreviewRequest = nil
        // A request can arrive while another chat is selected. `showApproval`
        // is app-wide, so selecting the owner chat must re-derive it or the
        // pending card stays hidden until a second approval event fires.
        updateApprovalVisibility()
        setPresentation(chatPresentations[id] ?? ChatPresentationState(), for: id)
        usageSnapshot = .unavailable
        usageError = nil
        isRefreshingUsage = false
        usageCostSummary = .zero
        usageCostWarning = nil

        let shouldLoadHistory = !sendingChatIDs.contains(id)
            && session.messages.isEmpty
            && (session.storedID != nil || session.runtimeID != nil)
        if shouldLoadHistory {
            loadingChatIDs.insert(id)
            Task { @MainActor in
                defer { loadingChatIDs.remove(id) }
                do {
                    guard let currentSession = sessions.first(where: { $0.id == id }) else { return }
                    let runtimeID: String
                    if let existingRuntimeID = currentSession.runtimeID {
                        runtimeID = existingRuntimeID
                    } else if let storedID = currentSession.storedID {
                        runtimeID = try await gatewaySessionIdentifiers(for: id, storedID: storedID).runtimeID
                    } else {
                        return
                    }
                    let history = try await service.sessionHistory(runtimeID: runtimeID)
                    guard let index = sessions.firstIndex(where: { $0.id == id }) else { return }
                    let messagesWithTiming = preservingResponseTiming(in: history, from: sessions[index].messages)
                    sessions[index].messages = persistAndRestoreAttachmentNames(
                        in: messagesWithTiming,
                        storedSessionID: sessions[index].storedID
                    )
                    updatePresentation(for: id) { $0.sessionStateError = nil }
                } catch {
                    updatePresentation(for: id) { presentation in
                        presentation.sessionStateError = String(describing: error)
                        presentation.resultStatus = .error
                        presentation.errorText = presentation.sessionStateError
                    }
                }
            }
        }

        let shouldRefreshUsage = session.storedID != nil
        Task { @MainActor in
            await publishUsageState(for: id)
            guard shouldRefreshUsage else { return }
            await refreshUsageSnapshot(for: id)
        }
    }

    private func ensureGatewaySession(for localID: UUID) async throws -> PrismGatewaySession {
        guard let index = sessions.firstIndex(where: { $0.id == localID }) else {
            throw PrismCoreServiceError.invalidResponse("selected native session no longer exists")
        }
        if let runtimeID = sessions[index].runtimeID, let storedID = sessions[index].storedID {
            return PrismGatewaySession(runtimeID: runtimeID, storedID: storedID)
        }
        let gatewaySession = try await service.createSession(title: sessions[index].title)
        guard let updatedIndex = sessions.firstIndex(where: { $0.id == localID }) else {
            throw PrismCoreServiceError.invalidResponse("native session disappeared while creating Gateway session")
        }
        sessions[updatedIndex].runtimeID = gatewaySession.runtimeID
        sessions[updatedIndex].storedID = gatewaySession.storedID
        persistChatMode(sessions[updatedIndex].mode, for: sessions[updatedIndex])
        return gatewaySession
    }

    func submit() {
        let text = sendText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard canSubmit else { return }
        let action = selectedAction
        let reasoningModelKey = currentReasoningModelKey
        let request = RetryableSubmission(
            text: text,
            mode: selectedMode,
            sessionID: selectedSessionID,
            modelSelection: selectedModelSelection,
            generationSettings: generationSettings,
            attachmentPayloads: ComposerAttachmentExecutionContext.payloads,
            actionID: action?.id,
            reasoningLevel: reasoningLevel(for: reasoningModelKey),
            reasoningModelKey: reasoningModelKey
        )
        retryableSubmissions[selectedSessionID] = request
        failedSubmissionChatIDs.remove(selectedSessionID)
        // The label is one-shot: it goes out with this message and never stays on screen.
        selectedActionsByChat.removeValue(forKey: selectedSessionID)
        executeSubmission(request)
    }

    func retryLastRequest() {
        guard canRetry, let request = retryableSubmissions[selectedSessionID] else { return }
        executeSubmission(request)
    }

    func cancelCurrentExecution() {
        guard canCancelExecution,
              let execution = activeExecutionsByChat[selectedSessionID],
              execution.localSessionID == selectedSessionID,
              activeExecutionsByChat[selectedSessionID]?.executionID == execution.executionID else { return }
        let targetSessionID = selectedSessionID
        cancellationRequestedExecutionIDs.insert(execution.executionID)
        cancellingChatIDs.insert(targetSessionID)
        Task { @MainActor in
            defer {
                if activeExecutionsByChat[targetSessionID]?.executionID == execution.executionID {
                    cancellingChatIDs.remove(targetSessionID)
                }
            }
            do {
                let interrupted = try await service.cancelExecution(
                    runtimeSessionID: execution.runtimeSessionID,
                    executionID: execution.executionID
                )
                guard let active = activeExecutionsByChat[targetSessionID],
                      active.localSessionID == targetSessionID,
                      active.executionID == execution.executionID else { return }
                if interrupted {
                    var cancellation = cancellationStatesByChat[targetSessionID] ?? GenerationCancellationState()
                    cancellation.cancelByUser()
                    cancellationStatesByChat[targetSessionID] = cancellation
                    cancellationAcknowledgedChatIDs.insert(targetSessionID)
                } else if !active.hasBeenSubmittedToCore {
                    cancellationAcknowledgedChatIDs.insert(targetSessionID)
                } else {
                    cancellationRequestedExecutionIDs.remove(execution.executionID)
                    cancellationAcknowledgedChatIDs.remove(targetSessionID)
                    if selectedSessionID != targetSessionID { return }
                    updatePresentation(for: targetSessionID) { presentation in
                        presentation.errorText = language.localized(
                            russian: "Выполнение уже завершилось; запрос остановки не применён.",
                            english: "The execution is no longer active; the stop request did not apply."
                        )
                    }
                }
            } catch {
                guard let active = activeExecutionsByChat[targetSessionID],
                      active.executionID == execution.executionID else {
                    cancellationRequestedExecutionIDs.remove(execution.executionID)
                    return
                }
                guard active.hasBeenSubmittedToCore else {
                    cancellationAcknowledgedChatIDs.insert(targetSessionID)
                    return
                }
                cancellationRequestedExecutionIDs.remove(execution.executionID)
                if selectedSessionID == targetSessionID {
                    updatePresentation(for: targetSessionID) { presentation in
                        presentation.errorText = language.localized(
                            russian: "Не удалось подтвердить остановку: \(error)",
                            english: "Could not confirm stop: \(error)"
                        )
                    }
                }
            }
        }
    }

    private func storeVisiblePresentation() {
        guard sessions.contains(where: { $0.id == selectedSessionID }) else { return }
        chatPresentations[selectedSessionID] = ChatPresentationState(
            answerText: answerText,
            errorText: errorText,
            resultStatus: resultStatus,
            lastCoreResult: lastCoreResult,
            sessionStateError: sessionStateError,
            pendingApprovals: pendingApprovals
        )
    }

    private func setPresentation(_ presentation: ChatPresentationState, for sessionID: UUID) {
        chatPresentations[sessionID] = presentation
        guard selectedSessionID == sessionID else { return }
        answerText = presentation.answerText
        errorText = presentation.errorText
        if let message = presentation.errorText, !message.isEmpty {
            recordDiagnostic(message)
        }
        resultStatus = presentation.resultStatus
        lastCoreResult = presentation.lastCoreResult
        sessionStateError = presentation.sessionStateError
        pendingApprovals = presentation.pendingApprovals
        updateApprovalVisibility()
    }

    private func updatePresentation(
        for sessionID: UUID,
        _ update: (inout ChatPresentationState) -> Void
    ) {
        var presentation = chatPresentations[sessionID] ?? ChatPresentationState()
        update(&presentation)
        setPresentation(presentation, for: sessionID)
    }

    func presentResult(
        _ result: PrismCoreResult,
        userCancelled: Bool,
        for sessionID: UUID
    ) {
        // `workspace_*` is an instruction for a folder prompt, not a provider
        // failure. Root `/` is a valid workspace now, so a legacy Core that
        // still reports it must not leak a raw code into the red transcript.
        let errors = result.workspaceRequired
            ? result.errors.filter { !$0.hasPrefix("workspace_") }
            : result.errors
        var presentation = chatPresentations[sessionID] ?? ChatPresentationState()
        presentation.lastCoreResult = result
        presentation.resultStatus = result.status
        presentation.errorText = nil
        presentation.answerText = ""
        switch result.status {
        case .success:
            if let error = errors.first {
                presentation.resultStatus = .error
                presentation.errorText = error
            } else {
                presentation.answerText = result.answer
            }
        case .partial:
            presentation.answerText = result.answer
            presentation.errorText = errors.first
        case .pendingApproval:
            if result.pendingApprovals.isEmpty {
                presentation.resultStatus = .error
                presentation.errorText = "Core сообщил об ожидании подтверждения без данных запроса."
            } else {
                presentation.pendingApprovals = result.pendingApprovals
            }
        case .notVerified:
            presentation.answerText = result.answer
            presentation.errorText = errors.first ?? "Результат не подтверждён."
        case .cancelled:
            if userCancelled {
                presentation.answerText = result.answer
            } else {
                presentation.errorText = errors.first ?? result.answer
                if presentation.errorText?.isEmpty ?? true {
                    presentation.errorText = result.status.rawValue
                }
            }
        case .failed, .error, .timeout:
            presentation.errorText = errors.first ?? result.answer
            if presentation.errorText?.isEmpty ?? true {
                presentation.errorText = result.status.rawValue
            }
        }
        if let status = presentation.resultStatus,
           [.failed, .error, .timeout].contains(status) {
            failedSubmissionChatIDs.insert(sessionID)
        } else {
            failedSubmissionChatIDs.remove(sessionID)
        }
        setPresentation(presentation, for: sessionID)
    }

    private func appendStreamingDelta(_ text: String, for sessionID: UUID, executionID: String) {
        guard let execution = activeExecutionsByChat[sessionID],
              execution.localSessionID == sessionID,
              execution.executionID == executionID else { return }
        // Answer text only. The guard is deliberate: a caller cannot append a
        // reasoning delta here and silently merge the two channels.
        streamingAnswers[sessionID, default: ""] += text
    }

    private func appendStreamingReasoning(_ text: String, for sessionID: UUID, executionID: String) {
        guard let execution = activeExecutionsByChat[sessionID],
              execution.localSessionID == sessionID,
              execution.executionID == executionID else { return }
        streamingReasonings[sessionID, default: ""] += text
        var log = streamingProcessEventLogs[sessionID] ?? PrismProcessEventLog()
        log.appendReasoning(text)
        streamingProcessEventLogs[sessionID] = log
    }

    private func appendStreamingTool(_ activity: PrismToolActivity, for sessionID: UUID, executionID: String) {
        guard let execution = activeExecutionsByChat[sessionID],
              execution.localSessionID == sessionID,
              execution.executionID == executionID else { return }
        var activities = streamingToolActivities[sessionID] ?? []
        if let index = activities.firstIndex(where: { !$0.id.isEmpty && $0.id == activity.id }) {
            activities[index] = activity
        } else {
            activities.append(activity)
        }
        streamingToolActivities[sessionID] = activities
        var log = streamingProcessEventLogs[sessionID] ?? PrismProcessEventLog()
        log.apply(activity)
        streamingProcessEventLogs[sessionID] = log
    }

    func respondToApproval(serverRequestID: String, choice: PrismApprovalChoice) {
        guard let ownerSessionID = approvalSessionIDs[serverRequestID],
              ownerSessionID == selectedSessionID,
              let ownerSession = sessions.first(where: { $0.id == ownerSessionID }),
              let request = approvalRequests.first(where: { $0.serverRequestID == serverRequestID }),
              ownerSession.runtimeID.map({ $0 == request.sessionID }) ?? true,
              request.choices.contains(choice) else { return }
        allApprovalRequests.removeAll { $0.serverRequestID == serverRequestID }
        approvalSessionIDs.removeValue(forKey: serverRequestID)
        clearApprovalTimeout(for: serverRequestID)
        clearApprovalNotices(for: serverRequestID)
        if approvalPreviewRequest?.serverRequestID == serverRequestID {
            approvalPreviewRequest = nil
        }
        let continuations = approvalContinuations.removeValue(forKey: serverRequestID) ?? []
        let decision = PrismApprovalDecision(choice: choice)
        continuations.forEach { $0.resume(returning: decision) }
        updateApprovalVisibility()
    }

    /// Test seam: exercise the production presentation path without a live Core turn.
    /// Returns only after the request is approved, denied, or expired.
    func presentApprovalForTesting(
        _ request: PrismApprovalRequest,
        localSessionID: UUID
    ) async -> PrismApprovalDecision {
        await awaitApproval(request, localSessionID: localSessionID)
    }

    private func awaitApproval(_ request: PrismApprovalRequest, localSessionID: UUID) async -> PrismApprovalDecision {
        await withCheckedContinuation { continuation in
            if cancelledApprovalRequestIDs.remove(request.serverRequestID) != nil {
                continuation.resume(returning: PrismApprovalDecision(choice: .deny))
                return
            }
            guard let session = sessions.first(where: { $0.id == localSessionID }) else {
                continuation.resume(returning: PrismApprovalDecision(choice: .deny))
                return
            }
            if let existingSessionID = approvalSessionIDs[request.serverRequestID] {
                guard existingSessionID == localSessionID,
                      let existingRequest = allApprovalRequests.first(where: { $0.serverRequestID == request.serverRequestID }),
                      existingRequest.sessionID == request.sessionID,
                      existingRequest.requestID == request.requestID,
                      existingRequest.choices == request.choices else {
                    continuation.resume(returning: PrismApprovalDecision(choice: .deny))
                    return
                }
            } else {
                if let runtimeID = session.runtimeID, runtimeID != request.sessionID {
                    continuation.resume(returning: PrismApprovalDecision(choice: .deny))
                    return
                }
                approvalSessionIDs[request.serverRequestID] = localSessionID
                allApprovalRequests.append(request)
                updateApprovalVisibility()
                // A new request is the moment the user must see the card: put
                // the app in front and remember if that was impossible.
                scheduleApprovalTimeout(for: request)
                presentApproval(request, localSessionID: localSessionID)
            }
            approvalContinuations[request.serverRequestID, default: []].append(continuation)
        }
    }

    // MARK: - Approval lifetime

    /// Starts the three-minute clock for a request that just became visible.
    private func scheduleApprovalTimeout(for request: PrismApprovalRequest) {
        clearApprovalTimeout(for: request.serverRequestID)
        let seconds = max(0, approvalTimeoutSeconds)
        let task = Task { @MainActor [weak self] in
            do {
                try await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
            } catch {
                return
            }
            guard !Task.isCancelled else { return }
            self?.expireApproval(serverRequestID: request.serverRequestID)
        }
        approvalTimeoutTasks[request.serverRequestID] = task
    }

    private func clearApprovalTimeout(for serverRequestID: String) {
        approvalTimeoutTasks.removeValue(forKey: serverRequestID)?.cancel()
    }

    /// The user did not answer in time. Deny to Core and keep a chat notice
    /// with the request so «Показать снова» can reopen it read-only.
    private func expireApproval(serverRequestID: String) {
        guard let localSessionID = approvalSessionIDs[serverRequestID],
              let request = allApprovalRequests.first(where: { $0.serverRequestID == serverRequestID }) else {
            clearApprovalTimeout(for: serverRequestID)
            return
        }
        allApprovalRequests.removeAll { $0.serverRequestID == serverRequestID }
        approvalSessionIDs.removeValue(forKey: serverRequestID)
        clearApprovalTimeout(for: serverRequestID)
        let continuations = approvalContinuations.removeValue(forKey: serverRequestID) ?? []
        continuations.forEach { $0.resume(returning: PrismApprovalDecision(choice: .deny)) }
        addApprovalNotice(PrismApprovalNotice(
            id: "\(serverRequestID)-timeout",
            serverRequestID: serverRequestID,
            localSessionID: localSessionID,
            request: request,
            kind: .timedOut,
            message: PrismApprovalCopy(language: language).timedOut
        ))
        updateApprovalVisibility()
    }

    /// Puts the app window in front. Failure is not fatal for the request: the
    /// card stays available in chat and the notice offers a retry.
    private func presentApproval(_ request: PrismApprovalRequest, localSessionID: UUID) {
        do {
            try approvalWindowActivator.bringPrismWindowForward()
            clearApprovalDeliveryNotice(for: request.serverRequestID)
        } catch {
            let reason = (error as? PrismWindowActivationError)?.reason(in: language)
                ?? error.localizedDescription
            addApprovalNotice(PrismApprovalNotice(
                id: "\(request.serverRequestID)-delivery",
                serverRequestID: request.serverRequestID,
                localSessionID: localSessionID,
                request: request,
                kind: .deliveryFailed(reason),
                message: PrismApprovalCopy(language: language).deliveryFailure(reason: reason)
            ))
        }
    }

    /// «Показать снова»: reopen a timed-out card read-only, or retry showing
    /// a request whose delivery failed while it is still waiting for an answer.
    func showApprovalAgain(noticeID: String) {
        guard let notice = allApprovalNotices.first(where: { $0.id == noticeID }) else { return }
        switch notice.kind {
        case .timedOut:
            approvalPreviewRequest = notice.request
            try? approvalWindowActivator.bringPrismWindowForward()
            showApproval = true
        case .deliveryFailed:
            allApprovalNotices.removeAll { $0.id == noticeID }
            guard approvalSessionIDs[notice.serverRequestID] != nil else {
                updateApprovalVisibility()
                return
            }
            showApproval = true
            presentApproval(notice.request, localSessionID: notice.localSessionID)
        }
    }

    func dismissApprovalPreview() {
        approvalPreviewRequest = nil
        updateApprovalVisibility()
    }

    private func addApprovalNotice(_ notice: PrismApprovalNotice) {
        allApprovalNotices.removeAll { $0.serverRequestID == notice.serverRequestID }
        allApprovalNotices.append(notice)
        if allApprovalNotices.count > 20 {
            allApprovalNotices.removeFirst(allApprovalNotices.count - 20)
        }
    }

    private func clearApprovalDeliveryNotice(for serverRequestID: String) {
        allApprovalNotices.removeAll {
            $0.serverRequestID == serverRequestID && $0.kind.isDeliveryFailure
        }
    }

    private func clearApprovalNotices(for serverRequestID: String) {
        allApprovalNotices.removeAll { $0.serverRequestID == serverRequestID }
    }

    private func cancelApproval(serverRequestID: String, reason: String) {
        _ = reason
        cancelledApprovalRequestIDs.insert(serverRequestID)
        allApprovalRequests.removeAll { $0.serverRequestID == serverRequestID }
        approvalSessionIDs.removeValue(forKey: serverRequestID)
        clearApprovalTimeout(for: serverRequestID)
        clearApprovalNotices(for: serverRequestID)
        let continuations = approvalContinuations.removeValue(forKey: serverRequestID) ?? []
        continuations.forEach { $0.resume(returning: PrismApprovalDecision(choice: .deny)) }
        updateApprovalVisibility()
    }

    private func failClosedApprovals(runtimeSessionID: String) {
        let ids = allApprovalRequests.filter { $0.sessionID == runtimeSessionID }.map(\.serverRequestID)
        for id in ids {
            allApprovalRequests.removeAll { $0.serverRequestID == id }
            approvalSessionIDs.removeValue(forKey: id)
            clearApprovalTimeout(for: id)
            clearApprovalNotices(for: id)
            let continuations = approvalContinuations.removeValue(forKey: id) ?? []
            continuations.forEach { $0.resume(returning: PrismApprovalDecision(choice: .deny)) }
        }
        updateApprovalVisibility()
    }

    private func updateApprovalVisibility() {
        showApproval = !approvalRequests.isEmpty || !pendingApprovals.isEmpty || approvalPreviewRequest != nil
    }

    private func failClosedApprovals(forLocalSessionIDs sessionIDs: Set<UUID>) {
        guard !sessionIDs.isEmpty else { return }
        allApprovalNotices.removeAll { sessionIDs.contains($0.localSessionID) }
        let requestIDs = approvalSessionIDs.compactMap { serverRequestID, ownerSessionID in
            sessionIDs.contains(ownerSessionID) ? serverRequestID : nil
        }
        for serverRequestID in requestIDs {
            cancelledApprovalRequestIDs.insert(serverRequestID)
            allApprovalRequests.removeAll { $0.serverRequestID == serverRequestID }
            approvalSessionIDs.removeValue(forKey: serverRequestID)
            clearApprovalTimeout(for: serverRequestID)
            clearApprovalNotices(for: serverRequestID)
            if approvalPreviewRequest?.serverRequestID == serverRequestID {
                approvalPreviewRequest = nil
            }
            let continuations = approvalContinuations.removeValue(forKey: serverRequestID) ?? []
            continuations.forEach { $0.resume(returning: PrismApprovalDecision(choice: .deny)) }
        }
        updateApprovalVisibility()
    }

    private func persistAndRestoreAttachmentNames(
        in messages: [PrismTranscriptMessage],
        storedSessionID: String?
    ) -> [PrismTranscriptMessage] {
        guard let storedSessionID else { return messages }
        transcriptAttachmentStore.remember(messages, storedSessionID: storedSessionID)
        return transcriptAttachmentStore.restoring(messages, storedSessionID: storedSessionID)
    }

    private func preservingResponseTiming(
        in canonicalMessages: [PrismTranscriptMessage],
        from currentMessages: [PrismTranscriptMessage]
    ) -> [PrismTranscriptMessage] {
        var timedAnswers = currentMessages.filter {
            $0.presentationKind == .assistant
                && ($0.responseDurationSeconds != nil || $0.responseCompletedAt != nil)
        }
        var attachedUserMessages = currentMessages.filter {
            $0.presentationKind == .user && !$0.attachmentNames.isEmpty
        }
        return canonicalMessages.map { canonical in
            if canonical.presentationKind == .user,
               canonical.attachmentNames.isEmpty,
               let matchIndex = attachedUserMessages.firstIndex(where: { candidate in
                   candidate.presentationKind == .user && candidate.text == canonical.text
               }) {
                let attached = attachedUserMessages.remove(at: matchIndex)
                return PrismTranscriptMessage(
                    role: canonical.role,
                    text: canonical.text,
                    name: canonical.name,
                    context: canonical.context,
                    timestamp: canonical.timestamp,
                    rowID: canonical.rowID,
                    terminalCommand: canonical.terminalCommand,
                    attachmentNames: attached.attachmentNames,
                    reasoning: canonical.reasoning,
                    toolArguments: canonical.toolArguments,
                    toolResult: canonical.toolResult,
                    toolActivities: canonical.toolActivities,
                    processEvents: canonical.processEvents
                )
            }
            guard canonical.presentationKind == .assistant,
                  let matchIndex = timedAnswers.firstIndex(where: { candidate in
                      guard candidate.presentationKind == .assistant else { return false }
                      if let canonicalID = canonical.rowID, let candidateID = candidate.rowID {
                          return canonicalID == candidateID
                      }
                      return canonical.text == candidate.text
                  }) else {
                return canonical
            }
            let timed = timedAnswers.remove(at: matchIndex)
            return PrismTranscriptMessage(
                role: canonical.role,
                text: canonical.text,
                name: canonical.name,
                context: canonical.context,
                timestamp: timed.responseCompletedAt ?? canonical.timestamp,
                rowID: canonical.rowID,
                terminalCommand: canonical.terminalCommand,
                responseDurationSeconds: timed.responseDurationSeconds,
                responseCompletedAt: timed.responseCompletedAt,
                reasoning: canonical.reasoning,
                toolArguments: canonical.toolArguments,
                toolResult: canonical.toolResult,
                toolActivities: canonical.toolActivities,
                processEvents: canonical.processEvents
            )
        }
    }

    private func isChatBusy(_ sessionID: UUID) -> Bool {
        sendingChatIDs.contains(sessionID)
            || (compatibilityIsSending
                && (compatibilitySendingSessionID == nil || compatibilitySendingSessionID == sessionID))
    }

    private func canStartExecution(in sessionID: UUID) -> Bool {
        !loadingChatIDs.contains(sessionID)
            && !compatibilityIsLoadingSession
            && !isChatBusy(sessionID)
            && !creatingChatIDs.contains(sessionID)
            && !compatibilityIsCreatingSession
    }

    private func executeSubmission(_ request: RetryableSubmission) {
        let localSessionID = request.sessionID
        guard canStartExecution(in: localSessionID) else { return }
        let executionRevision = (executionRevisionsByChat[localSessionID] ?? 0) &+ 1
        executionRevisionsByChat[localSessionID] = executionRevision
        sendText = ""
        sendingChatIDs.insert(localSessionID)
        if let targetSession = sessions.first(where: { $0.id == localSessionID }),
           targetSession.storedID == nil || targetSession.runtimeID == nil {
            creatingChatIDs.insert(localSessionID)
        }
        cancellationAcknowledgedChatIDs.remove(localSessionID)
        cancellingChatIDs.remove(localSessionID)
        var initialCancellationState = GenerationCancellationState()
        initialCancellationState.beginGeneration()
        cancellationStatesByChat[localSessionID] = initialCancellationState
        streamingAnswers[localSessionID] = ""
        streamingReasonings[localSessionID] = ""
        streamingToolActivities[localSessionID] = []
        streamingProcessEventLogs[localSessionID] = PrismProcessEventLog()
        if selectedSessionID == localSessionID {
            approvalPreviewRequest = nil
            showApproval = !approvalRequests.isEmpty
        }
        setPresentation(ChatPresentationState(), for: localSessionID)

        Task { @MainActor in
            let startResult = await executionCoordinator.start(chatID: localSessionID.uuidString)
            guard case .started(let token) = startResult else {
                sendingChatIDs.remove(localSessionID)
                creatingChatIDs.remove(localSessionID)
                cancellationStatesByChat.removeValue(forKey: localSessionID)
                return
            }
            var currentExecutionID: String?
            defer {
                if let active = activeExecutionsByChat[localSessionID], active.token == token {
                    activeExecutionsByChat.removeValue(forKey: localSessionID)
                }
                if executionRevisionsByChat[localSessionID] == executionRevision {
                    sendingChatIDs.remove(localSessionID)
                    creatingChatIDs.remove(localSessionID)
                    cancellingChatIDs.remove(localSessionID)
                    cancellationAcknowledgedChatIDs.remove(localSessionID)
                }
                if let currentExecutionID {
                    cancellationRequestedExecutionIDs.remove(currentExecutionID)
                }
            }

            do {
                // A chat with no model selected and an empty catalog is what used
                // to reach Core as `provider_error`. Give the catalog one more
                // chance and name a model before the request leaves the app.
                if request.modelSelection == nil,
                   let providerID = catalogStartupProviderID,
                   !PrismModelCatalogStartupPolicy.isUsable(modelCatalog, providerID: providerID) {
                    _ = await ensureModelCatalogLoaded(providerID: providerID, reason: "send")
                }
                if let requestedModel = request.modelSelection {
                    // The catalog may still describe a different provider; wait
                    // for the one this chat uses instead of dropping its model.
                    if !modelCatalog.providers.contains(where: { $0.id == requestedModel.providerID }) {
                        _ = await ensureModelCatalogLoaded(
                            providerID: requestedModel.providerID,
                            reason: "send"
                        )
                    }
                    let catalogRefreshed = await refreshModelCatalog(refresh: true)
                    guard catalogRefreshed,
                          modelSelection(for: localSessionID) == requestedModel,
                          isModelSelectionAvailable(requestedModel) else {
                        if modelSelection(for: localSessionID) == requestedModel,
                           catalogRejects(requestedModel) {
                            // Only a catalog that names this provider proves the
                            // choice is gone. A catalog for another provider is
                            // still loading, not a reason to erase the setting.
                            persistModelSelection(nil, for: localSessionID)
                        }
                        let message = modelCatalogError ?? language.localized(
                            russian: "Выбранная модель или провайдер больше недоступны. Запрос не отправлен.",
                            english: "The selected model or provider is no longer available. The request was not sent."
                        )
                        if selectedSessionID == localSessionID { sendText = request.text }
                        updatePresentation(for: localSessionID) { presentation in
                            presentation.resultStatus = .failed
                            presentation.errorText = message
                        }
                        var cancellation = cancellationStatesByChat[localSessionID] ?? GenerationCancellationState()
                        cancellation.finishWithProviderError(message)
                        cancellation.returnToReady()
                        cancellationStatesByChat[localSessionID] = cancellation
                        _ = await executionCoordinator.fail(token, message: message)
                        return
                    }
                }

                let gatewaySession = try await ensureGatewaySession(for: localSessionID)
                creatingChatIDs.remove(localSessionID)
                guard let sessionIndex = sessions.firstIndex(where: { $0.id == localSessionID }) else {
                    throw PrismCoreServiceError.invalidResponse("native session disappeared before execution")
                }
                sessions[sessionIndex].messages.append(PrismTranscriptAttachmentPresentation.userMessage(
                    text: request.text,
                    attachmentPayloads: request.attachmentPayloads
                ))

                let executionID = UUID().uuidString
                currentExecutionID = executionID
                activeExecutionsByChat[localSessionID] = ActiveExecution(
                    localSessionID: localSessionID,
                    runtimeSessionID: gatewaySession.runtimeID,
                    executionID: executionID,
                    token: token
                )
                let serverCapabilities = try await service.availableCapabilities(for: request.mode)
                let enabledCapabilities = filteredToolCapabilities(serverCapabilities, for: request.mode)
                // The execution layer owns the sub-agent indicator: while this
                // turn runs, its roster is polled and every appeared/disappeared
                // child becomes a start/finish event for the header.
                let subagentMonitor = PrismSubagentActivityMonitor(loader: { [service] runtimeID in
                    try await service.subagentRoster(runtimeSessionID: runtimeID)
                })
                if PrismDelegationPolicy.allowsDelegation(mode: request.mode),
                   enabledCapabilities.contains("delegate") {
                    subagentMonitor.start(runtimeSessionID: gatewaySession.runtimeID)
                }
                defer { subagentMonitor.stop() }
                if cancellationRequestedExecutionIDs.contains(executionID) {
                    var cancellation = cancellationStatesByChat[localSessionID] ?? GenerationCancellationState()
                    cancellation.cancelByUser()
                    let message = cancellation.resultMessage ?? "Пользователя остановил генерацию ответа"
                    cancellation.returnToReady()
                    cancellationStatesByChat[localSessionID] = cancellation
                    cancellationRequestedExecutionIDs.remove(executionID)
                    presentResult(
                        PrismCoreResult(answer: message, status: .cancelled),
                        userCancelled: true,
                        for: localSessionID
                    )
                    _ = await executionCoordinator.cancel(token)
                    return
                }
                if var activeExecution = activeExecutionsByChat[localSessionID], activeExecution.token == token {
                    activeExecution.hasBeenSubmittedToCore = true
                    activeExecutionsByChat[localSessionID] = activeExecution
                }
                let responseStartedAt = ProcessInfo.processInfo.systemUptime
                longTaskNotifications.start(
                    id: localSessionID,
                    label: sessions.first(where: { $0.id == localSessionID })?.title ?? ""
                )
                let serviceResult = try await ComposerAttachmentExecutionContext.$payloads.withValue(request.attachmentPayloads) {
                    try await service.executeWithProcess(
                        request.text,
                        mode: request.mode,
                        storedSessionID: gatewaySession.storedID,
                        runtimeSessionID: gatewaySession.runtimeID,
                        executionID: executionID,
                        capabilities: enabledCapabilities,
                        workspaceRoot: selectedWorkspaceURL?.path
                            ?? PrismWorkspaceFolderPolicy.defaultWorkspaceURL.path,
                        modelSelection: request.modelSelection ?? modelSelection(for: localSessionID) ?? catalogDefaultSelection,
                        generationSettings: request.generationSettings,
                        actionID: request.actionID,
                        reasoningLevel: request.reasoningLevel,
                        onDelta: { [self] text in
                            await appendStreamingDelta(text, for: localSessionID, executionID: executionID)
                        },
                        onApproval: { [self] approval in
                            await awaitApproval(approval, localSessionID: localSessionID)
                        },
                        onApprovalCancelled: { [self] serverRequestID, reason in
                            await cancelApproval(serverRequestID: serverRequestID, reason: reason)
                        },
                        onReasoning: { [self] text in
                            await appendStreamingReasoning(text, for: localSessionID, executionID: executionID)
                        },
                        onTool: { [self] activity in
                            await appendStreamingTool(activity, for: localSessionID, executionID: executionID)
                        }
                    )
                }
                let responseDurationSeconds = max(0, ProcessInfo.processInfo.systemUptime - responseStartedAt)
                let responseCompletedAt = Date().timeIntervalSince1970
                if activeExecutionsByChat[localSessionID]?.token == token,
                   activeExecutionsByChat[localSessionID]?.executionID == executionID {
                    activeExecutionsByChat.removeValue(forKey: localSessionID)
                }
                let cancellationWasRequested = cancellationRequestedExecutionIDs.remove(executionID) != nil
                let cancellationWasUserInitiated = serviceResult.status == .cancelled
                    && (cancellationWasRequested
                        || cancellationStatesByChat[localSessionID]?.outcome == .userCancelled)

                let displayedResult: PrismCoreResult
                if cancellationWasUserInitiated {
                    var cancellation = cancellationStatesByChat[localSessionID] ?? GenerationCancellationState()
                    cancellation.cancelByUser()
                    let neutralMessage = cancellation.resultMessage ?? "Пользователя остановил генерацию ответа"
                    cancellation.returnToReady()
                    cancellationStatesByChat[localSessionID] = cancellation
                    displayedResult = PrismCoreResult(
                        answer: neutralMessage,
                        status: .cancelled,
                        errors: [],
                        toolCalls: serviceResult.toolCalls,
                        sideEffects: serviceResult.sideEffects,
                        toolCallsReported: serviceResult.toolCallsReported,
                        sideEffectsReported: serviceResult.sideEffectsReported
                    )
                    if let updatedIndex = sessions.firstIndex(where: { $0.id == localSessionID }) {
                        sessions[updatedIndex].messages.append(PrismTranscriptMessage(
                            role: "assistant",
                            text: neutralMessage,
                            timestamp: responseCompletedAt,
                            responseDurationSeconds: responseDurationSeconds,
                            responseCompletedAt: responseCompletedAt
                        ))
                    }
                    _ = await executionCoordinator.cancel(token)
                } else {
                    displayedResult = serviceResult
                    let failureMessage = serviceResult.errors.first ?? serviceResult.answer
                    if [.failed, .error, .timeout, .cancelled].contains(serviceResult.status)
                        || !serviceResult.errors.isEmpty {
                        var cancellation = cancellationStatesByChat[localSessionID] ?? GenerationCancellationState()
                        cancellation.finishWithProviderError(failureMessage.isEmpty ? serviceResult.status.rawValue : failureMessage)
                        cancellation.returnToReady()
                        cancellationStatesByChat[localSessionID] = cancellation
                        _ = await executionCoordinator.fail(
                            token,
                            message: failureMessage.isEmpty ? serviceResult.status.rawValue : failureMessage
                        )
                    } else {
                        cancellationStatesByChat.removeValue(forKey: localSessionID)
                        _ = await executionCoordinator.succeed(token)
                    }

                    // Capture both channels before the live buffers are cleared;
                    // the saved message keeps the same chronological process
                    // section until the chat is reloaded from history.
                    let finalReasoning = streamingReasonings[localSessionID] ?? ""
                    let finalActivities = streamingToolActivities[localSessionID] ?? []
                    let finalEvents = streamingProcessEventLogs[localSessionID]?.events ?? []
                    if ![.failed, .error, .timeout, .cancelled].contains(serviceResult.status) {
                        streamingAnswers[localSessionID] = ""
                        streamingReasonings[localSessionID] = ""
                        streamingToolActivities[localSessionID] = []
                        streamingProcessEventLogs[localSessionID] = PrismProcessEventLog()
                    }
                    if let updatedIndex = sessions.firstIndex(where: { $0.id == localSessionID }),
                       !serviceResult.answer.isEmpty,
                       serviceResult.status == .success || serviceResult.status == .partial
                            || serviceResult.status == .notVerified || serviceResult.status == .pendingApproval {
                        let savedReasoning = finalReasoning.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                            ? (serviceResult.reasoning ?? "")
                            : finalReasoning
                        sessions[updatedIndex].messages.append(PrismTranscriptMessage(
                            role: "assistant",
                            text: serviceResult.answer,
                            timestamp: responseCompletedAt,
                            responseDurationSeconds: responseDurationSeconds,
                            responseCompletedAt: responseCompletedAt,
                            reasoning: savedReasoning.isEmpty ? nil : savedReasoning,
                            toolActivities: finalActivities,
                            processEvents: finalEvents
                        ))
                    }
                }

                if !cancellationWasUserInitiated {
                    recordAppliedReasoningLevel(
                        serviceResult,
                        requested: request.reasoningLevel,
                        model: request.reasoningModelKey,
                        for: localSessionID
                    )
                }
                presentResult(displayedResult, userCancelled: cancellationWasUserInitiated, for: localSessionID)
                sendingChatIDs.remove(localSessionID)
                creatingChatIDs.remove(localSessionID)
                cancellingChatIDs.remove(localSessionID)
                cancellationAcknowledgedChatIDs.remove(localSessionID)

                do {
                    let history = try await service.sessionHistory(runtimeID: gatewaySession.runtimeID)
                    if executionRevisionsByChat[localSessionID] == executionRevision,
                       !history.isEmpty,
                       let updatedIndex = sessions.firstIndex(where: { $0.id == localSessionID }) {
                        sessions[updatedIndex].messages = persistAndRestoreAttachmentNames(
                            in: preservingResponseTiming(in: history, from: sessions[updatedIndex].messages),
                            storedSessionID: sessions[updatedIndex].storedID
                        )
                    }
                    if executionRevisionsByChat[localSessionID] == executionRevision {
                        updatePresentation(for: localSessionID) { $0.sessionStateError = nil }
                    }
                } catch {
                    if executionRevisionsByChat[localSessionID] == executionRevision {
                        updatePresentation(for: localSessionID) { $0.sessionStateError = String(describing: error) }
                    }
                }
                await longTaskNotifications.finish(id: localSessionID, language: language)
                await refreshUsageSnapshot(for: localSessionID)
            } catch {
                if let active = activeExecutionsByChat[localSessionID], active.token == token {
                    failClosedApprovals(runtimeSessionID: active.runtimeSessionID)
                }
                let cancellationWasAcknowledged = cancellationAcknowledgedChatIDs.contains(localSessionID)
                    || cancellationStatesByChat[localSessionID]?.outcome == .userCancelled
                if cancellationWasAcknowledged {
                    var cancellation = cancellationStatesByChat[localSessionID] ?? GenerationCancellationState()
                    cancellation.cancelByUser()
                    let neutralMessage = cancellation.resultMessage ?? "Пользователя остановил генерацию ответа"
                    cancellation.returnToReady()
                    cancellationStatesByChat[localSessionID] = cancellation
                    _ = await executionCoordinator.cancel(token)
                    if let index = sessions.firstIndex(where: { $0.id == localSessionID }) {
                        sessions[index].messages.append(PrismTranscriptMessage(role: "assistant", text: neutralMessage))
                    }
                    presentResult(
                        PrismCoreResult(answer: neutralMessage, status: .cancelled, errors: []),
                        userCancelled: true,
                        for: localSessionID
                    )
                } else {
                    if PrismExecutionErrorPresentation.isActionRefusal(error) {
                        // Core rejected the stale action id. It must not travel with the
                        // next attempt; the user picks a fresh one from the new catalog.
                        retryableSubmissions[localSessionID]?.actionID = nil
                        selectedActionsByChat.removeValue(forKey: localSessionID)
                        Task { await loadModeActions(for: request.mode, force: true) }
                    }
                    let message = PrismExecutionErrorPresentation.message(for: error, language: language)
                    if !request.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                       (sendTextsByChat[localSessionID] ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                        // A lost connection must not swallow the message the user wrote,
                        // even when another chat is on screen right now.
                        sendTextsByChat[localSessionID] = request.text
                    }
                    var cancellation = cancellationStatesByChat[localSessionID] ?? GenerationCancellationState()
                    cancellation.finishWithProviderError(message)
                    cancellation.returnToReady()
                    cancellationStatesByChat[localSessionID] = cancellation
                    _ = await executionCoordinator.fail(token, message: message)
                    failedSubmissionChatIDs.insert(localSessionID)
                    updatePresentation(for: localSessionID) { presentation in
                        presentation.resultStatus = .error
                        presentation.errorText = message
                    }
                }
                await longTaskNotifications.finish(id: localSessionID, language: language)
                await refreshUsageSnapshot(for: localSessionID)
            }
        }
    }
}
