# T18 · macOS 最小化回弹与状态圆圈暂时消失

## 复现与初步定位

用户反馈：首次最小化后窗口立即恢复且状态圆圈不显示；再次最小化可以进入 Dock，恢复后仍无圆圈，切换到其他 App 后才重新显示。

当前 `MainWindow.changeEvent()` 在收到最小化事件时同步清除 `WindowMinimized` 并 `hide()`；`_on_app_state()` 又在 App 活跃且窗口隐藏时调用 `showNormal()`。这些操作会在 macOS 原生最小化过程中再次改变窗口状态，存在回弹与绘制时序冲突；需区分代码路径证据和原生实测结果。

## 实现任务（一个完整提交）

- [x] 使用不接触用户凭据、网络与音频的独立原生 Qt 窗口检查最小化行为。
- [x] macOS 最小化采用系统原生 Dock 行为，不在最小化事件内撤销状态或转托盘隐藏；菜单栏仍提供打开、连接等入口。Windows/generic 保留托盘最小化策略。
- [x] 保留 macOS 采集中关闭窗口后隐藏继续运行及从 Dock/菜单栏恢复的行为，补最小化/恢复与圆圈绘制回归。
- [x] 同步平台行为文档，运行 gui ruff、pyright、单测，记录原生验证结果与限制，完成后提交。

## 验收

连续两轮最小化不回弹，恢复后无需切换其他 App 即显示状态圆圈。最小化期间保持会话/连接状态；Windows 托盘及无托盘时的回退继续工作。原生窗口验证使用内存配置与假会话，避免访问用户 Keychain/凭据文件或实际采集音频。

## 验证结果（2026-12-08）

- 修复前：以 Cocoa 平台插件运行实际 `MainWindow`，调用 `showMinimized()` 后等待原生动画；两轮均回到 `minimized=false, visible=true, exposed=true`，同时 `_hidden_to_tray=true`，复现了最小化回弹与内部状态不一致。未把原始圆圈消失宣称为独立自动化复现成功。
- 修复后：相同原生窗口连续两轮最小化均为 `minimized=true, exposed=false, hidden_to_tray=false`；恢复均为 `minimized=false, exposed=true`。分别验证菜单恢复路径和通过 `NSWindow.deminiaturize:` 模拟系统 Dock 恢复。
- 原生恢复期间没有切换其他应用，圆圈 Paint 事件计数从 1 增至 3、再增至 5。恢复后使用系统 `screencapture -l` 捕获该窗口，确认红色状态圆圈存在；两种恢复路径截图 SHA256 相同。
- 单测新增两轮原生策略最小化/恢复、绿色圆圈像素检查及连接保持，以及采集中关闭隐藏后恢复；保留托盘策略和无托盘回退回归。GUI 全部 169 项单测通过，ruff 通过，pyright 0 errors。
- 验证使用内存配置与假会话，没有启动真实音频采集。尚未重新打包或执行用户实际点击 Dock 的验收；原生测试采用系统恢复方法模拟该路径。

Qt 文档说明 [`setWindowState()`](https://doc.qt.io/qt-6/qwidget.html#setWindowState) 会立即改变可见窗口状态、隐藏 widget，并再次产生 `WindowStateChange`；本次修复避免在 Cocoa 原生最小化事件内嵌套执行这些操作。
