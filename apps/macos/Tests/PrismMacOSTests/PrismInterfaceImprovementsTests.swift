import AppKit
import PDFKit
import SwiftUI
import XCTest
@testable import PrismMacOS

@MainActor
final class PrismInterfaceImprovementsTests: XCTestCase {
    // MARK: - Helpers

    private func makeDefaults(_ label: String) -> UserDefaults {
        let suite = "\(label)-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        addTeardownBlock {
            UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite)
        }
        return defaults
    }

    private func message(
        _ role: String,
        _ text: String,
        attachments: [String] = []
    ) -> PrismTranscriptMessage {
        PrismTranscriptMessage(
            role: role,
            text: text,
            timestamp: 1_700_000_000,
            attachmentNames: attachments
        )
    }

    private func temporaryDirectory() throws -> URL {
        let url = FileManager.default.temporaryDirectory
            .appendingPathComponent("PrismUITests-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        addTeardownBlock {
            try? FileManager.default.removeItem(at: url)
        }
        return url
    }

    // MARK: - 1. Edit and resend

    func testEditingReplacesOnlyTheChosenUserMessageAndKeepsMetadata() throws {
        let messages = [
            message("user", "Привет", attachments: ["план.md"]),
            message("assistant", "Здравствуйте")
        ]

        let updated = try PrismMessageActions.replacingUserMessage(messages, at: 0, text: "  Привет!  ")

        XCTAssertEqual(updated[0].text, "Привет!")
        XCTAssertEqual(updated[0].role, "user")
        XCTAssertEqual(updated[0].timestamp, 1_700_000_000)
        XCTAssertEqual(updated[0].attachmentNames, ["план.md"])
        XCTAssertEqual(updated[1], messages[1])
    }

    func testEditingRejectsAssistantRowsAndEmptyText() {
        let messages = [message("user", "Привет"), message("assistant", "Ответ")]

        XCTAssertThrowsError(try PrismMessageActions.replacingUserMessage(messages, at: 1, text: "x")) { error in
            XCTAssertEqual(error as? PrismMessageActionError, .notUserMessage)
        }
        XCTAssertThrowsError(try PrismMessageActions.replacingUserMessage(messages, at: 0, text: "   ")) { error in
            XCTAssertEqual(error as? PrismMessageActionError, .emptyText)
        }
        XCTAssertThrowsError(try PrismMessageActions.replacingUserMessage(messages, at: 9, text: "x")) { error in
            XCTAssertEqual(error as? PrismMessageActionError, .indexOutOfRange)
        }
    }

    func testResendHistoryDropsEditedTurnAndEverythingAfterIt() {
        let messages = [
            message("user", "Первый"),
            message("assistant", "Ответ"),
            message("user", "Второй"),
            message("assistant", "Ещё ответ")
        ]

        XCTAssertEqual(
            PrismMessageActions.historyBeforeResend(messages, editingAt: 2),
            Array(messages.prefix(2))
        )
        XCTAssertTrue(PrismMessageActions.historyBeforeResend(messages, editingAt: 0).isEmpty)
    }

    // MARK: - 2. Retry

    func testRetryUsesTheClosestUserTurnAndOnlyForTheNewestAnswer() {
        let messages = [
            message("user", "Первый"),
            message("assistant", "Ответ"),
            message("user", "Второй"),
            message("assistant", "Ещё ответ")
        ]

        XCTAssertEqual(PrismMessageActions.precedingUserText(in: messages, before: 3), "Второй")
        XCTAssertTrue(PrismMessageActions.canRetryAnswer(in: messages, at: 3))
        XCTAssertFalse(PrismMessageActions.canRetryAnswer(in: messages, at: 1))
        XCTAssertFalse(PrismMessageActions.canRetryAnswer(in: messages, at: 2))
        XCTAssertNil(PrismMessageActions.precedingUserText(in: messages, before: 0))
    }

    // MARK: - 3. Branch

    func testBranchCopiesContextUpToTheChosenMessageAndHasNoCoreIdentity() {
        let session = Session(
            title: "Исследование",
            mode: .research,
            runtimeID: "runtime-1",
            storedID: "stored-1",
            messages: [
                message("user", "Первый"),
                message("assistant", "Ответ"),
                message("user", "Второй")
            ],
            reasoningLevel: .high,
            modelSelection: PrismModelSelection(providerID: "p", modelID: "m", providerName: "P")
        )
        let branchID = UUID()

        let branch = PrismMessageActions.makeBranch(
            of: session,
            upTo: 1,
            id: branchID,
            language: .russian
        )

        XCTAssertEqual(branch.id, branchID)
        XCTAssertEqual(branch.messages.count, 2)
        XCTAssertNil(branch.runtimeID)
        XCTAssertNil(branch.storedID)
        XCTAssertEqual(branch.mode, .research)
        XCTAssertEqual(branch.reasoningLevel, .high)
        XCTAssertEqual(branch.modelSelection, session.modelSelection)
        XCTAssertTrue(branch.title.hasPrefix("Ветка"))
        XCTAssertTrue(branch.title.contains("Исследование"))
        XCTAssertEqual(session.messages.count, 3, "The source chat must stay untouched")
    }

    func testBranchTitleIsLocalizedAndBounded() {
        let longTitle = String(repeating: "Длинный заголовок ", count: 20)
        let title = PrismMessageActions.branchTitle(longTitle, language: .english)
        XCTAssertTrue(title.hasPrefix("Branch"))
        XCTAssertLessThanOrEqual(title.count, 80)
    }

    // MARK: - 4. Transcript search

    func testSearchFindsEveryOccurrenceAndRespectsToolVisibility() {
        let messages = [
            message("user", "Prism prism PRISM"),
            message("assistant", "другой текст"),
            PrismTranscriptMessage(role: "tool", text: "prism output")
        ]

        let withTools = PrismTranscriptSearch.matches(in: messages, query: "prism", showsToolMessages: true)
        XCTAssertEqual(withTools.count, 4)
        XCTAssertEqual(withTools.filter { $0.messageIndex == 0 }.count, 3)

        let withoutTools = PrismTranscriptSearch.matches(in: messages, query: "prism", showsToolMessages: false)
        XCTAssertEqual(withoutTools.count, 3)
        XCTAssertFalse(withoutTools.contains { $0.messageIndex == 2 })
    }

    func testSearchIgnoresCaseAndEmptyQueries() {
        XCTAssertEqual(PrismTranscriptSearch.ranges(in: "Ёлка ёлка", query: "ЁЛКА").count, 2)
        XCTAssertTrue(PrismTranscriptSearch.ranges(in: "текст", query: "   ").isEmpty)
        XCTAssertTrue(PrismTranscriptSearch.matches(in: [message("user", "a")], query: "").isEmpty)
    }

    func testHighlightKeepsTextAndMarksEveryMatch() {
        let text = "Prism помогает prism"
        let ranges = PrismTranscriptSearch.ranges(in: text, query: "prism")
        let highlighted = PrismTranscriptSearch.highlighted(
            text,
            matches: ranges,
            active: ranges.last
        )

        XCTAssertEqual(String(highlighted.characters), text)
        let backgroundRuns = highlighted.runs.filter { $0.backgroundColor != nil }
        XCTAssertEqual(backgroundRuns.count, 2)
    }

    func testExcerptKeepsTheMatchAlignedForMarkdownRows() throws {
        let text = "начало " + String(repeating: "x", count: 80) + " prism конец"
        let range = try XCTUnwrap(PrismTranscriptSearch.ranges(in: text, query: "prism").first)

        let excerpt = try XCTUnwrap(PrismTranscriptSearch.excerpt(text, around: range, context: 10))
        let matched = (excerpt.text as NSString).substring(with: excerpt.range)

        XCTAssertEqual(matched, "prism")
        XCTAssertTrue(excerpt.text.hasPrefix("…"))
        XCTAssertFalse(excerpt.text.contains("\n"))
    }

    func testSearchNavigationWrapsAround() {
        XCTAssertEqual(PrismTranscriptSearch.advancedIndex(0, count: 3, forward: true), 1)
        XCTAssertEqual(PrismTranscriptSearch.advancedIndex(2, count: 3, forward: true), 0)
        XCTAssertEqual(PrismTranscriptSearch.advancedIndex(0, count: 3, forward: false), 2)
        XCTAssertNil(PrismTranscriptSearch.advancedIndex(0, count: 0, forward: true))
    }

    // MARK: - 5. Pinned chats

    func testPinOrderPutsPinnedChatsFirstInPinOrder() {
        let first = Session(title: "Первый", mode: .universal)
        let second = Session(title: "Второй", mode: .universal)
        let third = Session(title: "Третий", mode: .universal)

        let groups = PrismChatPins.partition(
            [first, second, third],
            pinnedKeys: [PrismChatPins.key(for: third), PrismChatPins.key(for: first)]
        )

        XCTAssertEqual(groups.pinned.map(\.id), [third.id, first.id])
        XCTAssertEqual(groups.others.map(\.id), [second.id])
    }

    func testPinsAndRecentFilesPersistAcrossStores() throws {
        let defaults = makeDefaults("PrismWorkspacePreferences")
        let store = PrismWorkspacePreferences(defaults: defaults)
        let chat = Session(title: "Закреплённый", mode: .universal)
        store.togglePin(chat)
        XCTAssertTrue(store.isPinned(chat))

        let directory = try temporaryDirectory()
        let file = directory.appendingPathComponent("план.md")
        try "# План".write(to: file, atomically: true, encoding: .utf8)
        store.recordRecentFile(file)

        let reloaded = PrismWorkspacePreferences(defaults: defaults)
        XCTAssertEqual(reloaded.pinnedChatKeys, [PrismChatPins.key(for: chat)])
        XCTAssertEqual(reloaded.recentFiles.first?.path, file.standardizedFileURL.path)
        XCTAssertEqual(reloaded.recentFiles.first?.kind, .document)

        reloaded.togglePin(chat)
        XCTAssertTrue(reloaded.pinnedChatKeys.isEmpty)
        reloaded.removeRecentFile(path: file.standardizedFileURL.path)
        XCTAssertTrue(reloaded.recentFiles.isEmpty)
    }

    func testPinPruningRemovesChatsThatNoLongerExist() {
        let defaults = makeDefaults("PrismPinPruning")
        let store = PrismWorkspacePreferences(defaults: defaults)
        let alive = Session(title: "Живой", mode: .universal)
        store.setPinned(true, key: PrismChatPins.key(for: alive))
        store.setPinned(true, key: "stored:исчезнувший")
        XCTAssertEqual(store.pinnedChatKeys.count, 2)

        store.prunePins(keeping: [alive])

        XCTAssertEqual(store.pinnedChatKeys, [PrismChatPins.key(for: alive)])
    }

    func testRecentFilesDeduplicateCapAndPruneMissingEntries() throws {
        let directory = try temporaryDirectory()
        var urls: [URL] = []
        for name in ["a.md", "b.png", "c.bin", "d.txt"] {
            let url = directory.appendingPathComponent(name)
            try Data("x".utf8).write(to: url)
            urls.append(url)
        }

        let recorded = PrismRecentFiles.recording(urls, in: [], usedAt: Date(timeIntervalSince1970: 10))
        XCTAssertEqual(recorded.map(\.displayName), ["a.md", "b.png", "d.txt"])
        XCTAssertEqual(recorded.first?.kind, .document)
        XCTAssertEqual(recorded[1].kind, .image)

        let again = PrismRecentFiles.recording([urls[0]], in: recorded)
        XCTAssertEqual(again.first?.displayName, "a.md")
        XCTAssertEqual(again.count, recorded.count, "A repeated file must move to the front, not duplicate")

        var many: [PrismRecentFile] = []
        for index in 0..<10 {
            many.append(PrismRecentFile(
                path: "/tmp/file-\(index).md",
                displayName: "file-\(index).md",
                kind: .document,
                lastUsedAt: Date()
            ))
        }
        let capped = PrismRecentFiles.recording([], in: many)
        XCTAssertEqual(capped.count, 6)

        let pruned = PrismRecentFiles.pruningMissing(many) { $0.hasSuffix("3.md") }
        XCTAssertEqual(pruned.count, 1)
    }

    // MARK: - 6. Appearance and compact mode

    func testAppearanceModeMapsToSwiftUIAndPersists() {
        XCTAssertNil(PrismAppearanceMode.system.colorScheme)
        XCTAssertEqual(PrismAppearanceMode.light.colorScheme, .light)
        XCTAssertEqual(PrismAppearanceMode.dark.colorScheme, .dark)

        let defaults = makeDefaults("PrismAppearanceStore")
        let store = PrismAppearanceStore(defaults: defaults)
        XCTAssertEqual(store.mode, .system, "Theme follows the system until the user chooses another mode")
        store.mode = .light

        XCTAssertEqual(PrismAppearanceStore(defaults: defaults).mode, .light)
    }

    func testPaletteProvidesSeparateLightAndDarkSurfaces() {
        XCTAssertNotEqual(
            PrismThemePalette.background.hex(for: .light),
            PrismThemePalette.background.hex(for: .dark)
        )
        XCTAssertNotEqual(
            PrismThemePalette.text.hex(for: .light),
            PrismThemePalette.text.hex(for: .dark)
        )
        let color = NSColor(prismHex: "#FF8000")
        XCTAssertEqual(color?.redComponent ?? 0, 1, accuracy: 0.01)
        XCTAssertEqual(color?.greenComponent ?? 0, 128.0 / 255.0, accuracy: 0.01)
        XCTAssertEqual(color?.blueComponent ?? 1, 0, accuracy: 0.01)
        XCTAssertNil(NSColor(prismHex: "not-a-color"))
    }

    func testCompactModeUsesSmallerMinimumWindow() {
        XCTAssertLessThan(PrismWindowLayout.compactMinimumSize.width, PrismWindowLayout.standardMinimumSize.width)
        XCTAssertLessThan(PrismWindowLayout.compactMinimumSize.height, PrismWindowLayout.standardMinimumSize.height)
    }

    func testCompactModeResizesARealWindowAndRestoresTheStandardMinimum() {
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1180, height: 760),
            styleMask: [.titled, .resizable],
            backing: .buffered,
            defer: true
        )

        PrismWindowLayout.applyCompact(true, to: window)
        XCTAssertEqual(window.minSize.width, PrismWindowLayout.compactMinimumSize.width)
        XCTAssertEqual(window.minSize.height, PrismWindowLayout.compactMinimumSize.height)
        XCTAssertLessThanOrEqual(window.contentLayoutRect.width, PrismWindowLayout.compactContentSize.width)

        PrismWindowLayout.applyCompact(false, to: window)
        XCTAssertEqual(window.minSize.width, PrismWindowLayout.standardMinimumSize.width)
        XCTAssertEqual(window.minSize.height, PrismWindowLayout.standardMinimumSize.height)
    }

    func testWindowMinimumFollowsTheCompactPreference() {
        XCTAssertEqual(PrismWindowLayout.minimumSize(compact: false), PrismWindowLayout.standardMinimumSize)
        XCTAssertEqual(PrismWindowLayout.minimumSize(compact: true), PrismWindowLayout.compactMinimumSize)
        XCTAssertLessThan(PrismWindowLayout.minimumSize(compact: true).width, 980)
        XCTAssertLessThan(PrismWindowLayout.minimumSize(compact: true).height, 620)
    }

    /// The scene floor used to be hard-coded at 980×620, and SwiftUI's
    /// `.contentMinSize` resizability turned it into the window minimum, so ⇧⌘C
    /// resized nothing. The floor now has to be the compact size.
    func testLaunchFloorAllowsTheCompactWindow() {
        XCTAssertEqual(PrismWindowLayout.launchMinimumSize, PrismWindowLayout.compactMinimumSize)
        XCTAssertLessThanOrEqual(
            PrismWindowLayout.launchMinimumSize.width,
            PrismWindowLayout.compactContentSize.width
        )
        XCTAssertLessThanOrEqual(
            PrismWindowLayout.launchMinimumSize.height,
            PrismWindowLayout.compactContentSize.height
        )
    }

    /// A window SwiftUI had floored at the standard size must reach the compact
    /// floor after ⇧⌘C; `minSize` is the value the window manager enforces.
    func testCompactModeLowersTheFloorOfAStandardWindow() {
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1180, height: 760),
            styleMask: [.titled, .resizable],
            backing: .buffered,
            defer: true
        )
        // Simulate the state SwiftUI leaves behind for a non-compact window.
        window.contentMinSize = PrismWindowLayout.standardMinimumSize
        window.minSize = PrismWindowLayout.standardMinimumSize
        XCTAssertGreaterThan(window.minSize.width, PrismWindowLayout.compactMinimumSize.width)

        PrismWindowLayout.applyCompact(true, to: window)
        XCTAssertLessThan(window.minSize.width, 980, "The compact floor must drop below the standard one")
        XCTAssertLessThanOrEqual(window.contentLayoutRect.width, PrismWindowLayout.compactContentSize.width)

        PrismWindowLayout.applyCompact(false, to: window)
        XCTAssertEqual(window.minSize, PrismWindowLayout.standardMinimumSize)
    }

    func testSceneDoesNotHardCodeTheStandardWindowMinimum() throws {
        let source = try String(
            contentsOf: packageSourceDirectory.appendingPathComponent("App.swift"),
            encoding: .utf8
        )
        XCTAssertFalse(
            source.contains(".frame(minWidth: 980"),
            "A hard-coded 980-wide root frame keeps the window at the standard minimum and disables compact mode"
        )
        XCTAssertTrue(source.contains("PrismWindowLayout.launchMinimumSize"))
    }

    // MARK: - 6b. The shared palette drives every surface

    func testPaletteResolvesLightAndDarkTonesForTheSameEntry() throws {
        let lightSurface = try resolvedComponents(PrismThemePalette.surface, .aqua)
        let darkSurface = try resolvedComponents(PrismThemePalette.surface, .darkAqua)
        XCTAssertGreaterThan(brightness(lightSurface), 0.9, "The light card must be near-white")
        XCTAssertLessThan(brightness(darkSurface), 0.3, "The dark card must stay near-black")

        let lightText = try resolvedComponents(PrismThemePalette.text, .aqua)
        let darkText = try resolvedComponents(PrismThemePalette.text, .darkAqua)
        XCTAssertLessThan(brightness(lightText), 0.3, "Light mode needs dark text")
        XCTAssertGreaterThan(brightness(darkText), 0.8, "Dark mode needs light text")

        // Status copy has to stay readable on both cards.
        XCTAssertLessThan(
            brightness(try resolvedComponents(PrismThemePalette.success, .aqua)),
            0.7,
            "The light tone of the success colour must be darker than the dark tone"
        )
        XCTAssertGreaterThan(brightness(try resolvedComponents(PrismThemePalette.success, .darkAqua)), 0.5)
    }

    func testOnboardingAndProviderSetupUseTheSharedPalette() throws {
        let files = ["PrismOnboarding.swift", "PrismProviderSetup.swift"]
        for file in files {
            let source = try String(
                contentsOf: packageSourceDirectory.appendingPathComponent(file),
                encoding: .utf8
            )
            XCTAssertTrue(source.contains("PrismThemePalette"), "\(file) must paint from the shared palette")
            XCTAssertFalse(source.contains("Color(red:"), "\(file) still has a hard-coded RGB colour")
            XCTAssertFalse(source.contains("Color.white"), "\(file) still has a hard-coded white chrome colour")
        }
    }

    private var packageSourceDirectory: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/PrismMacOS", isDirectory: true)
    }

    private func resolvedComponents(
        _ entry: PrismPaletteEntry,
        _ appearanceName: NSAppearance.Name
    ) throws -> (red: CGFloat, green: CGFloat, blue: CGFloat) {
        let dynamic = PrismThemePalette.resolution(entry)
        var resolved: NSColor?
        try XCTUnwrap(NSAppearance(named: appearanceName)).performAsCurrentDrawingAppearance {
            resolved = dynamic.usingColorSpace(.sRGB)
        }
        let color = try XCTUnwrap(resolved, "Could not resolve \(entry.hex(for: .light)) for \(appearanceName.rawValue)")
        return (color.redComponent, color.greenComponent, color.blueComponent)
    }

    private func brightness(_ components: (red: CGFloat, green: CGFloat, blue: CGFloat)) -> CGFloat {
        (components.red * 0.299 + components.green * 0.587 + components.blue * 0.114)
    }

    func testPinKeyPrefersTheStoredSessionIdentifier() {
        let stored = Session(title: "Сохранённый", mode: .universal, storedID: "stored-42")
        let draft = Session(title: "Черновик", mode: .universal)

        XCTAssertEqual(PrismChatPins.key(for: stored), "stored:stored-42")
        XCTAssertEqual(PrismChatPins.key(for: draft), "local:\(draft.id.uuidString)")
    }

    // MARK: - 7. Global shortcut

    func testHotKeySpecRendersModifierGlyphsAndPersists() {
        XCTAssertEqual(PrismGlobalHotKeySpec.optionCommandP.displayText, "⌥⌘P")
        XCTAssertEqual(PrismGlobalHotKeySpec.controlOptionCommandP.displayText, "⌃⌥⌘P")

        let defaults = makeDefaults("PrismHotKeySpec")
        let store = PrismWorkspacePreferences(defaults: defaults)
        XCTAssertTrue(store.isGlobalHotKeyEnabled)
        XCTAssertEqual(store.hotKeySpec, .optionCommandP)
        store.hotKeySpec = .optionCommandK
        store.isGlobalHotKeyEnabled = false

        let reloaded = PrismWorkspacePreferences(defaults: defaults)
        XCTAssertEqual(reloaded.hotKeySpec, .optionCommandK)
        XCTAssertFalse(reloaded.isGlobalHotKeyEnabled)
    }

    // MARK: - 8. Update banner receiver

    func testUpdateNoticeIsShownUntilPostponedAndNewerVersionsReturn() {
        let defaults = makeDefaults("PrismUpdateCenter")
        let center = PrismUpdateCenter(defaults: defaults)
        XCTAssertFalse(center.isVisible)

        center.present(
            version: "0.1.5.1",
            build: "179",
            notes: "Новые функции интерфейса",
            downloadURL: URL(string: "https://example.com/prism")
        )
        XCTAssertTrue(center.isVisible)
        XCTAssertEqual(center.visibleNotice?.displayVersion, "0.1.5.1 (179)")

        center.dismissCurrent()
        XCTAssertFalse(center.isVisible)

        let restored = PrismUpdateCenter(defaults: defaults)
        restored.present(version: "0.1.5.1", build: "179")
        XCTAssertFalse(restored.isVisible, "A postponed version must not return on the next launch")

        restored.present(version: "0.1.6", build: "180")
        XCTAssertTrue(restored.isVisible)
        XCTAssertEqual(restored.visibleNotice?.displayVersion, "0.1.6 (180)")
    }

    // MARK: - 9. Exports

    func testDOCXExportIsAValidZipPackage() throws {
        let paragraphs = PrismResponseExport.paragraphs(
            chatTitle: "Тестовый чат",
            message: message("assistant", "Ответ <b> & «текст»"),
            language: .russian,
            exportedAt: Date(timeIntervalSince1970: 1_700_000_000)
        )
        let data = PrismDOCXExporter.data(
            title: "Тестовый чат",
            paragraphs: paragraphs,
            createdAt: Date(timeIntervalSince1970: 1_700_000_000)
        )

        XCTAssertTrue(data.starts(with: Data([0x50, 0x4B, 0x03, 0x04])))
        XCTAssertNotNil(data.range(of: Data("word/document.xml".utf8)))
        XCTAssertNotNil(data.range(of: Data("&lt;b&gt; &amp;".utf8)))

        let url = try temporaryDirectory().appendingPathComponent("answer.docx")
        try data.write(to: url)
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/unzip")
        process.arguments = ["-t", url.path]
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        try process.run()
        process.waitUntilExit()
        XCTAssertEqual(process.terminationStatus, 0, "unzip must accept the generated DOCX package")
    }

    func testPDFExportCarriesTheAnswerTextAndPaginates() throws {
        let longAnswer = (0..<120).map { "Строка ответа номер \($0)" }.joined(separator: "\n")
        let paragraphs = PrismResponseExport.paragraphs(
            chatTitle: "Экспорт",
            message: message("assistant", longAnswer),
            language: .russian
        )

        let data = PrismPDFExporter.data(title: "Экспорт", paragraphs: paragraphs)
        XCTAssertTrue(data.starts(with: Data("%PDF".utf8)))

        let document = try XCTUnwrap(PDFDocument(data: data))
        XCTAssertGreaterThan(document.pageCount, 1, "A long answer must span more than one page")
        let text = try XCTUnwrap(document.string)
        XCTAssertTrue(text.contains("Строка ответа номер 0"))
        XCTAssertTrue(text.contains("Строка ответа номер 119"))
    }

    func testExportFileNameIsSafeForEveryFormat() {
        let name = PrismResponseExport.suggestedFileName(
            chatTitle: "Чат: тест/2026?",
            format: .docx
        )
        XCTAssertTrue(name.hasSuffix(".docx"))
        XCTAssertFalse(name.contains("/"))
        XCTAssertFalse(name.contains(":"))
    }

    // MARK: - 10. Drag and drop resolution

    func testDroppedFolderExpandsSupportedFilesWithinDepthLimit() throws {
        let root = try temporaryDirectory()
        try Data("md".utf8).write(to: root.appendingPathComponent("notes.md"))
        try Data("png".utf8).write(to: root.appendingPathComponent("photo.png"))
        try Data("bin".utf8).write(to: root.appendingPathComponent("skip.bin"))
        let nested = root.appendingPathComponent("nested", isDirectory: true)
        try FileManager.default.createDirectory(at: nested, withIntermediateDirectories: true)
        try Data("swift".utf8).write(to: nested.appendingPathComponent("code.swift"))
        let deeper = nested.appendingPathComponent("deeper", isDirectory: true)
        try FileManager.default.createDirectory(at: deeper, withIntermediateDirectories: true)
        try Data("md".utf8).write(to: deeper.appendingPathComponent("blocked.md"))

        let result = PrismFileDropResolver.resolve([root])

        XCTAssertEqual(
            result.accepted.map(\.lastPathComponent).sorted(),
            ["code.swift", "notes.md", "photo.png"]
        )
        XCTAssertGreaterThanOrEqual(result.rejectedCount, 1)
        XCTAssertTrue(result.wasTruncated)
    }

    func testDropLimitStopsAtTheComposerCap() throws {
        let root = try temporaryDirectory()
        for index in 0..<12 {
            try Data("x".utf8).write(to: root.appendingPathComponent("file-\(index).md"))
        }

        let result = PrismFileDropResolver.resolve([root], limit: 5)

        XCTAssertEqual(result.accepted.count, 5)
        XCTAssertEqual(result.rejectedCount, 7)
    }

    func testDropOfUnsupportedFilesOnlyReportsRejections() throws {
        let root = try temporaryDirectory()
        let binary = root.appendingPathComponent("data.bin")
        try Data([0x00, 0x01]).write(to: binary)

        let result = PrismFileDropResolver.resolve([binary])
        XCTAssertTrue(result.isEmpty)
        XCTAssertEqual(result.rejectedCount, 1)
    }

    // MARK: - 11. Clipboard image

    func testClipboardImageIsReencodedAsPNGAndStoredAsAnAttachment() throws {
        let image = NSImage(size: NSSize(width: 6, height: 6))
        image.lockFocus()
        NSColor.systemRed.setFill()
        NSRect(x: 0, y: 0, width: 6, height: 6).fill()
        image.unlockFocus()

        let png = try XCTUnwrap(PrismPasteboardImage.pngData(from: image))
        XCTAssertTrue(png.starts(with: [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]))

        let directory = try temporaryDirectory()
        let url = try PrismPasteboardImage.write(
            png,
            in: directory,
            now: Date(timeIntervalSince1970: 1_700_000_000),
            suffix: "-test"
        )
        XCTAssertTrue(FileManager.default.fileExists(atPath: url.path))
        XCTAssertEqual(url.pathExtension, "png")
        XCTAssertTrue(url.lastPathComponent.hasPrefix("pasted-"))

        let pasteboard = NSPasteboard(name: NSPasteboard.Name("PrismUITests-\(UUID().uuidString)"))
        pasteboard.clearContents()
        XCTAssertTrue(pasteboard.setData(png, forType: .png))
        XCTAssertEqual(PrismPasteboardImage.pngData(from: pasteboard), png)
    }

    // MARK: - 12. Main window renders with the new UI layer

    func testMainWindowRendersWithPinsSearchAndBannersWired() throws {
        let defaults = makeDefaults("PrismMainWindowRender")
        let service = PrismCoreServiceClient { _ in [:] }
        let model = PrismAppModel(service: service, preferences: defaults)

        let hosting = NSHostingView(rootView: ContentView(model: model))
        hosting.frame = NSRect(x: 0, y: 0, width: 980, height: 620)
        hosting.layoutSubtreeIfNeeded()

        XCTAssertGreaterThan(hosting.bounds.width, 0)
        XCTAssertGreaterThan(hosting.bounds.height, 0)
    }
}
