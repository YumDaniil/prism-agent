import SwiftUI

/// Sub-agent activity above the composer.
///
/// Collapsed it is a right-aligned chip: "3 субагента работают". A click expands
/// the same surface to the full workspace width and lists every running task on
/// the left with its elapsed time on the right. The centre is fed by the
/// execution layer's roster monitor, so the panel updates without polling from
/// the view.
struct PrismSubagentStatusBar: View {
    @ObservedObject var center: PrismSubagentActivityCenter
    let language: AppLanguage
    let accent: String

    @State private var isExpanded = false

    var body: some View {
        Group {
            if center.isActive {
                if isExpanded {
                    expandedPanel
                        .transition(.opacity.combined(with: .move(edge: .bottom)))
                } else {
                    collapsedChip
                        .transition(.opacity)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .trailing)
        .animation(.easeOut(duration: 0.16), value: center.activeCount)
        .animation(.easeOut(duration: 0.16), value: isExpanded)
        .onChange(of: center.isActive) { _, active in
            if !active { isExpanded = false }
        }
    }

    private var collapsedChip: some View {
        HStack(spacing: 0) {
            Spacer(minLength: 0)
            header
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .background(
                    Color(hex: accent).opacity(0.055),
                    in: RoundedRectangle(cornerRadius: 7, style: .continuous)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 7, style: .continuous)
                        .stroke(Color(hex: accent).opacity(0.18), lineWidth: 1)
                )
        }
        .accessibilityIdentifier("prism-subagent-panel")
    }

    private var expandedPanel: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Rectangle()
                .fill(Color.white.opacity(0.08))
                .frame(height: 1)
                .padding(.horizontal, 2)
            taskList
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 7)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            Color(hex: accent).opacity(0.075),
            in: RoundedRectangle(cornerRadius: 8, style: .continuous)
        )
        .overlay(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .stroke(Color(hex: accent).opacity(0.18), lineWidth: 1)
        )
        .accessibilityIdentifier("prism-subagent-panel")
    }

    private var header: some View {
        Button {
            isExpanded.toggle()
        } label: {
            HStack(spacing: 7) {
                if isExpanded {
                    Text(language.localized(russian: "СУБАГЕНТЫ", english: "SUBAGENTS"))
                        .prismFont(size: 8.5, weight: .bold)
                        .tracking(0.9)
                        .foregroundStyle(PrismColors.dim)
                    Spacer(minLength: 8)
                }

                Circle()
                    .fill(Color(hex: accent))
                    .prismFrame(width: 6, height: 6)

                Text(center.statusText(in: language) ?? "")
                    .prismFont(size: 9.5, weight: .medium)
                    .foregroundStyle(Color(hex: accent))
                    .lineLimit(1)

                Image(systemName: isExpanded ? "chevron.down" : "chevron.up")
                    .prismFont(size: 8, weight: .semibold)
                    .foregroundStyle(PrismColors.dim)
            }
            .contentShape(Rectangle())
        }
        .prismButtonStyle(.plain)
        .help(isExpanded
              ? language.localized(russian: "Свернуть задачи субагентов", english: "Collapse subagent tasks")
              : language.localized(russian: "Показать задачи субагентов", english: "Show subagent tasks"))
        .accessibilityIdentifier("prism-subagent-indicator")
        .accessibilityLabel(center.statusText(in: language) ?? "")
    }

    private var taskList: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            VStack(spacing: 0) {
                ForEach(center.tasks) { task in
                    HStack(alignment: .firstTextBaseline, spacing: 12) {
                        Text(task.label)
                            .prismFont(size: 10)
                            .foregroundStyle(PrismColors.text)
                            .lineLimit(2)
                            .multilineTextAlignment(.leading)
                            .textSelection(.enabled)
                        Spacer(minLength: 12)
                        Text(PrismSubagentDuration.text(task.elapsed(at: context.date)))
                            .prismFont(size: 9, design: .monospaced)
                            .monospacedDigit()
                            .foregroundStyle(PrismColors.muted)
                    }
                    .padding(.vertical, 5)
                    .accessibilityElement(children: .combine)
                    .accessibilityIdentifier("prism-subagent-task-\(task.id)")
                    if task.id != center.tasks.last?.id {
                        Rectangle()
                            .fill(Color.white.opacity(0.05))
                            .frame(height: 1)
                    }
                }
            }
            .padding(.top, 3)
        }
    }
}
