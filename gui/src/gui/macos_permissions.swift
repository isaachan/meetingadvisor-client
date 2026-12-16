// Loaded in the main App so TCC checks and grants belong to its identity.
import AVFoundation
import ApplicationServices
import CoreGraphics

@_cdecl("meetingadvisor_permission_status")
public func permissionStatus(_ kind: Int32) -> Int32 {
    switch kind {
    case 0: return CGPreflightScreenCaptureAccess() ? 3 : 2
    case 1: return Int32(AVCaptureDevice.authorizationStatus(for: .audio).rawValue)
    case 2: return AXIsProcessTrusted() ? 3 : 2
    default: return -1
    }
}

@_cdecl("meetingadvisor_permission_request")
public func requestPermission(_ kind: Int32) {
    switch kind {
    case 0: _ = CGRequestScreenCaptureAccess()
    case 1:
        if AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined {
            AVCaptureDevice.requestAccess(for: .audio) { _ in }
        }
    case 2:
        let options = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true]
        _ = AXIsProcessTrustedWithOptions(options as CFDictionary)
    default: break
    }
}
