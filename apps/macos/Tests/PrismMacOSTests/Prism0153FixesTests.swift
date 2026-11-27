import AppKit
import SwiftUI
import XCTest
@testable import PrismMacOS

/// Regressions for the 0.1.5.3 pass: layout-independent ⌘V, appearance refresh,
/// build-equal update feed, file drops on the composer text, the early-catalog
/// model reset, and the sub-agent indicator publisher.
@MainActor
final class Prism0153FixesTests: XCTestCase {
    private var packageSourceDirectory: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/PrismMacOS")
    }

    private func makePreferences(_ label: String) -> (UserDefaults, String) {
        let suite = "\(label)-" + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        return (defaults, suite)
    }

    private func makeModel(
        preferences: UserDefaults? = nil,
        handler: @escaping PrismCoreServiceClient.RPCHandler
    ) -> PrismAppModel {
        let defaults: UserDefaults
        if let preferences {
            defaults = preferences
        } else {
            defaults = makePreferences("Prism0153").0
        }
        return PrismAppModel(
            service: PrismCoreServiceClient(handler: handler),
            preferences: defaults,
            isUIPreview: true
        )
    }

    private func capabilitiesPayload() -> [String: Any] {
        ["modes": [["mode_id": "universal", "capabilities": ["file_read", "delegate"]]]]
    }

    // MARK: - 1. Layout-independent image paste

    func testCommandVWithAnImageIsClaimedOnARussianLayout() throws {
        let pasteboard = NSPasteboard(name: NSPasteboard.Name("Prism0153Paste-" + UUID().uuidString))
        pasteboard.clearContents()
        defer { pasteboard.releaseGlobally() }
        XCTAssertTrue(pasteboard.setData(try pngData(), forType: .png))

        let model = makeModel { _ in self.capabilitiesPayload() }
        let store = PrismComposerDraftStore()
        let router = PrismComposerPasteRouter()
        router.register(model: model)
        router.register(store: store)

        // ЙЦУКЕН: the physical V key yields «м», so a character comparison
        // used to skip the interception entirely.
        let russianEvent = try keyEvent(characters: "м", keyCode: 9, modifiers: .command)
        XCTAssertTrue(router.shouldIntercept(russianEvent, pasteboard: pasteboard))

        let latinEvent = try keyEvent(characters: "v", keyCode: 9, modifiers: .command)
        XCTAssertTrue(router.shouldIntercept(latinEvent, pasteboard: pasteboard))
    }

    func testAKeyThatMerelyTypesVIsNotTreatedAsPaste() throws {
        let pasteboard = NSPasteboard(name: NSPasteboard.Name("Prism0153Paste-" + UUID().uuidString))
        pasteboard.clearContents()
        defer { pasteboard.releaseGlobally() }
        XCTAssertTrue(pasteboard.setData(try pngData(), forType: .png))

        let model = makeModel { _ in self.capabilitiesPayload() }
        let store = PrismComposerDraftStore()
        let router = PrismComposerPasteRouter()
        router.register(model: model)
        router.register(store: store)

        // Synthetic events can carry a "v" character for another key code.
        let event = try keyEvent(characters: "v", keyCode: 0, modifiers: .command)
        XCTAssertFalse(router.shouldIntercept(event, pasteboard: pasteboard))
        XCTAssertEqual(PrismComposerPasteRouter.pasteKeyCode, 9)
    }

    func testRussianLayoutPasteActuallyAttachesTheImage() throws {
        let pasteboard = NSPasteboard(name: NSPasteboard.Name("Prism0153Paste-" + UUID().uuidString))
        pasteboard.clearContents()
        defer { pasteboard.releaseGlobally() }
        XCTAssertTrue(pasteboard.setData(try pngData(), forType: .png))

        let directory = FileManager.default.temporaryDirectory
            .appendingPathComponent("Prism0153Paste-" + UUID().uuidString, isDirectory: true)
        defer { try? FileManager.default.removeItem(at: directory) }

        let model = makeModel { _ in self.capabilitiesPayload() }
        let store = PrismComposerDraftStore()
        let router = PrismComposerPasteRouter()
        router.register(model: model)
        router.register(store: store)

        guard case .attached = router.attachImage(from: pasteboard, directory: directory) else {
            return XCTFail("the image from the pasteboard must become an attachment")
        }
        XCTAssertEqual(store.items(for: model.selectedSessionID).count, 1)
    }

    // MARK: - 2. "Match system" repaint

    private final class AppearanceSurfaceStub: PrismAppearanceSurface {
        var appearance: NSAppearance?
        private(set) var applyCount = 0

        func prismApplyAppearance(_ appearance: NSAppearance?) {
            self.appearance = appearance
            applyCount += 1
        }
    }

    func testAppearanceRefreshSendsTheSelectedWindowAppearance() {
        let surface = AppearanceSurfaceStub()

        PrismAppearanceRefresh.apply(.dark, application: nil, surfaces: [surface])
        XCTAssertEqual(surface.appearance?.name, .darkAqua)
        XCTAssertEqual(surface.applyCount, 1)

        PrismAppearanceRefresh.apply(.light, application: nil, surfaces: [surface])
        XCTAssertEqual(surface.appearance?.name, .aqua)

        // "Match system" must clear the override rather than leave the last
        // explicit scheme on the already-open Settings panel.
        PrismAppearanceRefresh.apply(.system, application: nil, surfaces: [surface])
        XCTAssertNil(surface.appearance)
        XCTAssertEqual(surface.applyCount, 3)
    }

    func testAppearanceIdentityChangesForEveryMode() {
        let identities = Set(PrismAppearanceMode.allCases.map(PrismAppearanceRefresh.identity))
        XCTAssertEqual(identities.count, PrismAppearanceMode.allCases.count)
        XCTAssertTrue(identities.contains("prism-appearance-system"))
    }

    func testStoredAppearanceSurvivesAndDefaultsToSystem() {
        let (defaults, suite) = makePreferences("Prism0153Appearance")
        defer { defaults.removePersistentDomain(forName: suite) }
        XCTAssertEqual(PrismAppearanceMode.stored(in: defaults), .system)

        defaults.set(PrismAppearanceMode.light.rawValue, forKey: PrismAppearanceStore.storageKey)
        XCTAssertEqual(PrismAppearanceMode.stored(in: defaults), .light)
    }

    func testAppearanceStorePublishesAndPersistsTheChoice() {
        let (defaults, suite) = makePreferences("Prism0153AppearanceStore")
        defer { defaults.removePersistentDomain(forName: suite) }
        let store = PrismAppearanceStore(defaults: defaults)
        XCTAssertEqual(store.mode, .system)

        store.mode = .dark
        XCTAssertEqual(defaults.string(forKey: PrismAppearanceStore.storageKey), "dark")
        XCTAssertEqual(PrismAppearanceMode.stored(in: defaults), .dark)
    }

    func testContentViewNoLongerLetsSwiftUIReassertTheOldScheme() throws {
        let source = try String(
            contentsOf: packageSourceDirectory.appendingPathComponent("Views.swift"),
            encoding: .utf8
        )
        XCTAssertFalse(
            source.contains(".preferredColorScheme(appearance"),
            "The AppKit refresh owns the appearance; SwiftUI must not re-apply the old scheme"
        )
        XCTAssertTrue(source.contains("PrismAppearanceRefresh.apply(mode)"))

        let appSource = try String(
            contentsOf: packageSourceDirectory.appendingPathComponent("App.swift"),
            encoding: .utf8
        )
        XCTAssertTrue(
            appSource.contains("PrismAppearanceMode.stored(in: .standard)"),
            "the first frame must honour the saved mode instead of forcing dark"
        )
        XCTAssertFalse(appSource.contains("NSApp.appearance = NSAppearance(named: .darkAqua)"))
    }

    // MARK: - 3. Build-equal release is not an update

    private func release(
        tag: String,
        name: String,
        version: String
    ) throws -> PrismUpdateRelease {
        PrismUpdateRelease(
            tag: tag,
            name: name,
            version: try XCTUnwrap(PrismReleaseVersion(version)),
            pageURL: try XCTUnwrap(URL(string: "https://example.com/releases"))
        )
    }

    func testTheRunningBuildIsNotReportedAsAnUpdate() throws {
        // The feed published as `build-180`; the app is 0.1.5.2 (180).
        let published = try release(tag: "build-180", name: "Prism Agent 0.1.5.2 (build 180)", version: "180")
        let status = PrismUpdateService.status(
            current: PrismVersionInfo(version: "0.1.5.2", build: "180"),
            release: published
        )
        XCTAssertEqual(status, .upToDate)
        XCTAssertFalse(status.isUpdateAvailable)
    }

    func testAnOlderBuildIsNotOfferedAndANewerOneIs() throws {
        let older = try release(tag: "build-179", name: "Prism Agent 0.1.5.2 (build 179)", version: "179")
        XCTAssertEqual(
            PrismUpdateService.status(
                current: PrismVersionInfo(version: "0.1.5.2", build: "180"),
                release: older
            ),
            .upToDate
        )

        let newer = try release(tag: "build-181", name: "Prism Agent 0.1.5.2 (build 181)", version: "181")
        let status = PrismUpdateService.status(
            current: PrismVersionInfo(version: "0.1.5.2", build: "180"),
            release: newer
        )
        XCTAssertTrue(status.isUpdateAvailable)
    }

    func testDecodingAPrefersTheDottedNameOverABuildTag() throws {
        let json = """
        {
          "tag_name": "build-180",
          "name": "Prism Agent 0.1.5.2 (build 180)",
          "html_url": "https://github.com/YumDaniil/prism-agent/releases/tag/build-180",
          "prerelease": false,
          "draft": false
        }
        """
        let decoded = try PrismUpdateService.decodeRelease(Data(json.utf8))
        XCTAssertEqual(decoded.version.description, "0.1.5.2")
        XCTAssertEqual(decoded.buildNumber, 180)
        XCTAssertTrue(decoded.isBuildOnlyTag)
        XCTAssertEqual(
            PrismUpdateService.status(
                current: PrismVersionInfo(version: "0.1.5.2", build: "180"),
                release: decoded
            ),
            .upToDate
        )
    }

    func testBuildOnlyBannerKeepsTheMarketingVersionAndShowsTheBuild() throws {
        let json = """
        {
          "tag_name": "build-181",
          "name": "Prism Agent 0.1.5.2 (build 181)",
          "html_url": "https://github.com/YumDaniil/prism-agent/releases/tag/build-181",
          "prerelease": false,
          "draft": false
        }
        """
        let decoded = try PrismUpdateService.decodeRelease(Data(json.utf8))
        let notice = PrismUpdateScheduler.notice(for: decoded)
        XCTAssertEqual(notice.displayVersion, "0.1.5.2 (181)")
    }

    func testANewerDottedReleaseStillArrives() throws {
        let published = try release(tag: "v0.1.5.3", name: "Prism Agent 0.1.5.3", version: "0.1.5.3")
        XCTAssertEqual(
            PrismUpdateService.status(
                current: PrismVersionInfo(version: "0.1.5.2", build: "180"),
                release: published
            ).availableVersion,
            "0.1.5.3"
        )
    }

    // MARK: - 4. File drops on the composer text

    private func temporaryTextFile(_ contents: String = "hello") throws -> URL {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("Prism0153Drop-" + UUID().uuidString + ".txt")
        try contents.write(to: url, atomically: true, encoding: .utf8)
        return url
    }

    func testComposerTextViewReadsFileURLsFromADragAndRegistersForThem() throws {
        let fileURL = try temporaryTextFile()
        defer { try? FileManager.default.removeItem(at: fileURL) }

        let pasteboard = NSPasteboard(name: NSPasteboard.Name("Prism0153Drop-" + UUID().uuidString))
        pasteboard.clearContents()
        defer { pasteboard.releaseGlobally() }
        XCTAssertTrue(pasteboard.writeObjects([fileURL as NSURL]))

        XCTAssertTrue(PrismComposerNSTextView.dragCarriesFile(pasteboard))
        XCTAssertEqual(
            PrismComposerNSTextView.fileURLs(in: pasteboard).map(\.standardizedFileURL.path),
            [fileURL.standardizedFileURL.path]
        )

        let host = NSHostingView(rootView: PrismComposerTextView(
            text: .constant(""),
            onFilesDropped: { _ in }
        ))
        host.frame = NSRect(x: 0, y: 0, width: 420, height: 120)
        let window = NSWindow(
            contentRect: host.frame,
            styleMask: [.titled],
            backing: .buffered,
            defer: false
        )
        window.contentView = host
        host.layoutSubtreeIfNeeded()

        let textView = try XCTUnwrap(firstTextView(in: host))
        XCTAssertTrue(
            textView.registeredDraggedTypes.contains(.fileURL),
            "the field editor must register for file drags, otherwise AppKit inserts the path"
        )
    }

    func testDroppedFileIsAttachedThroughTheSharedHandler() throws {
        let fileURL = try temporaryTextFile("dropped")
        defer { try? FileManager.default.removeItem(at: fileURL) }

        let store = PrismComposerDraftStore()
        let chatID = UUID()
        var toast: String?
        PrismFileDropHandler.apply(
            [fileURL],
            to: chatID,
            drafts: store,
            language: .russian,
            recordRecentFiles: { _ in },
            toast: { toast = $0 }
        )

        XCTAssertEqual(store.items(for: chatID).map(\.url), [fileURL.standardizedFileURL])
        XCTAssertTrue(toast?.contains("1") ?? false)
    }

    func testComposerTextViewKeepsTheDraftBindingInSync() throws {
        var draft = ""
        let binding = Binding(get: { draft }, set: { draft = $0 })
        let host = NSHostingView(rootView: PrismComposerTextView(text: binding))
        host.frame = NSRect(x: 0, y: 0, width: 420, height: 120)
        let window = NSWindow(
            contentRect: host.frame,
            styleMask: [.titled],
            backing: .buffered,
            defer: false
        )
        window.contentView = host
        host.layoutSubtreeIfNeeded()

        let textView = try XCTUnwrap(firstTextView(in: host))
        XCTAssertGreaterThan(textView.frame.width, 100, "the editor must get the composer's width")
        textView.insertText("привет", replacementRange: NSRange(location: 0, length: 0))
        XCTAssertEqual(draft, "привет")
    }

    func testComposerTextWrapsInsideTheFieldWidth() throws {
        let binding = Binding(get: { "" }, set: { _ in })
        let host = NSHostingView(rootView: PrismComposerTextView(text: binding))
        host.frame = NSRect(x: 0, y: 0, width: 420, height: 160)
        let window = NSWindow(
            contentRect: host.frame,
            styleMask: [.titled],
            backing: .buffered,
            defer: false
        )
        window.contentView = host
        host.layoutSubtreeIfNeeded()

        let textView = try XCTUnwrap(firstTextView(in: host))
        textView.insertText(String(repeating: "слово ", count: 120), replacementRange: NSRange(location: 0, length: 0))
        let container = try XCTUnwrap(textView.textContainer)
        textView.layoutManager?.ensureLayout(for: container)
        let used = try XCTUnwrap(textView.layoutManager?.usedRect(for: container))
        XCTAssertGreaterThan(used.height, 40, "a long draft must wrap onto several lines")
        XCTAssertLessThanOrEqual(used.width, textView.frame.width + 1, "wrapping must use the field width")
    }

    func testComposerTextViewAcceptsAFileDragInsteadOfLettingAppKitInsertThePath() throws {
        let fileURL = try temporaryTextFile("dragged")
        defer { try? FileManager.default.removeItem(at: fileURL) }

        let pasteboard = NSPasteboard(name: NSPasteboard.Name("Prism0153Drag-" + UUID().uuidString))
        pasteboard.clearContents()
        defer { pasteboard.releaseGlobally() }
        XCTAssertTrue(pasteboard.writeObjects([fileURL as NSURL]))

        let textView = PrismComposerNSTextView()
        var dropped: [URL] = []
        var targeted: [Bool] = []
        textView.onFilesDropped = { dropped = $0 }
        textView.onDragTargeted = { targeted.append($0) }

        let info = DragInfoStub(pasteboard: pasteboard)
        XCTAssertEqual(textView.draggingEntered(info), .copy)
        XCTAssertTrue(textView.performDragOperation(info))
        XCTAssertEqual(dropped.map(\.standardizedFileURL.path), [fileURL.standardizedFileURL.path])
        XCTAssertEqual(targeted, [true, false])
    }

    func testComposerUsesTheDroppingTextView() throws {
        let source = try String(
            contentsOf: packageSourceDirectory.appendingPathComponent("Views.swift"),
            encoding: .utf8
        )
        XCTAssertTrue(source.contains("PrismComposerTextView("))
        XCTAssertFalse(source.contains("TextEditor(text: messageDraft)"))
    }

    // MARK: - 5. Early foreign catalog must not erase the saved model

    private func catalogPayload(
        provider: String,
        model: String,
        models: [String]
    ) -> [String: Any] {
        [
            "provider": provider,
            "model": model,
            "providers": [[
                "slug": provider,
                "name": provider.capitalized,
                "models": models,
                "authenticated": true,
                "is_current": true
            ]]
        ]
    }

    func testEarlyCatalogFromAnotherProviderKeepsTheSavedModel() async throws {
        let (defaults, suite) = makePreferences("Prism0153Catalog")
        defer { defaults.removePersistentDomain(forName: suite) }
        let saved = PrismModelSelection(
            providerID: "commandcode",
            modelID: "deepseek-v4.1-flash",
            providerName: "CommandCode"
        )
        defaults.set(try JSONEncoder().encode(saved), forKey: PrismAppModel.modelSelectionPreferenceKey)
        defaults.set("universal", forKey: "prism.defaultMode")

        let model = makeModel(preferences: defaults) { request in
            request.method == "prism.model.catalog"
                ? self.catalogPayload(
                    provider: "openrouter",
                    model: "openai/gpt-5.1",
                    models: ["openai/gpt-5.1"]
                )
                : self.capabilitiesPayload()
        }
        XCTAssertEqual(model.selectedSession?.modelSelection, saved)

        _ = await model.refreshModelCatalog(refresh: true)

        XCTAssertEqual(
            model.selectedSession?.modelSelection,
            saved,
            "a catalog for another provider must not reset the chat's model"
        )
        XCTAssertNotNil(defaults.data(forKey: PrismAppModel.modelSelectionPreferenceKey))
    }

    func testTheProviderThatAnswersWithoutTheSavedModelDoesClearIt() async throws {
        let (defaults, suite) = makePreferences("Prism0153CatalogRetired")
        defer { defaults.removePersistentDomain(forName: suite) }
        let saved = PrismModelSelection(
            providerID: "commandcode",
            modelID: "retired-model",
            providerName: "CommandCode"
        )
        defaults.set(try JSONEncoder().encode(saved), forKey: PrismAppModel.modelSelectionPreferenceKey)
        defaults.set("universal", forKey: "prism.defaultMode")

        let model = makeModel(preferences: defaults) { request in
            request.method == "prism.model.catalog"
                ? self.catalogPayload(
                    provider: "commandcode",
                    model: "deepseek-v4.1-flash",
                    models: ["deepseek-v4.1-flash"]
                )
                : self.capabilitiesPayload()
        }

        _ = await model.refreshModelCatalog(refresh: true)

        XCTAssertNil(model.selectedSession?.modelSelection)
    }

    func testTheSavedModelSurvivesACatalogThatListsIt() async throws {
        let (defaults, suite) = makePreferences("Prism0153CatalogPresent")
        defer { defaults.removePersistentDomain(forName: suite) }
        let saved = PrismModelSelection(
            providerID: "commandcode",
            modelID: "deepseek-v4.1-flash",
            providerName: "CommandCode"
        )
        defaults.set(try JSONEncoder().encode(saved), forKey: PrismAppModel.modelSelectionPreferenceKey)
        defaults.set("universal", forKey: "prism.defaultMode")

        let model = makeModel(preferences: defaults) { request in
            request.method == "prism.model.catalog"
                ? self.catalogPayload(
                    provider: "commandcode",
                    model: "deepseek-v4.1-flash",
                    models: ["deepseek-v4.1-flash", "gpt-6"]
                )
                : self.capabilitiesPayload()
        }

        _ = await model.refreshModelCatalog(refresh: true)

        XCTAssertEqual(model.selectedSession?.modelSelection, saved)
    }

    // MARK: - 6. Sub-agent indicator publisher

    func testRosterDiffReportsStartFinishAndFailure() {
        let first = PrismSubagentRosterEntry(id: "a1", name: "Исследователь", status: "running")
        let second = PrismSubagentRosterEntry(id: "a2", name: "Кодер", status: "running")

        let started = PrismSubagentRosterDiff.between(previous: [], current: [first, second])
        XCTAssertEqual(started.started, [first, second])
        XCTAssertTrue(started.finished.isEmpty)
        XCTAssertTrue(started.failed.isEmpty)

        let finished = PrismSubagentRosterDiff.between(previous: [first, second], current: [second])
        XCTAssertEqual(finished.finished, [first])
        XCTAssertTrue(finished.started.isEmpty)
        XCTAssertTrue(finished.failed.isEmpty)

        let failed = PrismSubagentRosterEntry(id: "a2", name: "Кодер", status: "failed")
        let failure = PrismSubagentRosterDiff.between(previous: [second], current: [failed])
        XCTAssertEqual(failure.failed, [failed])
        XCTAssertTrue(failure.finished.isEmpty)
    }

    func testMonitorPublishesStartThenFinishToTheIndicator() {
        let center = PrismSubagentActivityCenter.shared
        center.reset()
        defer { center.reset() }

        let monitor = PrismSubagentActivityMonitor(
            loader: { _ in [] },
            center: center,
            interval: 10
        )
        let entry = PrismSubagentRosterEntry(id: "a1", name: "Исследователь", status: "running")

        monitor.sync([entry])
        XCTAssertTrue(center.isActive)
        XCTAssertEqual(center.statusText(in: .russian), "1 субагент работает")

        monitor.sync([])
        XCTAssertFalse(center.isActive, "a disappeared roster entry is a finished helper")
    }

    func testMonitorStopClosesAStillRunningHelper() {
        let center = PrismSubagentActivityCenter.shared
        center.reset()
        defer { center.reset() }

        let monitor = PrismSubagentActivityMonitor(loader: { _ in [] }, center: center, interval: 10)
        monitor.sync([PrismSubagentRosterEntry(id: "a1", name: "Исследователь", status: "running")])
        XCTAssertTrue(center.isActive)

        monitor.stop()
        XCTAssertFalse(center.isActive, "the end of the turn must not leave the chip stuck")
    }

    func testPublisherPostsTheLifecycleNotification() {
        let center = PrismSubagentActivityCenter.shared
        center.reset()
        defer { center.reset() }

        let received = expectation(
            forNotification: PrismSubagentActivityCenter.notificationName,
            object: "subagent.started",
            handler: nil
        )
        PrismSubagentEventPublisher.publish(
            PrismSubagentEvent(id: "a1", name: "Исследователь", phase: .started),
            center: center
        )
        wait(for: [received], timeout: 1)
        XCTAssertTrue(center.isActive)
    }

    func testExecutionLayerStartsAndStopsTheSubagentMonitor() throws {
        let source = try String(
            contentsOf: packageSourceDirectory.appendingPathComponent("App.swift"),
            encoding: .utf8
        )
        XCTAssertTrue(source.contains("PrismSubagentActivityMonitor(loader:"))
        XCTAssertTrue(source.contains("subagentMonitor.start(runtimeSessionID:"))
        XCTAssertTrue(source.contains("defer { subagentMonitor.stop() }"))
        XCTAssertTrue(source.contains("PrismDelegationPolicy.allowsDelegation(mode: request.mode)"))
    }

    func testRosterDecodesTheLiveCorePayload() {
        let entry = PrismSubagentRosterEntry(row: [
            "subagent_id": "a1",
            "goal": String(repeating: "Исследовать рынок ", count: 6),
            "status": "running"
        ])
        XCTAssertEqual(entry?.id, "a1")
        XCTAssertEqual(entry?.isFailed, false)
        XCTAssertLessThanOrEqual(entry?.name?.count ?? 0, 48)
        XCTAssertTrue(entry?.name?.hasSuffix("…") ?? false)

        XCTAssertNil(PrismSubagentRosterEntry(row: ["goal": "no id"]))
        XCTAssertTrue(PrismSubagentRosterEntry(row: ["subagent_id": "a2", "status": "failed"])?.isFailed ?? false)
    }

    func testCoreServiceExposesTheRosterRPC() async throws {
        let capture = RPCNameCapture()
        let client = PrismCoreServiceClient { request in
            capture.record(request.method)
            if request.method == "subagent.list" {
                return [
                    "subagents": [[
                        "subagent_id": "a1",
                        "goal": "Исследователь",
                        "status": "running"
                    ]],
                    "delegations": []
                ]
            }
            return [:]
        }

        let roster = try await client.subagentRoster(runtimeSessionID: "runtime-1")
        XCTAssertEqual(capture.last, "subagent.list")
        XCTAssertEqual(roster.map(\.id), ["a1"])
    }

    // MARK: - Helpers

    private final class DragInfoStub: NSObject, NSDraggingInfo {
        let draggingPasteboard: NSPasteboard

        init(pasteboard: NSPasteboard) {
            self.draggingPasteboard = pasteboard
        }

        var draggingDestinationWindow: NSWindow? { nil }
        var draggingSourceOperationMask: NSDragOperation { .copy }
        var draggingLocation: NSPoint { .zero }
        var draggedImageLocation: NSPoint { .zero }
        var draggedImage: NSImage? { nil }
        var draggingSource: Any? { nil }
        var draggingSequenceNumber: Int { 0 }
        var numberOfValidItemsForDrop: Int = 1
        var draggingFormation: NSDraggingFormation = .default
        var animatesToDestination = false
        var springLoadingHighlight: NSSpringLoadingHighlight { .none }

        func slideDraggedImage(to screenPoint: NSPoint) {}
        func resetSpringLoading() {}

        func enumerateDraggingItems(
            options: NSDraggingItemEnumerationOptions = [],
            for view: NSView?,
            classes classArray: [AnyClass],
            searchOptions: [NSPasteboard.ReadingOptionKey: Any] = [:],
            using block: (NSDraggingItem, Int, UnsafeMutablePointer<ObjCBool>) -> Void
        ) {}
    }

    private final class RPCNameCapture: @unchecked Sendable {
        private let lock = NSLock()
        private var names: [String] = []

        func record(_ method: String) {
            lock.lock()
            names.append(method)
            lock.unlock()
        }

        var last: String? {
            lock.lock()
            defer { lock.unlock() }
            return names.last
        }
    }

    private func keyEvent(
        characters: String,
        keyCode: UInt16,
        modifiers: NSEvent.ModifierFlags
    ) throws -> NSEvent {
        try XCTUnwrap(NSEvent.keyEvent(
            with: .keyDown,
            location: .zero,
            modifierFlags: modifiers,
            timestamp: 0,
            windowNumber: 0,
            context: nil,
            characters: characters,
            charactersIgnoringModifiers: characters,
            isARepeat: false,
            keyCode: keyCode
        ))
    }

    private func bitmap(width: Int = 4, height: Int = 4) throws -> NSBitmapImageRep {
        let representation = try XCTUnwrap(NSBitmapImageRep(
            bitmapDataPlanes: nil,
            pixelsWide: width,
            pixelsHigh: height,
            bitsPerSample: 8,
            samplesPerPixel: 4,
            hasAlpha: true,
            isPlanar: false,
            colorSpaceName: .deviceRGB,
            bytesPerRow: 0,
            bitsPerPixel: 0
        ))
        for x in 0..<width {
            for y in 0..<height {
                representation.setColor(.systemTeal, atX: x, y: y)
            }
        }
        return representation
    }

    private func pngData() throws -> Data {
        try XCTUnwrap(bitmap().representation(using: .png, properties: [:]))
    }

    private func firstTextView(in view: NSView) -> PrismComposerNSTextView? {
        if let textView = view as? PrismComposerNSTextView { return textView }
        for subview in view.subviews {
            if let found = firstTextView(in: subview) { return found }
        }
        return nil
    }
}
