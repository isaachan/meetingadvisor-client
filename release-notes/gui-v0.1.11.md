# gui-v0.1.11

- 版本：0.1.11（Windows、标准 macOS、Monterey 同步）
- Commit：`4f685e6`（功能提交；最终发布提交以 `gui-v0.1.11` tag 为准）
- 上一版本：`gui-v0.1.10`
- 时间：2026-12-14，+08:00

## 组件版本

| 模块 / 安装包 | 版本 | 本次是否变更 |
|---|---|---|
| recorder | 0.1.0 | 是，随 GUI 打包 |
| gui / Windows x64 | 0.1.11 | 是 |
| gui / 标准 macOS arm64（15+） | 0.1.11 | 是 |
| gui / Monterey arm64（12.3–12.x） | 0.1.11 | 是 |

## 变更

### 新功能

- 新增 Monterey 独立兼容包：复用登录、会话发现和上传，通过 BlackHole、多输出设备采集会议声音，提供权限与音频路由准备向导、旧系统静音截图和主 App 麦克风授权。
- 三个客户端包从同一源码提交构建，统一版本、统一 Release；清单区分标准 macOS 与 Monterey，缺包、重复包或错版本会阻止发布。

### 修复

- 标准 macOS 包固定 Python 3.11 / Qt 6.9.3，并显式指定 helper 的 macOS 15.0 部署目标，修复 15 上 helper 因缺少 Swift 动态库启动失败。
- SCK 组件启动时提前退出会立即返回真实错误，保留有界 stderr，避免只显示超时。
- 修复说话时绿色电平遮盖麦克风图标导致状态未知；保持静音与未知状态关闭 mic 的规则。
- 修复带旧 quarantine 属性的标准 macOS App 无法进入自动更新流程的问题。
- 两个 macOS App 的 plist 短版本与构建版本均同步为 GUI 版本，并在打包时验证；两个 macOS 正式包均要求稳定身份签名。

### 重构 / 测试 / 文档

- 增加全包原生二进制兼容性扫描和冻结运行时冒烟检查。
- CI 增加 Monterey 及共享 GUI/recorder 的兼容环境检查；新增三资产清单回归。
- AGENTS.md 与 release skill 明确：任何改动交付时三个包一起 bump、一起发版。

## 升级与迁移

- Windows 与标准 macOS 继续使用现有自动更新资产；macOS 15+ 选 `MeetingAdvisor-macos-arm64-v0.1.11.zip`。
- macOS 12.3–12.x 选 `MeetingAdvisorMonterey-macos-arm64-v0.1.11.zip`，解压安装 `MeetingAdvisorMonterey.app`。该包独立保存配置和登录，首次安装需要重新登录；已有兼容版覆盖安装保留其数据。
- Monterey 需要用户自行安装 BlackHole 2ch、配置多输出设备，并在飞书单独选择该输出；驱动不随包分发。Monterey 仍手动更新，不自动下载标准 macOS 包。
- macOS 包当前使用自签名证书、未公证，首次打开沿用右键「打开」方式。
- 不调整服务端契约或 `GUI_MIN_SUPPORTED`。

## 已知问题

- Monterey 12.6.1 VM 已确认登录、会话发现、权限授权与真实会议双路收音；目标真机、完整静音切换、设备切换和休眠恢复仍待验收。
- macOS 13/14 和 Intel Mac 未纳入本次支持与验收范围。
- Windows 本次未进行真机会议验收。

## 验证

- 本地：recorder 74 项、GUI 218 项、Monterey 41 项单测及三个模块 ruff/pyright 通过；GUI 218 项另在锁定的 Monterey 依赖环境通过。
- workflow actionlint、构建脚本 sh 语法与 release skill 元数据校验通过。
- 先前同一个标准候选包在 macOS 15.8.3 VM 与 macOS 26.6.2 laptop 经用户确认：双路音频/字幕、绿色电平及静音/开麦无问题；本次 0.1.11 构建不视为重新完成会议验收。
- 发布门槛：`GUI release` 必须通过质量检查、三个包构建、两个 macOS 包签名与冻结包检查后才创建 Release；发布执行结束后另核对资产 sha256、大小、签名、版本及 tag。
- 跨仓 e2e：本轮未运行。
