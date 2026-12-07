---
name: release
description: Use when the user asks to 发布客户端 / 发 gui 版 / 发版 / 发布 0.1.x / release GUI. Bumps gui/pyproject.toml, triggers the GitHub Actions "GUI release" workflow, and verifies artifacts, latest.json and the macOS signature. Does not deploy server, change GUI_MIN_SUPPORTED, or edit published releases.
---

# 客户端发版（release）

## 目标与边界

把 `gui` 的新版本发布到 `isaachan/meetingadvisor-client`：

- 版本唯一来源是 `gui/pyproject.toml`；
- push 到 `main` 且该文件变化时，GitHub Actions `GUI release` 自动构建 Windows/macOS 并创建 `gui-v<version>` release；
- 产物包含 `MeetingAdvisor-windows-x64-v<version>.exe`、`MeetingAdvisor-macos-arm64-v<version>.zip` 和 `latest.json`；
- `latest.json` 只含 `version`/`assets`/`notes_url`，**不含 `min_supported`**。

明确不做：

- 不部署 server，不改 server 的 `GUI_MIN_SUPPORTED`；
- 不修改或删除已发布的 `gui-v*` tag/release；有问题就 bump 新版本；
- 不手工编辑 release 资产或 `latest.json`。

## 前置

- 当前仓库是 `isaachan/meetingadvisor-client`，默认分支 `main`，仓库 public。
- 已配置 GitHub secrets：`MACOS_SIGNING_P12_BASE64`、`MACOS_SIGNING_PASSWORD`、`MACOS_SIGNING_IDENTITY`。
- 本机有 `gh` 且已登录；有仓库根的 `.venv`（已安装 `gui[dev]` 与 `recorder`），或使用 `gui/.venv`。
- 已阅读 `AGENTS.md` 和本仓 `TODO.md` 的流程。

## 执行流程

### 0. 先写 TODO

在 `TODO.md` 增加一条任务，例如：

```markdown
- [ ] **Tn · 发布 gui-vX.Y.Z**：bump `gui/pyproject.toml`，触发 `GUI release`，验证产物与 `latest.json`。
```

文档-only 的 TODO commit 无需跑测试；也可以和最终代码一起提交。每完成一个任务 commit 一次。

### 1. 预检

```bash
ROOT=$(git rev-parse --show-toplevel)
cd "$ROOT"

test "$(git branch --show-current)" = main || { echo 'not on main'; exit 1; }
test -z "$(git status --porcelain)" || { echo 'working tree dirty'; exit 1; }

git fetch origin
git status -sb
git log --oneline origin/main..HEAD
```

规则：

- 必须在 `main`；
- 已跟踪文件必须干净；
- 先 `git pull --ff-only` 或确认本地已包含 `origin/main`；
- 有并发改动时先协调，不要覆盖别人的提交。

### 2. 本地验证

在 `gui` 目录执行：

```bash
cd "$ROOT/gui"

../.venv/bin/ruff check src tests
../.venv/bin/pyright --pythonpath ../.venv/bin/python
QT_QPA_PLATFORM=offscreen ../.venv/bin/python -m unittest discover -s tests -v
```

说明：

- 如果 venv 在 `gui/.venv`，把 `../.venv/bin/` 换成 `.venv/bin/`，pyright 可省略 `--pythonpath`。
- 本机 pyright 必须指向装有 PySide6 的 Python，否则会报大量 `reportMissingImports`；这不是代码错误。
- 全绿后再改版本号。

### 3. bump 版本并提交

编辑 `gui/pyproject.toml`：

```toml
[project]
version = "X.Y.Z"
```

默认 bump patch（例如 `0.1.0` → `0.1.1`）；用户明确要求 minor/major 时再照做。

```bash
cd "$ROOT"
git diff -- gui/pyproject.toml
git add gui/pyproject.toml
git commit -m "chore(release): gui X.Y.Z (Tn)"
git push origin main
```

push 后 `GUI release` 由 `gui/pyproject.toml` 路径触发。**不要**同时改 `latest.json` 或加 `min_supported`。

### 4. 观察 workflow

```bash
sleep 5
gh run list -R isaachan/meetingadvisor-client --workflow "GUI release" --limit 3
RUN_ID=$(gh run list -R isaachan/meetingadvisor-client --workflow "GUI release" \
  --limit 1 --json databaseId --jq '.[0].databaseId')
gh run watch "$RUN_ID" -R isaachan/meetingadvisor-client --exit-status
```

失败时先看失败 step：

```bash
gh run view "$RUN_ID" -R isaachan/meetingadvisor-client --log-failed
```

`check` 阶段如果发现 `gui-vX.Y.Z` 已存在会跳过构建；这通常意味着版本号没有真正 bump。

### 5. 验证 release

```bash
gh release view "gui-vX.Y.Z" -R isaachan/meetingadvisor-client \
  --json tagName,url,assets \
  --jq '{tag:.tagName,url:.url,assets:[.assets[].name]}'

gh release download "gui-vX.Y.Z" -R isaachan/meetingadvisor-client \
  -p latest.json -O /tmp/latest.json

python3 - <<'PY'
import json
d = json.load(open('/tmp/latest.json'))
assert d['version'] == 'X.Y.Z', d['version']
assert 'min_supported' not in d
assert set(d['assets']) == {'macos-arm64', 'windows-x64'}
print('latest.json ok')
PY
```

macOS 产物要检查签名和 sha256：

```bash
rm -rf /tmp/ma-release && mkdir -p /tmp/ma-release
gh release download "gui-vX.Y.Z" -R isaachan/meetingadvisor-client \
  -p "MeetingAdvisor-macos-arm64-vX.Y.Z.zip" -O /tmp/ma-release/app.zip
shasum -a 256 /tmp/ma-release/app.zip   # 与 latest.json 的 macos-arm64.sha256 对比

cd /tmp/ma-release
unzip -q app.zip
codesign --verify --deep --strict MeetingAdvisor.app
codesign -dv --verbose=2 MeetingAdvisor.app 2>&1 | grep -E 'Identifier|Authority'
```

期望 `Authority=MeetingAdvisor Self-Signed`（或实际配置的 Developer ID）。`CFBundleShortVersionString` 可能是模板默认值，不要用它判断发版版本；以 release tag 和 `latest.json` 为准。

最后确认公开地址：

```bash
curl -sL https://github.com/isaachan/meetingadvisor-client/releases/latest/download/latest.json | head -5
```

### 6. 收尾

把 TODO 任务标为 `[x]`，记录发布结果、版本号和验证结论，然后：

```bash
git add TODO.md
git commit -m "docs(todo): mark gui X.Y.Z released (Tn)"
git push origin main
```

## 失败处理

### macOS 签名证书导入失败

- 症状：`Import macOS signing certificate` 失败，`SecKeychainItemImport: One or more parameters ... not valid`。
- 原因：缺少 `MACOS_SIGNING_P12_BASE64` 或 `MACOS_SIGNING_PASSWORD`。
- 处理：补 secrets 后 `gh workflow run gui-release.yml -R isaachan/meetingadvisor-client --ref main`，或重跑同一版本（release 尚未创建时）。

### `0 valid identities found`

- 症状：`Import` 成功（`1 identity imported`），但 `security find-identity -v -p codesigning` 返回 0。
- 原因：证书是**未受信任的自签名证书**（`CSSMERR_TP_NOT_TRUSTED`）。`-v` 只列受信任身份。
- 处理：`build.sh` 必须用 `security find-identity -p codesigning`（不带 `-v`）解析 identity；当前实现已包含此逻辑，并用 `sed -n 's/.*"\([^"]*\)".*/\1/p'` 正确去掉 `(CSSMERR...)` 后缀。
- secret `MACOS_SIGNING_IDENTITY` 必须等于证书 CN，当前为 `MeetingAdvisor Self-Signed`。值不对时 `build.sh` 会告警并回退到已安装的 `Developer ID Application:` 或 `MeetingAdvisor Self-Signed` 身份。

### 身份找不到 / `codesign: no identity found`

- 检查 `MACOS_SIGNING_IDENTITY` 是否与证书 CN 完全一致（大小写、空格、连字符）。
- CI 的 `Inspect macOS signing identity` 会打印 subject/issuer/有效期/EKU；用它确认证书类型和是否过期。
- 如果证书本身不是 Code Signing 或已过期，重新导出正确的 `.p12`（含私钥）并更新三个 secrets。

### 构建失败但没有 release

- 修复代码或 secrets，重新跑同一版本：
  ```bash
  gh workflow run gui-release.yml -R isaachan/meetingadvisor-client --ref main
  ```
- 不要为了重跑而随意 bump 版本；只有 release/tag 已经创建时才必须发新 patch。

### release 已创建但产物有问题

- 不要删除或修改已发布的 tag/release。
- bump 一个 patch 版本，重新走本流程。

## 版本倒挂提醒

旧仓客户端最后是 `0.1.7`，新仓从 `0.1.0` 开始。server 的 `GUI_MIN_SUPPORTED` 只按数值比较：

- `GUI_MIN_SUPPORTED=0.1.1` 会拦住 `0.1.0`，但**不会**拦住 `0.1.7`；
- 要强制旧 `0.1.7` 迁移，需要发布 `> 0.1.7` 的客户端版本，或手动重装；
- 旧客户端的自动更新地址仍指向旧仓，旧 release 已删除，因此它们不会自动迁移到新仓。

本 skill 只负责客户端发版；server 的 `prod.env` 修改和 `prod-up` / advisor 重启由用户单独执行。
