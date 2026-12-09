import Foundation
import Network

/// Attachment-only raw local framing. URLSession merges duplicate fields and
/// hides bytes after Content-Length, so it cannot certify this wire contract.
/// Ordinary local API traffic keeps its existing URLSession path.
enum AttachmentLocalHTTP {
    static func request(port: UInt16, target: String, headers: [String: String], token: String, empty: Bool, admission: @escaping @Sendable () -> Bool, transfer: AppAPITransfer) -> AppAPITransfer {
        guard !transfer.isCancelled, admission() else { transfer.cancel(); return transfer }
        let path = String(target.split(separator: "?", maxSplits: 1)[0])
        guard AttachmentPolicy.privatePath(path), target == path + "?agent=founder" else {
            transfer.finish(AppAPIError.notSent); return transfer
        }
        var text = "GET \(target) HTTP/1.1\r\nHost: 127.0.0.1:\(port)\r\n"
        for (name, value) in AppAPIHeaders.request(headers, method: "GET", target: target) { text += "\(name): \(value)\r\n" }
        text += "Authorization: Bearer \(token)\r\nAccept-Encoding: identity\r\nConnection: close\r\n\r\n"
        let parameters = NWParameters.tcp
        parameters.requiredInterfaceType = .loopback
        let connection = NWConnection(host: "127.0.0.1", port: NWEndpoint.Port(rawValue: port)!, using: parameters)
        let reader = AttachmentHTTPReceiver(transfer, empty: empty)
        transfer.onCancel { connection.cancel() }
        let request = Data(text.utf8)
        connection.stateUpdateHandler = { state in
            switch state {
            case .ready:
                guard transfer.beginRequest() else { return }
                connection.send(content: request, completion: .contentProcessed { error in
                    if error != nil { transfer.finish(AppAPIError.unavailable) }
                    else { reader.receive(from: connection) }
                })
            case .failed: transfer.connectionFailed()
            default: break
            }
        }
        guard !transfer.isCancelled, admission() else { transfer.cancel(); return transfer }
        connection.start(queue: DispatchQueue(label: "com.happyranch.attachment-local"))
        return transfer
    }
}

private final class AttachmentHTTPReceiver: @unchecked Sendable {
    private let transfer: AppAPITransfer
    private var parser: AppHTTPResponseParser
    init(_ transfer: AppAPITransfer, empty: Bool) { self.transfer = transfer; parser = AppHTTPResponseParser(attachmentEmpty: empty) }
    func receive(from connection: NWConnection) {
        transfer.whenReadReady { [self] ready in
            guard ready, !transfer.isCancelled else { return }
            connection.receive(minimumIncompleteLength: 1, maximumLength: 65536) { [self] data, _, complete, error in
            guard error == nil else { transfer.finish(AppAPIError.unavailable); return }
            do {
                for event in try parser.receive(data ?? Data(), eof: complete) { transfer.emit(event) }
                if parser.complete { transfer.finish() }
                else { receive(from: connection) }
            } catch { transfer.finish((error as? AttachmentFailure).map { $0 as Error } ?? AppAPIError.invalidResponse) }
            }
        }
    }
}
