# Windows build tools

这些工具在构建时由 `scripts/build_windows.ps1` 下载并校验，**不**提交到 Git（见 `.gitignore`）。

| 文件 | 来源 | 校验 |
|---|---|---|
| `zadig-2.9.exe` | [libwdi v1.5.1](https://github.com/pbatard/libwdi/releases/tag/v1.5.1) | SHA-256 + Authenticode |
| `ZADIG-LICENSE.txt` | 同上仓库 `COPYING` | — |
| `wdi-simple.exe` | [raspberrypi/usbboot @ b6241dc](https://github.com/raspberrypi/usbboot/tree/b6241dc308e909f7e3065721131dd17a320fe598/win32/redist) | SHA-256（上游未提供 Authenticode） |
| `WDI-SIMPLE-LICENSE.txt` | usbboot `win32/LICENSE.txt`（GPL-3.0） | — |
| `zadig.ini` | 仓库内 `packaging/zadig.ini` | — |

离线构建时，可手动将上述文件放入本目录后再运行构建脚本。

> `wdi-simple.exe` 用于一键安装 libusbK。若你不信任该未签名二进制，可删除它并仅使用官方签名的 Zadig 手动装驱动。
