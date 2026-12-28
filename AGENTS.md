# Repository instructions

## 流程

- 增加新功能、重构现有功能、修复bug、更新文档 都要落到 `TODO.md` 的一条 task；
- 简单的 task：在 `TODO.md` 里简单写一条；
- 复杂的 task：在 `TODO.md` 写一条 reference（指向 `docs/plans/` 下的计划文档），实现细节放到计划文档；
- 当用户说“加个 TODO”时，仅把待办加入 `TODO.md`，不得在本轮实现；
- 凡涉及代码变更，必须先划分任务；每完成一个任务，必须 commit 一次；
- 每次 commit 前运行 `ruff`、`pyright` 和对应模块的单测；文档-only commit 无需测试。

## 技能（Skills）

- 项目专用 skill 在 `.agents/skills/`，每个 skill 是 `<name>/SKILL.md`。
- 开工前先按需加载：读对应 `SKILL.md`，匹配它的 `description` 后再执行。
- 当前项目 skill：`release`（`.agents/skills/release/SKILL.md`）——发布 `gui` 客户端、触发 `GUI release`、验证产物/`latest.json`/macOS 签名时加载。
- 新增 skill 时同步更新本清单；skill 只做流程指引，不覆盖 `TODO.md` 与 commit 约定。

## 发布

- 版本号在 `gui/pyproject.toml`；`GUI release` 只能由人工 `workflow_dispatch` 触发，不得配置 push/tag/schedule 等自动触发。
- `GUI release retry` 可每小时重跑已由人工 `workflow_dispatch` 触发、且仅因 runner 未分配（`runner_id=0`、无步骤，任意作业被取消）而取消的 `GUI release`；不得自动发起新版本发布。
- `GUI release` 的 `check`、`quality`、`release` 使用 GitHub 托管 `ubuntu-latest`；Windows 包使用 `windows-latest`；仅标准 macOS 与 Monterey 两个包在本机 self-hosted runner（标签 `macos-arm64`）构建。发版前确认该 runner 在线。
- 做任何改动，交付时都必须 Windows、标准 macOS（15+）、Monterey（12.3–12.x）三个包一起发版、一起 bump 版本号；即使某个平台代码未变，也必须从同一提交重新构建，不允许单独发布或独立版本线。
- 三个包共用 `gui/pyproject.toml` 的 GUI 版本和同一个 `gui-vX.Y.Z` Release；构建、检查和签名全部通过后才发布，缺任一包则整体失败。Monterey 的 rN 仅用于本地测试构建修订，正式资产文件名使用同一 X.Y.Z。
- 正式资产固定为 `MeetingAdvisor-windows-x64-vX.Y.Z.exe`、`MeetingAdvisor-macos-arm64-vX.Y.Z.zip`、`MeetingAdvisorMonterey-macos-arm64-vX.Y.Z.zip`。清单资产键分别为 `windows-x64`、`macos-arm64`、`macos-monterey-arm64`，不得互相覆盖。
- Monterey 保持独立 App/Bundle ID/数据目录，当前使用手动兼容包更新；不得开启标准版自动更新。两个 macOS 正式包都必须使用稳定身份签名，缺证书时失败，不得回退 ad-hoc。
- 已发布的 `gui-v*` tag/release 不删不改；要修问题就发新版本。
- `latest.json` 只承载 `version`/`assets`/`notes_url`；**不写 `min_supported`**。
- 强制升级由 server 的 `GUI_MIN_SUPPORTED` 决定；本仓不维护最低版本策略。
- macOS 签名依赖仓库 secrets：`MACOS_SIGNING_P12_BASE64`、`MACOS_SIGNING_PASSWORD`、
  `MACOS_SIGNING_IDENTITY`。私钥不得进仓库。

## 契约

- 契约权威在 server 仓 `docs/contracts/`；本仓 [CONTRACT.md](CONTRACT.md) 只声明目标版本。
- 跨仓行为变化先改 server 契约并 bump 版本，再改客户端实现。

## 服务端变更

- 功能只要涉及服务端变更，**不允许在本仓或任何本地副本直接修改服务端代码**。
- 必须把服务端改动写成文档（放在 `docs/plans/`，命名为 `YYYY-MM-DD-<topic>-server.md`），至少包含：背景与目标、涉及的接口/契约变更、请求/响应与错误码、兼容与版本 bump 要求、验收方式。
- 文档由开发者转交服务端团队/Agent 实现；本仓只做客户端适配，服务端落地并 bump 契约版本后再改客户端。
