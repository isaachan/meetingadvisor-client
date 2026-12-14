# T49 · 支持 macOS 12 Monterey 采集

## 现象

使用者（macOS Monterey，14 寸 MacBook Pro 2021，arm64）双击 `MeetingAdvisor.app` 后短暂停留即退出，无法进入登录页。

2026-12-14 补充：用户在 UTM macOS 12.6.1 中运行当前客户端，日志显示 `gui/app.py:12` 导入 `PySide6.QtCore` 时，`QtCore.abi3.so` 所需的 `__libcpp_verbose_abort` 符号无法从系统 `/usr/lib/libc++.1.dylib` 解析，产生未捕获的 `ImportError` 并退出。已确认失败发生在创建窗口之前；老板 12.7.2 机器的具体异常栈尚未取得。

## 开发边界（2026-12-14 更新）

- 按用户指定采用 trunk-based development，在当前仓库的 [`monterey/`](../../monterey/README.md) 内开发，不使用独立分支或 worktree。
- 兼容版的依赖锁定、构建入口、原生 helper、兼容后端、中间文件和产物均在该目录内维护；构建不回写现有 `gui` 的虚拟环境、源码生成文件或产物目录。
- 复用现有业务与上传逻辑，保留现有正式版的依赖、SCK 采集和发布流程。公共代码确需接线时，单独划分任务并验证正式版行为。
- 兼容版独立分发，防止自动更新装回不兼容的正式包；独立更新选择就绪前，测试包禁用自动安装正式版更新。
- T50 仅完成目录与边界文档。下列构建、后端与安装功能仍待实施和验证。

## 根因（两层）

1. **发布产物最低系统远高于 Monterey**：线上 `gui-v0.1.10` 的 macOS 包中，Qt 框架 `minos 14.4`，`shiboken6`、`PySide6/*.abi3.so` 与 Swift helper `minos 26.0`。启动时 Python 导入 PySide6 即被 dyld 拒绝，窗口尚未创建。该问题从 `gui-v0.1.0` 起就存在，所有已发布的 macOS 包都只能在实际为 macOS 26 的环境运行。
2. **采集能力本身也高于 Monterey**：当前 macOS loopback 依赖 ScreenCaptureKit 的 `SCStreamOutputType.audio`，该 API 从 **macOS 13.0** 才提供；`macos_mute.swift` 截图回退使用的 `SCScreenshotManager` / `pointPixelScale` 要求 **macOS 14.0**；Core Audio 进程级 tap 要求 **macOS 14.2**。Monterey 没有公开 API 捕获其他进程的系统音频。

因此“只改构建参数”只能让 app 在 Monterey 打开，仍采不到会议远端声音，不满足产品用途。

## 目标

- Monterey 12.3–12.7 上可安装、登录、发现会话、采集并上传飞书远端音频与本机麦克风，静音状态尽量可用。
- macOS 13+ 继续走现有 SCK 路径，不引入驱动依赖。
- 兼容版提供独立 arm64 包，现有正式版继续沿用原构建和分发路径。

## 非目标

- 不支持 Monterey 12.0–12.2（ScreenCaptureKit 框架从 12.3 才有）。
- 现有正式版继续使用 SCK，不要求安装虚拟声卡；兼容版在 12 上使用独立音频后端。

## 方案对比

| 方案 | 做法 | 优点 | 问题 |
|---|---|---|---|
| A. 虚拟声卡 + 多输出设备（推荐验证） | 用户安装 BlackHole 2ch（或公司自研 HAL 插件）；创建 Multi-Output（虚拟声卡 + 扬声器），优先仅在飞书内指定该输出；app 用 `sounddevice` 从虚拟声卡输入采集 | 复用现有 PCM/上行链路 | 需管理员权限安装驱动；需验证飞书独立输出和设备切换；BlackHole 为 GPL-3.0；自研驱动工作量大 |
| B. 服务端会议机器人 | 客户端在 12 上只做登录/控制，服务端 bot 入会采集 | 客户端零驱动 | 跨仓大改、依赖飞书会议能力，非本仓短期可交付 |
| C. 仅麦克风 | 12 上只采本地麦克风 | 无驱动 | 丢失远端声音，不满足会议 advisor |

## 选定方案 A（分阶段）

### Phase 0：12.3 启动基线（先决条件）

- 在 `monterey/` 内锁定独立 Python、PySide6 和打包工具版本。候选为 Python 3.12 与 PySide6 6.9.3；最终以包内原生依赖扫描和 VM 启动结果为准，不修改 `gui/pyproject.toml`。
- 在 `monterey/` 内新增构建入口：`MACOSX_DEPLOYMENT_TARGET=12.3`；兼容 Swift helper 用显式 `-target arm64-apple-macosx12.3`；`Info.plist` 写 `LSMinimumSystemVersion=12.3`。所有生成文件输出到兼容目录。
- 兼容入口只加载 Monterey 可用的后端与 helper；现有 SCK 音频 helper 不在 12 上运行，现有 helper 源码保持原有路径。兼容截图与静音 helper 在 `monterey/` 内实现。
- 在 `monterey/` 内新增构建守卫：扫描所有 Mach-O 与实际 `LSMinimumSystemVersion`，超过 12.3 直接失败；使用固定构建环境，现有正式版 CI 不变。
- Phase 0 验收：Monterey 上能打开登录页；13+/26 回归正常；构建守卫能拒绝当前 0.1.10 产物。

### Phase 1：macOS 12 虚拟设备采集源

- 在 `monterey/` 内新增虚拟音频设备采集后端：
  - 用 `sounddevice.InputStream` 打开虚拟设备输入（默认按名称匹配 `BlackHole 2ch`，可用环境变量覆盖）；
  - 转 float32、16 kHz、单声道，复用现有 `AudioFrame`/`SourceEvent` 协议；
  - 实现 pause/resume/stop、设备断连错误与重连语义，与 `sck_capture.py` 对齐。
- 由兼容入口接入虚拟设备源与兼容静音检测器，复用现有麦克风门控与上传协议；现有 `gui/src/gui/platforms/macos.py:create_sources` 保留原行为。所需最小公共接线单独评估与回归。
- 现有 `recorder` CLI 保留原行为；兼容版如需 CLI，使用显式兼容入口。
- 单测：设备名称匹配、采样率/声道转换、暂停 gap、停止清理、设备缺失时的明确错误。

### Phase 2：驱动安装与音频路由

- 推荐引导用户安装 BlackHole 2ch（不随包分发 GPL 二进制，给官网/IT 安装说明）；若公司禁止第三方驱动，改为自研 HAL plugin，作为独立工作流。
- 兼容版 GUI 增加“采集准备”向导/状态，现有正式版界面不增加该流程：
  1. 检测虚拟设备是否存在；
  2. 检测 Multi-Output Device 是否包含虚拟设备与实际播放设备；
  3. 给出 Audio MIDI Setup 与飞书扬声器设置步骤，验证飞书单独输出到多输出设备；不将全系统混音视为现有应用级采集的等价实现；
  4. 「重新检测」通过后才允许连接。
- 采集中检测相关设备与路由变化，路由失效时暂停并提示；恢复后按现有 gap 语义续传。
- 先做“检测 + 手动引导”，不做自动改系统输出；自动创建 Multi-Output 风险高，后续再评估。

### Phase 3：静音识别与兼容

- 当前门控不允许仅凭 AX 的“未静音”结果打开麦克风，因此不能直接删掉截图路径、声称功能不变。
- 在兼容 helper 中评估旧窗口截图接口，复用图标判断逻辑；保留 AX 读取与状态未知时关闭 mic 的策略。
- 用目标飞书版本在 Monterey 真机验证 AX 标签、窗口结构、截图缩放与静音切换。

### Phase 4：打包、发布与迁移

- 独立兼容版 arm64 zip，最低 macOS 12.3；驱动不随包。
- 在兼容版发布前确定产物命名、更新选择与安装/测试数据隔离；不直接复用正式版的自动安装更新入口。
- 更新 `monterey/README.md` 与兼容版发布说明，公共文档有必要时再同步。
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
- 兼容截图与 AX 在目标飞书版本的行为仍需验证，不能承诺仅靠旧截图 API 就完全等价。
- 已有 UTM 12.6.1 VM 可用于启动验证；其音频设备能力需单独确认，最终仍需 Monterey 真机采集验收。

## 待确认

1. 驱动路线：BlackHole 引导安装（最快）/ 公司自研 HAL plugin / 商用 Loopback。
2. 公司终端策略是否允许安装虚拟音频驱动。
3. 是否接受“用户需把系统输出切到 Multi-Output Device”的交互；还是要求 app 自动切换（风险更高）。
