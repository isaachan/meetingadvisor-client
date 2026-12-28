---
name: release
description: Use when the user asks to 发布客户端 / 发 gui 版 / 发版 / 发布 0.1.x / release GUI. Bumps gui/pyproject.toml, writes release-notes/gui-vX.Y.Z.md, runs all recorder+gui+monterey checks, pushes to trigger the GitHub Actions "GUI release" workflow, and verifies artifacts, release notes body, latest.json and the macOS signature. Does not deploy server, change GUI_MIN_SUPPORTED, edit published releases, or write the release into TODO.md.
---

# 客户端发版（release）

## 目标与边界

把 `gui` 的新版本正式发布到 `isaachan/meetingadvisor-client`：

- 版本唯一来源是 `gui/pyproject.toml`；任何改动交付时三个包从同一提交一起 bump、一起发版，不独立发布；
- 版本说明唯一来源是 `release-notes/gui-vX.Y.Z.md`，workflow 用它作为 GitHub release body；
- `GUI release` 只能人工 `workflow_dispatch` 触发（禁止 push/tag/schedule 自动触发）；触发后先跑 `quality` 门槛，再构建 Windows、标准 macOS、Monterey 三个包并创建 `gui-vX.Y.Z` release；
- `GUI release retry` 每小时仅重跑已人工触发且仅因任意作业 runner 未分配而取消的 `GUI release`；它不得自动发起新版本，也不得重跑代码/构建失败。
- 产物包含 `MeetingAdvisor-windows-x64-vX.Y.Z.exe`、`MeetingAdvisor-macos-arm64-vX.Y.Z.zip`、`MeetingAdvisorMonterey-macos-arm64-vX.Y.Z.zip` 和 `latest.json`；
- `latest.json` 只含 `version`/`assets`/`notes_url`，**不含 `min_supported`**。

明确不做：

- 不部署 server，不改 server 的 `GUI_MIN_SUPPORTED`；
- 不修改或删除已发布的 `gui-v*` tag/release；有问题就 bump 新版本；
- 不手工编辑 release 资产或 `latest.json`；
- **不把发版动作写进 `TODO.md`**；收尾只验证 GitHub 已正确发布。

## 前置

- 当前仓库是 `isaachan/meetingadvisor-client`，默认分支 `main`，仓库 public。
- 本机 self-hosted runner（标签 `macos-arm64`）在线；仅标准 macOS 与 Monterey 两个包在该 runner 上构建；`check`、`quality`、`release` 使用 GitHub 托管 `ubuntu-latest`，Windows 包使用 `windows-latest`。
- 已配置 GitHub secrets：`MACOS_SIGNING_P12_BASE64`、`MACOS_SIGNING_PASSWORD`、`MACOS_SIGNING_IDENTITY`。
- 本机有 `gh` 且已登录；仓库根有 `.venv`（已安装 `recorder` 与 `gui[dev]`），或使用 `gui/.venv`。
- 已阅读 `AGENTS.md` 和 `CONTRACT.md`；契约变更先改 server 仓并 bump。

## 执行流程

### 0. 预检

在仓库根目录执行，任何一项不满足就停止并说明原因，不要自动绕过：

```bash
ROOT=$(git rev-parse --show-toplevel)
cd "$ROOT"

test "$(git branch --show-current)" = main || { echo 'not on main'; exit 1; }
test -z "$(git status --porcelain)" || { echo 'working tree dirty'; exit 1; }
git fetch origin
git rev-list --left-right --count origin/main...HEAD   # behind 必须为 0
LAST=$(git describe --tags --abbrev=0 --match 'gui-v*' 2>/dev/null || true)
printf 'LAST=%s\n' "$LAST"
```

规则：

- 必须在 `main`；已跟踪文件必须干净；
- behind 必须为 0；ahead 可以大于 0，后面一起推送；
- `LAST` 为空表示首个 tag。

### 1. 定版本

默认 bump patch（`0.1.2` → `0.1.3`）；用户明确要求 minor/major 时照做。

```bash
NEW=X.Y.Z
LAST_VER="${LAST#gui-v}"
python3 -c "import sys; a=tuple(map(int,sys.argv[1].split('.'))); b=tuple(map(int,sys.argv[2].split('.'))); sys.exit(0 if b>a else 1)" "$LAST_VER" "$NEW" \
  || { echo "version $NEW is not greater than $LAST_VER"; exit 1; }

git rev-parse -q --verify "refs/tags/gui-v$NEW" && { echo 'local tag exists'; exit 1; }
git ls-remote --tags origin "refs/tags/gui-v$NEW" | grep -q . && { echo 'remote tag exists'; exit 1; }
```

规则：目标版本必须严格大于上一 tag（server 的 `GUI_MIN_SUPPORTED` 按数值比较，避免版本倒挂）；本地/远端已存在同名 tag 时停止。

### 2. 收集变更

```bash
if [ -n "$LAST" ]; then RANGE="$LAST..HEAD"; else RANGE="HEAD"; fi
git log --no-merges --pretty=format:'%h%x09%s' "$RANGE"
```

按 `feat` / `fix` / `refactor` / `test` / `docs` / `chore` / `perf` 分组，非规范 commit 归“其他”并改写成用户能看懂的描述；突出破坏性变更、契约/配置变更、需要手动覆盖安装的情况。

### 3. 写版本说明

```bash
mkdir -p release-notes
```

按 `release-notes/TEMPLATE.md` 创建 `release-notes/gui-v$NEW.md`，至少包含：版本/commit/上一版本/时间、组件版本矩阵、变更分组、升级与迁移、已知问题、验证。写完向用户展示摘要；用户已明确授权目标版本发版时继续提交，否则在发布前取得授权。

### 4. bump 版本并提交

编辑 `gui/pyproject.toml` 的 `[project] version`，提交版本说明和版本 bump；先运行 AGENTS.md 要求的三模块检查，再提交：

```bash
cd "$ROOT"
git add gui/pyproject.toml "release-notes/gui-v$NEW.md"
git status --porcelain        # 必须只含这两类文件
git diff --cached --stat
git commit -m "chore(release): gui $NEW"
```

不要夹带其他改动，不要 amend/rebase。

### 5. 跑全量测试（在最终提交上）

优先使用仓库根 `.venv`；若在 `gui/.venv` 则替换路径。Monterey 使用独立 CPython 3.11 环境和锁定依赖（先创建 `monterey/.venv`，安装 `monterey/requirements.lock`），`check.sh` 覆盖三个模块及原生 helper。

```bash
ROOT=$(git rev-parse --show-toplevel)
VENV="$ROOT/.venv"

for m in recorder gui; do
  echo "== $m =="
  (
    cd "$ROOT/$m"
    "$VENV/bin/ruff" check .
    "$VENV/bin/pyright" --pythonpath "$VENV/bin/python"
    QT_QPA_PLATFORM=offscreen "$VENV/bin/python" -m unittest discover -s tests -v
  ) || exit 1
done
./monterey/check.sh
```

规则：任何一项失败都停止，修复后重新提交并重跑，保证被测的树就是被 push/被 tag 的树。不要以“CI 会跑”为由跳过。

### 6. push 并人工触发构建

```bash
git fetch origin
git rev-list --left-right --count origin/main...HEAD   # behind 必须为 0
git push origin main
gh workflow run "GUI release" --repo isaachan/meetingadvisor-client --ref main
```

`GUI release` 只由人工 `workflow_dispatch` 触发，push 本身不会启动发布；触发后走 `check → quality → build → release`。**不要**同时改 `latest.json` 或加 `min_supported`。

### 7. 观察 workflow

```bash
sleep 5
RUN_ID=$(gh run list -R isaachan/meetingadvisor-client --workflow "GUI release" \
  --event workflow_dispatch --limit 1 --json databaseId --jq '.[0].databaseId')
gh run watch "$RUN_ID" -R isaachan/meetingadvisor-client --exit-status
```

失败时先看失败 step：

```bash
gh run view "$RUN_ID" -R isaachan/meetingadvisor-client --log-failed
```

- `check` 发现 `gui-vX.Y.Z` 已存在会跳过构建；通常意味着版本号没有真正 bump。
- `quality` 失败会导致不出包、不建 release；修复后重新 bump/提交，不要为跳过测试而改门槛。
- `check` 报 missing release-notes：说明 `release-notes/gui-vX.Y.Z.md` 没提交。

### 8. 验证 release

```bash
gh release view "gui-v$NEW" -R isaachan/meetingadvisor-client \
  --json tagName,url,assets,body --jq '{tag:.tagName,url:.url,assets:[.assets[].name]}'

gh release download "gui-v$NEW" -R isaachan/meetingadvisor-client \
  -p latest.json -O /tmp/latest.json

python3 - <<PY
import json
d = json.load(open('/tmp/latest.json'))
assert d['version'] == '$NEW', d['version']
assert 'min_supported' not in d
assert set(d['assets']) == {'macos-arm64', 'windows-x64', 'macos-monterey-arm64'}
print('latest.json ok')
PY
```

确认 release body 等于仓库内版本说明：

```bash
diff <(gh release view "gui-v$NEW" -R isaachan/meetingadvisor-client --json body --jq .body) \
     "release-notes/gui-v$NEW.md"
```

确认 tag 指向被 push 的提交：

```bash
git rev-parse HEAD
gh api repos/isaachan/meetingadvisor-client/git/ref/tags/gui-v$NEW --jq .object.sha
```

两个 macOS 产物都要检查签名和 sha256（下载前先清理同名旧文件或加 `--clobber`）：

```bash
rm -rf /tmp/ma-release && mkdir -p /tmp/ma-release && rm -f /tmp/latest.json
gh release download "gui-v$NEW" -R isaachan/meetingadvisor-client \
  -p latest.json -O /tmp/latest.json
gh release download "gui-v$NEW" -R isaachan/meetingadvisor-client \
  -p "MeetingAdvisor-macos-arm64-v$NEW.zip" -O /tmp/ma-release/app.zip
shasum -a 256 /tmp/ma-release/app.zip   # 与 latest.json 的 macos-arm64.sha256 对比

cd /tmp/ma-release
unzip -q app.zip
codesign --verify --deep --strict MeetingAdvisor.app
codesign -dv --verbose=2 MeetingAdvisor.app 2>&1 | grep -E 'Identifier|Authority'
curl -sL https://github.com/isaachan/meetingadvisor-client/releases/latest/download/latest.json | head -5
```

标准包和 Monterey 包（`MeetingAdvisorMonterey-macos-arm64-v$NEW.zip`）分别下载并解包到不同目录；逐一比对清单 sha256/size，验证深度严格签名、Bundle ID、`CFBundleShortVersionString` 与 `CFBundleVersion` 等于 `$NEW`，最低系统分别为 15.0 / 12.3，运行对应 check_bundle 和 smoke_bundle 工具。期望 `Authority=MeetingAdvisor Self-Signed`（或实际配置的 Developer ID），不接受 ad-hoc。

发布前清单生成器 `gui/tools/release_manifest.py` 必须确认恰好三个正确版本的包，资产键为 `windows-x64`、`macos-arm64`、`macos-monterey-arm64`；不得用子串匹配。Monterey 正式构建用 `./monterey/build.sh --release`，自动要求签名；rN 仅留作本地测试修订。Monterey 仍手动覆盖安装，不接入标准版自动更新。

### 9. 收尾

只确认 GitHub 已正确发布：三个包和清单齐全、`latest.json` 正确、release body 等于 `release-notes/gui-vX.Y.Z.md`、tag 指向预期 commit、两个 macOS 签名通过。**不要**在本流程里改 `TODO.md` 或追加发版记录。

## 失败处理

### macOS 签名证书导入失败

- 症状：`Import macOS signing certificate` 失败，`SecKeychainItemImport: One or more parameters ... not valid`。
- 原因：缺少 `MACOS_SIGNING_P12_BASE64` 或 `MACOS_SIGNING_PASSWORD`。
- 处理：补 secrets 后 `gh workflow run gui-release.yml -R isaachan/meetingadvisor-client --ref main`，或重跑同一版本（release 尚未创建时）。

### `0 valid identities found`

- 症状：`Import` 成功（`1 identity imported`），但 `security find-identity -v -p codesigning` 返回 0。
- 原因：证书是**未受信任的自签名证书**（`CSSMERR_TP_NOT_TRUSTED`）。`-v` 只列受信任身份。
- 处理：`build.sh` 必须用 `security find-identity -p codesigning`（不带 `-v`）解析 identity；当前实现已包含此逻辑，并用 `sed -n 's/.*"\([^"]*\)".*/\1/p'` 正确去掉 `(CSSMERR...)` 后缀。
- secret `MACOS_SIGNING_IDENTITY` 必须等于证书 CN，当前为 `MeetingAdvisor Self-Signed`。

### 身份找不到 / `codesign: no identity found`

- 检查 `MACOS_SIGNING_IDENTITY` 是否与证书 CN 完全一致（大小写、空格、连字符）。
- CI 的 `Inspect macOS signing identity` 会打印 subject/issuer/有效期/EKU；用它确认证书类型和是否过期。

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
