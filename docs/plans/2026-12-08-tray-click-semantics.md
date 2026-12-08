# T29 · 托盘左键打开、右键菜单

## 现象与定位

用户反馈：macOS 和 Windows 上右键点击托盘/菜单栏的「会参谋」图标会重新打开主窗口，而不是弹出功能菜单；期望左键单击打开客户端、右键显示功能菜单。

根因：`TrayIcon` 用 `QSystemTrayIcon.setContextMenu()` 绑定菜单，依赖平台默认行为：

- macOS（Qt 6.12 `qcocoasystemtrayicon`）：设置菜单后，状态栏按钮拦截鼠标按下弹出菜单，并在菜单开始跟踪时补发 `activated`。左键既弹菜单又触发 `Trigger`，于是同时打开窗口。
- Windows（Qt 6.12 `qwindowssystemtrayicon`）：右键 `WM_CONTEXTMENU` 触发原生菜单并发出 `Context`，左键 `NIN_SELECT` 发出 `Trigger`。左右键语义依赖原生实现，与 macOS 不一致。

## 实现

- 不再调用 `setContextMenu()`，改由 `activated` 显式分流：
  - `Trigger` / `DoubleClick` → 发出 `open_requested`，恢复窗口。
  - `Context` → 在光标处 `menu.popup(QCursor.pos())` 弹出功能菜单。
  - 其他原因（如中键）忽略。
- 菜单项与 `open_requested` 等信号保持不变；托盘图标状态逻辑不受影响。

## 验收与验证

- 单测：左键单击/双击只触发打开、不弹菜单；右键只弹菜单、不打开；中键无动作；托盘不再绑定平台上下文菜单。
- `ruff`、`pyright`、`gui` 单测通过。
- macOS 原生验证左键恢复窗口、右键弹出菜单；Windows 真机待验收。

## 验证结果（2026-12-08）

- 实现：移除 `setContextMenu()`；`activated` 分流 `Trigger`/`DoubleClick` → `open_requested`，`Context` → `menu.popup(QCursor.pos())`，其余忽略。
- 回归：新增 4 项（未绑定平台菜单、左键/双击只打开、右键只弹菜单、中键忽略），`gui` 全量 182 项单测通过；`ruff`、`pyright`（指向 `gui/.venv`）0 错误。
- 本机为 macOS，尚未做真实鼠标点击的菜单栏验证；Windows 真机同样待验收。未重新打包或发布。
