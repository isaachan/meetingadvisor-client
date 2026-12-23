# gui-v0.1.20

- 版本：0.1.20（Windows / 标准 macOS / Monterey 统一）
- 实现 Commit：`c23d67c`（文档 `f91c713`）；正式产物以发布 tag 对应提交为准
- 上一版本：`gui-v0.1.19`
- 时间：2026-12-23T18:22:48+08:00

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| recorder | 0.1.0 | 是 |
| gui（Windows / 标准 macOS / Monterey） | 0.1.20（统一） | 是 |

## 变更

### 新功能

- 无。

### 修复

- 修复 Windows 麦克风静音检测误读他人图标：移除会议窗口内全局 `participant_view` / `small_window` 兜底，只允许本机行或带本机名称祖先的图标，避免主持人静音时误判为开麦导致 mic 与 loopback 双路上传、重复字幕。
- Windows 静音检测补齐诊断日志，detail 记录匹配到的行/图标及未命中时的候选信息，便于后续排查。

### 重构 / 测试 / 文档

- 新增 Windows 静音检测事故记录与排查文档 `docs/plans/2026-12-23-windows-mic-mute-diagnosis.md`，并在 `recorder/README.md` 增加入口。
- 补充 Windows 静音检测回归测试。

### 其他

- 无。

## 升级与迁移

- Windows、标准 macOS 与 Monterey 使用同一版本；Monterey 继续保持手动覆盖安装，不接入标准版自动更新。
- 不修改服务端最低版本策略，不涉及契约变更。

## 已知问题

- Windows 静音检测修复尚未在真实会议环境完成真机复测。
- 桌面通知的 macOS 全屏真机交互（跨 Space/全屏置顶、不抢焦点）待验收。
- 被动诊断模式尚未在目标同事的飞书版本/真实会议环境完成现场验证。
- 飞书 Rooms 个人会议室本版不支持。

## 验证

- 本地测试：GUI 290、recorder 88、Monterey 41 项单测通过；三个模块 ruff/pyright 与 SCK Swift helper 编译通过。
- CI：`GUI release`（含 `quality` 门槛）结果待构建后核验。
- 产物：sha256 校验、两个 macOS `codesign --verify --deep --strict` 结论待构建后核验。
- e2e：未运行。
