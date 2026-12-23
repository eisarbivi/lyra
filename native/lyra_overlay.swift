import AppKit
import Foundation

if CommandLine.arguments.contains("--check") {
    print("OK")
    exit(0)
}

final class GlowBorderView: NSView {
    var mode: String = "control"

    override var isOpaque: Bool { false }

    override func draw(_ dirtyRect: NSRect) {
        NSColor.clear.set()
        dirtyRect.fill()

        let layers: [(NSColor, CGFloat, CGFloat)]
        if mode == "listen" {
            layers = [
                (NSColor(red: 0.39, green: 0.40, blue: 0.95, alpha: 0.42), 18.0, 26.0),
                (NSColor(red: 0.51, green: 0.55, blue: 0.97, alpha: 0.78), 8.0, 12.0),
                (NSColor(red: 0.78, green: 0.82, blue: 1.00, alpha: 0.96), 3.0, 0.0),
            ]
        } else {
            layers = [
                (NSColor(red: 0.58, green: 0.20, blue: 0.92, alpha: 0.48), 20.0, 28.0),
                (NSColor(red: 0.66, green: 0.33, blue: 0.97, alpha: 0.84), 9.0, 12.0),
                (NSColor(red: 0.91, green: 0.84, blue: 1.00, alpha: 0.98), 3.2, 0.0),
            ]
        }

        let insetRect = bounds.insetBy(dx: 5, dy: 5)
        for (color, width, blur) in layers {
            NSGraphicsContext.saveGraphicsState()
            if blur > 0 {
                let shadow = NSShadow()
                shadow.shadowColor = color.withAlphaComponent(0.95)
                shadow.shadowBlurRadius = blur
                shadow.shadowOffset = .zero
                shadow.set()
            }
            color.setStroke()
            let path = NSBezierPath(roundedRect: insetRect, xRadius: 16, yRadius: 16)
            path.lineWidth = width
            path.stroke()
            NSGraphicsContext.restoreGraphicsState()
        }
    }
}

final class OverlayDelegate: NSObject, NSApplicationDelegate {
    private var windows: [(NSWindow, GlowBorderView)] = []
    private var currentMode = "off"
    private var pulseTimer: Timer?
    private var phase: Double = 0.0

    func applicationDidFinishLaunching(_ notification: Notification) {
        rebuildWindows()
        NotificationCenter.default.addObserver(
            self,
            selector: #selector(screensChanged),
            name: NSApplication.didChangeScreenParametersNotification,
            object: nil
        )
        startStdinLoop()
        FileHandle.standardOutput.write(Data("READY\n".utf8))
        fflush(stdout)
    }

    @objc private func screensChanged() {
        rebuildWindows()
        setGlow(mode: currentMode)
    }

    private func rebuildWindows() {
        for (win, _) in windows {
            win.orderOut(nil)
        }
        windows.removeAll()

        for screen in NSScreen.screens {
            let win = NSWindow(
                contentRect: screen.frame,
                styleMask: [.borderless],
                backing: .buffered,
                defer: false
            )
            win.isOpaque = false
            win.backgroundColor = .clear
            win.hasShadow = false
            win.ignoresMouseEvents = true
            win.level = .screenSaver
            win.collectionBehavior = [
                .canJoinAllSpaces,
                .fullScreenAuxiliary,
                .stationary,
                .ignoresCycle,
            ]
            win.alphaValue = 0.0

            let view = GlowBorderView(frame: NSRect(origin: .zero, size: screen.frame.size))
            view.autoresizingMask = [.width, .height]
            win.contentView = view
            windows.append((win, view))
        }
    }

    private func setGlow(mode: String) {
        currentMode = mode
        if mode == "off" {
            pulseTimer?.invalidate()
            pulseTimer = nil
            for (win, _) in windows {
                win.alphaValue = 0.0
                win.orderOut(nil)
            }
            FileHandle.standardOutput.write(Data("GLOW_OFF\n".utf8))
            fflush(stdout)
            return
        }

        let paletteMode = (mode == "listen") ? "listen" : "control"
        for (win, view) in windows {
            view.mode = paletteMode
            view.needsDisplay = true
            win.alphaValue = 0.92
            win.orderFrontRegardless()
        }

        if pulseTimer == nil {
            phase = 0.0
            pulseTimer = Timer.scheduledTimer(withTimeInterval: 0.05, repeats: true) { [weak self] _ in
                guard let self = self, self.currentMode != "off" else { return }
                self.phase += 0.14
                let alpha = CGFloat(0.78 + 0.22 * sin(self.phase))
                for (win, _) in self.windows {
                    win.alphaValue = alpha
                }
            }
        }

        let ack = (paletteMode == "listen") ? "GLOW_LISTEN\n" : "GLOW_ON\n"
        FileHandle.standardOutput.write(Data(ack.utf8))
        fflush(stdout)
    }

    private func startStdinLoop() {
        DispatchQueue.global(qos: .userInitiated).async {
            while let line = readLine() {
                let cmd = line.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
                DispatchQueue.main.async {
                    if cmd == "quit" {
                        NSApp.terminate(nil)
                    } else if cmd == "glow off" {
                        self.setGlow(mode: "off")
                    } else if cmd == "glow listen" {
                        self.setGlow(mode: "listen")
                    } else if cmd == "glow control" || cmd == "glow on" {
                        self.setGlow(mode: "control")
                    }
                }
            }
            DispatchQueue.main.async {
                NSApp.terminate(nil)
            }
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = OverlayDelegate()
app.delegate = delegate
app.run()
