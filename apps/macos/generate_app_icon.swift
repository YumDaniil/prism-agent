import AppKit
import CoreGraphics
import Foundation

private func renderIcon(size: Int, to url: URL) throws {
    guard let bitmap = NSBitmapImageRep(
        bitmapDataPlanes: nil,
        pixelsWide: size,
        pixelsHigh: size,
        bitsPerSample: 8,
        samplesPerPixel: 4,
        hasAlpha: true,
        isPlanar: false,
        colorSpaceName: .deviceRGB,
        bytesPerRow: 0,
        bitsPerPixel: 0
    ) else {
        throw NSError(domain: "PrismAgentIcon", code: 1)
    }
    bitmap.size = NSSize(width: size, height: size)
    guard let graphics = NSGraphicsContext(bitmapImageRep: bitmap) else {
        throw NSError(domain: "PrismAgentIcon", code: 2)
    }

    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = graphics
    graphics.imageInterpolation = .high
    let context = graphics.cgContext
    context.setAllowsAntialiasing(true)
    context.setShouldAntialias(true)

    let extent = CGFloat(size)
    let bounds = CGRect(x: 0, y: 0, width: extent, height: extent)
    let background = CGPath(
        roundedRect: bounds,
        cornerWidth: extent * 0.22,
        cornerHeight: extent * 0.22,
        transform: nil
    )
    context.addPath(background)
    context.setFillColor(CGColor(srgbRed: 0.055, green: 0.060, blue: 0.067, alpha: 1))
    context.fillPath()

    let mid = extent / 2
    let inset = extent * 0.205
    context.beginPath()
    context.move(to: CGPoint(x: mid, y: inset))
    context.addLine(to: CGPoint(x: extent - inset, y: mid))
    context.addLine(to: CGPoint(x: mid, y: extent - inset))
    context.addLine(to: CGPoint(x: inset, y: mid))
    context.closePath()
    context.setStrokeColor(CGColor(srgbRed: 0.84, green: 0.84, blue: 0.84, alpha: 1))
    context.setLineWidth(max(extent * 0.05, 1.25))
    context.setLineJoin(.miter)
    context.setLineCap(.butt)
    context.strokePath()
    context.flush()
    NSGraphicsContext.restoreGraphicsState()

    guard let png = bitmap.representation(using: .png, properties: [:]) else {
        throw NSError(domain: "PrismAgentIcon", code: 3)
    }
    try png.write(to: url)
}

func main() throws {
    guard CommandLine.arguments.count == 2 else {
        throw NSError(domain: "PrismAgentIcon", code: 4)
    }
    let iconset = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
    try FileManager.default.createDirectory(at: iconset, withIntermediateDirectories: true)
    let sizes: [(String, Int)] = [
        ("icon_16x16.png", 16),
        ("icon_16x16@2x.png", 32),
        ("icon_32x32.png", 32),
        ("icon_32x32@2x.png", 64),
        ("icon_128x128.png", 128),
        ("icon_128x128@2x.png", 256),
        ("icon_256x256.png", 256),
        ("icon_256x256@2x.png", 512),
        ("icon_512x512.png", 512),
        ("icon_512x512@2x.png", 1024)
    ]
    for (name, size) in sizes {
        try renderIcon(size: size, to: iconset.appendingPathComponent(name))
    }
}

try main()
