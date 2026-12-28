# 发布流水线提速方案

- 日期：2026-12-28
- 背景：`GUI release` 运行 `52274172477` 总耗时约 22 分钟，其中 `quality` 7m06s（4 个矩阵任务在单台 self-hosted runner 串行），`release` 9m12s（本机下载 artifact 占 7m57s），`build-macos` 4m47s。仅将 macOS 构建放到本机无法解决串行质量检查与本机 artifact 下载回环。
- 目标：保持三包同提交发布、签名和校验不变，把发布总耗时降到约 8–9 分钟。

## 改动

1. `GUI release` 的 `check` 与 `release` 改用 GitHub 托管 `ubuntu-latest`：
   - 两者都不依赖 macOS、签名证书或原生工具；
   - `release` 在托管 runner 下载 artifact 后生成 `latest.json` 并创建 GitHub Release，避免本机回环慢速下载。
2. `quality.yml` 固定使用 `ubuntu-latest`，删除 `runner` 输入与 self-hosted 分支：
   - 保留 `skip-monterey` 输入，发布时由 macOS 构建作业在锁定运行时内执行 `monterey/check.sh`；
   - 4 个矩阵任务（recorder/gui × Python 3.11/3.14）由 GitHub 托管并行执行。
3. `build-macos` 继续使用本机 `[self-hosted, macos-arm64]`：
   - 标准 macOS 与 Monterey 两个包仍在同一作业内顺序构建、签名并上传 artifact；
   - `build-windows` 继续使用 `windows-latest`，与 `build-macos` 并行。
4. 同步规则与重试逻辑：
   - `AGENTS.md` 与 `.agents/skills/release/SKILL.md` 更新 runner 分工；
   - `.github/scripts/retry_gui_release.py` 从仅识别 `build*` 扩展为识别任意作业因 runner 未分配（`cancelled`、`runner_id=0`、无步骤）被取消的发布运行，仍不重试真实构建失败。

## 预期耗时

| 阶段 | 当前 | 优化后 |
|---|---:|---:|
| check | ~0.5m | ~0.3m |
| quality | ~7.1m | ~2–3m |
| build（macOS/Windows 并行） | ~4.8m | ~4.8m |
| release | ~9.2m | ~1–2m |
| 合计 | ~22m | ~8–9m |

## 验收

- 本地运行 GUI 单测、ruff、pyright，并新增 retry 脚本判定回归；
- 用 `workflow_dispatch` 触发一次 `GUI release`，确认 `check`/`quality`/`release` 运行在 GitHub 托管 runner，`build-macos` 仍在本机 runner，`build-windows` 并行；
- 记录新运行总耗时，并验证三个包、`latest.json`、tag、release body 与两个 macOS 签名。
