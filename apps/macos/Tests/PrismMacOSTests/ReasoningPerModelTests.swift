import XCTest
@testable import PrismMacOS

/// Records the RPCs the native client sends while reasoning is configured per model.
private actor ReasoningRequestLog {
    private var requests: [PrismRPCRequest] = []

    func append(_ request: PrismRPCRequest) {
        requests.append(request)
    }

    func first(method: String) -> PrismRPCRequest? {
        requests.first { $0.method == method }
    }
}

@MainActor
final class ReasoningPerModelTests: XCTestCase {
    private static let unavailableUsage: [String: Any] = [
        "source": "local_runtime", "scope": "session", "available": false, "model": "",
        "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
        "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
    ]

    // MARK: - Popover contents

    func testReasoningPopoverShowsTheSwitchFirstAndDisablesTheLevelsWhenOff() {
        let on = PrismReasoningPopoverLayout(state: PrismReasoningState(level: .medium))

        XCTAssertEqual(on.rows.first, .toggle, "The on/off switch is the first row of the popover")
        XCTAssertEqual(Array(on.rows.dropFirst()), PrismReasoningLevel.choices.map { .level($0) })
        XCTAssertTrue(on.isEnabled)
        XCTAssertTrue(on.isLevelListActive, "The levels stay selectable while reasoning is on")
        XCTAssertEqual(on.selectedLevel, .medium)

        let off = PrismReasoningPopoverLayout(state: PrismReasoningState(level: .off))

        XCTAssertEqual(off.rows.first, .toggle, "The switch is still reachable while reasoning is off")
        XCTAssertEqual(off.rows.count, PrismReasoningLevel.choices.count + 1)
        XCTAssertFalse(off.isEnabled)
        XCTAssertFalse(off.isLevelListActive, "Turning the switch off makes the level list inert")
        XCTAssertEqual(off.selectedLevel, .off, "Off is shown as the level while the switch is off")
    }

    func testReasoningSwitchLivesInsideThePopoverAndLeavesOnlyTheLevelButtonInTheComposer() throws {
        let views = try sourceText("Views.swift")
        let control = try XCTUnwrap(structBody(named: "PrismReasoningControl", in: views))
        let panel = try XCTUnwrap(structBody(named: "PrismReasoningPanel", in: views))

        XCTAssertFalse(control.contains("PrismToggle("), "The composer row must not carry the switch any more")
        XCTAssertTrue(control.contains(".popover("), "The level button keeps its popover")
        XCTAssertTrue(control.contains("PrismReasoningPanel("), "The popover renders the shared panel")
        XCTAssertTrue(panel.contains("PrismToggle("), "The switch is part of the popover body")
        XCTAssertTrue(
            panel.range(of: "case .toggle:", range: panel.startIndex..<panel.endIndex) != nil,
            "The popover renders the toggle row from the layout contract"
        )
    }

    func testModelPickerRowWiresHoverAndLevelPanel() throws {
        let views = try sourceText("Views.swift")
        let row = try XCTUnwrap(structBody(named: "ModelPickerRow", in: views))

        XCTAssertTrue(row.contains(".onHover"), "The row reacts to the pointer")
        XCTAssertTrue(row.contains("PrismReasoningPanel("), "The row opens the per-model level panel")
        XCTAssertTrue(row.contains("level.shortTitle"), "The row shows the model's level")
        XCTAssertTrue(row.contains("arrowEdge: .trailing"), "The panel opens beside the row")
    }

    // MARK: - Hover delay

    func testHoverRevealsTheModelLevelPanelOnlyAfterTheDelay() async {
        XCTAssertEqual(
            PrismReasoningHoverController.revealDelay,
            1.0,
            "The panel must wait about a second before it appears"
        )
        let controller = PrismReasoningHoverController(revealDelay: 0.8, hideDelay: 0.1)

        controller.setHovering(true, in: .row)
        XCTAssertFalse(controller.isPresented, "A short pass over the row must not open the panel")

        try? await Task.sleep(nanoseconds: 150_000_000)
        XCTAssertFalse(controller.isPresented, "The panel is still waiting for the hover delay")

        let revealed = await waitUntil { controller.isPresented }
        XCTAssertTrue(revealed, "Resting on the row opens the panel after the delay")
    }

    func testHoverEndBeforeTheDelayNeverOpensThePanel() async {
        let controller = PrismReasoningHoverController(revealDelay: 0.2, hideDelay: 0.05)

        controller.setHovering(true, in: .row)
        controller.setHovering(false, in: .row)
        try? await Task.sleep(nanoseconds: 300_000_000)

        XCTAssertFalse(controller.isPresented, "A cancelled hover must not reveal anything")
    }

    func testLeavingTheRowClosesThePanelAndMovingIntoItKeepsItOpen() async {
        let controller = PrismReasoningHoverController(revealDelay: 0.05, hideDelay: 0.15)

        controller.setHovering(true, in: .row)
        let revealed = await waitUntil { controller.isPresented }
        XCTAssertTrue(revealed)

        // The pointer moves from the row into the open panel: the panel stays.
        controller.setHovering(false, in: .row)
        controller.setHovering(true, in: .panel)
        try? await Task.sleep(nanoseconds: 250_000_000)
        XCTAssertTrue(controller.isPresented, "The panel must survive the pointer moving into it")

        // The pointer leaves the panel: the panel closes.
        controller.setHovering(false, in: .panel)
        let closed = await waitUntil { !controller.isPresented }
        XCTAssertTrue(closed, "Leaving the row and the panel closes the panel")
    }

    // MARK: - Per-model levels in the chat

    func testModelLevelIsStoredInTheChatAndRestoredWhenTheModelReturns() async {
        let log = ReasoningRequestLog()
        let model = await makeModel(log: log)
        let modelA = PrismModelKey(providerID: "fixture-provider", modelID: "model-a")
        let modelB = PrismModelKey(providerID: "fixture-provider", modelID: "model-b")

        model.selectModel(providerID: "fixture-provider", modelID: "model-a")
        XCTAssertEqual(model.currentReasoningModelKey, modelA)
        XCTAssertEqual(model.reasoningLevel, .medium, "A chat starts at the general medium level")
        XCTAssertFalse(model.hasReasoningOverride(for: modelA))

        model.setReasoningLevel(.high, forModel: modelA)
        XCTAssertEqual(model.reasoningLevel, .high)
        XCTAssertTrue(model.hasReasoningOverride(for: modelA))
        XCTAssertEqual(model.selectedSession?.reasoningLevelsByModel[modelA], .high)
        XCTAssertEqual(model.selectedSession?.reasoningLevel, .medium, "The chat default stays untouched")

        model.selectModel(providerID: "fixture-provider", modelID: "model-b")
        XCTAssertEqual(model.currentReasoningModelKey, modelB)
        XCTAssertEqual(model.reasoningLevel, .medium, "A model without its own entry uses the chat default")

        model.selectModel(providerID: "fixture-provider", modelID: "model-a")
        XCTAssertEqual(model.reasoningLevel, .high, "The level chosen for this model comes back")
    }

    func testModelLevelsAreScopedToTheChatAndANewChatStartsAtMedium() async {
        let log = ReasoningRequestLog()
        let model = await makeModel(log: log)
        let modelA = PrismModelKey(providerID: "fixture-provider", modelID: "model-a")

        model.selectModel(providerID: "fixture-provider", modelID: "model-a")
        model.setReasoningLevel(.xhigh, forModel: modelA)
        let firstChatID = model.selectedSessionID

        model.sendText = "draft before a new chat"
        model.newChatInCurrentTab()
        XCTAssertNotEqual(model.selectedSessionID, firstChatID)
        XCTAssertTrue(model.isReasoningEnabled, "A new chat always starts with reasoning on")
        XCTAssertEqual(model.reasoningLevel, .medium, "A new chat starts at med")
        XCTAssertFalse(model.hasReasoningOverride(for: modelA))

        model.selectSession(id: firstChatID)
        XCTAssertEqual(model.reasoningLevel, .xhigh, "Returning to the chat restores the model's level")
    }

    func testSwitchingReasoningOffOnlyTouchesTheSelectedModel() async {
        let log = ReasoningRequestLog()
        let model = await makeModel(log: log)
        let modelA = PrismModelKey(providerID: "fixture-provider", modelID: "model-a")
        let modelB = PrismModelKey(providerID: "fixture-provider", modelID: "model-b")

        model.selectModel(providerID: "fixture-provider", modelID: "model-a")
        model.setReasoningEnabled(false, forModel: modelA)
        XCTAssertEqual(model.reasoningLevel, .off)
        XCTAssertFalse(model.isReasoningEnabled)
        XCTAssertEqual(model.reasoningState.effectiveLevel, .off)
        XCTAssertEqual(PrismReasoningPopoverLayout(state: model.reasoningState).isLevelListActive, false)

        model.selectModel(providerID: "fixture-provider", modelID: "model-b")
        XCTAssertEqual(model.reasoningLevel, .medium, "The other model keeps the chat default")
        XCTAssertTrue(model.isReasoningEnabled)

        model.selectModel(providerID: "fixture-provider", modelID: "model-a")
        XCTAssertEqual(model.reasoningLevel, .off, "Off is remembered for this model")

        model.setReasoningEnabled(true, forModel: modelA)
        XCTAssertEqual(model.reasoningLevel, .medium, "Turning the switch back on starts from med")
        XCTAssertEqual(model.reasoningState.effectiveLevel, .medium)
        XCTAssertEqual(model.reasoningLevel(for: modelB), .medium)
    }

    func testChosenModelLevelTravelsWithTheNextRequest() async {
        let log = ReasoningRequestLog()
        let model = await makeModel(log: log)

        model.selectModel(providerID: "fixture-provider", modelID: "model-b")
        model.setReasoningLevel(.max, forModel: PrismModelKey(providerID: "fixture-provider", modelID: "model-b"))
        model.sendText = "Ответь максимально глубоко"

        model.submit()
        await waitUntilIdle(model)

        let execution = await log.first(method: "prism.execute")
        XCTAssertEqual(execution?.params["reasoning_level"] as? String, "max")
        let workspace = execution?.params["workspace"] as? [String: Any]
        let selection = workspace?["model_selection"] as? [String: Any]
        XCTAssertEqual(selection?["provider"] as? String, "fixture-provider")
        XCTAssertEqual(selection?["model"] as? String, "model-b")
    }

    // MARK: - About sheet

    func testVersionSheetHasNoSimulatedUpdateButton() throws {
        for file in ["Views.swift", "ChineseLocalizations.swift"] {
            let source = try sourceText(file)
            XCTAssertFalse(
                source.contains("Simulate update notification"),
                "The simulated update button must be gone from \(file)"
            )
            XCTAssertFalse(
                source.contains("Имитация уведомления новой версии"),
                "The simulated update button must be gone from \(file)"
            )
            XCTAssertFalse(source.contains("showsSimulatedUpdateBanner"), "Its banner state must be gone from \(file)")
        }

        // The update check itself stays: only the demo button was removed.
        XCTAssertEqual(
            PrismUpdateChecker.check(current: PrismVersionInfo(version: "0.1.4.6", build: "172")),
            .noUpdates
        )
    }

    // MARK: - Fixtures

    private func makeModel(log: ReasoningRequestLog) async -> PrismAppModel {
        let service = PrismCoreServiceClient { request in
            await log.append(request)
            switch request.method {
            case "prism.model.catalog":
                return [
                    "provider": "fixture-provider",
                    "model": "model-a",
                    "providers": [[
                        "slug": "fixture-provider",
                        "name": "Fixture provider",
                        "models": ["model-a", "model-b"],
                        "authenticated": true,
                        "is_current": true
                    ]]
                ]
            case "session.create":
                return ["session_id": "runtime-reasoning", "stored_session_id": "stored-reasoning"]
            case "session.list":
                return ["sessions": [[String: Any]]()]
            case "prism.capabilities.list":
                return ["modes": CoreModeID.allCases.map { ["mode_id": $0.coreModeID, "capabilities": [String]()] }]
            case "prism.execute":
                return ["status": "success", "final_answer": "done"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return Self.unavailableUsage
            default:
                throw PrismCoreServiceError.invalidResponse("unexpected test RPC: \(request.method)")
            }
        }
        let model = PrismAppModel(service: service, preferences: makeIsolatedPrismPreferences().defaults)
        await model.refreshModelCatalog()
        return model
    }

    private func waitUntilIdle(_ model: PrismAppModel) async {
        for _ in 0..<300 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
    }

    private func waitUntil(
        timeout: TimeInterval = 2,
        _ condition: @MainActor () -> Bool
    ) async -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if condition() { return true }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        return condition()
    }

    private func sourceText(_ fileName: String) throws -> String {
        try String(contentsOf: sourceDirectory().appendingPathComponent(fileName), encoding: .utf8)
    }

    private func sourceDirectory() -> URL {
        URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("Sources/PrismMacOS", isDirectory: true)
    }

    /// Body of a `private struct <name>: View { … }` declaration.
    private func structBody(named name: String, in source: String) -> String? {
        guard let start = source.range(of: "private struct \(name): View {") else { return nil }
        let rest = source[start.upperBound...]
        guard let end = rest.range(of: "\nprivate struct ") else { return String(rest) }
        return String(rest[..<end.lowerBound])
    }
}
