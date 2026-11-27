import AppKit
import Foundation

/// Release information the app shows in the "update available" banner.
///
/// The model only has to call `PrismUpdateCenter.shared.present(...)` when its
/// release feed answers; the banner, the dismissal state and the download action
/// all live in the UI layer.
struct PrismUpdateNotice: Identifiable, Equatable, Sendable {
    let version: String
    let build: String?
    let notes: String?
    let downloadURL: URL?
    let publishedAt: Date?

    init(
        version: String,
        build: String? = nil,
        notes: String? = nil,
        downloadURL: URL? = nil,
        publishedAt: Date? = nil
    ) {
        self.version = version
        self.build = build
        self.notes = notes
        self.downloadURL = downloadURL
        self.publishedAt = publishedAt
    }

    var id: String { "\(version)+\(build ?? "")" }

    var displayVersion: String {
        guard let build, !build.isEmpty else { return version }
        return "\(version) (\(build))"
    }
}

/// Holds the notice that is currently on screen.
///
/// "Позже" hides one specific version, and that choice is persisted, so a banner
/// the user postponed does not come back on every launch; a newer version shows
/// again.
@MainActor
final class PrismUpdateCenter: ObservableObject {
    static let shared = PrismUpdateCenter()
    static let dismissedKey = "prism.updates.dismissed"
    static let maximumDismissedCount = 20

    @Published private(set) var notice: PrismUpdateNotice?
    @Published private(set) var dismissedIDs: [String]

    private let defaults: UserDefaults
    /// Seam for tests: opening a real browser from a test would be a side effect.
    private let openURL: @MainActor (URL) -> Bool

    init(
        defaults: UserDefaults = .standard,
        openURL: @escaping @MainActor (URL) -> Bool = { NSWorkspace.shared.open($0) }
    ) {
        self.defaults = defaults
        self.openURL = openURL
        self.dismissedIDs = defaults.stringArray(forKey: Self.dismissedKey) ?? []
    }

    /// The notice that should be visible right now.
    var visibleNotice: PrismUpdateNotice? {
        guard let notice, !dismissedIDs.contains(notice.id) else { return nil }
        return notice
    }

    var isVisible: Bool { visibleNotice != nil }

    func present(_ notice: PrismUpdateNotice?) {
        self.notice = notice
    }

    func present(
        version: String,
        build: String? = nil,
        notes: String? = nil,
        downloadURL: URL? = nil,
        publishedAt: Date? = nil
    ) {
        present(PrismUpdateNotice(
            version: version,
            build: build,
            notes: notes,
            downloadURL: downloadURL,
            publishedAt: publishedAt
        ))
    }

    /// "Позже": hide this version until a different one is offered.
    func dismissCurrent() {
        guard let notice else { return }
        var updated = dismissedIDs.filter { $0 != notice.id }
        updated.append(notice.id)
        dismissedIDs = Array(updated.suffix(Self.maximumDismissedCount))
        defaults.set(dismissedIDs, forKey: Self.dismissedKey)
    }

    func resetDismissals() {
        dismissedIDs = []
        defaults.removeObject(forKey: Self.dismissedKey)
    }

    var canDownload: Bool { notice?.downloadURL != nil }

    /// "Скачать": opens the release page handed over by the model.
    @discardableResult
    func download() -> Bool {
        guard let url = notice?.downloadURL else { return false }
        return openURL(url)
    }
}

// MARK: - Scheduling

/// Keeps the banner fed from the real release feed.
///
/// The presentation layer never talks to GitHub itself: the scheduler runs
/// `PrismUpdateService.check(current:)` once at launch and then every few hours,
/// and hands an `.available` answer to `PrismUpdateCenter`, which owns the
/// banner, the "Позже" memory and the "Скачать" action.
@MainActor
final class PrismUpdateScheduler {
    /// Four hours: often enough for a beta channel, rare enough to stay polite
    /// to the GitHub API, which allows anonymous clients 60 requests per hour.
    nonisolated static let defaultInterval: TimeInterval = 4 * 60 * 60

    /// Waits for the next re-check; returning `false` ends the schedule.
    typealias Sleeper = @Sendable (TimeInterval) async -> Bool

    static let shared = PrismUpdateScheduler()

    let interval: TimeInterval
    private let controller: PrismUpdateController
    private let center: PrismUpdateCenter
    private let sleeper: Sleeper
    private var task: Task<Void, Never>?

    var lastStatus: PrismUpdateStatus? { controller.status }
    var lastCheckedAt: Date? { controller.lastCheckedAt }
    var isChecking: Bool { controller.isChecking }
    var isScheduled: Bool { task != nil }

    /// The optional parameters keep the `@MainActor` defaults out of the default
    /// argument thunks, which are evaluated in a nonisolated context.
    init(
        controller: PrismUpdateController? = nil,
        center: PrismUpdateCenter? = nil,
        interval: TimeInterval = PrismUpdateScheduler.defaultInterval,
        sleeper: @escaping Sleeper = PrismUpdateScheduler.systemSleeper
    ) {
        self.controller = controller ?? PrismUpdateController()
        self.center = center ?? .shared
        self.interval = interval
        self.sleeper = sleeper
    }

    /// `Task.sleep` that reports cancellation, so the loop can stop cleanly.
    nonisolated static func systemSleeper(_ interval: TimeInterval) async -> Bool {
        do {
            try await Task.sleep(nanoseconds: UInt64(max(interval, 0) * 1_000_000_000))
            return true
        } catch {
            return false
        }
    }

    /// A launch, an `--ui-preview` window and a smoke run must not share behaviour:
    /// the first checks the public feed, the others stay offline.
    nonisolated static func shouldRunAtLaunch(
        arguments: [String],
        isRunningTests: Bool = PrismProcessEnvironment.isRunningTests
    ) -> Bool {
        guard !isRunningTests else { return false }
        if arguments.contains("--smoke") || arguments.contains("--ui-smoke") { return false }
        if PrismGatewayRuntime.usesIsolatedPreviewStores(arguments: arguments) { return false }
        return true
    }

    /// Called from the window's launch task. A second call is a no-op, so a
    /// recreated content view does not start a parallel schedule.
    func startIfAppropriate(arguments: [String] = ProcessInfo.processInfo.arguments) {
        guard Self.shouldRunAtLaunch(arguments: arguments) else { return }
        start()
    }

    func start() {
        guard task == nil else { return }
        task = Task { [weak self] in
            await self?.runLoop()
        }
    }

    func stop() {
        task?.cancel()
        task = nil
    }

    /// One launch check, then a check after every `interval`.
    ///
    /// Exposed so a test can drive the whole schedule with a fake sleeper instead
    /// of waiting hours for a real timer.
    func runLoop(sleeper: Sleeper? = nil) async {
        let wait = sleeper ?? self.sleeper
        var isFirstCheck = true
        while !Task.isCancelled {
            if !isFirstCheck {
                guard await wait(interval) else { return }
            }
            isFirstCheck = false
            _ = await runOnce()
        }
    }

    /// Performs one check and publishes the result to the banner.
    @discardableResult
    func runOnce() async -> PrismUpdateStatus {
        let status = await controller.checkForUpdates()
        apply(status)
        return status
    }

    /// The banner only exists for `.available`; `.upToDate` clears it because the
    /// release was withdrawn or is already installed. A transient `.error` is
    /// deliberately ignored: an offline check must not hide a known update.
    private func apply(_ status: PrismUpdateStatus) {
        switch status {
        case .available(let release):
            center.present(Self.notice(for: release))
        case .upToDate:
            center.present(nil)
        case .error:
            break
        }
    }

    /// Maps a GitHub release onto the banner model.
    ///
    /// A build-named tag carries its number separately so the banner can read
    /// "0.1.5.2 (181)" instead of presenting the build as a marketing version.
    static func notice(for release: PrismUpdateRelease) -> PrismUpdateNotice {
        PrismUpdateNotice(
            version: release.version.description,
            build: release.isBuildOnlyTag ? release.buildNumber.map(String.init) : nil,
            notes: release.notes,
            downloadURL: release.pageURL,
            publishedAt: release.publishedAt
        )
    }
}

