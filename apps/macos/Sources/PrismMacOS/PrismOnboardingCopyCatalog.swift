import Foundation

/// Language captions for the language step.
///
/// The names stay in their own script; the caption under each name is written in
/// the interface language that is currently selected.
public struct PrismOnboardingLanguageOption: Identifiable, Equatable, Sendable {
    public let language: AppLanguage

    public init(language: AppLanguage) {
        self.language = language
    }

    public var id: String { language.rawValue }

    public var nativeName: String { language.rawValue }

    public static var all: [PrismOnboardingLanguageOption] {
        AppLanguage.allCases.map(PrismOnboardingLanguageOption.init(language:))
    }

    public func caption(in interfaceLanguage: AppLanguage) -> String {
        switch language {
        case .russian:
            return interfaceLanguage.localized(russian: "Русский язык", english: "Russian")
        case .english:
            return interfaceLanguage.localized(russian: "Английский язык", english: "English")
        case .chinese:
            return interfaceLanguage.localized(russian: "Китайский (упрощённый)", english: "Simplified Chinese")
        }
    }
}

/// Folder-access step copy.
///
/// macOS asks for permission the first time a folder is picked, so the step
/// explains the system prompt, what Prism may touch, and how to revoke access.
public struct PrismOnboardingFolderAccessCopy: Equatable, Sendable {
    public let title: String
    public let message: String
    public let systemPromptNote: String
    public let footnote: String
    public let facts: [String]

    public init(language: AppLanguage) {
        self.title = language.localized(russian: "Доступ к папкам", english: "Folder access")
        self.message = language.localized(
            russian: "Prism работает с файлами только в той папке, которую вы выберете. macOS покажет системный запрос — разрешите доступ, иначе чтение и запись файлов не начнутся. Другие папки приложение не читает.",
            english: "Prism works with files only inside the folder you choose. macOS shows a system prompt: allow access, or reading and writing files cannot start. Prism does not read other folders."
        )
        self.systemPromptNote = language.localized(
            russian: "Системный запрос появится при первом выборе папки. Без разрешения Prism не сможет открыть файлы.",
            english: "The system prompt appears the first time you choose a folder. Without permission Prism cannot open files."
        )
        self.footnote = language.localized(
            russian: "Доступ можно отозвать в «Системных настройках» → «Конфиденциальность и безопасность» → «Доступ к файлам и папкам».",
            english: "You can revoke access in System Settings → Privacy & Security → Files and Folders."
        )
        self.facts = [
            language.localized(
                russian: "Чтение и запись — только в выбранной папке.",
                english: "Read and write only inside the chosen folder."
            ),
            language.localized(
                russian: "Путь к папке виден в настройках.",
                english: "The folder path is visible in Settings."
            ),
            language.localized(
                russian: "Файлы остаются на этом Mac.",
                english: "Your files stay on this Mac."
            )
        ]
    }
}

/// Button labels and the progress line shared by every onboarding step.
public struct PrismOnboardingNavigationCopy: Equatable, Sendable {
    public let language: AppLanguage
    public let back: String
    public let next: String
    public let skip: String
    public let done: String

    public init(language: AppLanguage) {
        self.language = language
        self.back = language.localized(russian: "Назад", english: "Back")
        self.next = language.localized(russian: "Далее", english: "Next")
        self.skip = language.localized(russian: "Пропустить", english: "Skip")
        self.done = language.localized(russian: "Готово", english: "Done")
    }

    /// "Шаг 3 из 6" / "Step 3 of 6". The translated format keeps the numbers in place.
    public func progressLabel(step: Int, total: Int) -> String {
        let format = language.localized(russian: "Шаг %d из %d", english: "Step %d of %d")
        return String(format: format, step, total)
    }
}
