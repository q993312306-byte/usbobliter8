"""One-click libusbK driver installation for Apple DFU/Recovery devices."""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from ctypes import wintypes
from pathlib import Path

logger = logging.getLogger(__name__)

WDI_DRIVER_TYPE_LIBUSBK = 2

PRODUCT_LABELS = {
    0x1227: "Apple DFU",
    0x1280: "Apple Recovery",
    0x1281: "Apple Recovery",
    0x1282: "Apple Recovery",
    0x1283: "Apple Recovery",
}


def product_label_for_pid(pid: int) -> str:
    return PRODUCT_LABELS.get(pid, f"Apple USB 0x{pid:04X}")


def build_wdi_simple_parameters(
    vid: int,
    pid: int,
    device_name: str,
    *,
    timeout: float = 180.0,
) -> str:
    """Build the elevated wdi-simple command-line parameters."""
    return (
        f'--name "{device_name}" '
        f"--vid 0x{vid:04X} "
        f"--pid 0x{pid:04X} "
        f"--type {WDI_DRIVER_TYPE_LIBUSBK} "
        f"--timeout {int(timeout * 1000)}"
    )


# libwdi error codes (negative) commonly returned as unsigned Win32 exit codes.
_WDI_ERRORS = {
    -1: "输入/输出错误",
    -2: "参数无效",
    -3: "访问被拒绝",
    -4: "设备已断开",
    -5: "未找到设备",
    -6: "资源忙碌",
    -7: "操作超时",
    -9: "有其他安装正在进行",
    -11: "无法获取资源（通常是未获得管理员权限）",
    -14: "用户取消",
    -15: "需要管理员权限",
}


def _tool_dirs() -> list[Path]:
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        # PyInstaller onedir puts some data under _internal; build script also
        # copies Zadig beside the executable.
        return [
            exe_dir / "_internal" / "tools",
            exe_dir / "tools",
        ]
    return [Path(__file__).resolve().parents[1] / "tools"]


def _find_tool(*names: str) -> Path | None:
    for directory in _tool_dirs():
        for name in names:
            candidate = directory / name
            if candidate.is_file():
                return candidate
    return None


def _wdi_simple_path() -> Path | None:
    return _find_tool("wdi-simple.exe")


def zadig_path() -> Path | None:
    return _find_tool("zadig-2.9.exe", "zadig.exe")


def wdi_simple_available() -> bool:
    return _wdi_simple_path() is not None


def ensure_wdi_simple() -> Path | None:
    """Return path to bundled wdi-simple.exe."""
    return _wdi_simple_path()


def is_elevated() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _signed_exit_code(code: int) -> int:
    if code > 0x7FFFFFFF:
        return code - 0x100000000
    return code


def _explain_exit_code(code: int) -> str:
    signed = _signed_exit_code(code)
    if signed == 0:
        return "成功"
    if signed == 1223:
        return "用户取消了 UAC 提权"
    detail = _WDI_ERRORS.get(signed)
    if detail:
        return f"{detail}（错误码 {signed}）"
    return f"退出码 {code}（有符号 {signed}）"


class _SHELLEXECUTEINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("fMask", ctypes.c_ulong),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", ctypes.c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", ctypes.c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIcon", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    ]


def run_elevated(exe: Path, parameters: str, *, timeout: float = 180.0) -> tuple[int, str]:
    """Launch an executable with UAC elevation and wait for it to finish."""
    SEE_MASK_NOCLOSEPROCESS = 0x00000040
    SW_SHOWNORMAL = 1
    INFINITE_SLICE_MS = 500

    info = _SHELLEXECUTEINFO()
    info.cbSize = ctypes.sizeof(_SHELLEXECUTEINFO)
    info.fMask = SEE_MASK_NOCLOSEPROCESS
    info.hwnd = None
    info.lpVerb = "runas"
    info.lpFile = str(exe)
    info.lpParameters = parameters
    info.lpDirectory = str(exe.parent)
    info.nShow = SW_SHOWNORMAL

    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(info)):
        err = ctypes.GetLastError()
        if err == 1223:
            return 1223, "用户取消了 UAC 提权"
        return err or -1, f"ShellExecuteEx 失败（Win32 错误 {err}）"

    handle = info.hProcess
    if not handle:
        # Some ShellExecute implementations return success without a process handle.
        return 0, "已启动（无进程句柄）"

    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            wait = ctypes.windll.kernel32.WaitForSingleObject(handle, INFINITE_SLICE_MS)
            if wait == 0:  # WAIT_OBJECT_0
                exit_code = wintypes.DWORD()
                ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
                return int(exit_code.value), ""
            if wait != 0x00000102:  # WAIT_TIMEOUT
                return -1, f"等待进程结束失败（WaitForSingleObject={wait}）"
        ctypes.windll.kernel32.TerminateProcess(handle, 1)
        return -7, "操作超时"
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)


def install_libusbk_driver(
    vid: int,
    pid: int,
    device_name: str,
    *,
    timeout: float = 180.0,
) -> tuple[bool, str]:
    """Install libusbK driver for the given USB device using elevated wdi-simple.

    Returns (success, message).
    """
    exe = ensure_wdi_simple()
    if exe is None:
        return False, "程序包中未找到 wdi-simple.exe，请重新下载完整程序包。"

    parameters = build_wdi_simple_parameters(
        vid, pid, device_name or product_label_for_pid(pid), timeout=timeout
    )
    logger.info("Running elevated driver installer: %s %s", exe, parameters)

    code, detail = run_elevated(exe, parameters, timeout=timeout)
    logger.info("wdi-simple elevated exit=%s detail=%s", code, detail)
    signed = _signed_exit_code(code)
    if signed == 0:
        return True, "libusbK 驱动安装完成。"
    if signed == 1223:
        return False, "用户取消了 UAC 提权，驱动未安装。"
    explanation = detail or _explain_exit_code(code)
    return False, f"驱动安装失败：{explanation}"


def launch_zadig_elevated() -> tuple[bool, str]:
    """Open bundled Zadig with admin rights as a manual fallback."""
    exe = zadig_path()
    if exe is None:
        return False, "程序包中未找到 Zadig。"
    result = ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        str(exe),
        None,
        str(exe.parent),
        1,
    )
    if result <= 32:
        if result == 1223:
            return False, "用户取消了 UAC 提权。"
        return False, f"启动 Zadig 失败（ShellExecute {result}）。"
    return True, "已启动 Zadig。请选择 Apple DFU 或 Recovery 设备并安装 libusbK。"
