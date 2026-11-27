import Foundation

/// One rule for the folder the desktop hands to Core as a workspace.
///
/// The product now works against the whole disk by default: Core accepts the
/// filesystem root `/`, so it is a valid workspace instead of an artifact that
/// used to trigger the "choose a folder" strip. A picked folder is still
/// accepted when it exists and is a directory.
enum PrismWorkspaceFolderPolicy {
    /// The workspace sent when the user has not picked a narrower folder.
    static let defaultWorkspaceURL = URL(fileURLWithPath: "/", isDirectory: true)

    static func isUsable(_ url: URL?) -> Bool {
        guard let url else { return false }
        let standardized = url.standardizedFileURL
        guard !standardized.path.isEmpty else { return false }
        var isDirectory: ObjCBool = false
        guard FileManager.default.fileExists(atPath: standardized.path, isDirectory: &isDirectory),
              isDirectory.boolValue else { return false }
        return true
    }
}
