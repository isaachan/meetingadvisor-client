# T49 · 支持 macOS 12 Monterey 采集

## 现象

使用者（macOS Monterey，14 寸 MacBook Pro 2021，arm64）双击 `MeetingAdvisor.app` 后短暂停留即退出，无法进入登录页。

2026-12-14 补充：用户在 UTM macOS 12.6.1 中运行当前客户端，日志显示 `gui/app.py:12` 导入 `PySide6.QtCore` 时，`QtCore.abi3.so` 所需的 `__libcpp_verbose_abort` 符号无法从系统 `/usr/lib/libc++.1.dylib` 解析，产生未捕获的 `ImportError` 并退出。已确认失败发生在创建窗口之前；老板 12.7.2 机器的具体异常栈尚未取得。

## 开发边界（2026-12-14 更新）

- 按用户指定采用 trunk-based development，在当前仓库的 [`monterey/`](../../monterey/README.md) 内开发，不使用独立分支或 worktree。
- 兼容版的依赖锁定、构建入口、原生 helper、兼容后端、中间文件和产物均在该目录内维护；构建不回写现有 `gui` 的虚拟环境、源码生成文件或产物目录。
- 复用现有业务与上传逻辑，保留现有正式版的依赖、SCK 采集和发布流程。公共代码确需接线时，单独划分任务并验证正式版行为。
- 兼容版独立分发，防止自动更新装回不兼容的正式包；独立更新选择就绪前，测试包禁用自动安装正式版更新。
- T50 完成目录与边界文档；T51/T52 实现原生 helper、虚拟设备后端与独立客户端；T53 提供独立构建、软件包扫描和打包冒烟。目标系统 VM 与真实飞书音频验收仍单独保留。

## 根因（两层）

1. **发布产物最低系统远高于 Monterey**：已检查的线上 `gui-v0.1.10` macOS 包中，Qt 框架 `minos 14.4`，`shiboken6`、`PySide6/*.abi3.so` 与 Swift helper `minos 26.0`。12.6.1 VM 日志进一步确认：Python 导入 PySide6 时，dyld 无法解析系统 libc++ 符号，导入失败并产生未捕获的 `ImportError`，窗口尚未创建。不将该次异常栈外推为所有历史版本的实际运行结果。
2. **采集能力本身也高于 Monterey**：当前 macOS loopback 依赖 ScreenCaptureKit 的 `SCStreamOutputType.audio`，该 API 从 **macOS 13.0** 才提供；`macos_mute.swift` 截图回退使用的 `SCScreenshotManager` / `pointPixelScale` 要求 **macOS 14.0**；Core Audio 进程级 tap 要求 **macOS 14.2**。Monterey 没有公开 API 捕获其他进程的系统音频。

因此“只改构建参数”只能让 app 在 Monterey 打开，仍采不到会议远端声音，不满足产品用途。

## 目标

- Monterey 12.3–12.7 上可安装、登录、发现会话、采集并上传飞书远端音频与本机麦克风，静音状态尽量可用。
- macOS 13+ 继续走现有 SCK 路径，不引入驱动依赖。
- 兼容版提供独立 arm64 包，现有正式版继续沿用原构建和分发路径。

## 非目标

- 本轮以 macOS 12.3 作为部署基线，不扩展验证 Monterey 12.0–12.2。
- 现有正式版继续使用 SCK，不要求安装虚拟声卡；兼容版在 12 上使用独立音频后端。

## 方案对比

| 方案 | 做法 | 优点 | 问题 |
|---|---|---|---|
| A. 虚拟声卡 + 多输出设备（推荐验证） | 用户安装 BlackHole 2ch（或公司自研 HAL 插件）；创建 Multi-Output（虚拟声卡 + 扬声器），优先仅在飞书内指定该输出；app 用 `sounddevice` 从虚拟声卡输入采集 | 复用现有 PCM/上行链路 | 需管理员权限安装驱动；需验证飞书独立输出和设备切换；BlackHole 为 GPL-3.0；自研驱动工作量大 |
| B. 服务端会议机器人 | 客户端在 12 上只做登录/控制，服务端 bot 入会采集 | 客户端零驱动 | 跨仓大改、依赖飞书会议能力，非本仓短期可交付 |
| C. 仅麦克风 | 12 上只采本地麦克风 | 无驱动 | 丢失远端声音，不满足会议 advisor |

## 选定方案 A（分阶段）

### Phase 0：12.3 启动基线（先决条件）

- 在 `monterey/` 内使用独立 CPython 3.11（本机为 3.11.7），通过 `requirements.lock` 锁定 PySide6 Essentials 6.9.3 和全部依赖；不修改 `gui/pyproject.toml`。本地包扫描已确认 Qt 与绑定最低为 12.0，兼容 helper 为 12.3；T54 已通过 UTM 12.6.1 的实际包启动检查。
- 在 `monterey/` 内新增构建入口：`MACOSX_DEPLOYMENT_TARGET=12.3`；兼容 Swift helper 用显式 `-target arm64-apple-macosx12.3`；`Info.plist` 写 `LSMinimumSystemVersion=12.3`。所有生成文件输出到兼容目录。
- 兼容入口只加载 Monterey 可用的后端与 helper；现有 SCK 音频 helper 不在 12 上运行，现有 helper 源码保持原有路径。兼容截图与静音 helper 在 `monterey/` 内实现。
- 构建守卫为 `monterey/tools/check_bundle.py`：扫描所有 Mach-O 与实际 `LSMinimumSystemVersion`，超过 12.3、缺少 arm64、存在包外非系统库依赖或本次 VM 缺失符号的强依赖即失败；现有正式版 CI 不变。
- Phase 0 验收：Monterey 上能打开登录页；13+/26 回归正常；构建守卫能拒绝当前 0.1.10 产物。

### Phase 1：macOS 12 虚拟设备采集源

- 在 `monterey/` 内新增虚拟音频设备采集后端：
  - 用 `sounddevice.RawInputStream` 打开向导选定的 BlackHole 输入，设备 UID 与名称分别用于实时检查与 PortAudio 选择，歧义设备拒绝连接；
  - 使用 soxr 高质量流式转换为 float32、16 kHz、单声道，复用现有 `AudioFrame`/`SourceEvent` 协议；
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
- 当前无法启动的旧客户端不能自行完成自动更新。兼容版以独立 App 名、Bundle ID、数据目录和开机启动项安装，首次重新登录；测试版采用兼容包手动更新，服务端最低版本门控继续生效。

## 验收

- Monterey 12.7 + 飞书：远端声音可听、loopback 有非静音数据、mic 正常、静音状态正确、断线重连与 gap 正常。
- macOS 13/14/26：不安装驱动，SCK 路径无回归。
- 构建守卫：当前 0.1.10 产物必须被拒绝；新产物所有 Mach-O `<= 12.3` 且 plist 一致。
- 真机音频：远端语音 STT 可识别，无明显回声/漂移；切换输出设备后能恢复。

## 实现与验证记录

- 新增代码、构建与测试均在 `monterey/`；现有 `gui`、`recorder` 与正式发布 workflow 源码未修改。
- 原生截图 helper 在构建目录组合共享 AX/图标算法与 `CGWindowListCreateImage` 适配；支持独立会议进程及主进程中带会议标题的窗口。
- 兼容版覆盖设备与路由拒绝、权限与确认门控、重采样及抗混叠、暂停/恢复/断连 gap、最终缓冲排空、登录与会话发现、真实双源 WS 协议上传及静音控制、更新和开机启动隔离。
- 本机实际冻结包通过窗口、Qt、PortAudio、重采样、CA 文件、设备诊断 helper 和静音样例冒烟；115 个原生文件通过部署目标、架构与依赖检查。检查报告随包放入 `monterey/dist/`。
- 现有 GUI/recorder 回归与兼容版测试记录在 `monterey/build/`，可用 `monterey/check.sh` 重跑。
- T54（2026-12-14）：通过仅绑定宿主 VM 网桥的临时 HTTP 服务，将 T53 实际 zip 传入用户的 UTM macOS 12.6.1（21G217，arm64）。SHA-256 校验通过；解包和安装后的 `codesign --verify --deep --strict` 通过，安装路径为 `/Applications/MeetingAdvisorMonterey.app`，现有正式版 App 保留。
- VM 实际冻结包 `--smoke-report` 成功，终端显示 `VM_SMOKE_OK`：Qt 6.9.3、Python 3.11.7、PortAudio、CA 文件、原生设备 helper（枚举 1 个设备）、静音样例及 16000 帧重采样均通过，正式版自动更新计时器未启用。VM 原始报告保存在用户 `~/Downloads/MeetingAdvisorMonterey-validation/vm-smoke-report.json`；宿主随包报告标明结果来自 VM 终端观察。
- 随后通过 `open` 正常启动已安装 App，实际 Cocoa 登录窗口显示「会参谋 · Monterey」，原 `__libcpp_verbose_abort` 导入错误未再出现。临时 HTTP 服务已关闭；未请求录音/屏幕/辅助功能权限，未安装 BlackHole，也未操作登录授权。
- 以上完成 VM 安装与启动验收；登录、会话发现及 Monterey 真机真实飞书会议采集仍待验收。

风险：

- 虚拟声卡需要管理员权限，且可能违反公司终端/驱动策略；这是能否支持 Monterey 的前置决策。
- BlackHole 为 GPL-3.0；自研 HAL plugin 需要额外签名、安装器与长期维护。
- 多输出设备改变用户音频路径，支持成本高；用户切换输出会导致采集中断。
- 兼容截图与 AX 在目标飞书版本的行为仍需验证，不能承诺仅靠旧截图 API 就完全等价。
- 已有 UTM 12.6.1 VM 可用于启动验证；其音频设备能力需单独确认，最终仍需 Monterey 真机采集验收。

## 剩余验收

1. 在已通过启动验收的 UTM 12.6.1 上继续验证登录和会话发现。
2. 确认目标环境允许安装 BlackHole，并验证飞书独立扬声器设置；客户端不自动改系统音频输出。
3. 在 Monterey 真机完成双源音频、静音识别、其他应用隔离、耳机切换与休眠恢复验收。

## T55–T56：麦克风权限修复与 VM 更新

- 当前 r1 的「请求授权」只调用屏幕和辅助功能接口，准备检查也没有麦克风状态，导致用户无法在系统的麦克风列表手动添加 App。修复保持在 `monterey/` 内。
- 新增以 macOS 12.3 为目标的 AVFoundation 动态库，由主 App 进程通过 ctypes 加载；查询 `authorizationStatus(for: .audio)`，点击请求时异步调用 `requestAccess`，不打开音频流。避免在 helper 进程申请导致授权主体不一致。
- 准备向导轮询请求结果，显示未请求/等待授权/拒绝或受限/已授权/组件不可用；提供麦克风隐私设置入口，缺少授权时禁止完成准备与开始采集。启动和冒烟仅查询权限，不自动弹窗。
- 保持现有 Bundle ID、签名身份和数据目录，兼容包修订号升为 r2；构建元数据、plist 和 zip 命名使用同一修订号。
- T55 覆盖异步授权、拒绝与未知状态阻断、准备向导刷新和主进程原生库加载，运行仓库要求的检查后提交。T56 从已提交代码构建，验证二进制兼容性、签名及冻结包；在 VM 退出旧版、备份替换，验证授权交互，保留原配置和正式版 App。

T55 检查结果：40 项兼容版（含原生库在当前进程加载、异步授权 UI、拒绝/撤销/未知状态阻断）、204 项 GUI 与 62 项 recorder 回归全部通过；三模块 ruff 与 pyright 通过。主 App、原生库与构建均在 `monterey/` 内，未修改正式版业务源码。

T56 安装记录：从干净提交 `22bead71dbb6752d2934c13816814d95c60258c2` 构建 0.1.10-r2，zip SHA-256 为 `06a7730d9be462fe14a7926ae2c30b96c4b854790f5155bcd9cb9db51e50e0eb`。116 个原生文件扫描、签名及解压后的实际冻结包冒烟通过。通过 VM 网桥临时 HTTP 服务传入 UTM 12.6.1（21G217，arm64），备份旧版至 `~/Downloads/MeetingAdvisorMonterey-validation/backups/` 后替换；替换前后配置/凭据校验一致，VM 冒烟输出 `R2_VM_SMOKE_OK CONFIG_PRESERVED`，正常启动保留已登录状态。新原生库正确报告麦克风 `not_determined`（尚未请求），启动与冒烟未弹出授权请求；用户在系统弹窗点击允许后，已直接读取 VM 实际向导确认屏幕录制、辅助功能、麦克风均显示「已授权」，完成授权交互验收。向导中的飞书路由确认框仍未勾选，实际飞书输出与会议采集尚未验收。临时 HTTP 服务已关闭。


T58 VM 音频复测（2026-12-14）：VM 已完成登录、会话发现并启动真实会议采集。最初 loopback 全零经 T57 定位为飞书扬声器实际使用「与系统一致」，未送往 BlackHole；用户修正为多输出设备后确认 loopback 可采集，随后确认 mic 正常，目前无新问题。保留现有 r2 软件包，不为路由设置问题修改采集代码。此处为用户复测反馈；静音切换、设备切换、休眠恢复及老板 12.7.2 真机验收未逐项完成，T49 仍不标记产品支持完成。
