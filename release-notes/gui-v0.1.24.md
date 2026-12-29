# gui-v0.1.24

- 版本：0.1.24（Windows / 标准 macOS / Monterey 统一）
- 实现 Commit：`a63cf2d`（含 T105、T106.1–T106.6）；正式产物以发布 tag 对应提交为准
- 上一版本：`gui-v0.1.23`
- 时间：2026-12-29T18:52:04+08:00

## 组件版本

| 模块 | 版本 | 本次是否变更 |
|---|---|---|
| recorder | 0.1.0 | 否 |
| gui（Windows / 标准 macOS / Monterey） | 0.1.24（统一） | 是 |

## 变更

### 新功能

- 对齐 Advisor API v2.29：同一飞书账号只绑定一台电脑。登录上报本机设备名，冲突时展示旧机名并支持「移除旧电脑并绑定本机」或取消；旧机/撤销凭据 401 立即停采停报回登录。
- 新增本机飞书 ByteView 日志检测：合并轮转文件并交叉校验 `rtc-sdk` 与 FALCON 两层证据，启动回放约 3 秒复核，明确离会立即停止，断档/异常/冲突保持 `unknown`；仅用于本机判定，不上传原始日志或 RID/UID。
- 新增 `POST /gui/presence` 上报：状态变化立即发送、运行期 5 秒心跳、单请求串行合并最新状态、失败退避重试，适配 401/426/400。
- 采集增加本机与云端双重门禁：本机 `joined` 会议 ID 必须匹配会话 `vc_meeting_id`，且 presence 上报成功确认未超过 15 秒；仅手机入会、离会、日志缺失/断档/冲突、会议切换或上报失联均不会自动上线或保持采集，并给出本地原因提示。
- 自动会话仅在自动连接偏好开启、本机确认目标会议且唯一 `running` 时退避重连；`paused`/`draining` 停传。Monterey 复用同一绑定、日志检测与门禁逻辑，不依赖静音检测器判定在会。

### 修复

- 忽略空的 `LeaveRoom` 行，避免本机会议状态误报日志断档而长期保持 `unknown`。

### 重构 / 测试 / 文档

- 更新 `CONTRACT.md` 目标契约至 v2.29；补充 GUI 设计、标准版与 Monterey 使用说明及本地/自动化回归。
- 新增登录换机、ByteView 日志解析与启动回放、presence 上报、会话门禁与自动上线回归测试。
- 发布流水线提速：质量矩阵与发布步骤改用 GitHub 托管 runner，macOS/Windows 打包保持专用 runner。

### 其他

- 三包继续从同一提交、同一版本发布；Monterey 仍为手动覆盖安装。

## 升级与迁移

- 服务端 v2.29 通过 `X-Client-Version` 与 `GUI_MIN_SUPPORTED` 强制旧版本升级；发布前需由服务端确认最低支持版本指向 0.1.24。
- Windows、标准 macOS 与 Monterey 统一更新至 0.1.24；Monterey 不接入标准版自动更新，需手动覆盖安装。
- 首次升级后可能需要重新登录并确认电脑绑定；关闭客户端不会解绑。

## 已知问题

- Windows 正式飞书日志路径、跨日、异常退出与日志断档，以及 Monterey 本机日志对照、手机 X/电脑 Y 双端双场实测仍为发布前现场门禁。

## 验证

- 本地测试：GUI 355、recorder 88、Monterey 43 项单测通过；三个模块 ruff/pyright 与 SCK Swift helper 编译通过。
- CI：`GUI release`（含 `quality` 门槛）结果待构建后核验。
- 产物：sha256 校验、两个 macOS `codesign --verify --deep --strict` 结论待构建后核验。
- e2e：未运行。
