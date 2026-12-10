# T44 · 修复 Windows 自动更新后启动崩溃（gui 版本元数据缺失）

## 现象

Windows 客户端自动更新后，新进程启动即崩溃：

```
importlib.metadata.PackageNotFoundError: No package metadata was found for gui
  File "gui\__init__.py", line 21, in _read_version
```

并弹出 PyInstaller onefile 的清理提示：

```
Failed to remove temporary directory: C:\Users\...\Temp\_MEI0000012dc2
```

## 根因

- `gui/__init__.py` 在导入期调用 `importlib.metadata.version('gui')`，冻结包依赖 onefile 解压出的 `gui-*.dist-info` 能被发现。
- 已发布的 Windows 产物确实包含 `gui-*.dist-info`（可用 `pyi-archive_viewer` 验证），但在用户机器上 `importlib.metadata` 未能从 `sys._MEIPASS` 发现它（临时目录被清理/杀软/短路径等运行时差异），`version('gui')` 抛 `PackageNotFoundError`。
- 版本读取发生在 `setup_logging()` 之前，失败时直接打断整个 `gui` 包导入，客户端无法启动，也不会再进入更新流程。
- 随后的 “Failed to remove temporary directory” 是崩溃退出时 PyInstaller 引导器的清理失败，属次生现象。

## 实现

版本解析改为多级回退，任何一级失败都不再抛异常：

1. 源码树：读 `pyproject.toml`（原有行为）。
2. `importlib.metadata.version('gui')`（原行为）。
3. 直接在 `sys._MEIPASS` / `sys.path` 中扫描 `gui-*.dist-info/METADATA` 读取 `Version:`，绕过 `importlib.metadata` 的路径发现。
4. 构建期烘焙进代码的 `gui._build_version.VERSION`（`--hidden-import gui._build_version`）。
5. 极端情况下返回 `0.0.0` 并记录 warning，保证进程能启动。

构建脚本（`gui/windows/build.ps1`、`gui/macos/build.sh`）在 PyInstaller 前从 `gui/pyproject.toml` 生成 `gui/src/gui/_build_version.py`，使冻结包必定带有一份不依赖文件系统发现的版本；该生成文件加入 `.gitignore`，版本唯一来源仍是 `pyproject.toml`。

## 验证

- 新增 `gui/tests/test_package_version.py`：覆盖 pyproject、metadata、dist-info 直扫、构建期回退、全失败不崩溃及回退顺序。
- `ruff check src tests`、`pyright` 通过；GUI 全量 203 项单测通过。
- 需要 Windows 真机用下一版产物复测自动更新启动（本机 macOS 无法直接复现 onefile 元数据发现差异）。
