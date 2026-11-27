import XCTest
@testable import PrismMacOS

/// Delegation boundary: which modes may spawn subagents, and the hard limits the
/// app hands to Core.
@MainActor
final class DelegationPolicyTests: XCTestCase {
    func testUniversalAndCoderOfferTheDelegateCapability() {
        for mode in [CoreModeID.universal, .coderMini] {
            let ids = PrismToolCapabilityOption.options(for: mode).map(\.id)
            XCTAssertTrue(ids.contains("delegate"), "\(mode) must offer subagents")
            XCTAssertEqual(PrismDelegationPolicy.capabilityID(for: mode), "delegate")
            XCTAssertTrue(PrismDelegationPolicy.allowsDelegation(mode: mode))
        }
    }

    func testOtherModesStayWithoutSubagents() {
        for mode in [CoreModeID.research, .automation, .documents] {
            let ids = PrismToolCapabilityOption.options(for: mode).map(\.id)
            XCTAssertFalse(ids.contains("delegate"), "\(mode) must not offer subagents")
            XCTAssertNil(PrismDelegationPolicy.capabilityID(for: mode))
            XCTAssertFalse(PrismDelegationPolicy.allowsDelegation(mode: mode))
        }
    }

    func testDelegateCapabilityHasATitle() {
        let option = PrismToolCapabilityOption.options(for: .universal).first { $0.id == "delegate" }
        XCTAssertEqual(option?.title(in: .russian), "Субагенты")
        XCTAssertEqual(option?.title(in: .english), "Subagents")
    }

    func testLimitsAreTwoChildrenAndOneLevel() {
        XCTAssertEqual(PrismDelegationPolicy.maxConcurrentChildren, 2)
        XCTAssertEqual(PrismDelegationPolicy.maxSpawnDepth, 1)
        XCTAssertEqual(PrismDelegationPolicy.environment[PrismDelegationPolicy.concurrentEnvironmentKey], "2")
        XCTAssertEqual(PrismDelegationPolicy.environment[PrismDelegationPolicy.depthEnvironmentKey], "1")
    }

    func testCoreLaunchEnvironmentCarriesTheDelegationCeilings() {
        let configuration = PrismGatewayLaunchConfiguration(
            executableURL: URL(fileURLWithPath: "/usr/bin/python3"),
            pythonImportURLs: [URL(fileURLWithPath: "/tmp/runtime")],
            runtimeHomeURL: URL(fileURLWithPath: "/tmp/runtime-home"),
            userHomeURL: URL(fileURLWithPath: "/tmp/user-home"),
            port: 24001,
            authToken: "test-token"
        )

        let environment = configuration.environment(parentEnvironment: ["PATH": "/usr/bin"])

        XCTAssertEqual(environment["PRISM_DELEGATION_MAX_CONCURRENT"], "2")
        XCTAssertEqual(environment["PRISM_DELEGATION_MAX_DEPTH"], "1")
    }

#if PRISM_PRIVATE_BETA
    func testPrivateBetaEnvironmentKeepsTheCeilings() {
        let configuration = PrismGatewayLaunchConfiguration(
            executableURL: URL(fileURLWithPath: "/usr/bin/python3"),
            pythonImportURLs: [URL(fileURLWithPath: "/tmp/runtime")],
            runtimeHomeURL: URL(fileURLWithPath: "/tmp/runtime-home"),
            userHomeURL: URL(fileURLWithPath: "/tmp/user-home"),
            port: 24002,
            authToken: "test-token"
        )

        let environment = configuration.environment(
            parentEnvironment: ["PATH": "/usr/bin"],
            privateBetaSelection: nil
        )

        XCTAssertEqual(environment["PRISM_DELEGATION_MAX_CONCURRENT"], "2")
        XCTAssertEqual(environment["PRISM_DELEGATION_MAX_DEPTH"], "1")
    }
#endif

    func testSummaryDescribesTheLimit() {
        let summary = PrismDelegationPolicy.summary(in: .russian)
        XCTAssertTrue(summary.contains("2"))
        XCTAssertTrue(summary.contains("глубина 1"))
    }
}
