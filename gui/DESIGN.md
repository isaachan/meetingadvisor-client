# gui 客户端设计（v2 UI）

状态：2026-11-12 立项；2026-11-19 单会话低存在感 UI 修订。§2、§5 的旧 API 设计决策保留为历史背景，界面与交互以 §6.4 和 [图 4](design/monitor-concept.png) 为准。
上游：[ARCHITECTURE](../docs/ARCHITECTURE.md)、[DEPLOYMENT](../docs/DEPLOYMENT.md)、[CONTRACT_ADVISOR_API](../docs/contracts/CONTRACT_ADVISOR_API.md)、[CONTRACT_AUTH](../docs/contracts/CONTRACT_AUTH.md)、[CONTRACT_RECORDER_STREAM](../docs/contracts/CONTRACT_RECORDER_STREAM.md)。

## 1. 定位与用户流程

GUI 客户端 = recorder 的图形分发形态：**同样的采集与上行能力，零参数、零终端操作**。

用户流程（目标态）：

1. 小A 在飞书里对会参谋 bot 说「入会 xxxxxxx」（既有链路，不变）；
2. 打开 GUI（首次使用：默认服务器地址 `http://meetingadvisor-admin.nioint.com` 免配置直连 + 浏览器链接登录飞书；地址可从界面修改）；
3. GUI 后台轮询云端，主界面直接显示该用户唯一活跃会话；
4. 手动模式点「连接」，自动模式发现会话后连接；本机麦克风固定启用；
5. 主界面只显示连接状态及静音图标；「断开」走干净收尾；关窗隐藏窗口、连接继续。

**非目标（v1）**：GUI 内入会/结束会议（仍走飞书 bot 指令）、暂停/恢复、Windows loopback（WASAPI 属 recorder 侧后续任务）。托盘/常驻交互见 D8、§6.5（v1.1 立项）。

## 2. 决策记录（2026-11-12 对齐）

| # | 决策 | 选择 |
|---|---|---|
| D1 | 云端通道 | advisor 新增 GUI 端点 `/gui/*`，经现有 HTTPS 反代域名暴露（不新建服务节点） |
| D2 | 身份方案 | 云端 device-flow 链接登录：GUI 只获 **device_token**（设备凭据），user token 留在 auth，红线不破 |
| D3 | 进程模型 | 同进程：GUI 直接 import recorder 的 `CaptureSession`/`SourceUplink`（TCC 权限归 GUI，只弹一次；SCK Swift helper 子进程不变） |
| D4 | 技术栈 | PySide6（Qt）；跨平台代码，mac 先行打包 .app，Windows 同代码出 .exe |
| D5 | 能力边界 | 只做发现 + 确认 + 监控 + 停止采集 |
| D6 | 单会话 | 主界面不提供选择；意外返回多个会话时拒绝任意连接并显示错误 |
| D7 | 关窗语义 | 主窗口关窗始终隐藏并保持连接状态；macOS 从菜单栏恢复，Windows 从托盘恢复（托盘不可用时回退任务栏最小化）；菜单栏/托盘「退出」与 Cmd-Q 无需确认，停止采集并最多等待 6 秒收尾后退出 |
| D8 | 托盘/常驻形态 | 定位为后台常驻程序；macOS 不显示 Dock 图标（`LSUIElement`，仅驻留菜单栏），Windows 不显示任务栏/Alt+Tab 入口（`WS_EX_TOOLWINDOW`，仅驻留托盘），其他平台留在任务栏；最小化一律交给系统原生行为（2026-12-08 修正）；托盘/菜单栏图标反映状态，菜单含打开/连接·断开/设置/退出；关闭与退出沿用 D7。详见 §6.5 |
| D9 | 命名 | 目录与 Python 包名于 2026-11-23 由 `macos-gui`/`macos_gui` 统一更名为 `gui`/`gui`（跨平台形态）。2026-11-24 将 `windows-gui/` 合并进 `gui/`：平台构建脚本在 `gui/macos/`、`gui/windows/`，平台差异集中在 `src/gui/platforms/`；共用 `gui/launcher.py` |
| D10 | 升级（2026-12-04，2026-12-05 调整） | 服务端以 `--gui-min-supported` / `GUI_MIN_SUPPORTED` 对 `/gui/*` 做硬门（426 `upgrade_required`）；客户端启动后、每 4 小时与托盘手动检查 GitHub `latest.json`，推荐升级可稍后，强制升级模态不可关闭；`latest.json` 不含 `min_supported`；下载/校验/替换在专用线程与安装器中完成，退出前交接（§6.6） |
| D11 | macOS 本地存储（2026-12-08） | 内部自签名 App 的 Keychain partition 按构建哈希授权，升级会重新提示；改用 Application Support 下的私有 JSON 文件，普通设置与设备凭据分开，首次重新登录，不读取旧 Keychain；Windows 保留 Credential Manager。方案与验收见 [T15](../docs/plans/2026-12-08-macos-file-config.md) |
| D12 | 单电脑绑定与手机参会过滤（2026-12-29，契约 v2.29） | 同一飞书账号只绑定一台电脑；登录带 `device_name`，冲突时确认换机或取消。本机 ByteView 日志两层校验得到唯一在会房间并映射会议 ID，通过 `POST /gui/presence` 变化即报、5 秒心跳；采集要求本机 `joined`、会议 ID 匹配会话 `vc_meeting_id` 且 presence 成功确认未超过 15 秒，`left`/`unknown`/失联立即停采。详见 [T106](../docs/plans/2026-12-29-meeting-devices.md) |

## 3. 架构

```
┌── 组织者 laptop ──────────────────────┐   ┌── 云端单机 ──────────────────────┐
│  gui (PySide6, 同进程)          │   │  advisor                          │
│  ├─ ui/ 单会话主页·设置页·登录页    │   │  ├─ /gui/* ──(HTTPS 反代, 新)───┐ │
│  ├─ core api/login/poller/config      │◄─┼─┼─ login/start·poll·sessions·   │ │
│  ├─ capture (import recorder)         │   │  │  logout + devices 表          │ │
│  │   └─ SCK helper 子进程(Swift)      │   │  └─► auth /authorize/* /status  │ │
│  └─ config store: settings + token   │   │  auth(凭据库, user token 不出云) │ │
│         │ ws://host:8400/ingest       │   └──────────────────────────────────┘ │
└─────────┴──────────────────────────────┘   （bot/ingest/stt/gateway 链路不变）
```

- 新增交互只有一条：GUI ↔ advisor `/gui/*`（HTTPS）。采集上行、入会、决策、通知全部沿用既有契约，零改动。
- 模块依赖纪律的显式例外：`gui` **直接依赖 recorder 包**（它是 recorder 的 UI 壳，同属 laptop 侧分发形态）；对 advisor/auth 仍只走契约 HTTP。

## 4. 身份与登录（device-flow 链接登录）

目的：识别 laptop 属于哪个飞书用户（open_id / name / email，如 "Kai Han (kai.han@nio.com)"），并让 GUI 后续查询持有可鉴权的设备凭据。**user_access_token / refresh_token 全程不出云**。

```
GUI                    advisor /gui                auth                     飞书
 │ POST /gui/login/start  │                          │                       │
 │───────────────────────►│── authorize/start ──────►│                       │
 │                        │  {open_id:null,          │                       │
 │                        │   intent:"gui:login"}    │  PKCE+state(discovery)│
 │◄─ login_url+device_code+expires_at ──┐            │                       │
 │ [显示登录链接(=login_url)]            │            │                       │
 │   浏览器打开链接完成飞书授权 ──────────────────────────────────────────►│ 授权页
 │                        │                          │◄─ /oauth/callback ────┤
 │                        │                          │  换取+user_info       │
 │                        │                          │  凭据按 open_id 落库   │
 │ GET /gui/login/poll?device_code= (2~3s 间隔)      │                       │
 │───────────────────────►│── GET /authorize/status?state= ─►│              │
 │                        │◄─ completed{open_id,name,email} ─│              │
 │◄─ {device_token, user} ─│ devices 表落 sha256(token)      │              │
```

- **发现式登录**：auth 现契约要求 state 预绑定 open_id（防串换）。GUI 场景 open_id 恰是待发现项 → v1.2 允许 `intent:"gui:login"` 时 `open_id` 缺省，回调后 user_info 的 open_id **采纳**为主体；其他 intent 仍严格绑定校验。
- **额外收益**：登录申请的 scopes 即日历读取 + offline_access，登录同时完成 OAuth 凭据托管——之后小A 说「入会」不会再收到授权链接。
- device_token：`dt-` 前缀 + ≥32B urlsafe 随机；advisor 只存哈希（devices 表：`token_sha256, open_id, created_at, last_seen_at`）；macOS 存 `~/Library/Application Support/gui/credentials.json`（`600`，父目录 `700`，不加密），普通设置单独存 `config.json`；Windows 走 Credential Manager。v1 无 TTL，退出登录/服务端清理即失效。
- macOS 存储不依赖 App 路径、版本号或签名哈希，运行时不调用 Keychain。首次切换不迁移旧 Keychain 数据，重新登录并配置；后续升级保留文件与登录。凭据读写在进程内缓存并同步，写入采用私有临时文件及原子替换；写入失败保留原文件和缓存。当前用户下其他程序可读取凭据，这是内部部署明确接受的取舍。
- 防冒领：领 token 需同时持有 `device_code`（仅在 GUI）与完成 OAuth 的 `state`（仅登录链路），两者均随机一次性、TTL 10 min。
- 顶栏常显身份 "Kai Han (kai.han@nio.com)"——用错账号时列表为空可自解释。

## 5. 云端契约变更草案（评审后回写正式契约）

### 5.1 CONTRACT_ADVISOR_API v1.2 —— 新增 §9 GUI 面

传输：经 TLS 反代 `https://<域名>/gui/*` → `127.0.0.1:8380`（与既有 localhost API 同进程、不同暴露面）。错误体沿用 `{"error":{code,message}}`。**响应不得含任何用户 OAuth 凭据**；`recorder_command_args` 白名单与附录 A 一致。

| 端点 | 请求 | 成功响应 | 错误 |
|---|---|---|---|
| `POST /gui/login/start` | `{}` | `201 {login_url, device_code, expires_at}` | `auth_unavailable` |
| `GET /gui/login/poll?device_code=` | — | `200 {status:"pending"}` 或 `{status:"completed", device_token, user:{open_id,name,email}}` | `404 unknown_device` / `410 expired` |
| `GET /gui/sessions` | `Authorization: Bearer dt-…` | `200 {user, sessions:[…]}`（见下） | `401 bad_token` |
| `POST /gui/logout` | 同上 | `200 {ok:true}`（幂等） | `401 bad_token` |

`GET /gui/sessions` 响应：

```json
{"user": {"open_id": "ou_A", "name": "Kai Han", "email": "kai.han@nio.com"},
 "sessions": [{"session_id": "s-3f9c", "meeting_no": "123456789", "title": "周会",
   "phase": "running", "started_at": "…",
   "recorder_command_args": {"session": "s-3f9c", "event": "cal_x/evt_y",
     "url": "ws://server:8400/ingest", "token": "st-xxx", "mic": false}}]}
```

- 会话集（已按 CONTRACT_ADVISOR_API §8.3 同步）：本人全部非 ended 会话，按 `started_at` 倒序——`waiting`（参数 `null`，展示“等待进入目标会议”）、`running`（含完整 args，可连接）、`paused`（`recorder_command_args` 为 `null`，展示“会话已暂停”，不自动重连）、`draining`（`null`，展示“会话即将结束”）。
- 流令牌暴露面说明：`st-xxx` 本就要下发 laptop 内存（与 bot 渲染命令给小A 同级受信面，v1 接受并记入 §9 风险表）。

### 5.2 CONTRACT_AUTH v1.2 —— 发现式登录与 state 查询

1. `POST /authorize/start`：`intent:"gui:login"` 时允许 `open_id` 缺省（state 记 `discovery=true`）；其余 intent 行为不变。
2. `GET /oauth/callback`：discovery state 换取后以 user_info 的 `open_id` 为主体落凭据（防串换校验仅跳过 discovery state）；成功后 state 记录补存 `user_info` 摘要 `{open_id, name, en_name, email}`。
3. 新增内部端点 `GET /authorize/status?state=`（仅 advisor 调用）→ `200 {status:"pending"|"completed", user?:{…}}`；不存在/TTL 过期 → `404 not_found`。completed 幂等可读，**不返回任何 token**。

### 5.3 DEPLOYMENT v0.5

- §2 组件表新增：advisor GUI 面 `https://<域名>/gui/*`（反代 → 127.0.0.1:8380），GUI/浏览器可达。对外入口由两个变**三个**（OAuth 回调、ingest WS、GUI API）。
- §3 凭据表新增：device_token（laptop 本地存储：macOS 私有文件、Windows Credential Manager；advisor devices 表哈希；非用户 OAuth 凭据，泄露影响面见 §9）。
- §1 节点表「组织者 laptop」承载由 `recorder` 更新为 `recorder / gui（GUI 分发形态）`。

## 6. GUI 设计

### 6.1 模块结构

```
gui/
  pyproject.toml          # 依赖: pyside6, keyring, recorder(本地 whl 路径依赖)
  launcher.py             # 共用 PyInstaller 入口（mac helper 仅在 darwin 生效）
  macos/build.sh          # macOS .app 构建脚本
  windows/build.ps1       # Windows 单文件 exe 构建脚本
  src/gui/
    __main__.py           # python -m gui 入口
    config.py             # macOS 私有 JSON；其他平台 keyring，缺后端时内存兜底
    api.py                # /gui/* 客户端（stdlib urllib，超时/线性退避）
    login.py              # device-flow 控制器（poll 循环、token 落库）
    sessions.py           # 会话轮询器（QTimer，空闲 10s / 采集中 5s）
    capture.py            # 组装 recorder 采集栈（QThread 内跑，Qt 信号上报 stats）
    platforms/            # macos/windows/generic：采集源、留存目录、最小化策略
    local_meeting.py      # 本机 ByteView 日志解析、启动回放与在会判定
    presence.py           # POST /gui/presence 串行上报、心跳、退避与确认
    app.py  ui/           # QApplication 与窗口（单会话主页/设置/登录）
  tests/  README.md
```

### 6.2 客户端状态机

```text
boot → 无 device_token：链接登录 → 单会话主页
     → 有 device_token：单会话主页
主页 → 设置 → 同服务器返回主页；换址清 token 并重新登录
主页（无会话）→ 发现唯一 running 会话 → 手动或自动连接 → 已入会
已入会 → 手动断开／会话 paused、draining、ended → 主页红／灰状态
任何 401 bad_token → 重新登录
```

自动连接同一会话仅尝试一次；paused 后恢复 running 不自动重录。采集中可进入设置并关闭自动连接，再从主页或托盘手动断开；开启自动连接时托盘「连接／断开」项保持可见但禁用。v2.29 起自动/手动连接都先过本机门禁：本机日志确认 `joined` 且会议 ID 匹配会话 `vc_meeting_id`、presence 上报成功确认未超过 15 秒；本机 `left`/`unknown`、会议切换或上报失败立即停采，手机入会不产生候选或自动上线历史。

### 6.3 采集集成（capture.py）

- 复用 recorder：按 `recorder_command_args` 构造 `SwiftLoopbackSource`（+ `MicSource` 当 `mic:true`）→ `CaptureSession` → 每源 `SourceUplink`；重连/重传/gap/退出码语义全部继承（CONTRACT_RECORDER_STREAM v1 不变）。
- 上报：每 1–2s 快照每源 `sent/acked/buffered/reconnects/drops` + 连接状态 → Qt 信号 → 主页状态。
- 停止：UI「断开」→ 置停止事件 → 干净 `stream_end` → 等 `stopped`（有界超时）；Cmd-Q 采集中按 D7 无需确认、干净停止后退出。
- 会话侧结束：轮询见 `paused/draining/ended` 或 uplink 收 `session_ended`/`bad_token` → 自动停止采集回主页，界面提示原因。
- 错误映射（uplink 退出码 → UI 文案）：2 →「会话已失效，请回飞书重新上线」；3 →「连接失败，请稍后重试」；130 →「连接已中断」，视为手动中断回主页。

### 6.4 UI（2026-11-19 修订）

- 主窗口外框（含标题栏）统一固定为 240×240 逻辑像素正方形（2026-12-08 调整），客户区按系统标题栏/边框计算，保留系统标题栏并完整显示「会参谋」，不可手动调整大小；登录、状态页及恢复窗口均保持相同尺寸。状态圆圈居中，颜色表达状态：灰色无会话、红色断开、绿色已连接，飞书静音时麦克风图标加斜杠，悬停显示状态文字。连接/断开/设置走托盘菜单。界面不显示“声音”“采集”等敏感文案或技术计数。
- 状态判定以采集上行（loopback 为主）为事实来源：采集中 loopback 正常即绿；advisor `/gui/sessions` 轮询抖动或残留提示不得把正在工作的会话打红；mic 为辅助源，其重连/状态未知不影响整体颜色。
- 设置从托盘菜单进入，以独立窗口覆盖在当前页面之上（关闭即回原页面，后台轮询不中断）；保留“发现会话后自动连接”（默认开启，保留已保存的关闭选择）、开机自动启动、暂停桌面弹出、诊断入口及仅标准 macOS 显示的「系统权限…」入口；「恢复默认」重置表单，按「完成」保存；本机麦克风固定启用，无开关。
- 登录页只显示浏览器登录链接，点击后在浏览器完成飞书登录，切换到同尺寸的状态页；无需选择会话。服务意外返回多个会话时客户端拒绝任意选择并报告异常。
- 自动连接每个会话只尝试一次，避免失败后反复启动。paused 后停止连接，恢复 running 不自动重录，沿用 STATE_MACHINES v2 决策。

### 6.5 常驻形态与托盘交互（2026-11-27 增补，v1.1）

定位：客户端是**后台常驻程序**，启动后无需用户持续关注；用户只在需要时唤回窗口。

- **最小化语义**：所有平台点最小化都采用系统原生行为，不在 `WindowStateChange` 事件中清除 `WindowMinimized` 或隐藏窗口。macOS 保留系统最小化区域（2026-12-28 起不显示 Dock 图标，避免干扰 Cocoa 最小化动画而回弹/内容暂时不绘制）；Windows 保留原生最小化但窗口不显示任务栏按钮，从托盘图标恢复；其他平台留在任务栏（2026-12-08 修正：此前在事件内撤销最小化并隐藏到托盘，会被后续激活事件重新显示，表现为窗口闪一下后保持原样）。各平台最小化期间进程与采集继续。
- **关闭/退出语义**：沿用 D7。关闭(X)：无论空闲还是连接中都只隐藏，登录、发现与连接继续；Windows 无托盘时最小化到任务栏。菜单栏/托盘菜单「退出」与 Cmd-Q 无需确认；禁止发起新连接，干净停止采集并最多等待 6 秒后退出。重复退出不跳过等待。
- **托盘图标 = 状态 + 恢复入口**：
  - 颜色：灰=无会话/未登录、绿=已入会、红=断开/异常；悬停 tooltip 显示状态与会话标题。
  - 左键单击/双击 → `showNormal()` + `activateWindow()` + `raise_()`（macOS 菜单栏图标与 Windows 通知区域一致，左键直接恢复窗口）。
  - 右键 → 在光标处弹出菜单：打开会参谋 / 连接·断开（按状态显示）/ 设置 / 退出。不依赖 `setContextMenu` 的平台默认行为，显式按 `activated` 原因分流。
- **首次收进托盘**：发一次 toast/气泡「会参谋已转入后台，点击托盘图标可找回」，可持久化「不再提示」。
- **平台映射**：
  - Windows：`QSystemTrayIcon`（通知区域）；所有非弹出顶层窗口设置 `WS_EX_TOOLWINDOW` 并清除 `WS_EX_APPWINDOW`，启动后即不显示任务栏按钮、不进入 Alt+Tab，仅驻留托盘；关闭后窗口隐藏到托盘，最小化保持原生并从托盘恢复；通知区域不可用时恢复任务栏应用窗口样式后最小化。
  - macOS：同一 `QSystemTrayIcon` 呈现为菜单栏图标；`LSUIElement=true` 且运行时 `setActivationPolicy:` 为 Accessory，不显示 Dock 图标、不进入 Cmd-Tab，仅驻留菜单栏；`setQuitOnLastWindowClosed(False)`；最小化保持原生，从菜单栏图标恢复。主窗口隐藏后仅由菜单栏图标或菜单「打开会参谋」恢复；从菜单栏打开设置/授权等窗口时主动激活应用，但不自动弹出已隐藏的主窗口。
  - 其他平台：generic 用 `QSystemTrayIcon` 兜底，仅关闭后隐藏到托盘；最小化保持原生到任务栏，激活事件不自动恢复隐藏窗口。
- **图标资源**：现无图标，需新增三态图标（建议 `QPainter` 运行时绘制圆点+会话图形，避免多套位图）；Windows exe 图标由 `gui/windows/make_ico.py` 在打包时从共享 `assets/icon.png` 生成多分辨率 `.ico`（16–256），与 macOS 的 `.icns` 同源（T46）。
- **Dock 图标（2026-12-28 决定）**：macOS 隐藏程序坞图标（`LSUIElement=true` + 运行时 Accessory 策略），只出现在菜单栏；主窗口、设置、权限与更新对话框显示时主动激活到前台。

### 6.6 版本检查与升级（2026-12-04 增补，v1.2）

- **检查**：frozen 形态启动 3 秒后检查一次，此后每 4 小时；托盘「检查更新」随时可触发。开发形态（`python -m gui`）不自动检查。检查读取 GitHub Release 的 `latest.json`，失败静默（手动检查才提示）。
- **决策优先级**：服务端 426 的 `min_supported` 决定是否强制（唯一权威）；清单 `version` 更高则推荐升级；版本串无法解析时不提示、不强制。
- **推荐升级**：非阻塞对话框（立即更新 / 稍后 / 查看详情）；采集中不弹，采集结束再提示。「稍后」记住该版本，下次启动才再提醒。
- **强制升级**：模态且不可关闭，只有「立即更新」「退出」。收到 426 立即停会话与登录轮询，采集继续；采集中先挂起，采集结束后再弹。无法自动下载时提供「打开下载页」。
- **下载与交接**：下载、sha256/size 校验与 `prepare()` 在更新器专属线程执行，不占用 `Controller.run_async` 的单工作锁。托盘在「有新版本 / 正在下载更新… / 重启以完成更新」之间切换。退出前 `commit()` 完成替换：macOS 由 helper 在进程退出后替换并在失败时回滚重开；Windows 同步改名三步，失败回滚或返回 `deferred`；generic 平台转手动兜底。
- **状态隔离**：检查进度仅更新「检查更新」菜单文字（进行中禁用以防重复请求），检查结果和忙碌/失败提示使用独立对话框；更新流程不读写连接错误，不影响圆圈、托盘连接颜色和连接提示。重复/定时检查不得覆盖已有手动检查的结果通知。

## 7. 运行与分发形态

- **命令行形态（开发/验收先行）**：venv 安装 gui（含 recorder 路径依赖）→ `python -m gui` 或 console 入口 `gui` 直接运行。SCK helper 首次使用 swiftc 现场编译（recorder 既有行为）。功能验收先在此形态完成。
- **macOS 打包**：`gui/macos/build.sh` → PyInstaller onedir `.app`（PySide6 + gui + recorder 包 + 预编译 SCK/mute helper；打包时 swiftc 编译 helper 放入 bundle，经 `LOCAL_MEETING_RECORDER_SCK_BIN`/`LOCAL_MEETING_RECORDER_MUTE_BIN` 指向——recorder 已支持该覆盖）。产物在 `gui/dist/macos/`（`.app` + `MeetingAdvisor-macos-<arch>.zip`）。
- **macOS 签名**：`build.sh --require-signing` 使用稳定自签身份 `MeetingAdvisor Self-Signed`（CI 从 Secrets 导入临时 keychain；本地可用 `make-signing-cert.sh` 生成）。稳定签名保证 TCC 授权在自更新后仍归属同一应用。仍不公证；首次运行需右键打开绕过 Gatekeeper。
- **自动更新分发**：`gui-release.yml` 发布 zip/exe 时生成 `latest.json`（`version`、各平台资产的 `url`/`sha256`/`size`、`notes_url`）。客户端从 `releases/latest/download/latest.json` 读取并在退出前自替换；服务端以 `--gui-min-supported` 独立配置强制门槛，不再读取本仓文件。
- **Windows 打包**：`gui/windows/build.ps1` → PyInstaller onefile `MeetingAdvisor-<timestamp>.exe`（`recorder[windows]`：process_audio_capture 进程环回 + soundcard/uiautomation mic 门控），产物在 `gui/dist/windows/`。两端共用 `gui/launcher.py`。
- **平台策略**：`src/gui/platforms/` 按 `sys.platform` 选择采集源、本地留存目录和 `minimize_to_tray()`（关闭优先托盘策略）。关闭与退出由共用主窗口统一处理；最小化一律原生（macOS 系统最小化区域，Windows/其他平台任务栏）；macOS 隐藏 Dock 图标、仅驻留菜单栏；Windows 隐藏任务栏按钮，仅驻留托盘。托盘只承载关闭后隐藏、状态与菜单（§6.5）。

## 8. 任务拆分

| # | 任务 | 范围 | 验收 |
|---|---|---|---|
| G1 | 契约回写 | §5 草案回写三份契约并 bump（ADVISOR_API v1.2 / AUTH v1.2 / DEPLOYMENT v0.5） | 评审通过，含时序示例 |
| G2 | auth 改动 | 发现式 start、回调落 user_info、`GET /authorize/status` | 单测：discovery 采纳主体/其他 intent 仍防串换/status 三态/不回 token |
| G3 | advisor GUI 面 | devices 表 + 四端点（login/start·poll·sessions·logout），args 组装复用建会逻辑 | 单测：冒充 bad_token/poll 冒领防护/draining 无 args/响应无用户凭据（红线断言） |
| G4 | GUI 骨架 | PySide6 壳 + 设置/登录/列表 + api/poller（对桩 server） | 桩模式登录→列表全流程；401 重新登录（命令行形态） |
| G5 | 采集集成 | capture.py + 监控页 + 停止/会话结束联动 + 关窗语义（D7） | 桩 ingest 端到端：发现→采集→ack 增长→干净停止；合盖/断网重连（命令行形态） |
| G6a | 命令行形态验收 | 干净 venv + `python -m gui` 跑真实链路 | §10 阶段一取证 |
| G6b | 打包验收 | PyInstaller .app + 文档 + 干净 Mac 实测 | §10 阶段二取证（重点 TCC/Gatekeeper/打包差异） |
| G7 | Windows（后续） | recorder WASAPI loopback + win 打包 | 独立立项，不阻塞 G1–G6 |
| G8 | 常驻托盘（v1.1） | `QSystemTrayIcon` + 三态图标 + 托盘菜单 + 平台关闭策略 + 恢复/退出 + 首次提示；Win/mac 平台细节（§6.5） | 最小化各平台原生（macOS 系统最小化区域、Windows 任务栏）不闪回；关闭后从菜单栏/托盘恢复和菜单动作正确；macOS 不显示 Dock 图标、Windows 不显示任务栏按钮；采集中退出无需确认、干净收尾；无托盘环境退回任务栏最小化 |
| G9 | 自动升级（v1.2） | `latest.json` + 版本决策/状态机 + 推荐/强制对话框 + 安装器 + 服务端 `--gui-policy` 版本门（§6.6） | 旧版收到 426 进入强制态；推荐升级可稍后；下载校验失败/替身失败可手动兜底；采集中不中断；替换后版本号更新（§7.2） |

## 9. 风险与显式接受项

| 项 | 评估 | 处置 |
|---|---|---|
| device_token 被盗 = 可领该用户活跃会话的流令牌（推音频入会话） | 与 ingest 明文 ws 同级受信面 | v1 受信网络接受；公网前补设备绑定/短 TTL/服务端吊销面 |
| 发现式登录放宽 state→open_id 绑定 | 仅 `intent:"gui:login"` 的 state；领 device_token 仍需 device_code 在手 | G1 评审固化；auth 单测双 intent 对照 |
| /gui/sessions 携流令牌过 HTTPS | 与 bot IM 下发命令同级 | 记入契约 §9 风险表 |
| PyInstaller + PySide6/sounddevice 共存打包 | 体积 ~100–200MB；PortAudio 由 sounddevice wheel 自带 | G6 实测；G9 后改为自更新（推荐/强制 + 手动兜底） |
| 自更新替换失败或 GitHub 不可达 | 旧版无法自动升级；Windows 改名可能被 Defender 干扰 | 安装器失败回滚并保持原版本可启动；强制态下提供「打开下载页」手动兜底；服务端 426 是最终硬保证 |
| Qt 与 recorder 线程模型合流 | CaptureSession/uplink 自带线程；Qt 只做 UI 与编排 | capture 全部在 QThread/信号面隔离，不共线程 |
| 崩溃兜底 | GUI 崩溃 = 采集中断（同进程代价） | recorder 的断线缓冲在进程内失效属接受项；云端 idle_timeout→draining 兜底（既有语义）；GUI 本地滚动日志（`gui.log`/`gui-fatal.log`，保留 7 天）供事后诊断 |

## 10. 验收口径（G6a 命令行形态 → G6b 打包形态）

**阶段一（G6a，命令行）**：干净 venv 安装 → `python -m gui` → 设置页输入服务器地址 → 浏览器链接登录（顶栏出现身份）→ 飞书发「入会」→ 主页 ≤10s 显示唯一会话 → 手动／自动连接 → 绿色「已入会」与静音图标 → bot 收到决策通知 → 最小化原生收起、从菜单栏/任务栏恢复（D8）→ 关窗采集继续（菜单栏/托盘恢复）→ 断开连接干净收尾（`stopped` 确认）→ 飞书「结束会议」→ 会话 ended、GUI 自动回主页。

**阶段二（G6b，打包 .app）**：干净 Mac 装 .app → 右键打开（Gatekeeper 引导）→ TCC 授权一次 → 重复阶段一关键路径（登录/发现/采集/干净停止/关窗继续）；对比确认打包形态无行为差异。

取证存 `../data/acceptance-gui/`，按 `cli/`、`app/` 分目录。
