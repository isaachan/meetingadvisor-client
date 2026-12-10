# T47 · 修复 macOS 因旧包 quarantine 属性导致自动更新永远失败

## 现象

macOS 客户端从 0.1.8 自动更新到 0.1.10：下载完成、`sha256` 校验通过，但安装阶段失败，只显示通用文案「更新暂时无法安装，请稍后重试」，重复点击「更新」每次都失败。

日志（`~/Library/Application Support/gui/logs/gui.log`）：

```
update prepare failed current=0.1.8 target=0.1.10 elapsed=...
Traceback (most recent call last):
  File "gui/platforms/macos.py", line 115, in _locate_app
gui.platforms.base.ManualUpdateRequired: 应用带有 quarantine 属性，请手动替换应用
```

## 根因

- macOS 给浏览器下载的文件打 `com.apple.quarantine` 扩展属性。用户把 CPython 产物从 Chrome 拖进 `/Applications` 后，`.app` 整包（实测 569 个文件）保留该属性。
- `MacInstaller._locate_app()` 在 `prepare()` 时检测到旧包带 quarantine 就抛 `ManualUpdateRequired`，直接放弃安装。
- 这个判断没有意义：替换流程不依赖旧包的新旧/隔离状态；更新器通过 `urllib` 下载的 zip 不带 quarantine，`ditto` 解包出的新包也不带（实测解包后 quarantine 计数为 0，`codesign --verify --deep --strict` 通过），新包本可正常启动。
- `app.py` 把 `stage=prepare` 的失败统一映射为「请稍后重试」（T36 的简化文案），用户既无法得知真实原因，也无法通过重试恢复。

## 实现

1. `gui/platforms/macos.py`
   - 删除 `_locate_app()` 中的 `_has_quarantine` 判断，及已无用的 `_has_quarantine()` 方法和 `runner` 注入参数。
   - `HELPER` 脚本在 `ditto -x -k` 解包后、`mv`/`open` 前执行 `xattr -dr com.apple.quarantine "$extracted" 2>/dev/null || true`，作为兜底保证新包不带隔离、首启不被 Gatekeeper 拦截。该脚本由客户端退出时自动 `Popen` 执行，用户无感。
2. `gui/tests/test_installer.py`
   - 原 `test_quarantined_app_is_manual` 反转为 `test_quarantined_app_still_prepares`：旧包带 quarantine 仍能 `prepare()`。
   - `test_prepare_writes_valid_helper` 增加对脚本包含 `xattr -dr com.apple.quarantine` 的断言。

按用户明确要求：不改失败提示文案、不提供手动下载退路，也不处理存量已被卡住的旧版本用户。

## 验证

- `gui/tests/test_installer.py` 通过；ruff、pyright 通过。
- 手工验证思路：给本地测试 `.app` 打上 quarantine 后走下载→替换→重启，确认安装成功、新包不带 quarantine、签名与 TCC 授权保持。
