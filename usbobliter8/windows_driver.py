"""Windows PnP diagnostics and conflict-process helpers for Apple USB devices."""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

APPLE_MD_SERVICE_NAME = "Apple Mobile Device Service"
APPLE_MD_LABEL = "Apple Mobile Device 服务"
_APPLE_MD_IMAGES = frozenset({"applemobiledeviceservice.exe", "amdservice.exe"})

# sc.exe START_TYPE numeric → sc config start= token
_SC_START_TYPE_TOKENS = {
    "0": "boot",
    "1": "system",
    "2": "auto",
    "3": "demand",
    "4": "disabled",
}


@dataclass(frozen=True)
class DriverInfo:
    name: str
    instance_id: str
    service: str
    provider: str
    version: str

    @property
    def product_id(self) -> str:
        marker = "PID_"
        upper = self.instance_id.upper()
        return upper.split(marker, 1)[1][:4] if marker in upper else ""

    @property
    def libusb_compatible(self) -> bool:
        return self.service.lower() in {"libusbk", "winusb", "libusb0"}

    @property
    def recommended(self) -> bool:
        return self.service.lower() == "libusbk"


RECOVERY_PRODUCT_IDS = ("1280", "1281", "1282", "1283")


def preferred_driver(
    drivers: list[DriverInfo],
    *,
    recovery_waiting: bool = False,
) -> DriverInfo | None:
    """Pick the DFU/Recovery driver row that should drive UI status."""
    if not drivers:
        return None
    if recovery_waiting:
        for pid in RECOVERY_PRODUCT_IDS:
            match = next((item for item in drivers if item.product_id == pid), None)
            if match is not None:
                return match
    dfu = next((item for item in drivers if item.product_id == "1227"), None)
    if dfu is not None:
        return dfu
    for pid in RECOVERY_PRODUCT_IDS:
        match = next((item for item in drivers if item.product_id == pid), None)
        if match is not None:
            return match
    return drivers[0]


@dataclass(frozen=True)
class ConflictProcess:
    image: str
    pid: int
    label: str


@dataclass(frozen=True)
class AmdServiceControlResult:
    ok: bool
    reason: str = ""
    needs_elevation: bool = False
    previous_start_type: str | None = None
    service_present: bool = True


@dataclass
class ConflictCleanupResult:
    closed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    reason: str = ""
    needs_elevation: bool = False
    amd_previous_start_type: str | None = None

    def __iter__(self):
        """Backward-compatible unpacking: closed, failed = result """
        yield self.closed
        yield self.failed


_SCRIPT = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$ErrorActionPreference = 'SilentlyContinue'
$patterns = @(
  'USB\VID_05AC&PID_1227*',
  'USB\VID_05AC&PID_1280*',
  'USB\VID_05AC&PID_1281*',
  'USB\VID_05AC&PID_1282*',
  'USB\VID_05AC&PID_1283*'
)
$targets = Get-PnpDevice -PresentOnly -InstanceId $patterns
$result = foreach ($d in $targets) {
  $properties = Get-PnpDeviceProperty -InstanceId $d.InstanceId
  function Read-Prop([string]$key) {
    $p = $properties | Where-Object KeyName -eq $key | Select-Object -First 1
    if ($null -ne $p) { return [string]$p.Data }
    return ''
  }
  [PSCustomObject]@{
    name = [string]$d.FriendlyName
    instance_id = [string]$d.InstanceId
    service = Read-Prop 'DEVPKEY_Device_Service'
    provider = Read-Prop 'DEVPKEY_Device_DriverProvider'
    version = Read-Prop 'DEVPKEY_Device_DriverVersion'
  }
}
@($result) | ConvertTo-Json -Compress
"""


def inspect_apple_usb_drivers(timeout: float = 8.0) -> list[DriverInfo]:
    if sys.platform != "win32":
        return []
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=creationflags,
            check=False,
        )
        if completed.returncode != 0 or not completed.stdout.strip():
            return []
        data = json.loads(completed.stdout)
        if isinstance(data, dict):
            data = [data]
        return [
            DriverInfo(
                str(item.get("name") or "Apple USB Device"),
                str(item.get("instance_id") or ""),
                str(item.get("service") or ""),
                str(item.get("provider") or ""),
                str(item.get("version") or ""),
            )
            for item in data
        ]
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return []


# Broad set of tools that commonly hold Apple DFU/Recovery exclusively.
_CONFLICTING_APPS = {
    "shalou.exe": "沙漏验机",
    "itunes.exe": "iTunes",
    "applemobiledeviceservice.exe": APPLE_MD_LABEL,
    "amdservice.exe": APPLE_MD_LABEL,
    "apsdaemon.exe": "Apple 推送服务",
    "3utools.exe": "3uTools/爱思助手",
    "i4tools.exe": "爱思助手",
    "i4tools64.exe": "爱思助手",
    "i4assistant.exe": "爱思助手",
    "irecovery.exe": "irecovery",
    "idevicerestore.exe": "idevicerestore",
    "idevice_id.exe": "libimobiledevice",
    "ideviceinfo.exe": "libimobiledevice",
    "bobik-eraser.exe": "bobik-eraser",
    "usbliter8.exe": "usbliter8",
    "usbliter8ctl.exe": "usbliter8ctl",
    "checkra1n.exe": "checkra1n",
    "palera1n.exe": "palera1n",
    "futurerestore.exe": "futurerestore",
    "3utoolshelper.exe": "3uTools 助手",
    "ifixxxx.exe": "爱思相关工具",
    "sunloginclient.exe": "向日葵",
    "todesk.exe": "ToDesk",
}


def _creationflags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _quote_win_arg(arg: str) -> str:
    if not arg:
        return '""'
    if re.search(r'[\s"]', arg):
        return '"' + arg.replace('"', '\\"') + '"'
    return arg


def _run_sc(args: list[str], *, timeout: float = 8.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["sc.exe", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=_creationflags(),
        check=False,
    )


def _sc_output(completed: subprocess.CompletedProcess[str]) -> str:
    return ((completed.stdout or "") + (completed.stderr or "")).strip()


def _is_access_denied(completed: subprocess.CompletedProcess[str]) -> bool:
    text = _sc_output(completed).lower()
    return completed.returncode in {5, 1058} or "access is denied" in text or "拒绝访问" in text


def query_apple_md_service_state(timeout: float = 5.0) -> str | None:
    """Return STOPPED/RUNNING/START_PENDING/... or None if service is absent."""
    if sys.platform != "win32":
        return None
    try:
        completed = _run_sc(["query", APPLE_MD_SERVICE_NAME], timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    output = _sc_output(completed)
    if completed.returncode == 1060 or "1060" in output:
        return None
    match = re.search(r"STATE\s*:\s*\d+\s+(\w+)", output, re.IGNORECASE)
    if match:
        return match.group(1).upper()
    if completed.returncode != 0:
        return None
    return "UNKNOWN"


def query_apple_md_service_start_type(timeout: float = 5.0) -> str | None:
    """Return sc config token (auto/demand/disabled/...) or None if absent."""
    if sys.platform != "win32":
        return None
    try:
        completed = _run_sc(["qc", APPLE_MD_SERVICE_NAME], timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    output = _sc_output(completed)
    if completed.returncode == 1060 or "1060" in output:
        return None
    match = re.search(r"START_TYPE\s*:\s*(\d+)", output, re.IGNORECASE)
    if not match:
        return None
    return _SC_START_TYPE_TOKENS.get(match.group(1))


def apple_md_process_running(timeout: float = 5.0) -> bool:
    """True if AppleMobileDeviceService.exe (or amdservice.exe) is listed."""
    if sys.platform != "win32":
        return False
    try:
        completed = subprocess.run(
            ["tasklist.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_creationflags(),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    for row in csv.reader(io.StringIO(completed.stdout or "")):
        if not row:
            continue
        if row[0].strip().lower() in _APPLE_MD_IMAGES:
            return True
    return False


def apple_md_service_blocking(timeout: float = 5.0) -> bool:
    """True when the AMD Windows service or its process still holds the machine."""
    state = query_apple_md_service_state(timeout=timeout)
    if state and state not in {"STOPPED", "STOP_PENDING"}:
        return True
    return apple_md_process_running(timeout=timeout)


def _wait_until_amd_gone(timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not apple_md_service_blocking(timeout=3.0):
            return True
        time.sleep(0.35)
    return not apple_md_service_blocking(timeout=3.0)


def _amd_stop_script(temporary_start_type: str) -> str:
    """config → stop → settle → taskkill (blocks AUTO respawn before stop)."""
    return (
        f'sc.exe config {_quote_win_arg(APPLE_MD_SERVICE_NAME)} start= {temporary_start_type} & '
        f'sc.exe stop {_quote_win_arg(APPLE_MD_SERVICE_NAME)} & '
        "timeout /t 2 /nobreak >nul & "
        "taskkill.exe /IM AppleMobileDeviceService.exe /F /T >nul 2>&1 & "
        "taskkill.exe /IM amdservice.exe /F /T >nul 2>&1 & "
        "exit /b 0"
    )


def _elevated_amd_stop_bundle(temporary_start_type: str, *, timeout: float = 45.0) -> tuple[int, str]:
    """Demote + stop AMD service and force-kill leftovers via one elevated cmd."""
    from .driver_installer import run_elevated

    comspec = Path(os.environ.get("ComSpec", r"C:\Windows\System32\cmd.exe"))
    script = _amd_stop_script(temporary_start_type)
    logger.info("Elevated AMD service stop: %s", script)
    return run_elevated(comspec, f"/c {script}", timeout=timeout)


def _run_amd_stop_in_process(temporary_start_type: str) -> None:
    """Already-admin path: same sequence without a second UAC prompt."""
    creationflags = _creationflags()
    subprocess.run(
        ["cmd.exe", "/c", _amd_stop_script(temporary_start_type)],
        capture_output=True,
        timeout=45.0,
        creationflags=creationflags,
        check=False,
    )


def stop_apple_mobile_device_service(
    *,
    elevate: bool = False,
    temporary_start_type: str = "disabled",
    wait_timeout: float = 10.0,
) -> AmdServiceControlResult:
    """Disable start type, stop Apple Mobile Device Service, wait for exit.

    Returns clear failure reasons. When non-admin stop is denied, ``needs_elevation``
    is True and ``reason`` includes「需要管理员权限」.
    """
    if sys.platform != "win32":
        return AmdServiceControlResult(ok=True, service_present=False)

    if temporary_start_type not in {"boot", "system", "auto", "demand", "disabled"}:
        temporary_start_type = "disabled"

    state = query_apple_md_service_state()
    previous = query_apple_md_service_start_type()
    service_present = state is not None or previous is not None

    if not service_present and not apple_md_process_running():
        return AmdServiceControlResult(ok=True, service_present=False)

    if elevate:
        from .driver_installer import is_elevated

        detail = ""
        try:
            if is_elevated():
                _run_amd_stop_in_process(temporary_start_type)
                code = 0
            else:
                code, detail = _elevated_amd_stop_bundle(temporary_start_type)
        except OSError as exc:
            return AmdServiceControlResult(
                ok=False,
                reason=f"提权停止 Apple Mobile Device Service 失败：{exc}",
                needs_elevation=False,
                previous_start_type=previous,
                service_present=service_present,
            )
        if code == 1223:
            return AmdServiceControlResult(
                ok=False,
                reason="用户取消了 UAC 提权，无法停止 Apple Mobile Device Service（需要管理员权限）",
                needs_elevation=True,
                previous_start_type=previous,
                service_present=service_present,
            )
        if code not in {0, None} and detail and "取消" in detail:
            return AmdServiceControlResult(
                ok=False,
                reason=detail,
                needs_elevation=True,
                previous_start_type=previous,
                service_present=service_present,
            )
        gone = _wait_until_amd_gone(timeout=wait_timeout)
        if gone:
            return AmdServiceControlResult(
                ok=True,
                reason="",
                previous_start_type=previous,
                service_present=service_present,
            )
        return AmdServiceControlResult(
            ok=False,
            reason=(
                "已提权仍无法停止 Apple Mobile Device Service"
                + (f"：{detail}" if detail else "")
            ),
            needs_elevation=False,
            previous_start_type=previous,
            service_present=service_present,
        )

    # Non-elevated: demote first (blocks respawn), then stop, then wait.
    if service_present and previous and previous != temporary_start_type:
        try:
            cfg = _run_sc(
                ["config", APPLE_MD_SERVICE_NAME, "start=", temporary_start_type],
                timeout=8.0,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return AmdServiceControlResult(
                ok=False,
                reason=f"调整 Apple Mobile Device Service 启动类型失败：{exc}",
                needs_elevation=True,
                previous_start_type=previous,
                service_present=service_present,
            )
        if cfg.returncode != 0:
            if _is_access_denied(cfg):
                return AmdServiceControlResult(
                    ok=False,
                    reason="无法临时调整 Apple Mobile Device Service 启动类型：需要管理员权限",
                    needs_elevation=True,
                    previous_start_type=previous,
                    service_present=service_present,
                )
            logger.warning("sc config AMD rc=%s out=%s", cfg.returncode, _sc_output(cfg))

    if state and state not in {"STOPPED"}:
        try:
            stop_result = _run_sc(["stop", APPLE_MD_SERVICE_NAME], timeout=8.0)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return AmdServiceControlResult(
                ok=False,
                reason=f"停止 Apple Mobile Device Service 失败：{exc}",
                needs_elevation=True,
                previous_start_type=previous,
                service_present=service_present,
            )
        # 1062 = service has not been started → already stopped enough.
        if stop_result.returncode not in {0, 1062}:
            logger.warning(
                "sc stop AMD failed rc=%s out=%s",
                stop_result.returncode,
                _sc_output(stop_result),
            )
            if _is_access_denied(stop_result):
                return AmdServiceControlResult(
                    ok=False,
                    reason="无法停止 Apple Mobile Device Service：需要管理员权限",
                    needs_elevation=True,
                    previous_start_type=previous,
                    service_present=service_present,
                )

    if _wait_until_amd_gone(timeout=wait_timeout):
        return AmdServiceControlResult(
            ok=True,
            previous_start_type=previous,
            service_present=service_present,
        )

    # Leftover process: try non-elevated taskkill, then report elevation need.
    try:
        subprocess.run(
            ["taskkill.exe", "/IM", "AppleMobileDeviceService.exe", "/F", "/T"],
            capture_output=True,
            timeout=8.0,
            creationflags=_creationflags(),
            check=False,
        )
        subprocess.run(
            ["taskkill.exe", "/IM", "amdservice.exe", "/F", "/T"],
            capture_output=True,
            timeout=8.0,
            creationflags=_creationflags(),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass

    if _wait_until_amd_gone(timeout=min(4.0, wait_timeout)):
        return AmdServiceControlResult(
            ok=True,
            previous_start_type=previous,
            service_present=service_present,
        )

    return AmdServiceControlResult(
        ok=False,
        reason="无法停止 Apple Mobile Device Service：需要管理员权限（Access Denied）",
        needs_elevation=True,
        previous_start_type=previous,
        service_present=service_present,
    )


def restore_apple_mobile_device_service(
    previous_start_type: str | None,
    *,
    elevate: bool = False,
) -> tuple[bool, str]:
    """Restore AMD service start type after erase. Does not auto-start the service."""
    if sys.platform != "win32" or not previous_start_type:
        return True, ""
    if previous_start_type not in {"boot", "system", "auto", "demand", "disabled"}:
        return False, f"未知启动类型：{previous_start_type}"

    if elevate:
        from .driver_installer import run_elevated

        comspec = Path(os.environ.get("ComSpec", r"C:\Windows\System32\cmd.exe"))
        script = (
            f'sc.exe config {_quote_win_arg(APPLE_MD_SERVICE_NAME)} '
            f"start= {previous_start_type} & exit /b %ERRORLEVEL%"
        )
        code, detail = run_elevated(comspec, f"/c {script}", timeout=30.0)
        if code == 1223:
            return False, "用户取消了 UAC 提权，未能恢复 Apple Mobile Device Service 启动类型"
        if code != 0:
            return False, detail or f"恢复启动类型失败（退出码 {code}）"
        return True, ""

    try:
        completed = _run_sc(
            ["config", APPLE_MD_SERVICE_NAME, "start=", previous_start_type],
            timeout=8.0,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if completed.returncode == 0:
        return True, ""
    if _is_access_denied(completed):
        return False, "恢复 Apple Mobile Device Service 启动类型失败：需要管理员权限"
    return False, _sc_output(completed) or f"sc config 失败（{completed.returncode}）"


def list_conflicting_usb_processes(timeout: float = 5.0) -> list[ConflictProcess]:
    """Return detailed conflict process records."""
    if sys.platform != "win32":
        return []
    creationflags = _creationflags()
    try:
        completed = subprocess.run(
            ["tasklist.exe", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=creationflags,
            check=False,
        )
        conflicts: list[ConflictProcess] = []
        seen: set[tuple[str, int]] = set()
        for row in csv.reader(io.StringIO(completed.stdout)):
            if len(row) < 2:
                continue
            image = row[0].strip().lower()
            try:
                pid = int(row[1])
            except ValueError:
                continue
            label = _CONFLICTING_APPS.get(image)
            if image == "usbobliter8.exe" and pid != os.getpid():
                label = "另一个 UsbObliter8 实例"
            if not label:
                continue
            key = (label, pid)
            if key in seen:
                continue
            seen.add(key)
            conflicts.append(ConflictProcess(image, pid, label))
        return conflicts
    except (OSError, subprocess.TimeoutExpired):
        return []


def conflicting_usb_processes(timeout: float = 5.0) -> list[str]:
    """Return unique user-facing names of apps likely to claim Apple USB."""
    labels: list[str] = []
    for item in list_conflicting_usb_processes(timeout=timeout):
        if item.label not in labels:
            labels.append(item.label)
    # Surface the Windows service even when tasklist missed the image.
    if apple_md_service_blocking(timeout=timeout) and APPLE_MD_LABEL not in labels:
        labels.insert(0, APPLE_MD_LABEL)
    return labels


def terminate_conflicting_usb_processes(
    timeout: float = 8.0,
    *,
    elevate_amd: bool = False,
) -> ConflictCleanupResult:
    """Force-close conflicting processes. Stops Apple Mobile Device Service first.

    Returns ``ConflictCleanupResult`` (also unpacks as ``closed, failed``).
    """
    result = ConflictCleanupResult()
    if sys.platform != "win32":
        return result

    # Disable start type first so AUTO cannot respawn during erase.
    amd = stop_apple_mobile_device_service(
        elevate=elevate_amd,
        temporary_start_type="disabled",
    )
    result.amd_previous_start_type = amd.previous_start_type
    if amd.ok:
        if amd.service_present or amd.previous_start_type:
            if APPLE_MD_LABEL not in result.closed:
                result.closed.append(APPLE_MD_LABEL)
    else:
        if APPLE_MD_LABEL not in result.failed:
            result.failed.append(APPLE_MD_LABEL)
        result.reason = amd.reason or "无法停止 Apple Mobile Device Service"
        result.needs_elevation = amd.needs_elevation
        # Still attempt other process kills, but AMD failure blocks erase in UI.

    conflicts = [
        item
        for item in list_conflicting_usb_processes(timeout=5.0)
        if item.image not in _APPLE_MD_IMAGES
    ]
    for item in conflicts:
        try:
            completed = subprocess.run(
                ["taskkill.exe", "/PID", str(item.pid), "/F", "/T"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=_creationflags(),
                check=False,
            )
            if completed.returncode == 0:
                if item.label not in result.closed:
                    result.closed.append(item.label)
                logger.info("Terminated conflicting process %s pid=%s", item.image, item.pid)
            else:
                if item.label not in result.failed and item.label not in result.closed:
                    result.failed.append(item.label)
                logger.warning(
                    "Failed to terminate %s pid=%s: %s",
                    item.image,
                    item.pid,
                    (completed.stdout + completed.stderr).strip(),
                )
        except (OSError, subprocess.TimeoutExpired) as exc:
            if item.label not in result.failed and item.label not in result.closed:
                result.failed.append(item.label)
            logger.warning("Exception terminating %s pid=%s: %s", item.image, item.pid, exc)

    # Final gate: AMD must not still be blocking.
    if apple_md_service_blocking(timeout=3.0):
        if APPLE_MD_LABEL not in result.failed:
            result.failed.append(APPLE_MD_LABEL)
        if APPLE_MD_LABEL in result.closed:
            result.closed = [label for label in result.closed if label != APPLE_MD_LABEL]
        if not result.reason:
            result.reason = "Apple Mobile Device Service 仍在运行：需要管理员权限"
        result.needs_elevation = True

    return result
