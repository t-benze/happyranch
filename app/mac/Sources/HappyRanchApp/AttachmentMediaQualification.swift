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
    private var seekTarget = 0.0
    private var seekFetched = false
    private var processSampler: Task<Void, Never>?
    private var pending: Set<ObjectIdentifier> = []
    private var navigation: CheckedContinuation<Void, Error>?
    private init(root: URL, log: AttachmentProbeLog) { self.root = root; self.log = log }
    static func run(_ arguments: [String]) {
        guard arguments.count == 3 else { exit(2) }
        do {
            let log = try AttachmentProbeLog(URL(fileURLWithPath: arguments[2]))
            let probe = AttachmentMediaQualification(root: URL(fileURLWithPath: arguments[1]), log: log)
            _ = NSApplication.shared; NSApp.setActivationPolicy(.regular)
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
        // Public macOS 14 policy: keep the qualification process runnable even
        // without an active desktop. This does not fabricate page visibility.
        configuration.preferences.inactiveSchedulingPolicy = .none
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
        window.contentView = view
        window.center(); window.makeKeyAndOrderFront(nil); NSApp.activate()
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
            "inactiveSchedulingPolicy": "none", "orderFrontRegardless": true])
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
const m=document.getElementById('media');m.pause();m.muted=true;m.defaultMuted=true;m.preload='metadata';m.src=source;m.load();
const delay=ms=>new Promise(r=>setTimeout(r,ms));
const until=async f=>{const end=performance.now()+7000;while(!f()){if(m.error)throw Error('media error '+m.error.code);if(performance.now()>end)throw new DOMException('deadline at '+stage,'TimeoutError');await delay(25);}};
const bounded=(v,n)=>String(v??'').slice(0,n);
let playStartTime=0,playEndTime=0,seekPlayPromise='not-called',seekPlayErrorName='',seekPlayErrorMessage='';
let stage='load',played=false,playPromise='not-called',playErrorName='',playErrorMessage='';
const diagnostics=()=>({playStartTime,playEndTime,seekPlayPromise,seekPlayErrorName,seekPlayErrorMessage,playPromise,playErrorName,playErrorMessage,readyState:m.readyState,networkState:m.networkState,
 currentTime:m.currentTime,duration:Number.isFinite(m.duration)?m.duration:null,durationState:String(m.duration),
 mediaError:m.error?.code||0,muted:m.muted,visibilityState:document.visibilityState,
 canPlayType:Object.fromEntries(['audio/wav','audio/mpeg','video/mp4','video/mp4; codecs="avc1.42E01E, mp4a.40.2"'].map(t=>[t,m.canPlayType(t)]))});
try {
 await until(()=>Number.isFinite(m.duration)&&m.duration>0);
 stage='playPromise';playPromise='pending';playStartTime=m.currentTime;
 // A never-settling play promise gets its own bounded result. Late settlements
 // touch only this invocation's locals, never a later case's element or state.
 try {Promise.resolve(m.play()).then(()=>{playPromise='resolved';},e=>{playPromise='rejected';playErrorName=bounded(e.name,128);playErrorMessage=bounded(e.message,512);});}
 catch(e) {playPromise='rejected';playErrorName=bounded(e.name,128);playErrorMessage=bounded(e.message,512);throw e;}
 await until(()=>playPromise!=='pending');
 if(playPromise==='rejected')throw new DOMException(playErrorMessage,playErrorName||'Error');
 stage='play';await until(()=>m.currentTime>playStartTime+1);playEndTime=m.currentTime;played=true;m.pause();stage='seek90';
 await window.webkit.messageHandlers.mediaProbeIntent.postMessage({event:'intent',step:'seek90',seek:1,target:.9});
 const duration=m.duration;
 const seekTo=async(target,change)=>{
  let seeked=false;
  const completed=()=>{if(!m.seeking&&m.currentTime>=duration*(target-.01))seeked=true;};
  m.addEventListener('seeked',completed);
  try{change();await until(()=>seeked&&!m.seeking&&m.currentTime>=duration*(target-.01));}
  finally{m.removeEventListener('seeked',completed);}
 };
 await seekTo(.9,()=>{m.currentTime=duration*.9;});const seek=m.currentTime;
 const marker=async(event,number,extra={})=>await window.webkit.messageHandlers.mediaProbeIntent.postMessage({event,seek:number,paused:m.paused,readyState:m.readyState,...extra});
 // Preserve the paused-seek result before a separately labelled fetch window:
 // 2s paused, then at most 3s of explicit play if WebKit defers the fetch.
 const observe=async(number,ms)=>{const end=performance.now()+ms;do{if(await marker('observe',number))return true;await delay(25);}while(performance.now()<end);return false;};
 const fetchAfterSeek=async(number)=>{
  const initiallyPaused=m.paused;
  let fetched=await observe(number,2000);
  const remainedPaused=initiallyPaused&&m.paused;
  if(!fetched){
   await marker('play_after_seek',number);seekPlayPromise='pending';
   const rejected=e=>{seekPlayPromise='rejected';seekPlayErrorName=bounded(e.name,128);seekPlayErrorMessage=bounded(e.message,512);};
   try{Promise.resolve(m.play()).then(()=>{seekPlayPromise='resolved';},rejected);}catch(e){rejected(e);}
   try{fetched=await observe(number,3000);}finally{m.pause();}
  }
  await marker('seek_end',number,{fetchObserved:fetched,boundMs:5000});
  return remainedPaused;
 };
 await marker('reached',1,{seeked:true});m.preload='auto';await fetchAfterSeek(1);
 stage='rapidPausedSeek';await window.webkit.messageHandlers.mediaProbeIntent.postMessage({event:'intent',step:'rapidPausedSeek',seek:2,target:.8});
 await seekTo(.8,()=>{m.currentTime=duration*.1;m.currentTime=duration*.5;m.currentTime=duration*.8;});await delay(250);
 const paused=m.paused;await marker('reached',2,{seeked:true});const remainedPaused=await fetchAfterSeek(2);
 const stayedPaused=paused&&remainedPaused&&m.paused;m.pause();return {status:'PASS',stage,play:true,seek:seek/duration,paused:stayedPaused,errorName:'',errorMessage:'',...diagnostics()};
} catch(e) {const result={status:'FAIL',stage,play:played,seek:0,paused:m.paused,errorName:bounded(e.name,128),errorMessage:bounded(e.message,512),...diagnostics()};m.pause();return result;}
"""#, arguments: ["source": source], in: nil, contentWorld: .page)
            if let values = result as? [String: Any] {
                var safe: [String: Any] = ["phase": phase, "requests": requests,
                    "inactiveSchedulingPolicy": view.configuration.preferences.inactiveSchedulingPolicy == .none ? "none" : "other",
                    "windowVisible": window.isVisible, "windowOcclusionVisible": window.occlusionState.contains(.visible),
                    "windowKey": window.isKeyWindow, "appActive": NSApp.isActive]
                for key in ["status", "stage", "play", "seek", "paused", "mediaError", "errorName", "errorMessage",
                            "playPromise", "playErrorName", "playErrorMessage", "playStartTime", "playEndTime", "seekPlayPromise", "seekPlayErrorName", "seekPlayErrorMessage", "readyState", "networkState",
                            "currentTime", "duration", "durationState", "canPlayType", "muted", "visibilityState"] { safe[key] = values[key] }
                log.write("case", safe)
            } else { log.write("case", ["phase": phase, "status": "INCONCLUSIVE"]) }
        } catch {
            let failure = error as NSError
            log.write("case", ["phase": phase, "status": "INCONCLUSIVE", "errorName": String(failure.domain.prefix(128)),
                "errorMessage": String(failure.localizedDescription.prefix(512)), "errorCode": failure.code])
        }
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
              ["intent", "reached", "observe", "play_after_seek", "seek_end"].contains(event) else { replyHandler(nil, "invalid intent"); return }
        if event == "observe" { replyHandler(seek == number && seekFetched, nil); return }
        if event == "intent" {
            seek = number; seekTarget = row["target"] as? Double ?? 0; seekFetched = false
        }
        var safe: [String: Any] = ["phase": phase, "seek": number]
        for key in ["step", "target", "paused", "readyState", "seeked", "fetchObserved", "boundMs"] { safe[key] = row[key] }
        log.write(event, safe)
        if event == "seek_end" { seek = 0 }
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
            let target = seekTarget * Double(total)
            if seek != 0 && (Double(offset) <= target && target <= Double(end)
                || abs(Double(offset) - target) <= Double(total) * 0.05) { seekFetched = true }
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
