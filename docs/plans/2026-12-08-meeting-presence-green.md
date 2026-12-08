# T30 · 未进飞书会议时状态圆圈误显示绿色

## 现象与根因

Windows 用户反馈：会参谋已上线、飞书没有开始会议，客户端圆圈却显示绿色；此前是「未开会=红、开会=绿」。

状态判定经历两次变化：

- `865b64d`（11-27）起，绿色要求 `mic_state in ('open','muted')` 且 loopback、mic 两条上行都连上。`mic_state` 只有在检测到「飞书会议窗口 + 麦克风控件」时才变成 open/muted（`windows_mute.py:detect_raw`，无会议窗口返回 unknown），所以未开会=红、开会=绿。
- `2c2a741`（12-02）、`3d167bc`（12-07，T10）为修「会议中麦克风抖动/状态未知被误判成连接中断」，逐步移除了 mic 相关判据，最终改为只看 loopback 上行：

```python
self.connected = (stats.get('state') == 'running' and bool(loopback.get('connected')))
```

Windows 的 `WindowsLoopbackSource.find_candidates` 匹配的是常驻的飞书主进程（不是会议窗口），未开会也会 attach 并推送静音帧，uplink 照样连通 → 圆圈变绿。T10 修复了误报红，但同时丢掉了「是否真在会议中」的信号。

## 修复方案

保留 T10 的收益（mic 上行断连、静音状态未知都不打红），补回独立的「是否在会议中」判据：

- 复用现有静音检测器已经产出的 `in_meeting`（`detect_raw` 的「找到飞书会议窗口」）。它与麦克风是否打开/静音/上行无关，不会随麦克风抖动闪红。
- mic 源的 `stats()` 在 `state`/`detail` 之外补 `in_meeting` 字段（Windows、macOS 两套 detector 都有该值）。
- GUI `update_stats`：绿色 = loopback 上行连通 **且** 检测器未明确表示「不在会议中」。当 `in_meeting` 缺失（无 mic 源/旧版 recorder）时回退到仅看 loopback，保持兼容。
- 新增文案：loopback 已连通但未入会时显示「等待入会」，区别于上行还在连的「连接中…」。

## 实现任务（一个完整提交）

- [x] `windows_mic.py` / `macos_mic.py`：所有 `_status` 分支（含初值）补 `in_meeting`，取自 `detector.get_state()['in_meeting']`。
- [x] `pages.py`：记录 `in_meeting`，绿色加门控；新增「等待入会」文案；`start_run`/`stop_run` 重置。
- [x] 回归：loopback 连通但 `in_meeting=False` 为红「等待入会」，`in_meeting=True` 转绿「已入会」；mic 状态/上行抖动在 `in_meeting=True` 时仍保持绿；`in_meeting` 缺失时回退绿。recorder 侧断言 `stats()` 带出 `in_meeting`。
- [x] 跑 recorder+gui 的 ruff/pyright/单测。

## 验收

未开局：会参谋上线、飞书未开会 → 红「等待入会」；进入飞书会议（检测到会议窗口）→ 绿「已入会」；会议中麦克风静音/抖动/上行短暂中断 → 保持绿。macOS 同样适用（其 detector 也产出 `in_meeting`）。

## 验证结果（2026-12-08）

- gui 184 tests、ruff、pyright 通过（新增「绿色需在会中」「缺失 `in_meeting` 回退」两项）。
- recorder 60 tests、ruff、pyright 通过（Windows/macOS mic 各新增 `stats()` 带出 `in_meeting` 断言）。
- Windows 真机行为待验收（本机 macOS）。
