import XCTest
@testable import PrismMacOS

@MainActor
final class FileScopeTests: XCTestCase {
    func testEntireFilesystemIsWorkspaceByDefault() {
        let suiteName = "PrismFileScopeTests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(
            service: PrismCoreServiceClient { _ in [:] },
            preferences: preferences
        )

        XCTAssertEqual(model.selectedWorkspaceURL?.standardizedFileURL.path, "/")
    }

    func testLegacyFolderPreferenceDoesNotRestrictDefaultFilesystemAccess() throws {
        let suiteName = "PrismLegacyWorkspaceFolder-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let parent = FileManager.default.temporaryDirectory
            .appendingPathComponent("PrismLegacyWorkspaceFolder-\(UUID().uuidString)", isDirectory: true)
        let folder = parent.appendingPathComponent("workspace", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: parent) }
        preferences.set(folder.path, forKey: PrismAppModel.workspaceFolderPreferenceKey)

        let model = PrismAppModel(
            service: PrismCoreServiceClient { _ in [:] },
            preferences: preferences
        )

        XCTAssertEqual(model.selectedWorkspaceURL?.standardizedFileURL.path, "/")
        XCTAssertNil(preferences.object(forKey: PrismAppModel.workspaceFolderPreferenceKey))
    }
}
