import XCTest
@testable import PrismMacOS

@MainActor
final class PrismWorkspacePolicyTests: XCTestCase {
    private func makeDefaults(_ label: String) -> UserDefaults {
        let suite = "\(label)-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defaults.removePersistentDomain(forName: suite)
        addTeardownBlock {
            UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite)
        }
        return defaults
    }

    private func makeModel(_ label: String) -> PrismAppModel {
        PrismAppModel(
            service: PrismCoreServiceClient { _ in [:] },
            preferences: makeDefaults(label)
        )
    }

    // MARK: - Policy

    func testFilesystemRootIsAValidWorkspaceNow() {
        XCTAssertTrue(
            PrismWorkspaceFolderPolicy.isUsable(PrismWorkspaceFolderPolicy.defaultWorkspaceURL),
            "Core works against the whole disk, so `/` must not be rejected"
        )
        XCTAssertTrue(PrismWorkspaceFolderPolicy.isUsable(URL(fileURLWithPath: "/")))
    }

    func testHomeDirectoryAndPickedFolderAreValid() throws {
        XCTAssertTrue(
            PrismWorkspaceFolderPolicy.isUsable(FileManager.default.homeDirectoryForCurrentUser),
            "The default disk includes the home folder; it is no longer a launch artifact"
        )
        let folder = FileManager.default.temporaryDirectory
            .appendingPathComponent("PrismWorkspacePolicy-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }
        XCTAssertTrue(PrismWorkspaceFolderPolicy.isUsable(folder))
    }

    func testMissingPathAndPlainFileAreRejected() throws {
        XCTAssertFalse(PrismWorkspaceFolderPolicy.isUsable(nil))
        XCTAssertFalse(PrismWorkspaceFolderPolicy.isUsable(
            URL(fileURLWithPath: "/definitely-missing-prism-workspace-\(UUID().uuidString)")
        ))
        let file = FileManager.default.temporaryDirectory
            .appendingPathComponent("PrismWorkspaceFile-\(UUID().uuidString)")
        try Data("x".utf8).write(to: file)
        addTeardownBlock { try? FileManager.default.removeItem(at: file) }
        XCTAssertFalse(PrismWorkspaceFolderPolicy.isUsable(file))
    }

    // MARK: - Model default

    func testModelStartsWithTheWholeDiskAndNeverShowsAFolderBanner() {
        let model = makeModel("PrismWorkspaceDefaultDisk")
        XCTAssertEqual(model.selectedWorkspaceURL?.path, "/")
        XCTAssertTrue(model.hasUsableWorkspaceFolder)

        // A legacy Core answer must not bring the strip back: the app has no
        // banner state at all, and the human-readable answer stays visible.
        model.presentResult(
            PrismCoreResult(
                answer: "Сначала выберите рабочую папку.",
                status: .failed,
                errors: ["workspace_required"],
                workspaceRequired: true,
                workspaceError: "workspace_required"
            ),
            userCancelled: false,
            for: model.selectedSessionID
        )

        XCTAssertTrue(model.hasUsableWorkspaceFolder)
        XCTAssertEqual(model.errorText, "Сначала выберите рабочую папку.")
        XCTAssertNotEqual(model.errorText, "workspace_required")
    }

    func testWorkspaceBannerIsGoneFromTheWorkspaceView() throws {
        let views = try String(
            contentsOf: sourceDirectory.appendingPathComponent("Views.swift"),
            encoding: .utf8
        )
        XCTAssertFalse(views.contains("PrismWorkspaceRequiredBannerHost"))
        XCTAssertFalse(views.contains("PrismWorkspaceRequiredBanner("))
        XCTAssertTrue(views.contains("PrismProviderKeyBannerHost("), "The provider key banner must stay in place")
    }

    // MARK: - Core payload

    func testDefaultWorkspaceSentToCoreIsTheDiskRoot() {
        XCTAssertEqual(PrismWorkspaceFolderPolicy.defaultWorkspaceURL.path, "/")
    }

    func testDecoderReadsExplicitWorkspaceFlagAndError() throws {
        let result = try PrismCoreServiceClient.decodeCoreResult([
            "final_answer": "Выберите папку.",
            "status": "success",
            "workspace_required": true,
            "workspace_error": "workspace_invalid"
        ])

        XCTAssertTrue(result.workspaceRequired)
        XCTAssertEqual(result.workspaceError, "workspace_invalid")
    }

    func testDecoderTreatsLegacyErrorCodeAsWorkspaceSignal() throws {
        let result = try PrismCoreServiceClient.decodeCoreResult([
            "final_answer": "Выберите папку.",
            "status": "failed",
            "errors": ["workspace_required"]
        ])

        XCTAssertTrue(result.workspaceRequired)
        XCTAssertNil(result.workspaceError)
    }

    func testDecoderLeavesOrdinaryAnswersAlone() throws {
        let result = try PrismCoreServiceClient.decodeCoreResult([
            "final_answer": "Готово.",
            "status": "success",
            "errors": []
        ])

        XCTAssertFalse(result.workspaceRequired)
        XCTAssertNil(result.workspaceError)
    }

    private var sourceDirectory: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/PrismMacOS")
    }
}
