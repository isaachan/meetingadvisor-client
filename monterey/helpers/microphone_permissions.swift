// Loaded by the main App, so TCC grants access to the App rather than a helper.
import AVFoundation

@_cdecl("monterey_microphone_status")
public func microphoneStatus() -> Int32 {
    Int32(AVCaptureDevice.authorizationStatus(for: .audio).rawValue)
}

@_cdecl("monterey_microphone_request")
public func requestMicrophone() {
    if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined {
        AVCaptureDevice.requestAccess(for: .audio) { _ in }
    }
}
