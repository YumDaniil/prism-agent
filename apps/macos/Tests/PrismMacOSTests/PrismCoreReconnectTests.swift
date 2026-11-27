import XCTest
@testable import PrismMacOS

@MainActor
final class PrismCoreReconnectTests: XCTestCase {
    private final class CallCounter: @unchecked Sendable {
        private let lock = NSLock()
        private(set) var count = 0
        func increment() {
            lock.lock()
            defer { lock.unlock() }
            count += 1
        }
    }

    private func universalCapabilitiesPayload() -> [String: Any] {
        ["modes": [["mode_id": "universal", "capabilities": ["file_read"]]]]
    }

    func testReconnectToCoreHandshakesWithNewCore() async throws {
        let counter = CallCounter()
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "prism.capabilities.list":
                counter.increment()
                return ["modes": [["mode_id": "universal", "capabilities": ["file_read"]]]]
            case "prism.approvals.set_auto_approve":
                return [
                    "enabled": request.params["enabled"] as? Bool ?? false,
                    "scope": "all_actions",
                ]
            default:
                XCTFail("unexpected method during handshake: \(request.method)")
                return [:]
            }
        }
        let model = PrismAppModel(service: service, preferences: .standard, isUIPreview: true)

        try await model.reconnectToCore()

        XCTAssertTrue(model.hasCompletedCoreHandshake)
        XCTAssertEqual(counter.count, 1)
    }

    func testReconnectToCoreFailsWhenCoreAdvertisesNoCapabilities() async {
        let service = PrismCoreServiceClient { _ in ["modes": []] }
        let model = PrismAppModel(service: service, preferences: .standard, isUIPreview: true)

        do {
            try await model.reconnectToCore()
            XCTFail("reconnect must fail when the new Core advertises no Universal capabilities")
        } catch {
            XCTAssertFalse(model.hasCompletedCoreHandshake)
            let staged = error as? PrismActivationStageError
            XCTAssertEqual(staged?.activationStage, .capabilities)
            XCTAssertTrue(String(describing: error).contains("пустой список возможностей"))
        }
    }

    func testReconnectToCoreReportsTheCapabilitiesRequestFailure() async {
        let service = PrismCoreServiceClient { _ in throw PrismCoreServiceError.transport("ws accepted but closed") }
        let model = PrismAppModel(service: service, preferences: .standard, isUIPreview: true)

        do {
            try await model.reconnectToCore()
            XCTFail("a transport failure during the handshake must propagate")
        } catch {
            let staged = error as? PrismActivationStageError
            XCTAssertEqual(staged?.activationStage, .capabilities)
            XCTAssertNotNil(staged?.activationDuration)
        }
    }
}
