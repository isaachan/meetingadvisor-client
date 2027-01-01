# 待办

- [ ] **T124 · P1 用 ByteView RTC 日志主判 macOS 麦克风静音状态并修复 helper 生命周期**（recorder/presence）：见[方案与验收](docs/plans/2027-01-01-macos-mute-rtc-log.md)。以本机 `rtc-sdk` 日志 `SetInputMuted`/编码器 `mute_` 为主证据，UI 图标/AX 仅兜底与交叉校验，区分离屏与辅助浮窗，`macos_mute` helper 异常退出自动重启。
- [x] **T123 · P1 修复 FALCON 日志公共头尾行误判导致停采与复核重置**（presence）：见[尾行复核与验收](docs/plans/2026-12-31-falcon-tail-review.md)。`ByteViewLogWatcher` 对疑似尾行在同一轮内做有界补读（默认 50ms/10ms 步进，可注入时钟与 sleep），从未消费偏移继续读取并处理全部新增完整事件，不重复消费、不阻塞下一轮心跳；补读排除会议状态变化且两层证据一致时保留原判定与进行中的 3 秒复核，明确离会立即停采，仍疑义/截断/文件消失/读失败维持保守 unknown；新增脱敏 INFO 日志 `tail_suspect`（layer、stage=common_header/event_prefix）与 `tail_resolved`（tail_seq 关联、outcome=ordinary/leave/other_meeting/unresolved、fill_ms、review_reset），未解决只记一次、补齐后追加最终结果。新增 9 项回归覆盖同轮补齐普通行/离会/其他会议事件、复核内三次分段普通行保持原截止时间、未解决重置复核需重新满 3 秒、补齐后紧跟离会、轮转、截断与文件消失/读失败；GUI 398 项单测、ruff、对应文件 pyright 通过。Windows 真机长会验收待完成。
- [ ] **T122 · P1 修复单路收到会话暂停后双路上行无法一起恢复的问题**（GUI / recorder）：见[现场时序、建议方案与验收](docs/plans/2026-12-31-dual-uplink-lifecycle.md)。

- [x] **T118 · 记录本机 presence 判定、停采与上报时序**（2026-12-30）：见[诊断与验收](docs/plans/2026-12-30-presence-mic.md#t118)。新增进程级 `event_seq` 序号；`LocalMeetingPresence` 在 `changed`（prev/since_ms/detail/各层尾行类型/活动周期数/poll_ms）、`review_started`/`review_cancelled`（仅候选尚未发布时记，稳态不重复）记 INFO，普通尾行仅在 DEBUG 且变化时记一次；轮询 `OSError` 只记异常类型与 errno（不记路径），按类型去重并发布 `detail=read_error`；`PresenceReporter` 确认变化记 INFO、心跳仅 DEBUG、失败按 code/status/failures/退避记录且不记异常文本、会议号或 token；控制器门禁停采按 `cause=local_state/unconfirmed/no_session` 区分本机状态、确认过期与无会话并带确认状态/时长，每个 job 只记一次。新增 10 项日志验收：凭脱敏日志重建半行→截断→离会→恢复的先后顺序、区分未发布候选与已发布、稳态与普通尾行不重复打 INFO、日志不含房间号/UID/路径/原文。GUI 388 项、Monterey 43 项、recorder 88 项单测，ruff/pyright 通过。Windows 真机验收待完成。
- [x] **T119 · 避免普通 ByteView 日志分段写入触发误停采**（2026-12-30）：见[解析边界与回归](docs/plans/2026-12-30-presence-mic.md#t119)。`_LineTail` 改用会议事件段前缀匹配区分尾行：仍可能长成 JoinRoomAck/LeaveRoom 或 FALCON 入会/离会/销毁/房间状态变化的尾行（含短前缀）保守判 `log_gap`，已能确定无关的普通统计尾行保留到换行后再解析且不计 gap，不延长旧 joined 资格；watcher 结果新增 `detail` 细分 `rtc_/falcon_suspect_tail`、`*_truncated`、`*_file_gone`、`rtc_incomplete`、`rtc_ignored_ack`；新增 13 项回归覆盖 RTC/FALCON 普通行、CRLF、分多轮写入、补齐后紧跟真实离会、同日轮转、跨日、疑似离会半行、截断/消失、坏时间戳及复核时序与控制器停采/恢复；移除 `_combine` 对从未累加的 `ignored_ack` 计数的死检查。GUI 378 项、Monterey 43 项、recorder 88 项单测，ruff/pyright 通过。Windows 真机长会/共享屏幕/密集日志验收待完成。
- [ ] **T120 · P1 修复 Windows 飞书静音检测过期、控件丢失导致的 mic 反复关流**（recorder）：见[实现方向与真机验收](docs/plans/2026-12-30-presence-mic.md#t120)。
- [ ] **T121 · 核对 11:13:26 暂停来源及 gap 差异，评估短暂 unknown 对会话与 STT 的影响**（由开发者转交服务端团队）：见[服务端交接](docs/plans/2026-12-30-presence-mic-server.md)。
- [x] **T117 · 记录 12 月 30 日 Windows 会中反复暂停与 mic 中断的排查结果**：见[事件复盘与分工](docs/plans/2026-12-30-presence-mic.md)。仅文档交接，修复与现场验收待完成。

- [x] **T116 · 设置页通知开关改为「开启自动弹出」并反转勾选语义**（2026-12-30）：设置页 checkbox 文案由「暂停桌面弹出」改为「开启自动弹出」，勾选表示开启弹出（默认开启），取消勾选才保存为暂停；兼容已有 `notification_paused` 持久化字段并反转 UI 映射，同步冒烟回归与 GUI README/DESIGN 文案；GUI 365 项单测、ruff、pyright 通过。

- [x] **T115 · 修复细线光环主页在灰色系统底板上出现白色条块**：显式绘制统一背景，标签与底栏透明，使用灰色父窗口回归。

- [x] **T114 · 自动连接时停止本次连接、手动重新连接**：见[计划](docs/plans/2026-12-30-halo.md#t114)。
- [x] **T113 · 细线光环主窗口与状态交互**：见[计划](docs/plans/2026-12-30-halo.md#t113)。

- [x] **T112 · 修复跨仓 e2e 对齐服务端 v2.29**（2026-12-30）：服务端 T74 落地后跨仓 e2e 失败——GUI e2e 仍无参调用 `login_start()` 且依赖已移除的手动建会接口，mic 续传测试未注册绑定设备/presence 且会话无 `vc_meeting_id` 被 ingest 门禁拒绝；更新 GUI e2e 走 `device_name` 登录、Jira 缺失提示与自动上线/presence 流程，mic 续传测试补充设备绑定、presence 与 `vc_meeting_id`；针对服务端 `59e1fa4` 跨仓 e2e 2 项通过，GUI/recorder ruff、pyright 通过。
- [x] **T111 · 将「系统权限…」入口移入设置窗口**（2026-12-30）：托盘菜单不再插入「系统权限…」动作，改为在设置页（仅标准 macOS 具备权限检查时）显示「系统权限…」按钮，点击仍打开权限引导窗口；同步权限流程回归、GUI/README/DESIGN 文案，GUI 359 项单测、ruff、pyright 通过。
- [x] **T110 · 自动连接开启时禁用托盘连接/断开项**（2026-12-30）：客户端托盘菜单 `set_state()` 只按 `capturing` 切换连接/断开，丢失旧主页按钮 `setVisible(not self.auto_connect)` 的自动模式限制，导致勾选「发现会话后自动连接」并自动上线后仍可点击「断开」；现在 `DashboardPage` 将 `auto_connect` 传入托盘状态，自动连接开启时「连接」「断开」均保持可见但禁用，关闭自动连接后恢复可用；补托盘与冒烟回归，GUI 359 项单测、ruff、pyright 通过。
- [x] **T109 · 迁移遗留本机开发服务器地址回默认服务器**（2026-12-29）：旧版保存的 `http://127.0.0.1:8380` 等回环地址在 0.1.24 设置页隐藏服务器配置后无法修改，导致停掉本机服务后登录页拿不到链接并误连本机开发认证应用；启动时把 `localhost`、`127.*`、`::1`、`0.0.0.0` 等遗留地址迁回默认服务器并清除旧设备凭据，本地联调继续使用不落盘的 `GUI_SERVER_URL`；补充配置迁移与默认 store 回归，同步 GUI README；GUI 358 项单测、ruff、pyright 通过。
- [x] **T108 · 修复本地会议状态轮询并发竞态**（2026-12-29）：`LocalMeetingPresence.poll_once()` 可同时被后台轮询线程与外部调用触发，并发 `refresh()` 会在层状态尚未合并时返回瞬态 `unknown` 并清空待复核 join，导致托管 Linux runner 上 `test_joined_waits_for_review_window` 偶发失败；为 `poll_once()` 加串行锁，保证读取、合并与待复核状态更新原子化；GUI 355 项单测、ruff/pyright 通过。
- [x] **T107 · 修复 recorder 诊断测试并发竞态**（2026-12-29）：`test_diagnostic_mode_reports_apps_audio_stats_and_pcm_summary` 只等待 PCM 帧数更新就断言诊断事件，stderr 诊断线程可能尚未写入 `helper_audio_stats`，在托管 Linux runner 上偶发失败；改为同时等待 PCM 帧数与 `helper_audio_stats` 诊断行后再断言；recorder 88 项单测、ruff/pyright 通过。
- [x] **T106.6 · 忽略空的 LeaveRoom 行避免本机状态误报日志断档**（2026-12-29）：真实飞书 RTC 日志存在 `user_id:`/`session_id:` 为空的 `LeaveRoom` 行，此前被判为 `unkeyed_leave` 计入 issues 导致 `_gap=True`、本机状态永久 `unknown`；现在无 key 的 leave 不再算断档，仍保留 `ignored_ack`/不完整行/重复/未配对/层间冲突等既有校验；新增真实格式空字段 LeaveRoom 回归，GUI 全量单测、ruff、pyright 通过。
- [x] **T106.1 · 登录设备名与换机绑定**：见[计划](docs/plans/2026-12-29-meeting-devices.md)。对齐 advisor v2.29：`/gui/login/start` 带本机 `device_name`；解析 `binding_conflict` 并展示旧机名（缺失显示「另一台电脑」），实现「移除旧电脑并绑定本机」`/gui/login/replace`、取消停止轮询及失败重试；旧机/撤销 token 401 立即停采停报回登录；不做旧版兼容。GUI 313 项单测、ruff/pyright 通过。
- [x] **T106.2 · 本机 ByteView 会议状态检测与启动回放**：见[计划](docs/plans/2026-12-29-meeting-devices.md)。实现 macOS/Windows ByteView 日志定位、`rtc-sdk` 轮转文件合并与 FALCON 两层校验（唯一周期、1 秒门限、同场重入新周期、旧 leave 隔离）；启动先回放再续读，候选约 3 秒复核、明确离会立即停；断档/异常/缺证据一律 `unknown`；替换静音检测器作为在会/选场依据，Monterey 复用同一逻辑；Windows 路径/跨日/异常退出/断档为发布门禁。GUI 331 项、Monterey 43 项单测、两模块 ruff/pyright 通过；Windows 真机日志路径仍为发布门禁。
- [x] **T106.3 · `POST /gui/presence` 上报与重试**：见[计划](docs/plans/2026-12-29-meeting-devices.md)。字段严格校验（`meeting_id` 保持字符串、`left`/`unknown` 为 `null`）；变化立即发、运行期 5 秒心跳、串行发送最新状态不重放积压、失败退避；401/426 分别回登录/强制升级；发送未确认或失效时保持停采/待机，后台驻留与关闭客户端不解绑。GUI 344 项、Monterey 43 项单测、两模块 ruff/pyright 通过。
- [x] **T106.4 · 会话门禁、自动上线与本地提示**：见[计划](docs/plans/2026-12-29-meeting-devices.md)。解析会话 `vc_meeting_id`；服务端 `recorder_command_args` 与本地本机状态/presence 双重门禁，`left`/`unknown`/上报失败立即停采；auto 会话仅自动连接偏好开启且本机确认目标会议时退避重连，`paused`/`draining` 停传；无本机候选明确提示原因，不得用云端唯一候选补齐。GUI 353 项、Monterey 43 项单测、两模块 ruff/pyright 通过。
- [ ] **T106.5 · 设备绑定与 presence 验收、文档和发版准备**：见[计划](docs/plans/2026-12-29-meeting-devices.md)。已完成：CONTRACT 至 v2.29、GUI/Monterey/README 与 `release-notes/gui-v0.1.24.md` 草稿；本地回归与 `vc_meeting_id`/离会不复连等补充测试通过（recorder 88、GUI 354、Monterey 43，三模块 ruff/pyright 通过）。待完成：Windows 真机日志路径/跨日/异常退出/断档、Monterey 本机日志对照、手机 X/电脑 Y 双端双场实测、服务端确认 `GUI_MIN_SUPPORTED` 及三包同提交同版本发布。

- [x] **T105 · 发布流水线提速：质量与发布改用托管 runner**（2026-12-28）：见[计划](docs/plans/2026-12-28-release-speedup.md)。`GUI release` 的 `check`、`release` 改用 GitHub 托管 `ubuntu-latest`，`quality` 固定托管 Ubuntu 并行跑 4 个矩阵任务并移除 self-hosted runner 输入/分支；`build-macos` 保留本机 `macos-arm64`、`build-windows` 保留 `windows-latest`；`GUI release retry` 改为识别任意作业因 runner 未分配被取消；同步 AGENTS 与 release skill；新增 retry 判定回归，GUI 306 项单测、ruff/pyright 通过。
- [x] **T104 · 移除客户端悬浮状态文字提示**（2026-12-28）：会参谋悬浮球不再设置包含会议与麦克风状态的 tooltip，鼠标移到客户端上不显示任何状态文案，仅由颜色与麦克风图案表达；删除首页页面对应的 tooltip 文案拼接与已无用的 `mic_uplink_hint` 状态，更新冒烟回归断言 icon tooltip 为空；GUI 303 项单测、ruff/pyright 通过。
- [x] **T103 · Windows 客户端仅驻留托盘、不显示任务栏按钮**（2026-12-28）：显示非弹出顶层窗口时设置 `WS_EX_TOOLWINDOW` 并移除 `WS_EX_APPWINDOW`，隐藏任务栏与 Alt+Tab 入口，仅保留通知区域图标；托盘不可用时关闭主窗口先恢复任务栏按钮再最小化；同步 Windows/GUI 文档与平台、窗口事件回归；GUI 303 项、Monterey 43 项单测及两模块 ruff/pyright 通过。
- [x] **T102 · macOS 客户端运行时仅驻留菜单栏并正确激活窗口**（2026-12-28）：启动后设置 Accessory 激活策略（不显示 Dock/Cmd-Tab），显示主窗口、设置、权限、准备与更新窗口时主动激活到前台；移除依赖 Dock/Cmd-Tab 激活自动恢复隐藏主窗口的逻辑，隐藏主窗口仅从菜单栏恢复；同步 GUI/Monterey 文档并补平台与应用回归。
- [x] **T101 · macOS 客户端包隐藏 Dock 图标**（2026-12-28）：标准 macOS 与 Monterey 两个包的 Info.plist 增加 `LSUIElement=true`，仅作为菜单栏/托盘应用启动，不显示 Dock 图标与 Cmd-Tab 入口；两个包的 `check_bundle` 强制校验该项并补回归；对应包单测通过。
- [x] **T100 · 修复 reply 占满屏时 toast 不显示**（2026-12-24）：4 条 reply 占满屏高后 toast 无剩余空间被直接丢弃；改为布局前先为最新 toast 预留高度（含间距），在此预算内按 newest-first 裁剪最旧 reply，再在剩余空间排布 toast，保证最新 reply 与最新 toast 都完整可见；新增屏高受限回归，GUI 单测、ruff、pyright 通过。
- [x] **T99 · 区分 reply 卡片与 toast 的外观**（2026-12-24）：见[计划](docs/plans/2026-12-24-popup-reply-toast.md)。reply 卡使用 440px 深色底 + 蓝色强调描边与常规字号；toast 改为 360px 更矮更轻的中性半透明底、小字号与更小正文上限，并按 kind 显示状态色点（running 绿 / paused 等橙 / ended 灰 / auto_online 蓝 / 失败红 / authorization 黄 / 未知灰）；新增外观与色点回归，GUI 全量单测、ruff、pyright 通过。
- [x] **T98 · 弹窗 reply 多条并存与自动消失保持**（2026-12-24）：见[计划](docs/plans/2026-12-24-popup-reply-toast.md)。reply 改为 FIFO 多条常驻卡、上限 4 条、各自手动关闭，布局按 newest-first 预算裁剪最旧并保证最新完整可见；toast 保持 9s 自动消失与可关闭；更新 CLIENT 文档、弹窗与应用烟测回归。
- [x] **T97 · 修复 macOS 飞书会议窗口最小化导致 mic 状态卡未知**：`cf5de92` 后 `reconciledMute` 只接受截图图标作为开麦证据，飞书会议窗口最小化/隐藏/切到其他 Space 时截图找不到窗口，AX 开麦读数被拒，门控持续 `unknown` 关流并显示灰 mic；Swift helper 的 `visualSample` 区分“窗口不在屏幕”，仅在 AX 确认会议窗口且读到开麦、同时屏幕无会议窗口时按 AX 放行，窗口在屏幕但图标未识别/截图失败仍保持 fail-closed；同步 Monterey 兼容 adapter 与决策回归；recorder 单测、ruff/pyright 通过。
- [x] **T96 · 记录 Windows 静音检测日志与后续诊断方法**：新增 `docs/plans/2026-12-23-windows-mic-mute-diagnosis.md`，记录 2026-12-23 双路重复字幕事故的时间线/根因、`mic state` 日志字段（`detector`/`detail`/`real_samples` 等）、本地 wav 与服务端 `stt final` 核对方式及后续排查步骤；`recorder/README.md` 增加指引。本轮仅文档变更。
- [x] **T95 · 修复 Windows 麦克风静音检测误读他人图标并补齐诊断日志**：`participant_view` 全局兜底会取会议窗口内任意参会者的麦克风图标，主持人静音时误判为开麦导致 mic 与 loopback 双路上传、重复字幕；移除全局 `participant_view`/`small_window` 兜底，只允许本机行或带本机名称祖先的图标，并在日志 detail 中记录匹配到的行/图标及未命中时的候选诊断；recorder 88 项单测、ruff/pyright 通过。
- [x] **T94 · 修复 self-hosted macOS 上 quality 的 Python 安装**（2026-12-23）：`actions/setup-python@v5` 在 macOS 硬编码工具目录 `/Users/runner/hostedtoolcache`，self-hosted runner 无权限；`quality.yml` 托管 runner 保留 setup-python，self-hosted 改为用本机预装 `python3.11`/`python3.14` 在 `$RUNNER_TEMP` 建 venv 并写入 `GITHUB_PATH`；`gui-release.yml` 的 `build-macos` 移除 setup-python，改为校验预装 `python3.11`。
- [x] **T93 · 修复托盘更新菜单项重复显示**（2026-12-23）：托盘只保留一个更新入口，按版本/状态在「检查更新（vX.Y.Z）」「发现新版本 (v当前 -> v目标)」「正在下载更新…」等文案间互斥切换，不再同时显示「检查更新」与更新动作；GUI 290 项、Monterey 41 项单测及两模块 ruff/pyright 通过。
- [x] **T92 · 移除设置页关于按钮并在托盘检查更新显示版本**（2026-12-23）：设置窗口去掉「关于」分区、按钮与对应信号/弹窗，版本信息移到托盘菜单「检查更新（vX.Y.Z）」；发现可更新版本时显示「发现新版本 (v当前 -> v目标)」；GUI 290 项、Monterey 41 项单测及两模块 ruff/pyright 通过。
- [x] **T91 · 文档补充 GUI_SERVER_URL 设置方式**（2026-12-23）：在根 README、GUI README、Monterey README 与 Windows README 记录开发/测试时用 `GUI_SERVER_URL` 覆盖服务器地址的写法、优先级与平台示例。
- [x] **T90 · 隐藏设置页服务器配置并提供开发环境变量口子**（2026-12-23）：设置窗口移除服务器地址展示与编辑，保存不再改服务器；连接地址支持 `GUI_SERVER_URL` 环境变量覆盖用于测试（非法值忽略并回退），同步 README 与设置保存回归；GUI 290 项、Monterey 41 项单测及两模块 ruff/pyright 通过。
- [x] **T89 · 发版 macOS 作业迁移到本机 self-hosted runner**（2026-12-23）：`GUI release` 的 `check`、`quality`、`release` 及 `build-macos`（同时构建标准 macOS 与 Monterey 两个包）固定到本机 `macos-arm64` runner，仅 `build-windows` 留在 GitHub 托管 `windows-latest`；`quality.yml` 增加 `runner` 输入并仅在 Linux 安装 Qt 依赖，`release` 构造资产列表改为兼容 macOS bash 3.2，`GUI release retry` 改为识别任意因托管 runner 未分配而取消的 build job；同步 AGENTS 与 release skill。
- [x] **T88 · 会话结束后不再残留红色错误态**（2026-12-23）：采集结束前服务端 session 已消失时，`_on_capture_finished` 仍写入“连接失败”导致轮询无法清除红圈；现将会话级错误标记并仅在会话仍存在时展示，session 列表清空时清除会话级错误（含多会话提示），新增 3 项回归覆盖结束后无残留、会话仍存在时错误保留、多会话错误清除；GUI 289 项单测、ruff/pyright 通过。
- [x] **T87 · 修复 Windows 通知状态持久化报错**（2026-12-23）：`NotificationStore.persist()` 在 Windows 上调用不存在的 `os.fchmod`，异常时泄漏 fd 导致临时文件 unlink 报 `PermissionError`，每 10s 产生一次 traceback；改为 fdopen 托管关闭、按平台可用性设置私有权限，并补充无 `fchmod` 与写入失败清理临时文件的回归；GUI 286 项单测、ruff/pyright 通过。
- [x] **T86 · 设置窗口关闭后恢复控制器状态**（2026-12-23）：`do_edit_server()` 进入 `settings` 后关闭设置窗口不恢复，导致 `do_poll_sessions()` 的自动上线条件长期不满足、自动会话被静默忽略；现记录打开前状态，设置对话框 `finished` 时恢复，新增自动上线恢复与界面停留回归；GUI 284 项单测、ruff/pyright 通过。
- [x] **T85 · 静音重启后恢复真实音频时重置计数**：SCK loopback 在 silent restart 后收到任意非零 PCM 时清零 `_silent_restarts` 与 cap 标记，避免自然静音耗尽额度后后续 SCK 卡死无法再自愈；并发保护计数读写，新增 cap 后音频恢复仍可再次重启的回归。
- [x] **T84 · SCK 目标匹配排除系统 XPC 服务**：`ThemeWidgetControlViewService (飞书会议)/(飞书)` 因显示名含「飞书」被误收进 `SCContentFilter`；匹配时排除 `com.apple.*` 系统进程，新增 Swift helper `--check-match` 回归，确保飞书会议/飞书进程仍被选中。
- [x] **T83 · 精简托盘右键菜单并收纳入口**：移除「打开会参谋」（单击托盘图标即可打开）、「暂停桌面弹出」「关于」「诊断模式 / 我能听到对方 / 导出诊断包…」右键项；托盘保留连接/断开、设置、检查更新/有新版本、系统权限…（仅 macOS）、退出；设置窗口新增诊断与关于分区承载上述操作；更新测试并保持 GUI 282 项单测、ruff、pyright 通过。
- [x] **T82 · 删除客户端通知历史存储**：产品确认历史由飞书 Bot 聊天记录承担；移除本地通知历史列表、`notifications_changed` 信号、历史查询/清空接口与旧历史字段落盘，仅保留去重所需最近已处理事件 id 与游标；更新测试与 README。

- [x] **T81 · 隐藏托盘「最近通知」入口**：产品未要求通知历史面板；移除托盘菜单「最近通知」子菜单及清空/打开入口与相关信号，保留「暂停桌面弹出」开关、本地去重/游标与弹窗逻辑；更新测试与 README。

- [x] **T80 · 本地构建 macOS 包始终重新签名**（2026-12-23）：本地 `build.sh` 修改 `Info.plist` 后未重新签名，产物 ad-hoc 签名失效导致 TCC 无法申请/记录权限；改版后每次构建都重新签名，有稳定自签身份时本地构建默认使用，无身份时做合法 ad-hoc 签名并始终 `codesign --verify`。

- [x] **T79 · 修复 macOS 收到桌面通知即 crash**（2026-12-23）：0.1.16 通知弹窗在 macOS 26 上调用 `setCollectionBehavior:` 时把 `CanJoinAllSpaces` OR 到 Qt 已有 `MoveToActiveSpace` 上，AppKit 抛 `NSInternalInconsistencyException` 经 ctypes 无法捕获导致 SIGABRT；组合前清除冲突位并补单测。

- [x] **T78.1 · 桌面通知客户端接入（API/配置/状态与游标）**：见[计划](docs/plans/desktop-notify/CLIENT.md)。对齐契约 v2.26 §8.7，新增 `/gui/notifications` 客户端与本地通知历史/游标/去重/暂停开关状态，处理 401/400/404/426/网络错误与满页续拉；30 项相关单测、ruff/pyright 通过。
- [x] **T78.2 · 桌面通知弹窗、托盘历史与设置开关**：见[计划](docs/plans/desktop-notify/CLIENT.md)。新增 reply 贴边卡片与状态 toast（macOS 原生属性按平台隔离、非激活/跨全屏）、托盘「最近通知」与「暂停桌面弹出」、设置页开关及轮询接入；GUI 102 项单测、Monterey 41 项单测及两模块 ruff/pyright 通过。
- [x] **T78.3 · 桌面通知文档与回归验证**：见[计划](docs/plans/desktop-notify/CLIENT.md)。更新 README/CONTRACT 目标版本与平台/验收说明，GUI 280 项、Monterey 41 项单测及两模块 ruff/pyright 通过；macOS 全屏真机交互待验收。

- [x] **T77 · 每小时重试因 macOS runner 容量失败的发版**：新增 `GUI release retry` 定时 workflow（每小时整点，亦支持手动触发），仅重跑已由人工 `workflow_dispatch` 触发且确认因托管 runner 未分配而取消的 `GUI release`，不自动发起新版本；AGENTS 同步说明该边界。
- [x] **T76 · 采集中开启诊断时补齐当前采集**（2026-12-22）：见[计划](docs/plans/2026-12-22-passive-diagnostics.md)。诊断启用时若已有采集任务，立即记录当前会话开始与统计，确保导出包含该会话上下文；文档注明 SCK 侧统计从下一次采集生效。GUI 255 项单测、ruff/pyright 通过。
- [x] **T73 · 被动诊断的 recorder 事件与 SCK 统计**（2026-12-22）：见[计划](docs/plans/2026-12-22-passive-diagnostics.md)。新增无 sink 即无行为的 `recorder.diagnostics`；SCK helper 诊断模式上报完整应用列表/选中目标与回调音频统计，Python 汇总 PCM 电平/目标/重启统计，记录 silent restart 上限与 helper 退出证据；mic 检测器/门控与 uplink 生命周期接入诊断事件。recorder 81 项单测、ruff/pyright 及 SCK Swift 编译通过。
- [x] **T74 · GUI 诊断会话、有限日志与诊断包导出**（2026-12-22）：见[计划](docs/plans/2026-12-22-passive-diagnostics.md)。新增诊断目录/元数据/环境快照（飞书版本、渠道、架构、进程）、轮转上限 JSONL、异常退出恢复并续写同一会话、采集统计节流记录、时间标记与 ZIP 导出（排除 WAV/截图/聊天内容）；诊断偏好持久化与三平台诊断目录。GUI 诊断 7 项、平台/配置 27 项单测及 ruff/pyright 通过。
- [x] **T75 · 托盘诊断入口与采集衔接**（2026-12-22）：见[计划](docs/plans/2026-12-22-passive-diagnostics.md)。托盘增加诊断模式开关、「我能听到对方」与「导出诊断包…」；控制器在启动、采集开始/统计/结束与退出时衔接诊断会话，Monterey 使用独立诊断目录；同步 README。GUI 254、recorder 81、Monterey 41 项单测，三模块 ruff/pyright 与 SCK Swift 编译通过。

- [x] **T72 · mic 检测器异常时按 loopback 回退状态颜色**（2026-12-22）：recorder 的 macOS/Windows mic `stats()` 带出检测器 `source`；GUI 仅在 `source` 为 `error`/`stale`/`stopped`/`route` 时把 `in_meeting` 视为未知，避免检测器故障把正在上传的 loopback 会话误判红圈；真实未开会（source `none`）仍按 T30 显示「等待开会」。recorder/GUI ruff/pyright/单测通过。

- [x] **T71 · 自动上线采集期间停止本机在会检测器**（2026-12-22）：自动会话开始采集前调用 `stop_presence()`，避免自动上线用的 presence 检测器与采集 mic 源自带检测器并发抢资源；采集结束后按需懒启动恢复。新增回归覆盖采集开始后停止、结束后重启；GUI ruff/pyright/单测通过。

- [x] **T70 · `GUI release` 改为仅人工触发**（2026-12-21）：移除 `gui-release.yml` 的 `push`/`paths` 自动触发，仅保留 `workflow_dispatch`；同步更新 `AGENTS.md` 发布规则与 `release` skill（push 后需手动 `gh workflow run "GUI release"`）。

- [x] **T69 · 在 `AGENTS.md` 增加服务端变更约束**（2026-12-21）：新增「服务端变更」一节，明确禁止在本仓或本地副本直接改服务端代码，须写成 `docs/plans/YYYY-MM-DD-<topic>-server.md` 文档后由开发者转交服务端团队/Agent 实现，客户端待契约 bump 后再适配。

- [x] **T68 · T77 自动会话重连与本地提示**（2026-12-21）：对齐 advisor API v2.25，保留 activation；自动会话在唯一 running、本机飞书在会且自动连接偏好开启时退避重连，首次连接显示提示；手动行为保留，Monterey 使用独立 helper。GUI 242、recorder 74、Monterey 41 项单测、三模块 ruff/pyright 与原生 helper 验证通过。实现与验证见 [计划](docs/plans/2026-12-21-auto-online.md)。

- [x] **T67 · 调整右键菜单末尾顺序**：将「系统权限」插入「退出」前，确保「退出」为最后一项；有/无权限入口的菜单顺序检查、GUI 236 项单测及 ruff、pyright 通过。本次不发版。

- [x] **T66 · 显示 advisor waiting 会话状态**：对齐 API v2.24，保留 waiting 会话并以灰色显示「等待进入目标会议」，禁用采集；新增 3 项回归覆盖解析、转为 running 后的自动连接偏好与多会话保护。GUI 236 项单测、ruff、pyright 通过。

- [x] **T65 · 标准 macOS 权限检查与授权引导**：见 [实施与验证](docs/plans/2026-12-16-macos-permissions.md)。启动和录音前实时检查三项权限，录音期间每 5 秒复查；缺失/未知时阻止或停止录音并显示授权窗口，真实 SCK 拒绝覆盖过时预检，授权完成按原自动连接偏好恢复。新增 15 项回归；GUI 233、recorder 74、Monterey 41 项及三模块 ruff/pyright、原生编译通过。正式包与目标机交互验收单独记录。

- [x] **T64 · 修正并验证 macOS 正式构建**：本地正式构建发现 PyInstaller plist 未生成 CFBundleVersion；两种 macOS 包显式写入并校验版本字段，发布的 Monterey 检查与打包复用同一 runner，减少重复排队；修复后重新构建三包。

- [x] **T63 · 三包同步构建与发布**：见 [实施计划](docs/plans/2026-12-14-three-package-release.md)。Windows、标准 macOS、Monterey 从同一提交与 GUI 版本构建；完善兼容版 CI、强制签名、三资产清单守卫及同步发版规则。

- [x] **T62 · 修复 macOS 说话时绿色电平遮盖麦克风导致状态未知**（2026-12-14）：见 [实施与验证](docs/plans/2026-12-14-macos-mic-green-level.md)。已观察实际绿色覆盖并用合成图复现；识别定位区域内的绿色前景，保留静音/未知关流。新增 3 项回归、扩展 Monterey 原生样例；recorder 74、GUI 211、Monterey 40 项及三模块 ruff/pyright 通过。候选 `9dbf219` 已装入 macOS 15 VM，用户确认绿色覆盖、静音/开麦与本机字幕复测无问题。

- [x] **T59 · 正式版 macOS 15/26 构建兼容性**（2026-12-14）：见 [实施计划](docs/plans/2026-12-14-macos15-compatibility.md)。独立 Python 3.11 构建环境固定兼容依赖，两个 helper 显式指定 macOS 15.0，新增整包检查与离线冻结包冒烟；42 个原生文件检查及 macOS 26 本机冒烟通过。GUI 211 项、recorder 62 项及两模块 ruff/pyright 通过。实际 macOS 15 与会议验收按 T61 单独执行。
- [x] **T60 · SCK helper 提前退出诊断**（2026-12-14）：见 [实施计划](docs/plans/2026-12-14-macos15-compatibility.md)。组件 EOF、error/stopped 事件立即唤醒启动等待，日志保留观察到的退出码和最多 8 KiB 原始 stderr；同样覆盖恢复与静音重启，清理子进程管道。新增 9 项真实子进程回归；recorder 71 项、GUI 211 项及两模块 ruff/pyright 通过。
- [x] **T61 · macOS 15/26 候选包验收**（2026-12-14）：见 [验收记录](docs/plans/2026-12-14-macos15-compatibility.md)。同一绿色修复候选 `9dbf219` 在 UTM macOS 15.8.3 和 laptop macOS 26.6.2 的包校验、签名与冻结运行时检查通过，均备份安装并保留登录/配置。用户分别确认真实会议圆圈切换、双方收音字幕、绿色电平覆盖及静音/开麦无问题。未正式发布。

- [x] **T58 · 记录 Monterey VM 音频复测结果**（2026-12-14）：用户确认修正飞书输出后 loopback 和 mic 均正常，目前无新问题。更新兼容版状态及 T49 验收记录；本轮仅文档变更，未另做静音切换、设备切换或休眠恢复验收。

- [x] **T57 · 排查 Monterey 真实会议 loopback 无字幕**：见 [排查记录](docs/plans/2026-12-14-monterey-loopback-no-transcript.md)。用户复测确认最初飞书使用「与系统一致」，没有输出到 BlackHole；改为多输出设备后独立输入电平恢复。无需为此修改采集代码；mic 门控和完整字幕验收继续按 T49 执行。

- [x] **T55 · Monterey 主 App 麦克风授权与准备检查**（2026-12-14 完成）：见 [T49 计划](docs/plans/2026-12-13-macos-monterey-support.md)。由主 App 内加载的 AVFoundation 兼容库主动申请与查询麦克风权限；准备向导显示未请求/等待/拒绝/已授权，缺少授权禁止采集；兼容修订号升为 r2；40 项兼容版、204 项 GUI、62 项 recorder 测试和三模块 ruff/pyright 通过。
- [x] **T56 · 构建并更新 VM 的 Monterey r2**（2026-12-14 完成）：306 项测试、三模块 ruff/pyright、116 个原生文件扫描及冻结包检查通过；r2 已通过临时 HTTP 服务安装至 UTM 12.6.1，旧 App 已备份，配置/凭据校验保持一致，正常启动保留登录。VM 原生麦克风查询正确返回尚未请求；用户点击允许后，已从 VM 实际向导确认屏幕录制、辅助功能、麦克风全部显示已授权。真实音频与飞书路由仍按 T49 单独验收。

- [x] **T54 · Monterey VM 安装与启动验收记录**（2026-12-14 完成）：已在 UTM macOS 12.6.1（21G217，arm64）安装 T53 实际 zip 至 `/Applications/MeetingAdvisorMonterey.app`，SHA-256、深度严格签名检查及冻结包冒烟通过，正常启动显示登录窗口；Qt/PortAudio/helper/16 kHz 重采样可运行，原缺失符号错误未再出现。登录与真实会议采集仍单独验收。见 [T49 实施计划](docs/plans/2026-12-13-macos-monterey-support.md)。

- [x] **T51 · Monterey 原生兼容 helper**（2026-12-14 完成）：见 [T49 实施计划](docs/plans/2026-12-13-macos-monterey-support.md)。构建时组合共享静音算法和旧窗口截图适配，新增 Core Audio 设备/子设备/默认路由及权限诊断，现有 helper 源码不变。两个二进制 `minos 12.3`；原生判断/图标样例及源码变化守卫等 3 项测试、ruff、pyright 通过，设备 JSON 本机检查通过；目标系统真实会议识别待验收。
- [x] **T52 · Monterey 采集后端与独立客户端入口**（2026-12-14 完成）：见 [T49 实施计划](docs/plans/2026-12-13-macos-monterey-support.md)。新增高质量流式重采样、显式 gap/设备恢复、路由与权限检查、准备向导、独立配置/自启、手动兼容包更新和服务端最低版本门控。通过现有注入接口复用 GUI 与上传协议，`gui`/`recorder` 源码未改。兼容版 27 项测试（含双源真实 WS 协议上传/静音/收尾）、GUI 204 项和 recorder 62 项回归，以及三模块 ruff/pyright 通过；真实飞书音频与 VM 行为待验收。
- [x] **T53 · Monterey 独立构建与本地安装包**（2026-12-14 完成）：见 [T49 实施计划](docs/plans/2026-12-13-macos-monterey-support.md)。新增依赖锁、独立构建/检查脚本、Mach-O 扫描（包含本次 VM 缺失符号强依赖守卫）、冻结包冒烟与安装说明。已构建 `monterey/dist/MeetingAdvisorMonterey.app` 和 `MeetingAdvisorMonterey-macos-arm64-v0.1.10-r1.zip`，115 个原生文件架构/最低系统/依赖检查、稳定自签名及实际冻结包冒烟通过；34 项兼容版、204 项 GUI、62 项 recorder 测试和三模块 ruff/pyright 通过。VM 与真实会议验收仍待进行，T49 不标记完成。

- [x] **T50 · 建立 Monterey 兼容版目录与隔离边界**（2026-12-14 完成）：在当前 trunk 下新增 [`monterey/`](monterey/README.md)，记录独立构建环境、兼容后端、产物与更新分发的边界，并同步 T49 计划。仅建立目录和文档，尚未实现兼容构建或采集功能；现有正式版依赖、实现与发布流程未改。

- [ ] **T49 · 支持 macOS 12 Monterey 采集**：见 [方案](docs/plans/2026-12-13-macos-monterey-support.md)。T50–T53 已在当前 trunk 的 `monterey/` 内完成兼容版代码、本地构建和本机检查；复用现有业务逻辑，现有正式版源码与发布路径未改。T54 已通过 UTM 12.6.1 的实际包安装与启动。VM 已完成登录、会话发现，用户确认 loopback 和 mic 均正常（详见 T57/T58）。剩余验收：Monterey 真机验证，以及静音切换、设备切换与休眠恢复等场景；通过后再标记产品支持完成。

- [x] **T48 · 将 macOS 辅助功能权限列为必需**（2026-12-13 完成）：文档不再把辅助功能描述为可选；`recorder/README.md` 与 `gui/README.md` 将麦克风、屏幕与系统录制、辅助功能并列为必需授权，并说明辅助功能用于读取飞书麦克风按钮、图标识别为控件不可用时的兜底。本轮仅更新文档，无代码变更。

- [x] **T47 · 修复 macOS 因旧包 quarantine 属性导致自动更新永远失败**（2026-12-10 完成）：见 [根因与实现](docs/plans/2026-12-10-macos-quarantine-update.md)。`MacInstaller._locate_app()` 曾因旧 `.app` 带 `com.apple.quarantine`（浏览器下载残留）直接抛 `ManualUpdateRequired`，导致下载校验通过却永远装不上。删除该判断与 `_has_quarantine`/`runner`；`HELPER` 在 `ditto` 解包后自动 `xattr -dr com.apple.quarantine` 兜底新包。按用户要求不改失败文案、不留手动退路、不处理存量客户端。GUI 204 项单测、ruff、pyright 通过；真机待下一版验收。

- [x] **T46 · Windows exe 图标改为与 macOS 一致的品牌图标**（2026-12-10 完成）：此前 `gui/windows/build.ps1` 未传 `--icon`，PyInstaller 嵌入默认 Python 图标（蛇+磁盘）；托盘走运行时 `assets/icon.png` 所以正常。新增 `gui/windows/make_ico.py` 从共享 `assets/icon.png` 生成 16–256 多分辨率 `.ico`，build.ps1 打包前生成并传入 `--icon`；新增 1 项 ICO 目录解析回归。GUI 204 项单测、ruff、pyright 通过；Windows 产物待下一版真机验收。

- [ ] **T45 · 单实例运行与新旧版本并存保护**：见 [实施计划](docs/plans/2026-12-10-single-instance-guard.md)。当前无任何进程级互斥，同一用户在新版本未退出旧版本时启动会同时跑两个实例：重复采集/上传同一会话、争用 `recorder/audio/<session>` 与本地产物、并发覆盖 `config.json`/凭据/开机自启、共享 `updates` 与 macOS `.bak` 竞态替换 `.app`、共用 `gui.log` 跨零点 rollover 冲突。计划按用户加 `QLocalServer` 单实例锁 + 版本握手（同版本唤起已有窗口；跨版本提示退出旧版后再启动），对存量无锁旧版本做过渡期进程扫描提示，并将配置写入改为文件锁下读改写。细节与待讨论项见计划文档。

- [x] **T44 · 修复 Windows 自动更新后启动崩溃（gui 版本元数据缺失）**（2026-12-10 完成）：见 [根因与实现](docs/plans/2026-12-10-windows-update-version-crash.md)。`gui/__init__._read_version` 在冻结包中只依赖 `importlib.metadata`，取不到 `gui-*.dist-info` 时抛 `PackageNotFoundError` 打断启动（并伴随 onefile 临时目录清理提示）。改为 pyproject → metadata → `_MEIPASS` 直扫 dist-info → 构建期烘焙 `gui._build_version` → `0.0.0` 的多级回退；两个构建脚本在 PyInstaller 前生成版本模块。新增 8 项回归；GUI 203 项单测、ruff、pyright 通过；Windows 真机待下一版产物复测。

- [x] **T43 · GUI 状态文案去掉「入会」「采集」**：状态标签改为「等待开会 / 已上线」，悬停麦克风提示改为「已开启」，错误提示改为「请回飞书重新上线」，同步测试断言；GUI 195 项单测、ruff、pyright 通过。

- [x] **T42 · 客户端下载页改指向官网**（2026-12-10 完成）：强制升级「打开下载页」的兜底地址由 GitHub Releases 改为 `http://meetingadvisor.nioint.com/#download`，README 同步。

- [x] **T40 · mic 断线续传跨仓回归**：真实 Recorder 和 Advisor 复现 mic 单源被服务端切断；验证 `resume=true`、未确认帧回放、loopback 不重连且 ACK 继续推进；沿用 T38 修复。跨仓 e2e 2 项、Recorder 62 项通过，Ruff/Pyright 通过。

- [x] **T41 · 按采集帧边界发送 Recorder `gap`**：积压时先发边界前的 PCM 再发 `gap`，续传未确认 PCM 时保留对应边界，收尾时最后发 `stream_end`。新增两项线上顺序回归；recorder 62 项、GUI 采集 9 项单测及 recorder ruff/pyright 通过。

- [x] **T38 · 修复音频续传并补齐 Windows mic 诊断**：见 [实现与验证](docs/plans/2026-12-10-windows-mic-recovery.md)。
- [ ] **T39 · Windows 真机验证 mic 采集稳定性**：用 T38 的诊断日志复测工具栏隐藏、窗口布局与设备切换，确认现场关流原因与优化效果。

- [x] **T37 · 会议录音按 session 分目录保存，不再覆盖上一场**（2026-12-09 完成）：GUI 采集此前把 `loopback.wav`/`mic.wav` 直接写到 `recorder/audio/` 根目录，每场会议覆盖上一场；改为 `recorder/audio/<session_id>/`（与 recorder CLI 一致），并补回归确认不同 session 落到不同目录。ruff、pyright、GUI 195 项单测通过，e2e 断言同步更新。

- [x] **T36 · 简化更新失败提示**（2026-12-09 完成）：检查、下载、安装准备及安装失败仅显示简短易懂的说明与下一步操作，强制更新失败也不展示底层异常；详细原因及堆栈保留在日志中。扩展既有回归验证弹窗简洁且日志保留原始错误；ruff、pyright、GUI 62 项界面与控制器单测通过。

- [x] **T35 · 更新失败分阶段提示与诊断日志**（2026-12-09 完成）：见 [实现与验证](docs/plans/2026-12-09-update-diagnostics.md)。确认旧菜单混用检查/下载/准备失败，检查异常漏日志；新增阶段文案、检查重试路由、触发来源/版本/平台/请求/耗时/校验/安装准备和提交日志及完整异常链。ruff、pyright、GUI 194 项单测通过。

- [x] **T34 · 设置面板增加默认开启的开机自动启动**（2026-12-09 完成）：见 [实现与验证](docs/plans/2026-12-09-auto-start.md)。新增默认勾选的开关，「完成」保存、「恢复默认」重新开启；macOS LaunchAgent / Windows HKCU Run 注册与移除，打包客户端启动时同步路径，保留显式关闭。ruff、pyright、GUI 190 项单测通过；系统登录启动待打包真机验收。

- [x] **T33 · 同步 NSDP 可选凭据的跨仓 E2E**（2026-12-09 完成）：按 server T41 契约仅断言缺少 Jira，移除 NSDP 提交；无 NSDP 凭据的完整 GUI 建会、采集和结束链路通过，ruff、pyright、gui 184 项及 recorder 60 项单测通过。

- [x] **T32 · 排查 Windows mic 图标黑灰闪烁**（2026-12-08 完成）：见 [排查记录](docs/plans/2026-12-08-windows-mic-flicker.md)。确认图标直接跟随采集状态；用真实检测器、采集源和 Dashboard 配合假设备，复现短暂未知导致 `open → unknown → open`、大圆保持绿色，同时麦克风流关闭重开。Windows UIA 控件读取缺失或扫描超过 2 秒是待真机确认的触发路径，截图不能排除设备异常。相关 16 项单测通过；本轮仅排查与记录。

- [x] **T31 · 修复 Linux CI 上隐藏恢复用例误失败**（2026-12-08 完成）：`test_hidden_capture_still_restores_when_app_activated` 只在 `close()` 附近 patch 非托盘平台，`_on_app_state` 在 patch 外按真实平台（Linux=generic 托盘平台）判断而不恢复，导致 `quality (gui)` 在 Ubuntu 失败、阻断 0.1.5 发版。将断言与激活调用一并纳入 patch 上下文，使用例平台无关；本地 macOS 通过。发布流程改用 `workflow_dispatch` 重跑 0.1.5。

- [x] **T30 · 未进飞书会议时状态圆圈误显示绿色**（2026-12-08 完成）：见 [实现计划](docs/plans/2026-12-08-meeting-presence-green.md)。T10 把「已连接」改为只看 loopback 上行，Windows loopback 挂常驻飞书进程、未开会也推静音帧并连通，导致绿色。改用检测器已有的 `in_meeting` 门控绿色（与麦克风状态/上行解耦，保留 T10 防误红收益），并区分「等待入会」文案；缺失该信号时回退仅看 loopback。Windows/macOS mic 的 `stats()` 带出 `in_meeting`。gui 184 tests、recorder 60 tests、ruff、pyright 通过；Windows 真机待验收。

- [x] **T29 · 托盘左键打开、右键菜单**（2026-12-08 完成）：见 [实现计划](docs/plans/2026-12-08-tray-click-semantics.md)。根因是 `setContextMenu()` 依赖平台默认行为：macOS 设菜单后左键既弹菜单又补发 `Trigger`，左右键语义与 Windows 不一致。改为不绑定平台菜单，显式按 `activated` 原因分流：左键单击/双击打开窗口、右键在光标处弹出功能菜单、中键忽略。新增 4 项回归；gui 182 tests、ruff、pyright 通过；macOS 原生点击与 Windows 真机待验收，未打包或发布。

- [x] **T28 · Windows 最小化不可用（窗口闪一下后保持原样）**（2026-12-08 完成）：见 [排查与修复计划](docs/plans/2026-12-08-windows-minimize.md)。移除 `WindowStateChange` 内撤销最小化并隐藏到托盘的逻辑，最小化改为系统原生（Windows 任务栏、macOS Dock）；应用激活不再自动恢复托盘平台隐藏的窗口，仅 macOS 关闭后由激活/Dock 恢复。gui 178 tests、ruff、pyright 通过；本机 macOS 无法复现 Windows 现象，Windows 真机待验收，未打包或发布。

- [x] **T27 · 构建并打开更新状态隔离修复的 macOS 测试 App**（2026-12-08 完成）：从 `2c4099f` 构建 arm64 App，已正常退出旧测试进程并打开 `gui/dist/macos/MeetingAdvisor.app`（本地 0.1.3，包含 T26 修复）。`MeetingAdvisor Self-Signed` 签名、`codesign --verify --deep --strict` 通过；包内确认检查/结果/下载提示不再调用连接 `set_error`，新进程已启动。zip 同目录，旧包保留于临时构建目录；未发布。

- [x] **T26 · 检查更新不影响连接圆圈**（2026-12-08 完成）：更新进度仅修改菜单文字，检查结果/失败/忙碌使用独立提示，不再读写连接错误，保留圆圈与托盘连接状态。合并重复检查并保留手动结果通知；覆盖灰/绿/红三种状态下手动/自动检查成功、失败、发现新版本及任务忙碌。gui 178 tests、ruff、pyright 通过；两端共用本修复，未重新打包或发布。

- [x] **T24 · 构建并打开关闭行为调整后的 macOS 本地测试 App**（2026-12-08 完成）：从 `2b6cd78` 实现构建 arm64 App，已放置并打开 `gui/dist/macos/MeetingAdvisor.app`（本地 0.1.3，包含 T22/T23）。`MeetingAdvisor Self-Signed` 签名、`codesign --verify --deep --strict` 通过，并从 PyInstaller 包内确认 T23 逻辑；启动进程与日志已确认。另有同目录 zip，旧本地产物保留于临时构建目录；未发布。

- [x] **T23 · 关窗保持后台运行，显式退出无需确认**（2026-12-08 完成）：见 [实现与验证](docs/plans/2026-12-08-close-to-background.md)。macOS/Windows 主窗口 × 始终隐藏并保持连接；无托盘时退回任务栏最小化。Dock/托盘「退出」与 Cmd+Q 无需确认，停止连接并最多等待 6 秒；重复退出不跳过清理，清理期间禁止新连接。gui 175 tests、ruff、pyright 通过，macOS 原生关窗/恢复/退出及两轮最小化回归通过；Windows 待真机验收。未重新打包或发布。

- [x] **T22 · 主窗口缩窄为固定正方形**（2026-12-08 完成）：主窗口外框（含标题栏）固定为 240×240 逻辑像素，按原生边框计算客户区（macOS 为 240×208）；原生截图确认完整标题及正方形外观，两轮最小化/恢复正常。gui 169 tests、ruff、pyright 通过；已重建、验证自签名并打开 `gui/dist/macos/MeetingAdvisor.app`（本地版本 0.1.3，包含本调整，未发布）。

- [x] **T1 · 从 meetingadvisor 迁入 gui/recorder/assets 并独立建仓**（2026-12-05）：用 `git filter-repo` 过滤历史，保留 `gui/`、`recorder/`、`assets/` 与 GUI workflows；版本从 `0.1.0` 重新开始；`latest.json` 移除 `min_supported`（强制升级改由 server 配置）。
- [x] **T2 · 配置新仓发布前置**（2026-12-05 完成）：三个 macOS 签名 secrets 已配置；仓库为 public；证书为未信任自签名 `MeetingAdvisor Self-Signed`，`build.sh` 改为按 codesigning policy 匹配并接受未信任身份；`GUI release` 已成功。
- [x] **T3 · 发布 gui-v0.1.0**（2026-12-05 完成）：`gui-v0.1.0` 已发布，包含 macOS/Windows 产物与 `latest.json`（不含 `min_supported`）；macOS 签名 `MeetingAdvisor Self-Signed`，`codesign --verify --deep --strict` 通过；旧仓 `gui-v0.1.x` release/tag 与 gui workflow 已删除。
- [x] **T4 · 强制升级弹窗无法退出客户端**（2026-12-05 完成）：根因是 `ForcedDialog.closeEvent` 无条件 ignore，阻塞了 `QApplication.quit()`；现在退出/窗口关闭按钮都会先关闭弹窗再退出，Cmd-Q（QEvent.Quit）也会清理弹窗。补了 dialogs/app smoke 回归测试；gui 149 tests 通过，ruff/pyright 通过。
- [x] **T5 · 发布 gui-v0.1.1**（2026-12-07 完成）：`gui/pyproject.toml` 0.1.1，`GUI release` 成功；`gui-v0.1.1` 含 macOS/Windows 产物与 `latest.json`；macOS SHA256 匹配、`codesign --verify --deep --strict` 通过；包含 T4 退出修复。
- [x] **T6 · 沉淀客户端发版流程**（2026-12-07 完成）：新增 `.agents/skills/release/SKILL.md`，覆盖版本 bump、`GUI release` 触发/观察、产物与 `latest.json`/macOS 签名验证，以及签名证书和版本倒挂的排错。
- [x] **T7 · 在 `AGENTS.md` 补充项目 skills 加载说明**（2026-12-07 完成）：新增“技能（Skills）”一节，说明 `.agents/skills/<name>/SKILL.md` 的加载方式，并登记现有 `release` skill。
- [x] **T8 · Windows 关窗不再拒绝，改为干净停止采集并退出**（2026-12-07 完成）：平台策略 `close_while_capturing()` 在 Windows 由 `'block'` 改为 `'quit'`；`MainWindow.closeEvent` 采集中收到关闭时隐藏窗口并复用 `_begin_clean_quit()`（先 `do_stop_capture`，有界等待 `_quit_timer` 后退出），不再把提示写到隐藏 label；macOS/generic 仍保持隐藏继续采集。更新 platforms/app smoke 测试与 DESIGN/README/windows README；gui 150 tests、ruff、pyright 通过。
- [x] **T9 · 托盘图标不可靠导致最小化“消失”**（2026-12-07 完成）：`TrayIcon` 不再在构造时一次性锁存 `isSystemTrayAvailable()`，新增 `ensure_visible()` 动态检查并在图标未显示时重试（5s 定时器，显示成功后停止）；`changeEvent` 仅在托盘确实可用时最小化收进托盘，否则回退为原生最小化到任务栏。首次提示在 Windows 补充“图标可能在右下角 `^` 溢出区”。补 tray/app smoke 回归测试；gui 151 tests、ruff、pyright 通过。
- [x] **T10 · 会话在正常上传却显示红色**（2026-12-07 完成）：状态判定改为以 loopback 上行作为“已连接”的唯一依据，mic 降为辅助源（其断连/状态未知不再打红）；采集中 loopback 正常时忽略 advisor `/gui/sessions` 轮询抖动与残留 error，不再覆盖成“服务暂时不可达/红色”；健康 stats 到达时清空残留 error。补 offline/stale-error/mic 断连回归测试；gui 153 tests、ruff、pyright 通过。
- [x] **T11 · 发布 gui-v0.1.2**（2026-12-07 完成）：`gui/pyproject.toml` 0.1.2，`GUI release` 成功；`gui-v0.1.2` 含 macOS/Windows 产物与 `latest.json`（不含 `min_supported`）；macOS SHA256 匹配、`codesign --verify --deep --strict` 通过；包含 T8-T10 的关窗/托盘/状态修复。
- [x] **T12 · 修复自动更新下载完成后误报平台不支持**（2026-12-08 完成）：根因是 `Updater` 未创建默认平台安装器，macOS/Windows 下载完成后均报错；现在按平台延迟创建并复用同一安装器完成 prepare/commit。新增默认安装器复用及自定义安装器回归测试，确认修复前可复现原报错；gui 155 tests、ruff、pyright（显式指定项目 `.venv` Python）通过。旧客户端需手动覆盖安装修复版一次。
- [x] **T13 · 构建并打开 macOS 自动更新测试 App**（2026-12-08 完成）：从 `fc00c9b` 建立 `/private/tmp/meetingadvisor-update-test.MfmrZV` worktree，仅在测试副本中设为 `0.1.1` 后构建 arm64 App；使用 `MeetingAdvisor Self-Signed` 签名，`codesign --verify --deep --strict` 通过，包内 metadata 确认为 `0.1.1`。已打开 `gui/dist/macos/MeetingAdvisor.app`，自动更新由用户手动执行；正式版本号未改。
- [x] **T14 · 排查 macOS 升级后反复弹 Keychain 密码框**（2026-12-08 完成）：见 [排查记录](docs/plans/2026-12-08-macos-keychain-prompts.md)。两包签名身份及 DR 相同，但本机 Keychain partition 按构建 `cdhash` 授权，已确认「始终允许」分别记录了两包哈希；普通设置也存入独立密码条目，启动至少访问四项并重复读取，放大了提示次数。已记录配置拆分/缓存及 Developer ID 签名方向；本任务仅排查，未改实现或本机 ACL。
- [x] **T15 · macOS 改用本地文件保存配置与设备凭据，升级不再触发 Keychain 授权**（2026-12-08 完成）：见 [实现计划与验证](docs/plans/2026-12-08-macos-file-config.md)；macOS 使用 Application Support 下分离的配置/凭据 JSON，目录 `700`、文件 `600`，缓存读取、同步及原子写入，不读取或清理旧 Keychain。首次需重新飞书登录并配置，后续启动复用文件；Windows 保留原存储。新增 9 项回归，gui 164 tests、ruff、pyright 通过；已同步 README/DESIGN，未发版或执行打包升级验收。
- [x] **T16 · 自动连接默认勾选**（2026-12-08 完成）：未保存过开关时默认开启，保留用户显式关闭的选择；设置面板、主页和控制器统一使用默认值。增加缺省开关实际自动连接回归，gui 165 tests、ruff、pyright 通过。
- [x] **T17 · 设置面板增加「恢复默认」按钮**（2026-12-08 完成）：增加四字按钮「恢复默认」，恢复默认服务器和默认开启的自动连接，按「完成」保存；同服务器保留登录、换服务器重新登录，采集中禁用该按钮。新增表单恢复/保存和换址重登录回归；gui 167 tests、ruff、pyright 通过，并检查了 360×260 设置面板渲染。
- [x] **T18 · 修复 macOS 最小化回弹与状态圆圈暂时消失**（2026-12-08 完成）：见 [排查、实现与验证](docs/plans/2026-12-08-macos-minimize.md)。原生 Cocoa 窗口复现最小化回弹；macOS 改为系统原生 Dock 最小化，不再在状态事件内撤销最小化并隐藏。修复后两轮最小化/恢复状态正确，系统窗口截图确认圆圈可见；保留 Windows 托盘策略与采集中关窗隐藏恢复。gui 169 tests、ruff、pyright 通过；未重新打包。
- [x] **T19 · 主窗口加宽并固定大小**（2026-12-08 完成）：主窗口统一固定为 320×220（逻辑像素），登录/状态页不再切换尺寸，禁止手动调整；登录状态文案允许换行。macOS 原生窗口截图确认标题栏完整显示「会参谋」，登录、状态页及调整尺寸尝试均保持固定大小；回归覆盖页面切换、窗口恢复与退出登录。gui 169 tests、ruff、pyright 通过；未重新打包。
- [x] **T20 · 构建并打开最新 macOS 本地测试 App**（2026-12-08 完成）：从 `d4ae80c` 的实现构建 `gui/dist/macos/MeetingAdvisor.app`，包含 T12-T19 全部修改；包内版本为构建时的 `0.1.2`。`MeetingAdvisor Self-Signed` 签名、`codesign --verify --deep --strict` 通过；已打开并从启动日志确认运行。另有本地 zip 产物。本任务未执行发版；构建期间其他工作已提交 T21 的 0.1.3 版本变更，未混入本地包。
- [x] **T21 · 发布 gui-v0.1.3**（2026-12-08 完成）：`gui/pyproject.toml` 0.1.3，`GUI release` 成功；`gui-v0.1.3` 含 macOS/Windows 产物与 `latest.json`（不含 `min_supported`）；macOS SHA256 匹配、`codesign --verify --deep --strict` 通过；包含 T12-T19 的更新安装器、文件凭据、默认自动连接、恢复默认、原生最小化、固定窗口等修复。
- [x] **T25 · 正式化客户端发版流程**（2026-12-08 完成）：见 [计划](docs/plans/2026-12-08-formal-release-process.md)。`release` skill 增加相对上一 `gui-v*` tag 的版本校验、`release-notes/gui-vX.Y.Z.md` 生成与确认、`recorder`+`gui` 全量测试门槛、tag/notes 校验，且发版不再写 `TODO.md`；`GUI release` 新增 `quality` job（ruff/pyright/unittest，失败不出包），release body 改由 `--notes-file` 读取仓库内版本说明；新增 `release-notes/TEMPLATE.md`。文档/工作流变更，YAML 结构校验通过。
