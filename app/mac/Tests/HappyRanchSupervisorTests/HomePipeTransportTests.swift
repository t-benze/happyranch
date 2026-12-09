import Foundation
import Darwin
import XCTest
@testable import HappyRanchSupervisor

final class HomePipeTransportTests: XCTestCase {
    private final class Peer: @unchecked Sendable {
        let commands = Pipe(), replies = Pipe()
        let transport: HomePipeTransport

        init() throws {
            // Match the shipping transport's descriptor-local protection on
            // the peer's opposite write end; refusal may close it mid-frame.
            guard fcntl(replies.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1) == 0 else {
                throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO)
            }
            transport = try HomePipeTransport(input: commands.fileHandleForWriting,
                                              output: replies.fileHandleForReading)
            transport.start()
        }

        func frame(_ kind: UInt8, id: UInt32 = 0, body: Data, version: String = "HRP1") throws {
            var bytes = Data(version.utf8)
            bytes.append(contentsOf: [kind, 0, 0, 0])
            for value in [id, UInt32(body.count)] {
                var big = value.bigEndian
                withUnsafeBytes(of: &big) { bytes.append(contentsOf: $0) }
            }
            bytes.append(body)
            // Exercise a real inherited pipe with fragmented frames.
            for byte in bytes {
                var fragment = byte
                let count = withUnsafeBytes(of: &fragment) {
                    Darwin.write(replies.fileHandleForWriting.fileDescriptor, $0.baseAddress!, $0.count)
                }
                guard count == 1 else { throw POSIXError(POSIXErrorCode(rawValue: errno) ?? .EIO) }
            }
        }

        func exact(_ count: Int) throws -> Data {
            var data = Data()
            while data.count < count {
                guard let next = try commands.fileHandleForReading.read(upToCount: count - data.count),
                      !next.isEmpty else { throw CocoaError(.fileReadUnknown) }
                data.append(next)
            }
            return data
        }

        func stop() {
            transport.stop()
            try? replies.fileHandleForWriting.close()
            try? commands.fileHandleForReading.close()
        }
    }

    func testMixedProtocolVersionRefusesAdmission() throws {
        let peer = try Peer()
        defer { peer.stop() }
        do { try peer.frame(2, body: Data([0, 0, 0, 0]) + Data("node".utf8), version: "HRP0") }
        catch let error as POSIXError where error.code == .EPIPE {
            // The receiver can reject the header before the fragmented body.
        }
        XCTAssertThrowsError(try peer.transport.ready())
        XCTAssertFalse(peer.transport.active)
    }

    func testClosedPeerWriteReturnsEPIPE() throws {
        let peer = try Peer()
        defer { peer.stop() }
        peer.transport.stop() // Close the reply reader before the first byte.
        XCTAssertThrowsError(try peer.frame(2, body: Data([0, 0, 0, 0]))) { error in
            XCTAssertEqual((error as? POSIXError)?.code, .EPIPE)
        }
    }

    func testBinaryBytesPrecedeStreamCloseAndParentEOFStopsOwner() throws {
        let peer = try Peer()
        defer { peer.stop() }
        try peer.frame(2, body: Data([0, 0, 0, 0]) + Data("native-node".utf8))
        XCTAssertEqual(try peer.transport.ready(), "native-node")
        let served = expectation(description: "Peer completed one logical stream")
        let binary = Data([0, 255, 128, 1])
        DispatchQueue.global().async {
            defer { served.fulfill() }
            do {
                let header = try peer.exact(16)
                XCTAssertEqual(header[4], 4)
                XCTAssertEqual(header[8..<12], Data([0, 0, 0, 1]))
                _ = try peer.exact(4)
                try peer.frame(4, id: 1, body: Data([0, 0, 0, 0]))
                let dataHeader = try peer.exact(16)
                XCTAssertEqual(dataHeader[4], 5)
                XCTAssertEqual(try peer.exact(4), binary)
                try peer.frame(5, id: 1, body: binary)
                try peer.frame(7, id: 1, body: Data([0, 0, 0, 0]))
            } catch { XCTFail("Private pipe exchange failed") }
        }
        // A regression must fail within a bound even if its read never wakes.
        DispatchQueue.global().asyncAfter(deadline: .now() + 2) { peer.transport.stop() }
        let id = try XCTUnwrap(peer.transport.open(timeoutMs: 1000))
        let sent = binary.withUnsafeBytes { raw in
            peer.transport.write(id, raw.baseAddress!.assumingMemoryBound(to: CChar.self), 4)
        }
        XCTAssertEqual(sent, 4)
        var buffer = [CChar](repeating: 0, count: 4)
        XCTAssertEqual(peer.transport.read(id, &buffer, 4), 4)
        XCTAssertEqual(Data(buffer.map { UInt8(bitPattern: $0) }), binary)
        XCTAssertEqual(peer.transport.read(id, &buffer, 4), 0)
        wait(for: [served], timeout: 1)
        try peer.replies.fileHandleForWriting.close()
        let deadline = Date().addingTimeInterval(1)
        while peer.transport.active && Date() < deadline { Thread.sleep(forTimeInterval: 0.01) }
        XCTAssertFalse(peer.transport.active, "Parent EOF must close admission")
    }
}
