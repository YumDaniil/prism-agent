import XCTest
@testable import PrismMacOS

private actor ToolCapabilityRequestRecorder {
    private var capabilities: [String] = []
    private var workspaceRoot: String?
    private var approvalChoice: String?

    func record(_ values: [String], workspaceRoot: String?) {
        capabilities = values
        self.workspaceRoot = workspaceRoot
    }

    func snapshot() -> [String] {
        capabilities
    }

    func workspaceRootSnapshot() -> String? {
        workspaceRoot
    }

    func recordApprovalChoice(_ choice: String?) {
        approvalChoice = choice
    }

    func approvalChoiceSnapshot() -> String? {
        approvalChoice
    }
}

@MainActor
final class ToolAccessSettingsTests: XCTestCase {
    func testCapabilityCatalogProvidesSeveralScopedControlsForEveryCoreMode() {
        let counts = CoreModeID.allCases.map { PrismToolCapabilityOption.options(for: $0).count }

        // Universal and Coder additionally offer the "delegate" capability:
        // subagents are part of those two modes, not of the other three.
        XCTAssertEqual(counts, [9, 6, 9, 11, 5])
        XCTAssertEqual(counts.reduce(0, +), 40)
        let filesystemCapabilities: Set<String> = ["file_read", "file_write", "file_delete"]
        for mode in CoreModeID.allCases {
            let capabilities = Set(PrismToolCapabilityOption.options(for: mode).map(\.id))
            XCTAssertTrue(
                filesystemCapabilities.isSubset(of: capabilities),
                "\(mode) must expose read, write, and delete filesystem capabilities"
            )
        }
        let universalCapabilities = Set(PrismToolCapabilityOption.options(for: .universal).map(\.id))
        XCTAssertTrue(universalCapabilities.contains("web_search"))
        XCTAssertTrue(universalCapabilities.contains("web_extract"))
        XCTAssertFalse(universalCapabilities.contains("terminal_execute"))
        let automationCapabilities = Set(PrismToolCapabilityOption.options(for: .automation).map(\.id))
        XCTAssertTrue(automationCapabilities.contains("terminal_execute"))
        XCTAssertFalse(universalCapabilities.contains("browser"))
    }

    func testCoreModeCatalogsExposeFullFilesystemAccessAndPreserveOtherCapabilities() {
        let capabilitiesByMode = Dictionary(uniqueKeysWithValues: CoreModeID.allCases.map { mode in
            (mode, PrismToolCapabilityOption.options(for: mode).map(\.id))
        })

        XCTAssertEqual(capabilitiesByMode[.coderMini], [
            "file_read", "file_write", "file_delete", "memory_read", "session_state_read", "delegate"
        ])
        XCTAssertEqual(capabilitiesByMode[.universal], [
            "file_read", "file_write", "file_delete",
            "web_search", "web_extract", "memory_read", "memory_write", "session_state_read", "delegate"
        ])
        XCTAssertEqual(capabilitiesByMode[.research], [
            "file_read", "file_write", "file_delete", "web_search", "web_extract", "browser", "memory_read", "memory_write", "session_state_read"
        ])
        XCTAssertEqual(capabilitiesByMode[.automation], [
            "file_read", "file_write", "file_delete", "terminal_execute", "memory_read", "memory_write",
            "session_state_read", "mcp_external", "network_write", "publish", "schedule"
        ])
        XCTAssertEqual(capabilitiesByMode[.documents], [
            "file_read", "file_write", "file_delete", "document_read", "document_write"
        ])
    }

    func testDisabledCapabilityIsRemovedWithoutAddingAnyOtherCapability() throws {
        let suiteName = "PrismToolAccess-" + UUID().uuidString
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: PrismCoreServiceClient { _ in [:] }, preferences: preferences)

        XCTAssertTrue(model.isToolCapabilityEnabled("memory_read", for: .coderMini))
        model.setToolCapabilityEnabled(false, capabilityID: "memory_read", for: .coderMini)
        model.setToolCapabilityEnabled(false, capabilityID: "web_search", for: .coderMini)

        XCTAssertEqual(
            model.filteredToolCapabilities(["file_read", "memory_read", "session_state_read"], for: .coderMini),
            ["file_read", "session_state_read"]
        )
        XCTAssertEqual(model.disabledToolCapabilityIDs(for: .coderMini), ["memory_read"])
        XCTAssertTrue(model.isToolCapabilityEnabled("file_read", for: .coderMini))
    }

    func testLocalCapabilitiesUseTheDefaultWholeFilesystemScope() {
        let suiteName = "PrismWholeFilesystemCapabilityScope-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: PrismCoreServiceClient { _ in [:] }, preferences: preferences)
        let offered = [
            "file_read", "file_write", "file_delete", "terminal_readonly", "terminal_execute",
            "memory_read", "memory_write", "session_state_read", "mcp_external", "network_write", "publish"
        ]

        XCTAssertEqual(model.selectedWorkspaceURL?.path, "/")
        XCTAssertEqual(
            model.filteredToolCapabilities(offered, for: .coderMini),
            ["file_read", "file_write", "file_delete", "memory_read", "session_state_read"]
        )
    }

    func testCapabilityPreferencesPersistAndCanBeRestoredToDefaults() {
        let suiteName = "PrismToolAccessPersistence-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { _ in [:] }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.setToolCapabilityEnabled(false, capabilityID: "file_write", for: .universal)
        model.setToolCapabilityEnabled(false, capabilityID: "memory_write", for: .universal)

        let reloaded = PrismAppModel(service: service, preferences: preferences)
        XCTAssertFalse(reloaded.isToolCapabilityEnabled("file_write", for: .universal))
        XCTAssertFalse(reloaded.isToolCapabilityEnabled("memory_write", for: .universal))
        XCTAssertTrue(reloaded.isToolCapabilityEnabled("file_read", for: .universal))

        reloaded.resetToolCapabilities(for: .universal)
        XCTAssertTrue(reloaded.isToolCapabilityEnabled("file_write", for: .universal))
        XCTAssertTrue(reloaded.isToolCapabilityEnabled("memory_write", for: .universal))
    }

    func testConversationDisplayPreferencesPersistWithBackwardCompatibleDefaults() {
        let suiteName = "PrismConversationDisplay-" + UUID().uuidString
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { _ in [:] }
        let model = PrismAppModel(service: service, preferences: preferences)

        XCTAssertFalse(model.showMessageTimestamps)
        XCTAssertTrue(model.showToolMessages)
        XCTAssertTrue(model.showLiveResponse)
        model.showMessageTimestamps = true
        model.showToolMessages = false
        model.showLiveResponse = false

        let reloaded = PrismAppModel(service: service, preferences: preferences)
        XCTAssertTrue(reloaded.showMessageTimestamps)
        XCTAssertFalse(reloaded.showToolMessages)
        XCTAssertFalse(reloaded.showLiveResponse)
    }

    func testHiddenLiveResponseKeepsThinkingIndicatorVisible() {
        let suiteName = "PrismHiddenLiveResponse-" + UUID().uuidString
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: PrismCoreServiceClient { _ in [:] }, preferences: preferences)
        model.isSending = true
        model.streamingAnswer = "partial response"
        model.showLiveResponse = false

        XCTAssertEqual(model.visibleStreamingAnswer, "")
        XCTAssertTrue(model.showsThinkingIndicator)

        model.showLiveResponse = true
        XCTAssertEqual(model.visibleStreamingAnswer, "partial response")
        XCTAssertFalse(model.showsThinkingIndicator)
    }

    func testCoreSettingsSectionIsHiddenByDefaultAndCanBeEnabled() {
        let hiddenSections = PrismSettingsSectionID.visibleSections(showCoreSettings: false)
        let visibleSections = PrismSettingsSectionID.visibleSections(showCoreSettings: true)

        XCTAssertFalse(hiddenSections.contains(.core))
        XCTAssertTrue(visibleSections.contains(.core))
        XCTAssertFalse(PrismSettingsSectionID.allCases.contains { $0.rawValue == "connection" })
    }

    func testPrismCoreSettingsVisibilityDefaultsOffAndPersists() {
        let suiteName = "PrismCoreSettingsVisibility-" + UUID().uuidString
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { _ in [:] }
        let model = PrismAppModel(service: service, preferences: preferences)

        XCTAssertFalse(model.showsPrismCoreSettings)
        model.showsPrismCoreSettings = true

        XCTAssertTrue(PrismAppModel(service: service, preferences: preferences).showsPrismCoreSettings)
    }

    func testProviderSettingsSectionUsesRequestedRussianName() {
        let providers = PrismSettingsSectionID.providers

        XCTAssertEqual(providers.localizedTitle(in: .russian), "Провайдеры")
        XCTAssertTrue(providers.searchKeywords.localizedCaseInsensitiveContains("провайдер"))
    }

    func testSettingsSectionsExcludeConnectionAndRetainCoreOption() {
        let identifiers = PrismSettingsSectionID.allCases.map(\.rawValue)
        let expected: Set<String> = [
            "general", "sessions", "appearance", "modes", "shortcuts", "about",
            "messages", "mail", "tools", "providers", "models", "generation", "costs",
            "diagnostics", "core"
        ]

        XCTAssertEqual(identifiers.count, expected.count)
        XCTAssertEqual(Set(identifiers), expected)
    }

    func testCoreCapabilityRefreshReadsSelectedModeAndExposesInternetTools() async {
        let suiteName = "PrismCoreCapabilitySettings-" + UUID().uuidString
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { request in
            guard request.method == "prism.capabilities.list" else {
                XCTFail("Unexpected RPC method: \(request.method)")
                return [:]
            }
            return ["modes": [[
                "mode_id": "research",
                "capabilities": ["web_search", "web_extract", "browser"]
            ]]]
        }
        let model = PrismAppModel(service: service, preferences: preferences)

        await model.refreshAvailableToolCapabilities(for: .research)

        XCTAssertEqual(model.availableToolCapabilities, ["browser", "web_extract", "web_search"])
        XCTAssertEqual(model.availableToolCapabilitiesMode, .research)
        XCTAssertNil(model.availableToolCapabilitiesError)
    }

    func testToolMessageFilterIncludesBothToolRowsAndTerminalCommands() {
        XCTAssertTrue(PrismTranscriptPresentationKind.tool.isToolActivity)
        XCTAssertTrue(PrismTranscriptPresentationKind.terminalCommand.isToolActivity)
        XCTAssertFalse(PrismTranscriptPresentationKind.user.isToolActivity)
        XCTAssertFalse(PrismTranscriptPresentationKind.assistant.isToolActivity)
        XCTAssertFalse(PrismTranscriptPresentationKind.other.isToolActivity)
    }

    func testUniversalSubmissionForwardsOnlyCoreCapabilitiesWithWholeFilesystemScope() async {
        let suiteName = "PrismUniversalCoreCapabilities-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let recorder = ToolCapabilityRequestRecorder()
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.create":
                return ["session_id": "runtime-universal-core", "stored_session_id": "stored-universal-core"]
            case "prism.capabilities.list":
                return ["modes": [[
                    "mode_id": "universal",
                    "capabilities": [
                        "file_read", "file_write", "file_delete", "terminal_readonly",
                        "web_search", "web_extract", "memory_read", "memory_write", "session_state_read"
                    ]
                ]]]
            case "prism.execute":
                let workspace = request.params["workspace"] as? [String: Any]
                await recorder.record(
                    request.params["capabilities"] as? [String] ?? [],
                    workspaceRoot: workspace?["workspace_root"] as? String
                )
                return ["status": "success", "final_answer": "Core capabilities are available"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return unavailableLocalUsageSnapshotResponse()
            default:
                XCTFail("Unexpected RPC method: \(request.method)")
                return [:]
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.select(mode: .universal)
        model.sendText = "Check the available tools"
        model.submit()

        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        XCTAssertFalse(model.isSending)
        XCTAssertNil(model.errorText)
        let submittedCapabilities = await recorder.snapshot()
        let submittedWorkspaceRoot = await recorder.workspaceRootSnapshot()
        XCTAssertEqual(submittedCapabilities, [
            "file_read", "file_write", "file_delete",
            "web_search", "web_extract", "memory_read", "memory_write", "session_state_read"
        ])
        XCTAssertFalse(submittedCapabilities.contains("terminal_readonly"))
        XCTAssertFalse(submittedCapabilities.contains("terminal_execute"))
        XCTAssertEqual(submittedWorkspaceRoot, "/")
    }

    func testCoderMiniSubmissionPassesCatalogCapabilitiesAdvertisedByServer() async throws {
        let suiteName = "PrismToolAccessSubmission-" + UUID().uuidString
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let recorder = ToolCapabilityRequestRecorder()
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.create":
                return ["session_id": "runtime-tools", "stored_session_id": "stored-tools"]
            case "prism.capabilities.list":
                return ["modes": [[
                    "mode_id": "coder",
                    "capabilities": [
                        "file_read", "terminal_readonly", "memory_read", "session_state_read",
                        "file_write", "file_delete", "terminal_execute", "memory_write",
                        "mcp_external", "network_write", "publish"
                    ]
                ]]]
            case "prism.execute":
                let workspace = request.params["workspace"] as? [String: Any]
                await recorder.record(
                    request.params["capabilities"] as? [String] ?? [],
                    workspaceRoot: workspace?["workspace_root"] as? String
                )
                return ["status": "success", "final_answer": "Done"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return unavailableLocalUsageSnapshotResponse()
            default:
                XCTFail("Unexpected RPC method: \(request.method)")
                return [:]
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.select(mode: .coderMini)
        model.sendText = "Check available tools"
        model.submit()

        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        XCTAssertFalse(model.isSending)
        XCTAssertNil(model.errorText)
        let submittedCapabilities = await recorder.snapshot()
        let submittedWorkspaceRoot = await recorder.workspaceRootSnapshot()
        XCTAssertEqual(
            submittedCapabilities,
            ["file_read", "file_write", "file_delete", "memory_read", "session_state_read"]
        )
        XCTAssertEqual(submittedWorkspaceRoot, "/")
    }

    func testAutomationTerminalExecutionRetainsApprovalCallback() async throws {
        let suiteName = "PrismAutomationTerminalApproval-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let recorder = ToolCapabilityRequestRecorder()
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.create":
                return ["session_id": "runtime-automation-approval", "stored_session_id": "stored-automation-approval"]
            case "prism.capabilities.list":
                return ["modes": [[
                    "mode_id": "automation",
                    "capabilities": [
                        "file_read", "file_write", "file_delete", "terminal_execute",
                        "memory_read", "memory_write", "session_state_read", "mcp_external",
                        "network_write", "publish", "schedule"
                    ]
                ]]]
            case "prism.execute":
                let workspace = request.params["workspace"] as? [String: Any]
                let capabilities = request.params["capabilities"] as? [String] ?? []
                await recorder.record(
                    capabilities,
                    workspaceRoot: workspace?["workspace_root"] as? String
                )
                guard capabilities.contains("terminal_execute") else {
                    XCTFail("Automation execution must retain terminal_execute")
                    return ["status": "failed", "final_answer": "terminal_execute was missing"]
                }
                let approvalResponse = await request.respondToServerRequest(
                    id: "server-terminal-approval",
                    method: "approval",
                    params: [
                        "session_id": "runtime-automation-approval",
                        "request_id": "terminal-approval",
                        "command": "printf approval-review",
                        "choices": ["once", "deny"],
                        "tool_name": "terminal_execute"
                    ]
                )
                await recorder.recordApprovalChoice(approvalResponse?["choice"] as? String)
                return ["status": "success", "final_answer": "Approval was handled"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return unavailableLocalUsageSnapshotResponse()
            default:
                XCTFail("Unexpected RPC method: \(request.method)")
                return [:]
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.select(mode: .automation)
        model.sendText = "Request a terminal action"
        model.submit()

        for _ in 0..<200 where model.approvalRequests.isEmpty {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        let approval = model.approvalRequests.first
        XCTAssertEqual(approval?.serverRequestID, "server-terminal-approval")
        XCTAssertEqual(approval?.command, "printf approval-review")
        XCTAssertEqual(approval?.toolName, "terminal_execute")
        XCTAssertEqual(approval?.choices, [.once, .deny])
        XCTAssertTrue(model.showApproval)

        model.respondToApproval(serverRequestID: "server-terminal-approval", choice: .once)
        for _ in 0..<200 where model.isSending {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        XCTAssertFalse(model.isSending)
        XCTAssertNil(model.errorText)
        let submittedCapabilities = await recorder.snapshot()
        let submittedWorkspaceRoot = await recorder.workspaceRootSnapshot()
        let approvalChoice = await recorder.approvalChoiceSnapshot()
        XCTAssertTrue(submittedCapabilities.contains("terminal_execute"))
        XCTAssertEqual(approvalChoice, "once")
        XCTAssertTrue(model.approvalRequests.isEmpty)
        XCTAssertFalse(model.showApproval)
        XCTAssertEqual(submittedWorkspaceRoot, "/")
    }
}

private func unavailableLocalUsageSnapshotResponse() -> [String: Any] {
    [
        "source": "local_runtime",
        "scope": "session",
        "available": false,
        "model": "",
        "input_tokens": 0,
        "output_tokens": 0,
        "reasoning_tokens": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "api_calls": 0
    ]
}
