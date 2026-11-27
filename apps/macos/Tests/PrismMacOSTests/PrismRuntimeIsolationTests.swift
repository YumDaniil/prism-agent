import Foundation
import XCTest
@testable import PrismMacOS

final class PrismRuntimeIsolationTests: XCTestCase {
    @MainActor
    func testSourceCheckoutBundleUsesProjectRuntimeDirectoryWithoutCreatingIt() throws {
        let fixture = try makeRuntimeHomeFixture(hasSourceMarker: true)
        defer { try? FileManager.default.removeItem(at: fixture.checkoutRoot) }

        let suiteName = "PrismRuntimeIsolation-\(UUID().uuidString)"
        let preferences = try XCTUnwrap(UserDefaults(suiteName: suiteName))
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let runtime = PrismGatewayRuntime(
            resourcesURL: fixture.resourcesURL,
            userHomeURL: fixture.checkoutRoot,
            preferences: preferences,
            isUIPreview: true
        )
        let expectedRuntimeHome = fixture.checkoutRoot.appendingPathComponent(".prism-agent", isDirectory: true)

        XCTAssertNotNil(runtime.bundledLayout)
        XCTAssertEqual(runtime.launchConfiguration?.runtimeHomeURL, expectedRuntimeHome.standardizedFileURL)
        XCTAssertFalse(expectedRuntimeHome.path.hasPrefix(fixture.appBundleURL.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: expectedRuntimeHome.path), "Resolving the runtime home must not create it")
    }

    @MainActor
    func testCorePreviewUsesValidatedHomeForRuntimeConfiguration() throws {
        let fixture = try makeRuntimeHomeFixture(hasSourceMarker: true)
        defer { try? FileManager.default.removeItem(at: fixture.checkoutRoot) }

        let scratchRoot = fixture.checkoutRoot.appendingPathComponent(".prism-build-scratch", isDirectory: true)
        try FileManager.default.createDirectory(at: scratchRoot, withIntermediateDirectories: true)
        let previewHome = scratchRoot.appendingPathComponent("core-preview-home", isDirectory: true)
        let mismatchedUserHome = fixture.checkoutRoot.appendingPathComponent("outside-scratch-user-home", isDirectory: true)
        let arguments = [
            "Prism", "--ui-preview", "--core-preview",
            "--core-preview-home=\(previewHome.path)"
        ]
        let runtimeHome = try PrismGatewayRuntime.resolveRuntimeHome(
            resourcesURL: fixture.resourcesURL,
            userHomeURL: previewHome,
            environment: [:],
            arguments: arguments
        )
        let temporaryDirectoryPath = try XCTUnwrap(
            ProcessInfo.processInfo.environment["PRISM_TEST_TEMP_DIR"],
            "Core-preview runtime fixtures and preferences must stay inside checkout scratch"
        )
        let temporaryDirectory = URL(fileURLWithPath: temporaryDirectoryPath, isDirectory: true).standardizedFileURL
        guard temporaryDirectory.path.contains("/.prism-build-scratch/") else {
            throw XCTSkip("Synthetic runtime fixtures and preferences must remain inside checkout scratch")
        }
        let suiteName = "PrismRuntimeIsolation-\(temporaryDirectory.lastPathComponent)-\(UUID().uuidString)"
        let preferences = try XCTUnwrap(UserDefaults(suiteName: suiteName))
        defer { preferences.removePersistentDomain(forName: suiteName) }

        let runtime = PrismGatewayRuntime(
            resourcesURL: fixture.resourcesURL,
            userHomeURL: previewHome,
            preferences: preferences,
            arguments: arguments,
            isUIPreview: true
        )
        let configuration = try XCTUnwrap(runtime.launchConfiguration, "A matching validated preview home should create a launch configuration")
        let environment = configuration.environment(parentEnvironment: [:])
        let layout = PrismBundledRuntimeLayout(resourcesURL: fixture.resourcesURL)
        let checkoutRuntimeHome = fixture.checkoutRoot.appendingPathComponent(".prism-agent", isDirectory: true)

        XCTAssertEqual(runtimeHome, previewHome.standardizedFileURL)
        XCTAssertEqual(configuration.runtimeHomeURL, previewHome.standardizedFileURL)
        XCTAssertTrue(runtimeHome.path.hasPrefix(scratchRoot.standardizedFileURL.path + "/"))
        XCTAssertEqual(environment["HOME"], previewHome.standardizedFileURL.path)
        XCTAssertEqual(environment["PRISM_HOME"], previewHome.standardizedFileURL.path)
        XCTAssertEqual(environment["HERMES_HOME"], previewHome.standardizedFileURL.path)
        XCTAssertNotEqual(runtimeHome, checkoutRuntimeHome.standardizedFileURL)
        XCTAssertFalse(FileManager.default.fileExists(atPath: checkoutRuntimeHome.path))

        let mismatchedRuntime = PrismGatewayRuntime(
            resourcesURL: fixture.resourcesURL,
            userHomeURL: mismatchedUserHome,
            preferences: preferences,
            arguments: arguments,
            isUIPreview: true
        )
        XCTAssertNil(
            mismatchedRuntime.launchConfiguration,
            "A core preview whose userHomeURL differs from its validated preview home must fail closed"
        )
        XCTAssertNil(mismatchedRuntime.process, "A rejected core preview must not launch Gateway")
        XCTAssertNotNil(mismatchedRuntime.startupError)

        #if PRISM_PRIVATE_BETA
        let betaDistribution = PrismDistributionConfiguration(channel: "private-beta", enabledPrivateBetaProviderIDs: ["opencode-go"])
        let betaConfiguration = PrismGatewayLaunchConfiguration(
            executableURL: layout.pythonExecutableURL,
            pythonImportURLs: layout.importPathURLs,
            runtimeHomeURL: runtimeHome,
            userHomeURL: previewHome,
            port: 23456,
            authToken: "synthetic-core-preview-token",
            distribution: betaDistribution,
            isCorePreview: true
        )
        let betaEnvironment = betaConfiguration.environment(
            parentEnvironment: [:],
            privateBetaSelection: nil
        )
        XCTAssertEqual(betaEnvironment["PRISM_PRIVATE_BETA_RUNTIME_HOME"], previewHome.standardizedFileURL.path)
        XCTAssertEqual(betaEnvironment["PRISM_PRIVATE_BETA_CORE_PREVIEW"], "1")
        XCTAssertEqual(
            betaEnvironment["PRISM_PRIVATE_BETA_PROVIDER_CONFIG"],
            previewHome.appendingPathComponent("private-beta-providers.json", isDirectory: false).standardizedFileURL.path
        )
        #endif

        let invalidArguments = [
            "Prism", "--core-preview",
            "--core-preview-home=\(scratchRoot.path)/../outside-preview"
        ]
        XCTAssertThrowsError(try PrismGatewayRuntime.resolveRuntimeHome(
            resourcesURL: fixture.resourcesURL,
            userHomeURL: previewHome,
            environment: [:],
            arguments: invalidArguments
        ), "Invalid Core preview homes must fail closed")
    }

    @MainActor
    func testSourceCheckoutRequiresExactHermesProviderMarker() throws {
        let fixture = try makeRuntimeHomeFixture(hasSourceMarker: false)
        defer { try? FileManager.default.removeItem(at: fixture.checkoutRoot) }

        let suiteName = "PrismRuntimeIsolation-\(UUID().uuidString)"
        let preferences = try XCTUnwrap(UserDefaults(suiteName: suiteName))
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let runtime = PrismGatewayRuntime(
            resourcesURL: fixture.resourcesURL,
            userHomeURL: fixture.checkoutRoot,
            preferences: preferences,
            isUIPreview: true
        )

        XCTAssertEqual(
            runtime.launchConfiguration?.runtimeHomeURL,
            PrismGatewayRuntime.appOwnedRuntimeHome(userHomeURL: fixture.checkoutRoot),
            "A bundle without the exact hermes_cli/providers.py marker retains the existing Application Support fallback"
        )
        XCTAssertFalse(FileManager.default.fileExists(atPath: fixture.checkoutRoot.appendingPathComponent(".prism-agent").path))
    }

    @MainActor
    func testSourceCheckoutRuntimeSymlinkFailsClosed() throws {
        let fixture = try makeRuntimeHomeFixture(hasSourceMarker: true)
        defer { try? FileManager.default.removeItem(at: fixture.checkoutRoot) }

        let runtimeHome = fixture.checkoutRoot.appendingPathComponent(".prism-agent", isDirectory: true)
        let externalTarget = fixture.checkoutRoot.deletingLastPathComponent()
            .appendingPathComponent("synthetic-runtime-target-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createSymbolicLink(atPath: runtimeHome.path, withDestinationPath: externalTarget.path)

        let suiteName = "PrismRuntimeIsolation-\(UUID().uuidString)"
        let preferences = try XCTUnwrap(UserDefaults(suiteName: suiteName))
        defer { preferences.removePersistentDomain(forName: suiteName) }
        let runtime = PrismGatewayRuntime(
            resourcesURL: fixture.resourcesURL,
            userHomeURL: fixture.checkoutRoot,
            preferences: preferences,
            isUIPreview: true
        )

        XCTAssertNil(runtime.launchConfiguration, "A project runtime symlink must not be followed or accepted")
        XCTAssertNotNil(runtime.startupError)
    }

    @MainActor
    func testRuntimeResolutionRejectsExternalAndTraversingPrismHomeOverrides() throws {
        let temporaryDirectory = try XCTUnwrap(
            ProcessInfo.processInfo.environment["PRISM_TEST_TEMP_DIR"],
            "The path-isolation tests require a temporary directory inside checkout scratch"
        )
        let temporaryDirectoryURL = URL(fileURLWithPath: temporaryDirectory, isDirectory: true).standardizedFileURL
        guard temporaryDirectoryURL.path.contains("/.prism-build-scratch/") else {
            throw XCTSkip("Synthetic runtime paths must remain inside checkout scratch")
        }
        let syntheticRoot = temporaryDirectoryURL
            .appendingPathComponent("RuntimeResolution-\(UUID().uuidString)", isDirectory: true)
        let fallback = PrismGatewayRuntime.appOwnedRuntimeHome(userHomeURL: syntheticRoot)
        let externalPath = syntheticRoot.deletingLastPathComponent()
            .appendingPathComponent("synthetic-external-runtime", isDirectory: true).path
        let traversingPath = syntheticRoot.path + "/../synthetic-external-runtime"

        for configuredPath in [externalPath, traversingPath] {
            XCTAssertEqual(
                PrismGatewayRuntime.resolveRuntimeHome(
                    userHomeURL: syntheticRoot,
                    environment: ["PRISM_HOME": configuredPath]
                ),
                fallback,
                "PRISM_HOME must not redirect runtime data outside the app-owned location"
            )
        }
    }

    func testBundledCoreStartsOnlyForRegularApplicationLaunch() {
        XCTAssertTrue(PrismGatewayRuntime.shouldStartBundledCore(arguments: ["Prism"]))
        XCTAssertFalse(PrismGatewayRuntime.shouldStartBundledCore(arguments: ["Prism", "--ui-preview"]))
        XCTAssertFalse(PrismGatewayRuntime.shouldStartBundledCore(arguments: ["Prism", "--ui-smoke"]))
        XCTAssertFalse(PrismGatewayRuntime.shouldStartBundledCore(arguments: ["Prism", "--smoke"]))

        let bundled = URL(string: "ws://127.0.0.1:23456/api/ws")!
        let development = URL(string: "ws://127.0.0.1:9119/api/ws")!
        XCTAssertEqual(
            PrismGatewayRuntime.serviceEndpoint(
                arguments: ["Prism"], bundledEndpoint: bundled, developmentEndpoint: development
            ),
            bundled
        )
        XCTAssertEqual(
            PrismGatewayRuntime.serviceEndpoint(
                arguments: ["Prism"], bundledEndpoint: nil, developmentEndpoint: development
            ),
            development,
            "Regular launches retain the existing development fallback when no bundled endpoint exists"
        )
        XCTAssertNil(
            PrismGatewayRuntime.serviceEndpoint(
                arguments: ["Prism", "--ui-preview"], bundledEndpoint: bundled, developmentEndpoint: development
            ),
            "Visual-only preview must not select a Gateway endpoint"
        )
    }

    func testOfflinePreviewServiceRejectsRPCWithoutConnecting() async {
        let service = PrismCoreServiceClient(endpoint: nil)

        XCTAssertFalse(service.status.isConnected)
        do {
            _ = try await service.createSession(title: "Visual preview")
            XCTFail("An offline preview service must reject RPC locally")
        } catch let error as PrismCoreServiceError {
            guard case .transport = error else {
                XCTFail("Expected local transport rejection, received \\(error)")
                return
            }
        } catch {
            XCTFail("Expected PrismCoreServiceError, received \\(error)")
        }
        XCTAssertFalse(service.status.isConnected)
    }

    func testCorePreviewRejectsParentTraversalInHomePath() throws {
        let fixture = try makeCorePreviewPathFixture()
        defer { try? FileManager.default.removeItem(at: fixture.fixtureRoot) }

        let traversingHomePath = fixture.scratchURL.path + "/../outside-scratch/core-preview-home"
        let arguments = ["PrismMacOS", "--core-preview", "--core-preview-home=\(traversingHomePath)"]

        XCTAssertNil(PrismGatewayRuntime.corePreviewHomeURL(arguments: arguments, resourcesURL: fixture.resourcesURL))
        XCTAssertFalse(PrismGatewayRuntime.shouldStartBundledCore(arguments: arguments, resourcesURL: fixture.resourcesURL))
    }

    func testCorePreviewRejectsHomeFromForeignCheckoutScratch() throws {
        let fixture = try makeCorePreviewPathFixture()
        defer { try? FileManager.default.removeItem(at: fixture.fixtureRoot) }

        let foreignCheckoutRoot = fixture.fixtureRoot.appendingPathComponent("foreign-checkout", isDirectory: true)
        let foreignScratchURL = foreignCheckoutRoot.appendingPathComponent(".prism-build-scratch", isDirectory: true)
        try FileManager.default.createDirectory(at: foreignScratchURL, withIntermediateDirectories: true)
        let foreignHomeURL = foreignScratchURL.appendingPathComponent("core-preview-home", isDirectory: true)
        let arguments = ["PrismMacOS", "--core-preview", "--core-preview-home=\(foreignHomeURL.path)"]

        XCTAssertNil(PrismGatewayRuntime.corePreviewHomeURL(arguments: arguments, resourcesURL: fixture.resourcesURL))
        XCTAssertFalse(PrismGatewayRuntime.shouldStartBundledCore(arguments: arguments, resourcesURL: fixture.resourcesURL))
    }

    func testCorePreviewRejectsSymlinkEscapeFromCheckoutScratch() throws {
        let fixture = try makeCorePreviewPathFixture()
        defer { try? FileManager.default.removeItem(at: fixture.fixtureRoot) }

        let escapeURL = fixture.scratchURL.appendingPathComponent("escape", isDirectory: true)
        try FileManager.default.createSymbolicLink(
            atPath: escapeURL.path,
            withDestinationPath: fixture.outsideScratchURL.path
        )
        XCTAssertTrue(fixture.outsideScratchURL.path.hasPrefix(fixture.checkoutRoot.path + "/"))

        let escapedHomePath = escapeURL.appendingPathComponent("core-preview-home", isDirectory: true).path
        let arguments = ["PrismMacOS", "--core-preview", "--core-preview-home=\(escapedHomePath)"]

        XCTAssertNil(PrismGatewayRuntime.corePreviewHomeURL(arguments: arguments, resourcesURL: fixture.resourcesURL))
        XCTAssertFalse(PrismGatewayRuntime.shouldStartBundledCore(arguments: arguments, resourcesURL: fixture.resourcesURL))
    }

    func testCorePreviewIsolatesUserDataAndStartsOnlyWithExplicitHome() throws {
        let fixture = try makeCorePreviewPathFixture()
        defer { try? FileManager.default.removeItem(at: fixture.fixtureRoot) }

        let ordinaryHome = fixture.fixtureRoot.appendingPathComponent("ordinary-user", isDirectory: true)
        let isolatedHome = fixture.scratchURL.appendingPathComponent("core-preview-home", isDirectory: true)
        let arguments = [
            "Prism", "--ui-preview", "--core-preview",
            "--core-preview-home=\(isolatedHome.path)"
        ]

        XCTAssertTrue(PrismGatewayRuntime.usesIsolatedPreviewStores(arguments: arguments))
        XCTAssertTrue(PrismGatewayRuntime.shouldStartBundledCore(arguments: arguments, resourcesURL: fixture.resourcesURL))
        XCTAssertEqual(
            PrismGatewayRuntime.runtimeUserHomeURL(
                arguments: arguments,
                fallbackHomeURL: ordinaryHome,
                resourcesURL: fixture.resourcesURL
            ),
            Optional(isolatedHome.standardizedFileURL)
        )
        XCTAssertFalse(PrismGatewayRuntime.shouldStartBundledCore(arguments: ["Prism", "--ui-preview"]))
        XCTAssertFalse(PrismGatewayRuntime.shouldStartBundledCore(
            arguments: ["Prism", "--core-preview"],
            resourcesURL: fixture.resourcesURL
        ))
        XCTAssertNil(PrismGatewayRuntime.runtimeUserHomeURL(
            arguments: ["Prism", "--core-preview"],
            fallbackHomeURL: ordinaryHome,
            resourcesURL: fixture.resourcesURL
        ))

        let bundled = URL(string: "ws://127.0.0.1:23456/api/ws")!
        let development = URL(string: "ws://127.0.0.1:9119/api/ws")!
        XCTAssertEqual(
            PrismGatewayRuntime.serviceEndpoint(
                arguments: arguments,
                bundledEndpoint: bundled,
                developmentEndpoint: development,
                resourcesURL: fixture.resourcesURL
            ),
            bundled
        )
        XCTAssertNil(
            PrismGatewayRuntime.serviceEndpoint(
                arguments: arguments, bundledEndpoint: nil, developmentEndpoint: development,
                resourcesURL: fixture.resourcesURL
            ),
            "A Core preview without its bundled endpoint must remain offline"
        )
        XCTAssertNil(
            PrismGatewayRuntime.serviceEndpoint(
                arguments: ["Prism", "--ui-preview", "--core-preview"],
                bundledEndpoint: bundled,
                developmentEndpoint: development,
                resourcesURL: fixture.resourcesURL
            ),
            "An incomplete Core preview must not fall back to the development endpoint"
        )
    }

    @MainActor
    func testPackagedCorePreviewConnectsNativeModelWithoutProviderCalls() async throws {
        guard let appPath = ProcessInfo.processInfo.environment["PRISM_BUNDLED_CORE_TEST_APP"],
              let homePath = ProcessInfo.processInfo.environment["PRISM_BUNDLED_CORE_TEST_HOME"] else {
            throw XCTSkip("Set PRISM_BUNDLED_CORE_TEST_APP and PRISM_BUNDLED_CORE_TEST_HOME to run the isolated bundled-Core check")
        }

        let resourcesURL = URL(fileURLWithPath: appPath, isDirectory: true)
            .appendingPathComponent("Contents/Resources", isDirectory: true)
        let layout = PrismBundledRuntimeLayout(resourcesURL: resourcesURL)
        XCTAssertTrue(layout.isComplete(), "The selected app does not contain the bundled Prism runtime")

        let temporaryDirectoryPath = try XCTUnwrap(
            ProcessInfo.processInfo.environment["PRISM_TEST_TEMP_DIR"],
            "The packaged-Core check requires a temporary directory inside checkout scratch"
        )
        let testTemporaryDirectory = URL(fileURLWithPath: temporaryDirectoryPath, isDirectory: true).standardizedFileURL
        guard testTemporaryDirectory.path.contains("/.prism-build-scratch/") else {
            throw XCTSkip("Packaged-Core fixtures must remain inside checkout scratch")
        }
        let isolatedHome = URL(fileURLWithPath: homePath, isDirectory: true).standardizedFileURL
        guard isolatedHome.path.hasPrefix(testTemporaryDirectory.path + "/") else {
            throw XCTSkip("The packaged-Core home must remain inside PRISM_TEST_TEMP_DIR")
        }
        try FileManager.default.createDirectory(at: isolatedHome, withIntermediateDirectories: true)

        let arguments = [
            "PrismMacOS", "--ui-preview", "--core-preview",
            "--core-preview-home=\(isolatedHome.path)"
        ]
        let fallbackHome = URL(fileURLWithPath: "/Users/ordinary-user", isDirectory: true)
        let runtimeUserHome = try XCTUnwrap(PrismGatewayRuntime.runtimeUserHomeURL(
            arguments: arguments,
            fallbackHomeURL: fallbackHome,
            resourcesURL: resourcesURL
        ))
        XCTAssertEqual(runtimeUserHome, isolatedHome.standardizedFileURL)
        let isUIPreview = PrismGatewayRuntime.usesIsolatedPreviewStores(arguments: arguments)
        XCTAssertTrue(isUIPreview)

        let suiteName = "PrismBundledCoreIntegration-\(UUID().uuidString)"
        let preferences = try XCTUnwrap(UserDefaults(suiteName: suiteName))
        let distribution = PrismDistributionConfiguration(channel: "private-beta", enabledPrivateBetaProviderIDs: ["deepseek"])
        let runtime = PrismGatewayRuntime(
            resourcesURL: resourcesURL,
            userHomeURL: runtimeUserHome,
            preferences: preferences,
            distribution: distribution,
            arguments: arguments,
            isUIPreview: isUIPreview
        )
        #if PRISM_PRIVATE_BETA
        XCTAssertTrue(runtime.launchConfiguration?.arguments.contains("prism_cli.private_beta_boot") == true)
        #endif

        let modelBundleIdentifier = "dev.prism.integration.\(UUID().uuidString)"
        let processIdentifier = Int(ProcessInfo.processInfo.processIdentifier)
        let modelPreferenceSuite = "\(modelBundleIdentifier).private-beta-preview.preferences.\(processIdentifier)"
        let modelPreferences = try XCTUnwrap(UserDefaults(suiteName: modelPreferenceSuite))
        let endpoint = PrismGatewayRuntime.serviceEndpoint(
            arguments: arguments,
            bundledEndpoint: runtime.launchConfiguration?.endpoint,
            developmentEndpoint: PrismGatewayRuntime.developmentEndpoint,
            resourcesURL: resourcesURL
        )
        XCTAssertEqual(endpoint, runtime.serviceEndpoint)
        let service = PrismCoreServiceClient(endpoint: endpoint)
        let model = PrismApplicationComposition.makeModel(
            service: service,
            distribution: distribution,
            isUIPreview: isUIPreview,
            bundleIdentifier: modelBundleIdentifier,
            processIdentifier: processIdentifier
        )

        defer {
            runtime.stop()
            preferences.removePersistentDomain(forName: suiteName)
            modelPreferences.removePersistentDomain(forName: modelPreferenceSuite)
            try? FileManager.default.removeItem(at: isolatedHome)
        }

        try await PrismCoreStartupCoordinator.connectIfNeeded(runtime: runtime, model: model, arguments: arguments)

        XCTAssertTrue(model.hasCompletedCoreHandshake)
        XCTAssertTrue(service.status.isConnected)
        XCTAssertTrue(model.availableModelProviders.isEmpty, "The isolated launch must not select a provider or load its credentials")
    }

    func testRuntimeEnvironmentContainsOnlyExplicitLaunchSettings() {
        let resources = URL(fileURLWithPath: "/Applications/Prism.app/Contents/Resources", isDirectory: true)
        let layout = PrismBundledRuntimeLayout(resourcesURL: resources)
        let configuration = PrismGatewayLaunchConfiguration(
            executableURL: layout.pythonExecutableURL,
            pythonImportURLs: layout.importPathURLs,
            runtimeHomeURL: URL(fileURLWithPath: "/Users/test/Prism Runtime", isDirectory: true),
            userHomeURL: URL(fileURLWithPath: "/Users/test", isDirectory: true),
            port: 23456,
            authToken: "synthetic-loopback-token"
        )

        let environment = configuration.environment(parentEnvironment: [
            "HOME": "/untrusted/parent-home",
            "PATH": "/untrusted/parent-bin",
            "TMPDIR": "/untrusted/parent-tmp",
            "LC_ALL": "parent-locale-sentinel",
            "UNRELATED_PARENT_SETTING": "parent-value-sentinel",
            "SECOND_UNRELATED": "second-parent-sentinel",
            "OTHER_PROVIDER_TOKEN": "synthetic-unselected-token-sentinel"
        ])
        let expectedNames: Set<String> = [
            "HOME", "PATH", "PYTHONPATH", "PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE",
            "PRISM_CLI", "PRISM_HOME", "HERMES_HOME", "HERMES_DASHBOARD_SESSION_TOKEN",
            "PRISM_PARENT_PID",
            // Delegation ceilings travel with the launch environment.
            "PRISM_DELEGATION_MAX_CONCURRENT", "PRISM_DELEGATION_MAX_DEPTH"
        ]

        XCTAssertEqual(Set(environment.keys), expectedNames)
        XCTAssertEqual(environment["HOME"], configuration.userHomeURL.path)
        XCTAssertEqual(environment["PRISM_HOME"], configuration.runtimeHomeURL.path)
        XCTAssertEqual(environment["HERMES_HOME"], configuration.runtimeHomeURL.path)
        XCTAssertEqual(environment["HERMES_DASHBOARD_SESSION_TOKEN"], configuration.authToken)
        XCTAssertEqual(environment["PRISM_PARENT_PID"], String(ProcessInfo.processInfo.processIdentifier))
        XCTAssertEqual(environment["PATH"], [
            configuration.executableURL.deletingLastPathComponent().path,
            "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"
        ].joined(separator: ":"))
    }

    func testRuntimeDoesNotInheritProviderCredentialEnvironment() {
        let resources = URL(fileURLWithPath: "/Applications/Prism.app/Contents/Resources", isDirectory: true)
        let layout = PrismBundledRuntimeLayout(resourcesURL: resources)
        let configuration = PrismGatewayLaunchConfiguration(
            executableURL: layout.pythonExecutableURL,
            pythonImportURLs: layout.importPathURLs,
            runtimeHomeURL: URL(fileURLWithPath: "/Users/test/.hermes/prism-runtime", isDirectory: true),
            userHomeURL: URL(fileURLWithPath: "/Users/test", isDirectory: true),
            port: 23456,
            authToken: "test-loopback-token"
        )

        let environment = configuration.environment(parentEnvironment: [
            "OPENAI_API_KEY": "inherited-test-sentinel-not-a-credential",
            "OPENAI_BASE_URL": "https://unexpected.invalid/v1",
            "PRISM_MODEL_PROVIDER": "openai-codex",
            "PRISM_MODEL_NAME": "gpt-6-luna",
            "HERMES_OAUTH_FILE": "/untrusted/parent/auth.json",
            "HERMES_ISO_CERTIFY_SYNTH_TURN": "1",
            "PGPASSWORD": "synthetic-postgres-password-sentinel",
            "DOCKER_AUTH_CONFIG": "synthetic-docker-auth-config-sentinel"
        ])

        XCTAssertNil(environment["OPENAI_API_KEY"])
        XCTAssertNil(environment["OPENAI_BASE_URL"])
        XCTAssertNil(environment["PRISM_MODEL_PROVIDER"])
        XCTAssertNil(environment["PRISM_MODEL_NAME"])
        XCTAssertNil(environment["HERMES_OAUTH_FILE"])
        XCTAssertNil(environment["HERMES_ISO_CERTIFY_SYNTH_TURN"])
        XCTAssertNil(environment["PGPASSWORD"])
        XCTAssertNil(environment["DOCKER_AUTH_CONFIG"])
        XCTAssertEqual(environment["HERMES_HOME"], configuration.runtimeHomeURL.path)
        XCTAssertEqual(environment["PRISM_HOME"], configuration.runtimeHomeURL.path)
    }

    #if PRISM_PRIVATE_BETA
    func testPrivateBetaOpenCodeGoInjectsOnlyItsAppKeyAndDirectRoute() {
        let userHome = URL(fileURLWithPath: "/Users/test", isDirectory: true)
        let distribution = PrismDistributionConfiguration(
            channel: "private-beta", enabledPrivateBetaProviderIDs: ["opencode-go"]
        )
        let runtimeHome = PrismGatewayRuntime.appOwnedRuntimeHome(userHomeURL: userHome, distribution: distribution)
        let layout = PrismBundledRuntimeLayout(
            resourcesURL: URL(fileURLWithPath: "/Applications/Prism Agent beta.app/Contents/Resources", isDirectory: true)
        )
        let configuration = PrismGatewayLaunchConfiguration(
            executableURL: layout.pythonExecutableURL,
            pythonImportURLs: layout.importPathURLs,
            runtimeHomeURL: runtimeHome,
            userHomeURL: userHome,
            port: 23456,
            authToken: "private-beta-test-token",
            distribution: distribution
        )

        let environment = configuration.environment(
            parentEnvironment: [
                "OPENCODE_GO_API_KEY": "inherited-go-key-sentinel",
                "OPENCODE_ZEN_API_KEY": "inherited-zen-key-sentinel",
                "OPENCODE_GO_BASE_URL": "https://unexpected.invalid/v1",
                "DEEPSEEK_API_KEY": "inherited-deepseek-key-sentinel",
                "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "deepseek"
            ],
            privateBetaSelection: PrismPrivateBetaProviderSelection(
                providerID: "opencode-go",
                apiKey: "synthetic-opencode-go-runtime-sentinel",
                model: "fixture-go-model"
            )
        )

        XCTAssertEqual(environment["PRISM_PRIVATE_BETA_ACTIVE_PROVIDER"], "opencode-go")
        XCTAssertEqual(environment["PRISM_PRIVATE_BETA_ENABLED_PROVIDERS"], "opencode-go")
        XCTAssertEqual(environment["OPENCODE_GO_API_KEY"], "synthetic-opencode-go-runtime-sentinel")
        XCTAssertEqual(environment["PRISM_MODEL_PROVIDER"], "opencode-go")
        XCTAssertEqual(environment["PRISM_MODEL_NAME"], "fixture-go-model")
        XCTAssertNil(environment["OPENCODE_ZEN_API_KEY"])
        XCTAssertNil(environment["OPENCODE_GO_BASE_URL"])
        XCTAssertNil(environment["DEEPSEEK_API_KEY"])
    }

    func testPrivateBetaRuntimeUsesDirectRoutesAndIgnoresInheritedEndpointOverrides() {
        let cases = [
            ("opencode-go", "OPENCODE_GO_API_KEY"),
            ("opencode-zen", "OPENCODE_ZEN_API_KEY"),
            ("minimax", "MINIMAX_API_KEY"),
            ("deepseek", "DEEPSEEK_API_KEY"),
            ("ollama-cloud", "OLLAMA_API_KEY"),
            ("openrouter", "OPENROUTER_API_KEY"),
            ("anthropic", "ANTHROPIC_API_KEY"),
            ("xai", "XAI_API_KEY"),
            ("nvidia", "NVIDIA_API_KEY"),
            ("xiaomi", "XIAOMI_API_KEY"),
            ("arcee", "ARCEEAI_API_KEY"),
            ("gmi", "GMI_API_KEY"),
            ("azure-foundry", "AZURE_FOUNDRY_API_KEY"),
            ("alibaba-coding-plan-cn", "ALIBABA_CODING_PLAN_CN_API_KEY"),
            ("alibaba-coding-plan", "ALIBABA_CODING_PLAN_API_KEY"),
            ("alibaba-token-plan-cn", "ALIBABA_TOKEN_PLAN_CN_API_KEY"),
            ("alibaba-token-plan", "ALIBABA_TOKEN_PLAN_API_KEY"),
            ("alibaba-cn", "DASHSCOPE_API_KEY"),
            ("commandcode", "COMMANDCODE_API_KEY"),
            ("commandcode-anthropic", "COMMANDCODE_API_KEY"),
            ("deepinfra", "DEEPINFRA_API_KEY"),
            ("copilot", "COPILOT_GITHUB_TOKEN")
        ]
        let baseURLEnvironmentNames = [
            "OPENAI_BASE_URL", "OPENCODE_GO_BASE_URL", "OPENCODE_ZEN_BASE_URL",
            "MINIMAX_BASE_URL", "DEEPSEEK_BASE_URL", "OLLAMA_BASE_URL", "AZURE_FOUNDRY_BASE_URL"
        ]
        let userHome = URL(fileURLWithPath: "/Users/test", isDirectory: true)
        let distribution = PrismDistributionConfiguration(
            channel: "private-beta", enabledPrivateBetaProviderIDs: cases.map(\.0)
        )
        let runtimeHome = PrismGatewayRuntime.appOwnedRuntimeHome(userHomeURL: userHome, distribution: distribution)
        let layout = PrismBundledRuntimeLayout(
            resourcesURL: URL(fileURLWithPath: "/Applications/Prism Agent beta.app/Contents/Resources", isDirectory: true)
        )
        let configuration = PrismGatewayLaunchConfiguration(
            executableURL: layout.pythonExecutableURL,
            pythonImportURLs: layout.importPathURLs,
            runtimeHomeURL: runtimeHome,
            userHomeURL: userHome,
            port: 23456,
            authToken: "private-beta-test-token",
            distribution: distribution
        )

        for selected in cases {
            var parent: [String: String] = [:]
            for candidate in cases {
                parent[candidate.1] = "inherited-\(candidate.0)-key-sentinel"
            }
            for name in baseURLEnvironmentNames {
                parent[name] = "https://unexpected.invalid/provider-override"
            }
            let selectedKey = "synthetic-\(selected.0)-runtime-sentinel"
            let environment = configuration.environment(
                parentEnvironment: parent,
                privateBetaSelection: PrismPrivateBetaProviderSelection(
                    providerID: selected.0,
                    apiKey: selectedKey,
                    model: "fixture-model"
                )
            )

            XCTAssertEqual(environment["PRISM_PRIVATE_BETA_ACTIVE_PROVIDER"], selected.0)
            XCTAssertEqual(environment[selected.1], selectedKey)
            XCTAssertEqual(environment["PRISM_MODEL_PROVIDER"], selected.0)
            XCTAssertEqual(environment["PRISM_MODEL_NAME"], "fixture-model")
            for name in baseURLEnvironmentNames {
                XCTAssertNil(environment[name])
            }
            for unselected in cases where unselected.0 != selected.0 && unselected.1 != selected.1 {
                XCTAssertNil(environment[unselected.1])
            }
        }
    }

    func testAzureFoundryInjectsOnlyTheSelectedEndpointAndCredential() {
        let userHome = URL(fileURLWithPath: "/Users/test", isDirectory: true)
        let distribution = PrismDistributionConfiguration(
            channel: "private-beta", enabledPrivateBetaProviderIDs: ["azure-foundry", "openrouter"]
        )
        let runtimeHome = PrismGatewayRuntime.appOwnedRuntimeHome(userHomeURL: userHome, distribution: distribution)
        let layout = PrismBundledRuntimeLayout(
            resourcesURL: URL(fileURLWithPath: "/Applications/Prism Agent beta.app/Contents/Resources", isDirectory: true)
        )
        let configuration = PrismGatewayLaunchConfiguration(
            executableURL: layout.pythonExecutableURL,
            pythonImportURLs: layout.importPathURLs,
            runtimeHomeURL: runtimeHome,
            userHomeURL: userHome,
            port: 23456,
            authToken: "private-beta-test-token",
            distribution: distribution
        )
        let parent = [
            "AZURE_FOUNDRY_API_KEY": "inherited-foundry-key-sentinel",
            "AZURE_FOUNDRY_BASE_URL": "https://inherited.example.invalid/openai/v1",
            "OPENROUTER_API_KEY": "inherited-openrouter-key-sentinel"
        ]

        let foundryEnvironment = configuration.environment(
            parentEnvironment: parent,
            privateBetaSelection: PrismPrivateBetaProviderSelection(
                providerID: "azure-foundry",
                apiKey: "synthetic-foundry-runtime-sentinel",
                model: "fixture-deployment",
                baseURL: "https://resource.example.invalid/openai/v1"
            )
        )

        XCTAssertEqual(foundryEnvironment["AZURE_FOUNDRY_API_KEY"], "synthetic-foundry-runtime-sentinel")
        XCTAssertEqual(foundryEnvironment["AZURE_FOUNDRY_BASE_URL"], "https://resource.example.invalid/openai/v1")
        XCTAssertEqual(foundryEnvironment["PRISM_MODEL_PROVIDER"], "azure-foundry")
        XCTAssertNil(foundryEnvironment["OPENROUTER_API_KEY"])

        let openRouterEnvironment = configuration.environment(
            parentEnvironment: parent,
            privateBetaSelection: PrismPrivateBetaProviderSelection(
                providerID: "openrouter",
                apiKey: "synthetic-openrouter-runtime-sentinel",
                model: "fixture-model",
                baseURL: nil
            )
        )
        XCTAssertEqual(openRouterEnvironment["OPENROUTER_API_KEY"], "synthetic-openrouter-runtime-sentinel")
        XCTAssertNil(openRouterEnvironment["AZURE_FOUNDRY_API_KEY"])
        XCTAssertNil(openRouterEnvironment["AZURE_FOUNDRY_BASE_URL"])
    }

    func testCommandCodeSelectionLeavesOnlyTheCommandCodeCredential() {
        let userHome = URL(fileURLWithPath: "/Users/test", isDirectory: true)
        let distribution = PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: [
                "commandcode", "commandcode-anthropic", "deepseek", "openrouter", "azure-foundry"
            ]
        )
        let layout = PrismBundledRuntimeLayout(
            resourcesURL: URL(fileURLWithPath: "/Applications/Prism Agent beta.app/Contents/Resources", isDirectory: true)
        )
        let configuration = PrismGatewayLaunchConfiguration(
            executableURL: layout.pythonExecutableURL,
            pythonImportURLs: layout.importPathURLs,
            runtimeHomeURL: PrismGatewayRuntime.appOwnedRuntimeHome(userHomeURL: userHome, distribution: distribution),
            userHomeURL: userHome,
            port: 23456,
            authToken: "private-beta-test-token",
            distribution: distribution
        )

        // Every provider the user ever saved a key for, as the app would remember it.
        var parent: [String: String] = [:]
        for (_, name) in PrismDistributionConfiguration.providerAPIKeyEnvironmentNamesByProviderID {
            parent[name] = "saved-provider-key-sentinel"
        }
        for (_, name) in PrismDistributionConfiguration.providerBaseURLEnvironmentNamesByProviderID {
            parent[name] = "https://saved-provider-endpoint.invalid/v1"
        }
        parent["PRISM_PRIVATE_BETA_ACTIVE_PROVIDER"] = "deepseek"
        parent["PRISM_MODEL_PROVIDER"] = "deepseek"

        let environment = configuration.environment(
            parentEnvironment: parent,
            privateBetaSelection: PrismPrivateBetaProviderSelection(
                providerID: "commandcode",
                apiKey: "synthetic-commandcode-runtime-sentinel",
                model: "fixture-commandcode-model"
            )
        )

        XCTAssertEqual(environment["COMMANDCODE_API_KEY"], "synthetic-commandcode-runtime-sentinel")
        XCTAssertEqual(environment["PRISM_PRIVATE_BETA_ACTIVE_PROVIDER"], "commandcode")
        XCTAssertEqual(environment["PRISM_MODEL_PROVIDER"], "commandcode")
        XCTAssertEqual(environment["PRISM_MODEL_NAME"], "fixture-commandcode-model")
        let injected = PrismDistributionConfiguration.providerCredentialEnvironmentNames
            .filter { !(environment[$0] ?? "").isEmpty }
        XCTAssertEqual(injected, ["COMMANDCODE_API_KEY"], "Only the selected provider may carry a credential or endpoint")
        XCTAssertNil(environment["AZURE_FOUNDRY_BASE_URL"])
        XCTAssertNil(environment["DEEPSEEK_API_KEY"])
        XCTAssertNil(environment["OPENROUTER_API_KEY"])
        XCTAssertNil(environment["AZURE_FOUNDRY_API_KEY"])
    }

    func testAnotherProviderSelectionLeavesNoCommandCodeCredential() {
        let userHome = URL(fileURLWithPath: "/Users/test", isDirectory: true)
        let distribution = PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: ["commandcode", "commandcode-anthropic", "deepseek", "azure-foundry"]
        )
        let layout = PrismBundledRuntimeLayout(
            resourcesURL: URL(fileURLWithPath: "/Applications/Prism Agent beta.app/Contents/Resources", isDirectory: true)
        )
        let configuration = PrismGatewayLaunchConfiguration(
            executableURL: layout.pythonExecutableURL,
            pythonImportURLs: layout.importPathURLs,
            runtimeHomeURL: PrismGatewayRuntime.appOwnedRuntimeHome(userHomeURL: userHome, distribution: distribution),
            userHomeURL: userHome,
            port: 23456,
            authToken: "private-beta-test-token",
            distribution: distribution
        )

        var parent: [String: String] = [:]
        for (_, name) in PrismDistributionConfiguration.providerAPIKeyEnvironmentNamesByProviderID {
            parent[name] = "saved-provider-key-sentinel"
        }
        for (_, name) in PrismDistributionConfiguration.providerBaseURLEnvironmentNamesByProviderID {
            parent[name] = "https://saved-provider-endpoint.invalid/v1"
        }

        let environment = configuration.environment(
            parentEnvironment: parent,
            privateBetaSelection: PrismPrivateBetaProviderSelection(
                providerID: "deepseek",
                apiKey: "synthetic-deepseek-runtime-sentinel",
                model: "fixture-deepseek-model"
            )
        )

        XCTAssertEqual(environment["DEEPSEEK_API_KEY"], "synthetic-deepseek-runtime-sentinel")
        XCTAssertNil(environment["COMMANDCODE_API_KEY"], "A saved CommandCode key must not travel with another provider")
        XCTAssertNil(environment["AZURE_FOUNDRY_BASE_URL"])
        let injected = PrismDistributionConfiguration.providerCredentialEnvironmentNames
            .filter { !(environment[$0] ?? "").isEmpty }
        XCTAssertEqual(injected, ["DEEPSEEK_API_KEY"])
    }

    func testFirstLaunchAndRestartBuildTheSameCoreEnvironment() {
        let userHome = URL(fileURLWithPath: "/Users/test", isDirectory: true)
        let distribution = PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: ["commandcode", "deepseek", "openrouter"]
        )
        let layout = PrismBundledRuntimeLayout(
            resourcesURL: URL(fileURLWithPath: "/Applications/Prism Agent beta.app/Contents/Resources", isDirectory: true)
        )
        let configuration = PrismGatewayLaunchConfiguration(
            executableURL: layout.pythonExecutableURL,
            pythonImportURLs: layout.importPathURLs,
            runtimeHomeURL: PrismGatewayRuntime.appOwnedRuntimeHome(userHomeURL: userHome, distribution: distribution),
            userHomeURL: userHome,
            port: 23456,
            authToken: "private-beta-test-token",
            distribution: distribution
        )
        let selection = PrismPrivateBetaProviderSelection(
            providerID: "commandcode",
            apiKey: "synthetic-commandcode-runtime-sentinel",
            model: "fixture-commandcode-model"
        )

        // First launch: a clean parent environment.
        let firstLaunch = configuration.environment(parentEnvironment: [:], privateBetaSelection: selection)
        // Restart after switching from DeepSeek: the parent still carries the previous
        // provider's variables, and both paths must land on the same result.
        let restart = configuration.environment(
            parentEnvironment: [
                "DEEPSEEK_API_KEY": "previous-provider-key-sentinel",
                "COMMANDCODE_API_KEY": "previous-commandcode-key-sentinel",
                "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "deepseek",
                "PRISM_MODEL_PROVIDER": "deepseek",
                "PRISM_MODEL_NAME": "previous-model"
            ],
            privateBetaSelection: selection
        )

        XCTAssertEqual(firstLaunch, restart)
        XCTAssertEqual(restart["COMMANDCODE_API_KEY"], "synthetic-commandcode-runtime-sentinel")
        XCTAssertNil(restart["DEEPSEEK_API_KEY"])
    }

    func testProviderCredentialCatalogCoversEveryProviderAndEndpoint() {
        let names = PrismDistributionConfiguration.providerCredentialEnvironmentNames
        XCTAssertEqual(names.count, 23)
        XCTAssertTrue(names.contains("COMMANDCODE_API_KEY"))
        XCTAssertTrue(names.contains("AZURE_FOUNDRY_BASE_URL"))
        XCTAssertTrue(names.contains("PRISM_PRIVATE_BETA_ALPHA_AI_API_KEY"))
        XCTAssertTrue(names.contains("COPILOT_GITHUB_TOKEN"))
        XCTAssertFalse(names.contains("PRISM_PRIVATE_BETA_ACTIVE_PROVIDER"))
    }

    func testPrivateBetaUnregisteredSelectionDoesNotInjectProviderRouteOrKey() throws {
        let userHome = URL(fileURLWithPath: "/Users/test", isDirectory: true)
        let distribution = PrismDistributionConfiguration(
            channel: "private-beta",
            enabledPrivateBetaProviderIDs: ["opencode-go"]
        )
        let runtimeHome = PrismGatewayRuntime.appOwnedRuntimeHome(
            userHomeURL: userHome,
            distribution: distribution
        )
        let layout = PrismBundledRuntimeLayout(
            resourcesURL: URL(fileURLWithPath: "/Applications/Prism Agent beta.app/Contents/Resources", isDirectory: true)
        )
        let configuration = PrismGatewayLaunchConfiguration(
            executableURL: layout.pythonExecutableURL,
            pythonImportURLs: layout.importPathURLs,
            runtimeHomeURL: runtimeHome,
            userHomeURL: userHome,
            port: 23456,
            authToken: "private-beta-test-token",
            distribution: distribution
        )

        let environment = configuration.environment(
            parentEnvironment: [
                "HOME": "/wrong/home",
                "PRISM_HOME": "/Users/test/.hermes/default",
                "HERMES_HOME": "/Users/test/.hermes/default",
                "PRISM_PRIVATE_BETA_BUILD": "0",
                "PRISM_PRIVATE_BETA_ACTIVE_PROVIDER": "alpha-ai",
                "PRISM_PRIVATE_BETA_ALPHA_AI_API_KEY": "inherited-alpha-test-sentinel",
                "UNLISTED_PROVIDER_API_KEY": "inherited-unlisted-test-sentinel",
                "OPENAI_API_KEY": "inherited-test-sentinel-not-a-credential",
                "OPENAI_BASE_URL": "https://unexpected.invalid/v1",
                "HERMES_OAUTH_FILE": "/untrusted/parent/auth.json"
            ],
            privateBetaSelection: PrismPrivateBetaProviderSelection(
                providerID: "unlisted-provider",
                apiKey: "synthetic-unlisted-alias-sentinel",
                model: "gpt-6-luna"
            )
        )

        XCTAssertEqual(configuration.arguments[1], "prism_cli.private_beta_boot")
        XCTAssertEqual(runtimeHome.path, "/Users/test/Library/Application Support/Prism Agent/Private Beta/Runtime")
        XCTAssertEqual(environment["HOME"], userHome.path)
        XCTAssertEqual(environment["PRISM_HOME"], runtimeHome.path)
        XCTAssertEqual(environment["HERMES_HOME"], runtimeHome.path)
        XCTAssertEqual(environment["PRISM_PRIVATE_BETA_BUILD"], "1")
        XCTAssertEqual(environment["PRISM_PRIVATE_BETA_ACTIVE_PROVIDER"], "")
        XCTAssertEqual(environment["PRISM_PRIVATE_BETA_ENABLED_PROVIDERS"], "opencode-go")
        XCTAssertNil(environment["PRISM_PRIVATE_BETA_CORE_PREVIEW"])
        XCTAssertEqual(environment["PRISM_PRIVATE_BETA_PROVIDER_CONFIG"], runtimeHome.appendingPathComponent("private-beta-providers.json").path)
        XCTAssertNil(environment["UNLISTED_PROVIDER_API_KEY"])
        XCTAssertNil(environment["OPENCODE_GO_API_KEY"])
        XCTAssertNil(environment["PRISM_PRIVATE_BETA_ALPHA_AI_API_KEY"])
        XCTAssertNil(environment["OPENAI_API_KEY"])
        XCTAssertNil(environment["OPENAI_BASE_URL"])
        XCTAssertNil(environment["HERMES_OAUTH_FILE"])
        XCTAssertNil(environment["PRISM_MODEL_PROVIDER"])
        XCTAssertNil(environment["PRISM_MODEL_NAME"])
    }
    #endif

    private struct CorePreviewPathFixture {
        let fixtureRoot: URL
        let checkoutRoot: URL
        let scratchURL: URL
        let outsideScratchURL: URL
        let resourcesURL: URL
    }

    private func makeCorePreviewPathFixture() throws -> CorePreviewPathFixture {
        let fileManager = FileManager.default
        let temporaryDirectoryPath = try XCTUnwrap(
            ProcessInfo.processInfo.environment["PRISM_TEST_TEMP_DIR"],
            "The path-isolation tests require a temporary directory inside checkout scratch"
        )
        let temporaryDirectory = URL(fileURLWithPath: temporaryDirectoryPath, isDirectory: true).standardizedFileURL
        guard temporaryDirectory.path.contains("/.prism-build-scratch/") else {
            throw XCTSkip("Synthetic path fixtures must remain inside checkout scratch")
        }

        let fixtureRoot = temporaryDirectory.appendingPathComponent("CorePreviewPath-\(UUID().uuidString)", isDirectory: true)
        let checkoutRoot = fixtureRoot.appendingPathComponent("synthetic-checkout", isDirectory: true)
        let scratchURL = checkoutRoot.appendingPathComponent(".prism-build-scratch", isDirectory: true)
        let outsideScratchURL = checkoutRoot.appendingPathComponent("outside-scratch", isDirectory: true)
        let resourcesURL = checkoutRoot
            .appendingPathComponent("apps", isDirectory: true)
            .appendingPathComponent("macos", isDirectory: true)
            .appendingPathComponent("build", isDirectory: true)
            .appendingPathComponent("Prism Synthetic.app", isDirectory: true)
            .appendingPathComponent("Contents", isDirectory: true)
            .appendingPathComponent("Resources", isDirectory: true)
        let markerURL = checkoutRoot
            .appendingPathComponent("hermes_cli", isDirectory: true)
            .appendingPathComponent("providers.py", isDirectory: false)
        try fileManager.createDirectory(at: scratchURL, withIntermediateDirectories: true)
        try fileManager.createDirectory(at: outsideScratchURL, withIntermediateDirectories: true)
        try fileManager.createDirectory(at: resourcesURL, withIntermediateDirectories: true)
        try fileManager.createDirectory(at: markerURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("synthetic source marker".utf8).write(to: markerURL)

        return CorePreviewPathFixture(
            fixtureRoot: fixtureRoot,
            checkoutRoot: checkoutRoot,
            scratchURL: scratchURL,
            outsideScratchURL: outsideScratchURL,
            resourcesURL: resourcesURL
        )
    }

    private struct RuntimeHomeFixture {
        let checkoutRoot: URL
        let appBundleURL: URL
        let resourcesURL: URL
    }

    private func makeRuntimeHomeFixture(hasSourceMarker: Bool) throws -> RuntimeHomeFixture {
        let fileManager = FileManager.default
        let temporaryDirectoryPath = try XCTUnwrap(
            ProcessInfo.processInfo.environment["PRISM_TEST_TEMP_DIR"],
            "Runtime-home fixtures require a temporary directory inside checkout scratch"
        )
        let fixtureTemporaryDirectory = URL(fileURLWithPath: temporaryDirectoryPath, isDirectory: true).standardizedFileURL
        guard fixtureTemporaryDirectory.path.contains("/.prism-build-scratch/") else {
            throw XCTSkip("Synthetic runtime fixtures must remain inside checkout scratch")
        }
        let checkoutRoot = fixtureTemporaryDirectory
            .appendingPathComponent("PrismRuntimeIsolation-\(UUID().uuidString)", isDirectory: true)
        let appBundleURL = checkoutRoot
            .appendingPathComponent("apps", isDirectory: true)
            .appendingPathComponent("macos", isDirectory: true)
            .appendingPathComponent("build", isDirectory: true)
            .appendingPathComponent("Prism Agent beta.app", isDirectory: true)
        let resourcesURL = appBundleURL
            .appendingPathComponent("Contents", isDirectory: true)
            .appendingPathComponent("Resources", isDirectory: true)
        let layout = PrismBundledRuntimeLayout(resourcesURL: resourcesURL)

        do {
            try fileManager.createDirectory(
                at: layout.pythonExecutableURL.deletingLastPathComponent(),
                withIntermediateDirectories: true
            )
            try fileManager.createDirectory(at: layout.sourceURL, withIntermediateDirectories: true)
            try fileManager.createDirectory(at: layout.sitePackagesURL, withIntermediateDirectories: true)
            try Data("synthetic-python-runtime".utf8).write(to: layout.pythonExecutableURL)
            try fileManager.setAttributes([.posixPermissions: 0o755], ofItemAtPath: layout.pythonExecutableURL.path)
            try Data("synthetic-config".utf8).write(to: layout.defaultConfigURL)

            if hasSourceMarker {
                let markerURL = checkoutRoot
                    .appendingPathComponent("hermes_cli", isDirectory: true)
                    .appendingPathComponent("providers.py", isDirectory: false)
                try fileManager.createDirectory(at: markerURL.deletingLastPathComponent(), withIntermediateDirectories: true)
                try Data("synthetic source marker".utf8).write(to: markerURL)
            }
        } catch {
            try? fileManager.removeItem(at: checkoutRoot)
            throw error
        }

        return RuntimeHomeFixture(
            checkoutRoot: checkoutRoot,
            appBundleURL: appBundleURL,
            resourcesURL: resourcesURL
        )
    }
}
