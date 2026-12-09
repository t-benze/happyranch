#if ATTACHMENT_MEDIA_QUALIFICATION
import Foundation
@preconcurrency import AVFoundation
import AudioToolbox
import CoreVideo

/// System encoders, synthetic silence/black pixels, no downloaded media or
/// package dependency. Codec generation failure remains explicit evidence.
enum AttachmentMediaFixtures {
    static func mp4(in directory: URL) async throws -> URL {
        let audio = directory.appendingPathComponent("silence.m4a")
        var output = AudioStreamBasicDescription(mSampleRate: 44100, mFormatID: kAudioFormatMPEG4AAC,
            mFormatFlags: 0, mBytesPerPacket: 0, mFramesPerPacket: 1024, mBytesPerFrame: 0,
            mChannelsPerFrame: 1, mBitsPerChannel: 0, mReserved: 0)
        var file: ExtAudioFileRef?
        guard ExtAudioFileCreateWithURL(audio as CFURL, kAudioFileM4AType, &output, nil,
            AudioFileFlags.eraseFile.rawValue, &file) == noErr, let file else { throw AttachmentFailureFixture.failed }
        var client = AudioStreamBasicDescription(mSampleRate: 44100, mFormatID: kAudioFormatLinearPCM,
            mFormatFlags: kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked, mBytesPerPacket: 4,
            mFramesPerPacket: 1, mBytesPerFrame: 4, mChannelsPerFrame: 1, mBitsPerChannel: 32, mReserved: 0)
        guard ExtAudioFileSetProperty(file, kExtAudioFileProperty_ClientDataFormat,
            UInt32(MemoryLayout<AudioStreamBasicDescription>.size), &client) == noErr else {
            _ = ExtAudioFileDispose(file); throw AttachmentFailureFixture.failed
        }
        var silence = [Float](repeating: 0, count: 1024)
        let written = silence.withUnsafeMutableBytes { bytes -> Bool in
            var list = AudioBufferList(mNumberBuffers: 1,
                mBuffers: AudioBuffer(mNumberChannels: 1, mDataByteSize: 4096, mData: bytes.baseAddress))
            for _ in 0..<431 { if ExtAudioFileWrite(file, 1024, &list) != noErr { return false } }
            return true
        }
        let disposed = ExtAudioFileDispose(file)
        guard written, disposed == noErr else { throw AttachmentFailureFixture.failed }
        let video = directory.appendingPathComponent("black.mp4")
        let writer = try AVAssetWriter(outputURL: video, fileType: .mp4)
        let input = AVAssetWriterInput(mediaType: .video, outputSettings: [AVVideoCodecKey: AVVideoCodecType.h264,
            AVVideoWidthKey: 64, AVVideoHeightKey: 64])
        let adaptor = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes:
            [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32ARGB,
             kCVPixelBufferWidthKey as String: 64, kCVPixelBufferHeightKey as String: 64])
        guard writer.canAdd(input) else { throw AttachmentFailureFixture.failed }
        writer.add(input)
        guard writer.startWriting() else { throw AttachmentFailureFixture.failed }
        writer.startSession(atSourceTime: .zero)
        var pixel: CVPixelBuffer?
        guard CVPixelBufferCreate(kCFAllocatorDefault, 64, 64, kCVPixelFormatType_32ARGB, nil, &pixel) == kCVReturnSuccess,
              let pixel else { throw AttachmentFailureFixture.failed }
        guard CVPixelBufferLockBaseAddress(pixel, []) == kCVReturnSuccess else { throw AttachmentFailureFixture.failed }
        guard let base = CVPixelBufferGetBaseAddress(pixel) else {
            _ = CVPixelBufferUnlockBaseAddress(pixel, []); throw AttachmentFailureFixture.failed
        }
        base.initializeMemory(as: UInt8.self, repeating: 0, count: CVPixelBufferGetDataSize(pixel))
        _ = CVPixelBufferUnlockBaseAddress(pixel, [])
        let end = ProcessInfo.processInfo.systemUptime + 20
        for index in 0..<100 {
            while !input.isReadyForMoreMediaData {
                guard ProcessInfo.processInfo.systemUptime < end else { writer.cancelWriting(); throw AttachmentFailureFixture.failed }
                try await Task.sleep(for: .milliseconds(5))
            }
            guard adaptor.append(pixel, withPresentationTime: CMTime(value: Int64(index), timescale: 10)) else { throw AttachmentFailureFixture.failed }
        }
        input.markAsFinished()
        await withCheckedContinuation { continuation in writer.finishWriting { continuation.resume() } }
        guard writer.status == .completed else { throw AttachmentFailureFixture.failed }
        let composition = AVMutableComposition()
        for (url, type) in [(video, AVMediaType.video), (audio, AVMediaType.audio)] {
            let source = AVURLAsset(url: url)
            guard let track = try await source.loadTracks(withMediaType: type).first,
                  let target = composition.addMutableTrack(withMediaType: type, preferredTrackID: kCMPersistentTrackID_Invalid) else {
                throw AttachmentFailureFixture.failed
            }
            try target.insertTimeRange(CMTimeRange(start: .zero, duration: CMTime(seconds: 10, preferredTimescale: 44100)), of: track, at: .zero)
        }
        let result = directory.appendingPathComponent("h264-aac.mp4")
        guard let exporter = AVAssetExportSession(asset: composition, presetName: AVAssetExportPresetPassthrough) else { throw AttachmentFailureFixture.failed }
        exporter.outputURL = result; exporter.outputFileType = .mp4; exporter.shouldOptimizeForNetworkUse = true
        await withCheckedContinuation { continuation in exporter.exportAsynchronously { continuation.resume() } }
        guard exporter.status == .completed else { throw AttachmentFailureFixture.failed }
        return result
    }
    enum AttachmentFailureFixture: Error { case failed }
}
#endif
