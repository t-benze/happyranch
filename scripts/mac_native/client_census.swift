// Manual native census host. Compiled with the UNMODIFIED shipping
// HomePipeTransport.swift and ManagedEnrollmentKey.swift, never into the app.
// This is the equivalent native fixture: Foundation.Process plus the shipping
// HRP1 owner launches the same session child used by the combined Linux venue.
import Foundation
import Darwin
import CryptoKit

enum CensusFailure: Error { case contract }

@main
struct ClientCensusHost {
    static func require(_ condition: Bool) throws {
        if !condition { throw CensusFailure.contract }
    }

    static func socketPair() throws -> (FileHandle, FileHandle) {
        var descriptors: [Int32] = [-1, -1]
        try require(Darwin.socketpair(AF_UNIX, SOCK_STREAM, 0, &descriptors) == 0)
        // Only the explicit stdin/stdout dup reaches the helper; neither
        // parent's endpoint may survive exec and hide EOF during teardown.
        guard descriptors.allSatisfy({ fcntl($0, F_SETFD, FD_CLOEXEC) == 0 }) else {
            for fd in descriptors { _ = Darwin.close(fd) }
            throw CensusFailure.contract
        }
        return (FileHandle(fileDescriptor: descriptors[0], closeOnDealloc: true),
                FileHandle(fileDescriptor: descriptors[1], closeOnDealloc: true))
    }

    static func phase(_ name: String, _ facts: [String: Any] = [:]) throws {
        let event = facts.merging(["phase": name, "pid": Int(getpid())]) { _, value in value }
        var data = try JSONSerialization.data(withJSONObject: event)
        data.append(10)
        FileHandle.standardOutput.write(data)
        var fd = pollfd(fd: STDIN_FILENO, events: Int16(POLLIN), revents: 0)
        try require(poll(&fd, 1, 25000) == 1 && readLine() == "continue")
    }

    static func reap(_ process: Process, _ input: FileHandle) throws {
        try? input.close()
        let end = Date().addingTimeInterval(5)
        while process.isRunning && Date() < end { usleep(10000) }
        if process.isRunning { process.terminate() }
        let stopped = Date().addingTimeInterval(3)
        while process.isRunning && Date() < stopped { usleep(10000) }
        if process.isRunning { _ = kill(process.processIdentifier, SIGKILL) }
        process.waitUntilExit()
        try require(process.terminationStatus == 0)
    }

    static func oracle(_ binary: URL) throws {
        let process = Process(), input = Pipe(), output = Pipe()
        process.executableURL = binary
        process.arguments = ["--client-census-oracle"]
        process.environment = [:]
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        try process.run()
        try input.fileHandleForReading.close()
        try output.fileHandleForWriting.close()
        defer { try? reap(process, input.fileHandleForWriting) }
        var fd = pollfd(fd: output.fileHandleForReading.fileDescriptor, events: Int16(POLLIN), revents: 0)
        try require(poll(&fd, 1, 5000) == 1)
        try require(try output.fileHandleForReading.read(upToCount: 6) == Data("READY\n".utf8))
        try phase("oracle", ["oracle_pid": Int(process.processIdentifier)])
        try reap(process, input.fileHandleForWriting)
        try output.fileHandleForReading.close()
        try phase("oracle-removed")
    }

    static func run() throws {
        let args = CommandLine.arguments
        try require(args.count == 6)
        let helper = URL(fileURLWithPath: args[1]), fixture = URL(fileURLWithPath: args[2])
        let mode = args[3], runtime = args[4]
        try oracle(URL(fileURLWithPath: args[5]))
        let info = try JSONSerialization.jsonObject(with: Data(contentsOf: fixture)) as! [String: Any]
        let ca = Data(base64Encoded: info["caDER"] as! String)!
        let pin = SHA256.hash(data: ca).map { String(format: "%02x", $0) }.joined()
        let fields: [String: Any] = ["version": mode == "version-mismatch" ? 1 : 2,
            "caDER": ca.base64EncodedString(), "fingerprint": mode == "failed-join" ? String(repeating: "0", count: 64) : pin,
            "dialIP": "192.168.1.40", "homeID": "synthetic-home", "controlPlaneID": "synthetic-control",
            "controlURL": "https://control.happyranch.invalid:28443", "hostname": "census-native",
            "joinKey": String(repeating: "ab", count: 24), "target": mode == "refused-target" ? "127.0.0.1:8443" : info["target"]!]
        // Deliberately use real connected Unix sockets in this fixture. The
        // unmodified shipping transport/helper still carry the actual HRP1
        // exchange, while the observer must prove their non-listener role.
        let (input, helperInput) = try socketPair()
        defer { try? input.close(); try? helperInput.close() }
        let (output, helperOutput) = try socketPair()
        defer { try? output.close(); try? helperOutput.close() }
        let process = Process()
        process.executableURL = helper
        process.arguments = ["--home-session-v1"]
        process.environment = ["XDG_RUNTIME_DIR": runtime]
        process.standardInput = helperInput
        process.standardOutput = helperOutput
        process.standardError = FileHandle.nullDevice
        try process.run()
        try helperInput.close()
        try helperOutput.close()
        let transport = try HomePipeTransport(input: input, output: output)
        defer { transport.stop(); try? reap(process, input) }
        try phase("launch", ["helper_pid": Int(process.processIdentifier)])
        transport.start()
        try transport.send(1, data: JSONSerialization.data(withJSONObject: fields))
        try phase("hrp1-version-handshake", ["wire_magic": "HRP1", "launch_version": mode == "version-mismatch" ? 1 : 2])
        var admitted = false
        do {
            _ = try transport.ready()
            admitted = true
        } catch {
            if mode == "joined" { throw error }
        }
        if mode != "joined" {
            try require(!admitted)
            transport.stop()
            try reap(process, input)
            try require(try FileManager.default.contentsOfDirectory(atPath: runtime).isEmpty)
            try phase(mode + "-refusal", ["helper_reaped": true])
            try phase("teardown", ["helper_reaped": true, "scratch_removed": true])
            return
        }
        try phase("joined", ["helper_pid": Int(process.processIdentifier)])
        guard let stream = transport.open(timeoutMs: 20000) else { throw CensusFailure.contract }
        let request = Array("GET /census HTTP/1.1\r\nHost: home\r\nConnection: close\r\n\r\n".utf8CString.dropLast())
        var offset = 0
        while offset < request.count {
            let count = request.withUnsafeBufferPointer { transport.write(stream, $0.baseAddress!.advanced(by: offset), Int32(request.count - offset)) }
            try require(count > 0); offset += Int(count)
        }
        var response = Data(), buffer = [CChar](repeating: 0, count: 4096)
        let end = Date().addingTimeInterval(20)
        while response.range(of: Data("data: census\n\n".utf8)) == nil && Date() < end && response.count < 32768 {
            let count = buffer.withUnsafeMutableBufferPointer { transport.read(stream, $0.baseAddress!, Int32($0.count)) }
            try require(count > 0)
            buffer.withUnsafeBytes { response.append(contentsOf: $0.prefix(Int(count))) }
        }
        try require(response.starts(with: Data("HTTP/1.1 200".utf8)) && response.range(of: Data("data: census\n\n".utf8)) != nil)
        try phase("successful-stream-open", ["exact_event": true])
        transport.close(stream)
        let aborted = URL(fileURLWithPath: fixture.path + ".aborted")
        let abortEnd = Date().addingTimeInterval(5)
        while !FileManager.default.fileExists(atPath: aborted.path) && Date() < abortEnd { usleep(20000) }
        try require(FileManager.default.fileExists(atPath: aborted.path))
        try phase("stream-abort", ["peer_observed_close": true])
        transport.stop()
        try reap(process, input)
        try require(try FileManager.default.contentsOfDirectory(atPath: runtime).isEmpty)
        try phase("teardown", ["helper_reaped": true, "scratch_removed": true])
    }

    static func main() {
        signal(SIGPIPE, SIG_IGN)
        do { try run() } catch { exit(1) } // Never echo native/upstream payloads.
    }
}
