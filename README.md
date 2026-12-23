# 会参谋客户端（meetingadvisor-client）

会参谋桌面客户端的独立仓库：`gui`（PySide6 单会话监视器）与 `recorder`
（laptop 端双路采集、WS 上行）。服务端与契约在
[isaachan/meetingadvisor](https://github.com/isaachan/meetingadvisor)。

- 目标契约与版本见 [CONTRACT.md](CONTRACT.md)。
- GUI 设计与使用：[gui/DESIGN.md](gui/DESIGN.md)、[gui/README.md](gui/README.md)。
- 采集器：[recorder/README.md](recorder/README.md)。
- 发布：修改 `gui/pyproject.toml` 的 `project.version` 合入 `main`，
  `GUI release` workflow 自动构建并发布 `gui-v<version>`（`latest.json` +
  macOS/Windows 安装包）。
- 强制升级由**服务端**配置 `--gui-min-supported` / `GUI_MIN_SUPPORTED` 决定；
  客户端 `latest.json` 不再承载 `min_supported`，只用于推荐升级。

## 开发

```sh
cd gui
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]' -e ../recorder
.venv/bin/python -m gui
```

开发或测试时可通过 `GUI_SERVER_URL` 环境变量覆盖服务器地址（不落盘，
优先于已保存地址和默认地址；非法值会被忽略）：

```sh
GUI_SERVER_URL=http://127.0.0.1:8000 .venv/bin/python -m gui
```

测试与静态检查：

```sh
cd recorder && ../gui/.venv/bin/ruff check src tests && ../gui/.venv/bin/pyright && ../gui/.venv/bin/coverage run -m unittest discover -s tests
cd gui && .venv/bin/ruff check src tests && .venv/bin/pyright && .venv/bin/coverage run -m unittest discover -s tests
```

跨仓全栈 e2e 在 `e2e/`，由 `cross-repo e2e` workflow 定时运行（非阻塞）：
checkout 公开的 server 仓，安装服务与 client 包后运行 `test_gui_e2e.py`。
