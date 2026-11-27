import Foundation

/// Default model and reasoning level for chats created from now on.
///
/// The setting seeds a new chat only: an open or saved chat keeps the model and
/// level stored on that chat, so changing this value never rewrites history.
/// Both fields are optional; `nil` means "fall back to the per-mode default and
/// then to the last used model" for the model, and "use the generation settings"
/// for the reasoning level.
public struct PrismDefaultChatSettings: Codable, Equatable, Sendable {
    public static let preferenceKey = "prism.defaultChatSettings"

    public var modelSelection: PrismModelSelection?
    public var reasoningLevel: PrismReasoningLevel?

    public init(
        modelSelection: PrismModelSelection? = nil,
        reasoningLevel: PrismReasoningLevel? = nil
    ) {
        self.modelSelection = modelSelection
        self.reasoningLevel = reasoningLevel
    }

    public var isEmpty: Bool {
        modelSelection == nil && reasoningLevel == nil
    }

    /// Missing, malformed, or foreign data is treated as "not configured":
    /// the caller always receives a usable value instead of an error.
    public static func load(
        from defaults: UserDefaults,
        key: String = PrismDefaultChatSettings.preferenceKey
    ) -> PrismDefaultChatSettings {
        guard let data = defaults.data(forKey: key),
              let decoded = try? JSONDecoder().decode(PrismDefaultChatSettings.self, from: data) else {
            return PrismDefaultChatSettings()
        }
        return decoded
    }

    /// An empty setting removes the preference so a later build does not read a
    /// stale value that the user has already cleared.
    public func save(
        to defaults: UserDefaults,
        key: String = PrismDefaultChatSettings.preferenceKey
    ) {
        guard !isEmpty, let data = try? JSONEncoder().encode(self) else {
            defaults.removeObject(forKey: key)
            return
        }
        defaults.set(data, forKey: key)
    }
}
