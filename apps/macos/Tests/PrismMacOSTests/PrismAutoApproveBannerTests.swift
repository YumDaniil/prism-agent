import XCTest
@testable import PrismMacOS

private actor AutoApproveBannerRPCSpy {
    private var calls: [(method: String, enabled: Bool?)] = []

    func record(_ request: PrismRPCRequest) {
        calls.append((request.method, request.params["enabled"] as? Bool))
    }

    func sawSet(_ enabled: Bool) -> Bool {
        calls.contains { $0.method == "prism.approvals.set_auto_approve" && $0.enabled == enabled }
    }
}

/// Coverage for the persistent "all actions run without confirmation" strip
/// introduced in 0.1.6.3.
///
/// The product fact behind these tests: `prism.settings.autoApproveAllActions`
/// can be on while every confirmation card is silently skipped, so the chat
/// must say so on every conversation, Settings must repeat the warning, and the
/// strip's own button must be able to turn the setting back off.
@MainActor
final class PrismAutoApproveBannerTests: XCTestCase {
    private func makePreferences() -> (UserDefaults, String) {
        let suiteName = "PrismAutoApproveBanner-" + UUID().uuidString
        return (UserDefaults(suiteName: suiteName)!, suiteName)
    }

    private func makeModel(
        preferences: UserDefaults,
        service: PrismCoreServiceClient = PrismCoreServiceClient { _ in [:] }
    ) -> PrismAppModel {
        PrismAppModel(service: service, preferences: preferences, isUIPreview: true)
    }

    // MARK: - Visibility

    func testBannerAppearsWhenAutoApproveIsOn() {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        preferences.set(true, forKey: PrismAppModel.autoApproveAllActionsPreferenceKey)

        let model = makeModel(preferences: preferences)

        XCTAssertTrue(model.autoApproveAllActions)
        XCTAssertTrue(model.showsAutoApproveBanner)
        XCTAssertEqual(
            PrismAutoApproveCopy(language: .russian).title,
            "Все действия выполняются без подтверждения"
        )
    }

    func testBannerDisappearsWhenAutoApproveIsTurnedOff() {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = makeModel(preferences: preferences)
        XCTAssertFalse(model.showsAutoApproveBanner)

        // Both directions update in the same render pass: the strip reads the
        // published switch directly and keeps no separate dismissed state.
        model.autoApproveAllActions = true
        XCTAssertTrue(model.showsAutoApproveBanner)

        model.autoApproveAllActions = false
        XCTAssertFalse(model.showsAutoApproveBanner)
        XCTAssertFalse(
            preferences.bool(forKey: PrismAppModel.autoApproveAllActionsPreferenceKey)
        )
    }

    // MARK: - Banner button

    func testBannerDisableButtonTurnsTheSettingOff() async {
        let (preferences, suiteName) = makePreferences()
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let spy = AutoApproveBannerRPCSpy()
        let service = PrismCoreServiceClient { request in
            await spy.record(request)
            if request.method == "prism.approvals.set_auto_approve" {
                return [
                    "enabled": request.params["enabled"] as? Bool ?? false,
                    "scope": "all_actions"
                ]
            }
            return [:]
        }
        let model = makeModel(preferences: preferences, service: service)
        model.autoApproveAllActions = true
        let sentOn = await waitFor { await spy.sawSet(true) }
        XCTAssertTrue(sentOn)
        XCTAssertTrue(model.showsAutoApproveBanner)

        // Exactly what the strip's «Выключить» button runs.
        model.disableAutoApproveAllActions()

        XCTAssertFalse(model.autoApproveAllActions)
        XCTAssertFalse(model.showsAutoApproveBanner)
        XCTAssertFalse(
            preferences.bool(forKey: PrismAppModel.autoApproveAllActionsPreferenceKey)
        )
        let sentOff = await waitFor { await spy.sawSet(false) }
        XCTAssertTrue(sentOff, "Core must be told about the switch the owner just turned off")
    }

    // MARK: - Settings copy and placement

    func testSettingsNoticeRepeatsTheBannerTitleAndWarning() {
        let copy = PrismAutoApproveCopy(language: .russian)

        XCTAssertEqual(copy.settingsTitle(isEnabled: true), copy.title)
        XCTAssertEqual(copy.title, "Все действия выполняются без подтверждения")
        XCTAssertTrue(copy.detail.contains("Карточки подтверждений не появляются"))
        XCTAssertTrue(copy.warning.contains("снижает безопасность"))
        XCTAssertTrue(copy.warning.contains("журнал Prism Core"))
        XCTAssertNotEqual(
            copy.settingsTitle(isEnabled: false),
            copy.title,
            "the card must not claim actions run unconfirmed while the switch is off"
        )
        XCTAssertTrue(
            copy.disabledWarning.contains("снизит безопасность"),
            "the off state must still warn before the switch is turned on"
        )
        XCTAssertFalse(copy.disableAction.isEmpty)

        let english = PrismAutoApproveCopy(language: .english)
        XCTAssertFalse(english.title.isEmpty)
        XCTAssertFalse(english.warning.isEmpty)
    }

    func testBannerIsHostedInTheSharedChatChromeAndSettingsShowsTheNotice() throws {
        let views = try String(
            contentsOf: sourceDirectory.appendingPathComponent("Views.swift"),
            encoding: .utf8
        )
        let workspace = try slice(
            of: views,
            from: "private struct WorkspaceView: View",
            to: "private struct TranscriptMessage: View"
        )
        XCTAssertTrue(
            workspace.contains("if model.showsAutoApproveBanner {"),
            "the banner condition must live in the shared workspace chrome"
        )
        XCTAssertEqual(
            workspace.components(separatedBy: "PrismAutoApproveBanner(").count - 1,
            1,
            "every chat renders the same single strip"
        )

        let banner = try XCTUnwrap(workspace.range(of: "PrismAutoApproveBanner("))
        let transcript = try XCTUnwrap(workspace.range(of: "GeometryReader { geometry in"))
        XCTAssertLessThan(
            banner.lowerBound,
            transcript.lowerBound,
            "the strip sits above the per-chat transcript, not inside it"
        )

        let settings = try slice(
            of: views,
            from: "struct SettingsView: View",
            to: "enum PrismCommandCenterSectionID"
        )
        XCTAssertEqual(
            settings.components(separatedBy: "PrismAutoApproveSettingsNotice(").count - 1,
            1,
            "the Tools card must repeat the same information next to the switch"
        )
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
