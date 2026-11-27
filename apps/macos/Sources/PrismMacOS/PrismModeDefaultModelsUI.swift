import Foundation

/// Flat, picker-ready list of "provider · model" choices for the per-mode
/// default model control.
///
/// The catalog can be empty (no provider configured yet), and a previously
/// saved default can point at a model the user removed since. Both cases are
/// reported here instead of being silently dropped by the picker.
struct PrismModeDefaultModelOptions: Equatable {
    struct Option: Equatable, Identifiable {
        let providerID: String
        let providerName: String
        let modelID: String

        var id: String { "\(providerID)/\(modelID)" }
        var title: String { modelID }
        var subtitle: String { providerName }
    }

    let options: [Option]
    let emptyMessage: String?

    init(providers: [PrismModelProvider], language: AppLanguage) {
        var built: [Option] = []
        for provider in providers {
            for modelID in provider.models {
                built.append(Option(providerID: provider.id, providerName: provider.name, modelID: modelID))
            }
        }
        options = built
        emptyMessage = built.isEmpty
            ? language.localized(
                russian: "Список моделей не загружен. Обновите его в разделе «Модели».",
                english: "The model list is not loaded. Refresh it in the Models section."
            )
            : nil
    }

    var isEmpty: Bool { options.isEmpty }

    func title(for selection: PrismModelSelection) -> String {
        "\(selection.modelID) · \(selection.providerName)"
    }

    func contains(_ selection: PrismModelSelection) -> Bool {
        options.contains { $0.providerID == selection.providerID && $0.modelID == selection.modelID }
    }

    /// Menu label: the stored default, or an explicit "not set" title.
    func label(for selection: PrismModelSelection?, language: AppLanguage) -> String {
        guard let selection else {
            return language.localized(russian: "Не задана", english: "Not set")
        }
        let title = title(for: selection)
        guard !contains(selection) else { return title }
        return title + " · " + language.localized(russian: "нет в списке", english: "not in list")
    }

    /// A saved default that the current catalog no longer offers would never be
    /// used for a new chat, so the row warns about it instead of pretending.
    func isStale(_ selection: PrismModelSelection?) -> Bool {
        guard let selection, !options.isEmpty else { return false }
        return !contains(selection)
    }
}

/// Description shown under the per-mode default picker.
enum PrismModeDefaultModelHint {
    static func text(
        mode: CoreModeID,
        selection: PrismModelSelection?,
        hasCatalog: Bool,
        language: AppLanguage
    ) -> String {
        guard hasCatalog else {
            return language.localized(
                russian: "Сначала загрузите список моделей.",
                english: "Load the model list first."
            )
        }
        guard let selection else {
            return language.localized(
                russian: "Новые чаты «\(mode.title)» используют модель из предыдущего выбора.",
                english: "New \(mode.title) chats use the model from the previous choice."
            )
        }
        return language.localized(
            russian: "Новые чаты «\(mode.title)» начнутся с \(selection.providerName) · \(selection.modelID).",
            english: "New \(mode.title) chats start with \(selection.providerName) · \(selection.modelID)."
        )
    }
}
