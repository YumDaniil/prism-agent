import XCTest
@testable import PrismMacOS

@MainActor
final class Stage12NativeUITests: XCTestCase {
    func testInAppShortcutsToggleSettingsAndCommandCenterOverlays() {
        let model = makeIsolatedPrismAppModel(service: PrismCoreServiceClient { _ in [:] })

        model.openSettings()
        XCTAssertEqual(model.activeOverlay, .settings)
        model.openSettings()
        XCTAssertNil(model.activeOverlay)

        model.openCommandCenter()
        XCTAssertEqual(model.activeOverlay, .commandCenter)
        model.openCommandCenter()
        XCTAssertNil(model.activeOverlay)

        model.openSettings()
        model.openCommandCenter()
        XCTAssertEqual(model.activeOverlay, .commandCenter)
        model.closeOverlay()
        XCTAssertNil(model.activeOverlay)
    }

    func testLocalNativeLaunchSkipsGatewayRequests() async {
        let calls = Stage12RPCCapture()
        let service = PrismCoreServiceClient { request in
            await calls.append(request.method)
            return ["sessions": []]
        }
        let model = makeIsolatedPrismAppModel(service: service)

        let shouldExitAfterViewAppears = await PrismSmokeRunner.prepareNativeUILaunch(
            model,
            arguments: ["PrismMacOS", "--ui-smoke"]
        )

        XCTAssertTrue(shouldExitAfterViewAppears)
        XCTAssertFalse(model.isRefreshingSessions)
        let observedMethods = await calls.snapshot()
        XCTAssertEqual(observedMethods, [])
    }

    func testVisualPreviewLaunchSkipsGatewayRequestsWithoutExiting() async {
        let calls = Stage12RPCCapture()
        let service = PrismCoreServiceClient { request in
            await calls.append(request.method)
            return ["sessions": []]
        }
        let model = makeIsolatedPrismAppModel(service: service)

        let shouldExitAfterViewAppears = await PrismSmokeRunner.prepareNativeUILaunch(
            model,
            arguments: ["PrismMacOS", "--ui-preview"]
        )

        XCTAssertFalse(shouldExitAfterViewAppears)
        XCTAssertFalse(model.isRefreshingSessions)
        let observedMethods = await calls.snapshot()
        XCTAssertEqual(observedMethods, [])
    }

    func testCoreHandshakeUsesCapabilityRPCAndPublishesConnectedState() async throws {
        let calls = Stage12RPCCapture()
        let suiteName = "PrismStage12CoreHandshake-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { request in
            await calls.append(request.method)
            switch request.method {
            case "prism.approvals.set_auto_approve":
                return [
                    "enabled": request.params["enabled"] as? Bool ?? false,
                    "scope": "all_actions",
                ]
            default:
                return ["modes": [["mode_id": "universal", "capabilities": ["web_search", "web_extract"]]]]
            }
        }
        let model = PrismAppModel(service: service, preferences: preferences, isUIPreview: true)

        XCTAssertFalse(model.hasCompletedCoreHandshake)
        try await model.connectToCore()

        XCTAssertTrue(model.hasCompletedCoreHandshake)
        XCTAssertTrue(service.status.isConnected)
        let observedMethods = await calls.snapshot()
        XCTAssertEqual(observedMethods, ["prism.capabilities.list", "prism.approvals.set_auto_approve"])
    }

    func testLaunchPreferenceCanDisableSessionRefresh() async {
        let calls = Stage12RPCCapture()
        let service = PrismCoreServiceClient { request in
            await calls.append(request.method)
            return ["sessions": []]
        }
        let suiteName = "PrismStage12LaunchPreference-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.refreshSessionsOnLaunch = false

        let shouldExitAfterViewAppears = await PrismSmokeRunner.prepareNativeUILaunch(
            model,
            arguments: ["PrismMacOS"]
        )

        XCTAssertFalse(shouldExitAfterViewAppears)
        let observedMethods = await calls.snapshot()
        XCTAssertEqual(observedMethods, [])
    }

    func testNormalNativeLaunchStillRefreshesSessions() async {
        let calls = Stage12RPCCapture()
        let service = PrismCoreServiceClient { request in
            await calls.append(request.method)
            return ["sessions": []]
        }
        let suiteName = "PrismStage12NormalLaunch-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: service, preferences: preferences)

        await PrismCoreStartupCoordinator.refreshSessionsOnLaunchIfNeeded(
            model: model,
            arguments: ["PrismMacOS"]
        )
        let shouldExitAfterViewAppears = await PrismSmokeRunner.prepareNativeUILaunch(
            model,
            arguments: ["PrismMacOS"]
        )

        XCTAssertFalse(shouldExitAfterViewAppears)
        let observedMethods = await calls.snapshot()
        XCTAssertEqual(observedMethods, ["session.list"])
    }

    func testRepeatedLaunchTasksShareOneRefreshWhileManualRefreshRemainsAvailable() async {
        let calls = Stage12RPCCapture()
        let service = PrismCoreServiceClient { request in
            await calls.append(request.method)
            return ["sessions": []]
        }
        let suiteName = "PrismStage12LaunchRefreshOnce-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: service, preferences: preferences)

        for _ in 0..<3 {
            await PrismCoreStartupCoordinator.refreshSessionsOnLaunchIfNeeded(
                model: model,
                arguments: ["PrismMacOS"]
            )
        }

        let launchMethods = await calls.snapshot()
        XCTAssertEqual(launchMethods, ["session.list"], "Repeated window tasks/reconnects must share one launch refresh")

        await model.refreshSessions()
        let methodsAfterManualRefresh = await calls.snapshot()
        XCTAssertEqual(methodsAfterManualRefresh, ["session.list", "session.list"], "The explicit manual refresh remains independent")
    }

    func testExactlyFiveCoreModesRouteToTheirSupportedCoreActions() async {
        let expectedModes = ["universal", "coder-mini", "research", "automation", "documents"]
        let expectedCoreIDs = ["universal", "coder", "research", "automation", "documents"]
        XCTAssertEqual(CoreModeID.allCases.map(\.rawValue), expectedModes)
        XCTAssertEqual(CoreModeID.allCases.map(\.title), ["Universal", "Coder Mini", "Research", "Automation", "Documents"])
        XCTAssertEqual(PrismAppModel.coreModes.map { $0.id.rawValue }, expectedModes)
        XCTAssertTrue(PrismAppModel.coreModes.allSatisfy(\.isExecutable))
        XCTAssertEqual(CoreModeID.allCases.map(\.coreModeID), expectedCoreIDs)

        let routes = Stage12ModeCapture()
        for mode in CoreModeID.allCases {
            let service = PrismCoreServiceClient { request in
                switch request.method {
                case "prism.capabilities.list":
                    let modes: [[String: Any]] = expectedCoreIDs.map { modeID in
                        ["mode_id": modeID, "capabilities": [String]()]
                    }
                    return ["modes": modes]
                case "prism.usage.snapshot":
                    return [
                        "source": "local_runtime", "scope": "session", "available": false, "model": "",
                        "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                        "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
                    ]
                case "session.create":
                    return ["session_id": "runtime-\(mode.rawValue)", "stored_session_id": "stored-\(mode.rawValue)"]
                case "prism.execute":
                    await routes.append(
                        modeID: request.params["mode_id"] as? String,
                        capabilities: request.params["capabilities"] as? [String]
                    )
                    return ["status": "success", "final_answer": "Mode route verified"]
                case "session.history":
                    return ["count": 0, "messages": []]
                default:
                    XCTFail("Unexpected Gateway method: \(request.method)")
                    return [:]
                }
            }
            let model = makeIsolatedPrismAppModel(service: service)
            model.select(mode: mode)
            model.sendText = "Verify mode route"
            model.submit()
            for _ in 0..<200 where model.isSending {
                try? await Task.sleep(nanoseconds: 10_000_000)
            }
            XCTAssertFalse(model.isSending)
            XCTAssertNil(model.errorText)
        }

        let observedRoutes = await routes.snapshot()
        XCTAssertEqual(observedRoutes.map(\.modeID), expectedCoreIDs)
        XCTAssertEqual(observedRoutes.map(\.capabilities), Array(repeating: [], count: 5))
    }

    func testCoderMaxIsNotASelectableCoreMode() {
        let destination = PrismAppModel.developmentDestination
        XCTAssertEqual(destination.title, "Coder Max")
        XCTAssertFalse(destination.isExecutable)
        XCTAssertEqual(destination.note, "In development")
        XCTAssertFalse(PrismAppModel.coreModes.contains { $0.id.title == destination.title })
    }

    func testSelectingStoredSessionPresentsAndResolvesReplayedApproval() async {
        let responses = Stage12ApprovalResponseCapture()
        let approvalParams: [String: Any] = [
            "session_id": "runtime-resumed-approval",
            "request_id": "approval-resumed-ui",
            "command": "printf resumed",
            "description": "Review the resumed action",
            "choices": ["once", "deny"]
        ]
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.resume":
                let response = await request.respondToServerRequest(
                    id: "srq-resumed-ui",
                    method: "approval",
                    params: approvalParams,
                    replayed: true
                )
                await responses.record(response)
                return ["session_id": "runtime-resumed-approval", "session_key": "stored-resumed-approval"]
            case "session.history":
                XCTAssertEqual(request.params["session_id"] as? String, "runtime-resumed-approval")
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return [
                    "source": "local_runtime", "scope": "session", "available": false, "model": "",
                    "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                    "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
                ]
            default:
                XCTFail("Unexpected Gateway method: \\(request.method)")
                return [:]
            }
        }
        let model = makeIsolatedPrismAppModel(service: service)
        let stored = Session(title: "Pending approval", mode: .universal, storedID: "stored-resumed-approval")
        model.sessions.append(stored)

        model.selectSession(id: stored.id)
        for _ in 0..<200 where model.approvalRequests.isEmpty {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        let approval = model.approvalRequests.first
        XCTAssertEqual(approval?.serverRequestID, "srq-resumed-ui")
        XCTAssertEqual(approval?.sessionID, "runtime-resumed-approval")
        XCTAssertTrue(approval?.replayed ?? false)
        let pendingResponse = await responses.snapshot()
        XCTAssertNil(pendingResponse)

        model.respondToApproval(serverRequestID: "srq-resumed-ui", choice: .deny)
        for _ in 0..<200 where model.isLoadingSession {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }

        let response = await responses.snapshot()
        XCTAssertEqual(response?["choice"] as? String, "deny")
        XCTAssertFalse(model.isLoadingSession)
        XCTAssertTrue(model.approvalRequests.isEmpty)
        XCTAssertNil(model.sessionStateError)
    }

    private func makeModelWithPendingApproval(
        responses: Stage12ApprovalResponseCapture
    ) async -> (PrismAppModel, UUID, UUID, String, UserDefaults) {
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.resume":
                let response = await request.respondToServerRequest(
                    id: "srq-cross-chat",
                    method: "approval",
                    params: [
                        "session_id": "runtime-approval-owner",
                        "request_id": "approval-cross-chat",
                        "command": "printf owner-only",
                        "description": "Owner chat approval",
                        "choices": ["once", "deny"]
                    ],
                    replayed: true
                )
                await responses.record(response)
                return ["session_id": "runtime-approval-owner", "session_key": "stored-approval-owner"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return [
                    "source": "local_runtime", "scope": "session", "available": false, "model": "",
                    "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                    "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
                ]
            default:
                XCTFail("Unexpected Gateway method in approval fixture")
                return [:]
            }
        }
        let suiteName = "PrismStage12ApprovalOwner-" + UUID().uuidString
        let preferences = UserDefaults(suiteName: suiteName)!
        preferences.removePersistentDomain(forName: suiteName)
        let model = PrismAppModel(service: service, preferences: preferences)
        model.addSession()
        let otherID = model.selectedSessionID
        let owner = Session(title: "Approval owner", mode: .universal, storedID: "stored-approval-owner")
        model.sessions.append(owner)
        model.selectSession(id: owner.id)
        for _ in 0..<200 where model.approvalRequests.isEmpty {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertEqual(model.approvalRequests.count, 1)
        XCTAssertEqual(model.approvalRequests.first?.serverRequestID, "srq-cross-chat")
        return (model, owner.id, otherID, suiteName, preferences)
    }

    func testApprovalCardsAreScopedToSelectedChat() async {
        let responses = Stage12ApprovalResponseCapture()
        let (model, ownerID, otherID, suiteName, preferences) = await makeModelWithPendingApproval(responses: responses)
        defer { preferences.removePersistentDomain(forName: suiteName) }

        XCTAssertEqual(model.approvalRequests.map(\.serverRequestID), ["srq-cross-chat"])
        XCTAssertTrue(model.showApproval)

        model.selectSession(id: otherID)
        model.respondToApproval(serverRequestID: "srq-cross-chat", choice: .once)
        for _ in 0..<20 {
            if await responses.snapshot() != nil { break }
            try? await Task.sleep(nanoseconds: 5_000_000)
        }
        let crossChatResponse = await responses.snapshot()
        XCTAssertNil(crossChatResponse, "A non-owner chat must not resolve the pending action")
        XCTAssertTrue(model.approvalRequests.isEmpty, "Another chat must not display the owner's approval card")
        XCTAssertFalse(model.showApproval, "An approval card must not remain visible in another chat")

        model.selectSession(id: ownerID)
        model.respondToApproval(serverRequestID: "srq-cross-chat", choice: .deny)
        for _ in 0..<200 where model.isLoadingSession {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        let response = await responses.snapshot()
        XCTAssertEqual(response?["choice"] as? String, "deny")
    }

    func testRefreshingAwayPendingApprovalOwnerDoesNotShowFallbackInAnotherChat() async {
        let remoteSessions = Stage12StoredSessionCapture([
            Stage12StoredSessionFixture(id: "stored-approval-owner", title: "Approval owner"),
            Stage12StoredSessionFixture(id: "stored-other-chat", title: "Other chat")
        ])
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.list":
                let rows = await remoteSessions.snapshot().map { row -> [String: Any] in
                    ["id": row.id, "title": row.title]
                }
                return ["sessions": rows]
            case "prism.capabilities.list":
                return ["modes": [["mode_id": "universal", "capabilities": [String]()]]]
            case "prism.execute":
                return [
                    "status": "pending_approval", "final_answer": "",
                    "pending_approvals": ["owner-only approval details"],
                    "tool_calls": [String](), "side_effects": [String]()
                ]
            case "session.history":
                return ["count": 0, "messages": []]
            case "prism.usage.snapshot":
                return [
                    "source": "local_runtime", "scope": "session", "available": false, "model": "",
                    "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0,
                    "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "api_calls": 0
                ]
            default:
                XCTFail("Unexpected Gateway method in pending-approval fixture: \(request.method)")
                return [:]
            }
        }
        let suiteName = "PrismStage12ApprovalRefresh-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: service, preferences: preferences)
        let owner = Session(
            title: "Approval owner", mode: .universal,
            runtimeID: "runtime-approval-owner", storedID: "stored-approval-owner",
            messages: [PrismTranscriptMessage(role: "user", text: "Previous owner message")]
        )
        let other = Session(
            title: "Other chat", mode: .universal,
            runtimeID: "runtime-other-chat", storedID: "stored-other-chat",
            messages: [PrismTranscriptMessage(role: "user", text: "Other chat message")]
        )
        model.sessions = [owner, other]
        model.selectSession(id: other.id)
        model.answerText = "Other chat's visible answer"
        model.resultStatus = .partial
        model.selectSession(id: owner.id)
        model.sendText = "Request owner approval"
        model.submit()
        for _ in 0..<200 where model.pendingApprovals.isEmpty {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertEqual(model.pendingApprovals, ["owner-only approval details"])
        XCTAssertTrue(model.showApproval)

        await remoteSessions.replace(with: [
            Stage12StoredSessionFixture(id: "stored-other-chat", title: "Other chat")
        ])
        await model.refreshSessions()

        XCTAssertEqual(model.selectedSession?.storedID, "stored-other-chat")
        XCTAssertTrue(model.pendingApprovals.isEmpty, "A removed chat's fallback must not appear in the selected chat")
        XCTAssertFalse(model.showApproval, "A removed chat's approval notice must not remain visible")
        XCTAssertEqual(model.answerText, "Other chat's visible answer", "Refreshing chats must preserve another chat's displayed answer")
        XCTAssertEqual(model.resultStatus, .partial, "Refreshing chats must preserve another chat's status")
    }

    func testRefreshingAwayApprovalOwnerDeniesRequestAndStaleChatCannotApprove() async {
        let responses = Stage12ApprovalResponseCapture()
        let remoteSessions = Stage12StoredSessionCapture([])
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.resume":
                let response = await request.respondToServerRequest(
                    id: "srq-deleted-owner",
                    method: "approval",
                    params: [
                        "session_id": "runtime-deleted-owner",
                        "request_id": "approval-deleted-owner",
                        "command": "printf owner-only",
                        "description": "Deleted owner's action",
                        "choices": ["once", "deny"]
                    ],
                    replayed: true
                )
                await responses.record(response)
                return ["session_id": "runtime-deleted-owner", "session_key": "stored-deleted-owner"]
            case "session.history":
                return ["count": 0, "messages": []]
            case "session.list":
                let rows = await remoteSessions.snapshot().map { row -> [String: Any] in
                    ["id": row.id, "title": row.title]
                }
                return ["sessions": rows]
            default:
                XCTFail("Unexpected Gateway method in deleted-approval fixture: \(request.method)")
                return [:]
            }
        }
        let suiteName = "PrismStage12DeletedApproval-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: service, preferences: preferences)
        let other = Session(
            title: "Other chat", mode: .universal,
            messages: [PrismTranscriptMessage(role: "user", text: "Other chat message")]
        )
        let owner = Session(title: "Deleted owner", mode: .universal, storedID: "stored-deleted-owner")
        model.sessions = [other, owner]
        model.selectSession(id: owner.id)
        for _ in 0..<200 where model.approvalRequests.isEmpty {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertEqual(model.approvalRequests.map(\.serverRequestID), ["srq-deleted-owner"])

        await model.refreshSessions()

        XCTAssertFalse(model.sessions.contains { $0.id == owner.id })
        XCTAssertEqual(model.selectedSessionID, other.id)
        XCTAssertTrue(model.approvalRequests.isEmpty)
        XCTAssertFalse(model.showApproval, "A removed chat's approval must not remain visible")
        model.respondToApproval(serverRequestID: "srq-deleted-owner", choice: .once)
        model.selectedSessionID = owner.id
        model.respondToApproval(serverRequestID: "srq-deleted-owner", choice: .once)
        for _ in 0..<200 {
            if await responses.snapshot() != nil { break }
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        let response = await responses.snapshot()

        XCTAssertEqual(
            response?["choice"] as? String,
            "deny",
            "A request owned by a removed chat must fail closed, never accept another chat's approval"
        )
    }

    func testSettingsControlsPersistAndApplyAcrossModelReload() {
        let suiteName = "PrismStage12UITests-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { _ in [:] }
        let model = PrismAppModel(service: service, preferences: preferences)

        model.accent = .violet
        model.customAccentHex = "#568DE8"
        model.language = .english

        XCTAssertEqual(model.theme.accent, "#568DE8")
        XCTAssertEqual(model.language.localized(russian: "Настройки", english: "Settings"), "Settings")
        XCTAssertEqual(preferences.string(forKey: "prism.accent"), AccentPreset.violet.rawValue)
        XCTAssertEqual(preferences.string(forKey: "prism.customAccentHex"), "#568DE8")
        XCTAssertEqual(preferences.string(forKey: "prism.language"), AppLanguage.english.rawValue)

        let reloaded = PrismAppModel(service: service, preferences: preferences)
        XCTAssertEqual(reloaded.accent, .violet)
        XCTAssertEqual(reloaded.customAccentHex, "#568DE8")
        XCTAssertEqual(reloaded.language, .english)
        XCTAssertEqual(reloaded.theme.accent, "#568DE8")
    }

    func testExpandedWorkspaceSettingsPersistAcrossModelReload() {
        let suiteName = "PrismStage12ExpandedSettings-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let service = PrismCoreServiceClient { _ in [:] }
        let model = PrismAppModel(service: service, preferences: preferences)

        model.defaultMode = .research
        model.refreshSessionsOnLaunch = false
        model.showSidebarOnLaunch = false
        model.autoScrollToLatest = false
        model.composerMaximumLines = 4
        model.messageFontSize = 16

        let reloaded = PrismAppModel(service: service, preferences: preferences)
        XCTAssertEqual(reloaded.defaultMode, .research)
        XCTAssertFalse(reloaded.refreshSessionsOnLaunch)
        XCTAssertFalse(reloaded.showSidebarOnLaunch)
        XCTAssertFalse(reloaded.autoScrollToLatest)
        XCTAssertEqual(reloaded.composerMaximumLines, 4)
        XCTAssertEqual(reloaded.messageFontSize, 16)
        XCTAssertEqual(reloaded.selectedMode, .research)
    }

    func testNewSessionUsesPersistedDefaultMode() async {
        let service = PrismCoreServiceClient { request in
            switch request.method {
            case "session.create":
                return ["session_id": "runtime-default-mode", "stored_session_id": "stored-default-mode"]
            case "session.history":
                return ["count": 0, "messages": []]
            default:
                XCTFail("Unexpected Gateway method: \\(request.method)")
                return [:]
            }
        }
        let suiteName = "PrismStage12DefaultMode-\(UUID().uuidString)"
        let preferences = UserDefaults(suiteName: suiteName)!
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let model = PrismAppModel(service: service, preferences: preferences)
        model.select(mode: .research)
        model.defaultMode = .documents

        model.sendText = "draft before a new chat"
        model.addSession()

        XCTAssertEqual(model.selectedMode, .documents)
        XCTAssertEqual(model.selectedSession?.mode, .documents)
        for _ in 0..<200 where model.isCreatingSession {
            try? await Task.sleep(nanoseconds: 10_000_000)
        }
        XCTAssertFalse(model.isCreatingSession)
        XCTAssertNil(model.errorText)
    }

    func testNativeAccentPaletteMatchesApprovedPrototypeAndValidatesCustomHex() {
        let expected = [
            "#D6D6D6", "#E05252", "#ED7748", "#D4AE70", "#E3CF58",
            "#A7C95C", "#57B77B", "#45C3A0", "#36B5AD", "#43B9D1",
            "#568DE8", "#6875DF", "#9B7BEA", "#BF6FDB", "#E678A2"
        ]
        XCTAssertEqual(AccentPreset.allCases.count, 15)
        XCTAssertEqual(AccentPreset.allCases.map { ThemeTokens.forPreset($0).accent }, expected)
        XCTAssertEqual(ThemeTokens.custom(hex: " #aabbcc ")?.accent, "#AABBCC")
        XCTAssertNil(ThemeTokens.custom(hex: "#GGGGGG"))
    }
}

private actor Stage12RPCCapture {
    private var methods: [String] = []

    func append(_ method: String) {
        methods.append(method)
    }

    func snapshot() -> [String] {
        methods
    }
}

private actor Stage12ModeCapture {
    struct Route: Equatable {
        let modeID: String?
        let capabilities: [String]?
    }

    private var routes: [Route] = []

    func append(modeID: String?, capabilities: [String]?) {
        routes.append(Route(modeID: modeID, capabilities: capabilities))
    }

    func snapshot() -> [Route] {
        routes
    }
}

private actor Stage12ApprovalResponseCapture {
    private var response: [String: Any]?

    func record(_ response: [String: Any]?) {
        self.response = response
    }

    func snapshot() -> [String: Any]? {
        response
    }
}

private struct Stage12StoredSessionFixture: Sendable {
    let id: String
    let title: String
}

private actor Stage12StoredSessionCapture {
    private var sessions: [Stage12StoredSessionFixture]

    init(_ sessions: [Stage12StoredSessionFixture]) {
        self.sessions = sessions
    }

    func replace(with sessions: [Stage12StoredSessionFixture]) {
        self.sessions = sessions
    }

    func snapshot() -> [Stage12StoredSessionFixture] {
        sessions
    }
}
