// PrismTranslate — a tiny CLI over Apple's Translation framework.
//
// It is built by apps/macos/build_bundle.py with swiftc and copied to
// Contents/Resources/PrismTranslate; tools/prism_translate_tool.py executes it
// with an argv list (never a shell) and parses the single JSON object it prints.
//
// Commands:
//   PrismTranslate status --source ru --target en
//   PrismTranslate translate --source ru --target en (--text TEXT | --stdin)
//
// On-device only: no network client is linked.  The public macOS 26
// `TranslationSession(installedSource:target:)` initializer is the only way to
// create a session outside SwiftUI.  A CLI session cannot request language
// downloads (`canRequestDownloads == false`); when a pack is absent the helper
// reports `language_pack_missing` instead of pretending to translate.
//
// Exit codes: 0 ok, 2 usage, 3 unsupported language, 4 language pack missing,
//             5 translation failed, 6 input, 7 internal error.

import Foundation
import Translation

enum ExitStatus: Int32 {
    case ok = 0
    case usage = 2
    case unsupportedLanguage = 3
    case languagePackMissing = 4
    case translationFailed = 5
    case input = 6
    case internalError = 7
}

struct TranslateCLIError: Error {
    let code: String
    let message: String
    let status: ExitStatus
}

func usageError(_ message: String) -> TranslateCLIError {
    TranslateCLIError(code: "usage", message: message, status: .usage)
}

// MARK: - Output

func emit(_ payload: [String: Any]) {
    var object = payload
    if object["ok"] == nil { object["ok"] = true }
    let data: Data
    do {
        data = try JSONSerialization.data(
            withJSONObject: object,
            options: [.sortedKeys, .withoutEscapingSlashes]
        )
    } catch {
        let fallback = "{\"ok\":false,\"code\":\"internal_error\",\"error\":\"JSON encoding failed\"}"
        FileHandle.standardOutput.write(Data(fallback.utf8))
        FileHandle.standardOutput.write(Data("\n".utf8))
        return
    }
    FileHandle.standardOutput.write(data)
    FileHandle.standardOutput.write(Data("\n".utf8))
}

func emitFailure(_ error: TranslateCLIError, command: String?) {
    var payload: [String: Any] = [
        "ok": false,
        "code": error.code,
        "error": error.message,
        "exit_code": Int(error.status.rawValue),
    ]
    if let command { payload["command"] = command }
    emit(payload)
}

// MARK: - Argument parsing

struct ParsedArguments {
    var command: String = ""
    var values: [String: String] = [:]
    var flags: Set<String> = []

    func value(_ name: String) -> String? { values[name] }
    func flag(_ name: String) -> Bool { flags.contains(name) }
}

let valueOptions: Set<String> = ["source", "target", "text", "max-chars"]
let flagOptions: Set<String> = ["stdin", "help", "version"]

func parseArguments(_ raw: [String]) throws -> ParsedArguments {
    var parsed = ParsedArguments()
    var index = 0
    if let first = raw.first, !first.hasPrefix("-") {
        parsed.command = first
        index = 1
    }
    while index < raw.count {
        let token = raw[index]
        guard token.hasPrefix("--") else {
            throw usageError("Unexpected argument: \(token)")
        }
        var name = String(token.dropFirst(2))
        var inlineValue: String?
        if let equals = name.firstIndex(of: "=") {
            inlineValue = String(name[name.index(after: equals)...])
            name = String(name[..<equals])
        }
        if name == "help" || name == "version" || name == "stdin" {
            if inlineValue != nil { throw usageError("Option --\(name) does not take a value") }
            parsed.flags.insert(name)
            index += 1
            continue
        }
        guard valueOptions.contains(name) else {
            throw usageError("Unknown option: --\(name)")
        }
        let value: String
        if let inlineValue {
            value = inlineValue
        } else {
            guard index + 1 < raw.count else {
                throw usageError("Option --\(name) requires a value")
            }
            value = raw[index + 1]
            index += 1
        }
        parsed.values[name] = value
        index += 1
    }
    return parsed
}

// MARK: - Languages and text

let languagePattern = "^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$"

func parseLanguage(_ raw: String, field: String) throws -> Locale.Language {
    let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        .replacingOccurrences(of: "_", with: "-")
    guard !trimmed.isEmpty else {
        throw usageError("--\(field) is required")
    }
    guard trimmed.range(of: languagePattern, options: .regularExpression) != nil else {
        throw TranslateCLIError(
            code: "unsupported_language",
            message: "Invalid language identifier for --\(field): \(trimmed)",
            status: .unsupportedLanguage
        )
    }
    return Locale.Language(identifier: trimmed)
}

func sameLanguage(_ lhs: Locale.Language, _ rhs: Locale.Language) -> Bool {
    lhs.minimalIdentifier.lowercased() == rhs.minimalIdentifier.lowercased()
}

func readText(_ arguments: ParsedArguments) throws -> String {
    if arguments.flag("stdin") && arguments.value("text") != nil {
        throw usageError("Use either --text or --stdin, not both")
    }
    let text: String
    if arguments.flag("stdin") {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        guard let decoded = String(data: data, encoding: .utf8) else {
            throw TranslateCLIError(
                code: "input_error",
                message: "stdin is not valid UTF-8",
                status: .input
            )
        }
        text = decoded
    } else if let value = arguments.value("text") {
        text = value
    } else {
        throw usageError("Provide --text TEXT or --stdin")
    }
    let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !trimmed.isEmpty else {
        throw TranslateCLIError(
            code: "input_error",
            message: "Nothing to translate: the text is empty",
            status: .input
        )
    }
    let limit = Int(arguments.value("max-chars") ?? "") ?? 100_000
    guard limit > 0, text.count <= limit else {
        throw TranslateCLIError(
            code: "input_error",
            message: "Text exceeds the \(limit)-character limit",
            status: .input
        )
    }
    return text
}

// MARK: - Apple Translation

func pairStatus(source: Locale.Language, target: Locale.Language) async -> String {
    guard #available(macOS 15.0, *) else { return "unavailable" }
    let availability = LanguageAvailability()
    let status = await availability.status(from: source, to: target)
    switch status {
    case .installed: return "installed"
    case .supported: return "supported"
    case .unsupported: return "unsupported"
    default: return "unknown"
    }
}

@available(macOS 15.0, *)
func translateFailure(_ error: Error) -> TranslateCLIError {
    if let translationError = error as? TranslationError {
        if #available(macOS 26.0, *), TranslationError.notInstalled ~= translationError {
            return TranslateCLIError(
                code: "language_pack_missing",
                message: "The Apple translation language pack is not installed for this pair",
                status: .languagePackMissing
            )
        }
        if TranslationError.unsupportedSourceLanguage ~= translationError
            || TranslationError.unsupportedTargetLanguage ~= translationError
            || TranslationError.unsupportedLanguagePairing ~= translationError
            || TranslationError.unableToIdentifyLanguage ~= translationError {
            return TranslateCLIError(
                code: "unsupported_language",
                message: translationError.errorDescription ?? "Unsupported language",
                status: .unsupportedLanguage
            )
        }
        if TranslationError.nothingToTranslate ~= translationError {
            return TranslateCLIError(
                code: "input_error",
                message: "Nothing to translate",
                status: .input
            )
        }
        let detail = translationError.errorDescription
            ?? String(describing: translationError)
        return TranslateCLIError(
            code: "translation_failed",
            message: detail,
            status: .translationFailed
        )
    }
    return TranslateCLIError(
        code: "translation_failed",
        message: String(describing: error),
        status: .translationFailed
    )
}

func runStatus(_ arguments: ParsedArguments) async throws -> [String: Any] {
    guard #available(macOS 15.0, *) else {
        throw TranslateCLIError(
            code: "unsupported_os",
            message: "Apple Translation needs macOS 15 or newer",
            status: .unsupportedLanguage
        )
    }
    let source = try parseLanguage(arguments.value("source") ?? "ru", field: "source")
    let target = try parseLanguage(arguments.value("target") ?? "en", field: "target")
    if sameLanguage(source, target) {
        throw usageError("--source and --target must differ")
    }
    let status = await pairStatus(source: source, target: target)
    return [
        "command": "status",
        "source_language": source.minimalIdentifier,
        "target_language": target.minimalIdentifier,
        "pair_status": status,
        "ready": status == "installed",
        "can_request_downloads": false,
        "engine": "Apple Translation (on-device)",
    ]
}

func runTranslate(_ arguments: ParsedArguments) async throws -> [String: Any] {
    guard #available(macOS 26.0, *) else {
        throw TranslateCLIError(
            code: "unsupported_os",
            message: "Headless Apple Translation needs macOS 26 or newer; "
                + "macOS 15–25 only exposes TranslationSession inside SwiftUI",
            status: .unsupportedLanguage
        )
    }
    let source = try parseLanguage(arguments.value("source") ?? "ru", field: "source")
    let target = try parseLanguage(arguments.value("target") ?? "en", field: "target")
    if sameLanguage(source, target) {
        throw usageError("--source and --target must differ")
    }
    let text = try readText(arguments)
    let status = await pairStatus(source: source, target: target)
    switch status {
    case "installed":
        break
    case "unsupported":
        throw TranslateCLIError(
            code: "unsupported_language",
            message: "Apple Translation does not support \(source.minimalIdentifier) → \(target.minimalIdentifier)",
            status: .unsupportedLanguage
        )
    default:
        throw TranslateCLIError(
            code: "language_pack_missing",
            message: "The Apple translation language pack is not installed for "
                + "\(source.minimalIdentifier) → \(target.minimalIdentifier). "
                + "A command-line session cannot request downloads; install it in "
                + "System Settings → General → Language & Region → Translation Languages.",
            status: .languagePackMissing
        )
    }

    let session = TranslationSession(installedSource: source, target: target)
    let started = Date()
    do {
        let response = try await session.translate(text)
        let elapsed = Int((Date().timeIntervalSince(started) * 1000).rounded())
        return [
            "command": "translate",
            "source_language": source.minimalIdentifier,
            "target_language": target.minimalIdentifier,
            "detected_source_language": response.sourceLanguage.maximalIdentifier,
            "target_text": response.targetText,
            "source_characters": text.count,
            "target_characters": response.targetText.count,
            "elapsed_ms": elapsed,
            "engine": "Apple Translation (on-device)",
        ]
    } catch {
        throw translateFailure(error)
    }
}

// MARK: - Entry point

let rawArguments = Array(CommandLine.arguments.dropFirst())
var commandForError: String?

func printHelp() {
    let help = """
    PrismTranslate — Apple Translation helper for Prism Agent

    USAGE
      PrismTranslate status --source ru --target en
      PrismTranslate translate --source ru --target en (--text TEXT | --stdin)

    OPTIONS
      --source LANG   Source language identifier (default: ru)
      --target LANG   Target language identifier (default: en)
      --text TEXT     Text to translate
      --stdin         Read text from standard input as UTF-8
      --max-chars N   Reject input above N characters (default: 100000)
    """
    print(help)
}

@main
struct PrismTranslate {
    static func main() async {
        do {
            let arguments = try parseArguments(rawArguments)
            commandForError = arguments.command.isEmpty ? nil : arguments.command

            if arguments.flag("version") {
                print("PrismTranslate 1.0")
                exit(ExitStatus.ok.rawValue)
            }
            if arguments.flag("help") || arguments.command.isEmpty || arguments.command == "help" {
                printHelp()
                exit(arguments.command.isEmpty && !arguments.flag("help")
                     ? ExitStatus.usage.rawValue : ExitStatus.ok.rawValue)
            }

            switch arguments.command {
            case "status":
                emit(try await runStatus(arguments))
                exit(ExitStatus.ok.rawValue)
            case "translate":
                emit(try await runTranslate(arguments))
                exit(ExitStatus.ok.rawValue)
            default:
                throw usageError("Unknown command: \(arguments.command)")
            }
        } catch let error as TranslateCLIError {
            emitFailure(error, command: commandForError)
            exit(error.status.rawValue)
        } catch {
            emitFailure(
                TranslateCLIError(
                    code: "internal_error",
                    message: String(describing: error),
                    status: .internalError
                ),
                command: commandForError
            )
            exit(ExitStatus.internalError.rawValue)
        }
    }
}
