import Darwin
import Foundation
import XCTest
@testable import PrismMacOS

final class PrismRuntimeInfrastructureTests: XCTestCase {
    func testCoreLockProbeSeesALiveHolderAndItsPID() throws {
        let home = FileManager.default.temporaryDirectory
            .appendingPathComponent("prism-lock-test-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: home) }

        let lockURL = home.appendingPathComponent("core.lock")
        let descriptor = open(lockURL.path, O_RDWR | O_CREAT, 0o600)
        XCTAssertGreaterThanOrEqual(descriptor, 0)
        defer { close(descriptor) }
        XCTAssertEqual(flock(descriptor, LOCK_EX | LOCK_NB), 0)
        let payload = #"{"pid":4242,"port":23456}"#.data(using: .utf8)!
        let written = payload.withUnsafeBytes { buffer in
            write(descriptor, buffer.baseAddress, payload.count)
        }
        XCTAssertEqual(written, payload.count)

        let held = PrismGatewayRuntime.probeCoreLock(runtimeHomeURL: home)
        XCTAssertTrue(held.isHeld)
        XCTAssertEqual(held.pid, 4242)

        XCTAssertEqual(flock(descriptor, LOCK_UN), 0)
        XCTAssertFalse(PrismGatewayRuntime.probeCoreLock(runtimeHomeURL: home).isHeld)
    }

    func testCoreLockProbeIsFreeWithoutALockFile() {
        let home = FileManager.default.temporaryDirectory
            .appendingPathComponent("prism-lock-missing-\(UUID().uuidString)", isDirectory: true)
        XCTAssertEqual(PrismGatewayRuntime.probeCoreLock(runtimeHomeURL: home), .free)
    }

    func testAlreadyRunningMessageNamesTheHolder() {
        let message = PrismGatewayRuntime.coreAlreadyRunningMessage(pid: 1234)
        XCTAssertTrue(message.contains("уже запущен"))
        XCTAssertTrue(message.contains("pid 1234"))
        XCTAssertTrue(message.contains("WebSocket"))
    }

    func testLaunchEnvironmentCarriesTheParentPID() {
        let home = URL(fileURLWithPath: "/tmp/prism-runtime-test", isDirectory: true)
        let configuration = PrismGatewayLaunchConfiguration(
            executableURL: URL(fileURLWithPath: "/usr/bin/python3"),
            pythonImportURLs: [],
            runtimeHomeURL: home,
            userHomeURL: home,
            port: 12345,
            authToken: "token"
        )
        let environment = configuration.environment(parentEnvironment: [:])
        XCTAssertEqual(
            environment["PRISM_PARENT_PID"],
            String(ProcessInfo.processInfo.processIdentifier)
        )
    }
}
