import XCTest
@testable import PrismMacOS

private actor FullAutoApprovalRPCSpy {
    private var calls: [(method: String, enabled: Bool?, irreversible: Bool?)] = []

    func record(_ request: PrismRPCRequest) {
        calls.append((
            request.method,
            request.params["enabled"] as? Bool,
            request.params["irreversible"] as? Bool
        ))
    }

    func sawSet(enabled: Bool, irreversible: Bool) -> Bool {
        calls.contains {
            $0.method == "prism.approvals.set_auto_approve"
                && $0.enabled == enabled
                && $0.irreversible == irreversible
        }
    }

    func lastSet() -> (enabled: Bool?, irreversible: Bool?)? {
        calls.last { $0.method == "prism.approvals.set_auto_approve" }
            .map { ($0.enabled, $0.irreversible) }
    }
}

private func fullAutoResponse(for request: PrismRPCRequest) -> [String: Any] {
    switch request.method {
    case "prism.approvals.set_auto_approve":
        return [
            "enabled": request.params["enabled"] as? Bool ?? false,
            "irreversible": request.params["irreversible"] as? Bool ?? false,
            "scope": "all_actions"
        ]
    case "prism.capabilities.list":
        return ["modes": [["mode_id": "universal", "capabilities": ["file_read"]]]]
    default:
        return [:]
    }
}

/// 0.1.6.6: the second, off-by-default switch for irreversible actions.
@MainActor
final class Prism0166FullAutoApprovalTests: XCTestCase {
    private func makePreferences() -> (UserDefaults, String) {
        let suiteName = "Prism0166FullAuto-" + UUID().uuidString
        return (UserDefaults(suiteName: suiteName)!, suiteName)
    }

    private func makeModel(
        preferences: UserDefaults,
        service: PrismCoreServiceClient = PrismCoreServiceClient { _ in [:] }
    ) -> PrismAppModel {
        PrismAppModel(service: service, preferences: preferences, isUIPreview: true)
    }

    // MARK: - Persistence

    func testIrreversibleSwitchDefaultsOffAndPersistsAcrossRelaunch() {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { fullAutoResponse(for: $0) }
        let model = makeModel(preferences: preferences, service: service)

        XCTAssertFalse(model.autoApproveIrreversibleActions)
        XCTAssertFalse(model.hasFullAutoApproval)
        XCTAssertFalse(
            preferences.bool(forKey: PrismAppModel.autoApproveIrreversibleActionsPreferenceKey)
        )

        model.autoApproveAllActions = true
        model.autoApproveIrreversibleActions = true
        XCTAssertTrue(
            preferences.bool(forKey: PrismAppModel.autoApproveIrreversibleActionsPreferenceKey)
        )
        XCTAssertTrue(model.hasFullAutoApproval)

        let relaunched = makeModel(preferences: preferences, service: service)
        XCTAssertTrue(relaunched.autoApproveAllActions)
        XCTAssertTrue(
            relaunched.autoApproveIrreversibleActions,
            "the second switch must survive an app relaunch"
        )
        XCTAssertTrue(relaunched.hasFullAutoApproval)
    }

    // MARK: - Core sync

    func testChangingTheSecondSwitchSendsBothValuesToCore() async {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let spy = FullAutoApprovalRPCSpy()
        let service = PrismCoreServiceClient { request in
            await spy.record(request)
            return fullAutoResponse(for: request)
        }
        let model = makeModel(preferences: preferences, service: service)

        model.autoApproveAllActions = true
        let sentMaster = await waitFor { await spy.sawSet(enabled: true, irreversible: false) }
        XCTAssertTrue(sentMaster)

        model.autoApproveIrreversibleActions = true
        let sentFull = await waitFor { await spy.sawSet(enabled: true, irreversible: true) }
        XCTAssertTrue(sentFull, "Core must receive both switches atomically")

        model.autoApproveIrreversibleActions = false
        let sentFloor = await waitFor { await spy.sawSet(enabled: true, irreversible: false) }
        XCTAssertTrue(sentFloor, "turning the second switch off must restore the hard floor")
    }

    func testConnectingReappliesBothSavedSwitches() async throws {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        preferences.set(true, forKey: PrismAppModel.autoApproveAllActionsPreferenceKey)
        preferences.set(true, forKey: PrismAppModel.autoApproveIrreversibleActionsPreferenceKey)
        let spy = FullAutoApprovalRPCSpy()
        let service = PrismCoreServiceClient { request in
            await spy.record(request)
            return fullAutoResponse(for: request)
        }
        let model = makeModel(preferences: preferences, service: service)

        try await model.connectToCore()

        XCTAssertTrue(model.hasCompletedCoreHandshake)
        let sent = await spy.sawSet(enabled: true, irreversible: true)
        XCTAssertTrue(sent, "a fresh Core process must receive both saved switches")
        XCTAssertNil(model.autoApproveSyncError)
    }

    func testCoreRefusalOfTheSecondSwitchIsSurfaced() async {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { request in
            guard request.method == "prism.approvals.set_auto_approve" else { return [:] }
            return [
                "enabled": request.params["enabled"] as? Bool ?? false,
                "irreversible": false, // an old Core keeps the floor
                "scope": "all_actions"
            ]
        }
        let model = makeModel(preferences: preferences, service: service)
        model.autoApproveAllActions = true
        model.autoApproveIrreversibleActions = true

        var failed = false
        for _ in 0..<200 {
            if model.autoApproveSyncError != nil {
                failed = true
                break
            }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertTrue(failed)
    }

    // MARK: - Banner and Settings copy

    func testBannerUsesTheDeletionWordingOnlyForFullAutoApproval() {
        let copy = PrismAutoApproveCopy(language: .russian)

        XCTAssertEqual(
            copy.chatTitle(irreversible: false),
            "Все действия выполняются без подтверждения"
        )
        XCTAssertEqual(
            copy.chatTitle(irreversible: true),
            "Все действия, включая удаление, выполняются без подтверждения"
        )
        XCTAssertNotEqual(copy.chatTitle(irreversible: true), copy.chatTitle(irreversible: false))
        XCTAssertTrue(copy.chatDetail(irreversible: true).contains("kill процессов"))
        XCTAssertTrue(copy.chatDetail(irreversible: true).contains("откат git"))
        XCTAssertTrue(copy.chatWarning(irreversible: true).contains("не могут быть отменены"))
        XCTAssertFalse(copy.irreversibleSettingWarning.isEmpty)
        XCTAssertTrue(copy.irreversibleSettingWarning.contains("нельзя отменить"))

        let english = PrismAutoApproveCopy(language: .english)
        XCTAssertTrue(english.chatTitle(irreversible: true).contains("including deletion"))
    }

    func testSettingsTitleFollowsBothSwitches() {
        let copy = PrismAutoApproveCopy(language: .russian)

        XCTAssertEqual(
            copy.settingsTitle(isEnabled: true, irreversible: false),
            copy.title
        )
        XCTAssertEqual(
            copy.settingsTitle(isEnabled: true, irreversible: true),
            copy.fullTitle
        )
        XCTAssertNotEqual(
            copy.settingsTitle(isEnabled: false, irreversible: true),
            copy.fullTitle,
            "the master switch off must never claim full auto-approval"
        )
    }

    func testViewsHostTheSecondSwitchWithARedWarning() throws {
        let views = try String(
            contentsOf: sourceDirectory.appendingPathComponent("Views.swift"),
            encoding: .utf8
        )
        XCTAssertTrue(
            views.contains("prism-auto-approve-irreversible-toggle"),
            "Settings must expose the second switch"
        )
        XCTAssertTrue(
            views.contains("Автоодобрять и необратимые действия (удаление, kill, откат)"),
            "the switch must name what it unlocks"
        )
        XCTAssertTrue(
            views.contains("prism-auto-approve-irreversible-warning"),
            "the second switch needs its own red warning"
        )
        XCTAssertTrue(
            views.contains(".disabled(!model.autoApproveAllActions)"),
            "the second switch is meaningful only with the master switch on"
        )
        XCTAssertTrue(
            views.contains("autoApproveIrreversible: model.autoApproveIrreversibleActions"),
            "the chat strip must know whether full auto-approval is on"
        )

        let settings = try slice(
            of: views,
            from: "private var toolsSettingsContent: some View",
            to: "private var diagnosticsSettingsContent: some View"
        )
        XCTAssertTrue(settings.contains("PrismAutoApprovePalette.tint"))
        XCTAssertTrue(settings.contains("isIrreversibleEnabled: model.autoApproveIrreversibleActions"))
    }

    // MARK: - Helpers

    private func slice(of source: String, from start: String, to end: String) throws -> String {
        let startRange = try XCTUnwrap(source.range(of: start), "missing \(start)")
        let endRange = try XCTUnwrap(
            source.range(of: end, range: startRange.upperBound..<source.endIndex),
            "missing \(end)"
        )
        return String(source[startRange.lowerBound..<endRange.lowerBound])
    }

    private var sourceDirectory: URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/PrismMacOS")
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
