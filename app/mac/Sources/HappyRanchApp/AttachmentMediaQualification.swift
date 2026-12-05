#if ATTACHMENT_MEDIA_QUALIFICATION
import AppKit
import WebKit
import ObjectiveC
@preconcurrency import AVFoundation

private final class AttachmentProbeLog: @unchecked Sendable {
    private let lock = NSLock()
    private let file: FileHandle
    private var sequence = 0
    init(_ url: URL) throws {
        guard FileManager.default.createFile(atPath: url.path, contents: nil) else { throw CocoaError(.fileWriteUnknown) }
        file = try FileHandle(forWritingTo: url)
    }
    func write(_ event: String, _ fields: [String: Any] = [:]) {
        lock.withLock {
            sequence += 1
            var row = fields; row["order"] = sequence; row["event"] = event; row["time"] = ProcessInfo.processInfo.systemUptime
            if var data = try? JSONSerialization.data(withJSONObject: row), data.count <= 8192 {
                data.append(10); try? file.write(contentsOf: data); try? file.synchronize()
            }
        }
    }
}

/// Probe-only resource loader fact, not a player implementation. Deliberately
/// refuses after recording the first request so no unbounded fulfillment exists.
private final class AttachmentLoaderFact: NSObject, AVAssetResourceLoaderDelegate, @unchecked Sendable {
    let log: AttachmentProbeLog
    init(_ log: AttachmentProbeLog) { self.log = log }
    func resourceLoader(_ resourceLoader: AVAssetResourceLoader, shouldWaitForLoadingOfRequestedResource request: AVAssetResourceLoadingRequest) -> Bool {
        if let data = request.dataRequest {
            log.write("av_loader", ["offset": data.requestedOffset, "currentOffset": data.currentOffset,
                "length": data.requestedLength, "allToEnd": data.requestsAllDataToEndOfResource])
        } else { log.write("av_loader", ["informationOnly": true]) }
        request.finishLoading(with: NSError(domain: "SyntheticProbe", code: 1)); return true
    }
}

@MainActor
final class AttachmentMediaQualification: NSObject, WKURLSchemeHandler, WKNavigationDelegate, WKScriptMessageHandlerWithReply {
    private let log: AttachmentProbeLog
    private let root: URL
    private var view: WKWebView!
    private var window: NSWindow!
    private var fixture: URL?
    private var phase = "initial"
    private var requests = 0
    private var seek = 0
    private var processSampler: Task<Void, Never>?
    private var pending: Set<ObjectIdentifier> = []
    private var navigation: CheckedContinuation<Void, Error>?
    private init(root: URL, log: AttachmentProbeLog) { self.root = root; self.log = log }
    static func run(_ arguments: [String]) {
        guard arguments.count == 3 else { exit(2) }
        do {
            let log = try AttachmentProbeLog(URL(fileURLWithPath: arguments[2]))
            let probe = AttachmentMediaQualification(root: URL(fileURLWithPath: arguments[1]), log: log)
            _ = NSApplication.shared; NSApp.setActivationPolicy(.accessory)
            DispatchQueue.global().asyncAfter(deadline: .now() + 170) { log.write("watchdog"); _exit(124) }
            Task { @MainActor in
                do { try await probe.qualify(); log.write("complete"); _exit(0) }
                catch { log.write("failed"); _exit(1) }
            }
            withExtendedLifetime(probe) { NSApp.run() }
        } catch { exit(2) }
    }
    private func qualify() async throws {
        let configuration = WKWebViewConfiguration()
        configuration.setURLSchemeHandler(self, forURLScheme: "attachment-probe")
        configuration.mediaTypesRequiringUserActionForPlayback = []
        configuration.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "mediaProbeIntent")
        configuration.websiteDataStore = .nonPersistent()
        view = WKWebView(frame: NSRect(x: 0, y: 0, width: 320, height: 200), configuration: configuration)
        view.navigationDelegate = self
        processSampler = Task { @MainActor [weak self] in
            while !Task.isCancelled {
                self?.recordProcesses()
                try? await Task.sleep(for: .milliseconds(100))
            }
        }
        defer { processSampler?.cancel() }
        window = NSWindow(contentRect: view.frame, styleMask: [.titled], backing: .buffered, defer: false)
        window.contentView = view; window.orderFront(nil)
        do { _ = try await AttachmentMediaFixtures.mp4(in: root); log.write("fixture", ["codec": "h264-aac", "available": true]) }
        catch { log.write("fixture", ["codec": "h264-aac", "available": false]) }
        let loader = AttachmentLoaderFact(log)
        let asset = AVURLAsset(url: URL(string: "attachment-probe-asset://fixture/silence.wav")!)
        asset.resourceLoader.setDelegate(loader, queue: DispatchQueue(label: "com.happyranch.media-probe-loader"))
        let load = Task { try? await asset.load(.isPlayable) }
        try await Task.sleep(for: .milliseconds(300)); load.cancel(); asset.cancelLoading()
        let html = root.appendingPathComponent("probe.html")
        try "<meta charset='utf-8'><video id='media' muted preload='metadata' style='width:300px'></video>".write(to: html, atomically: false, encoding: .utf8)
        try await withCheckedThrowingContinuation { continuation in
            navigation = continuation; view.loadFileURL(html, allowingReadAccessTo: root)
        }
        for (codec, name) in [("wav", "small.wav"), ("mp3", "silence.mp3"), ("h264-aac", "h264-aac.mp4")] {
            let file = root.appendingPathComponent(name)
            guard FileManager.default.fileExists(atPath: file.path) else { log.write("codec_missing", ["codec": codec]); continue }
            fixture = file
            try await mediaCase(codec: codec, mode: "control", source: file.absoluteString)
            try await mediaCase(codec: codec, mode: "short", source: "attachment-probe://media/slice")
        }
        for name in ["large-a.wav", "large-b.wav"] {
            fixture = root.appendingPathComponent(name)
            try await mediaCase(codec: "wav", mode: name, source: "attachment-probe://media/slice")
        }
        fixture = root.appendingPathComponent("large-b.wav")
        phase = "abandon"; log.write("phase", ["phase": phase])
        _ = try await view.callAsyncJavaScript("const m=document.getElementById('media');m.src='attachment-probe://media/stall';m.load();await new Promise(r=>setTimeout(r,300));m.removeAttribute('src');m.load();await new Promise(r=>setTimeout(r,500));return true;", arguments: [:], in: nil, contentWorld: .page)
        log.write("abandoned", ["pending": pending.count])
        _ = loader // Keep its delegate alive through the bounded observation.
    }
    private func mediaCase(codec: String, mode: String, source: String) async throws {
        phase = codec + ":" + mode; requests = 0; seek = 0
        log.write("phase", ["phase": phase])
        do {
            let result = try await view.callAsyncJavaScript(#"""
const m=document.getElementById('media');m.pause();m.src=source;m.load();
const delay=ms=>new Promise(r=>setTimeout(r,ms));
const until=async f=>{const end=performance.now()+7000;while(!f()){if(m.error)throw Error('codec');if(performance.now()>end)throw Error('deadline');await delay(25);}};
let stage='load',played=false;
try {
 await until(()=>Number.isFinite(m.duration)&&m.duration>0);
 stage='play';await m.play();await until(()=>m.currentTime>1);played=true;m.pause();stage='seek90';
 await window.webkit.messageHandlers.mediaProbeIntent.postMessage({event:'intent',step:'seek90',seek:1,target:.9});
 const duration=m.duration;m.currentTime=duration*.9;await until(()=>!m.seeking&&m.currentTime>=duration*.89);
 const seek=m.currentTime;stage='rapidPausedSeek';await window.webkit.messageHandlers.mediaProbeIntent.postMessage({event:'reached',seek:1,paused:m.paused});await window.webkit.messageHandlers.mediaProbeIntent.postMessage({event:'intent',step:'rapidPausedSeek',seek:2,target:.8});m.currentTime=duration*.1;m.currentTime=duration*.5;m.currentTime=duration*.8;
 await until(()=>!m.seeking&&m.currentTime>=duration*.79);await delay(250);
 const paused=m.paused;await window.webkit.messageHandlers.mediaProbeIntent.postMessage({event:'reached',seek:2,paused});m.pause();return {status:'PASS',stage,play:true,seek:seek/duration,paused};
} catch(e) {m.pause();return {status:'FAIL',stage,play:played,seek:0,paused:m.paused,mediaError:m.error?.code||0};}
"""#, arguments: ["source": source], in: nil, contentWorld: .page)
            if let values = result as? [String: Any] {
                var safe: [String: Any] = ["phase": phase, "requests": requests]
                for key in ["status", "stage", "play", "seek", "paused", "mediaError"] { safe[key] = values[key] }
                log.write("case", safe)
            } else { log.write("case", ["phase": phase, "status": "INCONCLUSIVE"]) }
        } catch { log.write("case", ["phase": phase, "status": "INCONCLUSIVE"]) }
        _ = try? await view.callAsyncJavaScript("const m=document.getElementById('media');m.pause();m.removeAttribute('src');m.load();", arguments: [:], in: nil, contentWorld: .page)
    }
    // These checked SPI getters exist in WebKit's own MiniBrowser. Never use
    // value(forKey:): an absent private key must not raise an ObjC exception.
    // Entire helper and all selector strings are absent from shipping builds.
    private func processID(_ object: NSObject, _ name: String) -> Int32? {
        let selector = NSSelectorFromString(name)
        guard object.responds(to: selector), let type = object_getClass(object),
              let method = class_getInstanceMethod(type, selector), method_getNumberOfArguments(method) == 2,
              let result = method_copyReturnType(method) else { return nil }
        defer { free(result) }
        guard String(cString: result) == "i" else { return nil } // pid_t, not an object/NSInteger
        typealias Getter = @convention(c) (AnyObject, Selector) -> Int32
        let getter = unsafeBitCast(method_getImplementation(method), to: Getter.self)
        let pid = getter(object, selector)
        return pid > 0 ? pid : nil
    }
    private func recordProcesses() {
        guard let view else { return }
        var pids: [String: Int32] = [:]
        pids["WebContent"] = processID(view, "_webProcessIdentifier")
        pids["GPU"] = processID(view, "_gpuProcessIdentifier")
        pids["Networking"] = processID(view.configuration.websiteDataStore, "_networkProcessIdentifier")
        log.write("processes", ["phase": phase, "pids": pids])
    }
    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping @MainActor @Sendable (Any?, String?) -> Void) {
        guard let row = message.body as? [String: Any], let number = row["seek"] as? Int,
              [1, 2].contains(number), let event = row["event"] as? String,
              ["intent", "reached"].contains(event) else { replyHandler(nil, "invalid intent"); return }
        if event == "intent" { seek = number }
        var safe: [String: Any] = ["phase": phase, "seek": number]
        for key in ["step", "target", "paused"] { safe[key] = row[key] }
        log.write(event, safe)
        if event == "reached" { seek = 0 }
        replyHandler(true, nil) // JS awaits ordering before changing currentTime.
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { self.navigation?.resume(); self.navigation = nil }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { self.navigation?.resume(throwing: error); self.navigation = nil }
    func webView(_ webView: WKWebView, start task: any WKURLSchemeTask) {
        guard let fixture, requests < 2048 else { task.didFailWithError(CocoaError(.fileReadUnknown)); return }
        do {
            let file = try FileHandle(forReadingFrom: fixture); defer { try? file.close() }
            let total = try file.seekToEnd()
            let range = task.request.value(forHTTPHeaderField: "Range") ?? "bytes=0-"
            guard range.range(of: #"^bytes=[0-9]+-[0-9]*$"#, options: .regularExpression) != nil,
                  let offset = UInt64(range.dropFirst(6).split(separator: "-", omittingEmptySubsequences: false)[0]), offset < total else {
                task.didFailWithError(CocoaError(.fileReadUnknown)); return
            }
            let upper = range.split(separator: "-", omittingEmptySubsequences: false).last.flatMap { UInt64($0) } ?? (total - 1)
            let cap: UInt64 = offset < 65536 ? 65536 : 2 * 1024 * 1024
            let end = min(total - 1, min(offset + cap - 1, upper))
            guard end >= offset else { task.didFailWithError(CocoaError(.fileReadUnknown)); return }
            requests += 1
            let requestID = requests, requestSeek = seek
            log.write("request", ["phase": phase, "request": requestID, "seek": requestSeek,
                "offset": offset, "requestedEnd": upper, "end": end, "total": total])
            let key = ObjectIdentifier(task); pending.insert(key)
            let mime = fixture.pathExtension == "mp4" ? "video/mp4" : fixture.pathExtension == "mp3" ? "audio/mpeg" : "audio/wav"
            task.didReceive(HTTPURLResponse(url: task.request.url!, statusCode: 206, httpVersion: "HTTP/1.1", headerFields:
                ["Content-Type": mime, "Content-Length": String(end - offset + 1), "Content-Range": "bytes \(offset)-\(end)/\(total)",
                 "Accept-Ranges": "bytes", "ETag": "\"synthetic-media-probe-v1\""])!)
            log.write("slice", ["phase": phase, "request": requestID, "seek": requestSeek, "offset": offset, "end": end, "total": total])
            if task.request.url?.path == "/stall" { log.write("stalled", ["phase": phase]); return }
            try file.seek(toOffset: offset)
            guard let data = try file.read(upToCount: Int(end - offset + 1)), data.count == Int(end - offset + 1) else { throw CocoaError(.fileReadUnknown) }
            task.didReceive(data)
            log.write("served", ["phase": phase, "request": requestID, "seek": requestSeek,
                "offset": offset, "end": end, "total": total, "bytes": data.count])
            task.didFinish(); pending.remove(key)
        } catch { task.didFailWithError(CocoaError(.fileReadUnknown)) }
    }
    func webView(_ webView: WKWebView, stop task: any WKURLSchemeTask) {
        pending.remove(ObjectIdentifier(task)); log.write("stop", ["phase": phase])
    }
}
#endif
