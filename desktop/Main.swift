import Cocoa
import WebKit
import AVFoundation
import CoreGraphics

/// Transparent native hit target; CSS spacing alone cannot make WKWebView draggable.
final class WindowDragRegion: NSView {
    static let height: CGFloat = 48
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var mouseDownCanMoveWindow: Bool { true }
    override func hitTest(_ point: NSPoint) -> NSView? {
        let local = convert(point, from: superview)
        // Keep the outer resize handles owned by NSWindow.
        guard local.x >= 4, local.x < bounds.width - 4,
              local.y >= 0, local.y < bounds.height - 4 else { return nil }
        return super.hitTest(point)
    }
    override func mouseDown(with event: NSEvent) {
        guard let window, !window.styleMask.contains(.fullScreen) else { return }
        if event.clickCount == 2 {
            switch UserDefaults.standard.string(forKey: "AppleActionOnDoubleClick") {
            case "Minimize": window.performMiniaturize(nil)
            case "None": break
            default: window.performZoom(nil)
            }
            return
        }
        window.performDrag(with: event)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate, NSWindowDelegate {
    lazy var mediaBrowser = MediaBrowser(owner: self)
    lazy var audioCapture: AudioCapture = {
        let capture = AudioCapture()
        capture.emit = { [weak self] event in
            guard let data = try? JSONSerialization.data(withJSONObject: event),
                  let json = String(data: data, encoding: .utf8) else { return }
            self?.web.evaluateJavaScript("window.dictationInput?.(\(json))", completionHandler: nil)
        }
        return capture
    }()
    var appName: String { Bundle.main.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String ?? "夜之主的工具箱" }
    var window: NSWindow!
    var desktopBackdrop: NSVisualEffectView?
    var appearanceValues: [String: Int] {
        let saved = UserDefaults.standard.dictionary(forKey: "appearance") ?? [:]
        return Dictionary(uniqueKeysWithValues: [("clarity", 70), ("darkness", 35), ("contrast", 70)].map {
            ($0.0, min(100, max(0, (saved[$0.0] as? NSNumber)?.intValue ?? $0.1)))
        })
    }

    var legionTheme: String { UserDefaults.standard.string(forKey: "legionTheme") == "iron-warriors" ? "iron-warriors" : "night-lords" }
    func applyTheme() {
        let icon = legionTheme == "night-lords" ? contents.appendingPathComponent("Resources/app/media_grabber/static/night-lords.png") : contents.appendingPathComponent("Resources/AppIcon.icns")
        if let image = NSImage(contentsOf: icon) { NSApp.applicationIconImage = image }
        applyAppearance()
    }
    func applyAppearance() {
        // Change only the backdrop, never the opacity of text or controls.
        let clarity = CGFloat(appearanceValues["clarity"] ?? 70)
        desktopBackdrop?.alphaValue = legionTheme == "night-lords" ? 0.92 - clarity * 0.004 : 1 - clarity * 0.008
    }
    var web: WKWebView!
    var service: Process?
    var origin: URL?
    var terminating = false
    var outputBuffer = Data()
    let contents = Bundle.main.bundleURL.appendingPathComponent("Contents")
    let dataDirectory = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("LocalMediaGrabber")

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        let menu = NSMenu(); let appMenu = NSMenu(); let item = NSMenuItem()
        item.submenu = appMenu; menu.addItem(item)
        let logsItem = NSMenuItem(title: "打开应用数据位置", action: #selector(revealData), keyEquivalent: "")
        logsItem.target = self; appMenu.addItem(logsItem)
        appMenu.addItem(withTitle: "退出\(appName)", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let edit = NSMenuItem(); let editMenu = NSMenu(title: "编辑"); edit.submenu = editMenu; menu.addItem(edit)
        editMenu.addItem(withTitle: "复制", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        NSApp.mainMenu = menu
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.add(self, name: "native")
        web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1220, height: 820),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered, defer: false)
        window.title = appName; window.titleVisibility = .hidden; window.minSize = NSSize(width: 880, height: 620)
        let container = NSView(frame: window.contentView!.bounds)
        container.wantsLayer = true
        web.frame = container.bounds; web.autoresizingMask = [.width, .height]
        // Native Liquid Glass supplies the material; the web layer supplies controls.
        window.appearance = NSAppearance(named: .darkAqua)
        window.isOpaque = false; window.backgroundColor = .clear
        // One continuous material behind both the native drag region and web controls.
        window.titlebarAppearsTransparent = true
        window.titlebarSeparatorStyle = .none
        web.underPageBackgroundColor = .clear
        web.setValue(false, forKey: "drawsBackground")
        // Sample the desktop behind the window, then let clear glass shape its edges.
        // Without a behind-window material clear glass samples an empty backing surface.
        let backdrop = NSVisualEffectView(frame: container.bounds)
        backdrop.autoresizingMask = [.width, .height]
        backdrop.material = .hudWindow
        backdrop.blendingMode = .behindWindow
        backdrop.state = .active
        desktopBackdrop = backdrop
        container.addSubview(backdrop)
        applyAppearance()
        if #available(macOS 26.0, *) {
            let glass = NSGlassEffectView(frame: container.bounds)
            glass.autoresizingMask = [.width, .height]
            glass.style = .clear; glass.cornerRadius = 14
            glass.tintColor = nil
            glass.contentView = web; container.addSubview(glass)
        } else {
            let material = NSVisualEffectView(frame: container.bounds)
            material.autoresizingMask = [.width, .height]
            material.material = .underWindowBackground
            material.blendingMode = .behindWindow; material.state = .active
            material.addSubview(web); container.addSubview(material)
        }
        // Above the web/glass layers, below the standard frame's window buttons.
        let dragRegion = WindowDragRegion(frame: NSRect(x: 0, y: container.bounds.height - WindowDragRegion.height,
                                                        width: container.bounds.width, height: WindowDragRegion.height))
        dragRegion.autoresizingMask = [.width, .minYMargin]
        container.addSubview(dragRegion)
        window.contentView = container
        applyTheme()
        window.delegate = self; window.center(); window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        web.loadHTMLString("<html><body style='font:18px -apple-system;background:transparent;color:#e8e8e4;padding:60px'>正在启动\(appName)…</body></html>", baseURL: nil)
        startService()
    }

    func runtimeEnvironment() -> [String: String] {
        return ["LANG": "en_US.UTF-8", "HOME": NSHomeDirectory(),
                "PATH": contents.appendingPathComponent("MacOS").path + ":/usr/bin:/bin:/usr/sbin:/sbin",
                "PYTHONHOME": contents.appendingPathComponent("Resources/python").path,
                "PYTHONPATH": contents.appendingPathComponent("Resources/app").path,
                "PYTHONNOUSERSITE": "1", "PYTHONSAFEPATH": "1",
                "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUNBUFFERED": "1"]
    }

    @objc func revealData() { NSWorkspace.shared.open(dataDirectory) }

    func startService() {
        let proc = Process(); service = proc
        proc.executableURL = contents.appendingPathComponent("MacOS/python3")
        proc.arguments = ["-m", "media_grabber.desktop_runtime", "--data-dir", dataDirectory.path]
        do { try FileManager.default.createDirectory(at: dataDirectory, withIntermediateDirectories: true) }
        catch { self.error("无法创建应用数据目录：\(dataDirectory.path)"); return }
        proc.currentDirectoryURL = dataDirectory
        proc.environment = runtimeEnvironment()
        proc.standardInput = FileHandle.nullDevice
        let pipe = Pipe(); proc.standardOutput = pipe
        let logPath = dataDirectory.appendingPathComponent("desktop.log").path
        FileManager.default.createFile(atPath: logPath, contents: nil)
        proc.standardError = FileHandle(forWritingAtPath: logPath)
        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil; return }
            DispatchQueue.main.async {
                guard let self = self else { return }
                self.outputBuffer.append(data)
                while let range = self.outputBuffer.range(of: Data([10])) {
                    let line = self.outputBuffer.subdata(in: 0..<range.lowerBound)
                    self.outputBuffer.removeSubrange(0..<range.upperBound)
                    if let text = String(data: line, encoding: .utf8), text.hasPrefix("APP_READY="),
                       let json = text.dropFirst(10).data(using: .utf8),
                       let values = try? JSONSerialization.jsonObject(with: json) as? [String: String],
                       let raw = values["url"], let url = URL(string: raw) {
                        self.origin = url
                        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self.web.load(URLRequest(url: url)) }
                    }
                }
            }
        }
        proc.terminationHandler = { [weak self] p in
            DispatchQueue.main.async {
                guard let self = self else { return }
                if self.terminating { NSApp.reply(toApplicationShouldTerminate: true) }
                else { self.error("本地服务停止（退出码 \(p.terminationStatus)）。请重新打开 App；详情见菜单“打开应用数据位置”中的 desktop.log。") }
            }
        }
        do { try proc.run() }
        catch { self.error("启动失败：App 内置运行环境不可用。请使用完整的“\(appName).app”。") }
    }

    func error(_ text: String) {
        let alert = NSAlert(); alert.messageText = appName; alert.informativeText = text
        alert.addButton(withTitle: "知道了"); alert.beginSheetModal(for: window)
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        if url.absoluteString == "about:blank" { decisionHandler(.allow); return }
        decisionHandler(url.scheme == "http" && url.host == "127.0.0.1" && url.port == origin?.port ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
                 initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
                 decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        let allowed = frame.isMainFrame && origin.host == "127.0.0.1" && origin.port == self.origin?.port && type == .microphone
        decisionHandler(allowed ? .grant : .deny)
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, message.frameInfo.securityOrigin.host == "127.0.0.1",
              message.frameInfo.securityOrigin.port == origin?.port,
              let body = message.body as? [String: Any], let id = body["id"] as? String,
              let action = body["action"] as? String else { return }
        if action == "browserLayout" { mediaBrowser.place(body); return }
        if action == "themeGet" || action == "themeSet" {
            if action == "themeSet", let theme = body["path"] as? String, ["night-lords", "iron-warriors"].contains(theme) {
                UserDefaults.standard.set(theme, forKey: "legionTheme")
                applyTheme()
            }
            respond(id, [legionTheme]); return
        }
        if action == "appearanceGet" || action == "appearanceSet" {
            if action == "appearanceSet", let raw = body["path"] as? String,
               let data = raw.data(using: .utf8),
               let values = try? JSONSerialization.jsonObject(with: data) as? [String: Int] {
                var settings = appearanceValues
                for key in ["clarity", "darkness", "contrast"] {
                    if let value = values[key] { settings[key] = min(100, max(0, value)) }
                }
                UserDefaults.standard.set(settings, forKey: "appearance")
                applyAppearance()
            }
            if let data = try? JSONSerialization.data(withJSONObject: appearanceValues),
               let text = String(data: data, encoding: .utf8) { respond(id, [text]) }
            return
        }
        if action == "browserNavigate", let url=body["url"] as? String { mediaBrowser.open(url); return }
        if action == "browserCommand", let command=body["command"] as? String { mediaBrowser.command(command); return }
        if action == "audioPermissions" {
            let microphone: String
            switch AVCaptureDevice.authorizationStatus(for: .audio) {
            case .authorized: microphone = "麦克风：已允许"
            case .notDetermined: microphone = "麦克风：尚未申请"
            case .denied: microphone = "麦克风：未允许"
            case .restricted: microphone = "麦克风：受系统限制"
            @unknown default: microphone = "麦克风：状态未知"
            }
            respond(id, [microphone, CGPreflightScreenCaptureAccess() ? "系统采集：当前进程已获授权" : "系统采集：当前进程未获授权；若设置已开启，请退出并重开 App"])
            return
        }
        if action == "audioPermissionSettings" {
            let pane = body["path"] as? String == "microphone" ? "Privacy_Microphone" : "Privacy_ScreenCapture"
            NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?" + pane)!)
            respond(id, []); return
        }
        if action == "audioInputStart", let raw = body["path"] as? String,
           let data = raw.data(using: .utf8), let config = try? JSONSerialization.jsonObject(with: data) as? [String: String],
           let mode = config["mode"], let session = config["session"] {
            Task { @MainActor in
                do { try await audioCapture.start(mode: mode, session: session); respond(id, ["ok"]) }
                catch { respond(id, ["error", error.localizedDescription]) }
            }
            return
        }
        if action == "audioInputStop" {
            Task { @MainActor in await audioCapture.stop(); respond(id, ["ok"]) }
            return
        }
        if action == "copy", let text = body["path"] as? String {
            NSPasteboard.general.clearContents(); NSPasteboard.general.setString(text, forType: .string)
            respond(id, []); return
        }
        if action == "reveal", let path = body["path"] as? String {
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)]); respond(id, []); return
        }
        guard action == "files" || action == "folder" else { return }
        let panel = NSOpenPanel(); panel.canChooseDirectories = action == "folder"
        panel.canChooseFiles = action == "files"; panel.allowsMultipleSelection = action == "files"
        panel.canCreateDirectories = action == "folder"
        panel.prompt = action == "folder" ? "选择保存位置" : "添加文件"
        panel.beginSheetModal(for: window) { result in
            guard result == .OK else { self.respond(id, []); return }
            if action == "folder", let url = panel.urls.first {
                var directory: ObjCBool = false
                guard FileManager.default.fileExists(atPath: url.path, isDirectory: &directory), directory.boolValue else {
                    self.respond(id, []); self.error("请选择保存文件夹，不能选择媒体文件。"); return
                }
            }
            self.respond(id, panel.urls.map { $0.path })
        }
    }

    func respond(_ id: String, _ values: [String]) {
        guard let data = try? JSONSerialization.data(withJSONObject: ["id": id, "paths": values]),
              let json = String(data: data, encoding: .utf8) else { return }
        web.evaluateJavaScript("window.nativeResult(\(json))", completionHandler: nil)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let p = service, p.isRunning else { return .terminateNow }
        terminating = true
        Task { @MainActor in await audioCapture.stop(); p.terminate() }
        // Python shutdown cancels only the worker groups it owns, and commits history.
        return .terminateLater
    }
}
@main
struct Launcher {
    static func main() {
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        app.run()
    }
}
