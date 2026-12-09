# 事故诊断 · 会议结束后会话长时间保持 running（11-25 事故同根复发，本次自愈收场）

- **日期**：2026-12-08
- **环境**：prod（10.112.238.232 / p-shbs-meeting-advisor-01，advisor 进程 PID 3678695，version 0.1.13，deployed-commit `d38bb83`，进程自 2026-12-07 起运行）
- **会话**：`s-c70b824349e94d61a06f25eec8e28517`，meeting "X"（meeting_no 125486060，日历实例 15:30 场次），owner = organizer = `ou_4aec59355011bbe1d7ec8c4c36e59230`
- **症状**：用户报告「飞书会议早就停了，客户端都关掉了，session 还一直 running」。诊断开始时（16:39）会话已 running 29 分钟，其中 loopback 音频流已消失约 20 分钟。
- **结局**：**未人工干预，自愈**。16:51:59 `idle_timeout` → draining → 0.5 秒内 `ended`（未动用 drain_deadline 强杀，`drain_diagnostics` 为空）。
- **关联**：与 `INCIDENT_2026-11-25_session-stuck-running.md` 同根（观测未绑定 + 静音帧续期 idle 兜底）。该文档 §6 的修复方案 B/C **至今未实施**，本次为 13 天内第二次发生，也是「关客户端可自愈」路径的首次实证。

## 1. 时间线（本地时间 UTC+8；advisor.log 时间戳为 UTC，正文已 +8 换算）

| 时刻 | 事件 | 证据 |
|---|---|---|
| 15:30:00 | 日历场次开始 | `meeting_instance_key` 尾段 `1796715000` |
| 16:10:45 | 会话创建（phase=running，idle_timeout_s=900） | `session created` 日志 / `sessions.created_ns` |
| 16:10:50 | mic + loopback 双源 ingest 接入（peer 10.110.184.69） | `ingest start` ×2 |
| 16:11:07–16:11:50 | 正常运转：5 条 mic final（含 1 条 `<sil>`），4 个 model job（gen 1/3/4/5，全部 `control=none reply=""`） | `stt final` / `model job start` |
| 16:11:50 | **最后一条真实人声**（mic，此后再无 final） | `text="行吧您就剩这个说到这个了"` |
| 16:11:55 | 最后一个 model job 完成（gen=5，此后**再无 LLM 调用**） | `model decision applied` |
| ~16:19:34 | **loopback 停止上行数据**（推测：会议侧音频消失） | 最后一条 loopback `ingest progress` 16:19:29，~516.9s 音频 |
| 16:20:34 | stt 报错帧：`idle_timeout, no data for 60s`（loopback） | `stt error frame` |
| 16:21:34 | 服务器 ingest idle 关闭 loopback（frames=18382）；**0.5 秒后 recorder 重连被拒** | `ingest idle timeout` / `ingest closed` / `ingest start rejected` |
| 16:12 → 16:37 | **mic 持续上传静音帧 ~25 分钟**（共 ~1560s 音频），每帧续期 `last_audio_at`，idle 截止随帧后移 | 410 条 `ingest progress`（16:12 起 12 条/分钟） |
| 16:36:22/29 | 用户两次查看 transcript（GET /admin/sessions/{id}/transcript） | `api GET ... -> 200` |
| 16:37:00 | **用户关闭客户端**：mic `stream_end` 正常关闭（frames=8737，dropped=4） | `ingest stream_end` / `ingest closed` |
| 16:36:58 后 | 无任何音频帧，idle 倒计时真正开始：截止 = 16:36:58.967 + 900s | `sessions.last_audio_at` |
| 16:51:59.349 | `idle -> draining (phase=running)` | supervisor 日志 |
| 16:51:59.851 | `drained to ended`（ended_ns=16:51:59.850） | supervisor 日志 |

## 2. 现象与证据（全部只读采集）

### 2.1 DB（`adviser.sqlite3`，mode=ro）

诊断时刻（16:39）`sessions` 行关键字段：

- `phase=running`，`generation=5`
- **`vc_meeting_id=NULL`** —— 观测从未绑定
- **`observed_at=NULL`、`owner_presence=NULL`** —— 全程无任何观测写入
- `last_audio_at` 持续刷新（与 mic 帧流同步推进，16:36:58 后冻结）
- `lease_expires_at` 持续续租 → supervisor 循环存活

`sources`：

- `loopback`：state=`live`（残留），acked_sequence=18381，last_seen 16:19:34 —— 连接 16:21:34 已被服务器关闭，但 state 直到 drain 阶段才被 `_reap_disconnected_sources` 收敛
- `mic`：state=`drained`，acked_sequence=8737，last_seen 16:37:00（客户端正常关闭）

`jobs`：4 行全部 `complete`（gen 1/3/4/5）；`outbox`：0 行（无待发回复）→ drain 无阻塞，idle 触发后 0.5 秒即 ended。

### 2.2 日志（advisor.log）

- 全会话 **0 条** `meeting observation unknown/failed/authorization unavailable` —— 观测每 15 秒（`observe_poll_s=15`）都在跑，但**全部走了无日志的静默分支**（与 11-25 §1 完全一致）
- mic 5 条 `stt final`（16:11:07–16:11:50），此后无声（静音无 VAD 段 → 无 final → 无新 caption → 不起 model job）
- loopback 0 条 `stt final`；`ingest closed` frames=18382

### 2.3 auth 侧（只读）

owner `ou_4aec5935...` 凭证 state=`ready`，scopes 含 `vc:meeting.meetingevent:read` —— token 有效。佐证观测轮询并非死在鉴权，而是死在「候选数 ≠ 1」的静默 return。

## 3. 根因（与 11-25 §2 同两层，角色对调）

### 3.1 观测链路全程哑火 → S4（确认会议结束）永远无法触发

- 推断 `list_by_no` 仍被飞书拒绝（`99991679` → 进程级 `_lookup_denied=True`，进程自 12-07 运行；**本次未实测复现，标注为推断**，依据 = 11-25 实测 + 本次零观测日志 + 全程未绑定）
- fallback `user_active_meeting` 只返回 owner **此刻在会**的会议，本会话全程未返回「恰好 1 个候选」→ `meeting_observer.py:133-134` 静默 `return`（不落库、不打日志）
- 结果：`vc_meeting_id` 自始为 NULL → 会议结束状态永远不可见 → 「用户早已停会」这件事对 advisor 完全不存在

### 3.2 idle 900s 兜底被 mic 静音帧击穿

- `_idle_expired`：`deadline = max(started_at, last_audio_at) + idle_timeout_s`，每个 ingest 二进制帧的 ack 续期 `last_audio_at`
- 真实语音 16:11:50 就停了，但 **mic 源持续上传静音帧直到 16:37 用户关客户端**（11-25 事故里是 loopback 担任这个角色，本次 loopback 16:19 就断了、由 mic 续）
- 期间截止时刻随每帧后移，900 秒规则在帧流存活期间永不满足

## 4. 为什么本次能自愈（与 11-25 的关键差异）

用户**关闭了客户端** → 帧流停止 → `last_audio_at` 冻结 → idle 倒计时真正开始 → 15 分钟后自动 ended。

判定规则（两次事故合并后的完整结论）：

| 场景 | 结局 |
|---|---|
| 会议结束 + 用户关客户端/停录 | **自愈**，代价 = 关闭后额外 running `idle_timeout_s`（900s）+ 全程无会议结束感知 |
| 会议结束 + 帧流不停（11-25） | **永生 running**，持续烧 LLM 配额 |

## 5. 附带发现（独立问题，待跟进）

1. **recorder 重连被拒**：16:21:34 服务器因 60s 无数据关闭 loopback 后，recorder 立即重连，但被拒：`ingest start rejected: code=bad_message fresh start must begin at 1`。此后 loopback 源**再未恢复**。若发生在会议中段（≥60s 远端静默即可触发服务器 idle close），会造成 loopback 永久丢失、远端音频缺失。需核对 recorder 重连时的 resume/first_sequence 行为与 CONTRACT_INGEST 的重连契约。
2. **sources.state 残留 `live`**：连接死亡后 state 不真实（详见 §2.1）。对 drain_ready 无实际影响（`_drain` 内先 reap），但误导诊断读数。
3. **观测静默分支零可观测性**（11-25 方案 C 未实施）：本次诊断依旧只能靠「DB 全 NULL + 零日志」反推，`observed_at`/错误计数等诊断字段仍不存在。

## 6. 影响评估

- **LLM 配额**：无损耗。16:11:55（gen=5）后 0 个 job —— 静音无 final → 无 fresh caption → 不起 job。与 11-25（每 ~2 分钟一轮、476 代）不同，本次是**纯僵尸 running**而非烧钱 running
- **用户体验**：会议音频 ~16:19 消失后，session 又多跑了 ~33 分钟；会话总时长 41 分钟中仅 ~2 分钟有真实内容
- **正确性**：gen 5 后无任何决策、无错误内容发出；transcript 含 1 条 `<sil>` 噪音

## 7. 修复建议

11-25 文档 §6 的方案依然适用，本次复发进一步支持排期：

- **方案 B（建议优先）**：静音不算真实音频 —— STT final `<sil>`（或 ingest 能量检测）不续期 `last_audio_at`。本次场景下 16:12 即可开始 idle 倒计时，16:27 自动结束
- **方案 C（B 的前置）**：observer 静默分支补日志与诊断字段（observed_at/错误计数）
- **新增（§5.1）**：recorder 断线重连契约核查（server 端 60s idle close 后 recorder 重连被拒，loopback 不可恢复）

## 8. 诊断操作清单（全程只读，未触碰 prod 状态）

- `sqlite3`（python，`mode=ro` URI）查询 `sessions/sources/jobs/outbox`
- grep `advisor.log`（会话 ID 维度全量日志）
- auth 凭证 JSON 只读检查
- 未执行：飞书 API 复现（list_by_no 拒绝码未实测，§3.1 已标注推断）、`POST /admin/sessions/{id}/end`（自愈，无需止血）
