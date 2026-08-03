# UsbObliter8 · Windows 11 Edition

面向 Windows 11 的 A12/A13 iOS 设备完整擦除工具。程序上传经过修补的 iBEC，随后调用 iOS 内置的“抹掉所有内容”流程。

> 仅可用于本人所有或已获得设备所有者明确授权的设备。本工具不会绕过、移除或规避 Apple 激活锁。

## Windows 11 改进

- 显式加载随程序分发的 `libusb-1.0.dll`，不依赖系统 DLL 搜索路径
- 检测 DFU 与 Recovery/iBoot 当前绑定的 Windows 驱动
- 内置官方签名的 Zadig 2.9，可从“驱动帮助”直接启动并默认选择 libusbK
- 单实例运行，并在擦除前阻止沙漏验机、爱思助手、iTunes 等竞争 USB 的程序
- 针对 `libusbK`、普通 DFU、PWND DFU 和不支持设备给出明确状态
- iBEC 重枚举后最长等待 5 分钟，允许用户为 Recovery/iBoot 切换驱动后自动继续
- 上传前重新核验 ECID、PWND 状态、设备型号和载荷
- 永久擦除前要求所有权确认并输入 `ERASE`
- 本地记录诊断日志，不收集或上传任何数据
- 采用 PyInstaller 目录模式，降低单文件自解压带来的启动和杀软误报问题

## 使用方法

1. 使用 [usbliter8](https://github.com/prdgmshift/usbliter8) 和所需硬件，使受支持设备进入 PWND DFU。
2. 在 Zadig 中启用 **Options → List All Devices**。
3. 选择 **Apple Mobile Device (DFU Mode)**，将驱动切换为 **libusbK**。不要误选键盘、鼠标或其他 USB 设备。
4. 启动 UsbObliter8，确认设备名称、PWND 状态和 ECID。
5. 点击“擦除设备”，阅读警告并完成二次确认。
6. 如果程序停在“等待恢复模式驱动”，再次打开 Zadig，为 **Apple Recovery (iBoot)** 安装 `libusbK`；程序会自动继续。

驱动切换可能暂时影响 Apple Devices/iTunes 对设备的识别。需要恢复时，可在 Windows 设备管理器中卸载对应设备驱动，然后重新连接并安装 Apple 驱动。

## 从源码运行

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe main.py
```

## 测试与构建

```powershell
.\scripts\build_windows.ps1
```

构建脚本会运行测试、生成 `dist/UsbObliter8/` 目录版程序，并创建：

- `release/UsbObliter8-1.2.7-Windows-x64-Portable.zip`
- `release/SHA256SUMS.txt`
- 若安装了 Inno Setup 6，还会生成 Windows 安装程序

对构建目录运行非破坏性自检：

```powershell
.\dist\UsbObliter8\UsbObliter8.exe --self-test
```

## 许可与来源

代码基于 [overcast302/usbobliter8](https://github.com/overcast302/usbobliter8)，遵循 MIT License。Qt for Python（PySide6）按 LGPLv3/GPLv3 许可分发；`libusb-package` 采用 Apache-2.0，libusb 采用 LGPL-2.1-or-later。Windows 版本的恢复模式命令直接通过 PyUSB/libusb 发送，不再捆绑完整的第三方设备管理套件。
