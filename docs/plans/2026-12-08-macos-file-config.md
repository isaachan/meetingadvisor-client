# T15 · macOS 本地文件配置与设备凭据

## 已确认方案

内部 macOS App 不申请 Developer ID。取消运行时 Keychain 存储，避免因构建哈希变化重新请求系统密码。用户已接受设备凭据不再由 Keychain 加密保护，当前用户下其他程序可能读取该凭据。

只改变客户端本地持久化；已核对 server 契约 §8，设备凭据与 HTTP 接口语义无需修改。Windows 继续使用现有 Credential Manager/keyring 路径。

## 实现任务（作为一项完整变更提交）

- [x] macOS 默认选择文件存储：`~/Library/Application Support/gui/config.json` 保存普通设置，`credentials.json` 仅保存 `device_token`。
- [x] 目录权限 `700`、两个文件 `600`；文件读取缓存、线程内同步、原子替换写入；写入失败不把未持久化状态留在缓存中。
- [x] macOS 完全跳过旧 Keychain 服务迁移与清理，首次使用默认设置并重新飞书登录；后续启动/升级复用本地文件。旧 Keychain 条目不再读取或删除。
- [x] 回归验证配置/凭据分离、重新实例化后保持登录、权限、凭据清除、写入失败完整性、损坏文件及不访问 keyring；保留 Windows 原路径测试。
- [x] 同步 README/DESIGN，运行 GUI ruff、pyright 和全部单测，通过后提交。

## 验证结果

2026-12-08：GUI 全部 164 项单测通过；ruff 通过；pyright（显式指定项目 `.venv` Python）0 errors。新增控制器回归覆盖文件存储下的首次登录、重启后保持登录及服务端撤销凭据后清除本地记录；默认存储回归确认 macOS 不调用 keyring 或旧服务迁移。

## 验收边界

本任务验证文件持久化和 macOS 不访问 keyring；真实打包升级需使用包含本变更的两个版本测试，不能用仍访问 Keychain 的已发布 0.1.2 验证新行为。首次切换需要飞书登录，自定义服务器地址及普通设置需重新设置。后续升级不因此客户端的配置/凭据访问触发 Keychain 密码框。
