import AppKit
import XCTest
@testable import PrismMacOS

/// Pasting an image from the clipboard used to create nothing: `onPasteCommand`
/// on the composer's `TextEditor` never ran because the field editor consumed ⌘V
/// first. These tests cover the reading/cache/payload chain and the key-monitor
/// decision that replaces it.
@MainActor
final class ComposerPasteTests: XCTestCase {
    private var pasteboard: NSPasteboard!
    private var cacheDirectory: URL!
    private var model: PrismAppModel!
    private var store: PrismComposerDraftStore!
    private var router: PrismComposerPasteRouter!

    override func setUp() async throws {
        try await super.setUp()
        pasteboard = NSPasteboard(name: NSPasteboard.Name("PrismPasteTests-" + UUID().uuidString))
        pasteboard.clearContents()
        cacheDirectory = FileManager.default.temporaryDirectory
            .appendingPathComponent("PrismPasteTests-" + UUID().uuidString, isDirectory: true)
        let suite = "PrismPasteTests-" + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        model = PrismAppModel(
            service: PrismCoreServiceClient { _ in ["modes": [["mode_id": "universal", "capabilities": ["file_read"]]]] },
            preferences: defaults,
            isUIPreview: true
        )
        store = PrismComposerDraftStore()
        router = PrismComposerPasteRouter()
        router.register(model: model)
        router.register(store: store)
    }

    override func tearDown() async throws {
        if let cacheDirectory {
            try? FileManager.default.removeItem(at: cacheDirectory)
        }
        pasteboard?.releaseGlobally()
        try await super.tearDown()
    }

    // MARK: - Fixtures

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

    private func tiffData() throws -> Data {
        let representation = try bitmap()
        let image = NSImage(size: NSSize(width: 4, height: 4))
        image.addRepresentation(representation)
        return try XCTUnwrap(image.tiffRepresentation)
    }

    private func jpegData() throws -> Data {
        try XCTUnwrap(bitmap().representation(using: .jpeg, properties: [.compressionFactor: 0.7]))
    }

    private func keyEvent(_ characters: String, modifiers: NSEvent.ModifierFlags) throws -> NSEvent {
        // The router decides on the physical key, so the fixture must carry the
        // real hardware code for the character it simulates (C is 8, V is 9).
        let keyCode: UInt16
        switch characters.lowercased() {
        case "v": keyCode = 9
        case "c": keyCode = 8
        default: keyCode = 0
        }
        return try XCTUnwrap(NSEvent.keyEvent(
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

    // MARK: - Reading the pasteboard

    func testPNGIsReadDirectly() throws {
        let data = try pngData()
        XCTAssertTrue(pasteboard.setData(data, forType: .png))

        XCTAssertEqual(PrismPasteboardImage.pngData(from: pasteboard), data)
        XCTAssertTrue(PrismPasteboardImage.hasImage(pasteboard))
    }

    func testTIFFIsConvertedToPNG() throws {
        XCTAssertTrue(pasteboard.setData(try tiffData(), forType: .tiff))

        let converted = try XCTUnwrap(PrismPasteboardImage.pngData(from: pasteboard))
        XCTAssertTrue(converted.starts(with: [0x89, 0x50, 0x4E, 0x47]))
        XCTAssertGreaterThan(converted.count, 0)
    }

    func testJPEGIsConvertedToPNG() throws {
        let type = NSPasteboard.PasteboardType("public.jpeg")
        XCTAssertTrue(pasteboard.setData(try jpegData(), forType: type))

        let converted = try XCTUnwrap(PrismPasteboardImage.pngData(from: pasteboard))
        XCTAssertTrue(converted.starts(with: [0x89, 0x50, 0x4E, 0x47]))
    }

    func testPlainTextPasteboardHasNoImage() {
        XCTAssertTrue(pasteboard.setString("просто текст", forType: .string))
        XCTAssertNil(PrismPasteboardImage.pngData(from: pasteboard))
        XCTAssertFalse(PrismPasteboardImage.hasImage(pasteboard))
    }

    // MARK: - Cache and request payload

    func testPastedImageIsCachedAndBecomesARequestAttachment() throws {
        XCTAssertTrue(pasteboard.setData(try pngData(), forType: .png))

        let outcome = router.attachImage(from: pasteboard, directory: cacheDirectory)
        guard case .attached(let url) = outcome else {
            return XCTFail("expected an attachment, got \(outcome)")
        }
        XCTAssertTrue(FileManager.default.fileExists(atPath: url.path))
        XCTAssertEqual(url.deletingLastPathComponent().standardizedFileURL, cacheDirectory.standardizedFileURL)
        XCTAssertEqual(url.pathExtension, "png")

        let items = store.items(for: model.selectedSessionID)
        XCTAssertEqual(items.count, 1)
        XCTAssertEqual(items.first?.url, url)

        let submission = try store.prepareSubmission(for: model.selectedSessionID)
        XCTAssertEqual(submission.payloads.count, 1)
        let payload = try XCTUnwrap(submission.payloads.first)
        XCTAssertEqual(payload.mimeType, "image/png")
        XCTAssertEqual(payload.rpcParameters["filename"], url.lastPathComponent)
        let decoded = try XCTUnwrap(Data(base64Encoded: payload.dataBase64))
        XCTAssertTrue(decoded.starts(with: [0x89, 0x50, 0x4E, 0x47]))
    }

    func testTIFFPasteEndsUpAsAPNGAttachment() throws {
        XCTAssertTrue(pasteboard.setData(try tiffData(), forType: .tiff))

        let outcome = router.attachImage(from: pasteboard, directory: cacheDirectory)
        guard case .attached(let url) = outcome else {
            return XCTFail("expected an attachment, got \(outcome)")
        }
        let data = try Data(contentsOf: url)
        XCTAssertTrue(data.starts(with: [0x89, 0x50, 0x4E, 0x47]))
    }

    func testTextPasteIsNotAnAttachment() {
        XCTAssertTrue(pasteboard.setString("hello", forType: .string))
        XCTAssertEqual(router.attachImage(from: pasteboard, directory: cacheDirectory), .noImage)
        XCTAssertTrue(store.items(for: model.selectedSessionID).isEmpty)
    }

    func testTwoPastesCreateTwoDistinctCachedFiles() throws {
        XCTAssertTrue(pasteboard.setData(try pngData(), forType: .png))
        let now = Date(timeIntervalSince1970: 1_700_000_000)
        guard case .attached(let first) = router.attachImage(from: pasteboard, directory: cacheDirectory, now: now) else {
            return XCTFail("first paste must attach")
        }
        guard case .attached(let second) = router.attachImage(from: pasteboard, directory: cacheDirectory, now: now) else {
            return XCTFail("second paste must attach")
        }

        // Every paste gets its own file, so the same bitmap twice is two chips.
        XCTAssertNotEqual(first, second)
        XCTAssertEqual(store.items(for: model.selectedSessionID).count, 2)
    }

    // MARK: - ⌘V interception

    func testCommandVWithAnImageIsClaimedByTheComposer() throws {
        XCTAssertTrue(pasteboard.setData(try pngData(), forType: .png))
        let event = try keyEvent("v", modifiers: .command)

        XCTAssertTrue(router.shouldIntercept(event, pasteboard: pasteboard))
    }

    func testCommandVWithTextKeepsTheStandardPaste() throws {
        XCTAssertTrue(pasteboard.setString("текст", forType: .string))
        let event = try keyEvent("v", modifiers: .command)

        XCTAssertFalse(router.shouldIntercept(event, pasteboard: pasteboard))
    }

    func testPlainVAndOtherShortcutsAreNotClaimed() throws {
        XCTAssertTrue(pasteboard.setData(try pngData(), forType: .png))
        XCTAssertFalse(router.shouldIntercept(try keyEvent("v", modifiers: []), pasteboard: pasteboard))
        XCTAssertFalse(router.shouldIntercept(try keyEvent("c", modifiers: .command), pasteboard: pasteboard))
        XCTAssertFalse(router.shouldIntercept(try keyEvent("v", modifiers: [.command, .option]), pasteboard: pasteboard))
    }

    func testTheMonitorStaysOutOfTheWayWhileSettingsAreOpen() throws {
        XCTAssertTrue(pasteboard.setData(try pngData(), forType: .png))
        let event = try keyEvent("v", modifiers: .command)

        model.activeOverlay = .settings
        XCTAssertFalse(router.shouldIntercept(event, pasteboard: pasteboard))

        model.activeOverlay = nil
        XCTAssertTrue(router.shouldIntercept(event, pasteboard: pasteboard))
    }

    func testPasteOutsideTheWorkspaceDoesNothing() {
        model.destination = .settings
        XCTAssertTrue(pasteboard.setData((try? pngData()) ?? Data(), forType: .png))

        XCTAssertEqual(router.attachImage(from: pasteboard, directory: cacheDirectory), .composerUnavailable)
        XCTAssertTrue(store.items(for: model.selectedSessionID).isEmpty)
    }
}
