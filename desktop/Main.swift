import Cocoa
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler, WKNavigationDelegate, NSWindowDelegate {
    var window: NSWindow!
    var web: WKWebView!
    var service: Process?
    var origin: URL?
    var terminating = false
    var outputBuffer = Data()
    var scopedProject: URL?
    let project = Bundle.main.bundleURL.deletingLastPathComponent()

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        let menu = NSMenu(); let appMenu = NSMenu(); let item = NSMenuItem()
        item.submenu = appMenu; menu.addItem(item)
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
        window.contentView = web; window.delegate = self; window.center(); window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        web.loadHTMLString("<html><body style='font:18px -apple-system;background:#f6f8fc;padding:60px'>正在启动视频下载…</body></html>", baseURL: nil)
        if let data = UserDefaults.standard.data(forKey: "projectBookmark") {
            var stale = false
            if let restored = try? URL(resolvingBookmarkData: data, options: [.withSecurityScope], relativeTo: nil, bookmarkDataIsStale: &stale),
               restored.standardizedFileURL == project.standardizedFileURL, restored.startAccessingSecurityScopedResource() {
                scopedProject = restored
                startService()
                return
            }
        }
        let panel = NSOpenPanel()
        panel.title = "首次打开本地项目"
        panel.message = "请选择当前项目文件夹，允许 App 读取本地运行环境。文件不会上传。"
        panel.directoryURL = project
        panel.canChooseDirectories = true; panel.canChooseFiles = false
        panel.prompt = "打开项目"
        panel.beginSheetModal(for: window) { result in
            if result == .OK, let selected = panel.url, selected.standardizedFileURL == self.project.standardizedFileURL {
                self.scopedProject = selected
                _ = selected.startAccessingSecurityScopedResource()
                if let data = try? selected.bookmarkData(options: [.withSecurityScope], includingResourceValuesForKeys: nil, relativeTo: nil) {
                    UserDefaults.standard.set(data, forKey: "projectBookmark")
                }
                self.startService()
            }
            else { self.error("需要选择视频下载项目文件夹才能启动。请重新打开 App。") }
        }
    }

    func startService() {
        let proc = Process(); service = proc
        proc.executableURL = URL(fileURLWithPath: "/bin/zsh")
        proc.arguments = ["-c", "exec \"$1\" -m media_grabber.app --desktop --port 0", "media-grabber", project.appendingPathComponent(".venv/bin/python").path]
        proc.currentDirectoryURL = project
        var env: [String: String] = ["LANG": "en_US.UTF-8", "HOME": NSHomeDirectory()]
        env["PATH"] = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        env["PYTHONUNBUFFERED"] = "1"
        proc.environment = env
        proc.standardInput = FileHandle.nullDevice
        let pipe = Pipe(); proc.standardOutput = pipe
        let logs = project.appendingPathComponent("runtime")
        try? FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
        let logPath = logs.appendingPathComponent("desktop.log").path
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
                else { self.error("本地服务停止（退出码 \(p.terminationStatus)）。请重新打开 App；详情见项目 runtime/desktop.log。") }
            }
        }
        do { try proc.run() }
        catch { self.error("启动失败：项目中的 Python 环境不可用。请按 README 重建本机环境。") }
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
let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
