# Third-party notices

UsbObliter8 Windows builds include or depend on the following components.

## Runtime / packaging

- **Qt for Python / PySide6 Essentials** — Copyright The Qt Company Ltd. and contributors. Licensed under LGPL-3.0-only or GPL-2.0-only/GPL-3.0-only, with Qt commercial licensing alternatives. Source: <https://code.qt.io/cgit/pyside/pyside-setup.git/>.
- **libusb** — Copyright libusb contributors. Licensed under LGPL-2.1-or-later. Source: <https://github.com/libusb/libusb>.
- **libusb-package** — Copyright Chris Reed and contributors. Python packaging code licensed under Apache-2.0. Source: <https://github.com/pyocd/libusb-package>.
- **PyUSB** — Copyright PyUSB contributors. Licensed under BSD-3-Clause. Source: <https://github.com/pyusb/pyusb>.
- **PyInstaller** — Copyright PyInstaller Development Team. Bootloader exception applies to generated executables. Source: <https://github.com/pyinstaller/pyinstaller>.

## Windows driver helpers

- **Zadig 2.9 / libwdi 1.5.1** — Copyright Pete Batard and contributors. Zadig is licensed under GPL-3.0; libwdi is licensed under LGPL-3.0-or-later. The official EV-signed binary is redistributed unmodified. Source: <https://github.com/pbatard/libwdi/tree/v1.5.1>. License copy: `tools/ZADIG-LICENSE.txt`.
- **wdi-simple.exe** — Redistributed from [raspberrypi/usbboot](https://github.com/raspberrypi/usbboot) commit `b6241dc308e909f7e3065721131dd17a320fe598` (`win32/redist/wdi-simple.exe`). Upstream ships this helper under GPL-3.0; it is **not** Authenticode-signed. UsbObliter8 pins the binary by SHA-256 at build time. License copy: `tools/WDI-SIMPLE-LICENSE.txt`. If you prefer not to use this unsigned helper, delete it and install drivers only with the signed Zadig binary.

## LGPL compliance (practical notes)

UsbObliter8 dynamically loads PySide6 / libusb as redistributed shared libraries. Corresponding source for those projects is available at the links above. You may replace the bundled LGPL libraries with compatible versions of your own build; the application code of UsbObliter8 itself remains under the MIT License in `LICENSE`.

## Apple firmware payloads

The `boot/iBEC.*.RELEASE.patched` files are modified Apple iBoot/iBEC images used only to enter a recovery environment that can trigger iOS’s built-in obliteration flow.

- They are **not** owned by this project and are provided solely to support device-owner erasure workflows.
- This project does **not** claim copyright over Apple firmware.
- Redistributors should ensure their use complies with applicable law and Apple’s terms in their jurisdiction.
- These payloads do **not** bypass Activation Lock / Find My.

## Project lineage

Application code is based on [overcast302/usbobliter8](https://github.com/overcast302/usbobliter8) and remains under the MIT License.
