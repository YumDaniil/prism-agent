import AppKit
import SwiftUI
import XCTest
@testable import PrismMacOS

/// Contract for 0.1.7.14:
/// - reasoning is a separate channel and never reaches the answer body;
/// - the answer starts with one collapsed process section;
/// - the section is a chronology of events, not three fixed buckets:
///   every reasoning fragment, command and skill is its own collapsed block
///   in the order it happened;
/// - a reasoning token rebuilds no saved row and moves no scroll offset.
@MainActor
final class PrismReasoningSectionTests: XCTestCase {

    // MARK: - Fixtures

    private func pump(_ interval: TimeInterval = 0.02) {
        RunLoop.main.run(until: Date().addingTimeInterval(interval))
    }

    private func makeModel() -> PrismAppModel {
        let service = PrismCoreServiceClient { request in
            throw PrismCoreServiceError.transport("test stub: \(request.method)")
        }
        return makeIsolatedPrismAppModel(service: service)
    }

    private func terminalActivity(
        id: String = "call-1",
        result: String? = nil,
        status: PrismToolActivity.Status = .completed
    ) -> PrismToolActivity {
        PrismToolActivity(
            id: id,
            name: "prism_terminal",
            arguments: "{\n  \"command\" : \"swift test\"\n}",
            result: result,
            command: "swift test",
            status: status
        )
    }

    private func skillActivity(id: String = "call-2") -> PrismToolActivity {
        PrismToolActivity(
            id: id,
            name: "skill_view",
            arguments: "{\n  \"name\" : \"prism-agent\"\n}",
            result: "Skill loaded"
        )
    }

    /// The mixed scenario from the acceptance list:
    /// reasoning → command → reasoning → skill → answer.
    private func makeMixedProcess() -> PrismAnswerProcess {
        var log = PrismProcessEventLog()
        log.appendReasoning("Сначала проверяю ввод.")
        log.apply(terminalActivity())
        log.appendReasoning("Теперь открываю навык.")
        log.apply(skillActivity())
        return PrismAnswerProcess(events: log.events)
    }

    private func makeMessages(_ count: Int) -> [PrismTranscriptMessage] {
        (0..<count).map { index in
            if index.isMultiple(of: 2) {
                return PrismTranscriptMessage(role: "user", text: "Вопрос \(index)")
            }
            return PrismTranscriptMessage(
                role: "assistant",
                text: "Ответ \(index): список сохранённых сообщений не перестраивается.",
                reasoning: "Короткое рассуждение \(index)"
            )
        }
    }

    // MARK: - 1. Reasoning never enters the answer body

    func testReasoningDeltasNeverEnterTheAnswerBuffer() {
        var state = PrismStreamingMessageState()

        for index in 0..<120 {
            state.appendReasoning("рассуждение-\(index) ")
            state.appendAnswer(index.isMultiple(of: 2) ? "ответ " : "ещё ")
        }

        let expectedAnswer = (0..<120).map { index in
            index.isMultiple(of: 2) ? "ответ " : "ещё "
        }.joined()
        let expectedReasoning = (0..<120).map { index in "рассуждение-\(index) " }.joined()

        XCTAssertEqual(state.answer, expectedAnswer)
        XCTAssertEqual(state.reasoning, expectedReasoning)
        XCTAssertFalse(state.answer.contains("рассуждение"), "reasoning must never be appended to the answer")
        XCTAssertFalse(state.reasoning.contains("ответ"), "answer text must never be appended to reasoning")
    }

    func testInlineReasoningTagsAreSplitOutOfTheAnswer() {
        let raw = """
        <thought>Скрытое рассуждение.</thought>
        Итоговый ответ без размышления.
        <thinking>Второй блок.</thinking>
        """
        XCTAssertEqual(
            PrismAnswerText.answerOnly(raw),
            "Итоговый ответ без размышления."
        )
        XCTAssertEqual(
            PrismAnswerText.extractedReasoning(from: raw),
            "Скрытое рассуждение.\n\nВторой блок."
        )
        // Ordinary prose that merely mentions the word is not a reasoning block.
        let prose = "The word thinking appears in this sentence as normal text."
        XCTAssertEqual(PrismAnswerText.answerOnly(prose), prose)
    }

    func testCoreResultDecoderKeepsReasoningSeparateFromAnswer() throws {
        let client = PrismCoreServiceClient { _ in [:] }
        let result = try PrismCoreServiceClient.decodeCoreResult([
            "status": "success",
            "final_answer": "<thought>внутреннее</thought>Финальный ответ",
            "reasoning": "явное рассуждение"
        ])
        XCTAssertEqual(result.answer, "Финальный ответ")
        XCTAssertEqual(result.reasoning, "явное рассуждение")
        XCTAssertFalse(result.answer.contains("внутреннее"))

        let inlineOnly = try PrismCoreServiceClient.decodeCoreResult([
            "status": "success",
            "final_answer": "<thought>только рассуждение</thought>Ответ"
        ])
        XCTAssertEqual(inlineOnly.answer, "Ответ")
        XCTAssertEqual(inlineOnly.reasoning, "только рассуждение")
        _ = client
    }

    // MARK: - 2. Chronology

    func testMixedScenarioKeepsTheRealEventOrder() {
        var state = PrismStreamingMessageState()
        state.appendReasoning("Сначала проверяю ввод.")
        state.apply(terminalActivity(result: "42 tests passed"))
        state.appendReasoning("Теперь открываю навык.")
        state.apply(skillActivity())
        state.appendAnswer("Готово.")

        let process = state.process
        XCTAssertNotNil(process)
        let events = process?.events ?? []
        XCTAssertEqual(
            events.map(\.kind),
            [.reasoning, .command, .reasoning, .skill],
            "reasoning → command → reasoning → skill, not three grouped buckets"
        )
        XCTAssertEqual(events.count, 4, "a block per event")
        XCTAssertEqual(events.compactMap(\.fragmentIndex), [1, 2], "reasoning fragments are numbered in order")
        XCTAssertEqual(events[0].title(in: .russian), "Фрагмент 1")
        XCTAssertEqual(events[2].title(in: .russian), "Фрагмент 2")
        XCTAssertEqual(events[1].title(in: .russian), "Терминал")
        XCTAssertEqual(events[3].title(in: .russian), "prism-agent")
        XCTAssertEqual(events[1].activity?.result, "42 tests passed")
        XCTAssertEqual(events[3].activity?.skillName, "prism-agent")
        XCTAssertEqual(state.answer, "Готово.")
        XCTAssertFalse(state.answer.contains("проверяю"))
    }

    func testReasoningAfterAToolStartsANewFragment() {
        var state = PrismStreamingMessageState()
        state.appendReasoning("шаг 1")
        state.appendReasoning(" продолжение")
        state.apply(terminalActivity())
        state.appendReasoning("шаг 2")

        let events = state.process?.events ?? []
        XCTAssertEqual(events.count, 3)
        XCTAssertEqual(events[0].kind, .reasoning)
        XCTAssertEqual(events[0].text, "шаг 1 продолжение", "deltas of one step stay one fragment")
        XCTAssertEqual(events[1].kind, .command)
        XCTAssertEqual(events[2].fragmentIndex, 2)
    }

    func testToolCompletionUpdatesItsEventInsteadOfAddingABlock() {
        var state = PrismStreamingMessageState()
        state.apply(terminalActivity(result: nil, status: .running))
        state.apply(skillActivity())
        state.apply(terminalActivity(result: "ok", status: .completed))

        let events = state.process?.events ?? []
        XCTAssertEqual(events.count, 2, "start/complete of one call is one event")
        XCTAssertEqual(events[0].kind, .command)
        XCTAssertEqual(events[0].activity?.status, .completed)
        XCTAssertEqual(events[0].activity?.result, "ok")
        XCTAssertEqual(events[1].kind, .skill)
    }

    func testAnswerOnlyTurnHasNoProcess() {
        var state = PrismStreamingMessageState()
        state.appendAnswer("Просто ответ без процесса.")
        XCTAssertNil(state.process)
        XCTAssertTrue(state.eventLog.isEmpty)
    }

    // MARK: - 3. Collapsed by default

    func testSectionAndEveryEventStartCollapsed() {
        let process = makeMixedProcess()
        var state = PrismReasoningSectionState()
        XCTAssertFalse(state.isExpanded, "the whole process section is collapsed by default")
        XCTAssertEqual(process.events.count, 4)
        for event in process.events {
            XCTAssertFalse(state.eventIsExpanded(event.id), "\(event.id) starts collapsed")
        }

        state.toggleSection()
        XCTAssertTrue(state.isExpanded)
        for event in process.events {
            XCTAssertFalse(state.eventIsExpanded(event.id), "opening the section keeps every event collapsed")
        }

        state.toggle(process.events[0].id)
        XCTAssertTrue(state.eventIsExpanded(process.events[0].id))
        XCTAssertFalse(state.eventIsExpanded(process.events[1].id), "events expand independently")

        state.toggleSection()
        XCTAssertFalse(state.isExpanded)
        XCTAssertFalse(state.eventIsExpanded(process.events[0].id), "closing the section hides every event")
        state.toggleSection()
        XCTAssertTrue(state.eventIsExpanded(process.events[0].id), "event state survives a close/open cycle")
    }

    func testSectionAndEventCopyUsesTheRequiredRussianTitles() {
        XCTAssertEqual(
            PrismProcessSectionCopy.title(in: .russian),
            "Процесс размышления, выполненные команды и использованные навыки и инструменты"
        )
        let process = makeMixedProcess()
        XCTAssertEqual(process.events[0].typeTitle(in: .russian), "Размышление")
        XCTAssertEqual(process.events[1].typeTitle(in: .russian), "Команда")
        XCTAssertEqual(process.events[3].typeTitle(in: .russian), "Навык")
    }

    // MARK: - Hosted section

    private final class SectionStateBox: ObservableObject {
        @Published var state = PrismReasoningSectionState()
    }

    private struct SectionHarness: View {
        @ObservedObject var box: SectionStateBox
        let process: PrismAnswerProcess

        var body: some View {
            PrismReasoningSectionView(
                process: process,
                language: .russian,
                accent: "#D6D6D6",
                fontSize: 13,
                state: $box.state
            )
            .frame(width: 520)
        }
    }

    private func hostSection(
        _ box: SectionStateBox,
        process: PrismAnswerProcess
    ) -> NSHostingView<SectionHarness> {
        let host = NSHostingView(rootView: SectionHarness(box: box, process: process))
        host.frame = NSRect(x: 0, y: 0, width: 520, height: 200)
        host.layoutSubtreeIfNeeded()
        pump(0.05)
        return host
    }

    private func fittingHeight(_ host: NSView) -> CGFloat {
        host.layoutSubtreeIfNeeded()
        pump(0.02)
        return host.fittingSize.height
    }

    func testHostedSectionRendersOneCollapsedBlockPerEvent() {
        let box = SectionStateBox()
        let process = makeMixedProcess()
        let host = hostSection(box, process: process)

        PrismReasoningRenderMetrics.reset()
        let collapsedHeight = fittingHeight(host)
        XCTAssertEqual(PrismReasoningRenderMetrics.eventBodies, 0, "a collapsed section builds no event blocks")
        XCTAssertEqual(PrismReasoningRenderMetrics.reasoningBodies, 0)
        XCTAssertEqual(PrismReasoningRenderMetrics.commandBodies, 0)
        XCTAssertEqual(PrismReasoningRenderMetrics.skillsBodies, 0)

        PrismReasoningRenderMetrics.reset()
        box.state.toggleSection()
        pump(0.05)
        let openHeight = fittingHeight(host)
        XCTAssertGreaterThan(openHeight, collapsedHeight + 8, "opening the section adds one header per event")
        XCTAssertEqual(
            PrismReasoningRenderMetrics.eventBodies,
            process.events.count,
            "block count equals event count"
        )
        XCTAssertEqual(PrismReasoningRenderMetrics.reasoningBodies, 0, "event bodies stay collapsed with the section")
        XCTAssertEqual(PrismReasoningRenderMetrics.commandBodies, 0)
        XCTAssertEqual(PrismReasoningRenderMetrics.skillsBodies, 0)

        PrismReasoningRenderMetrics.reset()
        box.state.toggle(process.events[0].id)
        pump(0.05)
        let reasoningHeight = fittingHeight(host)
        XCTAssertGreaterThan(reasoningHeight, openHeight + 4, "the reasoning fragment becomes visible")
        XCTAssertGreaterThan(PrismReasoningRenderMetrics.reasoningBodies, 0)

        PrismReasoningRenderMetrics.reset()
        box.state.toggle(process.events[1].id)
        pump(0.05)
        let commandHeight = fittingHeight(host)
        XCTAssertGreaterThan(commandHeight, reasoningHeight + 4, "the command becomes visible")
        XCTAssertGreaterThan(PrismReasoningRenderMetrics.commandBodies, 0)

        PrismReasoningRenderMetrics.reset()
        box.state.toggle(process.events[3].id)
        pump(0.05)
        let skillHeight = fittingHeight(host)
        XCTAssertGreaterThan(skillHeight, commandHeight + 4, "the skill becomes visible")
        XCTAssertGreaterThan(PrismReasoningRenderMetrics.skillsBodies, 0)

        print("[measure] chronological section heights: collapsed=\(Int(collapsedHeight)) pt, open=\(Int(openHeight)) pt, reasoning=\(Int(reasoningHeight)) pt, command=\(Int(commandHeight)) pt, skill=\(Int(skillHeight)) pt")

        // Collapsing again returns to the exact collapsed geometry.
        box.state.toggle(process.events[0].id)
        box.state.toggle(process.events[1].id)
        box.state.toggle(process.events[3].id)
        box.state.toggleSection()
        pump(0.05)
        XCTAssertEqual(fittingHeight(host), collapsedHeight, accuracy: 0.5)
    }

    // MARK: - 4. Grouping saved messages

    func testGroupingRestoresTheChronologyFromHistoryRows() {
        let messages: [PrismTranscriptMessage] = [
            PrismTranscriptMessage(role: "user", text: "Запусти тесты"),
            PrismTranscriptMessage(role: "assistant", text: "", reasoning: "Первый шаг."),
            PrismTranscriptMessage(
                role: "tool",
                text: "Executed 42 tests",
                name: "prism_terminal",
                context: "Executed 42 tests, 0 failures",
                rowID: 11,
                terminalCommand: "swift test",
                toolArguments: "{\"command\":\"swift test\"}",
                toolResult: "Executed 42 tests, 0 failures"
            ),
            PrismTranscriptMessage(role: "assistant", text: "", reasoning: "Второй шаг."),
            PrismTranscriptMessage(
                role: "tool",
                text: "Skill loaded",
                name: "skill_view",
                rowID: 12,
                toolArguments: "{\"name\":\"prism-agent\"}",
                toolResult: "Skill loaded"
            ),
            PrismTranscriptMessage(role: "assistant", text: "Тесты прошли.")
        ]

        let rows = PrismTranscriptProcessGrouper.rows(from: messages)
        XCTAssertEqual(rows.count, 2, "tool and reasoning-only rows are not standalone rows")
        XCTAssertEqual(rows.map(\.sourceIndex), [0, 5], "source indices still address the original messages")
        XCTAssertEqual(messages.count, 6, "the projection never rewrites the saved array")

        let events = rows[1].process?.events ?? []
        XCTAssertEqual(events.map(\.kind), [.reasoning, .command, .reasoning, .skill])
        XCTAssertEqual(events.count, 4, "one block per saved event")
        XCTAssertEqual(events[0].text, "Первый шаг.")
        XCTAssertEqual(events[1].title(in: .russian), "Терминал")
        XCTAssertEqual(events[2].text, "Второй шаг.")
        XCTAssertEqual(events[3].title(in: .russian), "prism-agent")
        XCTAssertEqual(rows[1].process?.skills, ["prism-agent"])
        XCTAssertEqual(rows[1].process?.tools, ["prism_terminal", "skill_view"])
        XCTAssertEqual(rows[1].process?.reasoning, "Первый шаг.\n\nВторой шаг.")
    }

    func testGroupingKeepsLiveToolActivitiesOnTheSavedAnswer() {
        let activity = PrismToolActivity(
            id: "call-9",
            name: "read_file",
            arguments: "{\"path\":\"README.md\"}",
            result: "ok",
            status: .completed
        )
        let messages: [PrismTranscriptMessage] = [
            PrismTranscriptMessage(role: "user", text: "Прочитай README"),
            PrismTranscriptMessage(
                role: "assistant",
                text: "Прочитал.",
                reasoning: "Открываю файл.",
                toolActivities: [activity]
            )
        ]

        let rows = PrismTranscriptProcessGrouper.rows(from: messages)
        XCTAssertEqual(rows.count, 2)
        XCTAssertEqual(rows[1].process?.activities, [activity])
        XCTAssertEqual(rows[1].process?.tools, ["read_file"])
    }

    func testGroupingPrefersTheSavedLiveChronology() {
        var log = PrismProcessEventLog()
        log.appendReasoning("Первый шаг.")
        log.apply(terminalActivity(id: "call-live"))
        log.appendReasoning("Второй шаг.")
        let message = PrismTranscriptMessage(
            role: "assistant",
            text: "Готово.",
            reasoning: "Первый шаг.Второй шаг.",
            toolActivities: [terminalActivity(id: "call-live")],
            processEvents: log.events
        )

        let rows = PrismTranscriptProcessGrouper.rows(from: [
            PrismTranscriptMessage(role: "user", text: "Вопрос"),
            message
        ])
        XCTAssertEqual(rows.count, 2)
        XCTAssertEqual(rows[1].process?.events.map(\.kind), [.reasoning, .command, .reasoning])
        XCTAssertEqual(rows[1].process?.events.count, 3)
    }

    func testGroupingKeepsStandaloneToolRowsWhenNoAnswerFollows() {
        let messages: [PrismTranscriptMessage] = [
            PrismTranscriptMessage(role: "user", text: "Вопрос"),
            PrismTranscriptMessage(role: "tool", text: "Результат", name: "read_file")
        ]
        let rows = PrismTranscriptProcessGrouper.rows(from: messages)
        XCTAssertEqual(rows.count, 2)
        XCTAssertNil(rows[1].process, "without a final answer the tool row remains visible on its own")
    }

    func testSkillsAndToolsAreDerivedFromToolActivity() {
        let process = makeMixedProcess()
        XCTAssertEqual(process.skills, ["prism-agent"])
        XCTAssertEqual(process.tools, ["prism_terminal", "skill_view"])
    }

    // MARK: - 5. History and live decoding

    func testSessionHistoryKeepsReasoningOutOfAnswerText() async throws {
        let service = PrismCoreServiceClient { request in
            XCTAssertEqual(request.method, "session.history")
            return ["messages": [
                [
                    "role": "assistant",
                    "text": "<thought>не показывать в ответе</thought>Ответ",
                    "reasoning": "отдельное рассуждение"
                ],
                [
                    "role": "tool",
                    "name": "prism_terminal",
                    "context": "ok",
                    "args": ["command": "swift build"]
                ]
            ]]
        }

        let messages = try await service.sessionHistory(runtimeID: "runtime-reasoning")
        XCTAssertEqual(messages[0].text, "Ответ")
        XCTAssertEqual(messages[0].reasoning, "отдельное рассуждение")
        XCTAssertFalse(messages[0].text?.contains("не показывать") == true)
        XCTAssertEqual(messages[1].toolArguments, "{\n  \"command\" : \"swift build\"\n}")
        XCTAssertEqual(messages[1].toolResult, "ok")
    }

    func testServiceRoutesLiveReasoningAndToolEventsToSeparateClosures() async throws {
        let service = PrismCoreServiceClient { request in
            XCTAssertEqual(request.method, "prism.execute")
            await request.emit(event: "prism.execution.reasoning", payload: [
                "execution_id": "execution-live",
                "runtime_session_id": "runtime-live",
                "text": "шаг 1"
            ])
            await request.emit(event: "prism.execution.tool", payload: [
                "execution_id": "execution-live",
                "runtime_session_id": "runtime-live",
                "phase": "start",
                "tool_call_id": "call-live",
                "name": "prism_terminal",
                "arguments": ["command": "swift test"]
            ])
            await request.emit(event: "prism.execution.tool", payload: [
                "execution_id": "execution-live",
                "runtime_session_id": "runtime-live",
                "phase": "complete",
                "tool_call_id": "call-live",
                "name": "prism_terminal",
                "arguments": ["command": "swift test"],
                "result": "ok"
            ])
            await request.emit(event: "prism.execution.delta", payload: [
                "execution_id": "execution-live",
                "runtime_session_id": "runtime-live",
                "text": "Ответ"
            ])
            return [
                "status": "success",
                "final_answer": "<thought>шаг 1</thought>Ответ",
                "reasoning": "шаг 1"
            ]
        }

        final class Recorder: @unchecked Sendable {
            var deltas: [String] = []
            var reasoning: [String] = []
            var tools: [PrismToolActivity] = []
        }
        let recorder = Recorder()
        let result = try await service.executeWithProcess(
            "hello",
            mode: .universal,
            storedSessionID: "stored-live",
            runtimeSessionID: "runtime-live",
            executionID: "execution-live",
            capabilities: [],
            workspaceRoot: nil,
            modelSelection: nil,
            generationSettings: PrismGenerationSettings(),
            actionID: nil,
            reasoningLevel: nil,
            onDelta: { recorder.deltas.append($0) },
            onApproval: { _ in PrismApprovalDecision(choice: .deny) },
            onApprovalCancelled: { _, _ in },
            onReasoning: { recorder.reasoning.append($0) },
            onTool: { recorder.tools.append($0) }
        )

        XCTAssertEqual(recorder.deltas, ["Ответ"])
        XCTAssertEqual(recorder.reasoning, ["шаг 1"])
        XCTAssertEqual(recorder.tools.count, 2, "start and complete are both delivered; the model collapses them")
        XCTAssertEqual(recorder.tools.first?.status, .running)
        XCTAssertEqual(recorder.tools.last?.command, "swift test")
        XCTAssertEqual(recorder.tools.last?.result, "ok")
        XCTAssertEqual(result.answer, "Ответ")
        XCTAssertEqual(result.reasoning, "шаг 1")
    }

    func testLiveToolEventDecodesStartAndCompleteIntoOneActivity() {
        let start = PrismCoreServiceClient.decodeToolActivity([
            "phase": "start",
            "tool_call_id": "call-7",
            "name": "prism_terminal",
            "arguments": ["command": "swift test"]
        ])
        let complete = PrismCoreServiceClient.decodeToolActivity([
            "phase": "complete",
            "tool_call_id": "call-7",
            "name": "prism_terminal",
            "arguments": ["command": "swift test"],
            "result": "42 tests passed"
        ])

        var state = PrismStreamingMessageState()
        if let start { state.apply(start) }
        if let complete { state.apply(complete) }

        XCTAssertEqual(state.activities.count, 1, "complete replaces the running row")
        XCTAssertEqual(state.activities.first?.status, .completed)
        XCTAssertEqual(state.activities.first?.command, "swift test")
        XCTAssertEqual(state.activities.first?.result, "42 tests passed")
        XCTAssertEqual(state.process?.events.count, 1, "the process event is replaced, not duplicated")
    }

    // MARK: - 6. No lag: saved rows and scroll stay still

    private final class ScrollCounter {
        var autoScrolls = 0
    }

    private struct ReasoningStreamProbe: View {
        @ObservedObject var model: PrismAppModel
        let messages: [PrismTranscriptMessage]
        let driver: PrismTranscriptScrollDriver
        let counters: ScrollCounter

        var body: some View {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        PrismTranscriptMessageList(
                            snapshot: PrismTranscriptSnapshot(messages: messages, canStartNewSession: false),
                            editingText: .constant(""),
                            onCancelEditing: {},
                            onSubmitEditing: { _ in },
                            onRetry: { _ in },
                            onEdit: { _ in },
                            onBranch: { _ in },
                            onExport: { _, _ in }
                        )
                        .equatable()
                        PrismStreamingAnswerSection(model: model)
                        Color.clear.frame(height: 1).id("conversation-bottom")
                    }
                }
                // Exactly the production trigger: only answer text may move
                // the transcript. Reasoning has no onChange here by design.
                .onChange(of: model.streamingAnswer) { _, _ in
                    guard driver.shouldAutoScroll() else { return }
                    counters.autoScrolls += 1
                    proxy.scrollTo("conversation-bottom", anchor: .bottom)
                }
            }
            .environmentObject(PrismWorkspacePreferences())
        }
    }

    private func host<V: View>(_ view: V) -> NSWindow {
        let frame = NSRect(x: 0, y: 0, width: 760, height: 640)
        let host = NSHostingView(rootView: view)
        host.frame = frame
        let window = NSWindow(contentRect: frame, styleMask: [.borderless], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        window.orderFront(nil)
        host.layoutSubtreeIfNeeded()
        pump(0.05)
        return window
    }

    private func firstScrollView(in view: NSView) -> NSScrollView? {
        if let scrollView = view as? NSScrollView { return scrollView }
        for subview in view.subviews {
            if let found = firstScrollView(in: subview) { return found }
        }
        return nil
    }

    func test100ReasoningTokensStayOneFragmentAndMoveNothing() throws {
        let model = makeModel()
        let messages = makeMessages(40)
        model.sessions[0].messages = messages
        let driver = PrismTranscriptScrollDriver()
        let counters = ScrollCounter()
        let window = host(ReasoningStreamProbe(
            model: model,
            messages: messages,
            driver: driver,
            counters: counters
        ))
        defer { window.orderOut(nil) }
        pump(0.08)

        guard let scrollView = firstScrollView(in: window.contentView ?? NSView()) else {
            throw XCTSkip("the hosted transcript is not backed by NSScrollView here")
        }
        // The first reasoning chunk legitimately adds the live row once. Measure
        // after that one-time appearance so the assertion is about per-token
        // behaviour, not about the section existing at all.
        model.streamingReasoning += "первый шаг "
        pump(0.05)
        XCTAssertEqual(model.streamingProcess?.events.count, 1, "one open reasoning fragment")
        let heightBefore = scrollView.documentView?.frame.height ?? 0
        let originBefore = scrollView.contentView.documentVisibleRect.origin.y

        PrismTranscriptRenderMetrics.reset()
        let started = Date()
        for index in 0..<100 {
            model.streamingReasoning += "рассуждение-\(index) "
            pump(0.002)
        }
        let elapsed = Date().timeIntervalSince(started)
        let heightAfter = scrollView.documentView?.frame.height ?? 0
        let originAfter = scrollView.contentView.documentVisibleRect.origin.y

        print("[measure] 100 reasoning tokens over 40 saved messages: events=\(model.streamingProcess?.events.count ?? 0), saved-row bodies=\(PrismTranscriptRenderMetrics.savedRowEvaluations), list bodies=\(PrismTranscriptRenderMetrics.listEvaluations), event blocks=\(PrismReasoningRenderMetrics.eventBodies), reasoning bodies=\(PrismReasoningRenderMetrics.reasoningBodies), scrolls=\(counters.autoScrolls), heightDelta=\(heightAfter - heightBefore), \(Int(elapsed * 1000)) ms")

        XCTAssertEqual(model.streamingProcess?.events.count, 1, "100 tokens of one step are still one block")
        XCTAssertEqual(model.streamingProcess?.events.first?.kind, .reasoning)
        XCTAssertEqual(PrismTranscriptRenderMetrics.savedRowEvaluations, 0, "reasoning must not rebuild a saved row")
        XCTAssertLessThanOrEqual(PrismTranscriptRenderMetrics.listEvaluations, 1, "the equatable saved list stays cached")
        XCTAssertEqual(PrismReasoningRenderMetrics.eventBodies, 0, "the collapsed section builds no event block")
        XCTAssertEqual(PrismReasoningRenderMetrics.reasoningBodies, 0, "the collapsed section does not lay out text")
        XCTAssertEqual(counters.autoScrolls, 0, "reasoning never asks the follow policy to scroll")
        XCTAssertEqual(driver.state.autoScrollsPerformed, 0, "the follow state records no reasoning scroll")
        XCTAssertEqual(heightAfter, heightBefore, accuracy: 1, "collapsed process does not change transcript geometry")
        XCTAssertEqual(originAfter, originBefore, accuracy: 1, "the viewport does not move")
        XCTAssertEqual(model.sessions[0].messages, messages, "saved messages are not rewritten by the stream")
    }

    func testReasoningStreamStillRendersTheAnswerRow() throws {
        let model = makeModel()
        let messages = makeMessages(8)
        model.sessions[0].messages = messages
        let driver = PrismTranscriptScrollDriver()
        let counters = ScrollCounter()
        let window = host(ReasoningStreamProbe(
            model: model,
            messages: messages,
            driver: driver,
            counters: counters
        ))
        defer { window.orderOut(nil) }
        pump(0.08)

        PrismTranscriptRenderMetrics.reset()
        for index in 0..<8 {
            model.streamingReasoning += "шаг \(index); "
            pump(0.005)
        }

        XCTAssertGreaterThan(PrismTranscriptRenderMetrics.streamingRowEvaluations, 0, "the live row follows its reasoning")
        XCTAssertNotNil(model.streamingProcess)
    }
}
