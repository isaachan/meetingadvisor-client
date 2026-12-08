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

- 版本号在 `gui/pyproject.toml`；push 到 `main` 且该文件变化时触发 `GUI release`。
- 已发布的 `gui-v*` tag/release 不删不改；要修问题就发新版本。
- `latest.json` 只承载 `version`/`assets`/`notes_url`；**不写 `min_supported`**。
- 强制升级由 server 的 `GUI_MIN_SUPPORTED` 决定；本仓不维护最低版本策略。
- macOS 签名依赖仓库 secrets：`MACOS_SIGNING_P12_BASE64`、`MACOS_SIGNING_PASSWORD`、
  `MACOS_SIGNING_IDENTITY`。私钥不得进仓库。

## 契约

- 契约权威在 server 仓 `docs/contracts/`；本仓 [CONTRACT.md](CONTRACT.md) 只声明目标版本。
- 跨仓行为变化先改 server 契约并 bump 版本，再改客户端实现。
