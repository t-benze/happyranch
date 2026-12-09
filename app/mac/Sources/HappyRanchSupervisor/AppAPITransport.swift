import Foundation
import CoreFoundation

/// Native-only selected-daemon transport. Neither request credentials nor URLs
/// are returned to JavaScript. Response events preserve upstream byte order.
public enum AppAPIEvent: Sendable {
    case response(Int, [String: String])
    case bytes(Data)
}

public enum AppAPIError: Error, Equatable, Sendable {
    /// Positive transport evidence that no HTTP request could have been sent.
    case notSent
    case unavailable, invalidResponse, cancelled, slowReader
}

public protocol AppAPITransport: Sendable {
    func attachmentTarget() -> any AppAPITransport
    func appRequest(method: String, target: String, headers: [String: String], body: Data) -> AppAPITransfer
    func attachmentRequest(target: String, headers: [String: String], empty: Bool, admission: @escaping @Sendable () -> Bool) -> AppAPITransfer
}

public extension AppAPITransport {
    func attachmentTarget() -> any AppAPITransport { self }
    func attachmentRequest(target: String, headers: [String: String], empty: Bool, admission: @escaping @Sendable () -> Bool) -> AppAPITransfer {
        guard admission() else { let transfer = AppAPITransfer(); transfer.cancel(); return transfer }
        return appRequest(method: "GET", target: target, headers: headers, body: Data())
    }
}

/// Credit follows queued events and the current consumer event, rather than
/// merely counting yields. A stopped consumer cannot accumulate large Data.
private final class AppAPIByteCredit: @unchecked Sendable {
    let lock = NSCondition()
    let limit: Int
    var items = 0
    var bytes = 0
    var peak = 0
    var stopped = false
    var waiter: (@Sendable (Bool) -> Void)?
    init(limit: Int) { self.limit = limit }
    // One raw receive can produce a header and a body event, each <=64 KiB.
    private var readable: Bool { items <= 30 && bytes <= limit - 131072 }
    func whenReadable(_ action: @escaping @Sendable (Bool) -> Void) {
        lock.lock()
        if stopped || readable {
            let ready = !stopped; lock.unlock(); action(ready)
        } else {
            precondition(waiter == nil); waiter = action; lock.unlock()
        }
    }
    func waitUntilReadable() -> Bool {
        lock.lock(); defer { lock.unlock() }
        while !stopped && !readable { lock.wait() }
        return !stopped
    }
    func reserve(_ count: Int) -> Bool {
        lock.withLock {
            guard !stopped, count <= 65536, count <= limit - bytes else { return false }
            items += 1; bytes += count; peak = max(peak, bytes); return true
        }
    }
    func release(_ count: Int) {
        lock.lock()
        bytes -= count; items -= 1
        let wake = readable ? waiter : nil
        if wake != nil { waiter = nil }
        lock.broadcast(); lock.unlock()
        wake?(true)
    }
    func stop() {
        lock.lock(); stopped = true
        let wake = waiter; waiter = nil
        lock.broadcast(); lock.unlock()
        wake?(false)
    }
}
private final class AppAPILease: @unchecked Sendable {
    let event: AppAPIEvent
    let count: Int
    let credit: AppAPIByteCredit
    init(_ event: AppAPIEvent, count: Int, credit: AppAPIByteCredit) {
        self.event = event; self.count = count; self.credit = credit
    }
    deinit { credit.release(count) }
}
public struct AppAPIEvents: AsyncSequence, Sendable {
    public typealias Element = AppAPIEvent
    fileprivate let stream: AsyncThrowingStream<AppAPILease, Error>
    fileprivate let retainCurrent: Bool
    public struct AsyncIterator: AsyncIteratorProtocol, @unchecked Sendable {
        fileprivate var inner: AsyncThrowingStream<AppAPILease, Error>.Iterator
        private var current: AppAPILease?
        private let retainCurrent: Bool
        fileprivate init(_ inner: AsyncThrowingStream<AppAPILease, Error>.Iterator, retainCurrent: Bool) {
            self.inner = inner; self.retainCurrent = retainCurrent
        }
        public mutating func next() async throws -> AppAPIEvent? {
            current = nil
            let lease = try await inner.next()
            if retainCurrent { current = lease }
            return lease?.event
        }
    }
    public func makeAsyncIterator() -> AsyncIterator { AsyncIterator(stream.makeAsyncIterator(), retainCurrent: retainCurrent) }
}

public final class AppAPITransfer: @unchecked Sendable {
    public static let maximumQueuedBytes = 2 * 1024 * 1024
    public static let attachmentQueuedBytes = 1024 * 1024
    public let events: AppAPIEvents
    private let continuation: AsyncThrowingStream<AppAPILease, Error>.Continuation
    private let credit: AppAPIByteCredit
    private let attachment: Bool
    private let lock = NSLock()
    private var ended = false
    private var requestStarted = false
    private var cancellation: (@Sendable () -> Void)?
    private let admission: @Sendable () -> Bool
    public init(attachment: Bool = false, admission: @escaping @Sendable () -> Bool = { true }) {
        self.admission = admission; self.attachment = attachment
        credit = AppAPIByteCredit(limit: attachment ? Self.attachmentQueuedBytes : Self.maximumQueuedBytes)
        let pair = AsyncThrowingStream<AppAPILease, Error>.makeStream(bufferingPolicy: .bufferingOldest(32))
        events = AppAPIEvents(stream: pair.stream, retainCurrent: attachment); continuation = pair.continuation
        continuation.onTermination = { [weak self] _ in self?.cancel() }
    }
    public var peakQueuedBytes: Int { credit.lock.withLock { credit.peak } }
    /// Network.framework readers park their next receive here. No queue or
    /// cooperative thread is blocked; cancellation wakes a parked callback.
    public func whenReadReady(_ action: @escaping @Sendable (Bool) -> Void) {
        if attachment { credit.whenReadable(action) } else { action(!isCancelled) }
    }
    /// Only the existing blocking managed-dial worker uses this condition wait.
    public func waitForReadCapacity() -> Bool {
        attachment ? credit.waitUntilReadable() : !isCancelled
    }
    public func onCancel(_ action: @escaping @Sendable () -> Void) {
        let run = lock.withLock { if ended { return true }; cancellation = action; return false }
        if run { action() }
    }
    public var isCancelled: Bool { lock.withLock { ended } }
    public func beginRequest() -> Bool {
        lock.withLock { guard !ended, !requestStarted, admission() else { return false }; requestStarted = true; return true }
    }
    public func connectionFailed() { finish(lock.withLock { requestStarted ? AppAPIError.unavailable : .notSent }) }
    public func emit(_ event: AppAPIEvent) {
        let count: Int
        switch event {
        case .bytes(let data): count = data.count
        case .response(_, let fields): count = fields.reduce(64) { $0 + $1.key.utf8.count + $1.value.utf8.count }
        }
        guard !isCancelled else { return }
        guard credit.reserve(count) else { finish(AppAPIError.slowReader); return }
        let owned: AppAPIEvent
        if case .bytes(let data) = event {
            // Data slices can retain a much larger backing allocation. Force a
            // bounded owned copy so byte credit counts the retained storage.
            owned = .bytes(data.isEmpty ? Data() : data.withUnsafeBytes { Data(bytes: $0.baseAddress!, count: $0.count) })
        } else { owned = event }
        let lease = AppAPILease(owned, count: count, credit: credit)
        if case .dropped = continuation.yield(lease) { finish(AppAPIError.slowReader) }
    }
    public func finish(_ error: Error? = nil) {
        let action: (@Sendable () -> Void)? = lock.withLock {
            guard !ended else { return nil }; ended = true
            defer { cancellation = nil }; return cancellation
        }
        credit.stop()
        if let error { continuation.finish(throwing: error) } else { continuation.finish() }
        action?()
    }
    public func cancel() { finish(AppAPIError.cancelled) }
}

/// Browser identity headers are never forwarded. Framing is generated natively.
public enum AppAPIHeaders {
    public static let request: Set<String> = ["accept", "accept-language", "content-type", "if-match",
        "if-none-match", "if-modified-since", "range", "last-event-id"]
    public static let response: Set<String> = ["content-type", "content-disposition", "content-range",
        "accept-ranges", "etag", "last-modified", "retry-after"]
    public static let attachmentResponse = response.union(["content-length", "content-encoding", "transfer-encoding"])
    public static func request(_ headers: [String: String], method: String, target: String) -> [String: String] {
        let path = String(target.split(separator: "?", maxSplits: 1)[0])
        var allowed: Set<String> = Self.request
        if method == "GET", AttachmentPolicy.privatePath(path) { allowed.insert("if-range") }
        let component = #"[A-Za-z0-9_-]+"#
        let capability = path.range(of: "^/api/v1/orgs/" + component + "/thread-file-capabilities$", options: .regularExpression) != nil
        let chunk = path.range(of: "^/api/v1/orgs/" + component + "/thread-file-operations/" + component + "/(check|store)/[0-9]+$", options: .regularExpression) != nil
        if method == "GET" && (AttachmentPolicy.privatePath(path) || capability) || method == "PUT" && chunk {
            allowed.insert("x-happyranch-file-proof")
        }
        return filtered(headers, allowed: allowed)
    }
    public static func filtered(_ headers: [String: String], allowed: Set<String>) -> [String: String] {
        let connection = Set((headers.first { $0.key.lowercased() == "connection" }?.value ?? "")
            .lowercased().split(separator: ",").map { $0.trimmingCharacters(in: .whitespaces) })
        return headers.reduce(into: [:]) { result, pair in
            let key = pair.key.lowercased()
            if allowed.contains(key), !connection.contains(key), !pair.value.contains("\r"), !pair.value.contains("\n") {
                result[key] = pair.value
            }
        }
    }
}

/// An already verified local daemon port; never follows redirects or proxies.
public final class LocalAppAPITransport: AppAPITransport, @unchecked Sendable {
    private let port: UInt16
    private let credential: any DaemonCredentialProvider
    private let pinLock = NSLock()
    private var firstCredential: String?
    public init(port: UInt16, credential: any DaemonCredentialProvider) {
        self.port = port; self.credential = credential
    }
    public func attachmentTarget() -> any AppAPITransport {
        let captured = pinLock.withLock { firstCredential }
        return PinnedAttachmentTransport { [self] target, headers, empty, admission in
            let transfer = AppAPITransfer(attachment: true, admission: admission)
            guard admission(), let captured else { transfer.finish(AttachmentFailure.ownerChanged); return transfer }
            // Return custody before touching the token file. A blocked lookup
            // owns no reader slot or Save worker after cancellation/timeout.
            DispatchQueue.global(qos: .utility).async { [self] in
                guard !transfer.isCancelled, admission() else { transfer.cancel(); return }
                do {
                    let token = try credential.credential()
                    guard !transfer.isCancelled, admission() else { transfer.cancel(); return }
                    guard token == captured else { throw AttachmentFailure.targetChanged }
                    _ = AttachmentLocalHTTP.request(port: port, target: target, headers: headers, token: captured,
                        empty: empty, admission: admission, transfer: transfer)
                } catch let failure as AttachmentFailure { transfer.finish(failure) }
                catch { transfer.finish(AttachmentFailure.authenticationRequired) }
            }
            return transfer
        }
    }
    public func attachmentRequest(target: String, headers: [String: String], empty: Bool, admission: @escaping @Sendable () -> Bool) -> AppAPITransfer {
        attachmentTarget().attachmentRequest(target: target, headers: headers, empty: empty, admission: admission)
    }
    public func appRequest(method: String, target: String, headers: [String: String], body: Data) -> AppAPITransfer {
        let transfer = AppAPITransfer()
        guard target.hasPrefix("/api/v1/"), !target.contains("\r"), !target.contains("\n"),
              let url = URL(string: "http://127.0.0.1:\(port)" + target),
              url.host == "127.0.0.1", url.port == Int(port), body.count <= 67108864 else {
            transfer.finish(AppAPIError.notSent); return transfer
        }
        do {
            var request = URLRequest(url: url)
            request.httpMethod = method; request.httpBody = body.isEmpty ? nil : body
            request.allHTTPHeaderFields = AppAPIHeaders.request(headers, method: method, target: target)
            let token = try credential.credential()
            guard !token.isEmpty, token.utf8.count <= 4096,
                  token.utf8.allSatisfy({ (33...126).contains($0) }) else { throw AppAPIError.unavailable }
            request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
            request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
            let configuration = URLSessionConfiguration.ephemeral
            configuration.connectionProxyDictionary = [:]; configuration.httpCookieStorage = nil
            configuration.urlCredentialStorage = nil; configuration.urlCache = nil
            configuration.timeoutIntervalForRequest = 3600; configuration.timeoutIntervalForResource = 3600
            let delegate = AppAPIDelegate(transfer) { [self] status in
                if target == "/api/v1/health", status == 200 {
                    pinLock.withLock { if firstCredential == nil { firstCredential = token } }
                }
            }
            let session = URLSession(configuration: configuration, delegate: delegate, delegateQueue: nil)
            let task = session.dataTask(with: request)
            transfer.onCancel { task.cancel(); session.invalidateAndCancel() }
            if transfer.beginRequest() { task.resume() }
        } catch { transfer.finish(AppAPIError.notSent) }
        return transfer
    }
}

private final class AppAPIDelegate: NSObject, URLSessionDataDelegate, @unchecked Sendable {
    let transfer: AppAPITransfer
    private var bodyBytes = 0
    private var events = false
    private let acceptedResponse: @Sendable (Int) -> Void
    init(_ transfer: AppAPITransfer, acceptedResponse: @escaping @Sendable (Int) -> Void) {
        self.transfer = transfer; self.acceptedResponse = acceptedResponse
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil); transfer.finish(AppAPIError.invalidResponse)
    }
    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                    completionHandler: @escaping @Sendable (URLSession.ResponseDisposition) -> Void) {
        guard let http = response as? HTTPURLResponse else { completionHandler(.cancel); return }
        let fields = http.allHeaderFields.reduce(into: [String: String]()) { out, pair in
            if let key = pair.key as? String, let value = pair.value as? String { out[key] = value }
        }
        events = http.value(forHTTPHeaderField: "Content-Type")?.split(separator: ";").first?.lowercased() == "text/event-stream"
        guard events || response.expectedContentLength <= 128 * 1024 * 1024 else {
            completionHandler(.cancel); transfer.finish(AppAPIError.invalidResponse); return
        }
        acceptedResponse(http.statusCode)
        transfer.emit(.response(http.statusCode, AppAPIHeaders.filtered(fields, allowed: AppAPIHeaders.response)))
        completionHandler(.allow)
    }
    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        guard events || data.count <= 128 * 1024 * 1024 - bodyBytes else {
            transfer.finish(AppAPIError.slowReader); return
        }
        if !events { bodyBytes += data.count }
        for offset in stride(from: 0, to: data.count, by: 65536) {
            transfer.emit(.bytes(data.subdata(in: offset..<min(offset + 65536, data.count))))
        }
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        // URLSession may have attempted a send after resume, including internal
        // connection retries. Without a proven no-send result, retain unknown.
        transfer.finish(error == nil ? nil : AppAPIError.unavailable); session.finishTasksAndInvalidate()
    }
}

/// The same selected-owner readiness observation gates scheme forwarding,
/// native document admission and the Connected monitor. Authorization remains
/// with the existing transports/checkAccess; this only evaluates readiness.
public struct AppAPIHealth: Sendable {
    public let state: String
    public let incompatibleSide: String
    public let contract: [String: Int]?

    public init(status: Int, data: Data) throws {
        guard status == 200 else { throw AppAPIError.unavailable }
        let object = try JSONSerialization.jsonObject(with: data) as? [String: Any]
        func integer(_ value: Any?) -> Int? {
            guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID(),
                  number.doubleValue == Double(number.intValue) else { return nil }
            return number.intValue
        }
        guard let values = object?["api_contract"] as? [String: Any],
              let current = integer(values["current"]), let minimum = integer(values["min_client"]) else {
            state = "incompatible"; incompatibleSide = "host"; contract = nil; return
        }
        contract = ["current": current, "min_client": minimum]
        incompatibleSide = minimum > 1 ? "app" : "host"
        if current < 1 || minimum > 1 { state = "incompatible" }
        else if (object?["update_busy"] as? [String: Any])?["busy"] as? Bool == true { state = "busy" }
        else { state = "ready" }
    }
    public func requireReady() throws {
        guard state == "ready" else { throw AppAPIError.unavailable }
    }
    public static func read(from transport: any AppAPITransport) async throws -> Self {
        let transfer = transport.appRequest(method: "GET", target: "/api/v1/health", headers: [:], body: Data())
        let deadline = Task { try await Task.sleep(for: .seconds(10)); transfer.cancel() }
        defer { deadline.cancel() }
        return try await withTaskCancellationHandler {
            var data = Data(), status = 0
            for try await event in transfer.events {
                try Task.checkCancellation()
                switch event {
                case .response(let code, _): status = code
                case .bytes(let chunk):
                    data.append(chunk)
                    guard data.count <= 65536 else { transfer.cancel(); throw AppAPIError.invalidResponse }
                }
            }
            try Task.checkCancellation()
            return try Self(status: status, data: data)
        } onCancel: { transfer.cancel() }
    }
}

/// Incremental HTTP/1 response framing for the existing pinned native remote
/// dial. SSE bytes leave this parser immediately, including partial frames.
public struct AppHTTPResponseParser {
    private var pending = Data()
    private var headersRead = false
    private var chunked = false
    private var remaining: Int?
    private var chunkRemaining: Int?
    private var chunkCRLF = false
    private var trailers = false
    private var events = false
    private var bodyBytes = 0
    private let bodyLimit = 128 * 1024 * 1024
    public private(set) var complete = false
    private let head: Bool
    private let attachmentEmpty: Bool?
    public init(head: Bool = false, attachmentEmpty: Bool? = nil) { self.head = head; self.attachmentEmpty = attachmentEmpty }

    private mutating func admitBody(_ count: Int) throws {
        guard events || count <= bodyLimit - bodyBytes else { throw AppAPIError.invalidResponse }
        if !events { bodyBytes += count }
    }

    public mutating func receive(_ data: Data, eof: Bool = false) throws -> [AppAPIEvent] {
        guard !complete else { if data.isEmpty { return [] }; throw AppAPIError.invalidResponse }
        pending.append(data)
        var events: [AppAPIEvent] = []
        if !headersRead {
            guard let end = pending.range(of: Data("\r\n\r\n".utf8)) else {
                guard pending.count <= 65536, !eof else { throw AppAPIError.invalidResponse }; return []
            }
            guard end.lowerBound <= 65536, let raw = String(data: pending[..<end.lowerBound], encoding: .utf8) else {
                throw AppAPIError.invalidResponse
            }
            let lines = raw.components(separatedBy: "\r\n"), statusLine = lines[0].split(separator: " ")
            guard statusLine.count >= 2, ["HTTP/1.1", "HTTP/1.0"].contains(String(statusLine[0])),
                  let status = Int(statusLine[1]), (200...599).contains(status),
                  !(300..<400).contains(status) || status == 304 else { throw AppAPIError.invalidResponse }
            var fields: [String: String] = [:]
            for line in lines.dropFirst() {
                guard let colon = line.firstIndex(of: ":"), colon != line.startIndex else { throw AppAPIError.invalidResponse }
                let name = line[..<colon].lowercased()
                let value = line[line.index(after: colon)...].trimmingCharacters(in: .whitespaces)
                guard name.utf8.allSatisfy({ (48...57).contains($0) || (65...90).contains($0) || (97...122).contains($0) || "!#$%&'*+-.^_`|~".utf8.contains($0) }),
                      value.utf8.allSatisfy({ $0 >= 32 && $0 <= 126 }) else { throw AppAPIError.invalidResponse }
                if let previous = fields[name] {
                    if attachmentEmpty != nil, name == "connection", previous.lowercased() == "close", value.lowercased() == "close" { continue }
                    guard attachmentEmpty == nil || !["etag", "content-range", "content-encoding"].contains(name) else { throw AppAPIError.invalidResponse }
                    guard !["content-length", "transfer-encoding", "content-type", "connection", "upgrade"].contains(name) else { throw AppAPIError.invalidResponse }
                    fields[name] = previous + ", " + value
                } else { fields[name] = value }
            }
            if let empty = attachmentEmpty, status == 200 || status == 206 {
                guard status == (empty ? 200 : 206), fields["transfer-encoding"] == nil,
                      fields["content-encoding", default: "identity"] == "identity",
                      let rawLength = fields["content-length"], let count = Int(rawLength),
                      count >= 0, count <= (empty ? 0 : AttachmentPolicy.sliceBytes) else { throw AppAPIError.invalidResponse }
            }
            if let encoding = fields["transfer-encoding"] {
                guard encoding.lowercased() == "chunked", fields["content-length"] == nil else { throw AppAPIError.invalidResponse }
                chunked = true
            }
            self.events = fields["content-type"]?.split(separator: ";", maxSplits: 1).first?.trimmingCharacters(in: .whitespaces).lowercased() == "text/event-stream"
            if let length = fields["content-length"] {
                guard !length.isEmpty, length.utf8.allSatisfy({ (48...57).contains($0) }),
                      let count = Int(length), head || status == 204 || status == 304 || self.events || count <= bodyLimit else { throw AppAPIError.invalidResponse }
                remaining = count
            }
            pending.removeSubrange(..<end.upperBound); headersRead = true
            events.append(.response(status, AppAPIHeaders.filtered(fields, allowed: attachmentEmpty == nil ? AppAPIHeaders.response : AppAPIHeaders.attachmentResponse)))
            if head || status == 204 || status == 304 { complete = true; pending.removeAll(); return events }
        }
        while !pending.isEmpty && !complete {
            if !chunked {
                let count = min(remaining ?? pending.count, pending.count)
                if count > 0 { try admitBody(count); events.append(.bytes(Data(pending.prefix(count)))); pending.removeFirst(count) }
                if let left = remaining { remaining = left - count; if remaining == 0 && attachmentEmpty == nil { complete = true } }
                break
            }
            if trailers {
                if pending.starts(with: Data("\r\n".utf8)) { pending.removeFirst(2); complete = true }
                else if pending.count >= 2 { throw AppAPIError.invalidResponse }
                break
            }
            if chunkCRLF {
                guard pending.count >= 2 else { break }
                guard pending.starts(with: Data("\r\n".utf8)) else { throw AppAPIError.invalidResponse }
                pending.removeFirst(2); chunkCRLF = false
            }
            if chunkRemaining == nil {
                guard let end = pending.range(of: Data("\r\n".utf8)) else {
                    guard pending.count <= 128 else { throw AppAPIError.invalidResponse }; break
                }
                guard end.lowerBound - pending.startIndex <= 128,
                      let line = String(data: pending[..<end.lowerBound], encoding: .ascii),
                      let number = line.split(separator: ";", maxSplits: 1).first,
                      !number.isEmpty, number.utf8.allSatisfy({ (48...57).contains($0) || (65...70).contains($0) || (97...102).contains($0) }),
                      let size = Int(number, radix: 16), self.events || size <= bodyLimit - bodyBytes else { throw AppAPIError.invalidResponse }
                pending.removeSubrange(..<end.upperBound)
                if size == 0 { trailers = true; continue }; chunkRemaining = size
            }
            if let left = chunkRemaining {
                let count = min(left, pending.count)
                if count > 0 { try admitBody(count); events.append(.bytes(Data(pending.prefix(count)))); pending.removeFirst(count) }
                chunkRemaining = left - count
                if chunkRemaining == 0 { chunkRemaining = nil; chunkCRLF = true }
            }
        }
        if attachmentEmpty != nil, remaining == 0, !pending.isEmpty { throw AppAPIError.invalidResponse }
        if !chunked && remaining == 0 && attachmentEmpty == nil { complete = true }
        if eof {
            if attachmentEmpty != nil, headersRead, !chunked, let remaining, remaining != 0 {
                throw AttachmentFailure.incompleteBody
            }
            guard headersRead, chunked ? complete : (remaining == nil || remaining == 0) else { throw AppAPIError.invalidResponse }
            complete = true
        }
        guard !complete || pending.isEmpty else { throw AppAPIError.invalidResponse }
        return events
    }
}

/// Immutable native selected-target closure shared by local and remote readers.
/// Authority remains native; this type never exposes its closure to JavaScript.
final class PinnedAttachmentTransport: AppAPITransport, @unchecked Sendable {
    let read: @Sendable (String, [String: String], Bool, @escaping @Sendable () -> Bool) -> AppAPITransfer
    init(_ read: @escaping @Sendable (String, [String: String], Bool, @escaping @Sendable () -> Bool) -> AppAPITransfer) { self.read = read }
    func appRequest(method: String, target: String, headers: [String: String], body: Data) -> AppAPITransfer {
        let transfer = AppAPITransfer(); transfer.finish(AppAPIError.notSent); return transfer
    }
    func attachmentRequest(target: String, headers: [String: String], empty: Bool, admission: @escaping @Sendable () -> Bool) -> AppAPITransfer {
        read(target, headers, empty, admission)
    }
}
