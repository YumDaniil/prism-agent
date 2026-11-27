enum GenerationCancellationOutcome: Equatable {
    case userCancelled
    case providerError(String)

    var message: String {
        switch self {
        case .userCancelled:
            return "Пользователя остановил генерацию ответа"
        case .providerError(let message):
            return message
        }
    }

    var isError: Bool {
        if case .providerError = self { return true }
        return false
    }

    var errorMessage: String? {
        guard case .providerError(let message) = self else { return nil }
        return message
    }
}

struct GenerationCancellationState: Equatable {
    enum Phase: Equatable {
        case ready
        case running
        case cancelled
        case failed
    }

    private(set) var phase: Phase = .ready
    private(set) var outcome: GenerationCancellationOutcome?

    var acceptsNextRequest: Bool { phase == .ready }
    var resultMessage: String? { outcome?.message }
    var errorMessage: String? { outcome?.errorMessage }

    mutating func beginGeneration() {
        guard acceptsNextRequest else { return }
        phase = .running
        outcome = nil
    }

    mutating func cancelByUser() {
        guard phase == .running else { return }
        phase = .cancelled
        outcome = .userCancelled
    }

    mutating func finishWithProviderError(_ message: String) {
        guard phase == .running else { return }
        phase = .failed
        outcome = .providerError(message)
    }

    mutating func returnToReady() {
        guard phase == .cancelled || phase == .failed else { return }
        phase = .ready
    }
}
