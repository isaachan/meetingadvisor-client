# T45 · 单实例运行与新旧版本并存保护

## 背景

当前客户端没有任何进程级互斥（全仓无 `QLocalServer` / 锁文件）。同一用户在未退出旧版本的情况下启动新版本时，会同时运行两个完整实例，它们共享同一套按用户路径，产生以下问题：

- **重复采集/上传**：两个实例都按 `auto_connect` 轮询到同一个 `running` 会话并自动开录（`gui/src/gui/app.py:207-212`），用相同的 `session_id`/`event`/`url`/`token` 建两条 ingest 连接（`recorder/src/recorder/uplink.py`）。服务端要么当两条流导致转写重复/串音，要么以 `bad_binding`/`stale_sequence` 拒绝，其中一方反复重连失败。
- **本地留存被破坏**：两边都 `wave.open(..., 'wb')` 打开 `recorder/audio/<session>/loopback.wav`、`mic.wav`（`recorder/src/recorder/audio/session.py:81`），后开者截断前者，两个 fd 各写各的偏移，`events.jsonl` 混合追加。
- **配置/凭据互相覆盖**：`FileConfigStore` 启动时整文件读入、写入时整文件覆盖（`gui/src/gui/config.py:97`），并发写是 last-writer-wins；旧版本还会把新版本新增的配置键整段删掉。`device_token` 共享，登出/重新登录在两个进程间抖动。
- **更新安装竞态**：两个实例共享 `updates/<name>.part` 与 macOS 的 `MeetingAdvisor.app.bak` / 解压目标（`gui/src/gui/platforms/macos.py:71-86`）；且 helper 只等待发起更新的那个 pid，可能在另一个实例仍从同一 bundle 运行时替换/删除 `.app`，导致旧实例后续惰性 import 失败。
- **开机自启被改坏**：两个实例启动都执行 `autostart.set_enabled`（`gui/src/gui/app.py:1015`），最终指向最后启动的路径；若新版本从 Downloads/Translocated 打开，登录项会指向临时位置。
- **日志相互干扰**：共用 `gui.log` 且都用 `TimedRotatingFileHandler`（`gui/src/gui/logging_setup.py:93`），跨零点 rollover 竞态，日志被劈开或轮转失败。

目标：同一用户同一时刻只允许一个会参谋 GUI 实例运行；跨版本启动时显式处理旧实例，绝不并发采集、并发改 bundle、并发覆盖配置。

## 方案

纯客户端行为，不改 server 契约（`CONTRACT.md` 不变），不新增发布物。

### 1. 按用户的单实例守卫（`gui/src/gui/instance.py`）

新增 `SingleInstance`，基于 Qt `QLocalServer` / `QLocalSocket`，在 `run()` 创建 `QApplication` 之后、构造 `Controller` 和写自启项之前执行。

- 通道名按用户隔离：macOS 用 `~/Library/Application Support/gui/instance.sock` 显式路径（目录已是 `0700`）；Windows 用带用户名/会话的命名管道名。
- 获取流程：
  1. 先尝试 `QLocalSocket` 连接现有实例；
  2. 连不上（无实例或残留 socket）则在文件锁下 `QLocalServer.removeServer()` 后 `listen()`；
  3. `listen` 成功即成为主实例，服务对象常驻整个进程生命周期（不能是临时变量）。
- 残留 socket：进程崩溃后 socket 文件可能残留。用一把短暂持有的 `flock`（Windows `msvcrt.locking`）串行化“尝试连接 → 清理残留 → listen”，避免两个新实例同时清理/绑定。
- 开发/CI/e2e 逃生口：`GUI_ALLOW_MULTI_INSTANCE=1` 时跳过守卫，保持本地多开与测试能力。

### 2. 控制协议与版本握手

连接后交换行分隔 JSON：

- 客户端 → 主实例：`{"type":"hello","version":"X.Y.Z","pid":N}`
- 主实例 → 客户端：`{"type":"state","version":"...","pid":N,"capturing":bool}`
- 客户端 → 主实例：`{"type":"request","action":"activate"|"quit"}`，主实例回 `{"type":"ok"}`

按握手结果分流：

- **同版本**：发 `activate`，主实例恢复窗口（复用 `MainWindow.showNormal/activateWindow/raise_`，即现有 `_show_from_tray`），新进程退出。顺带修复 Dock/快捷方式重复启动不唤起窗口的问题。
- **跨版本（双方均为守卫版本）**：弹窗说明“检测到会参谋 X 正在运行”，两个按钮：
  - 「退出旧版本并继续」→ 发 `quit`，旧实例走现有的干净退出（`_tray_quit`/`_request_quit`，会先停采集）；新进程轮询 `listen`（每 100ms、最长约 30s，配合 `processEvents` 保持界面响应），拿到锁后继续启动；
  - 「取消」→ 新进程直接退出，旧实例与采集不受影响。
- **跨版本但旧实例无守卫（存量已发布版本）**：没有 IPC 通道，进入第 3 节过渡检测。

主实例对新进来的 `quit`/`activate` 请求必须在 UI 线程执行（Qt 队列连接），并复用现有退出/恢复路径，不新增旁路。

### 3. 存量无锁旧版本的过渡检测

首次带守卫的版本无法与已发布的旧版本握手，需要一次性兜底：

- 在成为主实例前做**同用户进程扫描**（可注入、便于测试）：
  - macOS：`ps -axo pid=,command=` 过滤包含 `MeetingAdvisor.app/Contents/MacOS/` 且 `pid != self`；
  - Windows：`tasklist /FI "IMAGENAME eq MeetingAdvisor.exe" /FO CSV /NH`，排除自身 PID。
- 命中则弹窗“检测到会参谋旧版本仍在运行（PID …）。为避免重复采集，请先在托盘退出旧版本”，按钮：「重试」重新扫描、「退出」结束新进程。
- 不自动强杀旧版本（旧版可能正在采集，强杀会丢数据）。该检测是过渡期逻辑，后续版本可移除。

### 4. 配置写入改为锁下读改写（防御性）

即使有守卫，也把 `FileConfigStore.set/delete` 改成：在同一把文件锁内「重新读取目标文件 → 合并本次单键变更 → 原子替换写回」，不再用启动时的整份内存快照覆盖。这样降级运行、守卫逃生口或未来漏网的多开都不会互相删键。`get` 保持现状缓存即可（写入后刷新缓存）。

### 5. 落地顺序

1. 先落单实例守卫 + 版本握手 + 控制协议（核心，解决并发采集/更新/自启）。
2. 再落存量旧版本进程扫描过渡提示。
3. 最后落配置锁下读改写（独立、可单独回滚）。

## 实现任务

- [ ] 新增 `gui/src/gui/instance.py`：`SingleInstance`（连接/清理/listen 的文件锁串行化、常驻 server、行分隔 JSON 协议、`activate_requested`/`quit_requested` 信号）；`GUI_ALLOW_MULTI_INSTANCE` 逃生口。
- [ ] `gui/src/gui/app.py:1010` `run()`：`QApplication` 之后、`Controller`/`autostart.set_enabled` 之前接入守卫；同版本 activate-and-exit，跨版本按握手弹窗；把 server 生命周期挂到 `MainWindow`/模块级引用。
- [ ] `MainWindow`：接 `activate_requested → _show_from_tray`、`quit_requested → _tray_quit` 的队列连接；确保在 `update_required`/采集中也能正确响应（退出走干净停采）。
- [ ] 存量旧版本过渡检测：平台进程扫描模块 + 重试/退出弹窗；扫描函数可注入，测试不依赖真实进程。
- [ ] `gui/src/gui/config.py`：`FileConfigStore.set/delete` 改为文件锁下读改写；保留原子替换与权限设置。
- [ ] 日志：守卫生效后共用 `gui.log` 不再跨实例 rollover；启动日志打印实例角色（primary/secondary）与 pid，便于排查。
- [ ] 文档同步：README/DESIGN 说明单实例与跨版本启动行为；`CONTRACT.md` 不涉及。

## 测试

- 单实例核心（headless，注入 fake server/socket）：首个实例取得锁；同版本第二个实例发出 `activate` 后退出；两个同时启动只有一个成为主实例；崩溃残留 socket 可被清理后启动。
- 跨版本：新实例握手得知旧版本 → 「取消」则退出且旧实例不受影响；「退出旧版本并继续」则发出 `quit`、等待锁释放后启动；超时给出明确提示。
- 存量检测：扫描命中时阻止启动并可重试；排除自身 PID；无命中正常启动。
- 配置：两个 store 实例交替写不同键，均不丢键（模拟守卫失效场景）。
- 回归：`GUI_ALLOW_MULTI_INSTANCE=1` 下多开行为不变；现有 GUI/recorder 单测、ruff、pyright 全绿。
- 真机（macOS + Windows 打包产物）：先启动旧版并保持采集，再启动新版，验证旧版被要求退出/退出后新版正常采集、日志无 rollover 异常、自启项指向最终启动位置。

## 验收边界

- 首个带守卫版本无法阻止已运行的无锁旧版本并发采集，只能靠过渡期的进程扫描提示；彻底收敛需用户升级到带守卫版本之后。
- 不自动强杀旧版本；退出旧版本会停止其正在进行的采集，这是升级场景的预期行为，需在弹窗文案中说明。
- 不修改 server 契约、不改变 ingest 版本门、不改更新包选择逻辑。

## 待讨论

1. 跨版本默认动作：推荐“提示后在旧版有采集时默认不自动退出，需要用户确认”，而不是新版本静默接管。
2. 存量无锁旧版本的进程扫描是否值得做：做了体验更完整，但是平台相关且属过渡逻辑；不做则首个守卫版本仅对“守卫版本之间”生效。
3. 配置锁下读改写是否本轮一起做（建议一起，成本低且独立）。
4. 是否需要把日志按 pid 分文件（建议不做，守卫已消除主因）。
