import Foundation

/// Version metadata for the running app, read from the bundle.
struct PrismVersionInfo: Equatable, Sendable {
    let version: String
    let build: String?

    init(version: String, build: String? = nil) {
        self.version = version
        self.build = build
    }

    init(infoDictionary: [String: Any]?) {
        let versionValue = infoDictionary?["CFBundleShortVersionString"]
        let buildValue = infoDictionary?["CFBundleVersion"]
        self.version = (versionValue as? String)
            ?? (versionValue as? NSNumber)?.stringValue
            ?? "0.0.0"
        self.build = (buildValue as? String) ?? (buildValue as? NSNumber)?.stringValue
    }

    static var current: PrismVersionInfo {
        PrismVersionInfo(infoDictionary: Bundle.main.infoDictionary)
    }

    var displayText: String {
        guard let build, !build.isEmpty else { return version }
        return "\(version) (\(build))"
    }

    /// Name of the bundled release-notes file for this version.
    var releaseNotesFileName: String { "README-RU-\(version).md" }

    /// Example newer version kept for the offline update-check fixtures.
    var simulatedNextVersion: PrismVersionInfo {
        var components = version.split(separator: ".").map(String.init)
        if let last = components.last, let value = Int(last) {
            components[components.count - 1] = String(value + 1)
        } else {
            components.append("1")
        }
        let nextBuild = (Int(build ?? "") ?? 0) + 1
        return PrismVersionInfo(version: components.joined(separator: "."), build: String(nextBuild))
    }
}

/// Result of the offline update check.
enum PrismUpdateCheckOutcome: Equatable, Sendable {
    case noUpdates
}

enum PrismUpdateChecker {
    /// Offline stub: the private beta has no update feed, so the check always
    /// reports that no updates are available and performs no network request.
    static func check(current: PrismVersionInfo) -> PrismUpdateCheckOutcome {
        _ = current
        return .noUpdates
    }

    static func message(for outcome: PrismUpdateCheckOutcome, language: AppLanguage) -> String {
        switch outcome {
        case .noUpdates:
            return language.localized(russian: "Обновлений нет", english: "No updates available")
        }
    }
}

/// Reads `apps/macos/build/README-RU-<version>.md` beside the app bundle.
enum PrismReleaseNotes {
    static func fileName(version: String) -> String {
        "README-RU-\(version).md"
    }

    static func defaultBuildDirectory(
        bundleURL: URL = Bundle.main.bundleURL,
        currentDirectoryURL: URL = URL(fileURLWithPath: FileManager.default.currentDirectoryPath, isDirectory: true),
        version: String = PrismVersionInfo.current.version,
        fileManager: FileManager = .default
    ) -> URL? {
        let name = fileName(version: version)
        var candidates: [URL] = [
            bundleURL.deletingLastPathComponent(),
            bundleURL,
            currentDirectoryURL,
            currentDirectoryURL.appendingPathComponent("build", isDirectory: true),
            currentDirectoryURL.appendingPathComponent("apps/macos/build", isDirectory: true)
        ]
        if let resourceURL = Bundle.main.resourceURL {
            candidates.append(resourceURL)
        }
        var seen = Set<String>()
        for candidate in candidates where seen.insert(candidate.standardizedFileURL.path).inserted {
            let notesURL = candidate.appendingPathComponent(name, isDirectory: false)
            if fileManager.fileExists(atPath: notesURL.path) {
                return candidate.standardizedFileURL
            }
        }
        return nil
    }

    static func text(
        version: String,
        buildDirectory: URL?,
        fileManager: FileManager = .default
    ) -> String? {
        guard let buildDirectory else { return nil }
        let notesURL = buildDirectory.appendingPathComponent(fileName(version: version), isDirectory: false)
        guard let data = fileManager.contents(atPath: notesURL.path),
              let text = String(data: data, encoding: .utf8),
              !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            return nil
        }
        return text
    }

    static func textForCurrentVersion(fileManager: FileManager = .default) -> String? {
        let info = PrismVersionInfo.current
        let directory = defaultBuildDirectory(version: info.version, fileManager: fileManager)
        return text(version: info.version, buildDirectory: directory, fileManager: fileManager)
    }
}
