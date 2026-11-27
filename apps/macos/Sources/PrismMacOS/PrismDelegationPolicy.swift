import Foundation

/// Delegation boundary for the Prism app.
///
/// Subagents run inside Core through Hermes' `delegate_task` tool. The app does
/// not reimplement the spawner; it only decides *who may delegate* and *how much*
/// the deployment allows. The numbers are passed to Core as a hard ceiling
/// (`PRISM_DELEGATION_MAX_CONCURRENT` / `PRISM_DELEGATION_MAX_DEPTH`), which Core
/// applies after any user config, so a config file can only make delegation
/// smaller than this.
public enum PrismDelegationPolicy {
    /// Two children run side by side; a third request waits for a free slot (the
    /// tool rejects it with a clear message rather than queueing silently).
    public static let maxConcurrentChildren = 2

    /// Parent → child only. A child never receives the delegation toolset, so it
    /// cannot spawn grandchildren even if the config asks for it.
    public static let maxSpawnDepth = 1

    public static let concurrentEnvironmentKey = "PRISM_DELEGATION_MAX_CONCURRENT"
    public static let depthEnvironmentKey = "PRISM_DELEGATION_MAX_DEPTH"

    /// Environment handed to the Core child process.
    public static var environment: [String: String] {
        [
            concurrentEnvironmentKey: String(maxConcurrentChildren),
            depthEnvironmentKey: String(maxSpawnDepth)
        ]
    }

    /// Modes whose capability list grants `delegate`. Research, Automation and
    /// Documents stay without it: their boundaries are about evidence, approvals
    /// and files, and a fan-out would hide the source of a result.
    public static let modesAllowingDelegation: Set<CoreModeID> = [.universal, .coderMini]

    public static func allowsDelegation(mode: CoreModeID) -> Bool {
        modesAllowingDelegation.contains(mode)
    }

    public static func capabilityID(for mode: CoreModeID) -> String? {
        allowsDelegation(mode: mode) ? "delegate" : nil
    }

    public static func summary(in language: AppLanguage) -> String {
        language.localized(
            russian: "До \(maxConcurrentChildren) субагентов одновременно, глубина \(maxSpawnDepth). Результаты возвращаются в основной ход.",
            english: "Up to \(maxConcurrentChildren) subagents at once, depth \(maxSpawnDepth). Results return to the main turn."
        )
    }

    public static var summaryText: String { summary(in: .russian) }
}
