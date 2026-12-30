# gui（会参谋采集客户端）

recorder 的图形分发形态：浏览器链接登录 → 单会话连接监视器。界面以 [图 4](design/monitor-concept.png) 为准；云端契约：CONTRACT_ADVISOR_API §8、CONTRACT_AUTH v1.2。

## 安装（命令行形态）

```sh
cd gui
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'   # 含 PySide6
# 采集能力（G5+）需要 recorder 包：
.venv/bin/pip install -e ../recorder
```

注意：`recorder` 不在 pyproject 依赖里（模块独立纪律的显式例外，见 DESIGN §3）——`capture.py` 延迟导入，未安装时登录与主页展示不受影响，仅无法连接。

## 运行

```sh
.venv/bin/python -m gui        # 或 .venv/bin/gui
```

首次运行默认连接 `http://meetingadvisor-admin.nioint.com`（免配置）→ 点击链接在浏览器完成飞书登录 → 之后直接进入单会话监视器。已保存旧默认地址的客户端会在启动时自动升级并重新登录；设置中不提供服务器地址修改，开发者测试可用环境变量覆盖。主窗口外框固定为 432×370 逻辑像素。登录后显示账号、设置入口、细线光环、状态文字和会议名称与号码。灰色表示等待或断开，蓝色表示连接中，绿色表示已上线，红色表示异常。麦克风状态独立显示，飞书静音时图标加斜杠。手动模式下可在主页或托盘连接和断开。连接状态以采集上行（loopback 为主）为准，服务轮询抖动不会把正在上传的会话打红。
网络请求遵循系统 HTTP/HTTPS 代理设置（loopback 地址除外），便于在公司代理环境中直连会参谋服务。
默认开启「发现会话后自动连接」。主页和托盘在连接期间提供「停止本次连接」。停止后客户端在本机记住本次会话，重启也不会自动重连。满足连接条件时可点「重新连接」，新会话仍按原来的设置处理。关闭自动连接时，主页和托盘显示「连接」或「断开」。

托盘菜单「设置」会打开独立的设置窗口，可选择“发现会话后自动连接”（默认开启，已保存的关闭选择继续保留）、开机自动启动、暂停桌面弹出、诊断入口及仅标准 macOS 显示的「系统权限…」入口，不展示服务器地址与关于入口。自动上线会话在意外中断后按退避策略重试，普通会话默认只自动尝试一次。若服务返回多个会话，客户端拒绝任选一个连接。
同一飞书账号只绑定一台电脑：登录时上报本机设备名，若已被其他电脑绑定会显示旧机名并让用户选择「移除旧电脑并绑定本机」或取消；换机失败或取消保留旧绑定，旧机随后收到 401 会立即停采停报回到登录页。
客户端通过本机飞书 ByteView 日志（macOS 为 `~/Library/Application Support/LarkShell/sdk_storage/log/native-pc-sdk/`，Windows 自动查找正式飞书渠道对应目录）判断本机是否正在目标会议：同时核验 `rtc-sdk` 与 FALCON 两层日志，启动时先回放再复核约 3 秒，明确离会立即停止。仅当本机确认的会议 ID 与服务端会话 `vc_meeting_id` 一致、且 `POST /gui/presence` 上报已成功确认（15 秒内刷新）才自动连接或保持采集；仅手机入会、离会、日志缺失/断档/冲突或上报失联都不会自动上线或补齐候选。原始日志与其中的 RID/UID 只在本机使用，不上传。
设置中的「恢复默认」会将自动连接、开机自动启动等开关恢复为默认值，点击「完成」后保存。
客户端作为 owner 设备随会话轮询拉取 `GET /gui/notifications`：模型 reply 显示屏幕右上角贴边常驻卡片（可手动关闭，被新 reply 替换），会话/自动上线/授权类状态显示自动消失 toast，订阅审批与操作结果不弹窗；弹窗不抢焦点，内容按服务端纯文本原样展示。托盘菜单提供「暂停桌面弹出」开关，设置页同步该开关；开启暂停后仍推进游标与去重。客户端不保留通知历史，仅在配置目录的 `notifications.json` 保存最近已处理事件 id 用于去重；去重状态与游标在退出登录或设备凭据失效时清除。旧服务端返回 404 时静默关闭本功能，网络失败保留游标下轮重试；客户端尚未适配时桌面通知不会弹出但飞书消息不受影响。
最小化采用系统原生行为，最小化期间连接继续；恢复统一从菜单栏/托盘图标进行。关闭主窗口（×）才收进托盘。托盘/菜单栏图标颜色反映状态（灰/蓝/绿/红），左键单击（或双击）恢复窗口，右键弹出菜单提供连接/断开/设置/退出；首次收进托盘会提示一次。两端关闭主窗口（×）都只隐藏，保持登录、后台发现和当前连接；macOS 不显示 Dock 图标、仅驻留菜单栏，Windows 不显示任务栏按钮和 Alt+Tab 入口、仅驻留托盘，托盘不可用时退回任务栏最小化。菜单栏/托盘菜单「退出」及 Cmd+Q 才退出程序，无需确认；如有连接，先停止并最多等待 6 秒收尾。
本机麦克风随连接固定启用，并跟随飞书会议静音状态；请按系统提示授权麦克风、屏幕录制及辅助功能权限。状态未知时不会打开本机麦克风。

标准 macOS 版每次启动及开始录音前实时检查三项权限。首次安装、手动覆盖安装、自动升级或系统撤销授权后，只要权限缺失或无法检测，就会显示授权窗口并阻止录音；登录仍保留。可从设置「系统权限…」重新打开窗口，逐项请求授权、打开系统设置并重新检测。全部授权后点击「完成」，按原自动连接偏好恢复。若系统实际拒绝会议声音访问，即使预检显示允许，也会主动提示重新授权并完全退出、重启客户端。权限查询和离线冒烟不触发系统授权弹窗。

录音期间每 5 秒复查权限，发现授权被关闭或无法检测时停止录音并显示授权窗口。

## 打包

平台构建脚本与平台代码分离：`gui/macos/`、`gui/windows/` 只放构建脚本；共用的 PyInstaller 入口是 `gui/launcher.py`；平台差异（采集源、留存目录、最小化策略）集中在 `src/gui/platforms/`。

### 自动发布（GitHub Releases）

GUI 安装包通过 GitHub Releases 分发（仓库 public，下载无需登录）。发布由 `.github/workflows/gui-release.yml` 驱动：

1. 修改 `gui/pyproject.toml` 的 `project.version`，一并合入 `main`；
2. workflow 校验版本为 `X.Y.Z`；检测到版本号变化（`gui-v<version>` 尚不存在）后，自动构建 Windows x64 与 macOS arm64 包；
3. 发布 `gui-v<version>` Release，附 `MeetingAdvisor-windows-x64-v<version>.exe`、`MeetingAdvisor-macos-arm64-v<version>.zip` 与 `latest.json`（含 sha256/size、`notes_url`；不含 `min_supported`）。

客户端从 `releases/latest/download/latest.json` 检查推荐升级；强制升级由服务端 `--gui-min-supported` / `GUI_MIN_SUPPORTED` 返回的 426 决定，契约见 [CONTRACT.md](../CONTRACT.md)。

版本号未变则不会重复构建（同一版本已有 Release 会跳过）。也可在 Actions 中手动运行 `GUI release` workflow。下载页：<http://meetingadvisor.nioint.com/#download>。

### macOS（.app）

正式版 arm64 包以 macOS 15.0 为最低系统目标，同一包在 macOS 15 和 26 验收；macOS 12 使用独立的 [Monterey 兼容版](../monterey/README.md)。

在装有 CPython 3.11 与 Xcode Command Line Tools（swiftc）的 Apple Silicon Mac 上，从仓库任意位置运行：

```sh
sh gui/macos/build.sh
```

脚本在 `gui/build/venv-macos/` 建立独立环境，使用 `gui/macos/requirements.lock` 固定兼容依赖（Python 3.11、PySide6 Essentials 6.9.3），不使用开发环境 `gui/.venv`；可通过 `GUI_MACOS_PYTHON` 指定 Python 3.11。两个 Swift helper（SCK 采集 + 静音检测）显式编译为 `arm64-apple-macosx15.0`，随后运行 PyInstaller。结果为 `gui/dist/macos/MeetingAdvisor.app` 和可直接分发的 `MeetingAdvisor-macos-arm64.zip`（ditto 压缩，保留可执行位）。也可在 GitHub Actions 中手动运行 `macOS GUI build` workflow，下载产物。

打包后逐个扫描原生二进制的最低系统版本、arm64 架构及包外依赖，并阻止本次 IPS 中缺失的 Swift 库成为强依赖；报告为同目录的 `compatibility-report.json`。签名后运行实际冻结包的离线冒烟，检查 Python/Qt、PortAudio、CA 文件与两个 helper，生成 `host-smoke-report.json`；失败不生成新 zip。冒烟不登录、不读凭据、不请求权限、不打开录音流、不注册自启。目标系统上的真实会议与权限交互仍须另行验收。

使用稳定自签身份（默认 `MeetingAdvisor Self-Signed`）签名，保证 TCC 授权在自更新后仍归属同一应用；CI 从 Secrets 导入临时 keychain，缺签名材料时直接失败。本地首次构建可用 `sh gui/macos/make-signing-cert.sh` 生成证书后运行 `sh gui/macos/build.sh --require-signing`。仍不公证：首次运行请**右键打开**绕过 Gatekeeper 引导；TCC 授权（屏幕录制 = SCK 采集与图标识别、辅助功能 = 读取飞书麦克风按钮、麦克风 = 开 mic 时）一次授权长期有效。打包机无需在目标机安装任何依赖。

### Windows（.exe）

在 Windows x64 安装 Python 3.12 x64 后，从仓库根目录运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\gui\windows\build.ps1
```

结果为 `gui\dist\windows\MeetingAdvisor\MeetingAdvisor-<yyyyMMdd-HHmmss>.exe`（单文件，时间戳默认取构建时刻）。构建、使用与验收细节见 [windows/README.md](windows/README.md)。也可在 GitHub Actions 中手动运行 `Windows GUI build` workflow。

主窗口关窗始终保持连接状态并在后台运行；macOS 仅驻留菜单栏、不显示 Dock 图标，Windows 仅驻留托盘、不显示任务栏按钮；通过菜单栏/托盘「退出」或 Cmd+Q 才停止连接并退出。

## 三包同步发布

任何改动交付时，Windows、标准 macOS（15+）、Monterey（12.3–12.x）均从同一提交构建，统一 bump `gui/pyproject.toml`，发布到同一 `gui-vX.Y.Z` Release。`GUI release` 等待三个模块检查及三个包构建成功，缺包、重包或错版本不发布。

- `MeetingAdvisor-windows-x64-vX.Y.Z.exe`：Windows x64。
- `MeetingAdvisor-macos-arm64-vX.Y.Z.zip`：标准 macOS arm64，继续使用自动更新资产键 `macos-arm64`。
- `MeetingAdvisorMonterey-macos-arm64-vX.Y.Z.zip`：Monterey arm64，清单键 `macos-monterey-arm64`；独立 App 与数据目录，需安装 BlackHole 并完成音频路由准备，仍通过手动覆盖安装更新，详见 [兼容版说明](../monterey/README.md)。

两个 macOS 包都要求稳定身份签名；本流程不调整服务端最低版本策略。macOS 13/14 尚未单独验收。

## 升级

- **检查更新**：检查期间菜单显示「正在检查更新…」，完成后恢复；检查结果、更新失败或任务忙碌使用独立提示。更新流程不修改连接光环、托盘连接状态或已有的连接错误。
- **自动**：打包形态启动后及每 4 小时检查 GitHub `latest.json`；发现新版本会弹出推荐升级（可「稍后」，同一版本下次启动再提醒）。下载并校验完成后，托盘显示「重启以完成更新」，退出时完成替换。
- **强制**：advisor 判定客户端低于 `min_supported` 时返回 426；客户端停止会话/登录轮询并弹出不可关闭的对话框。采集中不会中断会议，采集结束后再弹。
- **手动兜底**：GitHub 不可达、下载校验失败或替换失败时，对话框提供「打开下载页」；也可直接下载对应平台安装包覆盖安装。macOS 替换失败会回滚并重新打开旧版本；Windows 改名失败会回滚，返回 `deferred` 时提示重新打开即可生效。

## 本地日志

GUI 只在本地写诊断日志，不上报远端。默认目录：

| 平台 | 路径 |
|---|---|
| macOS | `~/Library/Application Support/gui/logs/` |
| Windows | `%LOCALAPPDATA%\gui\logs\` |
| Linux/开发 | `~/.local/state/gui/logs/` |

- `gui.log`：启动/退出、登录与网络状态、采集起停及异常；每日滚动，保留 7 天。
- SCK 组件在启动阶段提前退出或返回错误时立即报告失败；日志保留观察到的退出码及最多 8 KiB 原始 stderr，便于定位 dyld 缺库等非 JSON 错误。仍在运行但未响应的组件继续使用 20 秒启动超时。
- `gui-fatal.log`：原生崩溃（段错误/abort）时的线程栈（`faulthandler`）。
- 未捕获异常（主线程/工作线程）、Qt 警告与 critical 也写入 `gui.log`。
- 可用环境变量 `GUI_LOG_DIR` 覆盖目录，便于现场排障。
- 日志不记录设备凭据、请求头或请求体。

## 诊断模式（现场排障）

托盘菜单提供「诊断模式 / 我能听到对方 / 导出诊断包…」的被动诊断，用于排查“飞书会议有声音但客户端没有记录”一类问题。它只观察现有采集链路，不新建音频流、不切换设备、不改变自动重启策略。

1. 点「开启诊断模式」。状态会保存，重启客户端后继续收集；采集中也可开启，此时会补齐当前会话记录，但 SCK 应用列表与回调统计从下一次采集起生效。
2. 照常开会。如果听到对方讲话但客户端没有记录，点一次「我能听到对方」留下时间标记。
3. 会后点「导出诊断包…」保存 ZIP，把文件发给维护者。导出不会停止诊断，可继续下一场。

诊断目录默认在：

| 平台 | 路径 |
|---|---|
| macOS | `~/Library/Application Support/gui/diagnostics/` |
| Windows | `%LOCALAPPDATA%\gui\diagnostics\` |
| Linux/开发 | `~/.local/state/gui/diagnostics/` |

每个会话包含 `meta.json`、`environment.json` 和有容量上限的 `diagnostics.jsonl`。内容覆盖客户端/系统/飞书版本与渠道、飞书进程、SCK 完整应用列表与选中目标、Swift 回调、Python 收到的 PCM 电平、上行 ACK/重连、静音重启与 mic 门控原因。异常退出后重新打开会续写同一会话；也可从托盘导出最近一次记录。导出包另附 `gui.log` 与各采集会话的 `events.jsonl`，**不包含 WAV、会议截图或聊天内容**，也不写设备凭据、请求头、请求体或上传 token。可用 `GUI_DIAGNOSTICS_DIR` 覆盖诊断目录（Monterey 使用其独立数据目录）。

## 本地凭据

- **macOS**：`~/Library/Application Support/gui/config.json` 保存普通设置，`credentials.json` 仅保存 `device_token`（设备凭据，非用户 OAuth token）。目录权限 `700`，两个文件权限 `600`；写入采用原子替换，读取在进程内缓存。文件位于 App 外，覆盖安装和自动更新后继续保留。
- macOS 运行时不再读写 Keychain，包括旧服务名迁移及条目清理。首次切换到文件存储需要重新进行飞书登录；自动连接等设置需重新设置。后续升级沿用已保存的登录与设置，不会因配置或设备凭据访问弹出 Keychain 密码框。
- macOS 凭据文件不加密；当前用户下的其他程序可能读取设备凭据。文件权限用于隔离其他系统用户，这是内部使用场景已接受的取舍。旧 Keychain 条目保留但不再使用。
- **Windows**：继续使用 Credential Manager（经 keyring）；其他平台也沿用 keyring，无后端环境自动退化为内存。
- 用户 OAuth token 永不出云端（红线，见 CONTRACT_AUTH §1）。

## 开发

### 测试服务器地址（`GUI_SERVER_URL`）

设置页不提供服务器地址修改。开发或测试时可在启动前设置环境变量 `GUI_SERVER_URL` 覆盖连接地址：

- 优先级：`GUI_SERVER_URL` > 配置中已保存的服务器地址 > 默认服务器。
- 旧版保存的本机回环地址（`localhost`、`127.*`、`::1`、`0.0.0.0`）会在启动时迁回默认服务器并清除旧设备凭据；本地联调请改用环境变量。
- 不落盘；只要环境变量存在就持续生效，去掉后回退到已保存或默认地址。
- 只接受 `http://` 或 `https://` 开头的地址；非法值会记录警告并被忽略。
- 标准 macOS、Windows 与 Monterey 兼容版共用该变量；连接测试服务器通常需要重新登录。

macOS / Linux（源码运行）：

```sh
GUI_SERVER_URL=http://127.0.0.1:8000 .venv/bin/python -m gui
```

Windows PowerShell：

```powershell
$env:GUI_SERVER_URL = 'http://127.0.0.1:8000'
.venv\Scripts\python -m gui
```

Windows CMD：

```bat
set GUI_SERVER_URL=http://127.0.0.1:8000
.venv\Scripts\python -m gui
```

macOS 打包 App 可从终端带环境变量启动可执行文件：

```sh
GUI_SERVER_URL=http://127.0.0.1:8000 /Applications/MeetingAdvisor.app/Contents/MacOS/MeetingAdvisor
```

### 运行测试

```sh
.venv/bin/python -m unittest discover -s tests   # 核心 headless + Qt offscreen 冒烟
.venv/bin/ruff check src tests
.venv/bin/pyright
```

- `config/api/login/sessions` 为无 Qt 核心逻辑，headless 可测。
- `app.py` + `ui/` 为 Qt 胶水；HTTP 调用在 worker 线程执行。
- 打包（.app / .exe）见 DESIGN §7，G6b 落地。
