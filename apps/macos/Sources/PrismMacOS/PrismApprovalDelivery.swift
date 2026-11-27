import AppKit
import Foundation

/// How long an approval request waits for the user before it is denied.
enum PrismApprovalPolicy {
    /// Three minutes, as promised by the confirmation card.
    static let timeoutSeconds: TimeInterval = 180
}

/// A confirmation request that stopped waiting, or could not be shown.
///
/// Kept next to the chat transcript so the user still sees what asked for
/// permission and can reopen the card with «Показать снова».
struct PrismApprovalNotice: Identifiable, Equatable {
    enum Kind: Equatable {
        case timedOut
        case deliveryFailed(String)

        var isDeliveryFailure: Bool {
            if case .deliveryFailed = self { return true }
            return false
        }
    }

    let id: String
    let serverRequestID: String
    let localSessionID: UUID
    let request: PrismApprovalRequest
    let kind: Kind
    let message: String
}

/// Three-language copy for the approval card states.
struct PrismApprovalCopy {
    let language: AppLanguage

    private func pick(_ russian: String, _ english: String, _ chinese: String) -> String {
        switch language {
        case .russian: return russian
        case .english: return english
        case .chinese: return chinese
        }
    }

    var timedOut: String {
        pick("Время подтверждения истекло", "The approval time has expired", "确认时间已过期")
    }

    func deliveryFailure(reason: String) -> String {
        pick(
            "Не удалось показать запрос на подтверждение: \(reason)",
            "Could not show the approval request: \(reason)",
            "无法显示确认请求：\(reason)"
        )
    }

    var showAgain: String { pick("Показать снова", "Show again", "再次显示") }
    var hide: String { pick("Скрыть", "Hide", "隐藏") }

    var expiredNote: String {
        pick(
            "Время подтверждения истекло. Решение по этому запросу больше не отправляется.",
            "The approval time has expired. A decision for this request is no longer sent.",
            "确认时间已过期，此请求的决定不再发送。"
        )
    }
}

/// Brings the Prism window to the front when an approval card appears.
protocol PrismAppWindowActivating {
    func bringPrismWindowForward() throws
}

enum PrismWindowActivationError: Error, Equatable {
    case noWindow

    func reason(in language: AppLanguage) -> String {
        switch language {
        case .russian: return "окно приложения не найдено"
        case .english: return "the app window was not found"
        case .chinese: return "未找到应用窗口"
        }
    }
}

struct PrismAppKitWindowActivator: PrismAppWindowActivating {
    func bringPrismWindowForward() throws {
        let application = NSApplication.shared
        let candidates = application.windows.filter { $0.canBecomeMain && !($0 is NSPanel) }
        guard let window = application.keyWindow
            ?? application.mainWindow
            ?? candidates.first(where: { $0.isVisible })
            ?? candidates.first
            ?? application.windows.first else {
            throw PrismWindowActivationError.noWindow
        }
        if window.isMiniaturized {
            window.deminiaturize(nil)
        }
        if !window.isVisible {
            window.makeKeyAndOrderFront(nil)
        }
        window.orderFrontRegardless()
        window.makeKey()
        application.activate(ignoringOtherApps: true)
    }
}
