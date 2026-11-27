import Foundation

/// Default model per working mode.
///
/// The mode owns the default, not the last chat: a Research chat should open
/// with the Research model even if the user last picked a Coder model. Keys are
/// raw mode ids so an unknown mode saved by a future build is ignored instead of
/// breaking the whole dictionary.
public struct PrismModeDefaultModels: Equatable, Sendable, Codable {
    public static let preferenceKey = "prism.defaultModelByMode"

    private var selections: [String: PrismModelSelection]

    public init(selections: [CoreModeID: PrismModelSelection] = [:]) {
        var raw: [String: PrismModelSelection] = [:]
        for (mode, selection) in selections {
            raw[mode.rawValue] = selection
        }
        self.selections = raw
    }

    public var isEmpty: Bool { selections.isEmpty }

    public func selection(for mode: CoreModeID) -> PrismModelSelection? {
        selections[mode.rawValue]
    }

    public mutating func set(_ selection: PrismModelSelection?, for mode: CoreModeID) {
        if let selection {
            selections[mode.rawValue] = selection
        } else {
            selections.removeValue(forKey: mode.rawValue)
        }
    }

    public var allSelections: [CoreModeID: PrismModelSelection] {
        var result: [CoreModeID: PrismModelSelection] = [:]
        for (raw, selection) in selections {
            if let mode = CoreModeID(rawValue: raw) {
                result[mode] = selection
            }
        }
        return result
    }

    public static func load(
        from defaults: UserDefaults,
        key: String = PrismModeDefaultModels.preferenceKey
    ) -> PrismModeDefaultModels {
        guard let data = defaults.data(forKey: key),
              let decoded = try? JSONDecoder().decode(PrismModeDefaultModels.self, from: data) else {
            return PrismModeDefaultModels()
        }
        return decoded
    }

    public func save(
        to defaults: UserDefaults,
        key: String = PrismModeDefaultModels.preferenceKey
    ) {
        guard !selections.isEmpty, let data = try? JSONEncoder().encode(self) else {
            defaults.removeObject(forKey: key)
            return
        }
        defaults.set(data, forKey: key)
    }

    private enum CodingKeys: String, CodingKey {
        case selections
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let raw = try container.decodeIfPresent([String: PrismModelSelection].self, forKey: .selections) ?? [:]
        self.selections = raw.filter { CoreModeID(rawValue: $0.key) != nil }
    }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(selections, forKey: .selections)
    }
}
