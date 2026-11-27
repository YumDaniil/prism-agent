import Foundation
import UniformTypeIdentifiers
import XCTest
@testable import PrismMacOS

final class ComposerAttachmentsTests: XCTestCase {
    func testAddingSelectedFilesAndCancellingPickerPreservesSelection() throws {
        let fixtureDirectory = try makeFixtureDirectory(prefix: "composer-attachment-fixture")
        defer { try? FileManager.default.removeItem(at: fixtureDirectory) }

        let imageURL = fixtureDirectory.appendingPathComponent("fixture.png")
        let documentURL = fixtureDirectory.appendingPathComponent("fixture.pdf")
        try Data("safe image fixture".utf8).write(to: imageURL)
        try Data("safe document fixture".utf8).write(to: documentURL)

        var attachments = ComposerAttachmentCollection()
        attachments.add(fileURLs: [imageURL, documentURL])
        let selectedItems = attachments.items

        attachments.add(fileURLs: nil)
        attachments.add(fileURLs: [])

        XCTAssertEqual(attachments.items.map(\.url), [imageURL, documentURL])
        XCTAssertEqual(attachments.items, selectedItems)
    }

    func testRemovingAnAttachmentKeepsOtherSelectedFiles() throws {
        let fixtureDirectory = try makeFixtureDirectory(prefix: "composer-attachment-removal")
        defer { try? FileManager.default.removeItem(at: fixtureDirectory) }

        let firstURL = fixtureDirectory.appendingPathComponent("first.txt")
        let secondURL = fixtureDirectory.appendingPathComponent("second.pdf")
        try Data("first safe fixture".utf8).write(to: firstURL)
        try Data("second safe fixture".utf8).write(to: secondURL)

        var attachments = ComposerAttachmentCollection()
        attachments.add(fileURLs: [firstURL, secondURL])
        let removedID = try XCTUnwrap(attachments.items.first?.id)

        attachments.remove(id: removedID)

        XCTAssertEqual(attachments.items.map(\.url), [secondURL])
    }

    func testPickerCategoriesUseDistinctImageVideoAndDocumentFilters() {
        let mediaTypes = ComposerAttachmentKind.photoOrVideo.allowedContentTypes
        let documentTypes = ComposerAttachmentKind.document.allowedContentTypes

        XCTAssertTrue(mediaTypes.contains(where: { UTType.png.conforms(to: $0) || UTType.jpeg.conforms(to: $0) }))
        XCTAssertFalse(mediaTypes.contains(where: { UTType.movie.conforms(to: $0) || UTType.video.conforms(to: $0) }))
        XCTAssertFalse(documentTypes.contains(where: { UTType.pdf.conforms(to: $0) }))
        XCTAssertTrue(documentTypes.contains(where: { UTType.plainText.conforms(to: $0) }))
        XCTAssertFalse(documentTypes.contains(where: { UTType.image.conforms(to: $0) }))
        XCTAssertFalse(documentTypes.contains(where: { UTType.movie.conforms(to: $0) }))
    }

    func testSelectedImageAndTextFilesBecomeInlinePayloads() throws {
        let fixtureDirectory = try makeFixtureDirectory(prefix: "attachment-payload")
        defer { try? FileManager.default.removeItem(at: fixtureDirectory) }

        let imageURL = fixtureDirectory.appendingPathComponent("fixture.png")
        let textURL = fixtureDirectory.appendingPathComponent("fixture.md")
        let imageBytes = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x01, 0x02])
        let textBytes = Data("# fixture\nactual document contents".utf8)
        try imageBytes.write(to: imageURL)
        try textBytes.write(to: textURL)

        var attachments = ComposerAttachmentCollection()
        attachments.add(fileURLs: [imageURL, textURL])
        let payloads = try attachments.makeProviderPayloads()

        XCTAssertEqual(payloads.map(\.filename), ["fixture.png", "fixture.md"])
        XCTAssertEqual(payloads.map(\.mimeType), ["image/png", "text/plain"])
        XCTAssertEqual(payloads.map { Data(base64Encoded: $0.dataBase64) }, [imageBytes, textBytes])
    }

    func testAttachmentErrorsAndComposerStringsHaveChineseTranslations() {
        let errors: [ComposerAttachmentError] = [
            .tooManyFiles,
            .imageTooLarge,
            .textTooLarge,
            .totalTooLarge,
            .unsupportedFormat,
            .invalidData,
            .invalidFilename,
            .unreadableFile
        ]
        for error in errors {
            XCTAssertFalse(
                error.localizedMessage(in: .chinese).hasPrefix("⟦ZH missing⟧"),
                "Missing Chinese translation for \\(error)"
            )
        }

        let composerStrings = [
            "Image",
            "Choose images",
            "Files are ready to send with your message.",
            "Send the message with selected attachments",
            "Could not prepare attachments. The request was not sent."
        ]
        for english in composerStrings {
            XCTAssertFalse(
                AppLanguage.chinese.localized(russian: "", english: english).hasPrefix("⟦ZH missing⟧"),
                "Missing Chinese translation for \\(english)"
            )
        }
    }

    func testUnsupportedPDFIsRejectedBeforeSubmission() throws {
        let fixtureDirectory = try makeFixtureDirectory(prefix: "attachment-unsupported")
        defer { try? FileManager.default.removeItem(at: fixtureDirectory) }

        let pdfURL = fixtureDirectory.appendingPathComponent("fixture.pdf")
        try Data("%PDF-1.7 unsupported fixture".utf8).write(to: pdfURL)
        var attachments = ComposerAttachmentCollection()
        attachments.add(fileURLs: [pdfURL])
        var rpcCalls = 0

        XCTAssertThrowsError(try attachments.submitProviderPayloads { _ in rpcCalls += 1 }) {
            XCTAssertEqual($0 as? ComposerAttachmentError, .unsupportedFormat)
        }
        XCTAssertEqual(rpcCalls, 0)
    }

    func testOversizedImageIsRejectedBeforeSubmission() throws {
        let fixtureDirectory = try makeFixtureDirectory(prefix: "attachment-oversize")
        defer { try? FileManager.default.removeItem(at: fixtureDirectory) }

        let imageURL = fixtureDirectory.appendingPathComponent("oversized.png")
        try makeSparseFile(
            at: imageURL,
            size: 8 * 1024 * 1024 + 1,
            prefix: Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        )
        var attachments = ComposerAttachmentCollection()
        attachments.add(fileURLs: [imageURL])
        var rpcCalls = 0

        XCTAssertThrowsError(try attachments.submitProviderPayloads { _ in rpcCalls += 1 }) {
            XCTAssertEqual($0 as? ComposerAttachmentError, .imageTooLarge)
        }
        XCTAssertEqual(rpcCalls, 0)
    }

    func testTextDocumentLimitIsEnforced() throws {
        let fixtureDirectory = try makeFixtureDirectory(prefix: "attachment-text-oversize")
        defer { try? FileManager.default.removeItem(at: fixtureDirectory) }

        let textURL = fixtureDirectory.appendingPathComponent("oversized.txt")
        try makeSparseFile(at: textURL, size: 2 * 1024 * 1024 + 1, prefix: Data("text".utf8))
        var attachments = ComposerAttachmentCollection()
        attachments.add(fileURLs: [textURL])

        XCTAssertThrowsError(try attachments.makeProviderPayloads()) {
            XCTAssertEqual($0 as? ComposerAttachmentError, .textTooLarge)
        }
    }

    func testTotalAttachmentLimitIsEnforcedBeforeSubmission() throws {
        let fixtureDirectory = try makeFixtureDirectory(prefix: "attachment-total-oversize")
        defer { try? FileManager.default.removeItem(at: fixtureDirectory) }

        let pngHeader = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        let urls = try (1...3).map { index -> URL in
            let url = fixtureDirectory.appendingPathComponent("image-\(index).png")
            try makeSparseFile(at: url, size: 7 * 1024 * 1024, prefix: pngHeader)
            return url
        }
        var attachments = ComposerAttachmentCollection()
        attachments.add(fileURLs: urls)
        var rpcCalls = 0

        XCTAssertThrowsError(try attachments.submitProviderPayloads { _ in rpcCalls += 1 }) {
            XCTAssertEqual($0 as? ComposerAttachmentError, .totalTooLarge)
        }
        XCTAssertEqual(rpcCalls, 0)
    }

    func testMaximumFileCountIsEnforced() throws {
        let fixtureDirectory = try makeFixtureDirectory(prefix: "attachment-file-count")
        defer { try? FileManager.default.removeItem(at: fixtureDirectory) }

        let urls = try (0...ComposerAttachmentLimits.maxFiles).map { index -> URL in
            let url = fixtureDirectory.appendingPathComponent("file-\(index).txt")
            try Data("fixture".utf8).write(to: url)
            return url
        }
        var attachments = ComposerAttachmentCollection()
        attachments.add(fileURLs: urls)

        XCTAssertThrowsError(try attachments.makeProviderPayloads()) {
            XCTAssertEqual($0 as? ComposerAttachmentError, .tooManyFiles)
        }
    }

    func testComposerAttachmentContentsReachExecuteRPCAcrossSubmissionTask() async throws {
        let fixtureDirectory = try makeFixtureDirectory(prefix: "attachment-rpc")
        defer { try? FileManager.default.removeItem(at: fixtureDirectory) }

        let imageURL = fixtureDirectory.appendingPathComponent("rpc.png")
        let textURL = fixtureDirectory.appendingPathComponent("rpc.txt")
        let imageBytes = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0x03])
        let textBytes = Data("real text bytes — вложение".utf8)
        try imageBytes.write(to: imageURL)
        try textBytes.write(to: textURL)
        var collection = ComposerAttachmentCollection()
        collection.add(fileURLs: [imageURL, textURL])
        let recorder = AttachmentRPCRecorder()
        let service = PrismCoreServiceClient { request in
            recorder.record(request)
            return ["final_answer": "ok", "status": "success"]
        }
        var submissionTask: Task<PrismCoreResult, Error>?

        try collection.submitProviderPayloads { payloads in
            ComposerAttachmentExecutionContext.$payloads.withValue(payloads) {
                submissionTask = Task {
                    try await service.execute(
                        "Inspect these files",
                        mode: .universal,
                        storedSessionID: "stored-session",
                        runtimeSessionID: "runtime-session",
                        executionID: "execution-1",
                        capabilities: [],
                        workspaceRoot: nil,
                        modelSelection: nil,
                        generationSettings: PrismGenerationSettings(),
                        onDelta: { _ in },
                        onApproval: { _ in PrismApprovalDecision(choice: .deny) },
                        onApprovalCancelled: { _, _ in }
                    )
                }
            }
        }
        let result = try await XCTUnwrap(submissionTask).value

        XCTAssertEqual(result.answer, "ok")
        XCTAssertEqual(recorder.method, "prism.execute")
        let requestParams = try XCTUnwrap(recorder.params)
        XCTAssertEqual(requestParams["input"] as? String, "Inspect these files")
        let attachmentParams = try XCTUnwrap(requestParams["attachments"] as? [[String: String]])
        XCTAssertEqual(attachmentParams.count, 2)
        XCTAssertEqual(attachmentParams.map { $0["filename"] }, ["rpc.png", "rpc.txt"])
        XCTAssertEqual(attachmentParams.map { $0["mime_type"] }, ["image/png", "text/plain"])
        XCTAssertEqual(attachmentParams.map { Data(base64Encoded: $0["data_base64"] ?? "") }, [imageBytes, textBytes])
    }

    func testExecuteWithoutAttachmentsKeepsTheExistingRequestShape() async throws {
        let recorder = AttachmentRPCRecorder()
        let service = PrismCoreServiceClient { request in
            recorder.record(request)
            return ["final_answer": "ok", "status": "success"]
        }

        _ = try await service.execute(
            "Plain message",
            mode: .universal,
            storedSessionID: "stored-session",
            runtimeSessionID: "runtime-session",
            executionID: "execution-2",
            capabilities: [],
            workspaceRoot: nil,
            modelSelection: nil,
            generationSettings: PrismGenerationSettings(),
            onDelta: { _ in },
            onApproval: { _ in PrismApprovalDecision(choice: .deny) },
            onApprovalCancelled: { _, _ in }
        )

        let requestParams = try XCTUnwrap(recorder.params)
        XCTAssertEqual(requestParams["input"] as? String, "Plain message")
        XCTAssertNil(requestParams["attachments"])
    }

    @MainActor
    func testUnsubmittedAttachmentIsNotSentToAnotherChatAfterSelectionChanges() async throws {
        let fixtureDirectory = try makeFixtureDirectory(prefix: "attachment-draft-chat-switch")
        defer { try? FileManager.default.removeItem(at: fixtureDirectory) }
        let fileURL = fixtureDirectory.appendingPathComponent("chat-a-draft.txt")
        try Data("draft belongs to chat A".utf8).write(to: fileURL)

        let suiteName = "PrismAttachmentDraftChatSwitch-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let recorder = AttachmentRetryRPCRecorder()
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.create":
                let sessionID = UUID().uuidString
                return ["session_id": "runtime-\(sessionID)", "stored_session_id": "stored-\(sessionID)"]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": [String]()]]]
            case "prism.execute":
                _ = recorder.record(request.params["attachments"] as? [[String: String]] ?? [])
                return ["status": "success", "final_answer": "Request completed"]
            case "session.history":
                return ["messages": []]
            case "prism.usage.snapshot":
                return [
                    "source": "local_runtime", "scope": "session", "available": false,
                    "model": "", "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                    "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
                ]
            default:
                throw PrismCoreServiceError.transport("Unexpected draft chat-switch fixture RPC: \\(request.method)")
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        let chatAID = model.selectedSessionID
        var drafts = ComposerAttachmentDrafts()
        drafts.add(fileURLs: [fileURL], to: chatAID)
        let preparedSubmission = try drafts.prepareSubmission(for: chatAID)
        XCTAssertEqual(preparedSubmission.payloads.map(\.filename), ["chat-a-draft.txt"])

        // The composer has prepared A's payload, then selection changes before the queued send runs.
        model.sendText = "draft for chat A"
        model.newChatInNewTab()
        let chatBID = model.selectedSessionID
        XCTAssertNotEqual(chatAID, chatBID)
        XCTAssertTrue(drafts.items(for: chatBID).isEmpty)
        model.sendText = "A message for chat B"
        let sentToB = drafts.submit(preparedSubmission, ifSelected: model.selectedSessionID) { payloads in
            ComposerAttachmentExecutionContext.$payloads.withValue(payloads) { model.submit() }
            return true
        }

        XCTAssertFalse(sentToB)
        XCTAssertTrue(recorder.executions().isEmpty, "A prepared draft must not be submitted to chat B")
        XCTAssertEqual(drafts.items(for: chatAID).map(\.url), [fileURL])
        XCTAssertTrue(drafts.items(for: chatBID).isEmpty)

        model.selectSession(id: chatAID)
        model.sendText = "Inspect chat A's attachment"
        let sentToA = drafts.submit(preparedSubmission, ifSelected: model.selectedSessionID) { payloads in
            guard model.canSubmit else { return false }
            ComposerAttachmentExecutionContext.$payloads.withValue(payloads) { model.submit() }
            return true
        }
        XCTAssertTrue(sentToA)
        for _ in 0..<1_000 where model.isSending {
            try? await Task.sleep(nanoseconds: 1_000_000)
        }

        XCTAssertEqual(model.resultStatus, .success)
        XCTAssertEqual(recorder.executions(), [preparedSubmission.payloads.map(\.rpcParameters)])
        XCTAssertTrue(drafts.items(for: chatAID).isEmpty)
        XCTAssertTrue(drafts.items(for: chatBID).isEmpty)
    }

    func testRemovingAttachmentOnlyChangesTheChatDraftItBelongsTo() throws {
        let fixtureDirectory = try makeFixtureDirectory(prefix: "attachment-draft-remove-chat")
        defer { try? FileManager.default.removeItem(at: fixtureDirectory) }
        let chatAFirst = fixtureDirectory.appendingPathComponent("chat-a-first.txt")
        let chatASecond = fixtureDirectory.appendingPathComponent("chat-a-second.txt")
        let chatBFile = fixtureDirectory.appendingPathComponent("chat-b.txt")
        for url in [chatAFirst, chatASecond, chatBFile] {
            try Data("fixture".utf8).write(to: url)
        }

        let chatAID = UUID()
        let chatBID = UUID()
        var drafts = ComposerAttachmentDrafts()
        drafts.add(fileURLs: [chatAFirst, chatASecond], to: chatAID)
        drafts.add(fileURLs: [chatBFile], to: chatBID)
        let removedID = try XCTUnwrap(drafts.items(for: chatAID).first?.id)

        drafts.remove(id: removedID, from: chatBID)
        XCTAssertEqual(drafts.items(for: chatAID).map(\.url), [chatAFirst, chatASecond])
        XCTAssertEqual(drafts.items(for: chatBID).map(\.url), [chatBFile])

        drafts.remove(id: removedID, from: chatAID)
        XCTAssertEqual(drafts.items(for: chatAID).map(\.url), [chatASecond])
        XCTAssertEqual(drafts.items(for: chatBID).map(\.url), [chatBFile])
    }

    @MainActor
    func testRetryResendsTheOriginalComposerAttachments() async throws {
        let fixtureDirectory = try makeFixtureDirectory(prefix: "attachment-retry")
        defer { try? FileManager.default.removeItem(at: fixtureDirectory) }
        let fileURL = fixtureDirectory.appendingPathComponent("retry.txt")
        try Data("original attachment contents".utf8).write(to: fileURL)
        var collection = ComposerAttachmentCollection()
        collection.add(fileURLs: [fileURL])
        let payloads = try collection.makeProviderPayloads()

        let suiteName = "PrismAttachmentRetry-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let recorder = AttachmentRetryRPCRecorder()
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.create":
                return ["session_id": "runtime-attachment-retry", "stored_session_id": "stored-attachment-retry"]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": [String]()]]]
            case "prism.execute":
                let executeCount = recorder.record(request.params["attachments"] as? [[String: String]] ?? [])
                if executeCount == 1 {
                    return ["status": "failed", "final_answer": "", "errors": ["provider_error"]]
                }
                return ["status": "success", "final_answer": "Retry succeeded"]
            case "session.history":
                return ["messages": []]
            case "prism.usage.snapshot":
                return [
                    "source": "local_runtime", "scope": "session", "available": false,
                    "model": "", "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                    "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
                ]
            default:
                throw PrismCoreServiceError.transport("Unexpected retry fixture RPC: \\(request.method)")
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.sendText = "Inspect the attached file"
        ComposerAttachmentExecutionContext.$payloads.withValue(payloads) { model.submit() }

        for _ in 0..<1_000 where model.isSending {
            try? await Task.sleep(nanoseconds: 1_000_000)
        }
        XCTAssertTrue(model.canRetry)

        model.retryLastRequest()
        for _ in 0..<1_000 where model.isSending {
            try? await Task.sleep(nanoseconds: 1_000_000)
        }

        XCTAssertEqual(recorder.executions(), [payloads.map(\.rpcParameters), payloads.map(\.rpcParameters)])
        XCTAssertEqual(model.resultStatus, .success)
    }

    @MainActor
    func testRetryResendsOriginalChatAttachmentsAfterAnotherChatSubmitsFiles() async throws {
        let fixtureDirectory = try makeFixtureDirectory(prefix: "attachment-cross-chat-retry")
        defer { try? FileManager.default.removeItem(at: fixtureDirectory) }
        let chatAFile = fixtureDirectory.appendingPathComponent("chat-a.txt")
        let chatBFile = fixtureDirectory.appendingPathComponent("chat-b.txt")
        try Data("synthetic payload for chat A".utf8).write(to: chatAFile)
        try Data("synthetic payload for chat B".utf8).write(to: chatBFile)

        var chatAAttachments = ComposerAttachmentCollection()
        chatAAttachments.add(fileURLs: [chatAFile])
        let payloadA = try chatAAttachments.makeProviderPayloads()
        var chatBAttachments = ComposerAttachmentCollection()
        chatBAttachments.add(fileURLs: [chatBFile])
        let payloadB = try chatBAttachments.makeProviderPayloads()

        let suiteName = "PrismAttachmentCrossChatRetry-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let recorder = AttachmentRetryRPCRecorder()
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.create":
                let sessionID = UUID().uuidString
                return ["session_id": "runtime-\(sessionID)", "stored_session_id": "stored-\(sessionID)"]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": [String]()]]]
            case "prism.execute":
                let executeCount = recorder.record(request.params["attachments"] as? [[String: String]] ?? [])
                if executeCount == 1 {
                    return ["status": "failed", "final_answer": "", "errors": ["provider_error"]]
                }
                return ["status": "success", "final_answer": "Request completed"]
            case "session.history":
                return ["messages": []]
            case "prism.usage.snapshot":
                return [
                    "source": "local_runtime", "scope": "session", "available": false,
                    "model": "", "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                    "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
                ]
            default:
                throw PrismCoreServiceError.transport("Unexpected cross-chat retry fixture RPC: \\(request.method)")
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        let chatAID = model.selectedSessionID

        model.sendText = "Inspect chat A"
        ComposerAttachmentExecutionContext.$payloads.withValue(payloadA) { model.submit() }
        for _ in 0..<1_000 where model.isSending {
            try? await Task.sleep(nanoseconds: 1_000_000)
        }
        XCTAssertEqual(model.resultStatus, .failed)
        XCTAssertTrue(model.canRetry)

        model.newChatInNewTab()
        let chatBID = model.selectedSessionID
        XCTAssertNotEqual(chatAID, chatBID)
        model.sendText = "Inspect chat B"
        ComposerAttachmentExecutionContext.$payloads.withValue(payloadB) { model.submit() }
        for _ in 0..<1_000 where model.isSending {
            try? await Task.sleep(nanoseconds: 1_000_000)
        }
        XCTAssertEqual(model.resultStatus, .success)

        model.selectSession(id: chatAID)
        XCTAssertTrue(model.canRetry)
        model.retryLastRequest()
        for _ in 0..<1_000 where model.isSending {
            try? await Task.sleep(nanoseconds: 1_000_000)
        }

        let expected = [payloadA, payloadB, payloadA].map { $0.map(\.rpcParameters) }
        XCTAssertEqual(recorder.executions(), expected)
        XCTAssertEqual(model.resultStatus, .success)
    }

    private func makeSparseFile(at url: URL, size: Int, prefix: Data) throws {
        guard FileManager.default.createFile(atPath: url.path, contents: prefix) else {
            throw CocoaError(.fileWriteUnknown)
        }
        let handle = try FileHandle(forWritingTo: url)
        defer { try? handle.close() }
        try handle.seek(toOffset: UInt64(size - 1))
        try handle.write(contentsOf: Data([0x01]))
    }

    private func makeFixtureDirectory(prefix: String) throws -> URL {
        let packageRoot = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
        let fixturesRoot = ProcessInfo.processInfo.environment["PRISM_ATTACHMENT_TEST_SCRATCH"]
            .map { URL(fileURLWithPath: $0, isDirectory: true) }
            ?? packageRoot.appendingPathComponent(".prism-build-scratch/attachment-test-fixtures", isDirectory: true)
        let fixtureDirectory = fixturesRoot.appendingPathComponent("\(prefix)-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: fixtureDirectory, withIntermediateDirectories: true)
        return fixtureDirectory
    }
}

private final class AttachmentRetryRPCRecorder: @unchecked Sendable {
    private let lock = NSLock()
    private var storedExecutions: [[[String: String]]] = []

    func record(_ attachments: [[String: String]]) -> Int {
        lock.lock()
        defer { lock.unlock() }
        storedExecutions.append(attachments)
        return storedExecutions.count
    }

    func executions() -> [[[String: String]]] {
        lock.lock()
        defer { lock.unlock() }
        return storedExecutions
    }
}

private final class AttachmentRPCRecorder: @unchecked Sendable {
    private let lock = NSLock()
    private var storedMethod: String?
    private var storedParams: [String: Any]?

    var method: String? {
        lock.lock()
        defer { lock.unlock() }
        return storedMethod
    }

    var params: [String: Any]? {
        lock.lock()
        defer { lock.unlock() }
        return storedParams
    }

    func record(_ request: PrismRPCRequest) {
        lock.lock()
        storedMethod = request.method
        storedParams = request.params
        lock.unlock()
    }
}
