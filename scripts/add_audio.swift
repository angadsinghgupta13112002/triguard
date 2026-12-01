// Put a soundtrack (WAV) under a silent MP4 and save an MP4 with H.264 video and AAC audio.
//
//     swift scripts/add_audio.swift VIDEO.mp4 AUDIO.wav OUT.mp4
//
// macOS AVFoundation only, no ffmpeg. Used after scripts/frames_to_mp4.swift and
// scripts/make_soundtrack.py for presentation/animation/attack_story.mp4.

import AVFoundation

let args = CommandLine.arguments
guard args.count == 4 else {
    print("usage: swift add_audio.swift VIDEO.mp4 AUDIO.wav OUT.mp4")
    exit(2)
}
let video = AVURLAsset(url: URL(fileURLWithPath: args[1]))
let audio = AVURLAsset(url: URL(fileURLWithPath: args[2]))
let out = URL(fileURLWithPath: args[3])

let done = DispatchSemaphore(value: 0)
var failed = false
Task {
    do {
        let comp = AVMutableComposition()
        let duration = try await video.load(.duration)
        let range = CMTimeRange(start: .zero, duration: duration)
        let vSrc = try await video.loadTracks(withMediaType: .video)[0]
        let aSrc = try await audio.loadTracks(withMediaType: .audio)[0]
        let audioDuration = try await audio.load(.duration)
        let vDst = comp.addMutableTrack(withMediaType: .video, preferredTrackID: kCMPersistentTrackID_Invalid)!
        let aDst = comp.addMutableTrack(withMediaType: .audio, preferredTrackID: kCMPersistentTrackID_Invalid)!
        try vDst.insertTimeRange(range, of: vSrc, at: .zero)
        let aRange = CMTimeRange(start: .zero, duration: CMTimeMinimum(duration, audioDuration))
        try aDst.insertTimeRange(aRange, of: aSrc, at: .zero)

        try? FileManager.default.removeItem(at: out)
        guard let export = AVAssetExportSession(asset: comp, presetName: AVAssetExportPreset1920x1080) else {
            throw NSError(domain: "add_audio", code: 1, userInfo: [NSLocalizedDescriptionKey: "no export session"])
        }
        try await export.export(to: out, as: .mp4)
        print("wrote \(out.path): \(CMTimeGetSeconds(duration)) s with sound")
    } catch {
        print("failed: \(error)")
        failed = true
    }
    done.signal()
}
done.wait()
exit(failed ? 1 : 0)
