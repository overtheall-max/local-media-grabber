import Cocoa
import AVFoundation
import ScreenCaptureKit
import CoreMedia

/// Audio only: no screen output handler, image buffers or recordings are created.
final class AudioCapture: NSObject, SCStreamOutput, SCStreamDelegate {
    var emit: ([String: Any]) -> Void = { _ in }
    private var stream: SCStream?
    private var engine: AVAudioEngine?
    private var generation = 0
    private let queue = DispatchQueue(label: "local.media.audio")
    private var converters: [String: AVAudioConverter] = [:]
    private var pending: [String: [Float]] = [:]
    private var currentSession = ""
    private let target = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 16000, channels: 1, interleaved: false)!

    private func failure(_ message: String) -> NSError {
        NSError(domain: "AudioCapture", code: 1, userInfo: [NSLocalizedDescriptionKey: message])
    }

    func start(mode: String, session: String) async throws {
        guard ["all", "system", "microphone"].contains(mode) else { throw failure("未知输入来源") }
        await stop()
        generation += 1
        let attempt = generation
        currentSession = session
        do {
            if mode != "system" {
                let allowed = await AVCaptureDevice.requestAccess(for: .audio)
                guard attempt == generation else { throw CancellationError() }
                guard allowed else { throw failure("请在 macOS 隐私与安全性中允许夜之主的工具箱使用麦克风。") }
            }
            if mode != "microphone" {
                let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: false)
                guard attempt == generation else { throw CancellationError() }
                guard let display = content.displays.first else { throw failure("未找到系统声音采集显示器。") }
                let filter = SCContentFilter(display: display, excludingWindows: [])
                let config = SCStreamConfiguration()
                config.width = 2; config.height = 2
                config.minimumFrameInterval = CMTime(seconds: 1, preferredTimescale: 1)
                config.capturesAudio = true; config.sampleRate = 16000; config.channelCount = 1
                config.excludesCurrentProcessAudio = true
                let capture = SCStream(filter: filter, configuration: config, delegate: self)
                try capture.addStreamOutput(self, type: .audio, sampleHandlerQueue: queue)
                stream = capture
                try await capture.startCapture()
                guard attempt == generation else { try? await capture.stopCapture(); throw CancellationError() }
            }
            if mode != "system" {
                let capture = AVAudioEngine()
                let input = capture.inputNode
                let format = input.outputFormat(forBus: 0)
                guard format.sampleRate > 0 && format.channelCount > 0 else { throw failure("没有可用的麦克风输入设备。") }
                input.installTap(onBus: 0, bufferSize: 2048, format: format) { [weak self] buffer, _ in
                    guard let self, let copy = AVAudioPCMBuffer(pcmFormat: buffer.format, frameCapacity: buffer.frameLength) else { return }
                    copy.frameLength = buffer.frameLength
                    let from = UnsafeMutableAudioBufferListPointer(buffer.mutableAudioBufferList)
                    let to = UnsafeMutableAudioBufferListPointer(copy.mutableAudioBufferList)
                    for i in 0..<from.count { memcpy(to[i].mData!, from[i].mData!, Int(from[i].mDataByteSize)) }
                    self.queue.async { self.consume(copy, source: "microphone", session: session) }
                }
                engine = capture
                try capture.start()
            }
        } catch {
            if attempt == generation { await stop() }
            let problem = error as NSError
            if problem.domain == SCStreamErrorDomain && problem.code == SCStreamError.Code.userDeclined.rawValue {
                throw failure("系统音频权限尚未对当前 App 生效。请在系统设置的“屏幕与系统音频录制”中确认夜之主的工具箱已开启；若已开启，请完全退出并重新打开 App 后再试。更新前的临时签名可能使旧授权失效，这不代表您刚才点了拒绝。")
            }
            throw error
        }
    }

    func stop() async {
        generation += 1
        let oldEngine = engine; engine = nil
        oldEngine?.stop(); oldEngine?.inputNode.removeTap(onBus: 0)
        let oldStream = stream; stream = nil
        try? await oldStream?.stopCapture()
        let session = currentSession
        queue.sync {
            for source in Array(pending.keys) { publish(source: source, session: session, flush: true) }
            converters.removeAll(); pending.removeAll()
        }
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sampleBuffer: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .audio, sampleBuffer.isValid,
              let description = sampleBuffer.formatDescription else { return }
        let format = AVAudioFormat(cmAudioFormatDescription: description)
        guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(sampleBuffer.numSamples)) else { return }
        buffer.frameLength = AVAudioFrameCount(sampleBuffer.numSamples)
        guard CMSampleBufferCopyPCMDataIntoAudioBufferList(sampleBuffer, at: 0, frameCount: Int32(buffer.frameLength), into: buffer.mutableAudioBufferList) == noErr else { return }
        consume(buffer, source: "system", session: currentSession)
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        DispatchQueue.main.async { [weak self] in
            guard let self, self.stream === stream else { return }
            self.emit(["session": self.currentSession, "error": "系统声音采集中断：" + error.localizedDescription])
        }
    }

    private func consume(_ buffer: AVAudioPCMBuffer, source: String, session: String) {
        if converters[source]?.inputFormat != buffer.format {
            converters[source] = AVAudioConverter(from: buffer.format, to: target)
        }
        guard let converter = converters[source],
              let output = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: AVAudioFrameCount(Double(buffer.frameLength) * 16000 / buffer.format.sampleRate) + 32) else { return }
        var supplied = false
        var error: NSError?
        converter.convert(to: output, error: &error) { _, status in
            if supplied { status.pointee = .noDataNow; return nil }
            supplied = true; status.pointee = .haveData; return buffer
        }
        guard error == nil, let samples = output.floatChannelData?[0] else { return }
        pending[source, default: []].append(contentsOf: UnsafeBufferPointer(start: samples, count: Int(output.frameLength)))
        publish(source: source, session: session)
    }

    private func publish(source: String, session: String, flush: Bool = false) {
        guard let samples = pending[source], samples.count >= (flush ? 1 : 3200) else { return }
        pending[source] = []
        let pcm = samples.map { Int16(max(-32768, min(32767, ($0 * 32767).rounded()))).littleEndian }
        let encoded = pcm.withUnsafeBytes { Data($0).base64EncodedString() }
        DispatchQueue.main.async { [weak self] in self?.emit(["session": session, "source": source, "pcm": encoded]) }
    }
}
