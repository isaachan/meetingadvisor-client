import AppKit
import ApplicationServices
import CoreAudio
import Foundation

func scalar(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector,
            scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> UInt32 {
    var address = AudioObjectPropertyAddress(mSelector: selector, mScope: scope,
                                             mElement: kAudioObjectPropertyElementMain)
    var value: UInt32 = 0
    var size = UInt32(MemoryLayout<UInt32>.size)
    guard AudioObjectGetPropertyData(object, &address, 0, nil, &size, &value) == noErr else { return 0 }
    return value
}

func ids(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector) -> [AudioObjectID] {
    var address = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                             mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(object, &address, 0, nil, &size) == noErr,
          size > 0 else { return [] }
    var result = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
    let status = result.withUnsafeMutableBytes {
        AudioObjectGetPropertyData(object, &address, 0, nil, &size, $0.baseAddress!)
    }
    return status == noErr ? result : []
}

func string(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector) -> String {
    var address = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                             mElement: kAudioObjectPropertyElementMain)
    var value: Unmanaged<CFString>?
    var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    guard AudioObjectGetPropertyData(object, &address, 0, nil, &size, &value) == noErr else { return "" }
    return value.map { $0.takeRetainedValue() as String } ?? ""
}

func channels(_ device: AudioObjectID, _ scope: AudioObjectPropertyScope) -> Int {
    var address = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreamConfiguration,
                                             mScope: scope, mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(device, &address, 0, nil, &size) == noErr,
          size >= MemoryLayout<AudioBufferList>.size else { return 0 }
    let storage = UnsafeMutableRawPointer.allocate(byteCount: Int(size), alignment: MemoryLayout<AudioBufferList>.alignment)
    defer { storage.deallocate() }
    guard AudioObjectGetPropertyData(device, &address, 0, nil, &size, storage) == noErr else { return 0 }
    return UnsafeMutableAudioBufferListPointer(storage.assumingMemoryBound(to: AudioBufferList.self))
        .reduce(0) { $0 + Int($1.mNumberChannels) }
}

func inventory() -> [String: Any] {
    let system = AudioObjectID(kAudioObjectSystemObject)
    let devices = ids(system, kAudioHardwarePropertyDevices)
    let rows: [[String: Any]] = devices.map { device in
        ["id": device, "uid": string(device, kAudioDevicePropertyDeviceUID),
         "name": string(device, kAudioObjectPropertyName),
         "inputs": channels(device, kAudioObjectPropertyScopeInput),
         "outputs": channels(device, kAudioObjectPropertyScopeOutput),
         "alive": scalar(device, kAudioDevicePropertyDeviceIsAlive) != 0,
         "subdevices": ids(device, kAudioAggregateDevicePropertyActiveSubDeviceList)
            .map { string($0, kAudioDevicePropertyDeviceUID) }]
    }
    return ["devices": rows,
            "default_output": string(scalar(system, kAudioHardwarePropertyDefaultOutputDevice), kAudioDevicePropertyDeviceUID),
            "system_output": string(scalar(system, kAudioHardwarePropertyDefaultSystemOutputDevice), kAudioDevicePropertyDeviceUID),
            "default_input": string(scalar(system, kAudioHardwarePropertyDefaultInputDevice), kAudioDevicePropertyDeviceUID),
            "permissions": ["screen": CGPreflightScreenCaptureAccess(), "accessibility": AXIsProcessTrusted()]]
}

@main
struct AudioDevices {
    static func main() {
        if CommandLine.arguments.contains("--request-permissions") {
            _ = CGRequestScreenCaptureAccess()
            let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
            _ = AXIsProcessTrustedWithOptions(options)
        }
        do {
            let data = try JSONSerialization.data(withJSONObject: inventory(), options: [.sortedKeys])
            print(String(decoding: data, as: UTF8.self))
        } catch {
            fputs("audio device inventory failed\n", stderr)
            exit(1)
        }
    }
}
