import AppKit
import WebKit

final class Keyframe: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
    private let web = WKWebView()
    private var window: NSWindow!
    private let feed: URL
    private var lookups: [String: Process] = [:]

    override init() {
        let root = Bundle.main.object(forInfoDictionaryKey: "KeyframeFeedDirectory") as? String ?? ""
        feed = URL(fileURLWithPath: root, isDirectory: true).appendingPathComponent("news.html")
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let app = NSApplication.shared
        let menu = NSMenu()
        let appItem = NSMenuItem()
        appItem.submenu = NSMenu(title: "Keyframe")
        appItem.submenu?.addItem(withTitle: "Quit Keyframe", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.addItem(appItem)
        let viewItem = NSMenuItem()
        viewItem.submenu = NSMenu(title: "View")
        let refresh = NSMenuItem(title: "Refresh Feed", action: #selector(loadFeed), keyEquivalent: "r")
        refresh.target = self
        viewItem.submenu?.addItem(refresh)
        menu.addItem(viewItem)
        app.mainMenu = menu

        web.configuration.userContentController.add(self, name: "tickerLookup")
        web.configuration.userContentController.add(self, name: "saveChart")
        web.navigationDelegate = self
        web.uiDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1040, height: 760),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
        window.title = "Keyframe — Crypto Catalyst Desk"
        window.minSize = NSSize(width: 400, height: 360)
        window.contentView = web
        if !window.setFrameUsingName("KeyframeMain") { window.center() }
        window.setFrameAutosaveName("KeyframeMain")
        window.makeKeyAndOrderFront(nil)
        app.activate(ignoringOtherApps: true)
        loadFeed()
    }

    @objc private func loadFeed() {
        if FileManager.default.isReadableFile(atPath: feed.path) {
            web.loadFileURL(feed, allowingReadAccessTo: feed.deletingLastPathComponent())
        } else {
            web.loadHTMLString("""
                <meta name="color-scheme" content="dark">
                <main style="margin:3rem;font:17px system-ui">
                <h1>Keyframe</h1><p>The news feed is unavailable. Press ⌘R after the next collection run.</p>
                </main>
                """, baseURL: nil)
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        if url == feed || url.absoluteString == "about:blank" {
            decisionHandler(.allow)
        } else {
            if action.navigationType == .linkActivated, url.scheme == "https" {
                NSWorkspace.shared.open(url)
            }
            decisionHandler(.cancel)
        }
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.frameInfo.isMainFrame, message.frameInfo.request.url == feed,
              let request = message.body as? [String: String] else { return }
        if message.name == "saveChart" {
            guard let encoded = request["data"], encoded.count < 16_000_000,
                  let name = request["name"],
                  let png = Data(base64Encoded: encoded), png.starts(with: [137,80,78,71]) else { return }
            let dialog = NSSavePanel()
            dialog.nameFieldStringValue = name + ".png"
            dialog.beginSheetModal(for: window) { choice in
                guard choice == .OK, let url = dialog.url else { return }
                do { try png.write(to: url, options: .atomic) }
                catch { self.window.presentError(error) }
            }
            return
        }
        guard let ticker = request["ticker"], let mode = request["mode"],
              ["market", "news", "historyPerp", "historySpot", "historyDex", "cmc"].contains(mode),
              let id = request["id"] else { return }
        let allowed = ticker.range(of: "^[A-Z0-9]{1,24}$", options: .regularExpression) != nil
            || (mode == "market" && ticker.range(of: "^[a-z0-9-]{1,40}:[A-Za-z0-9]{20,100}$", options: .regularExpression) != nil)
            || (mode == "historyDex" && ticker.range(of: "^[a-z0-9-]+:[A-Za-z0-9]{20,100}:(base|quote)$", options: .regularExpression) != nil)
        guard allowed else { return }

        let job = mode.hasPrefix("history") ? id : mode
        if let prior = lookups[job], prior.isRunning { prior.terminate() }
        let task = Process()
        let output = Pipe()
        let project = feed.deletingLastPathComponent().deletingLastPathComponent()
        task.executableURL = URL(fileURLWithPath: Bundle.main.object(forInfoDictionaryKey: "KeyframePython") as? String ?? "/usr/bin/python3")
        var arguments = [project.appendingPathComponent("ticker_lookup.py").path, mode, ticker]
        if mode == "cmc" {
            guard let pair = request["contract"], pair.count <= 150,
                  let value = request["price"], let price = Double(value),
                  price.isFinite && price > 0 else { return }
            arguments += [pair, value]
        }
        task.arguments = arguments
        task.standardOutput = output
        task.standardError = FileHandle.nullDevice
        do {
            try task.run()
            lookups[job] = task
            DispatchQueue.global(qos: .userInitiated).async { [weak self] in
                let bytes = output.fileHandleForReading.readDataToEndOfFile()
                task.waitUntilExit()
                let value = (try? JSONSerialization.jsonObject(with: bytes)) as? [String: Any]
                DispatchQueue.main.async { [weak self] in
                    guard let self, self.lookups[job] === task else { return }
                    self.lookups[job] = nil
                    self.deliver(id, mode, value ?? ["error": "Lookup did not complete."])
                }
            }
        } catch {
            deliver(id, mode, ["error": "Keyframe could not start its lookup worker."])
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
                 defaultText: String?, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (String?) -> Void) {
        let alert = NSAlert()
        alert.messageText = prompt
        let input = NSTextField(frame: NSRect(x: 0, y: 0, width: 280, height: 24))
        input.stringValue = defaultText ?? ""
        alert.accessoryView = input
        alert.addButton(withTitle: "Add note")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = input
        alert.beginSheetModal(for: window) { choice in
            completionHandler(choice == .alertFirstButtonReturn ? input.stringValue : nil)
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "Continue")
        alert.addButton(withTitle: "Cancel")
        alert.beginSheetModal(for: window) { choice in completionHandler(choice == .alertFirstButtonReturn) }
    }

    private func deliver(_ id: String, _ mode: String, _ result: [String: Any]) {
        guard let bytes = try? JSONSerialization.data(withJSONObject: [id, mode, result]),
              let json = String(data: bytes, encoding: .utf8) else { return }
        web.evaluateJavaScript("window.stillLookupResult(...\(json))")
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        webView.evaluateJavaScript("document.querySelector('header > a')?.remove()")
    }
}

let app = NSApplication.shared
let delegate = Keyframe()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
