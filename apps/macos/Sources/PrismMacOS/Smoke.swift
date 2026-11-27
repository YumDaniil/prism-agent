import Foundation
#if canImport(Darwin)
import Darwin
#endif

public enum PrismSmokeError: Error, CustomStringConvertible {
    case readinessTimeout(String)
    case nativeSubmissionRejected
    case nativeExecutionTimeout
    case nativeResultUnavailable

    public var description: String {
        switch self {
        case let .readinessTimeout(message): return message
        case .nativeSubmissionRejected: return "native model rejected the smoke submission"
        case .nativeExecutionTimeout: return "native model smoke exceeded its time limit"
        case .nativeResultUnavailable: return "native model completed without a Core result"
        }
    }
}

struct PrismNativeModelSmokeOutcome: Equatable, Sendable {
    let result: PrismCoreResult
    let displayedStatus: PrismExecutionStatus?
    let displayedAnswer: String
    let storedSessionID: String?
    let runtimeSessionID: String?
    let sessionHistoryError: String?
    let sessionMessages: [PrismTranscriptMessage]
}

public enum PrismSmokeRunner {
    public static func waitUntilReady(
        readiness: @escaping () async throws -> Bool,
        pollIntervalNanoseconds: UInt64 = 500_000_000,
        maxAttempts: Int = 90
    ) async throws {
        var lastError = "gateway did not become ready"
        let attempts = max(1, maxAttempts)
        for attempt in 0..<attempts {
            do {
                if try await readiness() { return }
            } catch {
                lastError = String(describing: error)
            }
            if attempt + 1 < attempts, pollIntervalNanoseconds > 0 {
                try await Task.sleep(nanoseconds: pollIntervalNanoseconds)
            }
        }
        throw PrismSmokeError.readinessTimeout(lastError)
    }

    public static func executeAfterReadiness(
        readiness: @escaping () async throws -> Bool,
        submit: @escaping () async throws -> PrismCoreResult
    ) async throws -> PrismCoreResult {
        try await waitUntilReady(readiness: readiness)
        // Submission is outside the readiness error handler: provider or transport
        // failures propagate immediately and are never retried as readiness failures.
        return try await submit()
    }

    @MainActor
    static func prepareNativeUILaunch(_ model: PrismAppModel, arguments: [String]) async -> Bool {
        arguments.contains("--ui-smoke")
    }

    @MainActor
    static func executeThroughNativeModel(
        _ model: PrismAppModel,
        prompt: String,
        pollIntervalNanoseconds: UInt64 = 250_000_000,
        maxPolls: Int = 480
    ) async throws -> PrismNativeModelSmokeOutcome {
        model.sendText = prompt
        guard model.canSubmit else { throw PrismSmokeError.nativeSubmissionRejected }
        model.submit()
        guard model.isSending else { throw PrismSmokeError.nativeSubmissionRejected }

        for _ in 0..<max(1, maxPolls) {
            if !model.isSending { break }
            try await Task.sleep(nanoseconds: pollIntervalNanoseconds)
        }
        guard !model.isSending else { throw PrismSmokeError.nativeExecutionTimeout }
        guard let result = model.lastCoreResult else { throw PrismSmokeError.nativeResultUnavailable }
        let session = model.selectedSession
        return PrismNativeModelSmokeOutcome(
            result: result,
            displayedStatus: model.resultStatus,
            displayedAnswer: model.answerText,
            storedSessionID: session?.storedID,
            runtimeSessionID: session?.runtimeID,
            sessionHistoryError: model.sessionStateError,
            sessionMessages: session?.messages ?? []
        )
    }

    // Keep the runtime isolated while placing it beneath the native Hermes root, so
    // Hermes' existing profile fallback can locate the global auth store. No auth file
    // is copied; a future live smoke may write refreshed OAuth state to that store.
    static func isolatedRuntimeHome(under hermesRoot: URL, identifier: String = UUID().uuidString) -> URL {
        hermesRoot.appendingPathComponent("prism-native-smoke-\(identifier)", isDirectory: true)
    }

    static func serverEnvironment(
        parentEnvironment: [String: String],
        repo: URL,
        home: URL,
        loopbackToken: String
    ) -> [String: String] {
        var environment = parentEnvironment
        // Python Prism does not consume HERMES_OAUTH_FILE; avoid implying that it does.
        environment.removeValue(forKey: "HERMES_OAUTH_FILE")
        environment.merge([
            "PYTHONPATH": repo.path,
            "PRISM_CLI": "1",
            "PRISM_HOME": home.path,
            "HERMES_HOME": home.path,
            "HERMES_MODEL": "deepseek/deepseek-v4.1-flash",
            "HERMES_DASHBOARD_SESSION_TOKEN": loopbackToken
        ]) { _, new in new }
        return environment
    }

    public static func run() async -> Int32 {
        let repo = URL(fileURLWithPath: ProcessInfo.processInfo.environment["PRISM_REPO_ROOT"] ?? FileManager.default.currentDirectoryPath)
            .standardizedFileURL
        let root = repo.lastPathComponent == "macos" ? repo.deletingLastPathComponent().deletingLastPathComponent() : repo
        let userHome = URL(fileURLWithPath: ProcessInfo.processInfo.environment["HOME"] ?? NSHomeDirectory(), isDirectory: true)
        let hermesRoot = userHome.appendingPathComponent(".hermes", isDirectory: true)
        let home = Self.isolatedRuntimeHome(under: hermesRoot)
        let config = """
        model:
          provider: commandcode
          default: deepseek/deepseek-v4.1-flash
          api_mode: chat_completions
        terminal:
          backend: local
          cwd: .
        """
        let port = Int.random(in: 20000...40000)
        let loopbackToken = "native-prism-smoke-\(UUID().uuidString)-\(UUID().uuidString)"
        var process: Process?
        defer {
            if let process, process.isRunning {
                process.terminate()
                process.waitUntilExit()
            }
            try? FileManager.default.removeItem(at: home)
        }

        do {
            try FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
            try config.write(to: home.appendingPathComponent("config.yaml"), atomically: true, encoding: .utf8)
            let python = root.appendingPathComponent(".venv/bin/python")
            let executable = FileManager.default.fileExists(atPath: python.path) ? python : URL(fileURLWithPath: "/usr/bin/python3")
            let child = Process()
            child.executableURL = executable
            child.arguments = ["-m", "prism_cli.main", "serve", "--host", "127.0.0.1", "--port", String(port), "--skip-build", "--isolated"]
            child.currentDirectoryURL = root
            child.environment = Self.serverEnvironment(
                parentEnvironment: ProcessInfo.processInfo.environment,
                repo: root,
                home: home,
                loopbackToken: loopbackToken
            )
            // Do not attach pipes: a server's diagnostic output can never fill a pipe and block it.
            child.standardOutput = FileHandle.nullDevice
            child.standardError = FileHandle.nullDevice
            try child.run()
            process = child

            var components = URLComponents()
            components.scheme = "ws"
            components.host = "127.0.0.1"
            components.port = port
            components.path = "/api/ws"
            components.queryItems = [URLQueryItem(name: "token", value: loopbackToken)]
            guard let endpoint = components.url else { throw PrismCoreServiceError.invalidResponse() }
            let service = PrismCoreServiceClient(endpoint: endpoint)
            let statusURL = URL(string: "http://127.0.0.1:\(port)/api/status")!
            let marker = "NATIVE_CORE_LIVE_OK_\(UUID().uuidString)"
            let prompt = "Reply with exactly: \(marker)"
            let model = await MainActor.run { PrismAppModel(service: service) }
            var nativeOutcome: PrismNativeModelSmokeOutcome?

            _ = try await executeAfterReadiness(
                readiness: {
                    guard child.isRunning else {
                        throw PrismCoreServiceError.transport("gateway exited with code \(child.terminationStatus)")
                    }
                    var request = URLRequest(url: statusURL)
                    request.httpMethod = "GET"
                    let (data, response) = try await URLSession.shared.data(for: request)
                    guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
                        throw PrismCoreServiceError.transport("/api/status did not return HTTP 200")
                    }
                    guard let body = try JSONSerialization.jsonObject(with: data) as? [String: Any],
                          body["gateway_running"] is Bool,
                          body["gateway_state"] is String || body["gateway_state"] is NSNull,
                          body["overall"] is String else {
                        throw PrismCoreServiceError.invalidResponse("/api/status JSON contract mismatch")
                    }
                    return true
                },
                submit: {
                    let outcome = try await executeThroughNativeModel(model, prompt: prompt)
                    nativeOutcome = outcome
                    return outcome.result
                }
            )

            guard let outcome = nativeOutcome else { throw PrismSmokeError.nativeResultUnavailable }
            let result = outcome.result
            let normalized = result.answer.trimmingCharacters(in: .whitespacesAndNewlines)
            let displayedAnswer = outcome.displayedAnswer.trimmingCharacters(in: .whitespacesAndNewlines)
            let hasUserTurn = outcome.sessionMessages.contains { $0.role == "user" && $0.text == prompt }
            let hasAssistantTurn = outcome.sessionMessages.contains { $0.role == "assistant" && $0.text == marker }
            guard result.status == .success,
                  outcome.displayedStatus == .success,
                  result.errors.isEmpty,
                  result.pendingApprovals.isEmpty,
                  normalized == marker,
                  displayedAnswer == marker,
                  result.toolCallsReported,
                  result.toolCalls.isEmpty,
                  result.sideEffectsReported,
                  result.sideEffects.isEmpty,
                  outcome.storedSessionID?.isEmpty == false,
                  outcome.runtimeSessionID?.isEmpty == false,
                  outcome.sessionHistoryError == nil,
                  hasUserTurn,
                  hasAssistantTurn else {
                throw PrismCoreServiceError.transport("Core returned an unexpected result")
            }
            print("NATIVE_PRISM_VERTICAL_OK")
            print("configured_provider=commandcode configured_model=deepseek/deepseek-v4.1-flash mode=universal status=\(result.status)")
            print("core_result=\(normalized)")
            print("tool_calls=\(result.toolCalls.count) side_effects=\(result.sideEffects.count)")
            print("native_session=create_execute_history history=verified")
            return 0
        } catch {
            let raw = String(describing: error)
            let sanitized = raw.replacingOccurrences(of: loopbackToken, with: "[redacted-loopback-token]")
            fputs("BLOCKED: \(sanitized)\n", stderr)
            return 1
        }
    }
}
