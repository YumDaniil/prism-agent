import Foundation

@MainActor
final class PrismTranscriptAttachmentStore {
    private struct Index: Codable {
        var sessions: [String: [String: [String]]] = [:]
    }

    private static let preferenceKey = "prism.transcriptAttachmentIndex.v1"
    private let preferences: UserDefaults

    init(preferences: UserDefaults) {
        self.preferences = preferences
    }

    func remember(_ messages: [PrismTranscriptMessage], storedSessionID: String) {
        guard let storedID = normalized(storedSessionID) else { return }
        var index = loadIndex()
        var changed = false

        for message in messages where message.role.lowercased() == "user" {
            guard let rowID = message.rowID else { continue }
            let names = PrismTranscriptAttachmentPresentation.displayNames(from: message.attachmentNames)
            guard !names.isEmpty else { continue }

            let rowKey = String(rowID)
            if index.sessions[storedID]?[rowKey] != names {
                index.sessions[storedID, default: [:]][rowKey] = names
                changed = true
            }
        }

        if changed {
            save(index)
        }
    }

    func restoring(_ messages: [PrismTranscriptMessage], storedSessionID: String) -> [PrismTranscriptMessage] {
        guard let storedID = normalized(storedSessionID),
              let savedNames = loadIndex().sessions[storedID] else {
            return messages
        }

        return messages.map { message in
            guard message.role.lowercased() == "user",
                  message.attachmentNames.isEmpty,
                  let rowID = message.rowID,
                  let names = savedNames[String(rowID)],
                  !names.isEmpty else {
                return message
            }
            return Self.copy(message, attachmentNames: names)
        }
    }

    func removeSession(storedSessionID: String) {
        guard let storedID = normalized(storedSessionID) else { return }
        var index = loadIndex()
        guard index.sessions.removeValue(forKey: storedID) != nil else { return }

        if index.sessions.isEmpty {
            preferences.removeObject(forKey: Self.preferenceKey)
        } else {
            save(index)
        }
    }

    private func loadIndex() -> Index {
        guard let data = preferences.data(forKey: Self.preferenceKey),
              let index = try? JSONDecoder().decode(Index.self, from: data) else {
            return Index()
        }
        return index
    }

    private func save(_ index: Index) {
        guard let data = try? JSONEncoder().encode(index) else { return }
        preferences.set(data, forKey: Self.preferenceKey)
    }

    private func normalized(_ storedSessionID: String) -> String? {
        let value = storedSessionID.trimmingCharacters(in: .whitespacesAndNewlines)
        return value.isEmpty ? nil : value
    }

    private static func copy(
        _ message: PrismTranscriptMessage,
        attachmentNames: [String]
    ) -> PrismTranscriptMessage {
        PrismTranscriptMessage(
            role: message.role,
            text: message.text,
            name: message.name,
            context: message.context,
            timestamp: message.timestamp,
            rowID: message.rowID,
            terminalCommand: message.terminalCommand,
            attachmentNames: attachmentNames,
            responseDurationSeconds: message.responseDurationSeconds,
            responseCompletedAt: message.responseCompletedAt,
            reasoning: message.reasoning,
            toolArguments: message.toolArguments,
            toolResult: message.toolResult,
            toolActivities: message.toolActivities
        )
    }
}
