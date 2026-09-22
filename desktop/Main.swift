import Cocoa
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate, NSWindowDelegate {
    lazy var mediaBrowser = MediaBrowser(owner: self)
    var window: NSWindow!
    var web: WKWebView!
    var service: Process?
    var origin: URL?
    var terminating = false
    var outputBuffer = Data()
    var importing = false
    let contents = Bundle.main.bundleURL.appendingPathComponent("Contents")
    let dataDirectory = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("LocalMediaGrabber")

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        let menu = NSMenu(); let appMenu = NSMenu(); let item = NSMenuItem()
        item.submenu = appMenu; menu.addItem(item)
        let importItem = NSMenuItem(title: "导入旧版历史…", action: #selector(importHistory), keyEquivalent: "")
        importItem.target = self; appMenu.addItem(importItem)
        let logsItem = NSMenuItem(title: "打开应用数据位置", action: #selector(revealData), keyEquivalent: "")
        logsItem.target = self; appMenu.addItem(logsItem)
        appMenu.addItem(withTitle: "退出视频下载", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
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
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1220, height: 820),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "视频下载"; window.minSize = NSSize(width: 880, height: 620)
        let container = NSView(frame: window.contentLayoutRect)
        container.wantsLayer = true
        web.frame = container.bounds; web.autoresizingMask = [.width, .height]
        container.addSubview(web); window.contentView = container
        window.delegate = self; window.center(); window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        web.loadHTMLString("<html><body style='font:18px -apple-system;background:#f6f8fc;padding:60px'>正在启动视频下载…</body></html>", baseURL: nil)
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

    @objc func importHistory() {
        guard !importing else { return }
        let panel = NSOpenPanel(); panel.canChooseDirectories = false
        panel.canChooseFiles = true; panel.allowsMultipleSelection = false
        panel.title = "导入旧版历史"; panel.prompt = "导入历史"
        panel.message = "选择旧项目 runtime/tasks.sqlite3。导入将停止当前任务；当前已有历史时拒绝覆盖。原媒体不会移动。"
        panel.beginSheetModal(for: window) { result in
            guard result == .OK, let source = panel.url else { return }
            self.importing = true
            let previous = self.service
            if previous?.isRunning == true { previous?.terminate() }
            DispatchQueue.global().async {
                previous?.waitUntilExit()
                let p = Process(); p.executableURL = self.contents.appendingPathComponent("MacOS/python3")
                p.arguments = ["-m", "media_grabber.desktop_runtime", "--import-history", source.path, "--data-dir", self.dataDirectory.path]
                p.environment = self.runtimeEnvironment(); p.currentDirectoryURL = self.dataDirectory
                let pipe = Pipe(); p.standardOutput = pipe; p.standardError = FileHandle.nullDevice
                var message = "无法启动历史导入。"
                do {
                    try p.run()
                    let data = pipe.fileHandleForReading.readDataToEndOfFile(); p.waitUntilExit()
                    message = String(data: data, encoding: .utf8) ?? message
                } catch { }
                let finalMessage = message
                DispatchQueue.main.async {
                    self.importing = false; self.outputBuffer = Data(); self.startService(); self.error(finalMessage)
                }
            }
        }
    }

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
                if self.importing { return }
                if self.terminating { NSApp.reply(toApplicationShouldTerminate: true) }
                else { self.error("本地服务停止（退出码 \(p.terminationStatus)）。请重新打开 App；详情见菜单“打开应用数据位置”中的 desktop.log。") }
            }
        }
        do { try proc.run() }
        catch { self.error("启动失败：App 内置运行环境不可用。请使用完整的“视频下载.app”。") }
    }

    func error(_ text: String) {
        let alert = NSAlert(); alert.messageText = "视频下载"; alert.informativeText = text
        alert.addButton(withTitle: "知道了"); alert.beginSheetModal(for: window)
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        if url.absoluteString == "about:blank" { decisionHandler(.allow); return }
        decisionHandler(url.scheme == "http" && url.host == "127.0.0.1" && url.port == origin?.port ? .allow : .cancel)
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, message.frameInfo.securityOrigin.host == "127.0.0.1",
              message.frameInfo.securityOrigin.port == origin?.port,
              let body = message.body as? [String: Any], let id = body["id"] as? String,
              let action = body["action"] as? String else { return }
        if action == "browserLayout" { mediaBrowser.place(body); return }
        if action == "browserNavigate", let url=body["url"] as? String { mediaBrowser.open(url); return }
        if action == "browserCommand", let command=body["command"] as? String { mediaBrowser.command(command); return }
        if action == "reveal", let path = body["path"] as? String {
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)]); respond(id, []); return
        }
        guard action == "files" || action == "folder" else { return }
        let panel = NSOpenPanel(); panel.canChooseDirectories = action == "folder"
        panel.canChooseFiles = action == "files"; panel.allowsMultipleSelection = action == "files"
        panel.canCreateDirectories = action == "folder"
        panel.prompt = action == "folder" ? "选择保存位置" : "添加文件"
        panel.beginSheetModal(for: window) { result in
            self.respond(id, result == .OK ? panel.urls.map { $0.path } : [])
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
        terminating = true; p.terminate()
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
