// PrismSpeech — a tiny, dependency-free CLI over Apple's on-device speech APIs.
//
// It is built by apps/macos/build_bundle.py with swiftc and copied to
// Contents/Resources/PrismSpeech; tools/prism_speech_tools.py executes it with
// an argv list (never a shell) and parses the single JSON object it prints.
//
// Engines, in the order `--engine auto` tries them:
//   * SpeechAnalyzer + SpeechTranscriber   (macOS 26+, punctuated transcription)
//   * SpeechAnalyzer + DictationTranscriber(macOS 26+, system dictation assets)
//   * SFSpeechRecognizer with requiresOnDeviceRecognition = true (macOS 14/15,
//     and locales the analyzer modules do not provide)
//
// No model is bundled: the helper links only the system Speech and AVFoundation
// frameworks and uses whatever on-device assets macOS already has.  When a
// locale has no installed model the helper fails with `speech_model_missing`
// instead of downloading anything or inventing text.
//
// Commands:
//   PrismSpeech transcribe --input PATH [--locale ru-RU] [--engine auto]
//                          [--words] [--timeout 300]
//
// Exit codes: 0 ok, 2 usage, 3 input, 4 unsupported, 5 speech,
//             6 permission, 7 model, 8 no speech.
// Every invocation prints exactly one JSON object on stdout, success or failure.

import Foundation
import AVFoundation
import Speech

// MARK: - Errors and exit codes

enum ExitStatus: Int32 {
    case ok = 0
    case usage = 2
    case input = 3
    case unsupported = 4
    case speech = 5
    case permission = 6
    case model = 7
    case noSpeech = 8
}

struct SpeechCLIError: Error {
    let code: String
    let message: String
    let status: ExitStatus
    var engine: String?
    var extras: [String: Any] = [:]
}

func usageError(_ message: String) -> SpeechCLIError {
    SpeechCLIError(code: "usage", message: message, status: .usage)
}

func noSpeechError(_ message: String, engine: String? = nil) -> SpeechCLIError {
    SpeechCLIError(code: "speech_no_speech", message: message, status: .noSpeech, engine: engine)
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

func emitFailure(_ error: SpeechCLIError, command: String?) {
    var payload: [String: Any] = [
        "ok": false,
        "code": error.code,
        "error": error.message,
        "exit_code": Int(error.status.rawValue),
    ]
    if let command { payload["command"] = command }
    if let engine = error.engine { payload["engine"] = engine }
    for (key, value) in error.extras { payload[key] = value }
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

let valueOptions: Set<String> = ["input", "locale", "engine", "timeout"]
let flagOptions: Set<String> = ["words", "help", "version"]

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
        if name == "help" || name == "version" {
            parsed.flags.insert(name)
            index += 1
            continue
        }
        guard valueOptions.contains(name) || flagOptions.contains(name) else {
            throw usageError("Unknown option: --\(name)")
        }
        if flagOptions.contains(name) {
            if inlineValue != nil { throw usageError("Option --\(name) does not take a value") }
            parsed.flags.insert(name)
            index += 1
            continue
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

// MARK: - Input and locale helpers

func inputURL(_ path: String) throws -> URL {
    let expanded = (path as NSString).expandingTildeInPath
    let url = URL(fileURLWithPath: expanded).standardizedFileURL
    var isDirectory: ObjCBool = false
    guard FileManager.default.fileExists(atPath: url.path, isDirectory: &isDirectory) else {
        throw SpeechCLIError(
            code: "input_not_found",
            message: "File not found: \(url.path)",
            status: .input
        )
    }
    if isDirectory.boolValue {
        throw SpeechCLIError(
            code: "input_not_found",
            message: "Path is a directory: \(url.path)",
            status: .input
        )
    }
    guard FileManager.default.isReadableFile(atPath: url.path) else {
        throw SpeechCLIError(
            code: "input_unreadable",
            message: "File is not readable: \(url.path)",
            status: .input
        )
    }
    return url
}

func normalisedLocaleTag(_ raw: String) -> String {
    let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines).replacingOccurrences(of: "_", with: "-")
    return trimmed.isEmpty ? "ru-RU" : trimmed
}

func localeMatches(_ locale: Locale, _ tag: String) -> Bool {
    locale.identifier(.bcp47).caseInsensitiveCompare(tag) == .orderedSame
        || locale.identifier.caseInsensitiveCompare(tag) == .orderedSame
}

func audioDuration(_ url: URL) throws -> Double {
    let file: AVAudioFile
    do {
        file = try AVAudioFile(forReading: url)
    } catch {
        throw SpeechCLIError(
            code: "input_unreadable",
            message: "The audio file could not be opened: \(error.localizedDescription)",
            status: .input
        )
    }
    let rate = file.processingFormat.sampleRate
    guard rate > 0 else {
        throw SpeechCLIError(code: "input_unreadable", message: "The audio file has no sample rate", status: .input)
    }
    return Double(file.length) / rate
}

// MARK: - Timed words and phrases

struct TimedWord {
    let text: String
    let start: Double
    let end: Double
    let confidence: Double?

    var payload: [String: Any] {
        var object: [String: Any] = [
            "text": text,
            "start": jsonNumber(start),
            "end": jsonNumber(max(end, start + 0.01)),
        ]
        if let confidence { object["confidence"] = jsonNumber(confidence, digits: 4) }
        return object
    }
}

struct Phrase {
    let text: String
    let start: Double
    let end: Double
}

/// JSONSerialization prints a raw Double with full binary noise
/// (``6.3170000000000002``).  Decimals keep the helper's output readable and
/// exactly millisecond-precise for subtitles.
func jsonNumber(_ value: Double, digits: Int = 3) -> NSNumber {
    let text = String(
        format: "%.\(digits)f",
        locale: Locale(identifier: "en_US_POSIX"),
        value
    )
    return NSDecimalNumber(string: text, locale: Locale(identifier: "en_US_POSIX"))
}

func isCJK(_ scalar: Unicode.Scalar) -> Bool {
    switch scalar.value {
    case 0x3040...0x30FF, 0x3400...0x4DBF, 0x4E00...0x9FFF, 0xAC00...0xD7AF, 0xF900...0xFAFF:
        return true
    default:
        return false
    }
}

func needsSpace(after previous: Character?, before next: Character?) -> Bool {
    guard let previous, let next else { return false }
    if isCJK(previous.unicodeScalars.first!) || isCJK(next.unicodeScalars.first!) { return false }
    if "([{\"'«„".contains(next) { return false }
    return true
}

func appendWord(_ word: String, to text: inout String) {
    guard !word.isEmpty else { return }
    if text.isEmpty {
        text = word
    } else if needsSpace(after: text.last, before: word.first) {
        text += " " + word
    } else {
        text += word
    }
}

func isSentenceEnd(_ text: String) -> Bool {
    guard let last = text.trimmingCharacters(in: .whitespacesAndNewlines).last else { return false }
    return ".!?…。！？".contains(last)
}

/// Split one engine run into words when the run covers more than one token.
/// Time is shared by character count, so a multi-word run still yields
/// monotonically increasing word times.
func splitRun(text raw: String, start: Double, duration: Double, confidence: Double?) -> [TimedWord] {
    let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !trimmed.isEmpty else { return [] }
    let tokens = trimmed.split(whereSeparator: { $0.isWhitespace }).map(String.init)
    guard tokens.count > 1 else {
        return [TimedWord(text: trimmed, start: start, end: start + max(duration, 0.01), confidence: confidence)]
    }
    let weights = tokens.map { max(1, $0.count) }
    let total = Double(weights.reduce(0, +))
    var cursor = start
    var words: [TimedWord] = []
    for (index, token) in tokens.enumerated() {
        let share = duration * Double(weights[index]) / total
        let wordStart = cursor
        let wordEnd = index == tokens.count - 1 ? start + duration : cursor + share
        words.append(TimedWord(
            text: token,
            start: wordStart,
            end: max(wordEnd, wordStart + 0.01),
            confidence: confidence
        ))
        cursor = wordEnd
    }
    return words
}

/// Group word times into readable phrases: sentence ends, pauses, and hard
/// caps on duration and word count.  Subtitles split these further.
func groupWords(_ words: [TimedWord], maxDuration: Double = 8.0, maxWords: Int = 18) -> [Phrase] {
    var phrases: [Phrase] = []
    var current: [TimedWord] = []

    func flush() {
        guard let first = current.first, let last = current.last else { return }
        var text = ""
        for word in current { appendWord(word.text, to: &text) }
        guard !text.isEmpty else { current.removeAll(); return }
        phrases.append(Phrase(text: text, start: first.start, end: max(last.end, first.start + 0.05)))
        current.removeAll()
    }

    for word in words {
        if let last = current.last {
            let gap = word.start - last.end
            let span = word.end - current[0].start
            if gap > 0.6 || span > maxDuration || current.count >= maxWords || isSentenceEnd(last.text) {
                flush()
            }
        }
        current.append(word)
    }
    flush()
    return phrases
}

/// Fallback for engines that do not expose word timing: spread the text over
/// the known range by character count so subtitles still have usable times.
func phrasesFromPlainText(_ text: String, start: Double, end: Double) -> [Phrase] {
    let cleaned = text.trimmingCharacters(in: .whitespacesAndNewlines)
    guard !cleaned.isEmpty else { return [] }
    var sentences: [String] = []
    var buffer = ""
    for character in cleaned {
        buffer.append(character)
        if ".!?…。！？".contains(character) {
            sentences.append(buffer)
            buffer = ""
        }
    }
    if !buffer.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { sentences.append(buffer) }

    let weights = sentences.map { max(1, $0.count) }
    let total = Double(weights.reduce(0, +))
    var cursor = start
    var phrases: [Phrase] = []
    for (index, sentence) in sentences.enumerated() {
        let share = (end - start) * Double(weights[index]) / total
        let phraseEnd = index == sentences.count - 1 ? end : cursor + share
        phrases.append(Phrase(
            text: sentence.trimmingCharacters(in: .whitespacesAndNewlines),
            start: cursor,
            end: max(phraseEnd, cursor + 0.05)
        ))
        cursor = phraseEnd
    }
    return phrases
}

#if compiler(>=6.2)
@available(macOS 26.0, *)
func timedWords(from text: AttributedString) -> [TimedWord] {
    var words: [TimedWord] = []
    for run in text.runs {
        guard let range = run.audioTimeRange else { continue }
        let raw = String(text[run.range].characters)
        let start = CMTimeGetSeconds(range.start)
        let duration = CMTimeGetSeconds(range.duration)
        guard start.isFinite, duration.isFinite else { continue }
        let confidence = run.transcriptionConfidence
        words.append(contentsOf: splitRun(
            text: raw,
            start: max(0, start),
            duration: max(0.01, duration),
            confidence: confidence
        ))
    }
    return words
}
#endif

func phrasesPayload(_ phrases: [Phrase], duration: Double) -> [[String: Any]] {
    phrases.map { phrase in
        let start = min(max(0, phrase.start), duration)
        let end = min(max(phrase.end, start + 0.01), max(duration, start + 0.01))
        return [
            "text": phrase.text,
            "start": jsonNumber(start),
            "end": jsonNumber(end),
        ]
    }
}

// MARK: - SpeechAnalyzer (macOS 26+)

#if compiler(>=6.2)
struct AnalyzerOutput {
    let engine: String
    let text: String
    let words: [TimedWord]
}

@available(macOS 26.0, *)
func analyzerInstalled(_ locale: Locale, kind: String) async -> Bool {
    let installed: [Locale]
    if kind == "analyzer" {
        installed = await SpeechTranscriber.installedLocales
    } else {
        installed = await DictationTranscriber.installedLocales
    }
    return installed.contains { localeMatches($0, locale.identifier(.bcp47)) }
}

@available(macOS 26.0, *)
func analyzerSupports(_ locale: Locale, kind: String) async -> Bool {
    if kind == "analyzer" {
        return await SpeechTranscriber.supportedLocale(equivalentTo: locale) != nil
    }
    return await DictationTranscriber.supportedLocale(equivalentTo: locale) != nil
}

@available(macOS 26.0, *)
func transcribeWithSpeechAnalyzer(url: URL, locale: Locale) async throws -> AnalyzerOutput {
    guard let selected = await SpeechTranscriber.supportedLocale(equivalentTo: locale) else {
        throw SpeechCLIError(
            code: "unsupported_locale",
            message: "SpeechTranscriber does not support \(locale.identifier(.bcp47))",
            status: .unsupported,
            engine: "SpeechAnalyzer/SpeechTranscriber"
        )
    }
    let transcriber = SpeechTranscriber(
        locale: selected,
        transcriptionOptions: [],
        reportingOptions: [],
        attributeOptions: [.audioTimeRange, .transcriptionConfidence]
    )
    let analyzer = SpeechAnalyzer(modules: [transcriber])
    let collector = Task { () -> (String, [TimedWord]) in
        var text = ""
        var words: [TimedWord] = []
        for try await result in transcriber.results where result.isFinal {
            let piece = String(result.text.characters)
            if !piece.isEmpty {
                if !text.isEmpty { text += " " }
                text += piece
            }
            words.append(contentsOf: timedWords(from: result.text))
        }
        return (text, words)
    }
    return try await finishAnalyzer(
        analyzer: analyzer,
        collector: collector,
        url: url,
        engine: "SpeechAnalyzer/SpeechTranscriber"
    )
}

@available(macOS 26.0, *)
func transcribeWithDictation(url: URL, locale: Locale) async throws -> AnalyzerOutput {
    guard let selected = await DictationTranscriber.supportedLocale(equivalentTo: locale) else {
        throw SpeechCLIError(
            code: "unsupported_locale",
            message: "DictationTranscriber does not support \(locale.identifier(.bcp47))",
            status: .unsupported,
            engine: "SpeechAnalyzer/DictationTranscriber"
        )
    }
    let transcriber = DictationTranscriber(
        locale: selected,
        contentHints: [],
        transcriptionOptions: [.punctuation],
        reportingOptions: [],
        attributeOptions: [.audioTimeRange, .transcriptionConfidence]
    )
    let analyzer = SpeechAnalyzer(modules: [transcriber])
    let collector = Task { () -> (String, [TimedWord]) in
        var text = ""
        var words: [TimedWord] = []
        for try await result in transcriber.results where result.isFinal {
            let piece = String(result.text.characters)
            if !piece.isEmpty {
                if !text.isEmpty { text += " " }
                text += piece
            }
            words.append(contentsOf: timedWords(from: result.text))
        }
        return (text, words)
    }
    return try await finishAnalyzer(
        analyzer: analyzer,
        collector: collector,
        url: url,
        engine: "SpeechAnalyzer/DictationTranscriber"
    )
}

@available(macOS 26.0, *)
func finishAnalyzer(
    analyzer: SpeechAnalyzer,
    collector: Task<(String, [TimedWord]), Error>,
    url: URL,
    engine: String
) async throws -> AnalyzerOutput {
    let audioFile: AVAudioFile
    do {
        audioFile = try AVAudioFile(forReading: url)
    } catch {
        throw SpeechCLIError(
            code: "input_unreadable",
            message: "The audio file could not be opened: \(error.localizedDescription)",
            status: .input,
            engine: engine
        )
    }
    guard audioFile.length > 0 else {
        collector.cancel()
        throw noSpeechError("The audio file contains no samples", engine: engine)
    }

    do {
        if let last = try await analyzer.analyzeSequence(from: audioFile) {
            try await analyzer.finalizeAndFinish(through: last)
        } else {
            await analyzer.cancelAndFinishNow()
        }
        let (text, words) = try await collector.value
        let cleaned = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !cleaned.isEmpty || !words.isEmpty else {
            throw noSpeechError("No speech was recognised in the audio", engine: engine)
        }
        return AnalyzerOutput(engine: engine, text: cleaned, words: words)
    } catch let error as SpeechCLIError {
        collector.cancel()
        await analyzer.cancelAndFinishNow()
        throw error
    } catch {
        collector.cancel()
        await analyzer.cancelAndFinishNow()
        let nsError = error as NSError
        let description = nsError.localizedDescription
        if description.lowercased().contains("no speech") {
            throw noSpeechError("No speech was recognised in the audio", engine: engine)
        }
        throw SpeechCLIError(
            code: "speech_failed",
            message: "Speech analysis failed: \(description)",
            status: .speech,
            engine: engine,
            extras: ["domain": nsError.domain, "native_code": nsError.code]
        )
    }
}
#endif

// MARK: - SFSpeechRecognizer (macOS 14/15 fallback)

func sfspeechAuthorization() async -> SFSpeechRecognizerAuthorizationStatus {
    let current = SFSpeechRecognizer.authorizationStatus()
    guard current == .notDetermined else { return current }

    return await withTaskGroup(of: SFSpeechRecognizerAuthorizationStatus?.self) { group in
        group.addTask {
            await withCheckedContinuation { continuation in
                SFSpeechRecognizer.requestAuthorization { status in
                    continuation.resume(returning: status)
                }
            }
        }
        group.addTask {
            try? await Task.sleep(nanoseconds: 15_000_000_000)
            return nil
        }
        let first = await group.next() ?? nil
        group.cancelAll()
        return first ?? SFSpeechRecognizer.authorizationStatus()
    }
}

func permissionError(_ status: SFSpeechRecognizerAuthorizationStatus) -> SpeechCLIError {
    let reason: String
    switch status {
    case .denied:
        reason = "доступ к распознаванию речи запрещён"
    case .restricted:
        reason = "распознавание речи ограничено системной политикой"
    case .notDetermined:
        reason = "разрешение на распознавание речи не выдано"
    default:
        reason = "нет доступа к распознаванию речи"
    }
    return SpeechCLIError(
        code: "speech_permission_denied",
        message: "Speech recognition is not authorised (\(reason)). Allow Prism Agent in System Settings → Privacy & Security → Speech Recognition, then retry.",
        status: .permission,
        engine: "SFSpeechRecognizer"
    )
}

final class RecognitionBox: @unchecked Sendable {
    private let lock = NSLock()
    private var finished = false
    var task: SFSpeechRecognitionTask?

    func finish(_ continuation: CheckedContinuation<SFSpeechRecognitionResult, Error>, _ result: Result<SFSpeechRecognitionResult, Error>) {
        lock.lock()
        if finished {
            lock.unlock()
            return
        }
        finished = true
        lock.unlock()
        continuation.resume(with: result)
    }

    func cancel() {
        task?.cancel()
    }
}

func sfspeechFailure(_ error: Error, engine: String) -> SpeechCLIError {
    let nsError = error as NSError
    let description = nsError.localizedDescription
    let lowered = description.lowercased()
    if lowered.contains("no speech") || lowered.contains("no recognition")
        || lowered.contains("not detect any speech") {
        return noSpeechError("No speech was recognised in the audio", engine: engine)
    }
    // kAFAssistantErrorDomain: 203 retry, 1110 no speech detected.
    if nsError.domain == "kAFAssistantErrorDomain" && (nsError.code == 203 || nsError.code == 1110) {
        return noSpeechError("No speech was recognised in the audio", engine: engine)
    }
    return SpeechCLIError(
        code: "speech_failed",
        message: "Speech recognition failed: \(description)",
        status: .speech,
        engine: engine,
        extras: ["domain": nsError.domain, "native_code": nsError.code]
    )
}

func recogniseWithSFSpeech(url: URL, locale: Locale, engine: String) async throws -> AnalyzerOutput {
    let status = await sfspeechAuthorization()
    guard status == .authorized else {
        throw permissionError(status)
    }
    guard let recognizer = SFSpeechRecognizer(locale: locale) else {
        throw SpeechCLIError(
            code: "unsupported_locale",
            message: "SFSpeechRecognizer does not support \(locale.identifier(.bcp47))",
            status: .unsupported,
            engine: engine
        )
    }
    guard recognizer.supportsOnDeviceRecognition else {
        throw SpeechCLIError(
            code: "speech_model_missing",
            message: "No on-device speech model is installed for \(locale.identifier(.bcp47)). Add the language in System Settings → Keyboard → Dictation Languages, then retry.",
            status: .model,
            engine: engine
        )
    }
    guard recognizer.isAvailable else {
        throw SpeechCLIError(
            code: "speech_model_missing",
            message: "The on-device speech recogniser is not available for \(locale.identifier(.bcp47)) right now.",
            status: .model,
            engine: engine
        )
    }

    let request = SFSpeechURLRecognitionRequest(url: url)
    request.requiresOnDeviceRecognition = true
    request.shouldReportPartialResults = false
    request.taskHint = .dictation
    if #available(macOS 13.0, *) {
        request.addsPunctuation = true
    }

    let box = RecognitionBox()
    let timeout = max(5.0, min(recognizerTimeout, 1800.0))
    let result: SFSpeechRecognitionResult
    do {
        result = try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<SFSpeechRecognitionResult, Error>) in
            box.task = recognizer.recognitionTask(with: request) { result, error in
                if let error {
                    box.finish(continuation, .failure(error))
                    return
                }
                if let result, result.isFinal {
                    box.finish(continuation, .success(result))
                }
            }
            DispatchQueue.global().asyncAfter(deadline: .now() + timeout) {
                box.finish(
                    continuation,
                    .failure(SpeechCLIError(
                        code: "speech_failed",
                        message: "Speech recognition did not finish within \(Int(timeout)) s",
                        status: .speech,
                        engine: engine
                    ))
                )
                box.cancel()
            }
        }
    } catch let error as SpeechCLIError {
        throw error
    } catch {
        throw sfspeechFailure(error, engine: engine)
    }

    let transcription = result.bestTranscription
    let text = transcription.formattedString.trimmingCharacters(in: .whitespacesAndNewlines)
    var words: [TimedWord] = []
    for segment in transcription.segments {
        words.append(contentsOf: splitRun(
            text: segment.substring,
            start: segment.timestamp,
            duration: max(segment.duration, 0.01),
            confidence: Double(segment.confidence)
        ))
    }
    guard !text.isEmpty || !words.isEmpty else {
        throw noSpeechError("No speech was recognised in the audio", engine: engine)
    }
    return AnalyzerOutput(engine: engine, text: text, words: words)
}

// MARK: - transcribe

var recognizerTimeout: Double = 300.0

func normalisedEngine(_ raw: String) throws -> String {
    switch raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() {
    case "", "auto":
        return "auto"
    case "analyzer", "speechtranscriber", "speech-analyzer":
        return "analyzer"
    case "dictation", "dictationtranscriber", "dictation-transcriber":
        return "dictation"
    case "sfspeech", "sfspeechrecognizer", "sf":
        return "sfspeech"
    default:
        throw usageError("Unknown engine: \(raw). Use auto, analyzer, dictation or sfspeech")
    }
}

func transcribe(_ arguments: ParsedArguments) async throws -> [String: Any] {
    guard let input = arguments.value("input"), !input.isEmpty else {
        throw usageError("transcribe requires --input PATH")
    }
    let url = try inputURL(input)
    let tag = normalisedLocaleTag(arguments.value("locale") ?? "ru-RU")
    guard tag.range(of: "^[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*$", options: .regularExpression) != nil else {
        throw SpeechCLIError(
            code: "unsupported_locale",
            message: "Invalid locale tag: \(tag)",
            status: .unsupported
        )
    }
    if let rawTimeout = arguments.value("timeout"), let value = Double(rawTimeout) {
        recognizerTimeout = value
    }
    let engine = try normalisedEngine(arguments.value("engine") ?? "auto")
    let locale = Locale(identifier: tag)
    let duration = try audioDuration(url)

    var output: AnalyzerOutput?
    var attempted: [String] = []

    #if compiler(>=6.2)
    if #available(macOS 26.0, *) {
        if engine == "auto" || engine == "analyzer" {
            if await analyzerSupports(locale, kind: "analyzer") {
                if await analyzerInstalled(locale, kind: "analyzer") {
                    attempted.append("SpeechAnalyzer/SpeechTranscriber")
                    do {
                        output = try await transcribeWithSpeechAnalyzer(url: url, locale: locale)
                    } catch let error as SpeechCLIError where error.code != "speech_no_speech" {
                        if engine == "analyzer" { throw error }
                    }
                } else if engine == "analyzer" {
                    throw SpeechCLIError(
                        code: "speech_model_missing",
                        message: "The SpeechTranscriber model for \(tag) is not installed. Install the language in System Settings → Keyboard → Dictation Languages, then retry.",
                        status: .model,
                        engine: "SpeechAnalyzer/SpeechTranscriber"
                    )
                }
            } else if engine == "analyzer" {
                throw SpeechCLIError(
                    code: "unsupported_locale",
                    message: "SpeechTranscriber does not support \(tag)",
                    status: .unsupported,
                    engine: "SpeechAnalyzer/SpeechTranscriber"
                )
            }
        }
        if output == nil && (engine == "auto" || engine == "dictation") {
            if await analyzerSupports(locale, kind: "dictation") {
                if await analyzerInstalled(locale, kind: "dictation") {
                    attempted.append("SpeechAnalyzer/DictationTranscriber")
                    do {
                        output = try await transcribeWithDictation(url: url, locale: locale)
                    } catch let error as SpeechCLIError where error.code != "speech_no_speech" {
                        if engine == "dictation" { throw error }
                    }
                } else if engine == "dictation" {
                    throw SpeechCLIError(
                        code: "speech_model_missing",
                        message: "The dictation model for \(tag) is not installed. Add the language in System Settings → Keyboard → Dictation Languages, then retry.",
                        status: .model,
                        engine: "SpeechAnalyzer/DictationTranscriber"
                    )
                }
            } else if engine == "dictation" {
                throw SpeechCLIError(
                    code: "unsupported_locale",
                    message: "DictationTranscriber does not support \(tag)",
                    status: .unsupported,
                    engine: "SpeechAnalyzer/DictationTranscriber"
                )
            }
        }
    }
    #endif

    if output == nil && (engine == "auto" || engine == "sfspeech") {
        attempted.append("SFSpeechRecognizer")
        do {
            output = try await recogniseWithSFSpeech(url: url, locale: locale, engine: "SFSpeechRecognizer")
        } catch let error as SpeechCLIError {
            if engine == "sfspeech" { throw error }
            // Auto mode only falls through to SFSpeech; its permission/model
            // failure must not hide an installed analyzer model that already
            // returned no speech.
            if error.code == "speech_no_speech" { throw error }
        }
    }

    guard let output else {
        #if compiler(>=6.2)
        if #available(macOS 26.0, *) {
            let analyzerSupported = await analyzerSupports(locale, kind: "analyzer")
            let dictationSupported = await analyzerSupports(locale, kind: "dictation")
            if analyzerSupported || dictationSupported {
                throw SpeechCLIError(
                    code: "speech_model_missing",
                    message: "No on-device speech model is installed for \(tag). Install the language in System Settings → Keyboard → Dictation Languages, then retry.",
                    status: .model,
                    extras: ["attempted": attempted]
                )
            }
        }
        #endif
        throw SpeechCLIError(
            code: "unsupported_locale",
            message: "No on-device speech engine supports \(tag). Supported examples: ru-RU, en-US.",
            status: .unsupported,
            extras: ["attempted": attempted]
        )
    }

    let phrases = groupWords(output.words)
    let finalPhrases = phrases.isEmpty
        ? phrasesFromPlainText(output.text, start: 0, end: max(duration, 0.05))
        : phrases
    guard !finalPhrases.isEmpty else {
        throw noSpeechError("No speech was recognised in the audio", engine: output.engine)
    }

    var payload: [String: Any] = [
        "command": "transcribe",
        "input": url.path,
        "locale": tag,
        "engine": output.engine,
        "on_device": true,
        "duration": jsonNumber(duration),
        "text": output.text.isEmpty
            ? finalPhrases.map(\.text).joined(separator: " ")
            : output.text,
        "segments": phrasesPayload(finalPhrases, duration: duration),
        "segment_count": finalPhrases.count,
        "word_count": output.words.count,
        "attempted_engines": attempted,
    ]
    if arguments.flag("words") {
        payload["words"] = output.words.map(\.payload)
    }
    return payload
}

// MARK: - Entry point

let rawArguments = Array(CommandLine.arguments.dropFirst())
var commandForError: String?

func printHelp() {
    let help = """
    PrismSpeech — on-device speech recognition helper for Prism Agent

    USAGE
      PrismSpeech transcribe --input PATH [options]

    OPTIONS
      --locale TAG       BCP-47 locale, default ru-RU (examples: ru-RU, en-US)
      --engine NAME      auto (default), analyzer, dictation or sfspeech
      --words            Include per-word timings in the JSON result
      --timeout N        Recognition timeout in seconds (default 300)

    The helper uses only system frameworks and already-installed on-device
    models. It never downloads a model and never invents text.
    """
    print(help)
}

@main
struct PrismSpeechMain {
    static func main() async {
        do {
            let arguments = try parseArguments(rawArguments)
            commandForError = arguments.command.isEmpty ? nil : arguments.command

            if arguments.flag("version") {
                print("PrismSpeech 1.0")
                exit(ExitStatus.ok.rawValue)
            }
            if arguments.flag("help") || arguments.command.isEmpty || arguments.command == "help" {
                printHelp()
                exit(arguments.command.isEmpty && !arguments.flag("help") ? ExitStatus.usage.rawValue : ExitStatus.ok.rawValue)
            }

            switch arguments.command {
            case "transcribe":
                emit(try await transcribe(arguments))
                exit(ExitStatus.ok.rawValue)
            default:
                throw usageError("Unknown command: \(arguments.command)")
            }
        } catch let error as SpeechCLIError {
            emitFailure(error, command: commandForError)
            exit(error.status.rawValue)
        } catch {
            emitFailure(
                SpeechCLIError(code: "internal_error", message: String(describing: error), status: .speech),
                command: commandForError
            )
            exit(ExitStatus.speech.rawValue)
        }
    }
}
