# 客户端目标契约

契约的唯一权威在 server 仓
[isaachan/meetingadvisor/docs/contracts](https://github.com/isaachan/meetingadvisor/tree/main/docs/contracts)；
本文件只声明客户端当前实现的目标版本。契约变更以 server 仓 bump 为准。

| 契约 | 目标版本 | 内容 |
|---|---|---|
| [CONTRACT_ADVISOR_API](https://github.com/isaachan/meetingadvisor/blob/main/docs/contracts/CONTRACT_ADVISOR_API.md) | v2.29 | §8 GUI 面与 §14 自动上线：单电脑绑定（登录 `device_name`、`binding_conflict`、`/gui/login/replace`）、`POST /gui/presence`、会话 `vc_meeting_id` 与本机在会门禁；会话 activation、自动会话本机确认目标会议时退避重连与提示；waiting 禁止采集；§8.5 版本门 `X-Client-Version` → 426；§8.7 桌面通知流 `GET /gui/notifications`（additive，404 静默禁用） |
| [CONTRACT_AUTH](https://github.com/isaachan/meetingadvisor/blob/main/docs/contracts/CONTRACT_AUTH.md) | v1.2+ | 发现式登录 `intent:"gui:login"` 与 `GET /authorize/status` |
| [CONTRACT_RECORDER_STREAM](https://github.com/isaachan/meetingadvisor/blob/main/docs/contracts/CONTRACT_RECORDER_STREAM.md) | v1.2 | WS ingest、流令牌、序列/续传/`stream_end` |

## 客户端约定

- 所有 `/gui/*` 请求携带 `X-Client-Version: <gui 版本>`；收到 426 `upgrade_required`
  进入强制升级终态，不清理 device_token。
- 强制升级的唯一权威是服务端 426；`latest.json` 的 `version` 仅用于推荐升级。
- `recorder_command_args` 白名单见 CONTRACT_RECORDER_STREAM 附录 A；客户端不得自行扩展。
- 同一飞书账号只绑定一台电脑；绑定冲突需用户确认换机，取消/失败保留旧绑定；旧设备或撤销凭据返回 401 `bad_token` 时立即停采、停报并回登录。
- 客户端只在本机 ByteView 日志唯一确认目标会议并向服务端上报 `joined` 且收到成功确认后采集；`left`/`unknown`、上报失败或超过 15 秒未刷新立即停采。原始日志与本机 RID/UID 不上传。
- ingest（`ws://<host>:8400/ingest`）不设客户端版本门，进行中的采集不因版本门中断。
