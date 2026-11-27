import SwiftUI

enum PrismBrand {
    static let displayName = "Prism Agent"
}

private struct PrismDiamondShape: Shape {
    func path(in rect: CGRect) -> Path {
        let inset = min(rect.width, rect.height) * 0.205
        var path = Path()
        path.move(to: CGPoint(x: rect.midX, y: rect.minY + inset))
        path.addLine(to: CGPoint(x: rect.maxX - inset, y: rect.midY))
        path.addLine(to: CGPoint(x: rect.midX, y: rect.maxY - inset))
        path.addLine(to: CGPoint(x: rect.minX + inset, y: rect.midY))
        path.closeSubpath()
        return path
    }
}

struct PrismLogoMark: View {
    let size: CGFloat
    let color: Color

    var body: some View {
        PrismDiamondShape()
            .stroke(
                color,
                style: StrokeStyle(lineWidth: max(size * 0.05, 1), lineCap: .butt, lineJoin: .miter)
            )
            .frame(width: size, height: size)
            .accessibilityLabel(PrismBrand.displayName)
    }
}
