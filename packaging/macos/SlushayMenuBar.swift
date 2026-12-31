import Cocoa
import Foundation

final class SlushayAppDelegate: NSObject, NSApplicationDelegate {
    private var statusItem: NSStatusItem?
    private var statusMenuItem: NSMenuItem?
    private var backendProcess: Process?
    private var serverURL: URL?
    private var isQuitting = false

    private let defaultPort = 8765
    private let startupTimeoutSeconds: TimeInterval = 60.0

    private lazy var localURLSession: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.connectionProxyDictionary = [:]
        config.timeoutIntervalForRequest = 1.0
        config.timeoutIntervalForResource = 1.2
        return URLSession(configuration: config)
    }()

    private var userDataRoot: URL {
        if let override = ProcessInfo.processInfo.environment["SLUSHAY_USER_DATA_DIR"],
           !override.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return URL(fileURLWithPath: override, isDirectory: true)
        }
        let appSupport = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
        return appSupport.appendingPathComponent("Slushay", isDirectory: true)
    }

    private var dataDirURL: URL {
        userDataRoot.appendingPathComponent("data", isDirectory: true)
    }

    private var logFileURL: URL {
        userDataRoot.appendingPathComponent("logs/slushay.log", isDirectory: false)
    }

    private var runtimeStateURL: URL {
        userDataRoot.appendingPathComponent("runtime.json", isDirectory: false)
    }

    private var appResourcesRoot: URL {
        Bundle.main.resourceURL!.appendingPathComponent("app", isDirectory: true)
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        try? FileManager.default.createDirectory(at: dataDirURL, withIntermediateDirectories: true)
        try? FileManager.default.createDirectory(
            at: userDataRoot.appendingPathComponent("logs", isDirectory: true),
            withIntermediateDirectories: true
        )

        // Single-instance check: if a healthy Slushay backend is already live, open browser and exit cleanly
        if let existingURL = detectAlreadyRunningURL() {
            NSWorkspace.shared.open(existingURL)
            NSApp.terminate(nil)
            return
        }

        setupMenuBar()
        launchBackend()
    }

    func applicationWillTerminate(_ notification: Notification) {
        isQuitting = true
        stopBackendProcess()
    }

    private func setupMenuBar() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let button = item.button {
            if #available(macOS 11.0, *),
               let img = NSImage(systemSymbolName: "waveform.circle.fill", accessibilityDescription: "Слушай") {
                img.isTemplate = true
                button.image = img
                button.imagePosition = .imageLeading
                button.title = " Слушай"
            } else {
                button.title = "Слушай"
            }
            button.toolTip = "Слушай (Slushay) — Local Intensive Listening Workbench"
        }

        let menu = NSMenu()
        let status = NSMenuItem(title: "正在启动本地服务... / Starting...", action: nil, keyEquivalent: "")
        status.isEnabled = false
        menu.addItem(status)
        statusMenuItem = status

        menu.addItem(NSMenuItem.separator())

        let openItem = NSMenuItem(
            title: "打开 Слушай (浏览器) / Open in Browser",
            action: #selector(openInBrowser),
            keyEquivalent: "o"
        )
        openItem.target = self
        menu.addItem(openItem)

        let dataItem = NSMenuItem(
            title: "打开数据目录 / Open Data Folder",
            action: #selector(openDataFolder),
            keyEquivalent: ""
        )
        dataItem.target = self
        menu.addItem(dataItem)

        let logItem = NSMenuItem(
            title: "查看运行日志 / View Log",
            action: #selector(openLogFile),
            keyEquivalent: ""
        )
        logItem.target = self
        menu.addItem(logItem)

        menu.addItem(NSMenuItem.separator())

        let quitItem = NSMenuItem(
            title: "退出 Слушай / Quit",
            action: #selector(quitApp),
            keyEquivalent: "q"
        )
        quitItem.target = self
        menu.addItem(quitItem)

        item.menu = menu
        statusItem = item
    }

    private func detectAlreadyRunningURL() -> URL? {
        if let port = readPortFromRuntimeState(), isHealthy(port: port) {
            return URL(string: "http://127.0.0.1:\(port)/")
        }
        if isHealthy(port: defaultPort) {
            return URL(string: "http://127.0.0.1:\(defaultPort)/")
        }
        return nil
    }

    private func readPortFromRuntimeState() -> Int? {
        guard let data = try? Data(contentsOf: runtimeStateURL),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let port = json["port"] as? Int else {
            return nil
        }
        return port
    }

    private func isHealthy(port: Int) -> Bool {
        guard let url = URL(string: "http://127.0.0.1:\(port)/api/health") else { return false }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalAndRemoteCacheData, timeoutInterval: 1.0)
        request.httpMethod = "GET"

        let sem = DispatchSemaphore(value: 0)
        var ok = false
        let task = localURLSession.dataTask(with: request) { data, response, _ in
            defer { sem.signal() }
            guard let http = response as? HTTPURLResponse, http.statusCode == 200,
                  let data = data,
                  let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  (obj["service"] as? String) == "slushay" else {
                return
            }
            ok = true
        }
        task.resume()
        _ = sem.wait(timeout: .now() + 1.2)
        return ok
    }

    private func resolvePythonExecutable() -> URL? {
        // Prefer .venv/bin/python directly (1-line installer) so PEP 405 always locates .venv/pyvenv.cfg;
        // fall back to python/bin/python3 for standalone DMG bundles.
        let candidates = [
            appResourcesRoot.appendingPathComponent(".venv/bin/python"),
            appResourcesRoot.appendingPathComponent(".venv/bin/python3"),
            appResourcesRoot.appendingPathComponent("python/bin/python3"),
        ]
        for url in candidates where FileManager.default.isExecutableFile(atPath: url.path) {
            return url
        }
        return nil
    }

    private func openStderrLogHandle() -> FileHandle? {
        let path = logFileURL.path
        if !FileManager.default.fileExists(atPath: path) {
            FileManager.default.createFile(atPath: path, contents: nil)
        }
        guard let fh = FileHandle(forWritingAtPath: path) else { return nil }
        if #available(macOS 10.15.4, *) {
            _ = try? fh.seekToEnd()
        } else {
            fh.seekToEndOfFile()
        }
        return fh
    }

    private func launchBackend() {
        let scriptURL = appResourcesRoot.appendingPathComponent("launcher/slushay_server.py")

        guard let pythonURL = resolvePythonExecutable(),
              FileManager.default.fileExists(atPath: scriptURL.path) else {
            showFatalAlert(message: "应用包内缺少 Python 运行时或启动脚本，请重新安装 Слушай.app。\nMissing bundled runtime files.")
            return
        }

        let proc = Process()
        proc.executableURL = pythonURL
        proc.arguments = [scriptURL.path, "--port", "\(defaultPort)"]
        proc.currentDirectoryURL = appResourcesRoot

        var env = ProcessInfo.processInfo.environment
        env["PYTHONUTF8"] = "1"
        env["PYTHONNOUSERSITE"] = "1"
        env["SLUSHAY_USER_DATA_DIR"] = userDataRoot.path
        env["SLUSHAY_DB_PATH"] = dataDirURL.appendingPathComponent("slushay.db").path
        env["SLUSHAY_AUTH_MODE"] = "local"
        // Ensure bundled python does not accidentally pick up external Python environment variables
        env.removeValue(forKey: "PYTHONPATH")
        env.removeValue(forKey: "PYTHONHOME")
        env.removeValue(forKey: "VIRTUAL_ENV")
        proc.environment = env

        let stderrHandle = openStderrLogHandle()
        defer {
            if let fh = stderrHandle {
                if #available(macOS 10.15.4, *) {
                    try? fh.close()
                } else {
                    fh.closeFile()
                }
            }
        }
        proc.standardOutput = FileHandle.nullDevice
        proc.standardError = stderrHandle ?? FileHandle.nullDevice

        do {
            try proc.run()
        } catch {
            showFatalAlert(message: "无法启动本地后端进程：\(error.localizedDescription)")
            return
        }
        backendProcess = proc

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self = self else { return }
            let deadline = Date().addingTimeInterval(self.startupTimeoutSeconds)
            var activePort: Int? = nil

            while Date() < deadline {
                if !proc.isRunning {
                    // Check if another instance became healthy right before us
                    if let existing = self.detectAlreadyRunningURL() {
                        DispatchQueue.main.async {
                            NSWorkspace.shared.open(existing)
                            NSApp.terminate(nil)
                        }
                        return
                    }
                    DispatchQueue.main.async {
                        if !self.isQuitting {
                            self.showFatalAlert(
                                message: "本地服务提前退出（退出码 \(proc.terminationStatus)）。\n请点击下方「查看日志」排查详情。"
                            )
                        }
                    }
                    return
                }

                let candidatePort = self.readPortFromRuntimeState() ?? self.defaultPort
                if self.isHealthy(port: candidatePort) {
                    activePort = candidatePort
                    break
                }
                Thread.sleep(forTimeInterval: 0.25)
            }

            DispatchQueue.main.async {
                guard !self.isQuitting else { return }
                guard let port = activePort, let url = URL(string: "http://127.0.0.1:\(port)/") else {
                    self.showFatalAlert(
                        message: "本地服务在 \(Int(self.startupTimeoutSeconds)) 秒内未响应。\n请查看日志：\(self.logFileURL.path)"
                    )
                    return
                }

                self.serverURL = url
                self.statusMenuItem?.title = "运行中 · http://127.0.0.1:\(port)"
                if ProcessInfo.processInfo.environment["SLUSHAY_NO_BROWSER"] != "1" {
                    NSWorkspace.shared.open(url)
                }
            }
        }
    }

    private func stopBackendProcess() {
        guard let proc = backendProcess else { return }
        if proc.isRunning {
            proc.terminate()
            let waitUntil = Date().addingTimeInterval(3.5)
            while proc.isRunning && Date() < waitUntil {
                Thread.sleep(forTimeInterval: 0.1)
            }
            if proc.isRunning {
                kill(proc.processIdentifier, SIGKILL)
            }
        }
        backendProcess = nil
    }

    private func showFatalAlert(message: String) {
        stopBackendProcess()
        let alert = NSAlert()
        alert.alertStyle = .critical
        alert.messageText = "Слушай (Slushay) 启动失败"
        alert.informativeText = "\(message)\n\n日志路径：\(logFileURL.path)"
        alert.addButton(withTitle: "查看日志 / Open Log")
        alert.addButton(withTitle: "关闭 / Close")
        let response = alert.runModal()
        if response == .alertFirstButtonReturn {
            openLogFile()
        }
        NSApp.terminate(nil)
    }

    @objc private func openInBrowser() {
        if let url = serverURL ?? detectAlreadyRunningURL() {
            NSWorkspace.shared.open(url)
        }
    }

    @objc private func openDataFolder() {
        try? FileManager.default.createDirectory(at: dataDirURL, withIntermediateDirectories: true)
        NSWorkspace.shared.open(dataDirURL)
    }

    @objc private func openLogFile() {
        if FileManager.default.fileExists(atPath: logFileURL.path) {
            NSWorkspace.shared.open(logFileURL)
        } else {
            openDataFolder()
        }
    }

    @objc private func quitApp() {
        isQuitting = true
        stopBackendProcess()
        NSApp.terminate(nil)
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = SlushayAppDelegate()
app.delegate = delegate
app.run()
