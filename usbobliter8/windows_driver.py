"""Windows PnP diagnostics and conflict-process helpers for Apple USB devices."""

from __future__ import annotations

import csv
import io
import json
import logging
import os
import subprocess
import sys
from dataclasses import dataclass

logger = logging.getLogger(__name__)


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


@dataclass(frozen=True)
class ConflictProcess:
    image: str
    pid: int
    label: str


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
    "applemobiledeviceservice.exe": "Apple Mobile Device 服务",
    "amdservice.exe": "Apple Mobile Device 服务",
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


def list_conflicting_usb_processes(timeout: float = 5.0) -> list[ConflictProcess]:
    """Return detailed conflict process records."""
    if sys.platform != "win32":
        return []
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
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
    return labels


def terminate_conflicting_usb_processes(timeout: float = 8.0) -> tuple[list[str], list[str]]:
    """Force-close conflicting processes. Returns (closed_labels, failed_labels)."""
    if sys.platform != "win32":
        return [], []
    conflicts = list_conflicting_usb_processes(timeout=5.0)
    if not conflicts:
        return [], []

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    closed: list[str] = []
    failed: list[str] = []
    for item in conflicts:
        try:
            completed = subprocess.run(
                ["taskkill.exe", "/PID", str(item.pid), "/F", "/T"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=creationflags,
                check=False,
            )
            if completed.returncode == 0:
                if item.label not in closed:
                    closed.append(item.label)
                logger.info("Terminated conflicting process %s pid=%s", item.image, item.pid)
            else:
                if item.label not in failed and item.label not in closed:
                    failed.append(item.label)
                logger.warning(
                    "Failed to terminate %s pid=%s: %s",
                    item.image,
                    item.pid,
                    (completed.stdout + completed.stderr).strip(),
                )
        except (OSError, subprocess.TimeoutExpired) as exc:
            if item.label not in failed and item.label not in closed:
                failed.append(item.label)
            logger.warning("Exception terminating %s pid=%s: %s", item.image, item.pid, exc)

    # Apple Mobile Device Service may respawn; try stopping the Windows service too.
    if any("Apple Mobile Device" in label for label in closed + failed):
        try:
            subprocess.run(
                ["sc.exe", "stop", "Apple Mobile Device Service"],
                capture_output=True,
                timeout=5,
                creationflags=creationflags,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass

    return closed, failed
