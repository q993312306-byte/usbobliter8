"""USB detection and the narrowly scoped device-erasure workflow."""

from __future__ import annotations

import functools
import hashlib
import logging
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

import usb
import usb.core
import usb.util

APPLE_VENDOR_ID = 0x05AC
DFU_PRODUCT_ID = 0x1227
RECOVERY_PRODUCT_IDS = (0x1280, 0x1281, 0x1282, 0x1283)
DFU_DNLOAD = 1
DFU_ABORT = 4
CUSTOM_BOOT = 8
DFU_REQUEST_TYPE = 0x21
DFU_TRANSFER_SIZE = 0x800

SUPPORTED_CPIDS = {"0x8020", "0x8030"}

# (CPID, BDID) -> (friendly name, patched iBEC codename)
DEVICES = {
    ("0x8020", 0x0A): ("iPhone XS Max", "d331"),
    ("0x8020", 0x0C): ("iPhone XR", "n841"),
    ("0x8020", 0x0E): ("iPhone XS", "d321"),
    ("0x8020", 0x1A): ("iPhone XS Max", "d331p"),
    ("0x8020", 0x14): ("iPad mini 5", "j210"),
    ("0x8020", 0x16): ("iPad mini 5", "j210"),
    ("0x8020", 0x1C): ("iPad Air 3", "j217"),
    ("0x8020", 0x1E): ("iPad Air 3", "j217"),
    ("0x8020", 0x24): ("iPad（第 8 代）", "ipad11b"),
    ("0x8020", 0x26): ("iPad（第 8 代）", "ipad11b"),
    ("0x8030", 0x02): ("iPhone 11 Pro Max", "d431"),
    ("0x8030", 0x04): ("iPhone 11", "n104"),
    ("0x8030", 0x06): ("iPhone 11 Pro", "d421"),
    ("0x8030", 0x10): ("iPhone SE（第 2 代）", "d79"),
}

APP_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
IBEC_DIR = APP_ROOT / "boot"

logger = logging.getLogger(__name__)


class EraseError(RuntimeError):
    """An expected workflow failure with a stable, user-facing error code."""

    def __init__(self, code: str, message: str, *, upload_offset: int = 0):
        super().__init__(message)
        self.code = code
        self.upload_offset = upload_offset


@dataclass(frozen=True)
class DeviceSnapshot:
    state: Literal[
        "ready", "no_device", "no_backend", "driver_blocked", "unsupported", "not_pwned"
    ]
    present: bool = False
    name: str = ""
    serial: str = ""
    cpid: str | None = None
    bdid: str | None = None
    ecid: int | None = None
    codename: str | None = None
    pwned: bool = False
    payload_available: bool = False
    detail: str = ""

    @property
    def can_erase(self) -> bool:
        return self.state == "ready" and self.pwned and self.payload_available

    @property
    def ecid_display(self) -> str:
        return f"{self.ecid:016X}" if self.ecid is not None else "—"


def serial_field(serial: str | None, key: str) -> str | None:
    for part in (serial or "").split():
        if part.startswith(f"{key}:"):
            return part.split(":", 1)[1]
    return None


def _ensure_usb_configuration(dev) -> None:
    """Select a configuration when the Windows backend has not done so yet."""
    try:
        dev.get_active_configuration()
        return
    except usb.core.USBError:
        pass
    try:
        dev.set_configuration()
    except usb.core.USBError:
        # Already configured / busy; later transfers may still succeed.
        pass


def _decode_string_descriptor(raw) -> str:
    if raw is None or len(raw) < 4:
        return ""
    length = raw[0] & 0xFE
    if length < 4:
        return ""
    return bytes(raw[2:length]).decode("utf-16-le", errors="ignore")


def _read_string_descriptor(dev, index: int, langid: int) -> str:
    """Read a USB string descriptor without consulting the langid table."""
    if not index:
        return ""
    raw = dev.ctrl_transfer(
        usb.util.build_request_type(
            usb.util.CTRL_IN,
            usb.util.CTRL_TYPE_STANDARD,
            usb.util.CTRL_RECIPIENT_DEVICE,
        ),
        0x06,
        (0x03 << 8) | index,
        langid,
        255,
        1000,
    )
    return _decode_string_descriptor(raw)


def read_usb_serial(dev) -> str:
    """Read an Apple serial descriptor with Windows/libusbK fallbacks.

    Some libusbK/PyInstaller combinations return an empty language-ID table even
    though descriptor 6 is readable. Apple DFU uses the standard US-English
    language ID, so retrying it explicitly avoids the false "no langid" error.
    """
    errors: list[Exception] = []
    _ensure_usb_configuration(dev)

    try:
        serial = dev.serial_number or ""
        if serial:
            return serial
    except Exception as exc:
        errors.append(exc)

    index = int(getattr(dev, "iSerialNumber", 0) or 0)
    if index:
        for langid in (0x0409, 0):
            try:
                serial = usb.util.get_string(dev, index, langid=langid) or ""
                if serial:
                    return serial
            except Exception as exc:
                errors.append(exc)
            try:
                serial = _read_string_descriptor(dev, index, langid)
                if serial:
                    return serial
            except Exception as exc:
                errors.append(exc)

    if errors:
        raise errors[0]
    raise ValueError("USB serial string descriptor is empty")


_PNP_SERIAL_CACHE: dict[int, tuple[float, str | None]] = {}
_PNP_SERIAL_TTL_SECONDS = 2.0


def serial_from_windows_pnp(product_id: int, *, use_cache: bool = True) -> str | None:
    """Recover the Apple DFU/Recovery serial from the Windows PnP instance ID."""
    if sys.platform != "win32":
        return None
    now = time.monotonic()
    if use_cache:
        cached = _PNP_SERIAL_CACHE.get(product_id)
        if cached and now - cached[0] < _PNP_SERIAL_TTL_SECONDS:
            return cached[1]
    try:
        from .windows_driver import inspect_apple_usb_drivers
    except Exception:
        return None

    pid = f"{product_id:04X}"
    matches: list[str] = []
    for info in inspect_apple_usb_drivers():
        if info.product_id.upper() != pid:
            continue
        upper = (info.instance_id or "").upper()
        if "\\" not in upper:
            continue
        serial = upper.split("\\", 2)[-1].replace("_", " ")
        if "ECID:" in serial:
            matches.append(serial)
    result = matches[0] if len(matches) == 1 else None
    _PNP_SERIAL_CACHE[product_id] = (now, result)
    return result


def read_device_serial(
    dev,
    *,
    product_id: int | None = None,
    prefer_pnp: bool = False,
) -> str:
    """Read device serial via USB, with optional Windows PnP preference.

    On Windows + libusbK, failed string-descriptor probes can stall the control
    pipe and make the subsequent DFU upload fail with Errno 5. Preferring PnP
    avoids that traffic when identity is already available from the OS.
    """
    pid = product_id if product_id is not None else int(getattr(dev, "idProduct", 0) or 0)
    if prefer_pnp and pid:
        pnp_serial = serial_from_windows_pnp(pid)
        if pnp_serial:
            return pnp_serial
    try:
        return read_usb_serial(dev)
    except Exception as usb_exc:
        pnp_serial = serial_from_windows_pnp(pid) if pid else None
        if pnp_serial:
            logger.warning(
                "USB string descriptor unavailable (%s); using Windows PnP serial",
                usb_exc,
            )
            return pnp_serial
        raise


def identify(cpid_key: str | None, bdid_raw: str | None):
    try:
        return DEVICES.get((cpid_key, int(bdid_raw, 16)))
    except (ValueError, TypeError):
        return None


def ibec_path_for(codename: str) -> Path:
    return IBEC_DIR / f"iBEC.{codename}.RELEASE.patched"


@functools.lru_cache(maxsize=1)
def libusb_backend():
    """Load the packaged libusb explicitly instead of relying on DLL search order."""
    try:
        import libusb_package

        return libusb_package.get_libusb1_backend()
    except Exception:
        logger.exception("Unable to load libusb-package backend")
        return None


def _find_usb(*, product_id: int, find_all: bool = False):
    backend = libusb_backend()
    if backend is None:
        raise EraseError("no_backend", "程序内置的 libusb 无法加载。请重新安装完整程序包。")
    return usb.core.find(
        find_all=find_all,
        idVendor=APPLE_VENDOR_ID,
        idProduct=product_id,
        backend=backend,
    )


def probe_dfu_device() -> DeviceSnapshot:
    # Prefer Windows PnP identity first so the detector never hammers the DFU
    # control pipe with failing string-descriptor reads.
    if sys.platform == "win32":
        pnp_serial = serial_from_windows_pnp(DFU_PRODUCT_ID)
        if pnp_serial:
            return _snapshot_from_serial(pnp_serial)

    try:
        dev = _find_usb(product_id=DFU_PRODUCT_ID)
    except EraseError as exc:
        return DeviceSnapshot("no_backend", detail=str(exc))
    except Exception as exc:
        logger.exception("DFU enumeration failed")
        return DeviceSnapshot("driver_blocked", present=True, detail=str(exc))

    if dev is None:
        return DeviceSnapshot("no_device")

    try:
        try:
            serial = read_device_serial(
                dev, product_id=DFU_PRODUCT_ID, prefer_pnp=sys.platform == "win32"
            )
        except Exception as exc:
            logger.warning("DFU device is present but its serial cannot be read: %s", exc)
            return DeviceSnapshot(
                "driver_blocked",
                present=True,
                detail="检测到 Apple DFU 设备，但无法读取序列号。请将该设备的驱动切换为 libusbK，并退出占用 USB 的其他程序。",
            )
    finally:
        usb.util.dispose_resources(dev)

    return _snapshot_from_serial(serial)


def _snapshot_from_serial(serial: str) -> DeviceSnapshot:

    cpid_raw = serial_field(serial, "CPID")
    bdid = serial_field(serial, "BDID")
    ecid_raw = serial_field(serial, "ECID")
    cpid_key = f"0x{cpid_raw.lower()}" if cpid_raw else None
    entry = identify(cpid_key, bdid)
    pwned = "PWND:[" in serial
    try:
        ecid = int(ecid_raw, 16) if ecid_raw else None
    except ValueError:
        ecid = None

    if entry is None:
        if cpid_key not in SUPPORTED_CPIDS:
            name = f"不支持的设备（CPID: {cpid_raw or '未知'}）"
        else:
            name = f"未知主板（BDID: {bdid or '未知'}）"
        return DeviceSnapshot(
            "unsupported", True, name, serial, cpid_raw, bdid, ecid, pwned=pwned
        )

    name, codename = entry
    payload_ok = ibec_path_for(codename).is_file()
    state = "ready" if pwned and payload_ok else "not_pwned"
    detail = "" if pwned else "设备已进入 DFU，但尚未处于 PWND DFU 状态。"
    if pwned and not payload_ok:
        state = "unsupported"
        detail = f"缺少设备载荷：{ibec_path_for(codename).name}"
    return DeviceSnapshot(
        state,
        True,
        name,
        serial,
        cpid_raw,
        bdid,
        ecid,
        codename,
        pwned,
        payload_ok,
        detail,
    )


def _prepare_dfu_device(dev) -> None:
    """Open the DFU device for uploads without sending DFU_ABORT.

    Apple PWND DFU can drop the USB connection if DFU_ABORT is issued before
    the image upload. Match usbliter8ctl: open, then DNLOAD immediately.
    """
    try:
        try:
            dev.get_active_configuration()
        except usb.core.USBError:
            dev.set_configuration()
    except usb.core.USBError as exc:
        errno = getattr(exc, "errno", None)
        if errno in {5, 12, 13}:
            raise EraseError(
                "driver_blocked",
                "无法打开 DFU 设备。当前驱动很可能仍是 WinUSB/Apple 驱动。"
                "请用 Zadig 将 Apple DFU（VID 05AC PID 1227）替换为 libusbK，"
                "并退出沙漏验机、爱思助手、iTunes 后重试。",
            ) from exc
        # Configuration already set / not required on some backends.
        logger.debug("DFU configuration probe: %s", exc)
    try:
        usb.util.claim_interface(dev, 0)
    except (NotImplementedError, ValueError):
        # Some backends do not expose claim; continue with configuration alone.
        pass
    except usb.core.USBError as exc:
        raise EraseError(
            "device_busy",
            "无法独占 DFU 接口。请用「以管理员退出并继续」停止 Apple Mobile Device 服务，"
            "并退出沙漏验机、爱思助手、iTunes 后重试。",
        ) from exc


def _open_dfu_for_upload():
    """Open DFU once for upload; avoid dispose/reopen races on Windows."""
    last_error: Exception | None = None
    for attempt in range(8):
        dev = _find_usb(product_id=DFU_PRODUCT_ID)
        if dev is not None:
            try:
                _prepare_dfu_device(dev)
                return dev
            except EraseError as exc:
                last_error = exc
                usb.util.dispose_resources(dev)
                if exc.code == "driver_blocked":
                    raise
                # device_busy: brief retries (AMD may still be winding down).
            except Exception as exc:
                last_error = exc
                usb.util.dispose_resources(dev)
        time.sleep(0.08 + attempt * 0.06)
    if isinstance(last_error, EraseError):
        raise last_error
    raise EraseError("disconnected", "设备已断开连接，请重新进入 PWND DFU。")


def current_dfu_driver_service() -> str | None:
    """Return the Windows service name bound to the present DFU device."""
    if sys.platform != "win32":
        return None
    try:
        from .windows_driver import inspect_apple_usb_drivers
    except Exception:
        return None
    for info in inspect_apple_usb_drivers():
        if info.product_id.upper() == f"{DFU_PRODUCT_ID:04X}":
            return info.service or None
    return None


def _validated_pwned_device(expected_ecid: int | None):
    # Prefer PnP identity on Windows to avoid string-descriptor traffic.
    serial = serial_from_windows_pnp(DFU_PRODUCT_ID) if sys.platform == "win32" else None
    service = current_dfu_driver_service()
    if service and service.lower() not in {"libusbk"}:
        raise EraseError(
            "driver_blocked",
            f"当前 DFU 驱动是 {service}，不是 libusbK。"
            "请打开“驱动帮助”→“打开 Zadig”，将 Apple DFU 替换为 libusbK 后再试。"
            "（WinUSB 在本机上无法被 libusb 打开。）",
        )

    if not serial:
        probe = _find_usb(product_id=DFU_PRODUCT_ID)
        if probe is None:
            raise EraseError("disconnected", "设备已断开连接，请重新进入 PWND DFU。")
        try:
            serial = read_device_serial(
                probe,
                product_id=DFU_PRODUCT_ID,
                prefer_pnp=sys.platform == "win32",
            )
        except Exception as exc:
            usb.util.dispose_resources(probe)
            raise EraseError(
                "device_busy",
                "无法读取 DFU 设备序列号。请完全退出其他 UsbObliter8、沙漏验机、爱思助手和 iTunes 后重试。",
            ) from exc
        usb.util.dispose_resources(probe)

    if "PWND:[" not in serial:
        raise EraseError("not_pwned", "设备不再处于 PWND DFU 状态。")
    cpid_raw = serial_field(serial, "CPID")
    bdid = serial_field(serial, "BDID")
    entry = identify(f"0x{cpid_raw.lower()}" if cpid_raw else None, bdid)
    if entry is None:
        raise EraseError("unsupported", "连接的设备不受支持。")
    ecid_raw = serial_field(serial, "ECID")
    ecid = int(ecid_raw, 16) if ecid_raw else None
    if expected_ecid is not None and ecid != expected_ecid:
        raise EraseError("device_changed", "连接的设备已发生变化，操作已取消。")
    payload = ibec_path_for(entry[1])
    if not payload.is_file():
        raise EraseError("missing_payload", f"找不到载荷文件：{payload.name}")

    return _open_dfu_for_upload(), ecid, payload


def _usb_io_error(exc: Exception, *, upload_offset: int = 0) -> EraseError:
    errno = getattr(exc, "errno", None)
    if errno == 19:
        return EraseError(
            "disconnected",
            "上传过程中设备断开（Errno 19）。请重新进入 PWND DFU，确认驱动仍为 libusbK，"
            "换一根数据线或另一个 USB 口后重试。",
            upload_offset=upload_offset,
        )
    # Windows WSAETIMEDOUT / POSIX ETIMEDOUT — usually contention or dirty DFU state.
    if errno in {10060, 110, 116} or "timed out" in str(exc).lower():
        return EraseError(
            "usb_io",
            "USB 传输超时。常见原因：Apple Mobile Device 服务仍在抢占设备，"
            "或上次上传中途失败后 DFU 状态已损坏。"
            "请用「以管理员退出并继续」停止该服务，重新进入 PWND DFU 后再试。"
            f"原始错误：{exc}",
            upload_offset=upload_offset,
        )
    if errno == 5:
        return EraseError(
            "usb_io",
            "USB 输入/输出错误。请确认已停止 Apple Mobile Device 服务，DFU 驱动为 libusbK，"
            "然后重新进入 PWND DFU 后重试。"
            f"原始错误：{exc}",
            upload_offset=upload_offset,
        )
    return EraseError(
        "usb_io",
        "USB 传输失败。请重新进入 PWND DFU，确认 DFU 驱动为 libusbK，"
        f"并停止 Apple Mobile Device 服务后重试。原始错误：{exc}",
        upload_offset=upload_offset,
    )


def dfu_upload(dev, payload: bytes, progress: Callable[[int], None] | None = None):
    total = max(len(payload), 1)
    block = 0
    for offset in range(0, len(payload), DFU_TRANSFER_SIZE):
        chunk = payload[offset : offset + DFU_TRANSFER_SIZE]
        try:
            # Slightly longer per-block timeout; contention still fails fast enough.
            sent = dev.ctrl_transfer(DFU_REQUEST_TYPE, DFU_DNLOAD, 0, 0, chunk, 8000)
        except usb.core.USBError as exc:
            logger.error(
                "DFU_DNLOAD failed at block %s, offset %s/%s bytes: %s",
                block,
                offset,
                len(payload),
                exc,
            )
            raise _usb_io_error(exc, upload_offset=offset) from exc
        if sent != len(chunk):
            logger.error(
                "DFU_DNLOAD short write at block %s: expected %s, sent %s",
                block,
                len(chunk),
                sent,
            )
            raise EraseError(
                "usb_io",
                f"DFU 上传不完整：期望 {len(chunk)} 字节，实际发送 {sent} 字节。",
                upload_offset=offset,
            )
        if progress:
            progress(min(99, int((offset + len(chunk)) * 100 / total)))
        block += 1
    logger.info("DFU_DNLOAD data phase complete (%s blocks); sending zero-length finalize", block)
    try:
        dev.ctrl_transfer(DFU_REQUEST_TYPE, DFU_DNLOAD, 0, 0, None, 2000)
    except usb.core.USBError as exc:
        logger.error("DFU_DNLOAD zero-length finalize failed: %s", exc)
        raise _usb_io_error(exc, upload_offset=len(payload)) from exc
    if progress:
        progress(100)


def dfu_boot(dev):
    """Ask PWND DFU to boot the uploaded image.

    CUSTOM_BOOT commonly tears down the USB pipe immediately. Pipe error /
    no-device / I/O error here usually means the iBEC started, not failure.
    """
    try:
        dev.ctrl_transfer(DFU_REQUEST_TYPE, CUSTOM_BOOT, 0, 0, None, 1000)
    except usb.core.USBError as exc:
        errno = getattr(exc, "errno", None)
        if errno in {5, 19, 32}:
            logger.info("CUSTOM_BOOT disconnected as expected: %s", exc)
        else:
            raise _usb_io_error(exc) from exc
    try:
        dev.ctrl_transfer(DFU_REQUEST_TYPE, DFU_ABORT, 0, 0, None, 1000)
    except usb.core.USBError:
        pass
    finally:
        usb.util.dispose_resources(dev)


def upload_patched_ibec(
    expected_ecid: int | None,
    step: Callable[[str], None],
    progress: Callable[[int], None],
) -> int | None:
    dev, ecid, payload_path = _validated_pwned_device(expected_ecid)
    payload = payload_path.read_bytes()
    logger.info(
        "Uploading %s (%d bytes, sha256=%s)",
        payload_path.name,
        len(payload),
        hashlib.sha256(payload).hexdigest(),
    )
    step(f"正在上传 {payload_path.name}")

    last_error: Exception | None = None
    block0_fails = 0
    # Never resume mid-image (wValue is always 0). After soft dispose/reopen,
    # always retransmit from block 0. Abort retries if AMD is still holding USB.
    for attempt in range(4):
        try:
            dfu_upload(dev, payload, progress)
            step("正在启动修补后的 iBEC")
            dfu_boot(dev)
            return ecid
        except EraseError as exc:
            last_error = exc
            usb.util.dispose_resources(dev)
            if exc.code != "usb_io":
                raise
            if exc.upload_offset == 0:
                block0_fails += 1
            else:
                block0_fails = 0
            if block0_fails >= 2:
                raise EraseError(
                    "device_busy",
                    "控制传输在首块反复失败。请确认已用管理员权限停止 "
                    "Apple Mobile Device 服务，重新进入 PWND DFU 后再试。",
                    upload_offset=exc.upload_offset,
                ) from exc
            if attempt == 3:
                raise
            if sys.platform == "win32":
                try:
                    from .windows_driver import apple_md_service_blocking
                except Exception:
                    apple_md_service_blocking = None  # type: ignore[assignment]
                if apple_md_service_blocking and apple_md_service_blocking():
                    raise EraseError(
                        "device_busy",
                        "Apple Mobile Device 服务仍在占用 USB，已停止重试。"
                        "请用「以管理员退出并继续」停止该服务后，重新进入 PWND DFU。",
                        upload_offset=exc.upload_offset,
                    ) from exc
            # Longer settle after mid-stream or timeout; short settle for early fail.
            delay = 1.5 if exc.upload_offset > 0 else 0.6
            if "超时" in str(exc) or "timed out" in str(exc).lower():
                delay = 1.5 + attempt * 1.0
            logger.warning(
                "DFU upload I/O on attempt %s at offset %s; settle %.1fs then full retransmit",
                attempt + 1,
                exc.upload_offset,
                delay,
            )
            step("上传中断，正在重新打开设备并完整重传…")
            time.sleep(delay)
            try:
                dev = _open_dfu_for_upload()
            except EraseError:
                raise last_error
        except Exception:
            usb.util.dispose_resources(dev)
            raise
    assert last_error is not None
    raise last_error


def _find_recovery_device(ecid: int | None, timeout: float):
    """Find the matching Apple recovery device using only PyUSB/libusb."""
    backend = libusb_backend()
    if backend is None:
        raise EraseError("no_backend", "程序内置的 libusb 无法加载。")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        matches = []
        for product_id in RECOVERY_PRODUCT_IDS:
            devices = usb.core.find(
                find_all=True,
                idVendor=APPLE_VENDOR_ID,
                idProduct=product_id,
                backend=backend,
            )
            for dev in devices or []:
                try:
                    serial = read_device_serial(
                        dev,
                        product_id=product_id,
                        prefer_pnp=sys.platform == "win32",
                    )
                    found_raw = serial_field(serial, "ECID")
                    found_ecid = int(found_raw, 16) if found_raw else None
                    if ecid is None or found_ecid == ecid:
                        matches.append(dev)
                    else:
                        usb.util.dispose_resources(dev)
                except Exception:
                    usb.util.dispose_resources(dev)
        if len(matches) == 1:
            return matches[0]
        for dev in matches:
            usb.util.dispose_resources(dev)
        if len(matches) > 1:
            raise EraseError("multiple_devices", "检测到多个恢复模式设备，请只连接目标设备。")
        time.sleep(0.1)
    raise EraseError("recovery_not_found", "尚未找到可访问的 Apple 恢复模式设备。")


def send_erase_commands(ecid: int | None, timeout: float = 3.0):
    client = _find_recovery_device(ecid, timeout)
    try:
        try:
            client.set_configuration(1)
        except usb.core.USBError:
            # It is valid for the active configuration to already be selected.
            pass
        try:
            client.set_interface_altsetting(interface=0, alternate_setting=0)
        except usb.core.USBError:
            pass
        for command in ("setenv oblit-inprogress 5", "setenv auto-boot true", "saveenv"):
            logger.info("Sending recovery command: %s", command)
            client.ctrl_transfer(0x40, 0, 0, 0, command.encode() + b"\0", 10000)
        try:
            client.ctrl_transfer(0x40, 0, 0, 0, b"reboot\0", 10000)
        except Exception:
            # A successful reboot normally tears down USB before the transfer returns.
            logger.info("Recovery USB disconnected during reboot, as expected")
    finally:
        usb.util.dispose_resources(client)


def wait_for_recovery_and_erase(
    ecid: int | None,
    step: Callable[[str], None],
    timeout: float = 300.0,
):
    started = time.monotonic()
    deadline = time.monotonic() + timeout
    last_notice = 0.0
    while time.monotonic() < deadline:
        try:
            send_erase_commands(ecid, timeout=2.0)
            return
        except Exception as exc:
            logger.debug("Recovery device not ready yet: %s", exc)
            now = time.monotonic()
            if now - started >= 15:
                try:
                    dfu_dev = _find_usb(product_id=DFU_PRODUCT_ID)
                except Exception:
                    dfu_dev = None
                if dfu_dev is not None:
                    usb.util.dispose_resources(dfu_dev)
                    raise EraseError(
                        "ibec_not_started",
                        "设备仍停留在 DFU，修补后的 iBEC 未成功启动。请关闭所有其他验机/刷机工具，"
                        "重新进入 PWND DFU，并确认 DFU 驱动为 libusbK 后重试。",
                    )
            if now - last_notice >= 5:
                step("等待 iBEC/恢复模式驱动；如长时间无响应，请打开“驱动帮助”")
                last_notice = now
            time.sleep(1)
    raise EraseError(
        "recovery_timeout",
        "5 分钟内未能访问恢复模式设备。请为 Apple Recovery (iBoot) 安装 libusbK 后重试。",
    )


def run_self_test() -> dict:
    payloads = {codename: ibec_path_for(codename).is_file() for _, codename in DEVICES.values()}
    backend_ok = libusb_backend() is not None
    tools: dict[str, bool] = {}
    if sys.platform == "win32":
        try:
            from .driver_installer import wdi_simple_available, zadig_path

            tools["zadig"] = zadig_path() is not None
            tools["wdi_simple"] = wdi_simple_available()
        except Exception:
            tools["zadig"] = False
            tools["wdi_simple"] = False
    ok = backend_ok and all(payloads.values())
    # Frozen release packages must ship driver helpers; source checkouts may not.
    if getattr(sys, "frozen", False) and tools:
        ok = ok and all(tools.values())
    return {
        "ok": ok,
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "libusb_backend": backend_ok,
        "payloads": payloads,
        "tools": tools,
        "frozen": bool(getattr(sys, "frozen", False)),
        "app_root": str(APP_ROOT),
    }


def usb_debug_info() -> dict:
    """Diagnose DFU device visibility, driver binding and openability."""
    info: dict = {
        "platform": sys.platform,
        "libusb_backend": libusb_backend() is not None,
        "pnp_serial": None,
        "drivers": [],
        "usb_find": None,
        "usb_open": None,
        "usb_serial": None,
        "error": None,
    }
    if sys.platform == "win32":
        info["pnp_serial"] = serial_from_windows_pnp(DFU_PRODUCT_ID, use_cache=False)
        try:
            from .windows_driver import inspect_apple_usb_drivers

            info["drivers"] = [
                {
                    "name": d.name,
                    "instance_id": d.instance_id,
                    "service": d.service,
                    "product_id": d.product_id,
                    "libusb_compatible": d.libusb_compatible,
                    "recommended": d.recommended,
                }
                for d in inspect_apple_usb_drivers()
            ]
        except Exception as exc:
            info["error"] = f"PnP driver query failed: {exc}"

    dev = None
    try:
        dev = _find_usb(product_id=DFU_PRODUCT_ID)
        info["usb_find"] = dev is not None
        if dev is not None:
            try:
                dev.get_active_configuration()
                info["usb_open"] = True
            except usb.core.USBError as exc:
                info["usb_open"] = False
                info["error"] = f"open failed: {exc}"
            try:
                info["usb_serial"] = read_usb_serial(dev)
            except Exception as exc:
                info["usb_serial"] = None
                if not info["error"]:
                    info["error"] = f"serial read failed: {exc}"
    except Exception as exc:
        info["usb_find"] = False
        info["error"] = str(exc)
    finally:
        if dev is not None:
            usb.util.dispose_resources(dev)
    return info


def snapshot_from_pnp_instance_id(instance_id: str) -> DeviceSnapshot | None:
    """Recover read-only DFU identity from the Windows PnP instance ID."""
    upper = (instance_id or "").upper()
    if "VID_05AC&PID_1227" not in upper or "CPID:" not in upper:
        return None
    serial = upper.split("\\", 2)[-1].replace("_", " ")
    cpid_raw = serial_field(serial, "CPID")
    bdid = serial_field(serial, "BDID")
    ecid_raw = serial_field(serial, "ECID")
    cpid_key = f"0x{cpid_raw.lower()}" if cpid_raw else None
    entry = identify(cpid_key, bdid)
    if entry is None:
        return None
    try:
        ecid = int(ecid_raw, 16) if ecid_raw else None
    except ValueError:
        ecid = None
    name, codename = entry
    pwned = "PWND:[" in serial
    payload_ok = ibec_path_for(codename).is_file()
    return DeviceSnapshot(
        "ready" if pwned and payload_ok else "not_pwned",
        True,
        name,
        serial,
        cpid_raw,
        bdid,
        ecid,
        codename,
        pwned,
        payload_ok,
        "设备身份由 Windows PnP 信息读取；开始操作时会再次通过 USB 校验。",
    )
