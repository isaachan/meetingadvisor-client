# macOS 升级后重复 Keychain 授权排查

## 任务与范围

T14，2026-12-08。用户确认本地自动更新成功，但升级至 0.1.2 后连续输入了四、五次 Keychain 密码，且选择的是「始终允许」。本任务排查原因，未修改凭据存储实现或本机 Keychain 授权。

- [x] 对比测试版和升级后 0.1.2 的代码签名。
- [x] 只读检查 `gui` 服务条目的访问控制元数据。
- [x] 追踪启动时配置读取和 keyring backend。
- [x] 记录根因、证据和后续修复方向。

## 结论

这是两件事叠加：自签名程序的 Keychain partition 按具体构建的 `cdhash` 授权，升级后需要重新授权；客户端又把普通设置和设备凭据分别作为 Keychain 密码条目，导致一次启动连续出现多个授权框。「始终允许」保存了授权，但没有让未来构建共享相同 partition。

稳定自签名证书与相同 designated requirement 不足以保证此 Keychain 存储路径跨构建免提示。TCC 权限与 Keychain partition 需要分别验证。

## 本机证据

包含 T12 修复的本地测试版（版本号 0.1.1）与自动更新后的线上 0.1.2：

| 检查项 | 测试版 | 0.1.2 |
| --- | --- | --- |
| 签名 Authority | MeetingAdvisor Self-Signed | MeetingAdvisor Self-Signed |
| Identifier | com.nioint.meetingadvisor | com.nioint.meetingadvisor |
| TeamIdentifier | not set | not set |
| CDHash | `120da17f9dd1f909c623efc5fcdb0ebb4dd853b6` | `53084a284b7d6466b8675c8601354ac8eafcef14` |

两者 designated requirement 相同，证书根哈希均为 `a82dce5cd04d69d1653b162b2fce4f30ff9065dd`；升级后 App 的 `codesign --verify --deep --strict` 通过。

使用 Security API 读取 `gui` 服务下指定条目的 ACL；查询仅请求 item reference，没有请求密码数据，并在诊断进程中禁用交互。结果：

- `legacy_migrated`、`server_url`、`device_token`、`auto_connect` 的 `ACLAuthorizationPartitionID` 均为 `cdhash:` 列表，同时包含上表两个构建的哈希。
- 这说明「始终允许」确实持久保存了两个构建的授权，但它们使用不同 partition。
- `tray_hint_shown` 也是独立 Keychain 条目；其列表尚无这两个构建的哈希，访问时仍可能另弹授权。
- `deferred_update_version` 在本机不存在。

## 代码中的放大因素

`gui/src/gui/config.py`：

- `KeyringConfigStore._call()` 对所有配置统一调用 `keyring.get_password/set_password`；没有区分普通设置和设备凭据，也没有读取缓存。
- `default_store()` 首先读取 Keychain 内的 `legacy_migrated`，再读取 `server_url` 检查旧地址。
- `load_state()` 每次都会读取 `server_url`、`device_token`、`auto_connect` 三个条目。

`gui/src/gui/app.py`：

- `Controller.server_url` 为取得服务器地址而调用完整 `load_state()`，同时读取设备凭据和自动连接开关。
- `MainWindow.__init__()` 多次调用 `load_state()` 初始化设置与主页。
- `Controller.do_boot()` 再次读取完整状态，并通过 `_connect()` 再读取服务器地址。

因此普通启动至少涉及四个已存在的独立受保护条目。四次提示与这些条目的新 partition 授权一致；第五次的具体条目无法从现有日志追溯。重复读取还会增加 Keychain 访问次数，但在「始终允许」成功后，不应把同一构建的每次读取都算作一次弹窗。

当前构建环境中的 keyring macOS backend 使用 `SecItemCopyMatching` 且请求 `kSecReturnData`。其 `set_generic_password()` 采用先删后建，可能重建条目 ACL；这不是本次只读启动的直接触发条件，但后续修改存储时需一并处理。

## 修复方向

1. 普通设置改存本地配置文件或平台 preferences；仅 `device_token` 使用 Keychain。迁移标记也应放普通配置，完成迁移后不再扫描旧 Keychain 设置。首次迁移读取旧条目仍可能需要授权。
2. 缓存配置与设备凭据读取结果，写入和删除时同步缓存；读取服务器地址不应顺带读取设备凭据。
3. 正式分发采用同一 Apple Developer 团队的 Developer ID Application 身份，使 Keychain 可以使用稳定的 `teamid:` partition。现有 `cdhash:` 条目向新身份过渡仍需验证，并可能需要一次授权；不能承诺首次切换完全无提示。
4. 验收必须覆盖两个不同构建之间的真实升级，检查 token 保留、partition 类型及提示次数；单测可验证普通配置不走 Keychain、凭据缓存和迁移次数，但不能代替系统授权验证。

## 权威依据

- [Apple Security：clientid.cpp 的 partitionIdForProcess](https://github.com/apple-oss-distributions/Security/blob/main/securityd/src/clientid.cpp)：Apple 认可的开发/Developer ID 签名走 `teamid:` 分支，其他已签名程序回退至 `cdhash:`；本机实际 ACL 与该机制一致。
- [Apple TN3127：代码签名 requirements](https://developer.apple.com/documentation/technotes/tn3127-inside-code-signing-requirements/)：说明 designated requirement 如何识别跨版本代码身份；不能据此忽略 Keychain 的额外 partition 检查。
- [keyring macOS backend](https://github.com/jaraco/keyring/blob/main/keyring/backends/macOS/api.py)：凭据读取请求密码数据，写入采用删除后新增；本次另核对了本地构建环境中实际安装的源码。
