# Windows 静音检测误判与诊断方法

## 事故记录（2026-12-23，T95）

会话：`s-ae594f0786a545aa98672807b26b0563`（NT3 OTA weekly meeting，16:02–16:44）。
现象：主持人电脑在飞书中全程静音，会议使用会议室电话；约 16:14 起字幕出现「本机」与「未识别」两路重复内容。

### 证据与时间线

1. 16:02:30 会话开始，`sources=['loopback', 'mic']`。16:02:32–16:14:39，检测器稳定输出
   `capture=muted detector=participant_row known=True muted=True`，`real_samples=0`，mic 仅发送合成静音帧。
2. 16:14:40–16:14:42，`participant_row` 间歇取不到，检测器转为 `stale` / `participant_view known=False`。
3. 16:14:44 起，日志变为
   `capture=open detector=participant_view known=True muted=False device=麦克风阵列...`。
   后续即使 16:17:15 偶尔读到 `participant_row muted=True`，下一次仍被 `participant_view` 的 `muted=False` 覆盖。
4. 根因：旧实现中 `participant_view` 是全局兜底，直接取会议窗口内第一个
   `ParticipantViewMicrophoneButton` / `ParticipantMicrophoneIcon`，没有绑定到本机。
   本机行短暂消失时，取到了其他未静音参会者的麦克风图标；去抖只看 `muted` 值连续两次一致，于是确认开麦并打开真实麦克风采集。
5. `mic.wav` 前 733 秒（约 16:14:43 前）全零，之后 RMS 持续非零，说明本机麦克风阵列录到了会议室电话外放声。
   服务端 `stt final` 中 mic 从 16:14:55 起产出 243 条，loopback 同期产出 327 条，文本高度重合，形成双份字幕。

### 修复（T95）

- 删除全局 `participant_view` 与 `small_window` 兜底；找不到本机可信控件时返回 `unknown`，按 fail-closed 关闭本机麦克风。
- `participant_view` 仅在祖先控件名称匹配本机名称时才允许使用；匹配不到一律拒绝。
- 所有匹配结果和未命中诊断写入检测 `detail`，并随 `mic state` 日志输出；等待二次确认、muted/open 状态也保留 detail。
- 检测器启动记录 `self_name`，UIA 扫描异常记录 warning。

## 日志怎么看

客户端日志搜索会话 id，再筛选 `recorder.audio.windows_mic: mic state`：

```text
mic state session=<id> source=mic capture=<muted|open|unknown|...>
detector=<floating_toolbar|participant_row|participant_view|stale|unknown|...>
known=<True|False> muted=<True|False|None> in_meeting=... device=...
age_ms=... scan_ms=... real_samples=... silence_samples=... detail=...
```

关键字段：

- `capture`：最终门控结果。`open` 表示已实际打开麦克风采集；`muted` 表示确认静音；`unknown` 表示状态不可信并关流。
- `detector` / `detail`：
  - `floating_toolbar`：`detail=icon=控件类(按钮名)`。
  - `participant_row`：`detail=row=行名; icon=控件类(按钮名)`，明确记录匹配到的本机行和图标。
  - `participant_view`：仅在绑定本机时出现，`detail=owner=本机宿主控件名; icon=控件类(按钮名)`。
  - `unknown`：`detail=未找到本机的麦克风状态控件（self=...; windows=...; self_row=...; rows=...; icons=...; uia_error=...）`，列出扫描到的候选行、候选麦克风图标和 UIA 错误。
- `real_samples` / `silence_samples`：`real_samples` 增长说明闸门打开并上传了真实麦克风数据；只有 `silence_samples` 增长说明仍在静音帧占位。
- `mic stopped ... real_samples=... silence_samples=...`：会话结束时汇总真实/静音采样数。

服务端日志按同一 session 查 `stt final: source_id=<session>:mic` 与 `:loopback` 的条数和文本；若 mic 出现真实 final 且与 loopback 重叠，即确认双路上传。音频目录下 `mic.wav` 可用于确认首次非零采样时间（可用 `wave` 读取判断）及是否录到外放声音。

## 以后出现类似问题的排查步骤

1. 让用户导出会话日志包（含 client GUI 日志、server 日志、`events.jsonl` 与 wav/jsonal）；记录现象时间窗和会议是否使用外放/会议室电话。
2. 在 GUI 日志按会话 id 搜索 `mic state`：
   - 找第一条 `capture=open` 的时间，看 `detector` 和 `detail` 是否指向 `participant_row` 或 `participant_view`，并记录匹配到的行名/图标名。
   - 对比此前是否出现 `stale`/`participant_view known=False`/`participant_row` 失效；查看 `detail` 的 `rows`、`icons` 候选，判断 UIA 当时能看到什么。
   - 检查 `real_samples` 是否从该时刻开始增长，区分「只是状态显示异常」还是「实际开了麦克风」。
3. 检查本地音频：`mic.wav` 首次非零采样时间是否对齐 `capture=open`；loopback 是否有对应内容；音频是否来自会议室外放。
4. 检查服务端 `stt final`：统计 mic 与 loopback 的 final 条数和文本重合度，确认重复字幕是否由双路产生。
5. 若再次误读他人图标：优先检查 `detail` 中的 `owner`/`row`/`icon` 和候选 `icons`；这说明本机匹配条件（`_self_name()` 与控件名称）和飞书当前 UI 结构不匹配，需要按真实控件树补充匹配规则或继续 fail-closed，不能恢复全局扫描。
6. 若出现大量 `unknown` 导致不采集：查看 `detail` 的 `self_row`、`rows`、`icons`、`uia_error` 与 `scan_ms`，区分是找不到本机行、控件树遍历报错还是扫描超时；修复时仍须保持只信任本机来源。

诊断原则：宁可不采集，也不把其他参会者的麦克风状态当作本机状态；任何放宽兜底都必须能证明匹配到本机身份。
