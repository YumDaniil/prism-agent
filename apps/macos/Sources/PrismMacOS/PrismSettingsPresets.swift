import Foundation

/// A named snapshot of the settings a new chat starts with.
///
/// Presets only seed `PrismDefaultChatSettings` and `PrismGenerationSettings`;
/// applying one never touches chats that are already open or saved.
public struct PrismSettingsPreset: Codable, Identifiable, Equatable, Sendable {
    public let id: UUID
    public var name: String
    public var modelSelection: PrismModelSelection?
    public var reasoningLevel: PrismReasoningLevel?
    public var maxToolSteps: Int?
    public var maxResponseTokens: Int?
    public var createdAt: Date

    public init(
        id: UUID = UUID(),
        name: String,
        modelSelection: PrismModelSelection? = nil,
        reasoningLevel: PrismReasoningLevel? = nil,
        maxToolSteps: Int? = nil,
        maxResponseTokens: Int? = nil,
        createdAt: Date = Date()
    ) {
        self.id = id
        self.name = name
        self.modelSelection = modelSelection
        self.reasoningLevel = reasoningLevel
        self.maxToolSteps = maxToolSteps
        self.maxResponseTokens = maxResponseTokens
        self.createdAt = createdAt
    }
}

/// Reads and writes the preset list in `UserDefaults`.
///
/// The store is deliberately forgiving: missing, foreign, or malformed data
/// loads as an empty list, and names are always trimmed. A preset without a
/// usable name is dropped on save instead of creating an unnamed row.
public struct PrismSettingsPresetsStore {
    public static let preferenceKey = "prism.settingsPresets"

    public init() {}

    public static func load(
        from defaults: UserDefaults,
        key: String = PrismSettingsPresetsStore.preferenceKey
    ) -> [PrismSettingsPreset] {
        guard let data = defaults.data(forKey: key),
              let decoded = try? JSONDecoder().decode([PrismSettingsPreset].self, from: data) else {
            return []
        }
        return sanitized(decoded)
    }

    public static func save(
        _ presets: [PrismSettingsPreset],
        to defaults: UserDefaults,
        key: String = PrismSettingsPresetsStore.preferenceKey
    ) {
        let cleaned = sanitized(presets)
        guard !cleaned.isEmpty,
              let data = try? JSONEncoder().encode(cleaned) else {
            defaults.removeObject(forKey: key)
            return
        }
        defaults.set(data, forKey: key)
    }

    /// Trims every name, drops nameless entries, and keeps the caller's order.
    static func sanitized(_ presets: [PrismSettingsPreset]) -> [PrismSettingsPreset] {
        presets.compactMap { preset in
            let trimmed = preset.name.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty else { return nil }
            var copy = preset
            copy.name = trimmed
            return copy
        }
    }
}
