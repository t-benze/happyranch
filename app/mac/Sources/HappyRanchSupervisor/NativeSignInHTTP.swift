import Foundation

/// No automatic redirect may move native proof or credentials to another URL.
private final class NativeSignInRedirectPolicy: NSObject, URLSessionTaskDelegate, Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

actor NativeSignInHTTP {
    private let configuration: NativeSignInConfiguration
    private let session: URLSession

    init(configuration: NativeSignInConfiguration) {
        self.configuration = configuration
        let options = URLSessionConfiguration.ephemeral
        options.httpShouldSetCookies = false
        options.httpCookieStorage = nil
        options.urlCredentialStorage = nil
        options.urlCache = nil
        options.timeoutIntervalForRequest = 30
        options.timeoutIntervalForResource = 30
        self.session = URLSession(configuration: options, delegate: NativeSignInRedirectPolicy(), delegateQueue: nil)
    }

    /// Fixed paths only; access is exactly one header, refresh is body-only.
    func post(_ path: String, json: [String: String], access: String? = nil) async throws -> Data {
        guard ["/auth/native/start", "/auth/native/exchange", "/auth/native/refresh", "/auth/native/logout"].contains(path),
              let url = URL(string: configuration.origin + path) else { throw NativeSignInFailure.invalidResponse }
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData)
        request.httpMethod = "POST"
        request.httpShouldHandleCookies = false
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if let access {
            guard NativeSignInProtocol.envelope(access, refresh: false) != nil else { throw NativeSignInFailure.signInAgain }
            request.setValue("Bearer " + access, forHTTPHeaderField: "Authorization")
        }
        var body = try JSONEncoder().encode(json)
        defer {
            body.resetBytes(in: 0..<body.count)
            request.httpBody = nil
        }
        request.httpBody = body
        do {
            let (bytes, response) = try await session.bytes(for: request)
            guard let response = response as? HTTPURLResponse else { throw NativeSignInFailure.authorizationUnavailable }
            var data = Data()
            defer { data.resetBytes(in: 0..<data.count) }
            for try await byte in bytes {
                guard data.count < 8192 else { throw NativeSignInFailure.authorizationUnavailable }
                data.append(byte)
            }
            let expected = path == "/auth/native/start" ? 201 : path == "/auth/native/logout" ? 204 : 200
            guard response.statusCode == expected else {
                throw NativeSignInFailure.response(status: response.statusCode, body: data,
                                                   refreshing: path == "/auth/native/refresh")
            }
            if expected == 204 { return Data() }
            guard !data.isEmpty, response.mimeType?.lowercased() == "application/json",
                  (try? JSONSerialization.jsonObject(with: data)) is [String: Any] else {
                throw NativeSignInFailure.authorizationUnavailable
            }
            return data
        } catch { throw NativeSignInFailure.transport(error) }
    }
}
