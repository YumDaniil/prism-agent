#if PRISM_PRIVATE_BETA
import SwiftUI

// MARK: - Providers

/// One provider offered by the mandatory first-run key step.
///
/// The list is a projection of the provider cards the distribution already shows
/// in Settings, so the setup step never keeps a provider list of its own.
struct PrismProviderSetupProvider: Identifiable, Equatable, Sendable {
    let id: String
    let title: String
}

// MARK: - Check state

/// Why the last key check failed; the raw value is never user-visible.
enum PrismProviderKeyCheckFailure: String, Equatable, Sendable {
    case missingKey
    case rejected
    case unreachable
    case storage
}

/// State machine of the "check key" action.
enum PrismProviderKeyCheckState: Equatable, Sendable {
    case idle
    case checking
    case success(models: Int)
    case failure(PrismProviderKeyCheckFailure)

    var isChecking: Bool {
        if case .checking = self { return true }
        return false
    }

    var isSuccess: Bool {
        if case .success = self { return true }
        return false
    }

    /// Number of models the provider reported, available only after a success.
    var models: Int? {
        if case .success(let models) = self { return models }
        return nil
    }
}

// MARK: - Controller

/// Drives the mandatory provider step that follows the welcome tour.
///
/// The step is a gate, not a hint: "Continue" stays disabled until a live key
/// check returned `ok` and the key was written to the existing Keychain store.
/// The completion flag lives in `UserDefaults` (`prism.providerSetup.completed`),
/// so a launch without a stored key shows the screen again.
@MainActor
final class PrismProviderSetupController: ObservableObject {
    /// Preference key holding the "provider step completed" flag.
    static let completedPreferenceKey = "prism.providerSetup.completed"
    /// Preference key holding the "set up later" mark; it keeps the chat banner visible.
    static let deferredPreferenceKey = "prism.providerSetup.deferred"
    /// Preference key remembering the provider picked in the step.
    static let providerPreferenceKey = "prism.providerSetup.provider"

    @Published private(set) var isPresented: Bool
    @Published private(set) var selectedProviderID: String?
    @Published private(set) var apiKeyDraft: String
    @Published private(set) var checkState: PrismProviderKeyCheckState
    @Published private(set) var hasCompleted: Bool
    @Published private(set) var isDeferred: Bool
    /// Providers whose key is present in the Keychain. Cached so rendering the
    /// banner never queries the Keychain on every layout pass.
    @Published private(set) var savedKeyProviderIDs: Set<String>

    let providers: [PrismProviderSetupProvider]

    private let preferences: UserDefaults
    private let credentialStore: any PrismProviderCredentialStore
    private var checkProvider: @MainActor (String, String) async -> PrismProviderCheck?

    init(
        distribution: PrismDistributionConfiguration,
        preferences: UserDefaults = .standard,
        credentialStore: any PrismProviderCredentialStore = KeychainPrismProviderCredentialStore(),
        checkProvider: @escaping @MainActor (String, String) async -> PrismProviderCheck? = { _, _ in nil }
    ) {
        self.providers = distribution.visiblePrivateBetaProviderCards.map {
            PrismProviderSetupProvider(id: $0.id, title: $0.title)
        }
        self.preferences = preferences
        self.credentialStore = credentialStore
        self.checkProvider = checkProvider
        self.hasCompleted = preferences.bool(forKey: Self.completedPreferenceKey)
        self.isDeferred = preferences.bool(forKey: Self.deferredPreferenceKey)
        self.isPresented = false
        self.apiKeyDraft = ""
        self.checkState = .idle
        self.savedKeyProviderIDs = []

        let storedProviderID = preferences.string(forKey: Self.providerPreferenceKey)
        let initialProviderID = providers.first(where: { $0.id == storedProviderID })?.id
            ?? providers.first?.id
        self.selectedProviderID = initialProviderID
        self.savedKeyProviderIDs = Self.storedKeyProviderIDs(
            providers: providers,
            credentialStore: credentialStore
        )
    }

    // MARK: Derived state

    var hasAnyStoredKey: Bool { !savedKeyProviderIDs.isEmpty }

    var selectedProvider: PrismProviderSetupProvider? {
        providers.first(where: { $0.id == selectedProviderID })
    }

    func hasStoredKey(for providerID: String?) -> Bool {
        guard let providerID else { return false }
        return savedKeyProviderIDs.contains(providerID)
    }

    /// Continue is a gate: a failed or missing check keeps it disabled.
    var canContinue: Bool {
        checkState.isSuccess && hasStoredKey(for: selectedProviderID)
    }

    /// The chat banner stays until a key exists; it appears after "Set up later"
    /// and also when a completed setup lost its key.
    var showsMissingKeyBanner: Bool {
        !providers.isEmpty && !hasAnyStoredKey && (isDeferred || hasCompleted)
    }

    // MARK: Presentation

    /// Shows the step when it has not been completed and no key is stored yet.
    /// Safe to call on every launch and after the welcome tour closes.
    func startIfNeeded() {
        refreshStoredKeys()
        guard !providers.isEmpty, !hasCompleted, !isPresented, !hasAnyStoredKey else { return }
        prepareForPresentation()
    }

    /// Reopens the step from the chat banner.
    func presentSetup() {
        guard !providers.isEmpty else { return }
        refreshStoredKeys()
        prepareForPresentation()
    }

    /// Hides the step without completing it; used when the tour restarts.
    func dismiss() {
        isPresented = false
    }

    private func prepareForPresentation() {
        checkState = .idle
        apiKeyDraft = ""
        if selectedProviderID == nil {
            selectedProviderID = providers.first?.id
        }
        isPresented = true
    }

    // MARK: Editing

    func selectProvider(_ providerID: String) {
        guard providers.contains(where: { $0.id == providerID }) else { return }
        guard selectedProviderID != providerID else { return }
        selectedProviderID = providerID
        preferences.set(providerID, forKey: Self.providerPreferenceKey)
        // A key belongs to one provider; a checked state must not leak across providers.
        apiKeyDraft = ""
        checkState = .idle
    }

    /// Stores the draft without ever passing it to a logger or a diagnostic record.
    func updateAPIKeyDraft(_ value: String) {
        apiKeyDraft = value
        if !checkState.isChecking, checkState != .idle {
            checkState = .idle
        }
    }

    // MARK: Key check

    /// Checks the draft key and, on success, writes it to the Keychain.
    ///
    /// The draft wins; when the field is empty the already saved key is checked
    /// again. The draft is cleared once saved, so the secret never stays in memory
    /// longer than the check itself.
    func checkKey() async {
        guard let providerID = selectedProviderID, !checkState.isChecking else { return }
        let draft = apiKeyDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        let saved = ((try? credentialStore.loadAPIKey(for: providerID)) ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let key = draft.isEmpty ? saved : draft
        guard !key.isEmpty else {
            checkState = .failure(.missingKey)
            return
        }

        checkState = .checking
        guard let result = await checkProvider(providerID, key) else {
            checkState = .failure(.unreachable)
            return
        }
        guard result.status == "ok" else {
            checkState = .failure(result.status == "unreachable" ? .unreachable : .rejected)
            return
        }
        do {
            try credentialStore.saveAPIKey(key, for: providerID)
        } catch {
            checkState = .failure(.storage)
            return
        }
        savedKeyProviderIDs.insert(providerID)
        apiKeyDraft = ""
        checkState = .success(models: result.models)
    }

    // MARK: Navigation

    /// Closes the step as completed. Only reachable after a successful check.
    func continueToApp() {
        guard canContinue else { return }
        isPresented = false
        isDeferred = false
        hasCompleted = true
        preferences.set(false, forKey: Self.deferredPreferenceKey)
        preferences.set(true, forKey: Self.completedPreferenceKey)
    }

    /// Closes the step without a key: the app opens, the chat banner stays, and
    /// the next launch shows the step again.
    func deferForNow() {
        isPresented = false
        apiKeyDraft = ""
        checkState = .idle
        isDeferred = true
        preferences.set(true, forKey: Self.deferredPreferenceKey)
    }

    // MARK: Keychain

    /// Re-reads the Keychain so a key added in Settings is not missed.
    func refreshStoredKeys() {
        savedKeyProviderIDs = Self.storedKeyProviderIDs(
            providers: providers,
            credentialStore: credentialStore
        )
    }

    private static func storedKeyProviderIDs(
        providers: [PrismProviderSetupProvider],
        credentialStore: any PrismProviderCredentialStore
    ) -> Set<String> {
        var ids = Set<String>()
        for provider in providers {
            if let key = try? credentialStore.loadAPIKey(for: provider.id),
               !key.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                ids.insert(provider.id)
            }
        }
        return ids
    }

    /// Wires the live Core check after the model finished its own initialization.
    func setCheckProvider(_ check: @escaping @MainActor (String, String) async -> PrismProviderCheck?) {
        checkProvider = check
    }
}

// MARK: - Copy

/// Three-language copy for the provider step.
struct PrismProviderSetupCopy: Equatable {
    let eyebrow: String
    let title: String
    let message: String
    let providerSection: String
    let keySection: String
    let keyPlaceholder: String
    let check: String
    let proceed: String
    let later: String
    let savedNote: String
    let statusIdle: String
    let statusChecking: String
    let statusRejected: String
    let statusUnreachable: String
    let statusMissingKey: String
    let statusStorage: String
    let statusSuccessFormat: String
    let bannerTitle: String
    let bannerMessage: String
    let bannerAction: String

    init(language: AppLanguage) {
        self.eyebrow = language.localized(
            russian: "PRISM · ПОДКЛЮЧЕНИЕ",
            english: "PRISM · PROVIDER SETUP"
        )
        self.title = language.localized(
            russian: "Подключите провайдера",
            english: "Connect a provider"
        )
        self.message = language.localized(
            russian: "Prism отправляет запросы через провайдера моделей. Выберите провайдера, вставьте API-ключ и проверьте его. Ключ сохранится в Связке ключей, без проверки продолжить нельзя.",
            english: "Prism reaches models through a provider. Choose a provider, paste the API key, and check it. The key is stored in the macOS Keychain, and you cannot continue before the check passes."
        )
        self.providerSection = language.localized(russian: "Провайдер", english: "Provider")
        self.keySection = language.localized(russian: "API-ключ", english: "API key")
        self.keyPlaceholder = language.localized(
            russian: "Вставьте API-ключ",
            english: "Paste the API key"
        )
        self.check = language.localized(russian: "Проверить ключ", english: "Check key")
        self.proceed = language.localized(russian: "Продолжить", english: "Continue")
        self.later = language.localized(russian: "Настрою позже", english: "Set up later")
        self.savedNote = language.localized(
            russian: "Ключ этого провайдера уже сохранён.",
            english: "A key for this provider is already saved."
        )
        self.statusIdle = language.localized(
            russian: "Введите ключ и запустите проверку.",
            english: "Enter a key and run the check."
        )
        self.statusChecking = language.localized(
            russian: "Проверяю ключ и связь с сервером…",
            english: "Checking the key and the provider endpoint…"
        )
        self.statusRejected = language.localized(
            russian: "Провайдер отклонил ключ.",
            english: "The provider rejected the key."
        )
        self.statusUnreachable = language.localized(
            russian: "Провайдер не ответил. Проверьте подключение и повторите.",
            english: "No response from the provider. Check the connection and try again."
        )
        self.statusMissingKey = language.localized(
            russian: "Сначала введите API-ключ.",
            english: "Enter an API key first."
        )
        self.statusStorage = language.localized(
            russian: "Не удалось сохранить ключ в Связке ключей.",
            english: "The key could not be saved to Keychain."
        )
        self.bannerTitle = language.localized(
            russian: "Нужен ключ провайдера",
            english: "Provider key required"
        )
        self.bannerMessage = language.localized(
            russian: "Чаты не отправят запрос, пока ключ провайдера не добавлен.",
            english: "Chats cannot send a request until a provider key is added."
        )
        self.bannerAction = language.localized(russian: "Добавить ключ", english: "Add key")
        self.statusSuccessFormat = language.localized(
            russian: "Ключ принят. Доступно моделей: %d.",
            english: "Key accepted. Models available: %d."
        )
    }

    /// "Key accepted. Models available: 42."
    func statusSuccess(models: Int) -> String {
        String(format: statusSuccessFormat, models)
    }
}

// MARK: - View

/// Card content of the provider step, in the same visual language as the tour:
/// dark surface, one accent, compact controls, short fade and slide animations.
struct PrismProviderSetupView: View {
    @ObservedObject var controller: PrismProviderSetupController
    let language: AppLanguage
    var accent: Color = PrismDefaultAccent.color

    private var copy: PrismProviderSetupCopy { PrismProviderSetupCopy(language: language) }

    private let providerColumns = [
        GridItem(.flexible(), spacing: 8),
        GridItem(.flexible(), spacing: 8)
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Text(copy.title)
                .font(.system(size: 18, weight: .semibold))
                .foregroundStyle(PrismProviderSetupPalette.text)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 12)
            Text(copy.message)
                .font(.system(size: 12))
                .foregroundStyle(PrismProviderSetupPalette.muted)
                .lineSpacing(3)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 7)

            providerSection
                .padding(.top, 14)
            keySection
                .padding(.top, 12)
            statusLine
                .padding(.top, 10)
            actions
                .padding(.top, 16)
        }
        .padding(22)
        .frame(width: PrismProviderSetupMetrics.cardWidth, alignment: .leading)
        .background(PrismProviderSetupPalette.surface)
        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 14, style: .continuous)
                .stroke(PrismProviderSetupPalette.line, lineWidth: 1)
        )
        .shadow(color: PrismProviderSetupPalette.shadow, radius: 28, y: 14)
        .animation(.easeOut(duration: 0.2), value: controller.checkState)
        .animation(.easeOut(duration: 0.18), value: controller.selectedProviderID)
        .accessibilityIdentifier("prism.providerSetup.card")
    }

    // MARK: Sections

    private var header: some View {
        HStack(spacing: 8) {
            Circle()
                .fill(accent)
                .frame(width: 6, height: 6)
            Text(copy.eyebrow)
                .font(.system(size: 9, weight: .bold))
                .tracking(1.3)
                .foregroundStyle(PrismProviderSetupPalette.muted)
            Spacer(minLength: 0)
            Image(systemName: "key")
                .font(.system(size: 9, weight: .semibold))
                .foregroundStyle(PrismProviderSetupPalette.dim)
        }
    }

    private var providerSection: some View {
        VStack(alignment: .leading, spacing: 7) {
            Text(copy.providerSection)
                .font(.system(size: 9, weight: .semibold))
                .tracking(0.6)
                .foregroundStyle(PrismProviderSetupPalette.dim)

            ScrollView(.vertical, showsIndicators: false) {
                LazyVGrid(columns: providerColumns, alignment: .leading, spacing: 8) {
                    ForEach(controller.providers) { provider in
                        providerChip(provider)
                    }
                }
                .padding(.vertical, 1)
            }
            .frame(maxHeight: PrismProviderSetupMetrics.providerListHeight)
        }
    }

    private func providerChip(_ provider: PrismProviderSetupProvider) -> some View {
        let selected = controller.selectedProviderID == provider.id
        return Button {
            controller.selectProvider(provider.id)
        } label: {
            Text(provider.title)
                .font(.system(size: 11, weight: selected ? .semibold : .regular))
                .foregroundStyle(selected ? accent : PrismProviderSetupPalette.muted)
                .lineLimit(1)
                .truncationMode(.tail)
                .frame(maxWidth: .infinity)
                .frame(height: 30)
                .padding(.horizontal, 6)
                .background(
                    selected ? accent.opacity(0.12) : PrismProviderSetupPalette.surfaceRaised,
                    in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 7, style: .continuous)
                        .stroke(
                            selected ? accent.opacity(0.8) : PrismProviderSetupPalette.line,
                            lineWidth: 1
                        )
                )
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(selected ? .isSelected : [])
        .accessibilityIdentifier("prism.providerSetup.provider.\(provider.id)")
    }

    private var keySection: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 6) {
                Text(copy.keySection)
                    .font(.system(size: 9, weight: .semibold))
                    .tracking(0.6)
                    .foregroundStyle(PrismProviderSetupPalette.dim)
                if controller.hasStoredKey(for: controller.selectedProviderID) {
                    Text(copy.savedNote)
                        .font(.system(size: 9))
                        .foregroundStyle(PrismProviderSetupPalette.dim)
                        .lineLimit(1)
                }
                Spacer(minLength: 0)
            }

            HStack(spacing: 8) {
                SecureField(copy.keyPlaceholder, text: Binding(
                    get: { controller.apiKeyDraft },
                    set: { controller.updateAPIKeyDraft($0) }
                ))
                .textFieldStyle(.plain)
                .font(.system(size: 11, design: .monospaced))
                .foregroundStyle(PrismProviderSetupPalette.text)
                .privacySensitive()
                .padding(.horizontal, 9)
                .frame(height: 30)
                .background(
                    PrismProviderSetupPalette.surfaceRaised,
                    in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 7, style: .continuous)
                        .stroke(PrismProviderSetupPalette.line, lineWidth: 1)
                )
                .accessibilityIdentifier("prism.providerSetup.key")

                Button {
                    Task { await controller.checkKey() }
                } label: {
                    HStack(spacing: 6) {
                        if controller.checkState.isChecking {
                            ProgressView().controlSize(.mini)
                        }
                        Text(copy.check)
                            .font(.system(size: 11, weight: .medium))
                    }
                    .foregroundStyle(PrismProviderSetupPalette.text)
                    .frame(minWidth: 96)
                    .frame(height: 30)
                    .padding(.horizontal, 8)
                    .background(
                        PrismProviderSetupPalette.surfaceRaised,
                        in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 7, style: .continuous)
                            .stroke(PrismProviderSetupPalette.line, lineWidth: 1)
                    )
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .disabled(controller.checkState.isChecking || controller.selectedProviderID == nil)
                .accessibilityIdentifier("prism.providerSetup.check")
            }
        }
    }

    private var statusLine: some View {
        HStack(spacing: 6) {
            if controller.checkState.isChecking {
                ProgressView().controlSize(.mini)
            } else {
                Circle()
                    .fill(statusColor)
                    .frame(width: 5, height: 5)
            }
            Text(statusText)
                .font(.system(size: 10))
                .foregroundStyle(statusColor)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityIdentifier("prism.providerSetup.status")
            Spacer(minLength: 0)
        }
        .frame(minHeight: 14, alignment: .leading)
    }

    private var actions: some View {
        HStack(spacing: 8) {
            Button(action: controller.deferForNow) {
                Text(copy.later)
                    .font(.system(size: 11))
                    .foregroundStyle(PrismProviderSetupPalette.dim)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("prism.providerSetup.later")

            Spacer(minLength: 0)

            Button(action: controller.continueToApp) {
                Text(copy.proceed)
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(
                        controller.canContinue
                            ? PrismProviderSetupPalette.onAccent
                            : PrismProviderSetupPalette.dim
                    )
                    .frame(minWidth: 96)
                    .frame(height: 30)
                    .background(
                        controller.canContinue
                            ? accent
                            : PrismProviderSetupPalette.surfaceRaised.opacity(0.6),
                        in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                    )
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .disabled(!controller.canContinue)
            .accessibilityIdentifier("prism.providerSetup.continue")
        }
    }

    // MARK: Status

    private var statusText: String {
        switch controller.checkState {
        case .idle:
            return copy.statusIdle
        case .checking:
            return copy.statusChecking
        case .success(let models):
            return copy.statusSuccess(models: models)
        case .failure(.missingKey):
            return copy.statusMissingKey
        case .failure(.rejected):
            return copy.statusRejected
        case .failure(.unreachable):
            return copy.statusUnreachable
        case .failure(.storage):
            return copy.statusStorage
        }
    }

    private var statusColor: Color {
        switch controller.checkState {
        case .idle:
            return PrismProviderSetupPalette.dim
        case .checking:
            return PrismProviderSetupPalette.muted
        case .success:
            return PrismProviderSetupPalette.success
        case .failure:
            return PrismProviderSetupPalette.danger
        }
    }
}

// MARK: - Overlay

/// Full-window dim plus the centered provider card.
///
/// The step is mandatory: a click on the dim does not dismiss it, and Escape is
/// the same decision as "Set up later" (the chat banner appears instead).
struct PrismProviderSetupOverlay: View {
    @ObservedObject var controller: PrismProviderSetupController
    @Binding var language: AppLanguage
    var accent: Color = PrismDefaultAccent.color

    var body: some View {
        GeometryReader { proxy in
            ZStack(alignment: .topLeading) {
                Color.black
                    .opacity(controller.isPresented ? 0.62 : 0)
                    .frame(width: proxy.size.width, height: proxy.size.height)
                    .contentShape(Rectangle())
                    .onTapGesture {}

                if controller.isPresented {
                    PrismProviderSetupView(
                        controller: controller,
                        language: language,
                        accent: accent
                    )
                    .position(x: proxy.size.width / 2, y: proxy.size.height / 2)
                    .transition(.opacity.combined(with: .offset(y: 14)))
                    .zIndex(2)
                }
            }
            .frame(width: proxy.size.width, height: proxy.size.height)
            .animation(.easeOut(duration: 0.25), value: controller.isPresented)
        }
        .allowsHitTesting(controller.isPresented)
        .onExitCommand {
            guard controller.isPresented else { return }
            controller.deferForNow()
        }
        .accessibilityIdentifier("prism.providerSetup.overlay")
    }
}

// MARK: - Chat banner

/// Observes the controller so the banner appears and disappears with the
/// deferred/completed state without re-rendering the whole workspace.
struct PrismProviderKeyBannerHost: View {
    @ObservedObject var controller: PrismProviderSetupController
    let language: AppLanguage
    var accent: Color = PrismDefaultAccent.color
    var isEnabled: Bool = true
    let onAddKey: () -> Void

    var body: some View {
        if isEnabled, controller.showsMissingKeyBanner {
            PrismProviderKeyBanner(language: language, accent: accent, onAddKey: onAddKey)
                .padding(.horizontal, 30)
                .padding(.bottom, 10)
                .transition(.opacity.combined(with: .offset(y: 6)))
                .animation(.easeOut(duration: 0.2), value: controller.showsMissingKeyBanner)
        }
    }
}

/// Persistent chat strip shown after "Set up later" until a provider key exists.
struct PrismProviderKeyBanner: View {
    let language: AppLanguage
    var accent: Color = PrismDefaultAccent.color
    let onAddKey: () -> Void

    private var copy: PrismProviderSetupCopy { PrismProviderSetupCopy(language: language) }

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: "key.slash")
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(accent)

            VStack(alignment: .leading, spacing: 2) {
                Text(copy.bannerTitle)
                    .font(.system(size: 10.5, weight: .semibold))
                    .foregroundStyle(PrismProviderSetupPalette.text)
                Text(copy.bannerMessage)
                    .font(.system(size: 9.5))
                    .foregroundStyle(PrismProviderSetupPalette.muted)
                    .lineLimit(2)
                    .fixedSize(horizontal: false, vertical: true)
            }

            Spacer(minLength: 8)

            Button(action: onAddKey) {
                Text(copy.bannerAction)
                    .font(.system(size: 10, weight: .semibold))
                    .foregroundStyle(PrismProviderSetupPalette.onAccent)
                    .padding(.horizontal, 12)
                    .frame(height: 26)
                    .background(accent, in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("prism.providerSetup.banner.action")
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .background(
            PrismProviderSetupPalette.surfaceRaised,
            in: RoundedRectangle(cornerRadius: 8, style: .continuous)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .stroke(PrismProviderSetupPalette.line, lineWidth: 1)
        )
        .transition(.opacity.combined(with: .offset(y: 6)))
        .animation(.easeOut(duration: 0.2), value: language)
        .accessibilityIdentifier("prism.providerSetup.banner")
    }
}

// MARK: - Private support

private enum PrismProviderSetupMetrics {
    static let cardWidth: CGFloat = 400
    static let providerListHeight: CGFloat = 124
}

private enum PrismProviderSetupPalette {
    // Same source as the rest of the app, so the setup card follows the
    // light/dark choice instead of pinning a dark card on a light window.
    static let text = PrismThemePalette.color(PrismThemePalette.text)
    static let muted = PrismThemePalette.color(PrismThemePalette.muted)
    static let dim = PrismThemePalette.color(PrismThemePalette.dim)
    static let surface = PrismThemePalette.color(PrismThemePalette.surface)
    static let surfaceRaised = PrismThemePalette.color(PrismThemePalette.surfaceRaised)
    static let line = PrismThemePalette.color(PrismThemePalette.line)
    static let onAccent = PrismThemePalette.color(PrismThemePalette.onAccent)
    static let shadow = PrismThemePalette.color(PrismThemePalette.overlayShadow)
    static let success = PrismThemePalette.color(PrismThemePalette.success)
    static let danger = PrismThemePalette.color(PrismThemePalette.danger)
}
#endif
