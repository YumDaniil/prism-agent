import Foundation
import SwiftUI

enum PrismTranscriptAttachmentPresentation {
    static func userMessage(
        text: String,
        attachmentPayloads: [ComposerAttachmentPayload]
    ) -> PrismTranscriptMessage {
        PrismTranscriptMessage(
            role: "user",
            text: text,
            attachmentNames: attachmentPayloads.map(\.filename)
        )
    }

    static func displayNames(from names: [String]) -> [String] {
        names.compactMap { name in
            let trimmedName = name.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmedName.isEmpty else { return nil }

            let basename = trimmedName
                .split(omittingEmptySubsequences: false) { $0 == "/" || $0 == "\\" }
                .last
                .map(String.init)?
                .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""

            guard !basename.isEmpty,
                  basename != ".",
                  basename != "..",
                  !basename.unicodeScalars.contains(where: {
                      CharacterSet.controlCharacters.contains($0) || CharacterSet.newlines.contains($0)
                  })
            else {
                return nil
            }

            return basename
        }
    }
}

struct PrismTranscriptAttachmentsView: View {
    let names: [String]

    private var displayNames: [String] {
        PrismTranscriptAttachmentPresentation.displayNames(from: names)
    }

    var body: some View {
        if !displayNames.isEmpty {
            HStack(alignment: .center, spacing: 6) {
                ForEach(Array(displayNames.enumerated()), id: \.offset) { _, name in
                    Label(name, systemImage: "paperclip")
                        .font(.caption)
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 4)
                        .background(Color.secondary.opacity(0.1), in: Capsule())
                        .help(name)
                }
            }
        }
    }
}
