# Monterey 兼容版

在同一 trunk、同一仓库内开发 macOS Monterey 兼容版，相关构建配置和兼容实现集中在本目录。实施计划见 [T49](../docs/plans/2026-12-13-macos-monterey-support.md)。

## 当前状态

已实现独立构建、虚拟音频设备采集、流式重采样、断连恢复、旧系统截图与静音识别、准备向导及独立运行数据。与标准版一致，应用不显示 Dock 图标，仅驻留菜单栏。复用现有 GUI 与上传协议，未修改现有 `gui`/`recorder` 源码。
Monterey 复用标准版的单电脑绑定、本机 ByteView 日志在会检测、`POST /gui/presence` 上报和会话门禁；日志路径与标准版一致（`~/Library/Application Support/LarkShell/sdk_storage/log/native-pc-sdk/`），不再以静音检测器作为在会或自动上线依据。独立数据目录与 Bundle ID 仍使兼容版作为独立设备登录，同一飞书账号的电脑绑定冲突规则与标准版一致。

当前为兼容测试版：本机合成音频/协议/界面检查与目标系统真实会议验收分别记录，不将本机构建成功视为已通过 Monterey 真机验收。

r2 已在 UTM 12.6.1 完成更新安装与授权交互验证：旧 App 已备份，配置和凭据保持一致，用户允许系统麦克风请求后，实际准备向导的三项权限全部显示已授权。随后在真实会议复测中，用户确认将飞书扬声器设为多输出设备后 loopback 和 mic 均正常。该结果为 VM 用户复测通过；静音切换、设备切换、休眠恢复及目标真机仍需单独验收。

r2 补充主 App 内的麦克风权限申请与状态检测。「请求授权」会弹出系统麦克风授权提示，准备向导分别显示三项权限；麦克风尚未授权时不能完成准备或开始采集。已拒绝时使用「麦克风权限」进入系统设置，不需要也不能手动向麦克风列表添加 App。查询与授权由主 App 加载的 AVFoundation 动态库执行，不在设备 helper 子进程执行；启动和冒烟只查询，不自动请求权限或打开音频流。

已在 UTM macOS 12.6.1 中观察到现有客户端导入 `PySide6.QtCore` 失败：`QtCore.abi3.so` 依赖的 `__libcpp_verbose_abort` 符号无法从系统 `/usr/lib/libc++.1.dylib` 解析。2026-12-14 已在该 VM（12.6.1 / 21G217 / arm64）安装兼容版 0.1.10-r1：包校验、签名检查和冻结运行时冒烟通过，正常启动显示「会参谋 · Monterey」登录窗口，原缺失符号错误未再出现。登录和会话发现尚未验证；完整音频行为还需验证虚拟机设备能力，并在目标系统真机上验收。

## 隔离边界

- 构建：独立虚拟环境、依赖锁定、入口、helper、构建中间文件和产物，全部放在本目录下。构建不得写入 `gui/.venv`、`gui/build`、`gui/dist` 或共享源码中的生成文件。
- 依赖：兼容版单独固定 Python、PySide6 与打包工具版本；现有 `gui/pyproject.toml`、正式版构建脚本保持原有路径；发布 workflow 同时构建两个 macOS 包及 Windows 包。
- 业务：复用 `gui` 和 `recorder` 的登录、会话、配置及上传逻辑，避免复制完整客户端。新增兼容后端通过兼容入口接入；公共接口确需修改时，单独划分任务并验证现有路径。
- 采集：Monterey 的虚拟音频设备后端、截图与静音识别适配置于本目录。现有 SCK 与静音 helper 保留；正式版不加载兼容后端。
- 分发：兼容包使用明确区分的产物名；更新选择必须区分兼容版和正式版。独立更新入口就绪前，兼容测试包不自动安装正式版更新。
- 运行数据：构建目录隔离不代表配置、凭据、日志或音频目录已经隔离。验证前明确测试数据目录与安装位置，避免并行实例影响现有客户端。

## 实施顺序

1. 建立兼容构建与二进制最低系统检查，在 12.6.1 VM 验证启动、登录、会话发现。
2. 实现兼容采集与静音识别，验证仅采集飞书声音及本机静音控制。
3. 验证设备切换、断线恢复、安装与更新，以及现有正式版回归。

每个实现任务分别记录到 `TODO.md`，运行仓库要求的检查后独立提交。完整采集验收完成前，不将测试包标记为功能完整的 Monterey 支持版本。

## 本地构建与检查

需要 Apple Silicon Mac、Xcode Command Line Tools 和 CPython 3.11。首次构建可通过 `MONTEREY_PYTHON=/绝对路径/python3.11` 指定解释器；已有 `.venv` 时使用该独立环境。构建锁定 `requirements.lock` 中全部依赖，包含 PySide6 Essentials 6.9.3、NumPy 1.26.4、soxr 0.5.0.post1 和 PyInstaller 6.19.0。

```sh
./monterey/build.sh
./monterey/check.sh
```

`build.sh` 生成独立 helper、元数据、图标与软件包；扫描所有原生二进制的 arm64 架构、最低系统要求、包外动态库依赖和本次 VM 缺失的 libc++ 强依赖符号；签名后自动运行实际冻结包的本机冒烟，通过后才生成 zip。可用时使用本机 `MeetingAdvisor Self-Signed` 身份签名，也可用 `MONTEREY_SIGNING_IDENTITY` 指定身份；本地测试缺少身份时使用 ad-hoc，并在构建日志说明；`--require-signing` 或 `--release` 模式下缺少身份直接失败。

产物位于 `monterey/dist/`：

- 正式发版使用 `./monterey/build.sh --release`，必须使用稳定身份签名；生成 `MeetingAdvisorMonterey-macos-arm64-v<version>.zip`，与标准 macOS/Windows 共用 `gui/pyproject.toml` 版本、源码提交和 `gui-vX.Y.Z` Release。缺任何一个包则不发布。
- 本地测试构建：`MeetingAdvisorMonterey.app` 与 `MeetingAdvisorMonterey-macos-arm64-v<version>-r<revision>.zip`（当前 r2）。
- `compatibility-report.json`：逐个原生组件检查结果。
- `build-info.json`：源代码提交、工作区状态、解释器和依赖版本。
- `host-smoke-report.json`：冻结包的本机窗口、原生 helper 和音频转换检查。
- `signature.txt`、`SHA256SUMS` 与本说明。

## 在 Monterey 上安装和准备

1. 将 zip 拷贝到 Monterey 并解压，把 `MeetingAdvisorMonterey.app` 放入「应用程序」。首次打开沿用自签名应用的右键「打开」方式；当前包未公证。
2. 安装 [BlackHole 2ch](https://existential.audio/blackhole/)，按安装器提示完成设备安装；虚拟设备不随 App 分发。
3. 从兼容版菜单栏打开「采集准备…」。在「音频 MIDI 设置」创建多输出设备，包含 BlackHole 和实际扬声器／耳机，按向导配置播放与时钟。
4. 在飞书会议中单独将扬声器选为该多输出设备，确认可以听到会议声音。系统默认输出保持原来的播放设备；系统和飞书均使用真实麦克风作为输入。客户端会拒绝把虚拟设备或包含它的多输出设备设为系统默认输出，以免混入其他应用声音。
5. 在准备向导点击「请求授权」，在系统弹窗允许麦克风，并授权屏幕录制和辅助功能；已拒绝麦克风时点击「麦克风权限」进入系统设置允许本兼容版。三项权限齐全后，回到向导确认并连接会话。权限尚未确定、拒绝、受系统限制或组件不可用时禁止采集。

更新兼容版不需要删除旧版：先从菜单退出正在运行的兼容版，保留旧 App 备份后替换同名 App；保留原 Bundle ID、签名和 `gui-monterey` 数据目录，现有登录、设备选择和路由配置继续保留。r2 新增的麦克风授权仍需用户在系统弹窗中允许。

飞书扬声器的应用内选择由用户确认，客户端没有自动读取或修改飞书私有设置。更换耳机或飞书输出后需重新确认；检测到设备失效时采集会产生 gap 并重试，路由未恢复时关闭麦克风采集，不把 WebSocket 连通显示为采集正常。

## 数据与更新

- 独立 Bundle ID：`com.nioint.meetingadvisor.monterey`。
- 配置、设备凭据、日志和录音：`~/Library/Application Support/gui-monterey/`；不导入正式版的登录状态，首次需要重新登录。
- 独立开机启动项：`~/Library/LaunchAgents/com.nioint.meetingadvisor.monterey.plist`；不改正式版启动项。
- 使用兼容包手动覆盖更新；不获取或安装正式版更新。服务端强制升级要求继续生效，触发时需获取更新后的兼容包。
- 可用 `MEETINGADVISOR_MONTEREY_DATA_DIR` 指定测试数据目录。
- 兼容版复用 GUI 的服务器配置逻辑；测试服务器地址可在启动前设置 `GUI_SERVER_URL`（不落盘、优先于已保存地址和默认地址，非法值忽略并回退）。从兼容版包内直接启动时同理，例如 `GUI_SERVER_URL=http://127.0.0.1:8000 /Applications/MeetingAdvisorMonterey.app/Contents/MacOS/MeetingAdvisorMonterey`。打包程序的 `--smoke-report /路径/report.json` 模式只验证窗口与运行时加载，不访问登录接口、不注册自启、不请求录音权限；测试时应配合临时数据目录使用。

## 验收边界

启动检查可在用户的 UTM 12.6.1 VM 上进行。完整采集仍需确认 VM 有可用输入/输出设备及权限；在与老板电脑同类的 Monterey 真机上验证飞书远端声音、本机静音、其他应用隔离、设备切换与休眠恢复后，才算完成 T49 的产品验收。
