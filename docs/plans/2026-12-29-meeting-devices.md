# T106 · 单电脑绑定与手机参会过滤（客户端）

需求来源：[服务端 PRD · CLIENT.md](https://github.com/isaachan/meetingadvisor/blob/main/docs/plans/meeting-devices/CLIENT.md)（T74）、[六个场景](https://github.com/isaachan/meetingadvisor/blob/main/docs/plans/meeting-devices/README.md)、[启动回放验证](https://github.com/isaachan/meetingadvisor/blob/main/docs/plans/meeting-devices/VALIDATION.md)。目标契约：CONTRACT_ADVISOR_API **v2.29**。

## 前置与边界

- 服务端先按 v2.29 契约落地登录换机、`/gui/presence`、`/gui/sessions` 的 `vc_meeting_id` 与本机状态门禁；客户端按正式接口与错误码实现，不猜测、不自行扩展，不保留旧版兼容路径。
- 存量客户端强制升级：服务端通过 `X-Client-Version` + `min_supported` 返回 426 `upgrade_required`，客户端沿用现有强制升级终态。发布前服务端确认 `GUI_MIN_SUPPORTED` 指向本次统一版本。
- 三包（Windows、标准 macOS 15+、Monterey 12.3–12.x）同一提交、同一 GUI 版本发布；Monterey 继续复用 GUI 业务逻辑，不开启标准版自动更新。
- 本机日志关联字段只用于本机判定，不上传原始日志、RID/UID；上报仅 `state` 与 `meeting_id`。

## 任务拆分

### T106.1 登录设备名与换机绑定

涉及：`gui/src/gui/api.py`、`gui/src/gui/login.py`、`gui/src/gui/app.py`、`gui/src/gui/ui/pages.py`（或新增对话框）、`gui/tests/`。

- `POST /gui/login/start` 请求体带 `{"device_name": "..."}`：取本机 hostname（`socket.gethostname()` / `platform.node()`），去空白后截断到 1–64 字符，空或非法时使用可读兜底名（如「电脑」）；每次登录开始时实时计算，不要求持久化。
- `login_poll` 解析 `status=binding_conflict` 与 `bound_device {"name", "bound_at"}`：保留当前 `device_code` 与流状态，不写入新 token、不改本地绑定。
- 新增 `POST /gui/login/replace`，请求体 `{"device_code": "dc-…"}`；成功返回与首次登录相同的 `completed + device_token + user`，客户端走同一完成路径（保存 token、清空 flow、进入 listing）。
- 登录 UI 在 `binding_conflict` 时展示旧机名称（`name` 为空/缺失显示「另一台电脑」），提供「移除旧电脑并绑定本机」与「取消」：
  - 确认：调用 replace；网络/5xx 失败保留原界面与旧绑定，允许重试确认，不丢 `device_code`；
  - 取消：停止轮询即可（服务端绑定不变，`device_code` 自然过期），页面保留重新获取登录链接的入口。
- 旧机/已撤销 token：任何接口（sessions / notifications / presence）收到 401 `bad_token` 均停止采集与所有重试、清除本地 token/通知游标、停止本机状态上报并回到登录页；`logout` 清 token 并停止上报。关闭客户端不解绑。
- 回归：start 请求体与设备名兜底/截断；poll 正常绑定与冲突解析；replace 成功/失败重试/取消后轮询停止；旧机 401 立即停采停报回登录；426 强制升级；logout 停止上报。

### T106.2 本机 ByteView 会议状态检测（日志解析与启动回放）

涉及：新增纯逻辑模块（建议 `gui/src/gui/local_meeting.py` 或 `gui/src/gui/byteview_log.py`，Qt 无关、可单测）、`gui/src/gui/platforms/*.py`、`gui/src/gui/auto_online.py`（替换/扩展 `LocalMeetingPresence`）、`gui/src/gui/app.py`、`gui/tests/`、`monterey/src/monterey_client/app.py`（注入）。

- 日志定位（`platforms` 新增按平台解析的 ByteView 日志根目录）：
  - macOS：`~/Library/Application Support/LarkShell/sdk_storage/log/native-pc-sdk`（`rtc-sdk/<YYYY-MM-DD>_??????_rtclog.log` 与 `byteview-PCSDK-FALCON_<date>.log`）；标准 macOS 与 Monterey 共用。
  - Windows：实现正式飞书客户端的对应路径定位；路径、跨日、异常退出、日志断档需用实机/夹具验证。找不到、读不到或格式不符一律 `unknown`。
- 两层解析与判定（按 VALIDATION 已验证算法）：
  - `rtc-sdk` 层：按事件时间合并同日全部轮转文件（不能只看最后一个文件）；仅 `OnSignalingJoinRoomAck` 且 `ack.code=200` 记为加入，按房间、RTC 用户、RTC 会话标识与 `LeaveRoom` 配对，按周期区分同场重入；重复/缺字段/不完整行分别计数并保持 `unknown`；
  - FALCON 层：`JoinRoom` 与 `join_confirmed` 配对、离会标记、`state_change`、未解析事件；未配对成功、失效事件不视为在会；
  - 仅当 SDK 有唯一未关闭周期、FALCON 当前状态为 joined、两层房间与 RTC 用户一致、成功时间差不超过 1 秒时输出 `joined`（`meeting_id` = 房间 ID = 云端 VC 实例 ID，保持十进制字符串，禁止转整数）；无活动周期且 FALCON 明确 left 输出 `left`；冲突、多个候选、证据不足、正在加入、文件缺失/不完整/断档、进程异常等输出 `unknown`；
  - 旧周期迟到的 leave 不得清除新周期；离开当前周期后立即清空候选；同场重入生成新周期。窗口标题、可见性、旧的最后一次入会均不得单独恢复在会。
- 启动回放与持续观察：
  - 后台线程/独立 watcher 运行，不阻塞 Qt 主线程；客户端启动/登录后不依赖已有 advisor session，先回放已有完整事件，再尾部追加读取启动期间新增记录；
  - 首次得到候选后先不发布：继续读取并在约 3 秒（可配置）后复核；期间检测到明确离会立即输出 `left` 并停采，无需等待；
  - 持续检查文件轮转/截断/跨日/日志断档；发现断档或进程异常重置为 `unknown` 并重新核验；关闭/登出/401 时停止 watcher；
  - 状态变化通过回调/信号通知 Controller（用于停采与上报）；保留原因码供本地提示与诊断日志，不记录原始日志内容/标识。
- 移除/替换旧的「静音检测器在会信号」作为自动上线与采集门禁来源；静音检测器仅继续服务于录音门控，不参与会议身份与选场。Monterey 注入同一日志检测器（不依赖其独立原生 helper 判定是否在会）。
- 回归：轮转合并、多文件、跨日、截断/不完整行、重复/未配对事件、两层冲突与 1 秒阈值、仅 SDK/仅 FALCON 更新、明确离会、同场重入新周期与旧 leave 隔离、启动回放 3 秒复核、明确离会立即停、断档重核、Windows 路径解析、无日志/格式不符一律 `unknown`。

### T106.3 `POST /gui/presence` 上报与重试

涉及：`gui/src/gui/api.py`、新增发送器（建议 `gui/src/gui/presence.py`，与 Qt 解耦、可注入时钟与客户端）、`gui/src/gui/app.py`、`gui/tests/`。

- `GuiApiClient.presence(device_token, state, meeting_id)`：Bearer `dt-…` + `X-Client-Version: X.Y.Z`；请求体严格为 `{"state": "joined|left|unknown", "meeting_id": "..."|null}`；`joined` 时 `meeting_id` 仅数字 1–64 位字符串，`left`/`unknown` 为 `null`。
- 发送器规则：
  - 登录成功且有 token 后启动；状态变化立即发送；运行期间每 5 秒重发当前状态；按顺序串行发送最新状态（单请求在途，合并中间态，不重放离线积压）；
  - 失败按退避重试（区分网络/5xx、400 `bad_message`、401 `bad_token`、426 `upgrade_required`）；遇到 401 走回登录页、426 走强制升级，二者停止发送与本地采集；
  - 本地采集门禁不被发送重试阻塞：记录最近一次被服务端接受的状态/时间；拿不到有效上报（发送失败/未确认/状态过期）时保持停采/待机，等待下次成功刷新；
  - 注销、退出、回登录页时停止发送；不因关闭主窗口停止（后台驻留仍按 5 秒心跳）。
- 回归：序列化与字段校验（含超长/非数字/整数化防护）、变化立即发、5 秒心跳、单在途串行与状态合并、失败退避与恢复、无离线积压、401/426/400 处理、发送失败时采集保持停止直到刷新成功、停止条件与后台驻留心跳。

### T106.4 会话门禁、自动上线与本地提示

涉及：`gui/src/gui/sessions.py`、`gui/src/gui/app.py`、`gui/src/gui/auto_online.py`、`gui/src/gui/ui/*`、`gui/tests/`。

- `normalize_sessions` 解析每场会话的 `vc_meeting_id`（字符串保留全部数位；缺失/非法时不放行）；`recorder_command_args` 仍按契约白名单校验。
- 采集门禁双保险：
  - 服务端仅在 `running` 且当前绑定设备 presence 新鲜、`state=joined`、`meeting_id == vc_meeting_id` 时返回 `recorder_command_args`，否则 `null` 即停采；
  - 客户端本地同时要求：本机状态 `joined`、本机 `meeting_id` 匹配会话 `vc_meeting_id`、最近 successful presence 上报有效且未过期；任一不满足（本地 `unknown`/`left`、上报失败、日志断档）立即停止采集，不能因响应里有参数而放行；
  - 本机状态或 presence 变化不等下一次会话轮询，立即触发停采/门禁复查。
- 自动会话：仅在自动连接偏好启用、本机确认在目标会议且唯一 `running` 时退避自动重连；`paused`/`draining` 停传；手动会话保留一次自动尝试规则并同样受本机门禁约束。服务端电脑离会按暂停处理，同场重入可复用未结束会话。
- 首次自动连接保留本地「已自动上线《会议名》」提示；未能恢复本机候选（无日志/冲突/格式不识别/日志断档）时明确提示原因，不得用云端唯一候选补齐，不自动上线、不占位、不写自动上线历史。
- 回归：`vc_meeting_id` 解析与门禁匹配/不匹配、本地 unknown/left/发送失败立即停采、auto 会话条件与退避/暂停/多会话、手动会话规则保持、提示仅在首次自动连接出现、无本机候选时明确提示且不自动采集。

### T106.5 验收、文档与发版准备

- 更新 `CONTRACT.md` 目标版本到 v2.29 并记录 §8 新增内容；更新 `README.md`、`gui/DESIGN.md`、`gui/README.md`、`monterey/README.md`、`recorder/README.md`（如需）、`release-notes/gui-vX.Y.Z.md`。
- 自动化门槛：`recorder`、`gui`、`monterey` 单测 + 三模块 `ruff`/`pyright`，原生 helper 编译/检查（如涉及）；覆盖 CLIENT §5 的全部本地回归。
- 联调验收（服务端 v2.29）：
  - 覆盖 README 六个场景与 CLIENT §5 八项：仅手机入会无自动上线/无占位/无历史；先入会后启动恢复本机候选并上报 VC 实例 ID；离会后启动无候选；同场重入新周期且 presence 指向同一 ID；手机 X + 电脑 Y 只核验 Y；换机确认后旧机立即停采停重试、取消/失败保留旧绑定；两端同会电脑退出立即停采、手机不能维持/恢复；旧版本 426 引导升级、`left`/`unknown`/15 秒失联均停采。
  - 发布门禁补齐：Windows 日志路径、跨日、异常退出、日志断档回放验证；Monterey 本机日志对照；所有房间/周期本机标识到云端 VC 实例 ID 映射核对；手机 X/电脑 Y 双端双场实测。
- 发版：服务端确认 `GUI_MIN_SUPPORTED` 指向新版本；三包从同一提交同步构建、签名、检查后发布，`latest.json` 不含 `min_supported`；已发布批次不修改。

## 验收清单（摘要）

- [ ] 登录带设备名、冲突弹窗旧机名兜底、换机确认/取消/失败重试、401 立即停采停报回登录。
- [ ] 两层日志解析与启动回放：轮转合并、1 秒层间校验、明确离会立即停、3 秒复核、同场重入新周期、断档/异常按 unknown。
- [ ] presence 字段严格校验、变化即发、5 秒心跳、串行无积压、退避重试与 401/426/400 处理。
- [ ] sessions `vc_meeting_id` 门禁 + 本地状态/上报门禁，`unknown`/`left`/失联 15 秒停采，手机状态不能维持服务。
- [ ] Windows 与 macOS 正式包同版本验证；Monterey 复用同一逻辑并通过独立包验收；强制升级链路生效。
