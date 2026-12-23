import AppKit
import Foundation

guard CommandLine.arguments.count >= 2 else {
    fputs("Usage: make_icon <out_iconset_dir>\n", stderr)
    exit(1)
}

let outDir = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
try FileManager.default.createDirectory(at: outDir, withIntermediateDirectories: true)

func renderIcon(size: Int, to url: URL) throws {
    let s = CGFloat(size)
    let rep = NSBitmapImageRep(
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
    )!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)

    let rect = NSRect(x: 0, y: 0, width: s, height: s)
    let card = NSBezierPath(
        roundedRect: rect.insetBy(dx: s * 0.04, dy: s * 0.04),
        xRadius: s * 0.22,
        yRadius: s * 0.22
    )
    NSColor(red: 0.055, green: 0.035, blue: 0.094, alpha: 1.0).setFill()
    card.fill()

    let cx = s * 0.5
    let cy = s * 0.5
    let halo = NSGradient(colors: [
        NSColor(red: 0.66, green: 0.33, blue: 0.97, alpha: 0.50),
        NSColor(red: 0.93, green: 0.28, blue: 0.60, alpha: 0.20),
        NSColor(red: 0.055, green: 0.035, blue: 0.094, alpha: 0.0),
    ])!
    halo.draw(fromCenter: NSPoint(x: cx, y: cy), radius: 0, toCenter: NSPoint(x: cx, y: cy), radius: s * 0.43, options: [])

    let ringRect = NSRect(x: s * 0.17, y: s * 0.17, width: s * 0.66, height: s * 0.66)
    let ring = NSBezierPath(ovalIn: ringRect)
    ring.lineWidth = max(1.4, s * 0.026)
    NSColor(red: 0.96, green: 0.45, blue: 0.71, alpha: 0.88).setStroke()
    ring.stroke()

    let coreRect = NSRect(x: s * 0.34, y: s * 0.34, width: s * 0.32, height: s * 0.32)
    let core = NSGradient(colors: [
        NSColor(red: 0.99, green: 0.96, blue: 1.0, alpha: 0.98),
        NSColor(red: 0.66, green: 0.33, blue: 0.97, alpha: 0.74),
        NSColor(red: 0.93, green: 0.28, blue: 0.60, alpha: 0.18),
    ])!
    core.draw(in: NSBezierPath(ovalIn: coreRect), relativeCenterPosition: NSPoint(x: 0.0, y: 0.0))

    NSGraphicsContext.restoreGraphicsState()
    if let data = rep.representation(using: .png, properties: [:]) {
        try data.write(to: url)
    }
}

try renderIcon(size: 1024, to: outDir.appendingPathComponent("icon_512x512@2x.png"))
