import AppKit
import CryptoKit
import HappyRanchSupervisor

@MainActor
protocol AttachmentSaveUI: AnyObject, Sendable {
    func choose(name: String, chinese: Bool, reply: @escaping @Sendable (URL?) -> Void)
    func replace(name: String, chinese: Bool, reply: @escaping @Sendable (Bool) -> Void)
    func dismiss()
}

/// NSSavePanel's system question does not return an inode/metadata snapshot.
/// Keep it, then take our snapshot and ask our own question for an existing file.
@MainActor
final class AttachmentSavePanel: AttachmentSaveUI {
    private weak var window: NSWindow?
    private var panel: NSSavePanel?
    private var alert: NSAlert?
    init(window: NSWindow?) { self.window = window }
    func choose(name: String, chinese: Bool, reply: @escaping @Sendable (URL?) -> Void) {
        let panel = NSSavePanel(); self.panel = panel
        panel.title = chinese ? "保存附件" : "Save attachment"
        panel.nameFieldStringValue = AttachmentPolicy.safeName(name)
        panel.canCreateDirectories = true
        let completed: (NSApplication.ModalResponse) -> Void = { [weak self, weak panel] response in
            let url = response == .OK ? panel?.url : nil
            self?.panel = nil; reply(url)
        }
        if let window { panel.beginSheetModal(for: window, completionHandler: completed) }
        else { panel.begin(completionHandler: completed) }
    }
    func replace(name: String, chinese: Bool, reply: @escaping @Sendable (Bool) -> Void) {
        let alert = NSAlert(); self.alert = alert
        alert.messageText = chinese ? "替换此文件？" : "Replace this file?"
        alert.informativeText = name
        alert.addButton(withTitle: chinese ? "保留现有文件" : "Keep existing file")
        alert.addButton(withTitle: chinese ? "替换" : "Replace")
        // First/default button preserves the existing file. Never runModal:
        // XCTest has no display, and shutdown cannot rely on a sheet callback.
        guard let window else { self.alert = nil; reply(false); return }
        alert.beginSheetModal(for: window) { [weak self] response in
            self?.alert = nil; reply(response == .alertSecondButtonReturn)
        }
    }
    func dismiss() {
        panel?.cancel(nil); panel = nil
        if let alert, let parent = alert.window.sheetParent { parent.endSheet(alert.window, returnCode: .cancel) }
        alert = nil
    }
}

private final class AttachmentSaveProgress: @unchecked Sendable {
    private let lock = NSLock()
    private var queued = false
    private var latest = (0, 0)
    private let deliver: @MainActor @Sendable (Int, Int) -> Void
    init(_ deliver: @escaping @MainActor @Sendable (Int, Int) -> Void) { self.deliver = deliver }
    func publish(_ bytes: Int, _ total: Int) {
        let schedule = lock.withLock { latest = (bytes, total); if queued { return false }; queued = true; return true }
        if schedule {
            Task { @MainActor [self] in
                let value = lock.withLock { queued = false; return latest }
                deliver(value.0, value.1)
            }
        }
    }
}

/// All mutable disk/hash custody is confined to this Save's file queue. The
/// coordinator holds only Sendable values across awaits, never a descriptor.
private final class AttachmentSaveDisk: @unchecked Sendable {
    private let queue = AttachmentFileQueue()
    private var destination: AttachmentDestination?
    private var file: AttachmentFile?
    private var count = 0
    private var hash = SHA256()
    func snapshot(_ url: URL, state: AttachmentSaveState) async throws -> (String, Bool) {
        try await queue.run { [self] in
            try state.check()
            destination = try AttachmentDestination(url: url)
            try state.check()
            return (destination!.name, destination!.consent != nil)
        }
    }
    func open(state: AttachmentSaveState) async throws {
        try await queue.run { [self] in
            try state.check()
            file = try AttachmentFile(destination!); destination = nil
            try file!.probe(); try state.check()
        }
    }
    func discardSnapshot() async throws {
        try await queue.run { [self] in destination = nil }
    }
    func write(_ data: Data, state: AttachmentSaveState) async throws -> Int {
        try await queue.run { [self] in
            try file!.write(data, check: state.check, didWrite: { count += $0 })
            hash.update(data: data)
            return count
        }
    }
    func publish(identity: AttachmentSlice, state: AttachmentSaveState) async throws {
        try await queue.run { [self] in
            let downloadedTag = "\"sha256-" + hash.finalize().map { String(format: "%02x", $0) }.joined() + "\""
            guard count == identity.total,
                  identity.etag == downloadedTag else {
                throw AttachmentFailure.sourceChanged
            }
            var diskHash = SHA256()
            try file!.seal(count: count, check: state.check, consume: { diskHash.update(data: $0) }, valid: {
                "\"sha256-" + diskHash.finalize().map { String(format: "%02x", $0) }.joined() + "\"" == identity.etag
            })
            try state.beginPublish()
            try file!.publish()
        }
    }
    func finish() async throws -> Int {
        try await queue.run { [self] in
            defer { file = nil; destination = nil }
            try file?.finish()
            return count
        }
    }
}

@MainActor
final class AttachmentSaveBridge {
    private var active: (String, AttachmentSaveState, any AttachmentSaveUI)?
    private var seen: Set<String> = []
    var makeUI: (NSWindow?) -> any AttachmentSaveUI = { AttachmentSavePanel(window: $0) }
    func retire(_ reason: AttachmentFailure) {
        if reason == .documentChanged || reason == .appClosed { seen.removeAll() }
        guard let operation = active else { return }
        operation.1.cancel(reason) // Native wake happens before optional dismissal.
        // cancel() and beginPublish() arbitrate under the state's lock. A
        // publishing winner retains the bridge until its disk reconciliation.
        if operation.1.reason != nil { active = nil }
        operation.2.dismiss()
    }
    func cancel(_ id: String) {
        guard let operation = active, operation.0 == id else { return }
        operation.1.cancel()
        if operation.1.reason != nil { active = nil }
        operation.2.dismiss()
    }
    func start(_ request: AttachmentSaveRequest, transport: any AppAPITransport, window: NSWindow?, chinese: Bool,
               current: @escaping @MainActor @Sendable () -> Bool,
               progress: @escaping @MainActor @Sendable (String) -> Void,
               reply: @escaping @MainActor @Sendable (Any?, String?) -> Void) throws {
        guard !seen.contains(request.id) else { throw AttachmentFailure.invalidRequest }
        guard active == nil, seen.count < 256 else { throw AttachmentFailure.busy }
        let state = AttachmentSaveState(), ui = makeUI(window)
        let reader = try AttachmentRangeReader(transport: transport, path: request.path, state: state)
        seen.insert(request.id); active = (request.id, state, ui)
        let updates = AttachmentSaveProgress { bytes, total in
            guard current(), state.reason == nil, state.phase != .finished else { return }
            progress(Self.json(["version": 1, "requestId": request.id, "bytes": bytes, "total": total]))
        }
        // Only native values enter the worker. Every UI request is fire-and-
        // forget; the worker waits on a native decision cancelled off MainActor.
        try AttachmentSaveWorkers.shared.start(state) { [weak self] in
            var count = 0, failure: AttachmentFailure?
            let disk = AttachmentSaveDisk()
            do {
                while true {
                    try state.transition(.panel)
                    let (selectionID, selection): (UUID, AttachmentDecision<URL?>) = state.decision()
                    Task { @MainActor in
                        guard state.reason == nil else { return }
                        ui.choose(name: request.name, chinese: chinese) { selection.settle(.success($0)) }
                    }
                    let selected = try await selection.wait(); state.removeDecision(selectionID)
                    guard let selected else { throw AttachmentFailure.cancelled }
                    try state.transition(.snapshot)
                    let snapshot = try await disk.snapshot(selected, state: state)
                    try state.check()
                    if snapshot.1 {
                        try state.transition(.question)
                        let (questionID, question): (UUID, AttachmentDecision<Bool>) = state.decision()
                        let snapshotName = snapshot.0
                        Task { @MainActor in
                            guard state.reason == nil else { return }
                            ui.replace(name: snapshotName, chinese: chinese) { question.settle(.success($0)) }
                        }
                        let accepted = try await question.wait(); state.removeDecision(questionID)
                        try state.check()
                        if !accepted { try await disk.discardSnapshot(); continue }
                    }
                    break
                }
                try state.check()
                try await disk.open(state: state)
                repeat {
                    // The slice is released at the end of this scope BEFORE
                    // requesting another one; hashing and writes do not copy it.
                    let data = try await reader.read(offset: count, empty: request.size == 0)
                    count = try await disk.write(data, state: state)
                    updates.publish(count, reader.identity!.total)
                } while count < reader.identity!.total
                try await disk.publish(identity: reader.identity!, state: state)
            } catch let error as AttachmentFailure { failure = error }
            catch { failure = .saveFailed }
            do { count = try await disk.finish() }
            catch let error as AttachmentFailure {
                if failure != .filesystemUnsupported && failure != .saveUncertain { failure = error }
            } catch {
                if failure != .filesystemUnsupported && failure != .saveUncertain { failure = .cleanupUncertain }
            }
            let result = Self.json(["version": 1, "requestId": request.id,
                "result": failure == nil ? "saved" : failure == .cancelled ? "cancelled" : "failed",
                "code": failure.map { $0.rawValue as Any } ?? NSNull(), "bytes": count,
                "total": reader.identity.map { $0.total as Any } ?? NSNull()])
            Task { @MainActor in
                if let self, self.active?.1 === state { self.active = nil; ui.dismiss() }
                if current(), state.reason != .appClosed { reply(result, nil) }
            }
        }
    }
    nonisolated private static func json(_ object: [String: Any]) -> String {
        String(decoding: (try? JSONSerialization.data(withJSONObject: object)) ?? Data(), as: UTF8.self)
    }
}
