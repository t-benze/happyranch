import XCTest
import Foundation
@testable import HappyRanchSupervisor

final class NativeSignInProtocolTests: XCTestCase {
    private let start = "nsi_aaaaaaaaaaaaaaaaaaaaaaaaaa"
    private let secret = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
    private let verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    private let attempt = UUID(uuidString: "00000000-0000-0000-0000-000000000001")!

    func testExchangeFrameGoldenBytes() throws {
        let actual = try NativeSignInProtocol.exchangeFrame(configuration: .test, startID: start,
            code: secret, verifier: verifier, state: secret,
            callback: "http://127.0.0.1:49152/happyranch/signin/callback", installationKey: secret)
        // Literal protocol fixture, independently transcribed from Services M4.
        let expected = """
        HappyRanch.NativeExchange.v1
        test
        https://test.happyranch.ai
        POST
        /auth/native/exchange
        nsi_aaaaaaaaaaaaaaaaaaaaaaaaaa
        AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
        dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk
        AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
        http://127.0.0.1:49152/happyranch/signin/callback
        AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA
        """ + "\n"
        XCTAssertEqual(actual, Data(expected.utf8))
        XCTAssertEqual(actual.filter { $0 == 10 }.count, 11)
        XCTAssertEqual(actual.last, 10)
        XCTAssertFalse(actual.contains(13))
    }

    func testS256RFC7636AppendixB() {
        XCTAssertEqual(NativeSignInProtocol.challenge(verifier), "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM")
    }

    func testLabelUTF8AndControlBoundaries() {
        for label in ["", String(repeating: "a", count: 128), String(repeating: "é", count: 64)] {
            XCTAssertTrue(NativeSignInProtocol.validLabel(label))
        }
        for label in [String(repeating: "a", count: 129), String(repeating: "é", count: 65),
                      "line\nbreak", "tab\t", "nul\u{0}", "del\u{7f}", "c1\u{85}"] {
            XCTAssertFalse(NativeSignInProtocol.validLabel(label))
        }
    }

    func testRandomVerifierAndStateEncoding() throws {
        let verifier = try NativeSignInProtocol.randomValue()
        let state = try NativeSignInProtocol.randomValue()
        for value in [verifier, state] {
            XCTAssertEqual(value.utf8.count, 43)
            XCTAssertTrue(value.utf8.allSatisfy {
                (65...90).contains($0) || (97...122).contains($0) || (48...57).contains($0) || $0 == 45 || $0 == 95
            })
            XCTAssertTrue(NativeSignInProtocol.isBase64URL(value))
        }
        XCTAssertNotEqual(verifier, state)
        XCTAssertFalse(NativeSignInProtocol.isBase64URL(String(repeating: "A", count: 42) + "B"))
    }

    func testCallbackURLCanonicalPorts() throws {
        for port in [UInt16(1), 49152, 65535] {
            XCTAssertEqual(try NativeSignInProtocol.callback(port: port),
                           "http://127.0.0.1:\(port)/happyranch/signin/callback")
        }
        XCTAssertThrowsError(try NativeSignInProtocol.callback(port: 0))
        for callback in [
            "http://localhost:49152/happyranch/signin/callback",
            "http://127.0.0.1:049152/happyranch/signin/callback",
            "http://127.0.0.1:0/happyranch/signin/callback",
            "http://127.0.0.1:65536/happyranch/signin/callback",
            "http://[::1]:49152/happyranch/signin/callback",
            "http://127.0.0.1:49152/happyranch/signin/callback#extra",
        ] {
            XCTAssertThrowsError(try NativeSignInProtocol.exchangeFrame(configuration: .test, startID: start,
                code: secret, verifier: verifier, state: secret, callback: callback, installationKey: secret), callback)
        }
    }

    private func request(_ target: String, method: String = "GET", host: String = "127.0.0.1:49152",
                         extra: String = "") -> Data {
        Data("\(method) \(target) HTTP/1.1\r\nHost: \(host)\r\n\(extra)\r\n".utf8)
    }

    private func parse(_ bytes: Data, active: Bool = true, current: UUID? = nil) -> String? {
        NativeSignInProtocol.callbackCode(bytes, port: 49152, expectedState: secret, active: active,
            generation: current ?? attempt, expectedGeneration: attempt)
    }

    func testCallbackAcceptsOnlyBoundActiveAttempt() {
        let target = "/happyranch/signin/callback?code=\(secret)&state=\(secret)"
        let valid = request(target)
        XCTAssertEqual(parse(valid), secret)
        XCTAssertEqual(parse(request("/happyranch/signin/callback?state=\(secret)&code=\(secret)")), secret)
        XCTAssertNil(parse(valid, active: false))
        XCTAssertNil(parse(valid, current: UUID(uuidString: "00000000-0000-0000-0000-000000000002")!))
        XCTAssertTrue(NativeSignInProtocol.constantTimeEqual(secret, secret))
        XCTAssertFalse(NativeSignInProtocol.constantTimeEqual(secret, "B" + secret.dropFirst()))
        XCTAssertFalse(NativeSignInProtocol.constantTimeEqual(secret, String(secret.dropLast())))
    }

    func testCallbackRejectsMalformedRequestsWithoutConsumingAttempt() {
        let path = "/happyranch/signin/callback"
        let target = "\(path)?code=\(secret)&state=\(secret)"
        let badTargets = [
            path, path + "/", path + "/?code=\(secret)&state=\(secret)",
            "/happyranch/signin/%63allback?code=\(secret)&state=\(secret)",
            target + "&extra=x", target + "&code=\(secret)", target + "&state=\(secret)",
            "\(path)?code=\(secret)", "\(path)?state=\(secret)",
            "\(path)?Code=\(secret)&state=\(secret)", target + "#fragment",
            "\(path)?code=\(secret)=&state=\(secret)", "\(path)?code=%41\(secret.dropFirst())&state=\(secret)",
            "\(path)?code=\(secret.dropLast())&state=\(secret)",
            "\(path)?code=\(secret)&state=B\(secret.dropFirst())",
            "http://127.0.0.1:49152" + target, target + "&",
        ]
        for target in badTargets { XCTAssertNil(parse(request(target)), target) }
        for method in ["POST", "HEAD", "get", "OPTIONS"] {
            XCTAssertNil(parse(request(target, method: method)), method)
        }
        for host in ["localhost:49152", "127.0.0.1:049152", "127.0.0.1:49153", "[::1]:49152"] {
            XCTAssertNil(parse(request(target, host: host)), host)
        }
        for extra in ["Host: 127.0.0.1:49152\r\n", "Transfer-Encoding: chunked\r\n", "Content-Length: 1\r\n"] {
            XCTAssertNil(parse(request(target, extra: extra)), extra)
        }
        XCTAssertNil(parse(Data("GET \(target) HTTP/1.1\r\n\r\n".utf8)))
        XCTAssertNil(parse(Data("GET \(target) HTTP/1.0\r\nHost: 127.0.0.1:49152\r\n\r\n".utf8)))
        XCTAssertNil(parse(Data("GET \(target) HTTP/1.1\nHost: 127.0.0.1:49152\n\n".utf8)))
        XCTAssertNil(parse(request(target, extra: "X-Pad: \(String(repeating: "a", count: 4096))\r\n")))
        XCTAssertNil(parse(request(target) + Data("body".utf8)))
        XCTAssertEqual(parse(request(target)), secret, "A refused request must leave the valid callback admissible")
    }

    func testCredentialEnvelopeValidation() {
        let session = "sess_aaaaaaaaaaaaaaaaaaaaaaaaaa"
        let family = "rfam_aaaaaaaaaaaaaaaaaaaaaaaaaa"
        XCTAssertEqual(NativeSignInProtocol.envelope("hrna1.\(session).1.\(secret)", refresh: false)?.id, session)
        XCTAssertEqual(NativeSignInProtocol.envelope("hrnr1.\(family).18446744073709551615.\(secret)", refresh: true)?.generation, UInt64.max)
        for bad in [
            "hrnr1.\(family).1.\(secret)", "hrna1.\(family).1.\(secret)",
            "hrna1.\(session).0.\(secret)", "hrna1.\(session).01.\(secret)",
            "hrna1.\(session).+1.\(secret)", "hrna1.\(session).18446744073709551616.\(secret)",
            "hrna1.SESS_aaaaaaaaaaaaaaaaaaaaaaaaaa.1.\(secret)",
            "hrna1.sess_aaaaaaaaaaaaaaaaaaaaaaaaab.1.\(secret)",
            "hrna1.\(session).1.\(secret)=", "hrna1.\(session).1.\(secret).extra",
            "hrna1.\(session).1." + String(repeating: "A", count: 257),
            "hrna1.\(session).1.\(secret.dropLast())é",
        ] { XCTAssertNil(NativeSignInProtocol.envelope(bad, refresh: false), bad) }
    }

    func testStartResponseOpensOnlyConfiguredOriginAndPath() throws {
        let now = Date(timeIntervalSince1970: 1_893_456_000)
        func response(_ url: String, id: String = "nsi_aaaaaaaaaaaaaaaaaaaaaaaaaa",
                      status: String = "started", expiry: String = "2030-01-01T00:15:00Z") throws -> NativeSignInStart {
            let bytes = try JSONSerialization.data(withJSONObject: [
                "status": status, "start_id": id, "browser_url": url, "expires_at": expiry,
            ])
            return try JSONDecoder().decode(NativeSignInStart.self, from: bytes)
        }
        let url = "https://test.happyranch.ai/signin/native/\(start)"
        let valid = try response(url).validated(configuration: .test, requestSentAt: now, now: now)
        XCTAssertEqual(valid.url.absoluteString, url)
        XCTAssertEqual(valid.deadline, Date(timeIntervalSince1970: 1_893_456_870))
        // PostgreSQL is one second ahead of the client; this is still a 15-minute start.
        let offset = try response(url, expiry: "2030-01-01T00:15:01Z")
            .validated(configuration: .test, requestSentAt: now, now: now.addingTimeInterval(0.1))
        XCTAssertEqual(offset.url.absoluteString, url)
        XCTAssertEqual(offset.deadline, Date(timeIntervalSince1970: 1_893_456_871))
        // Time spent sending/processing the request cannot replenish the local lifetime.
        let delayed = try response(url, expiry: "2030-01-01T00:15:45Z")
            .validated(configuration: .test, requestSentAt: now, now: now.addingTimeInterval(45))
        XCTAssertEqual(delayed.deadline, Date(timeIntervalSince1970: 1_893_456_900))
        for bad in [url + "?extra=x", url + "#fragment", url + "/",
                    url.replacingOccurrences(of: "https:", with: "http:"),
                    url.replacingOccurrences(of: "test.happyranch.ai", with: "test.happyranch.ai.evil.example"),
                    "https://test.happyranch.ai@evil.example/signin/native/\(start)"] {
            XCTAssertThrowsError(try response(bad).validated(configuration: .test, requestSentAt: now, now: now))
        }
        for expiry in ["2000-01-01T00:00:00Z", "2030-01-01T00:00:00Z", "2030-01-01T00:00:30Z",
                       "2030-01-01T00:15:31Z", "2099-01-01T00:00:00Z"] {
            XCTAssertThrowsError(try response(url, expiry: expiry).validated(configuration: .test, requestSentAt: now, now: now), expiry)
        }
        XCTAssertThrowsError(try response(url).validated(configuration: .test, requestSentAt: now, now: now.addingTimeInterval(900)))
        XCTAssertThrowsError(try response(url, status: "signed_in").validated(configuration: .test, requestSentAt: now, now: now))
        XCTAssertThrowsError(try response(url, id: "nsi_AAAAAAAAAAAAAAAAAAAAAAAAAA").validated(configuration: .test, requestSentAt: now, now: now))
    }

    func testHTTPAndTransportFailuresMapToPresentationStates() {
        for body in [Data(), Data("<html>unavailable</html>".utf8),
                     Data(#"{"error":"authorization_unavailable"}"#.utf8)] {
            XCTAssertEqual(NativeSignInFailure.response(status: 503, body: body, refreshing: false), .authorizationUnavailable)
        }
        XCTAssertEqual(NativeSignInFailure.response(status: 200, body: Data(), refreshing: false), .authorizationUnavailable)
        XCTAssertEqual(NativeSignInFailure.response(status: 401,
            body: Data(#"{"error":"credential_unavailable"}"#.utf8), refreshing: true), .signInAgain)
        XCTAssertEqual(NativeSignInFailure.response(status: 429,
            body: Data(#"{"error":"rate_limited"}"#.utf8), refreshing: false), .rateLimited)
        let codes: [URLError.Code] = [.secureConnectionFailed, .serverCertificateUntrusted, .cannotFindHost, .dnsLookupFailed, .timedOut]
        for code in codes {
            XCTAssertEqual(NativeSignInFailure.transport(URLError(code)), .authorizationUnavailable)
        }
    }

    private func tuple(_ changes: [String: Any] = [:]) throws -> NativeSignInTuple {
        var fields: [String: Any] = [
            "status": "signed_in", "kind": "native", "assurance": "email_control",
            "session_id": "sess_aaaaaaaaaaaaaaaaaaaaaaaaaa", "family_id": "rfam_aaaaaaaaaaaaaaaaaaaaaaaaaa",
            "generation": 1, "refresh_generation": 1,
            "access_token": "hrna1.sess_aaaaaaaaaaaaaaaaaaaaaaaaaa.1.AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            "refresh_token": "hrnr1.rfam_aaaaaaaaaaaaaaaaaaaaaaaaaa.1.AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            "authenticated_at": "2030-01-01T00:00:00Z", "last_user_activity_at": "2030-01-01T00:00:00Z",
            "access_expires_at": "2030-01-01T00:15:00Z", "idle_expires_at": "2030-01-08T00:00:00Z",
            "absolute_expires_at": "2030-01-31T00:00:00Z",
        ]
        for (key, value) in changes { fields[key] = value }
        return try JSONDecoder().decode(NativeSignInTuple.self, from: JSONSerialization.data(withJSONObject: fields))
    }

    func testTupleValidationAndRotationPreserveBindingsAndClocks() throws {
        let now = Date(timeIntervalSince1970: 1_893_456_000)
        let old = try tuple()
        XCTAssertEqual(try old.validate(status: "signed_in", now: now, requestSentAt: now),
                       Date(timeIntervalSince1970: 1_893_456_870))
        // A fixed monotonic origin makes every scheduling expectation a literal offset.
        let tick = ContinuousClock().now
        let accessDeadline = tick.advanced(by: .seconds(870)) // Jan 1 00:14:30
        XCTAssertEqual(NativeSignInProtocol.nextAction(for: old, until: accessDeadline, now: tick),
                       .refreshAt(tick.advanced(by: .seconds(840)))) // Jan 1 00:14:00
        XCTAssertEqual(NativeSignInProtocol.nextAction(for: old, until: accessDeadline,
            previousDeadline: accessDeadline, now: tick), .expireAt(accessDeadline))
        XCTAssertEqual(NativeSignInProtocol.nextAction(for: old, until: accessDeadline,
            previousDeadline: tick.advanced(by: .seconds(871)), now: tick), .expireAt(accessDeadline))
        for elapsed in [840, 841] {
            XCTAssertEqual(NativeSignInProtocol.nextAction(for: old, until: accessDeadline,
                now: tick.advanced(by: .seconds(elapsed))), .expireAt(accessDeadline))
        }
        let offset = try tuple([
            "authenticated_at": "2030-01-01T00:00:01Z", "last_user_activity_at": "2030-01-01T00:00:01Z",
            "access_expires_at": "2030-01-01T00:15:01Z", "idle_expires_at": "2030-01-08T00:00:01Z",
            "absolute_expires_at": "2030-01-31T00:00:01Z",
        ])
        XCTAssertEqual(try offset.validate(status: "signed_in", now: now, requestSentAt: now),
                       Date(timeIntervalSince1970: 1_893_456_871))
        XCTAssertEqual(try tuple(["access_expires_at": "2030-01-01T00:15:45Z"])
            .validate(status: "signed_in", now: now.addingTimeInterval(45), requestSentAt: now),
                       Date(timeIntervalSince1970: 1_893_456_900))
        let rotation: [String: Any] = [
            "status": "refreshed", "generation": 2, "refresh_generation": 2,
            "access_token": "hrna1.sess_aaaaaaaaaaaaaaaaaaaaaaaaaa.2.BAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
            "refresh_token": "hrnr1.rfam_aaaaaaaaaaaaaaaaaaaaaaaaaa.2.CAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA",
        ]
        let next = try tuple(rotation)
        XCTAssertNoThrow(try next.validateRotation(from: old, now: now, requestSentAt: now))
        var accessRotation = rotation
        accessRotation["access_expires_at"] = "2030-01-01T00:16:00Z"
        let accessNext = try tuple(accessRotation)
        let accessRequest = Date(timeIntervalSince1970: 1_893_456_060) // Jan 1 00:01
        XCTAssertEqual(try accessNext.validateRotation(from: old, now: accessRequest, requestSentAt: accessRequest),
                       Date(timeIntervalSince1970: 1_893_456_930))
        XCTAssertEqual(NativeSignInProtocol.nextAction(for: accessNext, until: tick.advanced(by: .seconds(930)),
            previousDeadline: accessDeadline, now: tick.advanced(by: .seconds(60))),
                       .refreshAt(tick.advanced(by: .seconds(900)))) // Jan 1 00:15:00
        // Services refresh preserves idle even when its new access lifetime ends later.
        let nearIdle = Date(timeIntervalSince1970: 1_894_060_200) // Jan 7 23:50 UTC
        var nearIdleRotation = rotation
        nearIdleRotation["access_expires_at"] = "2030-01-08T00:05:00Z"
        let nearIdleNext = try tuple(nearIdleRotation)
        XCTAssertEqual(try nearIdleNext.validateRotation(from: old, now: nearIdle, requestSentAt: nearIdle),
                       Date(timeIntervalSince1970: 1_894_060_770)) // min(access, idle, absolute), less skew reserve
        let terminalDeadline = tick.advanced(by: .seconds(570)) // Jan 7 23:59:30 from 23:50 request
        for previous in [540, 570] {
            XCTAssertEqual(NativeSignInProtocol.nextAction(for: nearIdleNext, until: terminalDeadline,
                previousDeadline: tick.advanced(by: .seconds(previous)), now: tick), .expireAt(terminalDeadline))
        }
        // Valid tuples require idle <= absolute: both may terminate at Jan 31 00:00.
        let nearAbsolute = Date(timeIntervalSince1970: 1_896_047_400) // Jan 30 23:50
        let absoluteOld = try tuple([
            "last_user_activity_at": "2030-01-25T00:00:00Z", "idle_expires_at": "2030-01-31T00:00:00Z",
            "access_expires_at": "2030-01-30T23:55:00Z",
        ])
        var absoluteRotation = rotation
        absoluteRotation["last_user_activity_at"] = "2030-01-25T00:00:00Z"
        absoluteRotation["idle_expires_at"] = "2030-01-31T00:00:00Z"
        absoluteRotation["access_expires_at"] = "2030-01-31T00:00:00Z"
        let absoluteNext = try tuple(absoluteRotation)
        XCTAssertEqual(try absoluteNext.validateRotation(from: absoluteOld, now: nearAbsolute, requestSentAt: nearAbsolute),
                       Date(timeIntervalSince1970: 1_896_047_970)) // Jan 30 23:59:30
        XCTAssertEqual(NativeSignInProtocol.nextAction(for: absoluteNext, until: terminalDeadline,
            previousDeadline: tick.advanced(by: .seconds(270)), now: tick), .expireAt(terminalDeadline))
        XCTAssertThrowsError(try nearIdleNext.validateRotation(from: old,
            now: Date(timeIntervalSince1970: 1_894_060_770), requestSentAt: nearIdle))
        XCTAssertThrowsError(try nearIdleNext.validateRotation(from: old,
            now: Date(timeIntervalSince1970: 1_894_060_800), requestSentAt: nearIdle))
        var staleRotation = nearIdleRotation
        staleRotation["access_expires_at"] = "2030-01-07T23:50:00Z"
        XCTAssertThrowsError(try tuple(staleRotation).validateRotation(from: old, now: nearIdle, requestSentAt: nearIdle))
        var overlongRotation = nearIdleRotation
        overlongRotation["access_expires_at"] = "2030-01-08T00:05:31Z"
        XCTAssertThrowsError(try tuple(overlongRotation).validateRotation(from: old, now: nearIdle, requestSentAt: nearIdle))
        let bad: [[String: Any]] = [
            ["status": "started"], ["kind": "browser"], ["assurance": "other"],
            ["generation": 0], ["refresh_generation": 2], ["session_id": "sess_baaaaaaaaaaaaaaaaaaaaaaaaa"],
            ["family_id": "rfam_baaaaaaaaaaaaaaaaaaaaaaaaa"], ["access_expires_at": "2030-01-01T00:00:00Z"],
            ["access_expires_at": "2030-01-01T00:15:31Z"],
            ["idle_expires_at": "2030-01-09T00:00:00Z"], ["absolute_expires_at": "2030-02-01T00:00:00Z"],
            ["authenticated_at": "2030-01-02T00:00:00Z"], ["last_user_activity_at": "2030-01-01T00:01:00Z"],
            ["authenticated_at": "not-a-date"], ["access_token": "not-an-envelope"],
        ]
        for fields in bad { XCTAssertThrowsError(try tuple(fields).validate(status: "signed_in", now: now), "\(fields.keys)") }
        XCTAssertThrowsError(try old.validateRotation(from: old, now: now, requestSentAt: now))
        var changedClock = rotation
        changedClock["idle_expires_at"] = "2030-01-07T00:00:00Z"
        XCTAssertThrowsError(try tuple(changedClock).validateRotation(from: old, now: now, requestSentAt: now))
        let later = now.addingTimeInterval(16 * 60)
        XCTAssertThrowsError(try old.validate(status: "signed_in", now: later))
        XCTAssertNoThrow(try old.validate(status: "signed_in", now: later, requireFreshAccess: false))
    }

    func testSecretTupleAndRecordDescriptionsAreRedacted() throws {
        let tuple = try tuple()
        let record = NativeSignInRecord(configuration: .test, installationKey: secret, tuple: tuple)
        for text in [String(describing: tuple), String(reflecting: tuple),
                     String(describing: record), String(reflecting: record)] {
            XCTAssertTrue(text.contains("<redacted>"))
            XCTAssertFalse(text.contains("hrna1."))
            XCTAssertFalse(text.contains("hrnr1."))
        }
        XCTAssertEqual(Mirror(reflecting: tuple).children.count, 1)
        XCTAssertEqual(Mirror(reflecting: record).children.count, 1)
        for mirror in [Mirror(reflecting: tuple), Mirror(reflecting: record)] {
            XCTAssertEqual(mirror.children.first?.label, "contents")
            XCTAssertEqual(mirror.children.first?.value as? String, "<redacted>")
        }
    }
}
