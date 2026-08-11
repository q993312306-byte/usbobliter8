# Changelog

## 1.2.8

面向免费公开发布的加固版本：

- 永久擦除前除所有权勾选外，必须输入大写 `ERASE`
- 构建前先下载并校验 `wdi-simple.exe`（固定 commit + SHA-256），修复干净构建失败
- Zadig / wdi-simple 许可证随包分发；关闭 UPX 以降低杀软误报
- DFU 与 Recovery 均可一键安装 libusbK；驱动状态优先显示当前相关设备
- 后台驱动修复回调改到 Qt 主线程，避免跨线程更新 UI
- `--self-test` 在冻结包中校验 Zadig / wdi-simple；CI 增加产物内容检查
- 统一版本号到 `1.2.8`；补充第三方与载荷来源说明
- 接入 Authenticode 签名流水线：SignPath Foundation（免费 OSS）+ 可选 PFX；见 `docs/CODE_SIGNING.md`
- Helper 风格界面：DFU 示意图 + 信息面板 + 硬件示意 + 状态条 + 分行操作按钮（仍为擦除工具，不含激活绕过）

## 1.2.7

- Windows 11 DFU 擦除加固、AMD 服务争用处理、DFU 上传重试策略
