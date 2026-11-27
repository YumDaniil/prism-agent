import Foundation
import Darwin

private enum PrismRuntimeHomeResolutionError: LocalizedError {
    case pathTraversal
    case unsafeOverride
    case invalidCorePreviewHome
    case invalidSourceMarker
    case runtimeHomeSymlink
    case runtimeHomeNotDirectory
    case cannotInspectPath

    var errorDescription: String? {
        switch self {
        case .pathTraversal:
            return "Prism runtime paths must not contain traversal components"
        case .unsafeOverride:
            return "PRISM_HOME must match Prism's app-owned runtime location"
        case .invalidCorePreviewHome:
            return "Core preview requires a valid isolated runtime home"
        case .invalidSourceMarker:
            return "The source-checkout marker is not a regular project file"
        case .runtimeHomeSymlink:
            return "The project Prism runtime directory must not be a symbolic link"
        case .runtimeHomeNotDirectory:
            return "The project Prism runtime path exists but is not a directory"
        case .cannotInspectPath:
            return "Prism could not safely inspect its project runtime path"
        }
    }
}

#if PRISM_PRIVATE_BETA
/// The only provider data the app is allowed to hand to Prism Core.
///
/// `apiKey` and `baseURL` belong to `providerID` and were validated by the app
/// before they got here. The Core fails closed when any other provider's
/// credential is present, so nothing else may travel with this value.
struct PrismPrivateBetaProviderSelection: Equatable {
    let providerID: String
    let apiKey: String
    let model: String?
    let baseURL: String?

    init(providerID: String, apiKey: String, model: String? = nil, baseURL: String? = nil) {
        self.providerID = providerID
        self.apiKey = apiKey
        self.model = model
        self.baseURL = baseURL
    }
}
#endif

/// Result of an advisory probe of `<runtime home>/core.lock`. A held lock means a live
/// Prism Core (from another app instance) already owns this runtime home.
struct PrismCoreLockProbe: Equatable {
    let isHeld: Bool
    let pid: Int32?

    static let free = PrismCoreLockProbe(isHeld: false, pid: nil)
}

struct PrismBundledRuntimeLayout: Equatable {
    let resourcesURL: URL

    var runtimeURL: URL {
        resourcesURL.appendingPathComponent("PrismRuntime", isDirectory: true)
    }

    var pythonRuntimeURL: URL {
        runtimeURL.appendingPathComponent("Python", isDirectory: true)
    }

    var pythonExecutableURL: URL {
        pythonRuntimeURL.appendingPathComponent("bin/python3.11", isDirectory: false)
    }

    var sourceURL: URL {
        runtimeURL.appendingPathComponent("Source", isDirectory: true)
    }

    var sitePackagesURL: URL {
        runtimeURL.appendingPathComponent("site-packages", isDirectory: true)
    }

    var defaultConfigURL: URL {
        runtimeURL.appendingPathComponent("prism-default-config.yaml", isDirectory: false)
    }

    var importPathURLs: [URL] {
        [sourceURL, sitePackagesURL]
    }

    func isComplete(fileManager: FileManager = .default) -> Bool {
        fileManager.isExecutableFile(atPath: pythonExecutableURL.path)
            && fileManager.fileExists(atPath: sourceURL.path)
            && fileManager.fileExists(atPath: sitePackagesURL.path)
            && fileManager.fileExists(atPath: defaultConfigURL.path)
    }
}

struct PrismGatewayLaunchConfiguration: Equatable {
    let executableURL: URL
    let pythonImportURLs: [URL]
    let runtimeHomeURL: URL
    let userHomeURL: URL
    let port: Int
    let authToken: String
    let distribution: PrismDistributionConfiguration
    let isCorePreview: Bool

    init(
        executableURL: URL,
        pythonImportURLs: [URL],
        runtimeHomeURL: URL,
        userHomeURL: URL,
        port: Int,
        authToken: String,
        distribution: PrismDistributionConfiguration = .current,
        isCorePreview: Bool = false
    ) {
        self.executableURL = executableURL
        self.pythonImportURLs = pythonImportURLs
        self.runtimeHomeURL = runtimeHomeURL
        self.userHomeURL = userHomeURL
        self.port = port
        self.authToken = authToken
        self.distribution = distribution
        self.isCorePreview = isCorePreview
    }

    var arguments: [String] {
        #if PRISM_PRIVATE_BETA
        let module = distribution.isPrivateBeta ? "prism_cli.private_beta_boot" : "prism_cli.main"
        #else
        let module = "prism_cli.main"
        #endif
        return ["-m", module, "serve", "--host", "127.0.0.1", "--port", String(port), "--skip-build", "--isolated"]
    }

    var endpoint: URL {
        var components = URLComponents()
        components.scheme = "ws"
        components.host = "127.0.0.1"
        components.port = port
        components.path = "/api/ws"
        components.queryItems = [URLQueryItem(name: "token", value: authToken)]
        return components.url!
    }

    func environment(
        parentEnvironment: [String: String],
    ) -> [String: String] {
        var environment: [String: String] = [:]
        let safePath = [
            executableURL.deletingLastPathComponent().path,
            "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"
        ].joined(separator: ":")
        environment.merge([
            "HOME": userHomeURL.path,
            "PATH": safePath,
            "PYTHONPATH": pythonImportURLs.map(\.path).joined(separator: ":"),
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PRISM_CLI": "1",
            "PRISM_HOME": runtimeHomeURL.path,
            "HERMES_HOME": runtimeHomeURL.path,
            "HERMES_DASHBOARD_SESSION_TOKEN": authToken,
            // The Core watches this pid and exits if the app crashes or is force-quit;
            // otherwise an orphan Core keeps the state DB and old WebSocket port alive.
            "PRISM_PARENT_PID": String(ProcessInfo.processInfo.processIdentifier)
        ]) { _, newValue in newValue }
        // Delegation is bounded by the deployment, not by a user config file.
        environment.merge(PrismDelegationPolicy.environment) { _, newValue in newValue }
        return environment
    }

    #if PRISM_PRIVATE_BETA
    /// Build the complete Core environment — the single place where provider
    /// credentials are decided.
    ///
    /// `start()` calls this for the first launch; `restartAndWait()` (used after the
    /// user changes the provider) reaches the same function through `start()`, so
    /// both paths always produce the same environment for the same selection.
    ///
    /// Every provider key and endpoint variable is removed from the environment
    /// first and only the selected provider is written back. A credential that the
    /// app still has saved for another provider can therefore never reach the child
    /// process, and a stale value inherited from the parent process is dropped too.
    func environment(
        parentEnvironment: [String: String],
        privateBetaSelection: PrismPrivateBetaProviderSelection? = nil
    ) -> [String: String] {
        var environment = environment(parentEnvironment: parentEnvironment)
        for name in PrismDistributionConfiguration.providerCredentialEnvironmentNames {
            environment.removeValue(forKey: name)
        }
        environment.removeValue(forKey: "PRISM_MODEL_PROVIDER")
        environment.removeValue(forKey: "PRISM_MODEL_NAME")
        for name in Array(environment.keys) where name.hasPrefix("PRISM_PRIVATE_BETA_") {
            environment.removeValue(forKey: name)
        }
        guard distribution.isPrivateBeta else { return environment }

        environment["PRISM_PRIVATE_BETA_BUILD"] = "1"
        environment["PRISM_PRIVATE_BETA_ENABLED_PROVIDERS"] = distribution.enabledPrivateBetaProviderIDs.joined(separator: ",")
        environment["PRISM_PRIVATE_BETA_RUNTIME_HOME"] = runtimeHomeURL.path
        if isCorePreview {
            environment["PRISM_PRIVATE_BETA_CORE_PREVIEW"] = "1"
        }
        environment["PRISM_PRIVATE_BETA_PROVIDER_CONFIG"] = runtimeHomeURL
            .appendingPathComponent("private-beta-providers.json", isDirectory: false).path
        let selection = privateBetaSelection.flatMap { candidate -> PrismPrivateBetaProviderSelection? in
            guard distribution.configurablePrivateBetaProviderIDs.contains(candidate.providerID) else { return nil }
            let apiKey = candidate.apiKey.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !apiKey.isEmpty else { return nil }
            return PrismPrivateBetaProviderSelection(
                providerID: candidate.providerID,
                apiKey: apiKey,
                model: candidate.model,
                baseURL: candidate.baseURL
            )
        }
        environment["PRISM_PRIVATE_BETA_ACTIVE_PROVIDER"] = selection?.providerID ?? ""
        guard let selection,
              let keyEnvironment = distribution.apiKeyEnvironmentName(for: selection.providerID) else {
            return environment
        }
        environment[keyEnvironment] = selection.apiKey
        if let baseURLEnvironmentName = distribution.providerBaseURLEnvironmentName(for: selection.providerID),
           let baseURL = distribution.validatedProviderBaseURL(for: selection.providerID, value: selection.baseURL) {
            environment[baseURLEnvironmentName] = baseURL
        }
        if let model = selection.model?.trimmingCharacters(in: .whitespacesAndNewlines),
           !model.isEmpty,
           !distribution.allowedModels(for: selection.providerID, discovered: [model]).isEmpty {
            environment["PRISM_MODEL_PROVIDER"] = PrismDistributionConfiguration.supportedPrivateBetaProviderIDs
                .contains(selection.providerID)
                ? selection.providerID
                : "custom:\(selection.providerID)"
            environment["PRISM_MODEL_NAME"] = model
        }
        return environment
    }
    #endif
}

@MainActor
final class PrismGatewayRuntime {
    static let shared: PrismGatewayRuntime = {
        let arguments = ProcessInfo.processInfo.arguments
        let defaultHome = URL(fileURLWithPath: NSHomeDirectory(), isDirectory: true)
        guard let userHome = runtimeUserHomeURL(arguments: arguments, fallbackHomeURL: defaultHome) else {
            return PrismGatewayRuntime(resourcesURL: nil)
        }
        return PrismGatewayRuntime(userHomeURL: userHome, arguments: arguments)
    }()
    static let developmentEndpoint = URL(string: "ws://127.0.0.1:9119/api/ws")!

    private(set) var process: Process?
    /// Coalesces concurrent restart requests: two callers must not stop/start the Core twice.
    private var restartTask: Task<PrismGatewayRestartTimings, Error>?
    private(set) var startupError: String?
    /// Timings of the last restart, recorded for «Диагностика».
    private(set) var lastRestartTimings: PrismGatewayRestartTimings?
    /// `<runtimeHome>/logs/core.log` — the Core process journal the app appends to.
    private(set) var coreLogURL: URL?
    private var coreLogHandle: FileHandle?
    private let preferences: UserDefaults
    private let distribution: PrismDistributionConfiguration
    #if PRISM_PRIVATE_BETA
    private let privateBetaCredentialStore: any PrismProviderCredentialStore
    var providerCredentialStore: any PrismProviderCredentialStore { privateBetaCredentialStore }
    #endif
    let bundledLayout: PrismBundledRuntimeLayout?
    let launchConfiguration: PrismGatewayLaunchConfiguration?

    var serviceEndpoint: URL {
        launchConfiguration?.endpoint ?? Self.developmentEndpoint
    }

    nonisolated static func usesIsolatedPreviewStores(arguments: [String]) -> Bool {
        arguments.contains("--ui-preview") || arguments.contains("--core-preview")
    }

    nonisolated static func corePreviewHomeURL(
        arguments: [String],
        resourcesURL: URL? = Bundle.main.resourceURL,
        fileManager: FileManager = .default
    ) -> URL? {
        guard arguments.contains("--core-preview"),
              let value = arguments.first(where: { $0.hasPrefix("--core-preview-home=") }) else {
            return nil
        }
        let path = String(value.dropFirst("--core-preview-home=".count))
        guard path.hasPrefix("/"), !containsTraversalComponent(in: path) else { return nil }

        let homeURL = URL(fileURLWithPath: path, isDirectory: true).standardizedFileURL
        let checkoutRootURL: URL
        do {
            guard let sourceRoot = try sourceCheckoutRoot(resourcesURL: resourcesURL, fileManager: fileManager) else {
                return nil
            }
            checkoutRootURL = sourceRoot.standardizedFileURL
        } catch {
            return nil
        }

        let scratchRootURL = checkoutRootURL
            .appendingPathComponent(".prism-build-scratch", isDirectory: true)
            .standardizedFileURL
        guard homeURL.path.hasPrefix(scratchRootURL.path + "/") else { return nil }

        var currentURL = checkoutRootURL
        for component in homeURL.pathComponents.dropFirst(checkoutRootURL.pathComponents.count) {
            currentURL.appendPathComponent(component, isDirectory: true)
            do {
                guard let itemType = try itemType(at: currentURL, fileManager: fileManager) else { continue }
                guard itemType == .typeDirectory else { return nil }
            } catch {
                return nil
            }
        }
        return homeURL
    }

    nonisolated static func runtimeUserHomeURL(
        arguments: [String],
        fallbackHomeURL: URL,
        resourcesURL: URL? = Bundle.main.resourceURL
    ) -> URL? {
        if arguments.contains("--core-preview") {
            return corePreviewHomeURL(arguments: arguments, resourcesURL: resourcesURL)
        }
        return fallbackHomeURL.standardizedFileURL
    }

    nonisolated static func shouldStartBundledCore(
        arguments: [String],
        resourcesURL: URL? = Bundle.main.resourceURL
    ) -> Bool {
        guard !arguments.contains("--ui-smoke"), !arguments.contains("--smoke") else { return false }
        if arguments.contains("--ui-preview") && !arguments.contains("--core-preview") { return false }
        if arguments.contains("--core-preview"),
           corePreviewHomeURL(arguments: arguments, resourcesURL: resourcesURL) == nil {
            return false
        }
        return true
    }

    nonisolated static func serviceEndpoint(
        arguments: [String],
        bundledEndpoint: URL?,
        developmentEndpoint: URL,
        resourcesURL: URL? = Bundle.main.resourceURL
    ) -> URL? {
        let isPreview = arguments.contains("--ui-preview") || arguments.contains("--core-preview")
        if isPreview {
            guard shouldStartBundledCore(arguments: arguments, resourcesURL: resourcesURL), let bundledEndpoint else { return nil }
            return bundledEndpoint
        }
        guard shouldStartBundledCore(arguments: arguments, resourcesURL: resourcesURL), let bundledEndpoint else {
            return developmentEndpoint
        }
        return bundledEndpoint
    }

    nonisolated static func appOwnedRuntimeHome(
        userHomeURL: URL,
        distribution: PrismDistributionConfiguration = .current
    ) -> URL {
        var runtimeHome = userHomeURL
            .appendingPathComponent("Library", isDirectory: true)
            .appendingPathComponent("Application Support", isDirectory: true)
            .appendingPathComponent("Prism Agent", isDirectory: true)
        #if PRISM_PRIVATE_BETA
        if distribution.isPrivateBeta {
            runtimeHome.appendPathComponent("Private Beta", isDirectory: true)
        }
        #endif
        return runtimeHome
            .appendingPathComponent("Runtime", isDirectory: true)
            .standardizedFileURL
    }

    nonisolated static func appOwnedRuntimeHome(
        resourcesURL: URL?,
        userHomeURL: URL,
        environment: [String: String],
        arguments: [String] = ProcessInfo.processInfo.arguments,
        distribution: PrismDistributionConfiguration = .current,
        fileManager: FileManager = .default
    ) throws -> URL {
        try resolveRuntimeHome(
            resourcesURL: resourcesURL,
            userHomeURL: userHomeURL,
            environment: environment,
            arguments: arguments,
            distribution: distribution,
            fileManager: fileManager
        )
    }

    static func resolveRuntimeHome(userHomeURL: URL, environment: [String: String]) -> URL {
        let fallbackHome = appOwnedRuntimeHome(userHomeURL: userHomeURL)
        return (try? resolveRuntimeHome(
            resourcesURL: nil,
            userHomeURL: userHomeURL,
            environment: environment
        )) ?? fallbackHome
    }

    nonisolated static func resolveRuntimeHome(
        resourcesURL: URL?,
        userHomeURL: URL,
        environment: [String: String],
        arguments: [String] = ProcessInfo.processInfo.arguments,
        distribution: PrismDistributionConfiguration = .current,
        fileManager: FileManager = .default
    ) throws -> URL {
        let checkoutRoot: URL?
        let runtimeHome: URL
        if arguments.contains("--core-preview") {
            guard let previewHome = corePreviewHomeURL(
                arguments: arguments,
                resourcesURL: resourcesURL,
                fileManager: fileManager
            ) else {
                throw PrismRuntimeHomeResolutionError.invalidCorePreviewHome
            }
            guard userHomeURL.standardizedFileURL.path == previewHome.standardizedFileURL.path else {
                throw PrismRuntimeHomeResolutionError.invalidCorePreviewHome
            }
            checkoutRoot = nil
            runtimeHome = previewHome
        } else {
            checkoutRoot = try sourceCheckoutRoot(resourcesURL: resourcesURL, fileManager: fileManager)
            runtimeHome = checkoutRoot.map {
                $0.appendingPathComponent(".prism-agent", isDirectory: true)
            } ?? appOwnedRuntimeHome(userHomeURL: userHomeURL, distribution: distribution)
        }
        try validateRuntimeHomeOverride(
            environment["PRISM_HOME"],
            userHomeURL: userHomeURL,
            expectedHomeURL: runtimeHome
        )
        if checkoutRoot != nil {
            try validateProjectRuntimeHome(runtimeHome, fileManager: fileManager)
        }
        return runtimeHome.standardizedFileURL
    }

    private nonisolated static func sourceCheckoutRoot(
        resourcesURL: URL?,
        fileManager: FileManager
    ) throws -> URL? {
        guard let resourcesURL else { return nil }
        guard !containsTraversalComponent(in: resourcesURL.path) else {
            throw PrismRuntimeHomeResolutionError.pathTraversal
        }

        let standardizedResourcesURL = resourcesURL.standardizedFileURL
        let components = standardizedResourcesURL.pathComponents
        guard components.count >= 7 else { return nil }
        let suffix = Array(components.suffix(6))
        guard suffix[0] == "apps",
              suffix[1] == "macos",
              suffix[2] == "build",
              suffix[3].hasSuffix(".app"),
              suffix[3] != ".app",
              suffix[4] == "Contents",
              suffix[5] == "Resources" else {
            return nil
        }

        var checkoutRoot = standardizedResourcesURL
        for _ in 0..<6 {
            checkoutRoot.deleteLastPathComponent()
        }
        checkoutRoot = checkoutRoot.standardizedFileURL

        let hermesDirectoryURL = checkoutRoot.appendingPathComponent("hermes_cli", isDirectory: true)
        guard let hermesDirectoryType = try itemType(at: hermesDirectoryURL, fileManager: fileManager) else {
            return nil
        }
        guard hermesDirectoryType == .typeDirectory else {
            throw PrismRuntimeHomeResolutionError.invalidSourceMarker
        }

        let markerURL = hermesDirectoryURL.appendingPathComponent("providers.py", isDirectory: false)
        guard let markerType = try itemType(at: markerURL, fileManager: fileManager) else {
            return nil
        }
        guard markerType == .typeRegular else {
            throw PrismRuntimeHomeResolutionError.invalidSourceMarker
        }
        return checkoutRoot
    }

    private nonisolated static func validateRuntimeHomeOverride(
        _ configuredValue: String?,
        userHomeURL: URL,
        expectedHomeURL: URL
    ) throws {
        guard let configuredHome = configuredValue?.trimmingCharacters(in: .whitespacesAndNewlines),
              !configuredHome.isEmpty else {
            return
        }

        let expandedHome: String
        if configuredHome == "~" {
            expandedHome = userHomeURL.path
        } else if configuredHome.hasPrefix("~/") {
            let relativePath = String(configuredHome.dropFirst(2))
            guard !containsTraversalComponent(in: relativePath) else {
                throw PrismRuntimeHomeResolutionError.pathTraversal
            }
            expandedHome = userHomeURL.appendingPathComponent(relativePath, isDirectory: true).path
        } else {
            guard configuredHome.hasPrefix("/"), !containsTraversalComponent(in: configuredHome) else {
                throw PrismRuntimeHomeResolutionError.pathTraversal
            }
            expandedHome = configuredHome
        }

        let configuredURL = URL(fileURLWithPath: expandedHome, isDirectory: true).standardizedFileURL
        guard configuredURL.path == expectedHomeURL.standardizedFileURL.path else {
            throw PrismRuntimeHomeResolutionError.unsafeOverride
        }
    }

    private nonisolated static func validateProjectRuntimeHome(
        _ runtimeHomeURL: URL,
        fileManager: FileManager
    ) throws {
        guard let existingType = try itemType(at: runtimeHomeURL, fileManager: fileManager) else { return }
        if existingType == .typeSymbolicLink {
            throw PrismRuntimeHomeResolutionError.runtimeHomeSymlink
        }
        guard existingType == .typeDirectory else {
            throw PrismRuntimeHomeResolutionError.runtimeHomeNotDirectory
        }
    }

    private nonisolated static func itemType(
        at url: URL,
        fileManager: FileManager
    ) throws -> FileAttributeType? {
        do {
            let attributes = try fileManager.attributesOfItem(atPath: url.path)
            return attributes[.type] as? FileAttributeType
        } catch {
            let fileError = error as NSError
            if fileError.domain == NSCocoaErrorDomain,
               fileError.code == NSFileNoSuchFileError || fileError.code == NSFileReadNoSuchFileError {
                return nil
            }
            throw PrismRuntimeHomeResolutionError.cannotInspectPath
        }
    }

    private nonisolated static func containsTraversalComponent(in path: String) -> Bool {
        path.split(separator: "/", omittingEmptySubsequences: true)
            .contains { $0 == "." || $0 == ".." }
    }

    init(
        resourcesURL: URL? = Bundle.main.resourceURL,
        userHomeURL: URL = URL(fileURLWithPath: NSHomeDirectory(), isDirectory: true),
        fileManager: FileManager = .default,
        preferences: UserDefaults = PrismDistributionConfiguration.applicationPreferences,
        distribution: PrismDistributionConfiguration = .current,
        arguments: [String] = ProcessInfo.processInfo.arguments,
        isUIPreview: Bool = PrismGatewayRuntime.usesIsolatedPreviewStores(
            arguments: ProcessInfo.processInfo.arguments
        )
    ) {
        self.preferences = preferences
        self.distribution = distribution
        #if PRISM_PRIVATE_BETA
        privateBetaCredentialStore = PrismProviderCredentialStoreFactory.make(
            isUIPreview: isUIPreview
        )
        #endif
        guard let resourcesURL else {
            bundledLayout = nil
            launchConfiguration = nil
            return
        }
        let layout = PrismBundledRuntimeLayout(resourcesURL: resourcesURL)
        guard layout.isComplete(fileManager: fileManager) else {
            bundledLayout = nil
            launchConfiguration = nil
            return
        }
        let runtimeHome: URL
        do {
            runtimeHome = try Self.appOwnedRuntimeHome(
                resourcesURL: resourcesURL,
                userHomeURL: userHomeURL,
                environment: ProcessInfo.processInfo.environment,
                arguments: arguments,
                distribution: distribution,
                fileManager: fileManager
            )
        } catch {
            bundledLayout = layout
            launchConfiguration = nil
            startupError = error.localizedDescription
            return
        }
        bundledLayout = layout
        launchConfiguration = PrismGatewayLaunchConfiguration(
            executableURL: layout.pythonExecutableURL,
            pythonImportURLs: layout.importPathURLs,
            runtimeHomeURL: runtimeHome,
            userHomeURL: userHomeURL,
            port: Int.random(in: 20000...40000),
            authToken: UUID().uuidString + UUID().uuidString,
            distribution: distribution,
            isCorePreview: arguments.contains("--core-preview")
        )
    }

    /// Advisory check for another live Core on the same runtime home. The Python Core owns
    /// the authoritative `flock`; this probe lets the app fail early with an actionable
    /// message instead of spawning a second process that exits on startup.
    nonisolated static func probeCoreLock(runtimeHomeURL: URL) -> PrismCoreLockProbe {
        let lockURL = runtimeHomeURL.appendingPathComponent("core.lock", isDirectory: false)
        let descriptor = open(lockURL.path, O_RDWR)
        guard descriptor >= 0 else { return .free }
        defer { close(descriptor) }
        if flock(descriptor, LOCK_EX | LOCK_NB) == 0 {
            _ = flock(descriptor, LOCK_UN)
            return .free
        }
        guard errno == EWOULDBLOCK else { return .free }
        let data = (try? Data(contentsOf: lockURL)) ?? Data()
        let payload = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
        let pid = (payload?["pid"] as? NSNumber)?.int32Value
        return PrismCoreLockProbe(isHeld: true, pid: pid)
    }

    /// Human-readable startup error for a second app instance / a stalled previous Core.
    nonisolated static func coreAlreadyRunningMessage(pid: Int32?) -> String {
        let holder = pid.map { " (pid \($0))" } ?? ""
        return "Prism Core уже запущен\(holder) для этого профиля. "
            + "Закройте другой экземпляр Prism Agent — второй Core не запускается, "
            + "чтобы не повредить сессии и WebSocket."
    }

    @discardableResult
    func start() -> Bool {
        guard let configuration = launchConfiguration, let bundledLayout else { return false }
        if let process, process.isRunning { return true }

        do {
            try FileManager.default.createDirectory(
                at: configuration.runtimeHomeURL,
                withIntermediateDirectories: true
            )
            try Self.verifyRuntimeHomeAccess(configuration.runtimeHomeURL)
            let lockProbe = Self.probeCoreLock(runtimeHomeURL: configuration.runtimeHomeURL)
            if lockProbe.isHeld {
                // A force-quit leaves the Core to notice its parent is gone (one watchdog
                // tick). Give that bounded grace before declaring a second live instance.
                let deadline = Date().addingTimeInterval(2)
                var probe = lockProbe
                while probe.isHeld, Date() < deadline {
                    usleep(50_000)
                    probe = Self.probeCoreLock(runtimeHomeURL: configuration.runtimeHomeURL)
                }
                if probe.isHeld {
                    startupError = Self.coreAlreadyRunningMessage(pid: probe.pid)
                    appendCoreLog("Core start refused: \(startupError ?? "another Core is running")")
                    return false
                }
            }
            _ = try Self.seedDefaultConfigIfNeeded(from: bundledLayout.defaultConfigURL, into: configuration.runtimeHomeURL)
            #if PRISM_PRIVATE_BETA
            let privateBetaSelection = try preparePrivateBetaRuntime(in: configuration.runtimeHomeURL)
            #endif
            let child = Process()
            child.executableURL = configuration.executableURL
            child.arguments = configuration.arguments
            child.currentDirectoryURL = configuration.runtimeHomeURL
            #if PRISM_PRIVATE_BETA
            child.environment = configuration.environment(
                parentEnvironment: ProcessInfo.processInfo.environment,
                privateBetaSelection: privateBetaSelection
            )
            #else
            child.environment = configuration.environment(
                parentEnvironment: ProcessInfo.processInfo.environment
            )
            #endif
            // Keep the Core journal on disk: a silent `nullDevice` is why a failed
            // startup used to leave no trace anywhere.
            let logHandle = try prepareCoreLog(in: configuration.runtimeHomeURL)
            child.standardOutput = logHandle
            child.standardError = logHandle
            appendCoreLog("starting Core: \(configuration.executableURL.path) \(configuration.arguments.joined(separator: " "))")
            try child.run()
            process = child
            startupError = nil
            appendCoreLog("Core process started, pid \(child.processIdentifier)")
            return true
        } catch {
            startupError = String(describing: error)
            appendCoreLog("Core failed to start: \(startupError ?? "unknown error")")
            return false
        }
    }

    /// Open `<runtimeHome>/logs/core.log` for appending and keep the handle alive
    /// so the child inherits it as stdout and stderr.
    private func prepareCoreLog(in runtimeHomeURL: URL) throws -> FileHandle {
        let logsDirectory = runtimeHomeURL.appendingPathComponent("logs", isDirectory: true)
        try FileManager.default.createDirectory(at: logsDirectory, withIntermediateDirectories: true)
        let url = logsDirectory.appendingPathComponent("core.log", isDirectory: false)
        if !FileManager.default.fileExists(atPath: url.path) {
            FileManager.default.createFile(atPath: url.path, contents: nil)
        }
        try? coreLogHandle?.close()
        let handle = try FileHandle(forWritingTo: url)
        _ = try handle.seekToEnd()
        coreLogHandle = handle
        coreLogURL = url
        return handle
    }

    /// Append one app-authored line to the Core journal (same file Python writes to).
    func appendCoreLog(_ message: String) {
        let url = coreLogURL ?? launchConfiguration?.runtimeHomeURL
            .appendingPathComponent("logs", isDirectory: true)
            .appendingPathComponent("core.log", isDirectory: false)
        guard let url else { return }
        if coreLogURL == nil {
            try? FileManager.default.createDirectory(
                at: url.deletingLastPathComponent(),
                withIntermediateDirectories: true
            )
            if !FileManager.default.fileExists(atPath: url.path) {
                FileManager.default.createFile(atPath: url.path, contents: nil)
            }
            coreLogURL = url
        }
        let line = "[Prism.app] \(Self.logTimestamp()) \(PrismDiagnosticRedaction.redact(message))\n"
        guard let data = line.data(using: .utf8) else { return }
        if let handle = coreLogHandle {
            _ = try? handle.seekToEnd()
            try? handle.write(contentsOf: data)
            return
        }
        if let handle = try? FileHandle(forWritingTo: url) {
            defer { try? handle.close() }
            _ = try? handle.seekToEnd()
            try? handle.write(contentsOf: data)
        }
    }

    private func closeCoreLog() {
        try? coreLogHandle?.close()
        coreLogHandle = nil
    }

    private static func logTimestamp(_ date: Date = Date()) -> String {
        logFormatter.string(from: date)
    }

    private static let logFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = TimeZone.current
        formatter.dateFormat = "yyyy-MM-dd HH:mm:ss.SSS"
        return formatter
    }()

    #if PRISM_PRIVATE_BETA
    private func preparePrivateBetaRuntime(in runtimeHomeURL: URL) throws -> PrismPrivateBetaProviderSelection? {
        guard distribution.isPrivateBeta else { return nil }
        var providerSettings: [String: [String: String]] = [:]
        let activeProvider = preferences.string(forKey: PrivateBetaProviderSettingsModel.activeProviderPreferenceKey)
        let betaProviderIDs = distribution.configurablePrivateBetaProviderIDs
        if let activeProvider, betaProviderIDs.contains(activeProvider),
           !distribution.enabledPrivateBetaProviderIDs.contains(activeProvider) {
            throw PrismCoreServiceError.transport("The selected private-beta provider is not enabled in this bundle")
        }

        let customEndpointProviderIDs: Set<String> = ["alpha-ai"]
        for providerID in betaProviderIDs where customEndpointProviderIDs.contains(providerID) {
            let baseURL = preferences.string(forKey: "prism.privateBeta.\(providerID).baseURL") ?? ""
            let apiMode = preferences.string(forKey: "prism.privateBeta.\(providerID).apiMode") ?? ""
            guard !baseURL.isEmpty || !apiMode.isEmpty else { continue }
            guard let normalizedURL = PrismDistributionConfiguration.normalizedProviderBaseURL(baseURL),
                  PrismDistributionConfiguration.supportedProviderAPIModes.contains(apiMode) else {
                if activeProvider == providerID {
                    throw PrismCoreServiceError.transport("The active private-beta provider settings are invalid")
                }
                continue
            }
            providerSettings[providerID] = ["base_url": normalizedURL, "api_mode": apiMode]
        }
        let configURL = runtimeHomeURL.appendingPathComponent("private-beta-providers.json", isDirectory: false)
        let payload = ["providers": providerSettings]
        let data = try JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])
        try data.write(to: configURL, options: .atomic)

        guard let activeProvider, betaProviderIDs.contains(activeProvider) else { return nil }
        if activeProvider == "alpha-ai", providerSettings[activeProvider] == nil {
            throw PrismCoreServiceError.transport("The active private-beta custom provider has no valid saved endpoint settings")
        }
        var selectedBaseURL: String?
        if distribution.providerBaseURLEnvironmentName(for: activeProvider) != nil {
            let savedBaseURL = preferences.string(
                forKey: PrivateBetaProviderSettingsModel.baseURLPreferenceKey(for: activeProvider)
            )
            guard let normalizedBaseURL = distribution.validatedProviderBaseURL(
                for: activeProvider,
                value: savedBaseURL
            ) else {
                throw PrismCoreServiceError.transport("The active private-beta provider has no valid saved endpoint")
            }
            selectedBaseURL = normalizedBaseURL
        }
        guard let apiKey = try privateBetaCredentialStore.loadAPIKey(for: activeProvider)?
            .trimmingCharacters(in: .whitespacesAndNewlines), !apiKey.isEmpty else {
            throw PrismCoreServiceError.transport("The active private-beta provider has no app-owned Keychain credential")
        }
        var selectedModel: String?
        if let selectionData = preferences.data(forKey: "prism.modelSelection"),
           let selection = try? JSONDecoder().decode(PrismModelSelection.self, from: selectionData) {
            let expectedRouteID = PrismDistributionConfiguration.supportedPrivateBetaProviderIDs.contains(activeProvider)
                ? activeProvider
                : "custom:\(activeProvider)"
            if selection.providerID == expectedRouteID {
                guard !distribution.allowedModels(for: activeProvider, discovered: [selection.modelID]).isEmpty else {
                    throw PrismCoreServiceError.transport("The selected model is not allowed for the active private-beta provider")
                }
                selectedModel = selection.modelID
            }
        }
        return PrismPrivateBetaProviderSelection(
            providerID: activeProvider,
            apiKey: apiKey,
            model: selectedModel,
            baseURL: selectedBaseURL
        )
    }
    #endif

    /// Restart the bundled Core and wait for readiness, timing every stage.
    ///
    /// The old path waited up to 6 s for the child to die and then up to 45 s
    /// (90 × 0.5 s) for readiness even when the child had already exited — the
    /// observed ~50 s pause before the new process appeared. Both budgets are now
    /// bounded and every stage is written to the Core journal and diagnostics.
    @discardableResult
    func restartAndWait(
        stopTimeout: TimeInterval = PrismGatewayRestartTimings.defaultStopTimeout,
        readinessTimeout: TimeInterval = PrismGatewayRestartTimings.defaultReadinessTimeout
    ) async throws -> PrismGatewayRestartTimings {
        // Two triggers (launch recovery + a provider switch, or two UI actions) used to
        // interleave at every `await`: both stopped and started a child, leaving one Core
        // untracked and the WebSocket connected to the wrong port. Coalesce them.
        if let inFlight = restartTask {
            appendCoreLog("restart: another restart is already in flight; joining it")
            return try await inFlight.value
        }
        let task = Task { @MainActor in
            try await self.performRestartAndWait(
                stopTimeout: stopTimeout,
                readinessTimeout: readinessTimeout
            )
        }
        restartTask = task
        defer { restartTask = nil }
        return try await task.value
    }

    private func performRestartAndWait(
        stopTimeout: TimeInterval,
        readinessTimeout: TimeInterval
    ) async throws -> PrismGatewayRestartTimings {
        let totalStart = Date()
        let stopStart = Date()
        appendCoreLog("restart: stopping the previous Core process")
        await stopAndWait(timeout: stopTimeout)
        let stopSeconds = Date().timeIntervalSince(stopStart)
        appendCoreLog("restart: previous Core stopped in \(PrismProviderActivationFailure.format(stopSeconds)) s")

        let startStart = Date()
        guard start() else {
            let seconds = Date().timeIntervalSince(startStart)
            let timings = PrismGatewayRestartTimings(stop: stopSeconds, start: seconds, readiness: 0)
            lastRestartTimings = timings
            appendCoreLog("restart: start failed after \(PrismProviderActivationFailure.format(seconds)) s")
            throw PrismProviderStageFailure(
                stage: .coreRestart,
                reason: startupError ?? "Процесс Prism Core не запустился.",
                startupError: startupError,
                durationSeconds: Date().timeIntervalSince(totalStart),
                stageTimings: timings.summary
            )
        }
        let startSeconds = Date().timeIntervalSince(startStart)
        appendCoreLog("restart: Core spawned in \(PrismProviderActivationFailure.format(startSeconds)) s")

        let readyStart = Date()
        do {
            try await waitUntilReady(timeout: readinessTimeout)
        } catch {
            let seconds = Date().timeIntervalSince(readyStart)
            let timings = PrismGatewayRestartTimings(stop: stopSeconds, start: startSeconds, readiness: seconds)
            lastRestartTimings = timings
            appendCoreLog(
                "restart: readiness failed after \(PrismProviderActivationFailure.format(seconds)) s: "
                + "\(String(describing: error)); core_startup_error=\(startupError ?? "none")"
            )
            throw PrismProviderStageFailure(
                stage: .coreRestart,
                reason: "Prism Core не стал готов за \(PrismProviderActivationFailure.format(readinessTimeout)) с: "
                    + String(describing: error),
                startupError: startupError,
                durationSeconds: Date().timeIntervalSince(totalStart),
                stageTimings: timings.summary
            )
        }
        let readinessSeconds = Date().timeIntervalSince(readyStart)
        let timings = PrismGatewayRestartTimings(
            stop: stopSeconds,
            start: startSeconds,
            readiness: readinessSeconds
        )
        lastRestartTimings = timings
        appendCoreLog(
            "restart: Core ready in \(PrismProviderActivationFailure.format(timings.total)) s "
            + "(stop \(PrismProviderActivationFailure.format(stopSeconds)) s, "
            + "spawn \(PrismProviderActivationFailure.format(startSeconds)) s, "
            + "readiness \(PrismProviderActivationFailure.format(readinessSeconds)) s)"
        )
        return timings
    }

    func waitUntilReady(timeout: TimeInterval = PrismGatewayRestartTimings.defaultReadinessTimeout) async throws {
        let childProcess = process
        if launchConfiguration != nil {
            guard let childProcess else {
                throw PrismCoreServiceError.transport(startupError ?? "Prism Gateway process did not start")
            }
            guard childProcess.isRunning else {
                throw PrismCoreServiceError.transport(startupError ?? "Prism Gateway process is not running")
            }
        }

        guard var components = URLComponents(url: serviceEndpoint, resolvingAgainstBaseURL: false) else {
            throw PrismCoreServiceError.transport("Prism Gateway endpoint is invalid")
        }
        components.scheme = components.scheme == "wss" ? "https" : "http"
        components.path = "/api/status"
        components.query = nil
        guard let statusURL = components.url else {
            throw PrismCoreServiceError.transport("Prism Gateway readiness URL is invalid")
        }

        let deadline = Date().addingTimeInterval(max(1, timeout))
        var lastError = "Prism Core не ответил на проверку готовности"

        while Date() < deadline {
            if let childProcess, !childProcess.isRunning {
                throw PrismCoreServiceError.transport(startupError ?? "Prism Gateway process exited during startup")
            }
            do {
                if try await probeReadiness(at: statusURL) { return }
                lastError = "Prism Core ещё не готов"
            } catch {
                lastError = String(describing: error)
            }
            let remaining = deadline.timeIntervalSinceNow
            guard remaining > 0 else { break }
            let poll: UInt64 = remaining > 3 ? 250_000_000 : 100_000_000
            try await Task.sleep(nanoseconds: poll)
        }

        if let childProcess, !childProcess.isRunning {
            throw PrismCoreServiceError.transport(startupError ?? "Prism Gateway process exited before readiness")
        }
        throw PrismCoreServiceError.transport(
            "Prism Core не ответил за \(PrismProviderActivationFailure.format(timeout)) с: \(lastError)"
        )
    }

    /// One readiness probe. Returns `false` while the Core is still booting or
    /// answers with an incomplete status document; transport errors propagate and
    /// are retried by the caller until the deadline.
    private func probeReadiness(at statusURL: URL) async throws -> Bool {
        var request = URLRequest(url: statusURL)
        request.httpMethod = "GET"
        request.timeoutInterval = 2
        let (data, response) = try await URLSession.shared.data(for: request)
        guard let http = response as? HTTPURLResponse, http.statusCode == 200 else { return false }
        guard let body = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return false }
        return body["gateway_running"] is Bool
            && (body["gateway_state"] is String || body["gateway_state"] is NSNull)
            && body["overall"] is String
    }

    /// Fail early with an actionable message when macOS blocks the runtime directory.
    static func verifyRuntimeHomeAccess(_ runtimeHomeURL: URL) throws {
        let probe = runtimeHomeURL.appendingPathComponent(".prism-write-probe", isDirectory: false)
        do {
            try Data("ok".utf8).write(to: probe, options: .atomic)
            try? FileManager.default.removeItem(at: probe)
        } catch {
            throw PrismCoreServiceError.transport(
                "Prism не может записывать файлы в папку данных: системе это запрещено. "
                + "Перенесите приложение в /Applications или разрешите Prism Agent доступ к папке «Документы» "
                + "в «Системных настройках» → «Конфиденциальность и безопасность»."
            )
        }
    }

    static func seedDefaultConfigIfNeeded(from sourceURL: URL, into runtimeHomeURL: URL) throws -> Bool {
        try FileManager.default.createDirectory(at: runtimeHomeURL, withIntermediateDirectories: true)
        let targetURL = runtimeHomeURL.appendingPathComponent("config.yaml", isDirectory: false)
        guard !FileManager.default.fileExists(atPath: targetURL.path) else { return false }
        try FileManager.default.copyItem(at: sourceURL, to: targetURL)
        return true
    }

    func stop() {
        guard let process else { return }
        self.process = nil
        guard process.isRunning else {
            closeCoreLog()
            return
        }
        appendCoreLog("stop: terminating Core")
        closeCoreLog()
        process.terminate()
        let deadline = Date().addingTimeInterval(PrismGatewayRestartTimings.defaultStopTimeout)
        while process.isRunning, Date() < deadline {
            usleep(25_000)
        }
        if process.isRunning {
            kill(process.processIdentifier, SIGKILL)
            process.waitUntilExit()
        }
    }

    /// Stop the child without blocking the UI thread; escalate to SIGKILL fast.
    ///
    /// The old 6 s graceful window (plus an unbounded `waitUntilExit`) held the
    /// restart for the Core's own shutdown drain — the source of the ~50 s gap
    /// between "stopped" and "started" in the Core journal.
    func stopAndWait(timeout: TimeInterval = PrismGatewayRestartTimings.defaultStopTimeout) async {
        guard let process else { return }
        self.process = nil
        closeCoreLog()
        guard process.isRunning else { return }
        process.terminate()
        let deadline = Date().addingTimeInterval(max(0.2, timeout))
        while process.isRunning, Date() < deadline {
            try? await Task.sleep(nanoseconds: 25_000_000)
        }
        if process.isRunning {
            kill(process.processIdentifier, SIGKILL)
            let killDeadline = Date().addingTimeInterval(1)
            while process.isRunning, Date() < killDeadline {
                try? await Task.sleep(nanoseconds: 25_000_000)
            }
        }
    }
}
