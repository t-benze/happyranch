#if ATTACHMENT_MEDIA_QUALIFICATION
import AppKit
import WebKit
import ObjectiveC
import HappyRanchSupervisor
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

/// File-backed synthetic transport; the qualifier exercises the shipping range
/// reader and media owner, rather than a second whole-file scheme handler.
private final class AttachmentProbeTransport: AppAPITransport, @unchecked Sendable {
    let file: URL
    let stall: Bool
    let log: AttachmentProbeLog
    static let tag = "\"sha256-" + String(repeating: "0", count: 64) + "\""
    init(_ file: URL, stall: Bool = false, log: AttachmentProbeLog) { self.file = file; self.stall = stall; self.log = log }
    func appRequest(method: String, target: String, headers: [String: String], body: Data) -> AppAPITransfer {
        let transfer = AppAPITransfer(attachment: true)
        Task.detached { [self] in
            do {
                guard transfer.beginRequest(), let raw = headers["Range"] else { throw AttachmentFailure.invalidRequest }
                let pieces = raw.dropFirst(6).split(separator: "-")
                guard pieces.count == 2, let offset = Int(pieces[0]), let end = Int(pieces[1]) else { throw AttachmentFailure.invalidRequest }
                let handle = try FileHandle(forReadingFrom: file); defer { try? handle.close() }
                let total = Int(try handle.seekToEnd()), upper = min(end, total - 1)
                transfer.emit(.response(206, ["etag": Self.tag, "content-length": String(upper - offset + 1),
                    "content-range": "bytes \(offset)-\(upper)/\(total)"]))
                if stall { log.write("stalled", ["phase": "abandon"]); return } // Actual admitted stalled read.
                try handle.seek(toOffset: UInt64(offset))
                var remaining = upper - offset + 1
                while remaining > 0 {
                    let ready = await withCheckedContinuation { continuation in
                        transfer.whenReadReady { continuation.resume(returning: $0) }
                    }
                    guard ready, !transfer.isCancelled else { return }
                    guard let bytes = try handle.read(upToCount: min(65536, remaining)), !bytes.isEmpty else { throw AttachmentFailure.incompleteBody }
                    remaining -= bytes.count; transfer.emit(.bytes(bytes))
                }
                transfer.finish()
            } catch { transfer.finish(error) }
        }
        return transfer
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
    private var seekTarget = 0.0
    private var seekFetched = false
    private var processSampler: Task<Void, Never>?
    private let media = AttachmentMediaBridge()
    private var registration: String?
    private var requestSeeks: [String: Int] = [:]
    private var navigation: CheckedContinuation<Void, Error>?
    private init(root: URL, log: AttachmentProbeLog) { self.root = root; self.log = log }
    static func run(_ arguments: [String]) {
        guard arguments.count == 3 else { exit(2) }
        do {
            let log = try AttachmentProbeLog(URL(fileURLWithPath: arguments[2]))
            let probe = AttachmentMediaQualification(root: URL(fileURLWithPath: arguments[1]), log: log)
            _ = NSApplication.shared; NSApp.setActivationPolicy(.regular)
            DispatchQueue.global().asyncAfter(deadline: .now() + 210) { log.write("watchdog"); _exit(124) }
            Task { @MainActor in
                do { try await probe.qualify(); log.write("complete"); _exit(0) }
                catch { log.write("failed"); _exit(1) }
            }
            withExtendedLifetime(probe) { NSApp.run() }
        } catch { exit(2) }
    }
    private func qualify() async throws {
        let configuration = WKWebViewConfiguration()
        // Public macOS 14 policy: keep the qualification process runnable even
        // without an active desktop. This does not fabricate page visibility.
        configuration.preferences.inactiveSchedulingPolicy = .none
        configuration.setURLSchemeHandler(self, forURLScheme: "happyranch-app")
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
        window.contentView = view
        window.center(); window.makeKeyAndOrderFront(nil); NSApp.activate(ignoringOtherApps: true)
        window.orderFrontRegardless()
        do { _ = try await AttachmentMediaFixtures.mp4(in: root); log.write("fixture", ["codec": "h264-aac", "available": true]) }
        catch { log.write("fixture", ["codec": "h264-aac", "available": false]) }
        let loader = AttachmentLoaderFact(log)
        let asset = AVURLAsset(url: URL(string: "attachment-probe-asset://fixture/silence.wav")!)
        asset.resourceLoader.setDelegate(loader, queue: DispatchQueue(label: "com.happyranch.media-probe-loader"))
        let load = Task { try? await asset.load(.isPlayable) }
        try await Task.sleep(for: .milliseconds(300)); load.cancel(); asset.cancelLoading()
        let html = root.appendingPathComponent("probe.html")
        try "<meta charset='utf-8'><video id='media' muted playsinline preload='metadata' style='width:300px;height:180px'></video>".write(to: html, atomically: false, encoding: .utf8)
        // The directory grant includes every file:// codec control beside HTML.
        log.write("harness", ["controlReadAccess": "fixture directory", "userActionRequired": false,
            "inactiveSchedulingPolicy": "none", "orderFrontRegardless": true, "path": "P3-B bounded media owner"])
        try await withCheckedThrowingContinuation { continuation in
            navigation = continuation; view.loadFileURL(html, allowingReadAccessTo: root)
        }
        await visibleHost()
        media.observe = { [weak self] event, fields in
            guard let self else { return }
            var row = fields; row["phase"] = phase
            let id = fields["request"] as? String ?? ""
            if event == "request" {
                guard requestSeeks.count < 2048 else { log.write("probe_limit", ["fact": "request marker capacity"]); return }
                requests += 1; requestSeeks[id] = seek
            }
            row["seek"] = requestSeeks[id] ?? 0
            if event == "served", row["seek"] as? Int == seek, seek != 0,
               let offset = fields["offset"] as? Int, let end = fields["end"] as? Int, let total = fields["total"] as? Int {
                let target = seekTarget * Double(total)
                if Double(offset) <= target && target <= Double(end) || abs(Double(offset) - target) <= Double(total) * 0.05 { seekFetched = true }
            }
            log.write(event, row)
            if event == "served" { requestSeeks.removeValue(forKey: id) }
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
        media.retireAll(.documentChanged); registration = nil
        try await withCheckedThrowingContinuation { continuation in
            navigation = continuation; view.reload()
        }
        await visibleHost()
        fixture = root.appendingPathComponent("large-a.wav")
        try await mediaCase(codec: "wav", mode: "reload", source: "attachment-probe://media/slice")
        log.write("reload", ["phase": phase])
        let unsupported = root.appendingPathComponent("unsupported.wav")
        try Data("synthetic unsupported track".utf8).write(to: unsupported)
        fixture = unsupported
        try await mediaCase(codec: "unsupported", mode: "track", source: "attachment-probe://media/slice")
        fixture = root.appendingPathComponent("large-b.wav")
        phase = "abandon"; log.write("phase", ["phase": phase])
        await recordHost("case_start")
        let stalled = try registerFixture(stall: true)
        _ = try await view.callAsyncJavaScript("const m=document.getElementById('media');m.preload='auto';m.src=source;m.load();await new Promise(r=>setTimeout(r,300));m.removeAttribute('src');m.load();await new Promise(r=>setTimeout(r,500));return true;", arguments: ["source": stalled], in: nil, contentWorld: .page)
        log.write("abandoned", media.qualificationSnapshot())
        await recordHost("case_end")
        media.retireAll(.documentChanged)
        _ = loader // Keep its delegate alive through the bounded observation.
    }
    private func mediaCase(codec: String, mode: String, source: String) async throws {
        media.retireAll(.documentChanged); registration = nil
        phase = codec + ":" + mode; requests = 0; seek = 0; requestSeeks.removeAll()
        await recordHost("case_start")
        let selectedSource: String
        if source.hasPrefix("attachment-probe:") { selectedSource = try registerFixture() }
        else { selectedSource = source }
        log.write("phase", ["phase": phase])
        do {
            let result = try await view.callAsyncJavaScript(#"""
const m=document.getElementById('media');m.pause();m.muted=true;m.defaultMuted=true;m.preload='metadata';m.src=source;m.load();
const delay=ms=>new Promise(r=>setTimeout(r,ms));
const until=async f=>{const end=performance.now()+7000;while(!f()){if(m.error)throw Error('media error '+m.error.code);if(performance.now()>end)throw new DOMException('deadline at '+stage,'TimeoutError');await delay(25);}};
const bounded=(v,n)=>String(v??'').slice(0,n);
let playStartTime=0,playEndTime=0,seekPlayPromise='not-called',seekPlayErrorName='',seekPlayErrorMessage='';
let seek10=false,seek50=false;
let stage='load',played=false,playPromise='not-called',playErrorName='',playErrorMessage='';
const diagnostics=()=>({seek10,seek50,playStartTime,playEndTime,seekPlayPromise,seekPlayErrorName,seekPlayErrorMessage,playPromise,playErrorName,playErrorMessage,readyState:m.readyState,networkState:m.networkState,
 currentTime:m.currentTime,duration:Number.isFinite(m.duration)?m.duration:null,durationState:String(m.duration),
 mediaError:m.error?.code||0,muted:m.muted,visibilityState:document.visibilityState,
 canPlayType:Object.fromEntries(['audio/wav','audio/mpeg','video/mp4','video/mp4; codecs="avc1.42E01E, mp4a.40.2"'].map(t=>[t,m.canPlayType(t)]))});
try {
 await until(()=>Number.isFinite(m.duration)&&m.duration>0);
 stage='playPromise';playPromise='pending';playStartTime=m.currentTime;
 await window.webkit.messageHandlers.mediaProbeIntent.postMessage({event:'play_intent',seek:1});
 // A never-settling play promise gets its own bounded result. Late settlements
 // touch only this invocation's locals, never a later case's element or state.
 try {Promise.resolve(m.play()).then(()=>{playPromise='resolved';},e=>{playPromise='rejected';playErrorName=bounded(e.name,128);playErrorMessage=bounded(e.message,512);});}
 catch(e) {playPromise='rejected';playErrorName=bounded(e.name,128);playErrorMessage=bounded(e.message,512);throw e;}
 await until(()=>playPromise!=='pending');
 if(playPromise==='rejected')throw new DOMException(playErrorMessage,playErrorName||'Error');
 stage='play';await until(()=>m.currentTime>playStartTime+1);playEndTime=m.currentTime;played=true;m.pause();stage='seek90';
 const duration=m.duration;
 const seekTo=async(target,change)=>{
  let seeked=false;
  const completed=()=>{if(!m.seeking&&m.currentTime>=duration*(target-.01))seeked=true;};
  m.addEventListener('seeked',completed);
  try{change();await until(()=>seeked&&!m.seeking&&m.currentTime>=duration*(target-.01));}
  finally{m.removeEventListener('seeked',completed);}
 };
 for(const [fraction,step] of [[.1,'seek10'],[.5,'seek50']]){
  stage=step;await window.webkit.messageHandlers.mediaProbeIntent.postMessage({event:'position_intent',seek:1,step,target:fraction});
  await seekTo(fraction,()=>{m.currentTime=duration*fraction;});
  if(step==='seek10')seek10=m.paused;else seek50=m.paused;
 }
 stage='seek90';await window.webkit.messageHandlers.mediaProbeIntent.postMessage({event:'intent',step:'seek90',seek:1,target:.9});
 await seekTo(.9,()=>{m.currentTime=duration*.9;});const seek=m.currentTime;
 const marker=async(event,number,extra={})=>await window.webkit.messageHandlers.mediaProbeIntent.postMessage({event,seek:number,paused:m.paused,readyState:m.readyState,...extra});
 // Preserve the paused-seek result before a separately labelled fetch window:
 // 2s paused, then at most 3s of explicit play if WebKit defers the fetch.
 const observe=async(number,ms)=>{const end=performance.now()+ms;do{if(await marker('observe',number))return true;await delay(25);}while(performance.now()<end);return false;};
 const fetchAfterSeek=async(number)=>{
  const initiallyPaused=m.paused;
  let fetched=await observe(number,2000);
  const remainedPaused=initiallyPaused&&m.paused,fetchedWhilePaused=fetched&&remainedPaused;
  if(!fetched){
   await marker('play_after_seek',number);seekPlayPromise='pending';
   const rejected=e=>{seekPlayPromise='rejected';seekPlayErrorName=bounded(e.name,128);seekPlayErrorMessage=bounded(e.message,512);};
   try{Promise.resolve(m.play()).then(()=>{seekPlayPromise='resolved';},rejected);}catch(e){rejected(e);}
   try{fetched=await observe(number,3000);}finally{m.pause();}
  }
  await marker('seek_end',number,{fetchObserved:fetched,fetchedWhilePaused,boundMs:5000});
  return remainedPaused;
 };
 await marker('reached',1,{seeked:true});m.preload='auto';await fetchAfterSeek(1);
 stage='rapidPausedSeek';await window.webkit.messageHandlers.mediaProbeIntent.postMessage({event:'intent',step:'rapidPausedSeek',seek:2,target:.8});
 m.preload='metadata';
 await seekTo(.8,()=>{m.currentTime=duration*.1;m.currentTime=duration*.8;m.preload='auto';});await delay(250);
 const paused=m.paused;await marker('reached',2,{seeked:true});const remainedPaused=await fetchAfterSeek(2);
 const stayedPaused=paused&&remainedPaused&&m.paused;m.pause();return {status:'PASS',stage,play:true,seek:seek/duration,paused:stayedPaused,errorName:'',errorMessage:'',...diagnostics()};
} catch(e) {const result={status:'FAIL',stage,play:played,seek:0,paused:m.paused,errorName:bounded(e.name,128),errorMessage:bounded(e.message,512),...diagnostics()};m.pause();return result;}
"""#, arguments: ["source": selectedSource], in: nil, contentWorld: .page)
            if let values = result as? [String: Any] {
                var safe: [String: Any] = ["phase": phase, "requests": requests,
                    "inactiveSchedulingPolicy": view.configuration.preferences.inactiveSchedulingPolicy == .none ? "none" : "other",
                    "windowVisible": window.isVisible, "windowOcclusionVisible": window.occlusionState.contains(.visible),
                    "windowKey": window.isKeyWindow, "appActive": NSApp.isActive]
                for key in ["status", "stage", "play", "seek", "seek10", "seek50", "paused", "mediaError", "errorName", "errorMessage",
                            "playPromise", "playErrorName", "playErrorMessage", "playStartTime", "playEndTime", "seekPlayPromise", "seekPlayErrorName", "seekPlayErrorMessage", "readyState", "networkState",
                            "currentTime", "duration", "durationState", "canPlayType", "muted", "visibilityState"] { safe[key] = values[key] }
                log.write("case", safe)
            } else { log.write("case", ["phase": phase, "status": "INCONCLUSIVE"]) }
        } catch {
            let failure = error as NSError
            log.write("case", ["phase": phase, "status": "INCONCLUSIVE", "errorName": String(failure.domain.prefix(128)),
                "errorMessage": String(failure.localizedDescription.prefix(512)), "errorCode": failure.code])
        }
        await recordHost("case_end")
        _ = try? await view.callAsyncJavaScript("const m=document.getElementById('media');m.pause();m.removeAttribute('src');m.load();", arguments: [:], in: nil, contentWorld: .page)
    }
    // These checked SPI getters exist in WebKit's own MiniBrowser. Never use
    // value(forKey:): an absent private key must not raise an ObjC exception.
    // Entire helper and all selector strings are absent from shipping builds.
    private func processID(_ object: NSObject, _ name: String) -> Int32? {
        let selector = NSSelectorFromString(name)
        guard object.responds(to: selector), let type = object_getClass(object),
              let method = class_getInstanceMethod(type, selector), method_getNumberOfArguments(method) == 2 else { return nil }
        let result = method_copyReturnType(method)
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
              ["intent", "reached", "observe", "play_after_seek", "seek_end", "play_intent", "position_intent"].contains(event) else { replyHandler(nil, "invalid intent"); return }
        if event == "observe" { replyHandler(seek == number && seekFetched, nil); return }
        if let registration, ["intent", "position_intent", "play_intent", "play_after_seek", "seek_end"].contains(event) {
            do { try media.intent(registration, event == "intent" || event == "position_intent" ? "seek" : event == "play_intent" || event == "play_after_seek" ? "play" : "pause") }
            catch { replyHandler(nil, "media owner retired"); return }
        }
        if event == "intent" {
            seek = number; seekTarget = row["target"] as? Double ?? 0; seekFetched = false
        }
        var safe: [String: Any] = ["phase": phase, "seek": number]
        for key in ["step", "target", "paused", "readyState", "seeked", "fetchObserved", "fetchedWhilePaused", "boundMs"] { safe[key] = row[key] }
        log.write(event, safe)
        if event == "seek_end" { seek = 0 }
        replyHandler(true, nil) // JS awaits ordering before changing currentTime.
    }
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) { self.navigation?.resume(); self.navigation = nil }
    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) { self.navigation?.resume(throwing: error); self.navigation = nil }
    private func hostState() async -> [String: Any] {
        let page = (try? await view.callAsyncJavaScript("return document.visibilityState;", arguments: [:], in: nil, contentWorld: .page)) as? String
        return ["phase": phase, "appActive": NSApp.isActive, "windowKey": window.isKeyWindow,
            "windowVisible": window.isVisible, "windowOcclusionVisible": window.occlusionState.contains(.visible),
            "visibilityState": page ?? "unknown"]
    }
    private func recordHost(_ step: String) async {
        var row = await hostState(); row["fact"] = "HOST_STATE"; row["step"] = step
        log.write("host", row)
    }
    private func visibleHost() async {
        let deadline = ProcessInfo.processInfo.systemUptime + 8
        await recordHost("activation_start")
        repeat {
            NSApp.activate(ignoringOtherApps: true)
            window.makeKeyAndOrderFront(nil); window.orderFrontRegardless()
            var row = await hostState()
            if row["appActive"] as? Bool == true && row["windowKey"] as? Bool == true &&
                row["windowOcclusionVisible"] as? Bool == true && row["visibilityState"] as? String == "visible" {
                row["fact"] = "HOST_WINDOW_VISIBLE"; row["step"] = "activation_end"
                log.write("host", row); return
            }
            try? await Task.sleep(for: .milliseconds(100))
        } while ProcessInfo.processInfo.systemUptime < deadline
        var row = await hostState()
        row["fact"] = "HOST_WINDOW_NOT_VISIBLE"; row["deadlineSeconds"] = 8; row["step"] = "activation_end"
        log.write("host", row)
        // Hidden pages have played in prior runs. Preserve the host fact and
        // attempt every media case within the unchanged phase watchdog.
    }
    private func registerFixture(stall: Bool = false) throws -> String {
        guard let fixture else { throw AttachmentFailure.invalidRequest }
        let attributes = try FileManager.default.attributesOfItem(atPath: fixture.path)
        guard let total = attributes[.size] as? NSNumber else { throw AttachmentFailure.invalidRequest }
        let mime = fixture.pathExtension == "mp4" ? "video/mp4" : fixture.pathExtension == "mp3" ? "audio/mpeg" : "audio/wav"
        let raw = try JSONSerialization.data(withJSONObject: ["version": 1, "targetGeneration": "probe",
            "path": "/api/v1/orgs/probe/threads/THR-1/attachments/media", "mime": mime,
            "sizeBytes": total.intValue, "etag": AttachmentProbeTransport.tag])
        let result = try media.register(AttachmentMediaRequest(String(decoding: raw, as: UTF8.self)),
            transport: AttachmentProbeTransport(fixture, stall: stall, log: log), view: view, current: { true })
        registration = result.id
        return result.url
    }
    func webView(_ webView: WKWebView, start task: any WKURLSchemeTask) { media.start(webView, task: task) }
    func webView(_ webView: WKWebView, stop task: any WKURLSchemeTask) {
        if media.stop(task) { log.write("stop", ["phase": phase]) }
    }
}
#endif
