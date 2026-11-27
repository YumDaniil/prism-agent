import XCTest
@testable import PrismMacOS

final class PrismUpdateCheckTests: XCTestCase {
    private let current = PrismVersionInfo(version: "0.1.4.12", build: "178")

    private func releaseJSON(
        tag: String = "v0.1.5.1",
        name: String = "Prism 0.1.5.1",
        url: String = "https://github.com/YumDaniil/prism-agent/releases/tag/v0.1.5.1",
        draft: Bool = false
    ) -> Data {
        let payload: [String: Any] = [
            "tag_name": tag,
            "name": name,
            "html_url": url,
            "body": "Release notes",
            "prerelease": false,
            "draft": draft,
            "published_at": "2026-11-10T12:00:00Z"
        ]
        return try! JSONSerialization.data(withJSONObject: payload)
    }

    // MARK: - Version parsing and comparison

    func testVersionParserAcceptsReleaseTags() throws {
        XCTAssertEqual(try XCTUnwrap(PrismReleaseVersion("v0.1.5.1")).description, "0.1.5.1")
        XCTAssertEqual(try XCTUnwrap(PrismReleaseVersion("0.1.5")).description, "0.1.5")
        XCTAssertEqual(try XCTUnwrap(PrismReleaseVersion("Prism 0.1.5.1")).description, "0.1.5.1")
        XCTAssertNil(PrismReleaseVersion("nightly"))
        XCTAssertNil(PrismReleaseVersion(""))
    }

    func testVersionComparisonTreatsMissingComponentsAsZero() throws {
        let newer = try XCTUnwrap(PrismReleaseVersion("0.1.5.1"))
        let older = try XCTUnwrap(PrismReleaseVersion("0.1.4.12"))
        let equalShort = try XCTUnwrap(PrismReleaseVersion("0.1.5"))
        let equalLong = try XCTUnwrap(PrismReleaseVersion("0.1.5.0"))

        XCTAssertTrue(newer > older)
        XCTAssertTrue(older < newer)
        XCTAssertEqual(equalShort, equalLong)
        XCTAssertGreaterThan(try XCTUnwrap(PrismReleaseVersion("0.1.10")), try XCTUnwrap(PrismReleaseVersion("0.1.9")))
    }

    // MARK: - Status mapping

    func testNewerReleaseIsAvailable() throws {
        let release = try PrismUpdateService.decodeRelease(releaseJSON())
        let status = PrismUpdateService.status(current: current, release: release)

        XCTAssertTrue(status.isUpdateAvailable)
        XCTAssertEqual(status.availableRelease?.displayVersion, "0.1.5.1")
        XCTAssertEqual(status.availableRelease?.pageURL.absoluteString, release.pageURL.absoluteString)
    }

    func testEqualReleaseIsUpToDate() throws {
        let release = try PrismUpdateService.decodeRelease(releaseJSON(tag: "v0.1.4.12"))
        XCTAssertEqual(PrismUpdateService.status(current: current, release: release), .upToDate)
    }

    func testOlderReleaseIsUpToDate() throws {
        let release = try PrismUpdateService.decodeRelease(releaseJSON(tag: "v0.1.4.11"))
        XCTAssertEqual(PrismUpdateService.status(current: current, release: release), .upToDate)
    }

    func testDraftReleaseIsIgnored() throws {
        let release = try PrismUpdateService.decodeRelease(releaseJSON(tag: "v0.1.9.0", draft: true))
        XCTAssertEqual(PrismUpdateService.status(current: current, release: release), .upToDate)
    }

    func testReleaseWithoutHTMLURLFallsBackToTagPage() throws {
        var payload = try JSONSerialization.jsonObject(with: releaseJSON()) as! [String: Any]
        payload.removeValue(forKey: "html_url")
        let release = try PrismUpdateService.decodeRelease(try JSONSerialization.data(withJSONObject: payload))

        XCTAssertEqual(
            release.pageURL.absoluteString,
            "https://github.com/YumDaniil/prism-agent/releases/tag/v0.1.5.1"
        )
    }

    // MARK: - Network behaviour

    func testNetworkFailureBecomesErrorState() async {
        let loader = StubUpdateLoader(failure: URLError(.notConnectedToInternet))
        let service = PrismUpdateService(endpoint: URL(string: "https://api.github.com/repos/YumDaniil/prism-agent/releases/latest")!, loader: loader)

        let status = await service.check(current: current)

        XCTAssertEqual(status.failure?.kind, .network)
        XCTAssertFalse(status.isUpdateAvailable)
    }

    func testHTTPFailureBecomesErrorState() async {
        let loader = StubUpdateLoader(data: Data("{}".utf8), statusCode: 503)
        let service = PrismUpdateService(loader: loader)

        let status = await service.check(current: current)

        XCTAssertEqual(status.failure?.kind, .http)
        XCTAssertEqual(status.failure?.statusCode, 503)
    }

    func testMissingLatestReleaseIsTreatedAsUpToDate() async {
        let loader = StubUpdateLoader(data: Data("{}".utf8), statusCode: 404)
        let service = PrismUpdateService(loader: loader)

        let status = await service.check(current: current)
        XCTAssertEqual(status, .upToDate)
    }

    func testMalformedPayloadBecomesErrorState() async {
        let loader = StubUpdateLoader(data: Data("not json".utf8), statusCode: 200)
        let service = PrismUpdateService(loader: loader)

        let status = await service.check(current: current)

        XCTAssertEqual(status.failure?.kind, .malformedResponse)
    }

    func testUnsupportedTagBecomesErrorState() async {
        let loader = StubUpdateLoader(
            data: releaseJSON(tag: "nightly-build", name: "Nightly build"),
            statusCode: 200
        )
        let service = PrismUpdateService(loader: loader)

        let status = await service.check(current: current)

        XCTAssertEqual(status.failure?.kind, .unsupportedVersion)
    }

    func testSuccessfulRequestUsesAnonymousGitHubHeaders() async {
        let loader = StubUpdateLoader(data: releaseJSON(), statusCode: 200)
        let service = PrismUpdateService(loader: loader)

        _ = await service.check(current: current)

        let request = loader.requests.first
        XCTAssertEqual(request?.url?.host, "api.github.com")
        XCTAssertNil(request?.value(forHTTPHeaderField: "Authorization"))
        XCTAssertEqual(request?.value(forHTTPHeaderField: "Accept"), "application/vnd.github+json")
        XCTAssertEqual(request?.value(forHTTPHeaderField: "User-Agent"), "PrismAgent-macOS")
    }

    // MARK: - Controller

    @MainActor
    func testControllerPublishesResultAndTimestamp() async {
        let loader = StubUpdateLoader(data: releaseJSON(), statusCode: 200)
        let service = PrismUpdateService(loader: loader)
        let fixedDate = Date(timeIntervalSince1970: 1_700_000_000)
        let controller = PrismUpdateController(
            service: service,
            currentVersion: { self.current },
            now: { fixedDate }
        )

        let status = await controller.checkForUpdates()

        XCTAssertTrue(status.isUpdateAvailable)
        XCTAssertEqual(controller.status, status)
        XCTAssertEqual(controller.lastCheckedAt, fixedDate)
        XCTAssertFalse(controller.isChecking)
    }

    func testStatusMessagesAreLocalized() throws {
        let release = try PrismUpdateService.decodeRelease(releaseJSON())
        let available = PrismUpdateStatus.available(release)

        XCTAssertEqual(available.message(in: .russian), "Доступно обновление 0.1.5.1")
        XCTAssertEqual(available.message(in: .english), "Update 0.1.5.1 is available")
        XCTAssertEqual(PrismUpdateStatus.upToDate.message(in: .russian), "У вас последняя версия")
        XCTAssertTrue(
            PrismUpdateStatus.error(PrismUpdateFailure(kind: .network, message: "offline"))
                .message(in: .english)
                .contains("offline")
        )
    }

    // MARK: - Scheduler → banner

    private func makeBannerDefaults() -> UserDefaults {
        let suite = "PrismUpdateSchedulerTests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        addTeardownBlock {
            UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite)
        }
        return defaults
    }

    @MainActor
    private func makeScheduler(
        loader: any PrismDataLoading,
        center: PrismUpdateCenter,
        interval: TimeInterval = 4 * 60 * 60,
        sleeper: @escaping PrismUpdateScheduler.Sleeper = { _ in false }
    ) -> PrismUpdateScheduler {
        PrismUpdateScheduler(
            controller: PrismUpdateController(
                service: PrismUpdateService(loader: loader),
                currentVersion: { self.current },
                now: { Date(timeIntervalSince1970: 1_700_000_000) }
            ),
            center: center,
            interval: interval,
            sleeper: sleeper
        )
    }

    @MainActor
    func testSchedulerPublishesAnAvailableReleaseToTheBanner() async throws {
        let center = PrismUpdateCenter(defaults: makeBannerDefaults())
        let loader = StubUpdateLoader(data: releaseJSON(), statusCode: 200)
        let scheduler = makeScheduler(loader: loader, center: center)
        XCTAssertFalse(center.isVisible)

        let status = await scheduler.runOnce()

        XCTAssertTrue(status.isUpdateAvailable)
        let notice = try XCTUnwrap(center.visibleNotice)
        XCTAssertEqual(notice.version, "0.1.5.1")
        XCTAssertNil(notice.build, "The release feed carries no build number, so none is shown")
        XCTAssertEqual(notice.notes, "Release notes")
        XCTAssertEqual(
            notice.downloadURL?.absoluteString,
            "https://github.com/YumDaniil/prism-agent/releases/tag/v0.1.5.1"
        )
        XCTAssertNotNil(notice.publishedAt)
        XCTAssertEqual(scheduler.lastStatus, status)
        XCTAssertEqual(loader.requests.count, 1)
    }

    @MainActor
    func testSchedulerLeavesTheBannerHiddenWhenTheAppIsCurrent() async throws {
        let center = PrismUpdateCenter(defaults: makeBannerDefaults())
        center.present(version: "0.1.4.12")
        let loader = StubUpdateLoader(data: releaseJSON(tag: "v0.1.4.12"), statusCode: 200)
        let scheduler = makeScheduler(loader: loader, center: center)

        let status = await scheduler.runOnce()

        XCTAssertEqual(status, .upToDate)
        XCTAssertFalse(center.isVisible, "An up-to-date answer must clear a stale banner")
    }

    @MainActor
    func testSchedulerKeepsAKnownUpdateVisibleThroughATransientFailure() async {
        let center = PrismUpdateCenter(defaults: makeBannerDefaults())
        let online = makeScheduler(
            loader: StubUpdateLoader(data: releaseJSON(), statusCode: 200),
            center: center
        )
        await online.runOnce()
        XCTAssertTrue(center.isVisible)

        let offline = makeScheduler(
            loader: StubUpdateLoader(failure: URLError(.notConnectedToInternet)),
            center: center
        )
        let status = await offline.runOnce()

        XCTAssertEqual(status.failure?.kind, .network)
        XCTAssertTrue(center.isVisible, "An offline check must not hide an update the user already saw")
    }

    @MainActor
    func testSchedulerRechecksAtLaunchAndAgainAfterTheInterval() async {
        let center = PrismUpdateCenter(defaults: makeBannerDefaults())
        let loader = StubUpdateLoader(data: releaseJSON(), statusCode: 200)
        let probe = SleepProbe()
        let scheduler = makeScheduler(
            loader: loader,
            center: center,
            interval: 3_600,
            sleeper: { interval in probe.record(interval) < 2 }
        )

        await scheduler.runLoop()

        XCTAssertEqual(loader.requests.count, 2, "One launch check plus one re-check after the interval")
        XCTAssertEqual(probe.intervals, [3_600, 3_600], "The re-check waits for the configured interval")
        XCTAssertTrue(center.isVisible)
    }

    func testSchedulerStaysOfflineForTestSmokeAndPreviewLaunches() {
        XCTAssertFalse(PrismUpdateScheduler.shouldRunAtLaunch(arguments: [], isRunningTests: true))
        XCTAssertFalse(PrismUpdateScheduler.shouldRunAtLaunch(arguments: ["--smoke"], isRunningTests: false))
        XCTAssertFalse(PrismUpdateScheduler.shouldRunAtLaunch(arguments: ["--ui-smoke"], isRunningTests: false))
        XCTAssertFalse(PrismUpdateScheduler.shouldRunAtLaunch(arguments: ["--ui-preview"], isRunningTests: false))
        XCTAssertFalse(PrismUpdateScheduler.shouldRunAtLaunch(
            arguments: ["--core-preview", "--core-preview-home=/tmp/prism"],
            isRunningTests: false
        ))
        XCTAssertTrue(PrismUpdateScheduler.shouldRunAtLaunch(arguments: [], isRunningTests: false))
        XCTAssertTrue(PrismUpdateScheduler.shouldRunAtLaunch(arguments: ["--ui-preview-off"], isRunningTests: false))
    }

    // MARK: - Banner buttons

    @MainActor
    func testDownloadOpensTheReleasePageAndLaterRemembersTheVersion() throws {
        let defaults = makeBannerDefaults()
        var opened: [URL] = []
        let center = PrismUpdateCenter(defaults: defaults, openURL: { url in
            opened.append(url)
            return true
        })

        XCTAssertFalse(center.canDownload)
        XCTAssertFalse(center.download(), "Without a notice there is nothing to open")

        center.present(
            version: "0.1.5.1",
            notes: "Release notes",
            downloadURL: URL(string: "https://github.com/YumDaniil/prism-agent/releases/tag/v0.1.5.1")
        )
        XCTAssertTrue(center.canDownload)
        XCTAssertTrue(center.download())
        XCTAssertEqual(opened.count, 1)
        XCTAssertEqual(
            opened.first?.absoluteString,
            "https://github.com/YumDaniil/prism-agent/releases/tag/v0.1.5.1"
        )

        XCTAssertTrue(center.isVisible)
        center.dismissCurrent()
        XCTAssertFalse(center.isVisible)
        XCTAssertEqual(defaults.stringArray(forKey: PrismUpdateCenter.dismissedKey), ["0.1.5.1+"])

        let restored = PrismUpdateCenter(defaults: defaults)
        restored.present(version: "0.1.5.1", notes: "Release notes")
        XCTAssertFalse(restored.isVisible, "\"Позже\" must survive a relaunch for the same version")
    }
}

/// Thread-safe counter for the fake schedule.
private final class SleepProbe: @unchecked Sendable {
    private let lock = NSLock()
    private var stored: [TimeInterval] = []

    func record(_ interval: TimeInterval) -> Int {
        lock.lock()
        defer { lock.unlock() }
        stored.append(interval)
        return stored.count
    }

    var intervals: [TimeInterval] {
        lock.lock()
        defer { lock.unlock() }
        return stored
    }
}


private final class StubUpdateLoader: PrismDataLoading, @unchecked Sendable {
    private let data: Data
    private let statusCode: Int
    private let failure: Error?
    private(set) var requests: [URLRequest] = []

    init(data: Data, statusCode: Int) {
        self.data = data
        self.statusCode = statusCode
        self.failure = nil
    }

    init(failure: Error) {
        self.data = Data()
        self.statusCode = 0
        self.failure = failure
    }

    func data(for request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        requests.append(request)
        if let failure { throw failure }
        let response = HTTPURLResponse(
            url: request.url!,
            statusCode: statusCode,
            httpVersion: "HTTP/1.1",
            headerFields: nil
        )!
        return (data, response)
    }
}
