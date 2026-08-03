#!/usr/bin/env python3
"""Windows entry point for usbobliter8."""

from __future__ import annotations

import json
import sys
import ctypes
from dataclasses import asdict

from usbobliter8.core import probe_dfu_device, run_self_test, usb_debug_info

_mutex_handle = None


def _acquire_single_instance() -> bool:
    global _mutex_handle
    if sys.platform != "win32":
        return True
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    _mutex_handle = kernel32.CreateMutexW(None, True, "Local\\UsbObliter8.Windows11.SingleInstance")
    if not _mutex_handle:
        return False
    if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        ctypes.windll.user32.MessageBoxW(
            None,
            "UsbObliter8 已经在运行。请关闭旧窗口后再启动。",
            "UsbObliter8",
            0x30,
        )
        return False
    return True


def main() -> int:
    if "--self-test" in sys.argv:
        result = run_self_test()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    if "--probe" in sys.argv:
        print(json.dumps(asdict(probe_dfu_device()), ensure_ascii=False, indent=2))
        return 0
    if "--usb-debug" in sys.argv:
        info = usb_debug_info()
        text = json.dumps(info, ensure_ascii=False, indent=2)
        try:
            from usbobliter8.ui import _log_directory

            log_file = _log_directory() / "usb-debug.json"
            log_file.write_text(text, encoding="utf-8")
            print(f"USB debug written to: {log_file}")
        except Exception:
            pass
        print(text)
        return 0

    if not _acquire_single_instance():
        return 2

    from usbobliter8.ui import run_app

    return run_app()


if __name__ == "__main__":
    raise SystemExit(main())
