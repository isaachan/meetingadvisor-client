# T49 · 支持 macOS 12 Monterey 采集

## 现象

使用者（macOS Monterey，14 寸 MacBook Pro 2021，arm64）双击 `MeetingAdvisor.app` 后短暂停留即退出，无法进入登录页。

## 根因（两层）

1. **发布产物最低系统远高于 Monterey**：线上 `gui-v0.1.10` 的 macOS 包中，Qt 框架 `minos 14.4`，`shiboken6`、`PySide6/*.abi3.so` 与 Swift helper `minos 26.0`。启动时 Python 导入 PySide6 即被 dyld 拒绝，窗口尚未创建。该问题从 `gui-v0.1.0` 起就存在，所有已发布的 macOS 包都只能在实际为 macOS 26 的环境运行。
2. **采集能力本身也高于 Monterey**：当前 macOS loopback 依赖 ScreenCaptureKit 的 `SCStreamOutputType.audio`，该 API 从 **macOS 13.0** 才提供；`macos_mute.swift` 截图回退使用的 `SCScreenshotManager` / `pointPixelScale` 要求 **macOS 14.0**；Core Audio 进程级 tap 要求 **macOS 14.2**。Monterey 没有公开 API 捕获其他进程的系统音频。

因此“只改构建参数”只能让 app 在 Monterey 打开，仍采不到会议远端声音，不满足产品用途。

## 目标

- Monterey 12.3–12.7 上可安装、登录、发现会话、采集并上传飞书远端音频与本机麦克风，静音状态尽量可用。
- macOS 13+ 继续走现有 SCK 路径，不引入驱动依赖。
- 仍然只发布一个 arm64 包。

## 非目标

- 不支持 Monterey 12.0–12.2（ScreenCaptureKit 框架从 12.3 才有）。
- 不为 12 放弃 SCK；13+ 不要求安装虚拟声卡。

## 方案对比

| 方案 | 做法 | 优点 | 问题 |
|---|---|---|---|
| A. 虚拟声卡 + 多输出设备（推荐） | 用户安装 BlackHole 2ch（或公司自研 HAL 插件）；创建 Multi-Output（虚拟声卡 + 扬声器）并设为系统输出；app 用 `sounddevice` 从虚拟声卡输入采集 | 12 上唯一可行的系统音频方案；复用现有 PCM/上行链路 | 需管理员权限安装驱动；需引导音频路由；BlackHole 为 GPL-3.0；自研驱动工作量大 |
| B. 服务端会议机器人 | 客户端在 12 上只做登录/控制，服务端 bot 入会采集 | 客户端零驱动 | 跨仓大改、依赖飞书会议能力，非本仓短期可交付 |
| C. 仅麦克风 | 12 上只采本地麦克风 | 无驱动 | 丢失远端声音，不满足会议 advisor |

## 选定方案 A（分阶段）

### Phase 0：12.3 启动基线（先决条件）

- `gui/pyproject.toml`：`requires-python = ">=3.11,<3.14"`；`PySide6>=6.9,<6.10`。实测 6.9.3 的 Qt/shiboken 为 `minos 12.0`；6.10/6.11 实际为 15.0，6.12 为 26.0。
- `gui/macos/build.sh`：`MACOSX_DEPLOYMENT_TARGET=12.3`；Swift helper 用 `-target $(uname -m)-apple-macosx12.3`；`Info.plist` 写 `LSMinimumSystemVersion=12.3`。
- Swift 可用性守卫：
  - `sck_capture.swift`：13+ 的音频类型/入口加 `@available(macOS 13.0, *)`；12 上输出 `start-failed` 后退出（12 不会启动它）。
  - `macos_mute.swift`：`visualSample()` 及 `SCScreenshotManager`/`pointPixelScale` 路径加 `@available(macOS 14.0, *)`；12/13 仅走 AX，读不到即 `unknown`（沿用“未知不打开 mic”策略）。
- 新增 `gui/macos/check_deployment_target.py`：构建后扫描所有 Mach-O 与实际 `LSMinimumSystemVersion`，超过 12.3 直接失败；CI 固定 `macos-15`，不用 `macos-latest`。
- Phase 0 验收：Monterey 上能打开登录页；13+/26 回归正常；构建守卫能拒绝当前 0.1.10 产物。

### Phase 1：macOS 12 虚拟设备采集源

- 新增 `recorder/src/recorder/audio/macos_virtual_loopback.py`：
  - 用 `sounddevice.InputStream` 打开虚拟设备输入（默认按名称匹配 `BlackHole 2ch`，可用环境变量覆盖）；
  - 转 float32、16 kHz、单声道，复用现有 `AudioFrame`/`SourceEvent` 协议；
  - 实现 pause/resume/stop、设备断连错误与重连语义，与 `sck_capture.py` 对齐。
- `gui/src/gui/platforms/macos.py:create_sources`：macOS >=13 用 `SwiftLoopbackSource`，12.3–12.x 用虚拟设备源；mic 不变。
- `recorder` CLI 的 real 模式同样按版本选择，避免 GUI/CLI 行为分叉。
- 单测：设备名称匹配、采样率/声道转换、暂停 gap、停止清理、设备缺失时的明确错误。

### Phase 2：驱动安装与音频路由

- 推荐引导用户安装 BlackHole 2ch（不随包分发 GPL 二进制，给官网/IT 安装说明）；若公司禁止第三方驱动，改为自研 HAL plugin，作为独立工作流。
- GUI 增加“采集准备”向导/状态：
  1. 检测虚拟设备是否存在；
  2. 检测默认输出是否为包含虚拟设备的 Multi-Output Device；
  3. 给出 Audio MIDI Setup 步骤，设置系统输出（飞书跟随系统输出）；
  4. 「重新检测」通过后才允许连接。
- 采集中监听默认输出/设备变化，路由被改走时暂停并提示；恢复后按现有 gap 语义续传。
- 先做“检测 + 手动引导”，不做自动改系统输出；自动创建 Multi-Output 风险高，后续再评估。

### Phase 3：静音识别与兼容

- 12/13 仅 AX；若 AX 读不到飞书麦克风按钮，状态为 unknown，不自动开 mic（现有策略）。
- 用目标飞书版本在 Monterey 真机验证 AX 标签与窗口结构。

### Phase 4：打包、发布与迁移

- 一个 arm64 zip，最低 macOS 12.3；驱动不随包。
- 更新 `gui/README.md`、`gui/DESIGN.md`、release notes。
- 迁移注意：0.1.x 老客户端在 <26 的机器上无法启动，自动更新不会执行；这些用户（含本次反馈的笔记本）需要手动下载并覆盖安装修复版一次。

## 验收

- Monterey 12.7 + 飞书：远端声音可听、loopback 有非静音数据、mic 正常、静音状态正确、断线重连与 gap 正常。
- macOS 13/14/26：不安装驱动，SCK 路径无回归。
- 构建守卫：当前 0.1.10 产物必须被拒绝；新产物所有 Mach-O `<= 12.3` 且 plist 一致。
- 真机音频：远端语音 STT 可识别，无明显回声/漂移；切换输出设备后能恢复。

## 工作量与风险

| 阶段 | 预估 |
|---|---|
| Phase 0 构建基线 + Swift 守卫 | 1–2 天 |
| Phase 1 虚拟设备采集源 | 2–3 天 |
| Phase 2 安装引导 + 路由检测 | 3–5 天 |
| Phase 3 静音兼容 + Phase 4 打包/QA | 3–5 天（需 Monterey 真机） |

风险：

- 虚拟声卡需要管理员权限，且可能违反公司终端/驱动策略；这是能否支持 Monterey 的前置决策。
- BlackHole 为 GPL-3.0；自研 HAL plugin 需要额外签名、安装器与长期维护。
- 多输出设备改变用户音频路径，支持成本高；用户切换输出会导致采集中断。
- 12/13 无截图静音识别回退，部分飞书版本可能读不到 mic 状态。
- 无 Monterey 真机/虚拟机时无法完成最终验收。

## 待确认

1. 驱动路线：BlackHole 引导安装（最快）/ 公司自研 HAL plugin / 商用 Loopback。
2. 公司终端策略是否允许安装虚拟音频驱动。
3. 是否接受“用户需把系统输出切到 Multi-Output Device”的交互；还是要求 app 自动切换（风险更高）。
