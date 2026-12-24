# gui-v0.1.21

- 版本：0.1.21（Windows / 标准 macOS / Monterey 统一）
- 实现 Commit：`3103799`（T97）、`6b06da6`（T98）、`3d34702`（T99）、`f2ecee8`（T100）；正式产物以发布 tag 对应提交为准
- 上一版本：`gui-v0.1.20`
- 时间：2026-12-24T17:02:48+08:00

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| recorder | 0.1.0 | 是 |
| gui（Windows / 标准 macOS / Monterey） | 0.1.21（统一） | 是 |

## 变更

### 新功能

- 弹窗 reply 支持多条并存：FIFO 常驻卡、最多 4 条、各自手动关闭；toast 保持 9 秒自动消失与可关闭。
- 区分 reply 卡片与 toast 外观：reply 卡使用 440px 深色底 + 蓝色强调描边与常规字号；toast 改为 360px 更矮更轻的中性半透明底、小字号与更小正文上限，并按 kind 显示状态色点（running 绿 / paused 等橙 / ended 灰 / auto_online 蓝 / 失败红 / authorization 黄 / 未知灰）。

### 修复

- 修复 macOS 飞书会议窗口最小化/隐藏/切到其他 Space 时 mic 状态卡未知：Swift helper 区分“窗口不在屏幕”，仅在 AX 确认会议窗口且读到开麦、同时屏幕无会议窗口时按 AX 放行；窗口在屏幕但图标未识别/截图失败仍保持 fail-closed；同步 Monterey 兼容 adapter。
- 修复 reply 占满屏时 toast 不显示：布局前先为最新 toast 预留高度（含间距），在此预算内按 newest-first 裁剪最旧 reply，保证最新 reply 与最新 toast 都完整可见。

### 重构 / 测试 / 文档

- 更新弹窗、应用烟测、macOS 静音判定与 Monterey helper 回归测试；更新 `docs/plans/2026-12-24-popup-reply-toast.md` 与 `docs/plans/desktop-notify/CLIENT.md`。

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

- 本地测试：GUI 298、recorder 88、Monterey 41 项单测通过；三个模块 ruff/pyright 与 SCK Swift helper 编译通过。
- CI：`GUI release`（含 `quality` 门槛）结果待构建后核验。
- 产物：sha256 校验、两个 macOS `codesign --verify --deep --strict` 结论待构建后核验。
- e2e：未运行。
