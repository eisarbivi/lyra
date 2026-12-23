import AppKit
import Foundation
import QuartzCore
import WebKit

if CommandLine.arguments.contains("--check") {
    print("OK")
    exit(0)
}

final class HologramWindow: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { true }

    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect {
        frameRect
    }
}

final class FlippedRootView: NSView {
    override var isFlipped: Bool { true }
}

final class LyraDesktopDelegate: NSObject,
    NSApplicationDelegate,
    NSWindowDelegate,
    WKNavigationDelegate,
    WKUIDelegate,
    WKScriptMessageHandler
{
    private var window: HologramWindow!
    private var rootView: FlippedRootView!
    private var acrylicView: NSVisualEffectView!
    private var webView: WKWebView!
    private var serverProcess: Process?

    private var currentMode: String = "expanded"
    private var dockSide: String = "right"
    private var expandedOrigin: NSPoint?
    private var orbAnchorCenter: NSPoint?
    private var currentBubbleHeight: CGFloat = 176.0
    private var isProgrammaticMove: Bool = false

    private let expandedSize = NSSize(width: 540, height: 580)
    private let orbSize: CGFloat = 92.0
    private let bubbleTotalWidth: CGFloat = 440.0
    private let bubblePanelWidth: CGFloat = 320.0
    private let edgeMargin: CGFloat = 16.0

    func applicationDidFinishLaunching(_ notification: Notification) {
        ProcessInfo.processInfo.disableAutomaticTermination("Lyra companion active")
        ProcessInfo.processInfo.disableSuddenTermination()
        NSApp.appearance = NSAppearance(named: .darkAqua)
        buildMenuBar()
        createWindow()

        DispatchQueue.global(qos: .userInitiated).async {
            self.startBackendAndLoad()
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        false
    }

    func windowWillClose(_ notification: Notification) {
        if (notification.object as? NSWindow) === self.window {
            NSApp.terminate(nil)
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let proc = serverProcess, proc.isRunning {
            proc.terminate()
        }
    }

    private func buildMenuBar() {
        let mainMenu = NSMenu()

        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        appMenu.addItem(
            withTitle: "Hide Lyra",
            action: #selector(NSApplication.hide(_:)),
            keyEquivalent: "h"
        )
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(
            withTitle: "Quit Lyra",
            action: #selector(NSApplication.terminate(_:)),
            keyEquivalent: "q"
        )
        appMenuItem.submenu = appMenu

        let editMenuItem = NSMenuItem()
        mainMenu.addItem(editMenuItem)
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "Redo", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(
            withTitle: "Select All",
            action: #selector(NSText.selectAll(_:)),
            keyEquivalent: "a"
        )
        editMenuItem.submenu = editMenu

        let windowMenuItem = NSMenuItem()
        mainMenu.addItem(windowMenuItem)
        let windowMenu = NSMenu(title: "Window")
        windowMenu.addItem(
            withTitle: "Minimize",
            action: #selector(NSWindow.miniaturize(_:)),
            keyEquivalent: "m"
        )
        windowMenu.addItem(
            withTitle: "Close",
            action: #selector(NSWindow.performClose(_:)),
            keyEquivalent: "w"
        )
        windowMenuItem.submenu = windowMenu

        NSApp.mainMenu = mainMenu
    }

    private func activeScreen() -> NSScreen {
        window?.screen ?? NSScreen.main ?? NSScreen.screens[0]
    }

    private func defaultOrbCenter(on screen: NSScreen) -> NSPoint {
        let vf = screen.visibleFrame
        return NSPoint(
            x: vf.maxX - (orbSize / 2.0) - edgeMargin,
            y: vf.midY
        )
    }

    private func clamp(_ val: CGFloat, _ minVal: CGFloat, _ maxVal: CGFloat) -> CGFloat {
        max(minVal, min(val, maxVal))
    }

    private func roundedMaskImage(cornerRadius: CGFloat) -> NSImage {
        let edge = cornerRadius * 2.0 + 2.0
        let size = NSSize(width: edge, height: edge)
        let image = NSImage(size: size, flipped: false) { rect in
            NSColor.black.setFill()
            NSBezierPath(roundedRect: rect, xRadius: cornerRadius, yRadius: cornerRadius).fill()
            return true
        }
        image.capInsets = NSEdgeInsets(
            top: cornerRadius,
            left: cornerRadius,
            bottom: cornerRadius,
            right: cornerRadius
        )
        image.resizingMode = .stretch
        return image
    }

    private func createWindow() {
        let rect = NSRect(x: 0, y: 0, width: expandedSize.width, height: expandedSize.height)
        window = HologramWindow(
            contentRect: rect,
            styleMask: [.borderless, .resizable, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        window.delegate = self
        window.title = "Lyra"
        window.isReleasedWhenClosed = false
        window.level = .floating
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        window.hidesOnDeactivate = false
        window.isFloatingPanel = true
        window.becomesKeyOnlyIfNeeded = false
        window.isOpaque = false
        window.backgroundColor = .clear
        window.hasShadow = false
        window.isMovable = true
        window.isMovableByWindowBackground = true
        window.ignoresMouseEvents = false
        window.minSize = NSSize(width: orbSize, height: orbSize)
        window.center()

        rootView = FlippedRootView(frame: rect)
        rootView.wantsLayer = true
        rootView.layer?.backgroundColor = NSColor.clear.cgColor
        rootView.autoresizingMask = [.width, .height]

        acrylicView = NSVisualEffectView(frame: rootView.bounds)
        acrylicView.material = .hudWindow
        acrylicView.blendingMode = .behindWindow
        acrylicView.state = .active
        acrylicView.maskImage = roundedMaskImage(cornerRadius: 24.0)
        acrylicView.wantsLayer = true
        acrylicView.layer?.cornerRadius = 24.0
        acrylicView.layer?.masksToBounds = true
        acrylicView.layer?.borderWidth = 1.0
        acrylicView.layer?.borderColor = NSColor(
            red: 0.78,
            green: 0.45,
            blue: 0.98,
            alpha: 0.24
        ).cgColor

        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "lyraWindow")
        config.preferences.setValue(true, forKey: "developerExtrasEnabled")

        webView = WKWebView(frame: rootView.bounds, configuration: config)
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.setValue(false, forKey: "drawsBackground")
        webView.wantsLayer = true
        webView.layer?.backgroundColor = NSColor.clear.cgColor
        webView.layer?.cornerRadius = 24.0
        webView.layer?.masksToBounds = true
        webView.autoresizingMask = [.width, .height]

        rootView.addSubview(acrylicView)
        rootView.addSubview(webView)
        window.contentView = rootView

        let screen = activeScreen()
        orbAnchorCenter = defaultOrbCenter(on: screen)
        expandedOrigin = window.frame.origin

        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func windowDidMove(_ notification: Notification) {
        guard !isProgrammaticMove else { return }
        let vf = activeScreen().visibleFrame
        let f = window.frame

        if currentMode == "expanded" {
            expandedOrigin = f.origin
            return
        }

        if currentMode == "orb" {
            let center = NSPoint(x: f.midX, y: f.midY)
            orbAnchorCenter = center
            updateDockSide(for: center, in: vf)
        } else if currentMode == "bubble" {
            let orbCenterX = (dockSide == "right") ? (f.maxX - 54.0) : (f.minX + 54.0)
            let center = NSPoint(x: orbCenterX, y: f.midY)
            orbAnchorCenter = center
            updateDockSide(for: center, in: vf)
        }
    }

    private func updateDockSide(for center: NSPoint, in vf: NSRect) {
        let newSide = center.x >= vf.midX ? "right" : "left"
        if newSide != dockSide {
            dockSide = newSide
            webView.evaluateJavaScript("window.__lyraSetDockSide?.('\(newSide)')")
            if currentMode == "bubble" {
                let h = window.frame.height
                let x = (newSide == "right") ? CGFloat(8.0) : (bubbleTotalWidth - bubblePanelWidth - 8.0)
                acrylicView.frame = NSRect(x: x, y: 8, width: bubblePanelWidth, height: max(40, h - 16))
            }
        }
    }

    private func transitionToMode(
        _ mode: String,
        bubbleHeight: CGFloat? = nil,
        activate: Bool = false
    ) {
        let screen = activeScreen()
        let vf = screen.visibleFrame
        let prevMode = currentMode

        if prevMode == "expanded" && mode != "expanded" {
            expandedOrigin = window.frame.origin
        }

        if orbAnchorCenter == nil {
            orbAnchorCenter = defaultOrbCenter(on: screen)
        }
        let anchor = orbAnchorCenter!
        dockSide = anchor.x >= vf.midX ? "right" : "left"

        if let bh = bubbleHeight {
            currentBubbleHeight = clamp(bh, 132.0, min(320.0, vf.height - 32.0))
        }

        var targetFrame: NSRect
        var targetAcrylicFrame: NSRect
        var targetRadius: CGFloat
        var targetAlpha: CGFloat

        switch mode {
        case "orb":
            let x = clamp(anchor.x - orbSize / 2.0, vf.minX + 8.0, vf.maxX - orbSize - 8.0)
            let y = clamp(anchor.y - orbSize / 2.0, vf.minY + 8.0, vf.maxY - orbSize - 8.0)
            targetFrame = NSRect(x: x, y: y, width: orbSize, height: orbSize)
            targetAcrylicFrame = NSRect(x: 0, y: 0, width: orbSize, height: orbSize)
            targetRadius = orbSize / 2.0
            targetAlpha = 0.0
            window.minSize = NSSize(width: orbSize, height: orbSize)
            window.hasShadow = false
            window.becomesKeyOnlyIfNeeded = true

        case "bubble":
            let h = clamp(currentBubbleHeight, 132.0, min(320.0, vf.height - 32.0))
            let y = clamp(anchor.y - h / 2.0, vf.minY + 12.0, vf.maxY - h - 12.0)
            let rawX: CGFloat
            let panelX: CGFloat
            if dockSide == "right" {
                rawX = anchor.x - (bubbleTotalWidth - 54.0)
                panelX = 8.0
            } else {
                rawX = anchor.x - 54.0
                panelX = 112.0
            }
            let x = clamp(rawX, vf.minX + 12.0, vf.maxX - bubbleTotalWidth - 12.0)
            targetFrame = NSRect(x: x, y: y, width: bubbleTotalWidth, height: h)
            targetAcrylicFrame = NSRect(x: panelX, y: 8.0, width: bubblePanelWidth, height: h - 16.0)
            targetRadius = 20.0
            targetAlpha = 1.0
            window.minSize = NSSize(width: bubbleTotalWidth, height: 120.0)
            window.hasShadow = false
            window.becomesKeyOnlyIfNeeded = !activate

        default: // "expanded"
            let w = expandedSize.width
            let h = expandedSize.height
            let defaultOrigin = NSPoint(
                x: vf.midX - w / 2.0,
                y: vf.midY - h / 2.0
            )
            let origin = expandedOrigin ?? defaultOrigin
            let x = clamp(origin.x, vf.minX + 12.0, vf.maxX - w - 12.0)
            let y = clamp(origin.y, vf.minY + 12.0, vf.maxY - h - 12.0)
            targetFrame = NSRect(x: x, y: y, width: w, height: h)
            targetAcrylicFrame = NSRect(x: 0, y: 0, width: w, height: h)
            targetRadius = 24.0
            targetAlpha = 1.0
            window.minSize = NSSize(width: 400.0, height: 420.0)
            window.hasShadow = false
            window.becomesKeyOnlyIfNeeded = false
        }

        currentMode = mode
        webView.evaluateJavaScript("window.__lyraSetDockSide?.('\(dockSide)')")

        if targetAlpha > 0.0 {
            acrylicView.isHidden = false
        }
        acrylicView.maskImage = roundedMaskImage(cornerRadius: targetRadius)
        acrylicView.layer?.cornerRadius = targetRadius
        webView.layer?.cornerRadius = (mode == "expanded") ? targetRadius : 0.0
        webView.layer?.masksToBounds = (mode == "expanded")

        isProgrammaticMove = true
        let duration: TimeInterval = (prevMode == mode) ? 0.22 : 0.40

        NSAnimationContext.runAnimationGroup({ ctx in
            ctx.duration = duration
            ctx.timingFunction = CAMediaTimingFunction(controlPoints: 0.22, 1.0, 0.36, 1.0)
            self.window.animator().setFrame(targetFrame, display: true)
            self.acrylicView.animator().frame = targetAcrylicFrame
            self.acrylicView.animator().alphaValue = targetAlpha
        }, completionHandler: {
            DispatchQueue.main.async {
                if self.currentMode == "orb" {
                    self.acrylicView.isHidden = true
                }
                self.isProgrammaticMove = false
            }
        })

        if activate {
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        } else {
            window.orderFrontRegardless()
        }
    }

    func userContentController(
        _ userContentController: WKUserContentController,
        didReceive message: WKScriptMessage
    ) {
        guard let body = message.body as? [String: Any],
              let action = body["action"] as? String
        else { return }

        DispatchQueue.main.async {
            switch action {
            case "startDrag":
                if let event = NSApp.currentEvent,
                   event.type == .leftMouseDown || event.type == .leftMouseDragged {
                    self.window.performDrag(with: event)
                }
            case "setMode":
                let mode = (body["mode"] as? String) ?? "expanded"
                let heightNum = body["bubbleHeight"] as? NSNumber
                let bh = heightNum.map { CGFloat($0.doubleValue) }
                let activate = (body["activate"] as? Bool) ?? (mode == "expanded")
                self.transitionToMode(mode, bubbleHeight: bh, activate: activate)
            case "resizeBubble":
                guard self.currentMode == "bubble",
                      let heightNum = body["height"] as? NSNumber
                else { return }
                self.transitionToMode("bubble", bubbleHeight: CGFloat(heightNum.doubleValue), activate: false)
            case "focusForInput":
                self.window.becomesKeyOnlyIfNeeded = false
                self.window.makeKeyAndOrderFront(nil)
                NSApp.activate(ignoringOtherApps: true)
            case "close":
                NSApp.terminate(nil)
            case "minimize":
                self.window.miniaturize(nil)
            default:
                break
            }
        }
    }

    private func resolvePythonExecutable() -> String {
        if let envPy = ProcessInfo.processInfo.environment["LYRA_PYTHON"],
           FileManager.default.isExecutableFile(atPath: envPy) {
            return envPy
        }
        let home = NSHomeDirectory()
        let candidates = [
            "\(home)/lyra/.venv/bin/python",
            "\(home)/.local/bin/python3",
            "/opt/homebrew/bin/python3",
            "/usr/bin/python3",
        ]
        for candidate in candidates {
            if FileManager.default.isExecutableFile(atPath: candidate) {
                return candidate
            }
        }
        return "/usr/bin/python3"
    }

    private func startBackendAndLoad() {
        let py = resolvePythonExecutable()
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: py)

        var backendArgs = ["-m", "lyra.desktop_server", "--port", "0"]
        for arg in CommandLine.arguments.dropFirst() {
            if arg == "--mute" || arg == "--no-overlay" {
                backendArgs.append(arg)
            }
        }
        proc.arguments = backendArgs

        var env = ProcessInfo.processInfo.environment
        let home = NSHomeDirectory()
        let extraPath = "\(home)/.local/bin:/opt/homebrew/bin:/usr/local/bin"
        env["PATH"] = extraPath + ":" + (env["PATH"] ?? "/usr/bin:/bin")
        proc.environment = env

        let stdoutPipe = Pipe()
        let stderrPipe = Pipe()
        proc.standardOutput = stdoutPipe
        proc.standardError = stderrPipe

        let errLock = NSLock()
        var errBuffer = Data()
        stderrPipe.fileHandleForReading.readabilityHandler = { fh in
            let chunk = fh.availableData
            guard !chunk.isEmpty else { return }
            errLock.lock()
            if errBuffer.count < 16384 {
                errBuffer.append(chunk)
            }
            errLock.unlock()
        }

        do {
            try proc.run()
        } catch {
            DispatchQueue.main.async {
                self.showStartupError("Failed to start Lyra backend: \(error.localizedDescription)")
            }
            return
        }

        self.serverProcess = proc
        let handle = stdoutPipe.fileHandleForReading
        var buffer = Data()
        let deadline = Date().addingTimeInterval(15.0)

        while Date() < deadline {
            let chunk = handle.availableData
            if chunk.isEmpty {
                if !proc.isRunning {
                    break
                }
                Thread.sleep(forTimeInterval: 0.03)
                continue
            }
            buffer.append(chunk)
            if let text = String(data: buffer, encoding: .utf8) {
                for line in text.components(separatedBy: .newlines) {
                    if line.hasPrefix("LYRA_READY ") {
                        let parts = line.split(separator: " ")
                        if parts.count >= 3 {
                            let port = String(parts[1])
                            let token = String(parts[2])
                            let urlString = "http://127.0.0.1:\(port)/?token=\(token)"
                            if let url = URL(string: urlString) {
                                handle.readabilityHandler = { _ in }
                                DispatchQueue.main.async {
                                    self.webView.load(URLRequest(url: url))
                                }
                            }
                            return
                        }
                    }
                }
            }
        }

        errLock.lock()
        let errText = String(data: errBuffer, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines)
        errLock.unlock()
        let finalMessage = (errText?.isEmpty == false) ? errText! : "Timed out waiting for backend."
        DispatchQueue.main.async {
            self.showStartupError(finalMessage)
        }
    }

    private func showStartupError(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "Lyra could not start"
        alert.informativeText = message
        alert.alertStyle = .critical
        alert.runModal()
        NSApp.terminate(nil)
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        if let url = navigationAction.request.url,
           let host = url.host,
           host != "127.0.0.1",
           host != "localhost" {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = LyraDesktopDelegate()
app.delegate = delegate
app.run()
