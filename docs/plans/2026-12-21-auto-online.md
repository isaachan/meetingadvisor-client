# T68 · T77 自动会话客户端支持

服务端方案：[T77 PRD](https://github.com/isaachan/meetingadvisor/blob/main/docs/plans/AUTO_ONLINE.md)。目标契约 advisor v2.25。

## 任务

1. 会话解析保留 `activation=manual|auto`，旧响应默认 manual。
2. 自动会话在唯一 running、自动连接偏好启用、本机飞书在会时自动连接与重连，按 2–60 秒退避；paused/draining 停传。手动一次自动尝试规则保持。
3. 首次自动连接显示「已自动上线《会议名》」本地提示；重连不重复通知。
4. 复用本机静音检测器的在会信号，按需启动并在退出/登出时停止；Monterey 注入其独立 helper。该信号无法确认目标会议或账号，多设备仍为 T74 known issue。
5. GUI/recorder/Monterey 全部 lint、类型检查、单测及原生 helper 验证。

## 验收

- 自动会话中断后退避重连；paused 恢复 running 后可自动连接。
- 本机不在会、在会信号过期/未知、自动连接偏好关闭、多会话时不自动连接。
- 手动会话行为保持；旧版响应可用；通知每会话只出现一次。
- 标准 macOS、Windows 与 Monterey 使用同一 GUI 版本；真实会议及多设备限制另行验收，不用模拟测试代替。

## 本地验证（2026-12-21）

GUI 242、recorder 74、Monterey 41 项单测通过；三个模块 ruff/pyright、Monterey 原生 helper 编译与样例检查通过。自动连接偏好关闭时仍不自动采集；默认保持启用。真实飞书会议与目标设备验收尚未完成。
