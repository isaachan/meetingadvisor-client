# gui-v0.1.19

- 版本：0.1.19（Windows / 标准 macOS / Monterey 统一）
- 实现 Commit：`2432830`；正式产物以发布 tag 对应提交为准
- 上一版本：`gui-v0.1.18`
- 时间：2026-12-23T17:00:35+08:00

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| recorder | 0.1.0 | 否 |
| gui（Windows / 标准 macOS / Monterey） | 0.1.19 | 是 |

## 变更

### 新功能

- 设置页隐藏服务器地址配置（使用内置服务器）；连接地址新增 `GUI_SERVER_URL` 环境变量覆盖，仅用于开发/测试，不落盘，非法值忽略并回退；同步补充根 README、GUI/Monterey/Windows 文档。
- 设置页移除「关于」入口与弹窗，版本信息移入托盘菜单：显示「检查更新（vX.Y.Z）」，发现可更新版本时显示「发现新版本 (v当前 -> v目标)」。

### 修复

- 修复托盘更新菜单项重复显示：托盘只保留一个更新入口，按状态在「检查更新（v当前）」「发现新版本 (v当前 -> v目标)」「正在下载更新…」「检查更新失败」等文案间互斥切换，不再同时显示「检查更新」与更新动作。

### 重构 / 测试 / 文档

- 发版 macOS 作业迁移到本机 self-hosted runner（`macos-arm64`）：`check`、`quality`、`release` 及标准 macOS、Monterey 两个包在本机构建，仅 Windows 包继续使用 GitHub 托管 `windows-latest`；`quality` 支持指定 runner 并仅在 Linux 安装 Qt 依赖；`GUI release retry` 识别任意因托管 runner 未分配而取消的 build job；同步更新 AGENTS 与 release skill。
- 更新托盘/设置/配置/版本显示相关回归测试。

### 其他

- 无。

## 升级与迁移

- Windows、标准 macOS 与 Monterey 使用同一版本；Monterey 继续保持手动覆盖安装，不接入标准版自动更新。
- 不修改服务端最低版本策略，不涉及契约变更。
- 设置页不再提供服务器地址修改；需要切换服务器地址时使用 `GUI_SERVER_URL` 环境变量（不落盘）或重新配置。

## 已知问题

- 桌面通知的 macOS 全屏真机交互（跨 Space/全屏置顶、不抢焦点）待验收；Windows 弹窗与托盘改动待真机复测。
- 被动诊断模式尚未在目标同事的飞书版本/真实会议环境完成现场验证。
- 飞书 Rooms 个人会议室本版不支持。

## 验证

- 本地测试：GUI 290、recorder 83、Monterey 41 项单测通过；三个模块 ruff/pyright 与 SCK Swift helper 编译通过。
- CI：`GUI release`（含 `quality` 门槛）结果待构建后核验。
- 产物：sha256 校验、两个 macOS `codesign --verify --deep --strict` 结论待构建后核验。
- e2e：未运行。
