import Combine
import Foundation

// MARK: - Versions

/// A dotted numeric version such as `0.1.5.1`, optionally prefixed with `v`.
///
/// The build number is deliberately not part of the comparison: the GitHub
/// release tag carries the marketing version only, and comparing builds would
/// report an update every time the local bundle is rebuilt.
public struct PrismReleaseVersion: Comparable, Equatable, Sendable, CustomStringConvertible {
    public let components: [Int]
    public let raw: String

    public init?(_ raw: String) {
        let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let firstDigit = trimmed.firstIndex(where: { $0.isNumber }) else { return nil }
        let numeric = trimmed[firstDigit...].prefix { $0.isNumber || $0 == "." }
        guard !numeric.isEmpty else { return nil }

        var components: [Int] = []
        for part in numeric.split(separator: ".", omittingEmptySubsequences: false) {
            if part.isEmpty {
                components.append(0)
            } else if let value = Int(part) {
                components.append(value)
            } else {
                return nil
            }
        }
        guard !components.isEmpty else { return nil }
        while components.count > 1, components.last == 0 {
            components.removeLast()
        }
        self.components = components
        self.raw = trimmed
    }

    public static func == (lhs: PrismReleaseVersion, rhs: PrismReleaseVersion) -> Bool {
        lhs.components == rhs.components
    }

    public static func < (lhs: PrismReleaseVersion, rhs: PrismReleaseVersion) -> Bool {
        let count = max(lhs.components.count, rhs.components.count)
        for index in 0..<count {
            let left = index < lhs.components.count ? lhs.components[index] : 0
            let right = index < rhs.components.count ? rhs.components[index] : 0
            if left != right { return left < right }
        }
        return false
    }

    public var description: String {
        components.map(String.init).joined(separator: ".")
    }
}

// MARK: - Release

/// One GitHub release as far as the update check needs it.
public struct PrismUpdateRelease: Equatable, Sendable {
    public let tag: String
    public let name: String
    public let version: PrismReleaseVersion
    public let pageURL: URL
    public let notes: String?
    public let isPrerelease: Bool
    public let isDraft: Bool
    public let publishedAt: Date?

    public init(
        tag: String,
        name: String,
        version: PrismReleaseVersion,
        pageURL: URL,
        notes: String? = nil,
        isPrerelease: Bool = false,
        isDraft: Bool = false,
        publishedAt: Date? = nil
    ) {
        self.tag = tag
        self.name = name
        self.version = version
        self.pageURL = pageURL
        self.notes = notes
        self.isPrerelease = isPrerelease
        self.isDraft = isDraft
        self.publishedAt = publishedAt
    }

    /// Version text for buttons and messages; the `v` prefix stays in the tag only.
    public var displayVersion: String {
        if isBuildOnlyTag, let buildNumber {
            return "build \(buildNumber)"
        }
        return version.description
    }

    /// The build number encoded in a release tag such as `build-180`.
    ///
    /// The public feed names its releases by build (`build-180`), while the app
    /// reports a marketing version plus `CFBundleVersion`. Treating that tag as
    /// marketing version `180` made every launch see a "newer" release even
    /// when the running build was exactly the published one.
    public var buildNumber: Int? {
        Self.buildNumber(in: tag) ?? Self.buildNumber(in: name)
    }

    /// True when the tag names a build only (`build-180`), not a dotted version.
    public var isBuildOnlyTag: Bool {
        guard tag.lowercased().contains("build"),
              let parsed = PrismReleaseVersion(tag),
              parsed.components.count == 1 else { return false }
        return true
    }

    static func buildNumber(in text: String) -> Int? {
        let lowercased = text.lowercased()
        guard let marker = lowercased.range(of: "build") else { return nil }
        let digits = lowercased[marker.upperBound...]
            .drop { !$0.isNumber }
            .prefix { $0.isNumber }
        guard !digits.isEmpty else { return nil }
        return Int(digits)
    }
}

// MARK: - Failure

public struct PrismUpdateFailure: Error, Equatable, Sendable {
    public enum Kind: String, Equatable, Sendable {
        /// The request never produced an HTTP response (offline, DNS, TLS, timeout).
        case network
        /// The server answered with a non-success status.
        case http
        /// The response was not a GitHub release payload.
        case malformedResponse
        /// The tag or the running app version is not a dotted numeric version.
        case unsupportedVersion
    }

    public let kind: Kind
    public let message: String
    public let statusCode: Int?

    public init(kind: Kind, message: String, statusCode: Int? = nil) {
        self.kind = kind
        self.message = message
        self.statusCode = statusCode
    }
}

// MARK: - Status

/// The three states the version sheet has to render.
public enum PrismUpdateStatus: Equatable, Sendable {
    case available(PrismUpdateRelease)
    case upToDate
    case error(PrismUpdateFailure)

    public var availableRelease: PrismUpdateRelease? {
        guard case .available(let release) = self else { return nil }
        return release
    }

    /// Version string for the “Update” button; `nil` in every other state.
    public var availableVersion: String? { availableRelease?.displayVersion }

    /// Release page the button should open; `nil` in every other state.
    public var availableURL: URL? { availableRelease?.pageURL }

    public var isUpdateAvailable: Bool { availableRelease != nil }

    public var failure: PrismUpdateFailure? {
        guard case .error(let failure) = self else { return nil }
        return failure
    }

    public func message(in language: AppLanguage) -> String {
        switch self {
        case .available(let release):
            return language.localized(
                russian: "Доступно обновление \(release.displayVersion)",
                english: "Update \(release.displayVersion) is available"
            )
        case .upToDate:
            return language.localized(
                russian: "У вас последняя версия",
                english: "You're up to date"
            )
        case .error(let failure):
            return language.localized(
                russian: "Не удалось проверить обновления: \(failure.message)",
                english: "Couldn't check for updates: \(failure.message)"
            )
        }
    }
}

// MARK: - Transport

/// Narrow seam over `URLSession` so the checker can be tested without a network.
public protocol PrismDataLoading: Sendable {
    func data(for request: URLRequest) async throws -> (Data, HTTPURLResponse)
}

public struct PrismURLSessionDataLoader: PrismDataLoading {
    private let session: URLSession

    public init(session: URLSession = .shared) {
        self.session = session
    }

    public func data(for request: URLRequest) async throws -> (Data, HTTPURLResponse) {
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw URLError(.badServerResponse)
        }
        return (data, http)
    }
}

// MARK: - Service

/// Reads the latest public release of `YumDaniil/prism-agent` from the GitHub API.
///
/// The repository is public, so the request is anonymous: no token is read,
/// stored or attached. GitHub still requires a `User-Agent`.
struct PrismUpdateService {
    static let repositorySlug = "YumDaniil/prism-agent"
    static let latestReleaseURL = URL(
        string: "https://api.github.com/repos/YumDaniil/prism-agent/releases/latest"
    )!
    static let releasesPageURL = URL(
        string: "https://github.com/YumDaniil/prism-agent/releases"
    )!

    let endpoint: URL
    private let loader: any PrismDataLoading

    init(
        endpoint: URL = PrismUpdateService.latestReleaseURL,
        loader: any PrismDataLoading = PrismURLSessionDataLoader()
    ) {
        self.endpoint = endpoint
        self.loader = loader
    }

    /// Checks the latest release; network and payload problems become `.error`,
    /// never a thrown error, so callers can always render a state.
    func check(current: PrismVersionInfo) async -> PrismUpdateStatus {
        guard let currentVersion = PrismReleaseVersion(current.version) else {
            return .error(PrismUpdateFailure(
                kind: .unsupportedVersion,
                message: "the running version “\(current.version)” is not a dotted numeric version"
            ))
        }

        var request = URLRequest(url: endpoint, timeoutInterval: 15)
        request.httpMethod = "GET"
        request.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
        request.setValue("2022-11-28", forHTTPHeaderField: "X-GitHub-Api-Version")
        request.setValue("PrismAgent-macOS", forHTTPHeaderField: "User-Agent")

        let data: Data
        let response: HTTPURLResponse
        do {
            (data, response) = try await loader.data(for: request)
        } catch is CancellationError {
            return .error(PrismUpdateFailure(kind: .network, message: "the check was cancelled"))
        } catch {
            return .error(PrismUpdateFailure(
                kind: .network,
                message: (error as? URLError)?.localizedDescription ?? error.localizedDescription
            ))
        }

        // No published release yet is not a failure: there is nothing to install.
        if response.statusCode == 404 {
            return .upToDate
        }
        guard (200..<300).contains(response.statusCode) else {
            return .error(PrismUpdateFailure(
                kind: .http,
                message: "GitHub returned HTTP \(response.statusCode)",
                statusCode: response.statusCode
            ))
        }

        do {
            let release = try Self.decodeRelease(data)
            return Self.status(current: currentVersion, release: release)
        } catch let failure as PrismUpdateFailure {
            return .error(failure)
        } catch {
            return .error(PrismUpdateFailure(
                kind: .malformedResponse,
                message: error.localizedDescription
            ))
        }
    }

    /// Version comparison shared by the network path and the tests.
    static func status(
        current: PrismVersionInfo,
        release: PrismUpdateRelease
    ) -> PrismUpdateStatus {
        guard let currentVersion = PrismReleaseVersion(current.version) else {
            return .error(PrismUpdateFailure(
                kind: .unsupportedVersion,
                message: "the running version “\(current.version)” is not a dotted numeric version"
            ))
        }
        // A build-named release (`build-180`) has no marketing version to
        // compare. Compare the published build with `CFBundleVersion` instead:
        // the very same build is not an update, and reporting it as one put a
        // permanent "available" banner on top of an up-to-date app.
        if release.isBuildOnlyTag, let publishedBuild = release.buildNumber {
            guard let runningBuild = Int(current.build ?? "") else {
                // A build-named release without a local build cannot be proven
                // newer; showing a banner would be the same false positive.
                return .upToDate
            }
            return publishedBuild > runningBuild ? .available(release) : .upToDate
        }
        return status(current: currentVersion, release: release)
    }

    static func status(
        current: PrismReleaseVersion,
        release: PrismUpdateRelease
    ) -> PrismUpdateStatus {
        guard !release.isDraft else { return .upToDate }
        return release.version > current ? .available(release) : .upToDate
    }

    static func decodeRelease(_ data: Data) throws -> PrismUpdateRelease {
        let object: Any
        do {
            object = try JSONSerialization.jsonObject(with: data)
        } catch {
            throw PrismUpdateFailure(
                kind: .malformedResponse,
                message: "the release payload is not valid JSON"
            )
        }
        guard let dictionary = object as? [String: Any] else {
            throw PrismUpdateFailure(
                kind: .malformedResponse,
                message: "the release payload is not a JSON object"
            )
        }

        let tag = (dictionary["tag_name"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let name = (dictionary["name"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        // A tag like `build-180` is a build marker, not marketing version 180.
        // Prefer the dotted version in the release name ("Prism Agent 0.1.5.2
        // (build 180)") so an equal release is recognised as up to date.
        let tagIsBuildMarker = tag.lowercased().contains("build")
            && (PrismReleaseVersion(tag)?.components.count == 1)
        let tagVersion = tagIsBuildMarker ? nil : PrismReleaseVersion(tag)
        guard let version = tagVersion ?? PrismReleaseVersion(name) ?? PrismReleaseVersion(tag) else {
            throw PrismUpdateFailure(
                kind: .unsupportedVersion,
                message: "release tag “\(tag)” is not a dotted numeric version"
            )
        }

        let pageURL: URL
        if let raw = dictionary["html_url"] as? String, let parsed = URL(string: raw), parsed.scheme != nil {
            pageURL = parsed
        } else if let fallback = URL(string: "https://github.com/\(repositorySlug)/releases/tag/\(tag)") {
            pageURL = fallback
        } else {
            pageURL = releasesPageURL
        }

        return PrismUpdateRelease(
            tag: tag,
            name: name,
            version: version,
            pageURL: pageURL,
            notes: dictionary["body"] as? String,
            isPrerelease: dictionary["prerelease"] as? Bool ?? false,
            isDraft: dictionary["draft"] as? Bool ?? false,
            publishedAt: (dictionary["published_at"] as? String).flatMap(Self.parseDate)
        )
    }

    private static func parseDate(_ raw: String) -> Date? {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = formatter.date(from: raw) { return date }
        formatter.formatOptions = [.withInternetDateTime]
        return formatter.date(from: raw)
    }
}

// MARK: - Controller

/// Observable state for the version sheet. The check is started explicitly by
/// the user (or at launch) and never blocks the rest of the app.
@MainActor
final class PrismUpdateController: ObservableObject {
    @Published private(set) var status: PrismUpdateStatus?
    @Published private(set) var isChecking = false
    @Published private(set) var lastCheckedAt: Date?

    private let service: PrismUpdateService
    private let currentVersion: () -> PrismVersionInfo
    private let now: () -> Date

    init(
        service: PrismUpdateService = PrismUpdateService(),
        currentVersion: @escaping () -> PrismVersionInfo = { PrismVersionInfo.current },
        now: @escaping () -> Date = { Date() }
    ) {
        self.service = service
        self.currentVersion = currentVersion
        self.now = now
    }

    @discardableResult
    func checkForUpdates() async -> PrismUpdateStatus {
        if isChecking, let status { return status }
        isChecking = true
        defer { isChecking = false }
        let result = await service.check(current: currentVersion())
        status = result
        lastCheckedAt = now()
        return result
    }

    /// Message for the sheet; while the first check is still running it reports
    /// the neutral “checking” copy instead of an empty line.
    func message(in language: AppLanguage) -> String {
        guard let status else {
            return language.localized(
                russian: "Проверяем обновления…",
                english: "Checking for updates…"
            )
        }
        return status.message(in: language)
    }
}
