# 正式化客户端发版流程

## 背景

现有 `.agents/skills/release/SKILL.md` 能完成发版，但偏操作手册：只在 `gui/` 跑测试、无版本说明文件、测试不是发布硬门槛、release body 与仓库内说明不一致。参考 `feishu_meeting_adviser` 的 `release-tag` skill，把发版流程正式化。

## 设计原则

- 保留 semver tag `gui-vX.Y.Z`（updater 与 `GUI_MIN_SUPPORTED` 依赖数值比较），不引入时间 tag。
- 吸收 `release-tag` 的纪律：预检、相对上一 tag 的版本校验、`release-notes/` 文件、全量测试在最终提交上跑、显式确认后推送、tag 不可变。
- 发版动作（bump + release-notes）作为一个 `chore(release)` 提交；**发版流程不写 `TODO.md`**，收尾只验证 GitHub 已正确发布。

## 流程（skill 落地）

0. 预检：`main`、工作区干净、`git fetch` 成功、behind=0、`LAST=$(git describe --tags --abbrev=0 --match 'gui-v*')`。
1. 定版本：确认 patch/minor/major；`gui-vX.Y.Z` 本地/远端不存在；`X.Y.Z` 数值大于 `LAST`。
2. 收集变更：`git log --no-merges LAST..HEAD`，按 `feat/fix/refactor/test/docs/chore/perf` 分组。
3. 写 `release-notes/gui-vX.Y.Z.md`（模板见 `release-notes/TEMPLATE.md`），摘要先给用户确认。
4. bump `gui/pyproject.toml`，提交 `pyproject.toml` + release-notes，`chore(release): gui X.Y.Z`。
5. 全量测试（在最终提交上跑）：`recorder` + `gui` 的 ruff、pyright、unittest；任一失败即停。
6. push 触发 `GUI release`。
7. 验证：资产、`latest.json`（version/sha256/无 `min_supported`）、macOS 签名、release body 等于 release-notes、tag 指向 `GITHUB_SHA`。
8. 收尾：只确认 GitHub 已正确发布，不改 `TODO.md`。

## Workflow 变更（`.github/workflows/gui-release.yml`）

- `check`：`changed=true` 时要求 `release-notes/gui-v$VERSION.md` 存在，否则失败。
- 新增 `quality` job（ubuntu、Python 3.12、模块矩阵 `recorder`/`gui`）：ruff + pyright + unittest，`QT_QPA_PLATFORM=offscreen`。
- `build` 依赖 `[check, quality]`，测试不过不出包。
- `release` 增加 checkout，改用 `--notes-file release-notes/gui-v$VERSION.md` 作为 release body，移除内联 notes。

## 验证

- 本地对文档/工作流改动跑 `recorder` + `gui` 全量检查。
- 工作流逻辑通过 YAML 结构自查（无 Python 代码变更）。
- 下一次真实发版按新流程走通后确认门槛与 notes-file 生效。
