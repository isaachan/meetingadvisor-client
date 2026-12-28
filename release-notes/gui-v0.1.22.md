# gui-v0.1.22

- 版本：0.1.22（Windows / 标准 macOS / Monterey 统一）
- 实现 Commit：`fcd6e17`（T101）、`4ddc336`（T102）、`63c97e6`（T103）；正式产物以发布 tag 对应提交为准
- 上一版本：`gui-v0.1.21`
- 时间：2026-12-28T10:03:41+08:00

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| recorder | 0.1.0 | 否 |
| gui（Windows / 标准 macOS / Monterey） | 0.1.22（统一） | 是 |

## 变更

### 新功能

- macOS 标准版与 Monterey 兼容版改为仅驻留菜单栏：应用包设置 `LSUIElement=true` 并在运行时使用 Accessory 激活策略，不再显示 Dock 图标，也不进入 Cmd+Tab；主窗口、设置、权限、采集准备及更新提示显示时主动切到前台，隐藏的主窗口仍只从菜单栏恢复。
- Windows 客户端改为仅驻留通知区域：所有非弹出顶层窗口隐藏任务栏按钮并移出 Alt+Tab，只保留托盘图标；通知区域不可用时关闭主窗口会先恢复任务栏按钮再最小化。

### 修复

- 无。

### 重构 / 测试 / 文档

- 两个 macOS 包的打包校验强制要求 `LSUIElement=true`；新增 macOS 激活策略、Windows 任务栏样式、顶层窗口显示事件与托盘回退回归测试。
- 同步 GUI 设计文档、GUI README、Windows README 与 Monterey README。

### 其他

- 无。

## 升级与迁移

- Windows、标准 macOS 与 Monterey 使用同一版本；Monterey 继续保持手动覆盖安装，不接入标准版自动更新。
- 不修改服务端最低版本策略，不涉及契约变更。
- 已安装旧版需要升级到本版本后才会隐藏 Dock 图标 / Windows 任务栏按钮；macOS 标准版可从菜单栏图标重新打开。

## 已知问题

- macOS 菜单栏仅驻留与 Windows 任务栏隐藏的交互仍需真机完整验收；Windows 静音检测修复尚未在真实会议环境完成真机复测。
- 桌面通知的 macOS 全屏真机交互（跨 Space/全屏置顶、不抢焦点）待验收。
- 被动诊断模式尚未在目标同事的飞书版本/真实会议环境完成现场验证。
- 飞书 Rooms 个人会议室本版不支持。

## 验证

- 本地测试：recorder 88、GUI 303、Monterey 43 项单测通过；三个模块 ruff、pyright 与 SCK Swift helper 编译通过。
- CI：`GUI release`（含 `quality` 门槛）结果待构建后核验。
- 产物：sha256 校验、两个 macOS `codesign --verify --deep --strict` 结论待构建后核验。
- e2e：未运行。
