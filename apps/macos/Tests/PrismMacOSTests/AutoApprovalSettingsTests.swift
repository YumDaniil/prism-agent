import XCTest
@testable import PrismMacOS

private actor AutoApprovalRPCSpy {
    private var calls: [(method: String, enabled: Bool?)] = []

    func record(_ request: PrismRPCRequest) {
        calls.append((request.method, request.params["enabled"] as? Bool))
    }

    func sawSet(_ enabled: Bool) -> Bool {
        calls.contains { $0.method == "prism.approvals.set_auto_approve" && $0.enabled == enabled }
    }

    func methods() -> [String] {
        calls.map(\.method)
    }
}

private func autoApprovalResponse(for request: PrismRPCRequest) -> [String: Any] {
    switch request.method {
    case "prism.approvals.set_auto_approve":
        return [
            "enabled": request.params["enabled"] as? Bool ?? false,
            "scope": "all_actions"
        ]
    case "prism.capabilities.list":
        return ["modes": [["mode_id": "universal", "capabilities": ["file_read"]]]]
    default:
        return [:]
    }
}

@MainActor
final class AutoApprovalSettingsTests: XCTestCase {
    private func makePreferences() -> (UserDefaults, String) {
        let suiteName = "PrismAutoApproval-" + UUID().uuidString
        return (UserDefaults(suiteName: suiteName)!, suiteName)
    }

    func testSwitchPersistsInUserDefaultsAndSurvivesRelaunch() {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { request in
            request.method == "prism.approvals.set_auto_approve"
                ? ["enabled": request.params["enabled"] as? Bool ?? false, "scope": "all_actions"]
                : [:]
        }

        let model = PrismAppModel(service: service, preferences: preferences, isUIPreview: true)
        XCTAssertFalse(model.autoApproveAllActions)

        model.autoApproveAllActions = true

        XCTAssertTrue(model.autoApproveAllActions)
        XCTAssertTrue(
            preferences.bool(forKey: PrismAppModel.autoApproveAllActionsPreferenceKey)
        )
        let relaunched = PrismAppModel(service: service, preferences: preferences, isUIPreview: true)
        XCTAssertTrue(
            relaunched.autoApproveAllActions,
            "the owner's automatic-approval choice must survive an app relaunch"
        )
    }

    func testTurningTheSwitchOffIsAlsoSaved() {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { request in
            request.method == "prism.approvals.set_auto_approve"
                ? ["enabled": request.params["enabled"] as? Bool ?? false, "scope": "all_actions"]
                : [:]
        }
        let model = PrismAppModel(service: service, preferences: preferences, isUIPreview: true)
        model.autoApproveAllActions = true
        model.autoApproveAllActions = false

        XCTAssertFalse(
            preferences.bool(forKey: PrismAppModel.autoApproveAllActionsPreferenceKey)
        )
        XCTAssertFalse(
            PrismAppModel(service: service, preferences: preferences, isUIPreview: true)
                .autoApproveAllActions
        )
    }

    func testChangingTheSwitchSendsTheNewValueToCore() async {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let spy = AutoApprovalRPCSpy()
        let service = PrismCoreServiceClient { request in
            await spy.record(request)
            return autoApprovalResponse(for: request)
        }
        let model = PrismAppModel(service: service, preferences: preferences, isUIPreview: true)

        model.autoApproveAllActions = true
        let sentOn = await waitFor { await spy.sawSet(true) }
        XCTAssertTrue(sentOn)

        model.autoApproveAllActions = false
        let sentOff = await waitFor { await spy.sawSet(false) }
        XCTAssertTrue(sentOff)
    }

    func testConnectingReappliesTheSavedSwitchAfterACoreRestart() async throws {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        preferences.set(true, forKey: PrismAppModel.autoApproveAllActionsPreferenceKey)
        let spy = AutoApprovalRPCSpy()
        let service = PrismCoreServiceClient { request in
            await spy.record(request)
            return autoApprovalResponse(for: request)
        }
        let model = PrismAppModel(service: service, preferences: preferences, isUIPreview: true)

        try await model.connectToCore()

        XCTAssertTrue(model.hasCompletedCoreHandshake)
        let sentDuringHandshake = await spy.sawSet(true)
        XCTAssertTrue(
            sentDuringHandshake,
            "a fresh Core process must receive the saved switch during the handshake"
        )
        XCTAssertNil(model.autoApproveSyncError)
    }

    private func waitFor(
        timeout: TimeInterval = 2,
        _ condition: @escaping @Sendable () async -> Bool
    ) async -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if await condition() { return true }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        return await condition()
    }
}
