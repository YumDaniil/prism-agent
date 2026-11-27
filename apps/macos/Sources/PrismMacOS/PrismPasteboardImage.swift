import AppKit
import Foundation
import UniformTypeIdentifiers

enum PrismPastedImageError: Error, Equatable {
    case noImageOnPasteboard
    case couldNotEncode
}

/// Reads an image from the clipboard and turns it into a normal attachment file.
///
/// The composer attaches files by URL, so a pasted bitmap is written to a small
/// per-user cache folder first. The PNG is always re-encoded from `NSImage`, which
/// accepts TIFF screenshots, HEIC copies and raw bitmap flavours alike.
enum PrismPasteboardImage {
    static let folderName = "PrismPastedImages"

    static let pasteboardTypes: [UTType] = [.png, .tiff, .jpeg, .gif, .webP]

    @MainActor
    static func pngData(from pasteboard: NSPasteboard = .general) -> Data? {
        if let data = pasteboard.data(forType: .png) {
            return data
        }
        // Screenshots and copied previews arrive as TIFF; `NSImage` covers both
        // the compressed and the raw bitmap flavours.
        if let data = pasteboard.data(forType: .tiff) {
            if let image = NSImage(data: data), let png = pngData(from: image) {
                return png
            }
            if let representation = NSBitmapImageRep(data: data),
               let png = representation.representation(using: .png, properties: [:]) {
                return png
            }
        }
        // JPEG has no pasteboard type of its own; the UTType identifier is the
        // type other apps actually publish.
        if let data = pasteboard.data(forType: NSPasteboard.PasteboardType(UTType.jpeg.identifier)),
           let image = NSImage(data: data),
           let png = pngData(from: image) {
            return png
        }
        let classes: [AnyClass] = [NSImage.self]
        if let objects = pasteboard.readObjects(forClasses: classes, options: nil),
           let image = objects.first as? NSImage,
           let png = pngData(from: image) {
            return png
        }
        // Last resort: any image-conforming type a browser or a screenshot tool
        // published without a TIFF/PNG flavour.
        if let type = pasteboard.availableType(from: pasteboardTypes.map { NSPasteboard.PasteboardType($0.identifier) }),
           let data = pasteboard.data(forType: type),
           let image = NSImage(data: data),
           let png = pngData(from: image) {
            return png
        }
        return nil
    }

    @MainActor
    static func pngData(from image: NSImage) -> Data? {
        guard let tiff = image.tiffRepresentation,
              let representation = NSBitmapImageRep(data: tiff) else { return nil }
        return representation.representation(using: .png, properties: [:])
    }

    @MainActor
    static func hasImage(_ pasteboard: NSPasteboard = .general) -> Bool {
        pasteboard.canReadItem(withDataConformingToTypes: pasteboardTypes.map(\.identifier))
    }

    /// Resolves the item providers SwiftUI hands to `onPasteCommand`, falling
    /// back to the general pasteboard when the providers carry no bitmap.
    @MainActor
    static func readData(from providers: [NSItemProvider] = []) async -> Data? {
        for provider in providers {
            for type in pasteboardTypes {
                guard provider.hasItemConformingToTypeIdentifier(type.identifier) else { continue }
                if let data = await loadData(from: provider, typeIdentifier: type.identifier) {
                    if type == .png { return data }
                    if let image = NSImage(data: data), let png = pngData(from: image) {
                        return png
                    }
                }
            }
        }
        return pngData()
    }

    /// The SDK exposes the data loader only with a completion handler on this
    /// toolchain, so bridge it to async here.
    private static func loadData(from provider: NSItemProvider, typeIdentifier: String) async -> Data? {
        await withCheckedContinuation { continuation in
            provider.loadDataRepresentation(forTypeIdentifier: typeIdentifier) { data, _ in
                continuation.resume(returning: data)
            }
        }
    }

    static func directory(fileManager: FileManager = .default) throws -> URL {
        let url = fileManager.temporaryDirectory
            .appendingPathComponent(folderName, isDirectory: true)
        try fileManager.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    static func fileName(now: Date = Date(), suffix: String = "") -> String {
        "pasted-\(fileNameFormatter.string(from: now))\(suffix).png"
    }

    /// Writes the PNG into the paste cache and returns the attachment URL.
    static func write(
        _ data: Data,
        in directory: URL? = nil,
        now: Date = Date(),
        suffix: String = "",
        fileManager: FileManager = .default
    ) throws -> URL {
        let targetDirectory: URL
        if let directory {
            targetDirectory = directory
            try fileManager.createDirectory(at: directory, withIntermediateDirectories: true)
        } else {
            targetDirectory = try Self.directory(fileManager: fileManager)
        }
        let url = targetDirectory.appendingPathComponent(fileName(now: now, suffix: suffix))
        try data.write(to: url, options: .atomic)
        return url
    }

    private static let fileNameFormatter: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyy-MM-dd-HHmmss"
        return formatter
    }()
}
