// Substitutes only visualSample() in the existing mute helper at build time.
// AX traversal, toolbar matching, reconciliation and JSON protocol stay shared.
func visualSample() async -> (Bool?, String, Bool) {
    guard CGPreflightScreenCaptureAccess() else {
        return (nil, "请在系统偏好设置中授权屏幕录制", false)
    }
    let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
    guard let rows = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else {
        return (nil, "无法读取会议窗口列表", false)
    }
    var found = false
    var observed: Bool? = nil
    for row in rows {
        guard let pid = row[kCGWindowOwnerPID as String] as? Int32,
              let app = NSRunningApplication(processIdentifier: pid),
              let bundle = app.bundleIdentifier, meetingBundles.contains(bundle),
              let windowID = row[kCGWindowNumber as String] as? UInt32,
              let rawBounds = row[kCGWindowBounds as String] as? NSDictionary,
              let bounds = CGRect(dictionaryRepresentation: rawBounds as CFDictionary),
              bounds.width >= 150, bounds.height >= 100 else { continue }
        let title = row[kCGWindowName as String] as? String ?? ""
        if bundle != "com.electron.lark.iron" &&
            !meetingTitles.contains(where: { title.localizedCaseInsensitiveContains($0) }) {
            continue
        }
        found = true
        guard let image = CGWindowListCreateImage(
            .null, .optionIncludingWindow, windowID, [.boundsIgnoreFraming, .bestResolution]) else {
            continue
        }
        let scale = CGFloat(image.width) / bounds.width
        let compact = bounds.width / bounds.height > 2.4 && bounds.height < 150
        guard let state = toolbarMute(image, scale: scale, compact: compact,
                                      frameWidth: bounds.width) else { continue }
        if let previous = observed, previous != state {
            return (nil, "多个会议窗口的麦克风图标状态不一致", true)
        }
        observed = state
    }
    if let state = observed {
        return (state, state ? "红色划线麦克风图标" : "灰色麦克风图标", true)
    }
    return (nil, found ? "未识别到麦克风图标" : "未找到屏幕上的飞书会议窗口", found)
}
