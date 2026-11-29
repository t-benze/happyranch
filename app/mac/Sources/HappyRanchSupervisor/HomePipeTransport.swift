import Foundation
import Darwin

/// HRP1, private to one inherited helper pipe pair. No OS socket is created.
final class HomePipeTransport: @unchecked Sendable {
    private final class Stream: @unchecked Sendable {
        let id: UInt32
        var opened: Bool?
        var closed = false
        var failure: Int32 = 0
        var data = Data()
        var sendCredit = 65536
        var receiveCredit = 65536
        let writer = NSLock()
        init(_ id: UInt32) { self.id = id }
    }

    private let input: FileHandle
    private let output: FileHandle
    private let condition = NSCondition()
    private let writer = NSLock()
    private let opener = NSLock()
    private let closeQueue = DispatchQueue(label: "happyranch.home-pipe.close")
    private let closeSlots = DispatchSemaphore(value: 32)
    private var streams: [UInt32: Stream] = [:]
    private var last: UInt32 = 0
    private var closed = false
    private var node: String?
    private var failure: Int32 = -14

    init(input: FileHandle, output: FileHandle) throws {
        self.input = input; self.output = output
        guard fcntl(input.fileDescriptor, F_SETNOSIGPIPE, 1) == 0,
              fcntl(input.fileDescriptor, F_SETFL, O_NONBLOCK) == 0,
              fcntl(output.fileDescriptor, F_SETFL, O_NONBLOCK) == 0 else {
            throw ManagedNetworkError.unavailable
        }
    }

    var active: Bool { condition.lock(); defer { condition.unlock() }; return !closed }

    func start() {
        DispatchQueue.global(qos: .userInitiated).async { [self] in
            do { try receive() } catch { stop() }
        }
    }

    private static func word(_ value: UInt32) -> Data {
        var value = value.bigEndian
        return withUnsafeBytes(of: &value) { Data($0) }
    }

    private static func number(_ data: Data, _ offset: Int = 0) -> UInt32 {
        data.dropFirst(offset).prefix(4).reduce(UInt32(0)) { ($0 << 8) | UInt32($1) }
    }

    func send(_ kind: UInt8, id: UInt32 = 0, data: Data, deadline: Date = Date().addingTimeInterval(10)) throws {
        var frame = Data([72, 82, 80, 49, kind, 0, 0, 0])
        frame.append(Self.word(id)); frame.append(Self.word(UInt32(data.count))); frame.append(data)
        writer.lock(); defer { writer.unlock() }
        var offset = 0
        while offset < frame.count {
            condition.lock()
            if closed { condition.unlock(); throw ManagedNetworkError.canceled }
            let count = frame.withUnsafeBytes { buffer in
                Darwin.write(input.fileDescriptor, buffer.baseAddress!.advanced(by: offset), frame.count - offset)
            }
            let error = errno
            condition.unlock()
            if count > 0 { offset += count; continue }
            guard count < 0, error == EAGAIN || error == EINTR, deadline.timeIntervalSinceNow > 0 else {
                stop(); throw ManagedNetworkError.unavailable
            }
            var descriptor = pollfd(fd: input.fileDescriptor, events: Int16(POLLOUT), revents: 0)
            _ = poll(&descriptor, 1, 100)
        }
    }

    func ready() throws -> String {
        let deadline = Date().addingTimeInterval(120)
        condition.lock(); defer { condition.unlock() }
        while node == nil && !closed {
            guard condition.wait(until: deadline) else { throw ManagedNetworkError.deadline }
        }
        guard !closed, let node else { throw ManagedNetworkError.result(failure) }
        return node
    }

    private func exact(_ size: Int) throws -> Data {
        var data = Data(count: size)
        var offset = 0
        while offset < size {
            condition.lock()
            if closed { condition.unlock(); throw ManagedNetworkError.canceled }
            let count = data.withUnsafeMutableBytes { buffer in
                Darwin.read(output.fileDescriptor, buffer.baseAddress!.advanced(by: offset), size - offset)
            }
            let error = errno
            condition.unlock()
            if count > 0 { offset += count; continue }
            guard count < 0, error == EAGAIN || error == EINTR else { throw ManagedNetworkError.unavailable }
            var descriptor = pollfd(fd: output.fileDescriptor, events: Int16(POLLIN), revents: 0)
            _ = poll(&descriptor, 1, 100)
        }
        return data
    }

    private func receive() throws {
        while true {
            let header = try exact(16)
            let kind = header[4], id = Self.number(header, 8), size = Int(Self.number(header, 12))
            let limit: Int
            switch kind { case 2: limit = 260; case 4, 6, 7: limit = 4; case 5: limit = 16384; default: throw ManagedNetworkError.unavailable }
            guard header.prefix(4) == Data("HRP1".utf8), header[5..<8] == Data([0, 0, 0]),
                  size > 0, size <= limit, (kind == 2 || kind == 5 || size == 4),
                  (id == 0) == (kind == 2), id <= 0x7fffffff, id == 0 || id % 2 == 1 else {
                throw ManagedNetworkError.unavailable
            }
            let body = try exact(size)
            condition.lock()
            do {
                if kind == 2 {
                    guard node == nil, body.count >= 4 else { throw ManagedNetworkError.unavailable }
                    let code = Int32(bitPattern: Self.number(body))
                    guard code == 0 else { failure = code; throw ManagedNetworkError.result(code) }
                    let name = body.dropFirst(4)
                    guard !name.isEmpty, name.allSatisfy({ $0 > 32 && $0 < 127 }) else { throw ManagedNetworkError.unavailable }
                    node = String(decoding: name, as: UTF8.self)
                } else {
                    guard node != nil, id <= last else { throw ManagedNetworkError.unavailable }
                    if let stream = streams[id], !stream.closed {
                        switch kind {
                        case 4:
                            guard stream.opened == nil else { throw ManagedNetworkError.unavailable }
                            stream.opened = Self.number(body) == 0
                            stream.closed = stream.opened == false
                        case 5:
                            guard stream.opened == true, body.count <= stream.receiveCredit else { throw ManagedNetworkError.unavailable }
                            stream.receiveCredit -= body.count; stream.data.append(body)
                        case 6:
                            let credit = Int(Self.number(body))
                            guard stream.opened == true, credit > 0, credit <= 65536 - stream.sendCredit else { throw ManagedNetworkError.unavailable }
                            stream.sendCredit += credit
                        case 7: stream.failure = Int32(bitPattern: Self.number(body)); stream.closed = true
                        default: throw ManagedNetworkError.unavailable
                        }
                    }
                }
                condition.broadcast(); condition.unlock()
            } catch { condition.unlock(); throw error }
        }
    }

    func open(timeoutMs: Int32) -> UInt32? {
        opener.lock()
        condition.lock()
        guard !closed, node != nil, streams.count < 32, last < 0x7ffffffd else { condition.unlock(); opener.unlock(); return nil }
        last = last == 0 ? 1 : last + 2
        let stream = Stream(last)
        streams[last] = stream
        condition.unlock()
        let deadline = Date().addingTimeInterval(Double(min(max(timeoutMs, 1), 10000)) / 1000)
        do { try send(4, id: stream.id, data: Self.word(UInt32(min(max(timeoutMs, 1), 10000))), deadline: deadline) }
        catch { opener.unlock(); close(stream.id); return nil }
        opener.unlock()
        condition.lock()
        while stream.opened == nil && !stream.closed && !closed {
            if !condition.wait(until: deadline) { break }
        }
        let admitted = !closed && !stream.closed && stream.opened == true
        condition.unlock()
        if !admitted { close(stream.id) }
        return admitted ? stream.id : nil
    }

    func read(_ id: UInt32, _ buffer: UnsafeMutablePointer<CChar>, _ count: Int32) -> Int32 {
        guard count > 0 else { return 0 }
        condition.lock()
        guard let stream = streams[id] else { condition.unlock(); return -12 }
        while stream.data.isEmpty && !stream.closed && !closed { condition.wait() }
        if stream.data.isEmpty && (closed || stream.failure != 0) {
            condition.unlock(); return -14
        }
        let size = min(Int(count), stream.data.count)
        stream.data.withUnsafeBytes { raw in
            if size > 0 { UnsafeMutableRawPointer(buffer).copyMemory(from: raw.baseAddress!, byteCount: size) }
        }
        stream.data.removeFirst(size); stream.receiveCredit += size
        let credit = size > 0 && !closed && !stream.closed
        condition.unlock()
        if credit { do { try send(6, id: id, data: Self.word(UInt32(size))) } catch { return -14 } }
        return Int32(size)
    }

    func write(_ id: UInt32, _ buffer: UnsafePointer<CChar>, _ count: Int32) -> Int32 {
        guard count > 0 else { return 0 }
        condition.lock(); let stream = streams[id]; condition.unlock()
        guard let stream else { return -12 }
        stream.writer.lock(); defer { stream.writer.unlock() }
        let deadline = Date().addingTimeInterval(10)
        condition.lock()
        while stream.sendCredit == 0 && !stream.closed && !closed {
            if !condition.wait(until: deadline) { break }
        }
        guard !closed, !stream.closed, stream.sendCredit > 0 else { condition.unlock(); close(id); return -12 }
        let size = min(Int(count), 16384, stream.sendCredit)
        stream.sendCredit -= size
        condition.unlock()
        do {
            try send(5, id: id, data: Data(bytes: buffer, count: size), deadline: deadline)
            return Int32(size)
        } catch { close(id); return -14 }
    }

    func close(_ id: UInt32) {
        condition.lock()
        guard let stream = streams.removeValue(forKey: id) else { condition.unlock(); return }
        stream.closed = true; stream.data.removeAll(); condition.broadcast()
        let notify = !closed
        condition.unlock()
        guard notify else { return }
        guard closeSlots.wait(timeout: .now()) == .success else { stop(); return }
        closeQueue.async { [self] in
            defer { closeSlots.signal() }
            try? send(7, id: id, data: Self.word(0))
        }
    }

    func stop() {
        condition.lock(); defer { condition.unlock() }
        guard !closed else { return }
        closed = true
        for stream in streams.values { stream.closed = true; stream.data.removeAll() }
        streams.removeAll(); condition.broadcast()
        try? input.close(); try? output.close()
    }
}
