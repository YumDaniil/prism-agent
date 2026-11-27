import XCTest
@testable import PrismMacOS

@MainActor
final class PrismRuntimeAccessTests: XCTestCase {
    private func makeDirectory() throws -> URL {
        let base = try XCTUnwrap(ProcessInfo.processInfo.environment["PRISM_TEST_TEMP_DIR"])
        let url = URL(fileURLWithPath: base, isDirectory: true)
            .appendingPathComponent("RuntimeAccess-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    func testWritableRuntimeHomeIsAccepted() throws {
        let url = try makeDirectory()
        defer { try? FileManager.default.removeItem(at: url) }

        XCTAssertNoThrow(try PrismGatewayRuntime.verifyRuntimeHomeAccess(url))
        XCTAssertFalse(FileManager.default.fileExists(atPath: url.appendingPathComponent(".prism-write-probe").path))
    }

    func testReadOnlyRuntimeHomeReportsActionableMessage() throws {
        let url = try makeDirectory()
        defer {
            try? FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: url.path)
            try? FileManager.default.removeItem(at: url)
        }
        try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: url.path)

        XCTAssertThrowsError(try PrismGatewayRuntime.verifyRuntimeHomeAccess(url)) { error in
            let message = String(describing: error)
            XCTAssertTrue(message.contains("/Applications"), message)
            XCTAssertTrue(message.contains("Документы"), message)
        }
    }
}
