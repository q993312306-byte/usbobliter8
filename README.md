# UsbObliter8 · Windows 11 Edition

面向 Windows 11 的 A12/A13 iOS 设备完整擦除工具。程序上传经过修补的 iBEC，随后调用 iOS 内置的“抹掉所有内容”流程。

> 仅可用于本人所有或已获得设备所有者明确授权的设备。本工具不会绕过、移除或规避 Apple 激活锁。

当前版本：**1.2.8**（Windows 11 x64）。这是 Windows 专用发行版；macOS/Linux 请使用上游或其他分支。

## 支持的设备

| 芯片 | 设备 |
|---|---|
| A12 (`0x8020`) | iPhone XS / XS Max / XR，iPad mini 5，iPad Air 3，iPad（第 8 代） |
| A13 (`0x8030`) | iPhone 11 / 11 Pro / 11 Pro Max，iPhone SE（第 2 代） |

## Windows 11 改进

- 显式加载随程序分发的 `libusb-1.0.dll`，不依赖系统 DLL 搜索路径
- 检测 DFU 与 Recovery/iBoot 当前绑定的 Windows 驱动
- 内置官方签名的 Zadig 2.9；可选一键安装使用固定哈希校验的 `wdi-simple`
- DFU 与 Recovery 均可从“驱动帮助”一键切换到 libusbK
- 单实例运行，并在擦除前阻止沙漏验机、爱思助手、iTunes 等竞争 USB 的程序
- 针对 `libusbK`、普通 DFU、PWND DFU 和不支持设备给出明确状态
- iBEC 重枚举后最长等待 5 分钟，允许用户为 Recovery/iBoot 切换驱动后自动继续
- 上传前重新核验 ECID、PWND 状态、设备型号和载荷
- 永久擦除前要求所有权确认并输入大写 `ERASE`
- 本地记录诊断日志，不收集或上传任何数据
- 采用 PyInstaller 目录模式，并关闭 UPX，降低杀软误报

## 使用方法

1. 使用 [usbliter8](https://github.com/prdgmshift/usbliter8) 和所需硬件，使受支持设备进入 PWND DFU。
2. 启动 UsbObliter8。若提示驱动不对，点击“驱动帮助”：
   - 优先尝试“一键修复”（会弹出 UAC）
   - 或打开官方签名的 Zadig：启用 **Options → List All Devices**，选择 **Apple Mobile Device (DFU Mode)**，右侧选 **libusbK**
3. 确认设备名称、PWND 状态和 ECID。
4. 点击“擦除设备”，勾选所有权确认，并输入大写 `ERASE`。
5. 如果程序停在“等待恢复模式驱动”，再次打开驱动帮助，为 **Apple Recovery (iBoot)** 安装 `libusbK`；程序会自动继续。

驱动切换可能暂时影响 Apple Devices/iTunes 对设备的识别。需要恢复时，可在 Windows 设备管理器中卸载对应设备驱动，然后重新连接并安装 Apple 驱动。

## 从源码运行

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe main.py
```

仅运行测试（无需 GUI / 打包工具以外的额外资产）：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## 测试与构建

```powershell
.\scripts\build_windows.ps1
```

构建脚本会：

1. 下载并校验 Zadig / `wdi-simple`（见 `tools/README.md`）
2. 运行单元测试
3. 生成 `dist/UsbObliter8/` 目录版程序
4. 运行 `UsbObliter8.exe --self-test`
5. 创建：
   - `release/UsbObliter8-1.2.8-Windows-x64-Portable.zip`
   - `release/SHA256SUMS.txt`
   - 若安装了 Inno Setup 6，还会生成 Windows 安装程序

也可单独准备工具链：

```powershell
.\scripts\fetch_windows_tools.ps1
```

### 代码签名说明

仓库已接入免费开源签名流程（SignPath Foundation）和可选 PFX 签名。详见 [`docs/CODE_SIGNING.md`](docs/CODE_SIGNING.md)。

你需要完成的一次性步骤：

1. 在 <https://signpath.io/product/open-source> 申请免费 OSS 签名
2. 批准后把 `SIGNPATH_API_TOKEN`、`SIGNPATH_ORG_ID` 写入 GitHub Actions Secrets
3. 之后 CI 会自动签名 `UsbObliter8.exe` 再打包

在 Secrets 就绪之前，公开构建仍可能未签名，Windows SmartScreen 可能提示未知发布者。Zadig 本身已由上游 EV 签名；`wdi-simple` 上游未签名，用户可仅使用 Zadig。

## 隐私与日志

日志默认写到 `%LOCALAPPDATA%\UsbObliter8\logs\`，可能包含 ECID、USB 实例路径和本机路径，仅用于本地排障，不会自动上传。请勿在公开场合粘贴完整日志。

## 许可与来源

代码基于 [overcast302/usbobliter8](https://github.com/overcast302/usbobliter8)，遵循 MIT License。第三方组件与 patched iBEC 说明见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。Windows 版本的恢复模式命令直接通过 PyUSB/libusb 发送，不再捆绑完整的第三方设备管理套件。
