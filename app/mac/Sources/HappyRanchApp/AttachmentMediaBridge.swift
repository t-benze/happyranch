import Foundation
import WebKit
import HappyRanchSupervisor

/// Native resource custody for the gated Main media adapter. WebKit owns its
/// decoder/cache; didReceive is not a consumer-credit acknowledgement.
@MainActor
final class AttachmentMediaBridge {
    @MainActor
    private final class Registration {
        let id: String
        let request: AttachmentMediaRequest
        let transport: any AppAPITransport
        weak var view: WKWebView?
        let current: @MainActor () -> Bool
        var retired = false
        var metadata = true
        var initialBytes = 0
        var active: (any WKURLSchemeTask)?
        var pending: (any WKURLSchemeTask)?
        var state: AttachmentSaveState?
        var worker: Task<Void, Never>?
        init(id: String, request: AttachmentMediaRequest, transport: any AppAPITransport,
             view: WKWebView, current: @escaping @MainActor () -> Bool) {
            self.id = id; self.request = request; self.transport = transport.attachmentTarget()
            self.view = view; self.current = current
        }
    }
    private var registrations: [String: Registration] = [:]
    #if ATTACHMENT_MEDIA_QUALIFICATION
    // The entire observer and its call sites are absent from shipping builds.
    var observe: ((String, [String: Any]) -> Void)?
    func qualificationSnapshot() -> [String: Any] {
        ["pending": registrations.values.filter { $0.active != nil || $0.pending != nil }.count,
         "workers": registrations.values.filter { $0.worker != nil }.count]
    }
    #endif

    func register(_ request: AttachmentMediaRequest, transport: any AppAPITransport, view: WKWebView,
                  current: @escaping @MainActor () -> Bool) throws -> (id: String, url: String) {
        guard current() else { throw AttachmentFailure.documentChanged }
        for entry in Array(registrations.values) where entry.view == nil || !entry.current() {
            retire(entry, reason: .documentChanged)
        }
        // Retired but draining workers still occupy their registration slot.
        guard registrations.count < 4 else { throw AttachmentFailure.busy }
        let id = UUID().uuidString.lowercased()
        registrations[id] = Registration(id: id, request: request, transport: transport, view: view, current: current)
        return (id, AppSchemeRoute.origin + "/_attachment-media/" + id)
    }
    func intent(_ id: String, _ intent: String) throws {
        guard let entry = registrations[id], !entry.retired, entry.current() else { throw AttachmentFailure.documentChanged }
        guard ["play", "pause", "seek", "retire"].contains(intent) else { throw AttachmentFailure.invalidRequest }
        if intent == "retire" { retire(entry, reason: .cancelled); return }
        if intent == "play" || intent == "seek" { entry.metadata = false }
        // Pause/seek invalidate native completions as well as the page's intent.
        if intent != "play" { cancel(entry, reason: .cancelled) }
    }
    func retireAll(_ reason: AttachmentFailure) {
        for entry in Array(registrations.values) { retire(entry, reason: reason) }
    }
    private func retire(_ entry: Registration, reason: AttachmentFailure) {
        entry.retired = true; cancel(entry, reason: reason)
        if entry.worker == nil { registrations.removeValue(forKey: entry.id) }
    }
    private func cancel(_ entry: Registration, reason: AttachmentFailure) {
        let tasks = [entry.active, entry.pending].compactMap { $0 }
        entry.active = nil; entry.pending = nil
        entry.state?.cancel(reason)
        // WebKit classifies custom Swift errors as general network failures.
        for task in tasks { task.didFailWithError(URLError(.cancelled)) }
    }
    func start(_ view: WKWebView, task: any WKURLSchemeTask) {
        do {
            guard let url = task.request.url, let route = try? AppSchemeRoute(url),
                  url.query == nil, route.path.hasPrefix("/_attachment-media/"),
                  let entry = registrations[String(route.path.dropFirst("/_attachment-media/".count))],
                  !entry.retired, entry.view === view, entry.current() else { throw AttachmentFailure.documentChanged }
            let method = task.request.httpMethod ?? "GET"
            guard method == "GET" || method == "HEAD" else { throw AttachmentFailure.invalidRequest }
            if let tag = task.request.value(forHTTPHeaderField: "If-Range"), tag != entry.request.identity.etag {
                throw AttachmentFailure.sourceChanged
            }
            _ = try AttachmentMediaRange(task.request.value(forHTTPHeaderField: "Range"), total: entry.request.identity.total)
            if method == "HEAD" {
                task.didReceive(try response(task, entry: entry, range: nil)); task.didFinish(); return
            }
            // No unbounded task queue: keep only the newest pending engine
            // request; its predecessor must drain before the next read starts.
            if let pending = entry.pending { pending.didFailWithError(URLError(.cancelled)) }
            entry.pending = task
            if let active = entry.active {
                entry.active = nil; entry.state?.cancel(); active.didFailWithError(URLError(.cancelled))
            }
            launch(entry)
        } catch { task.didFailWithError(error) }
    }
    @discardableResult
    func stop(_ task: any WKURLSchemeTask) -> Bool {
        for entry in registrations.values {
            if entry.pending.map({ ObjectIdentifier($0) == ObjectIdentifier(task) }) == true {
                entry.pending = nil; return true
            }
            if entry.active.map({ ObjectIdentifier($0) == ObjectIdentifier(task) }) == true {
                entry.active = nil; entry.state?.cancel(); return true
            }
        }
        return false
    }
    private func response(_ task: any WKURLSchemeTask, entry: Registration, range: AttachmentMediaRange?) throws -> HTTPURLResponse {
        let identity = entry.request.identity
        var fields = ["Content-Type": entry.request.mime, "ETag": identity.etag,
                      "Accept-Ranges": "bytes", "Cache-Control": "no-store",
                      "Content-Length": String(range?.length ?? identity.total)]
        if let range { fields["Content-Range"] = "bytes \(range.offset)-\(range.offset + range.length - 1)/\(identity.total)" }
        guard let url = task.request.url,
              let response = HTTPURLResponse(url: url, statusCode: range == nil ? 200 : 206, httpVersion: "HTTP/1.1", headerFields: fields) else {
            throw AttachmentFailure.invalidRequest
        }
        return response
    }
    private func launch(_ entry: Registration) {
        guard !entry.retired, entry.worker == nil, let task = entry.pending else { return }
        guard entry.view != nil, entry.current() else { retire(entry, reason: .documentChanged); return }
        entry.pending = nil; entry.active = task
        let state = AttachmentSaveState(); entry.state = state
        entry.worker = Task { [self, entry] in
            defer {
                if entry.view == nil || !entry.current() { retire(entry, reason: .documentChanged) }
                state.finish(); entry.state = nil; entry.worker = nil
                if entry.retired { registrations.removeValue(forKey: entry.id) }
                else { launch(entry) }
            }
            let key = ObjectIdentifier(task)
            let owns: @MainActor () -> Bool = { entry.active.map { ObjectIdentifier($0) == key } == true && !entry.retired && entry.current() }
            do {
                let range = try AttachmentMediaRange(task.request.value(forHTTPHeaderField: "Range"), total: entry.request.identity.total)
                guard !entry.metadata || range.length <= 8 * 1024 * 1024 - entry.initialBytes else { throw AttachmentFailure.invalidResponse }
                #if ATTACHMENT_MEDIA_QUALIFICATION
                let rawRange = (task.request.value(forHTTPHeaderField: "Range") ?? "bytes=0-").dropFirst(6)
                    .split(separator: "-", omittingEmptySubsequences: false)
                let requestedEnd = rawRange.first?.isEmpty == true ? entry.request.identity.total - 1
                    : rawRange.last.flatMap { Int($0) } ?? entry.request.identity.total - 1
                let facts: [String: Any] = ["request": UUID().uuidString, "offset": range.offset,
                    "end": range.offset + range.length - 1, "total": entry.request.identity.total,
                    "requestedEnd": requestedEnd]
                observe?("request", facts)
                #endif
                let reader = try AttachmentRangeReader(transport: entry.transport, path: entry.request.path, state: state, identity: entry.request.identity)
                let data = try await reader.read(offset: range.offset, size: range.length)
                try state.check()
                guard owns() else { return }
                if entry.metadata { entry.initialBytes += data.count }
                task.didReceive(try response(task, entry: entry, range: range))
                #if ATTACHMENT_MEDIA_QUALIFICATION
                observe?("slice", facts)
                #endif
                guard owns() else { return }
                task.didReceive(data)
                #if ATTACHMENT_MEDIA_QUALIFICATION
                var served = facts; served["bytes"] = data.count; observe?("served", served)
                #endif
                guard owns() else { return }
                entry.active = nil // Claim once before entering WebKit completion.
                task.didFinish()
            } catch {
                if owns() { entry.active = nil; task.didFailWithError(error) }
                if let failure = error as? AttachmentFailure,
                   [.authenticationRequired, .accessDenied, .notFound, .sourceChanged].contains(failure) {
                    retire(entry, reason: failure)
                }
            }
        }
        if let worker = entry.worker { state.installWorker(worker) }
    }
}
