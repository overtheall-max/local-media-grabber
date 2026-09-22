import Cocoa
import WebKit
import Network

/// External websites are hosted separately from the trusted local controls.
final class MediaBrowser: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    weak var owner: AppDelegate?
    var view: WKWebView?
    var popupWindows: [NSWindow] = []
    var media: [String: [String: Any]] = [:]
    var layout: [String: Any] = [:]
    var fixtureOrigins: Set<String> = []
    var starting = false
    var generation = 0
    var observations: [NSKeyValueObservation] = []
    init(owner: AppDelegate) { self.owner = owner }

    func api(_ path: String, body: [String: Any], done: @escaping ([String: Any]?) -> Void) {
        guard let origin=owner?.origin, let parts=URLComponents(url:origin,resolvingAgainstBaseURL:false),
              let port=parts.port, let token=parts.fragment,
              let url=URL(string:"http://127.0.0.1:\(port)\(path)") else { done(nil); return }
        var request=URLRequest(url:url); request.httpMethod="POST"
        request.setValue("Bearer "+token,forHTTPHeaderField:"Authorization")
        request.setValue(token,forHTTPHeaderField:"X-CSRF-Token")
        request.setValue("http://127.0.0.1:\(port)",forHTTPHeaderField:"Origin")
        request.setValue("application/json",forHTTPHeaderField:"Content-Type")
        request.httpBody=try? JSONSerialization.data(withJSONObject:body)
        URLSession.shared.dataTask(with:request) { data,response,_ in
            let object = (response as? HTTPURLResponse)?.statusCode == 200 ? data.flatMap{try? JSONSerialization.jsonObject(with:$0) as? [String:Any]} : nil
            DispatchQueue.main.async { done(object) }
        }.resume()
    }

    func event(_ error: String? = nil) {
        var state: [String:Any] = ["url":view?.url?.absoluteString ?? "", "back":view?.canGoBack ?? false,
                                  "forward":view?.canGoForward ?? false, "loading":view?.isLoading ?? false,
                                  "open":view != nil, "observed":media.count]
        if let error=error { state["error"]=error }
        guard let data=try? JSONSerialization.data(withJSONObject:state), let json=String(data:data,encoding:.utf8) else{return}
        owner?.web.evaluateJavaScript("window.browserState && window.browserState(\(json))",completionHandler:nil)
    }

    func open(_ raw: String) {
        guard let url=URL(string:raw), ["http","https"].contains(url.scheme ?? ""), url.host != nil, url.user == nil, url.password == nil else {
            event("请输入完整的 HTTP(S) 网页网址。"); return
        }
        if let view=view { view.load(URLRequest(url:url)); return }
        guard !starting else{return}; starting=true
        let epoch=generation
        api("/api/sniff/native/start",body:[:]) { [weak self] config in
            guard let self=self, epoch==self.generation else{return}; self.starting=false
            guard let config=config, let server=config["server"] as? String, let endpoint=URL(string:server),
                  let port=endpoint.port, let username=config["username"] as? String, let password=config["password"] as? String else {
                self.event("浏览器启动失败，请重试。");return
            }
            self.fixtureOrigins=Set(config["fixture_origins"] as? [String] ?? [])
            let store=WKWebsiteDataStore.nonPersistent()
            var proxy=ProxyConfiguration(httpCONNECTProxy:.hostPort(host:"127.0.0.1",port:NWEndpoint.Port(rawValue:UInt16(port))!))
            proxy.allowFailover=false;proxy.matchDomains=[""];proxy.excludedDomains=[]
            proxy.applyCredential(username:username,password:password)
            store.proxyConfigurations=[proxy]
            let c=WKWebViewConfiguration();c.websiteDataStore=store
            c.preferences.javaScriptCanOpenWindowsAutomatically=true
            c.mediaTypesRequiringUserActionForPlayback=[]
            c.userContentController.add(self,name:"mediaObserved")
            let scriptURL=Bundle.main.resourceURL!.appendingPathComponent("MediaObserver.js")
            guard let script=try? String(contentsOf:scriptURL,encoding:.utf8) else {self.event("App 浏览器组件不完整，请重新安装完整 App。");return}
            c.userContentController.addUserScript(WKUserScript(source:script,injectionTime:.atDocumentStart,forMainFrameOnly:false))
            guard let rules=config["rules"] as? String else{self.event("浏览器网络规则缺失。");return}
            WKContentRuleListStore.default().compileContentRuleList(forIdentifier:"LocalMediaBrowserNetwork",encodedContentRuleList:rules) { [self] ruleList,error in
            guard epoch==self.generation else{return}
            guard let ruleList=ruleList,error==nil else{self.event("浏览器网络规则加载失败。");return}
            c.userContentController.add(ruleList)
            let browser=WKWebView(frame:NSRect(x:0,y:0,width:900,height:440),configuration:c);self.view=browser
            browser.wantsLayer=true
            browser.navigationDelegate=self;browser.uiDelegate=self;browser.allowsBackForwardNavigationGestures=true
            self.owner?.web.superview?.addSubview(browser,positioned:.above,relativeTo:self.owner?.web)
            self.observations=[browser.observe(\.url,options:[.new]){[weak self] _,_ in self?.event()},
                browser.observe(\.isLoading,options:[.new]){[weak self] _,_ in self?.event()}]
            self.place(self.layout);browser.window?.makeFirstResponder(browser)
            browser.load(URLRequest(url:url));self.event()
            }
        }
    }

    func place(_ data:[String:Any]) {
        layout=data
        guard let parent=owner?.web.superview, let view=view else{return}
        let visible=data["visible"] as? Bool ?? false
        view.isHidden = !visible
        guard visible else{return}
        let x=data["x"] as? Double ?? 0, y=data["y"] as? Double ?? 0
        let width=max(0,data["width"] as? Double ?? 0), height=max(0,data["height"] as? Double ?? 0)
        let bottom=parent.isFlipped ? y : Double(parent.bounds.height)-y-height
        view.frame=NSRect(x:x,y:bottom,width:width,height:height)
    }

    func command(_ action:String) {
        switch action {
        case "back":view?.goBack()
        case "forward":view?.goForward()
        case "reload":view?.reload()
        case "analyze": analyze()
        case "close": close()
        default:break
        }
    }

    func close() {
        generation+=1;starting=true
        observations.removeAll()
        view?.stopLoading();view?.configuration.userContentController.removeScriptMessageHandler(forName:"mediaObserved")
        view?.removeFromSuperview();view=nil
        popupWindows.forEach{$0.close()};popupWindows.removeAll();media.removeAll()
        api("/api/sniff/stop",body:[:]){[weak self] _ in self?.starting=false;self?.event()}
        event()
    }

    func userContentController(_ controller:WKUserContentController,didReceive message:WKScriptMessage) {
        guard message.name=="mediaObserved", let body=message.body as? [String:Any],
              let url=body["url"] as? String, url.utf8.count<=8192,
              let parsed=URL(string:url), ["http","https"].contains(parsed.scheme ?? ""),
              media[url] != nil || media.count<100 else{return}
        var item:[String:Any]=["url":url,"title":String((view?.title ?? "网页媒体").prefix(200)),
                              "mime":String((body["mime"] as? String ?? "").prefix(200)),
                              "referer":String((body["referer"] as? String ?? "").prefix(8192))]
        if let d=body["duration"] as? Double, d.isFinite && d>0 && d<=604800 {item["duration"]=d}
        var headers:[String:String]=[:]
        for (k,v) in body["headers"] as? [String:String] ?? [:] {
            if ["authorization","origin","referer"].contains(k.lowercased()) && v.utf8.count<=8192 {headers[k.lowercased()]=v}
        }
        item["headers"]=headers
        if let existing=media[url] {
            if item["duration"] == nil {item["duration"]=existing["duration"]}
            if (item["mime"] as? String)=="" {item["mime"]=existing["mime"]}
            if headers.isEmpty {item["headers"]=existing["headers"]}
        }
        media[url]=item;event()
    }

    func analyze() {
        guard let browser=view else {event("先打开目标网页，再分析视频或音频。");return}
        let epoch=generation
        browser.evaluateJavaScript("window.__localMediaScan && window.__localMediaScan()"){[weak self] _,_ in
            guard let self=self else{return}
            browser.configuration.websiteDataStore.httpCookieStore.getAllCookies { cookies in
                browser.evaluateJavaScript("navigator.userAgent") { agent,_ in
                    guard epoch==self.generation else{return}
                    let values=cookies.prefix(3000).map{["name":$0.name,"value":$0.value,"domain":$0.domain,"path":$0.path,
                                                       "secure":$0.isSecure,"expires":$0.expiresDate?.timeIntervalSince1970 ?? -1] as [String:Any]}
                    self.api("/api/sniff/native/analyze",body:["entries":Array(self.media.values),"cookies":values,"user_agent":agent as? String ?? ""]) { result in
                        self.event(result == nil ? "分析失败，请稍后重试。" : nil)
                        self.owner?.web.evaluateJavaScript("window.browserAnalyzed && window.browserAnalyzed(\(result != nil))",completionHandler:nil)
                    }
                }
            }
        }
    }

    func webView(_ webView:WKWebView,decidePolicyFor action:WKNavigationAction,decisionHandler:@escaping(WKNavigationActionPolicy)->Void) {
        guard let url=action.request.url else{decisionHandler(.cancel);return}
        let scheme=url.scheme ?? ""
        if ["http","https"].contains(scheme) {
            let host=(url.host ?? "").lowercased().trimmingCharacters(in:CharacterSet(charactersIn:"."))
            let origin="\(scheme)://\(host):\(url.port ?? (scheme == "https" ? 443 : 80))"
            let publicName=host.contains(".") && !host.hasSuffix(".local") && !host.hasSuffix(".localhost") && !host.contains(":") && host.range(of:"^[0-9.]+$",options:.regularExpression)==nil
            guard url.user==nil && url.password==nil && (publicName || fixtureOrigins.contains(origin)) else {
                event("浏览器只允许公网域名网址，已拦截本地或私有地址。");decisionHandler(.cancel);return
            }
            decisionHandler(.allow);return
        }
        // Local/custom schemes cannot invoke file or application access.
        decisionHandler(["about","blob","data"].contains(scheme) ? .allow : .cancel)
    }
    func webView(_ webView:WKWebView,didStartProvisionalNavigation navigation:WKNavigation!) {
        if webView===view {media.removeAll()};event()
    }
    func webView(_ webView:WKWebView,didFinish navigation:WKNavigation!) {
        webView.needsLayout=true;webView.layoutSubtreeIfNeeded();webView.needsDisplay=true
        webView.window?.displayIfNeeded();event()
    }
    func webView(_ webView:WKWebView,didFailProvisionalNavigation navigation:WKNavigation!,withError error:Error) {
        if (error as NSError).code != NSURLErrorCancelled {event("网页未能打开，请检查网址或网络；也可尝试兼容浏览器。")}
    }
    func webView(_ webView:WKWebView,createWebViewWith configuration:WKWebViewConfiguration,for action:WKNavigationAction,windowFeatures:WKWindowFeatures)->WKWebView? {
        let child=WKWebView(frame:NSRect(x:0,y:0,width:900,height:650),configuration:configuration)
        child.navigationDelegate=self;child.uiDelegate=self
        let window=NSWindow(contentRect:child.frame,styleMask:[.titled,.closable,.resizable],backing:.buffered,defer:false)
        window.isReleasedWhenClosed=false;window.title="嗅探浏览器 · 网页弹窗";window.contentView=child
        window.center();window.makeKeyAndOrderFront(nil);popupWindows.append(window)
        return child
    }
    func webViewDidClose(_ webView:WKWebView) {webView.window?.close();popupWindows.removeAll{$0.contentView===webView}}
    func webView(_ webView:WKWebView,runJavaScriptAlertPanelWithMessage message:String,initiatedByFrame frame:WKFrameInfo,completionHandler:@escaping()->Void) {
        let alert=NSAlert();alert.messageText="网页提示";alert.informativeText=String(message.prefix(2000));alert.addButton(withTitle:"好")
        alert.beginSheetModal(for:webView.window ?? owner!.window){_ in completionHandler()}
    }
    func webView(_ webView:WKWebView,runJavaScriptConfirmPanelWithMessage message:String,initiatedByFrame frame:WKFrameInfo,completionHandler:@escaping(Bool)->Void) {
        let alert=NSAlert();alert.messageText="网页确认";alert.informativeText=String(message.prefix(2000));alert.addButton(withTitle:"确定");alert.addButton(withTitle:"取消")
        alert.beginSheetModal(for:webView.window ?? owner!.window){completionHandler($0 == .alertFirstButtonReturn)}
    }
}
