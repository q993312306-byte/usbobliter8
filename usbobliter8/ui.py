"""Windows 11-oriented Qt interface."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .confirm import ERASE_CONFIRM_TEXT, erase_confirmation_valid
from .core import (
    DeviceSnapshot,
    EraseError,
    probe_dfu_device,
    snapshot_from_pnp_instance_id,
    upload_patched_ibec,
    wait_for_recovery_and_erase,
)
from .windows_driver import (
    APPLE_MD_LABEL,
    RECOVERY_PRODUCT_IDS,
    DriverInfo,
    apple_md_service_blocking,
    conflicting_usb_processes,
    inspect_apple_usb_drivers,
    preferred_driver,
    restore_apple_mobile_device_service,
    terminate_conflicting_usb_processes,
)

PROJECT_URL = "https://github.com/overcast302/usbobliter8"
ZADIG_URL = "https://zadig.akeo.ie/"

GREEN = "#2E9B63"
RED = "#D14B4B"
AMBER = "#D18A24"
BLUE = "#3B82F6"
INK = "#172033"
MUTED = "#667085"
SURFACE = "#FFFFFF"
CANVAS = "#F5F7FA"
BORDER = "#E4E8EF"


def _log_directory() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "UsbObliter8" / "logs"
    base.mkdir(parents=True, exist_ok=True)
    return base


def configure_logging() -> Path:
    log_path = _log_directory() / time.strftime("usbobliter8-%Y%m%d-%H%M%S.log")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_path, encoding="utf-8")],
        force=True,
    )
    return log_path


def _app_icon() -> QIcon:
    pixmap = QPixmap(128, 128)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(BLUE))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(8, 8, 112, 112, 26, 26)
    painter.setPen(QColor("white"))
    font = QFont("Segoe UI", 45, QFont.Weight.Bold)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, "8")
    painter.end()
    return QIcon(pixmap)


class Detector(QObject):
    detected = Signal(object, object)

    def __init__(self):
        super().__init__()
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._refresh = threading.Event()
        self._last_drivers: list[DriverInfo] = []
        self._last_driver_scan = 0.0
        threading.Thread(target=self._loop, name="device-detector", daemon=True).start()

    def pause(self, value: bool):
        self._paused.set() if value else self._paused.clear()

    def refresh(self):
        self._refresh.set()

    def stop(self):
        self._stop.set()

    def _loop(self):
        while not self._stop.is_set():
            if not self._paused.is_set():
                try:
                    snapshot = probe_dfu_device()
                    now = time.monotonic()
                    if now - self._last_driver_scan > 4 or self._refresh.is_set():
                        self._last_drivers = inspect_apple_usb_drivers()
                        self._last_driver_scan = now
                    self._refresh.clear()
                    self.detected.emit(snapshot, list(self._last_drivers))
                except Exception:
                    logging.getLogger(__name__).exception("Detector loop failed")
            self._stop.wait(1.2)


class EraseWorker(QObject):
    step = Signal(str)
    progress = Signal(int)
    recovery_wait = Signal()
    finished_ok = Signal()
    failed = Signal(str, str)

    def __init__(self, ecid: int | None):
        super().__init__()
        self.ecid = ecid

    def start(self):
        threading.Thread(target=self._run, name="erase-worker", daemon=True).start()

    def _run(self):
        try:
            ecid = upload_patched_ibec(self.ecid, self.step.emit, self.progress.emit)
            self.progress.emit(100)
            self.recovery_wait.emit()
            self.step.emit("等待设备进入恢复模式")
            wait_for_recovery_and_erase(ecid, self.step.emit)
            self.finished_ok.emit()
        except EraseError as exc:
            logging.getLogger(__name__).exception("Erase workflow failed: %s", exc.code)
            self.failed.emit(exc.code, str(exc))
        except Exception as exc:
            logging.getLogger(__name__).error("Unexpected erase failure\n%s", traceback.format_exc())
            self.failed.emit("unexpected", str(exc) or exc.__class__.__name__)


class ConfirmEraseDialog(QDialog):
    def __init__(self, snapshot: DeviceSnapshot, parent=None):
        super().__init__(parent)
        self.setWindowTitle("确认永久擦除")
        self.setModal(True)
        self.setMinimumWidth(500)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 20)
        root.setSpacing(14)

        title = QLabel("这会永久删除设备上的所有数据")
        title.setObjectName("dialogTitle")
        root.addWidget(title)

        detail = QLabel(
            f"设备：{snapshot.name}\nECID：{snapshot.ecid_display}\n\n"
            "设备将执行 iOS 内置的“抹掉所有内容”。此操作不可撤销，"
            "也不会移除与 Apple 账户关联的激活锁。"
        )
        detail.setWordWrap(True)
        root.addWidget(detail)

        self.owner_check = QCheckBox("我确认这是本人所有或已获得所有者明确授权的设备，并已完成备份")
        root.addWidget(self.owner_check)

        prompt = QLabel(f"请输入大写 {ERASE_CONFIRM_TEXT} 以确认永久擦除：")
        root.addWidget(prompt)
        self.confirm_edit = QLineEdit()
        self.confirm_edit.setPlaceholderText(ERASE_CONFIRM_TEXT)
        self.confirm_edit.setClearButtonEnabled(True)
        root.addWidget(self.confirm_edit)

        hint = QLabel("必须同时勾选所有权确认并正确输入确认词，才能开始擦除。")
        hint.setStyleSheet(f"color:{MUTED};")
        root.addWidget(hint)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.erase_button = buttons.addButton("永久擦除", QDialogButtonBox.ButtonRole.DestructiveRole)
        self.erase_button.setEnabled(False)
        self.erase_button.setObjectName("dangerButton")
        buttons.rejected.connect(self.reject)
        self.erase_button.clicked.connect(self.accept)
        root.addWidget(buttons)

        self.owner_check.toggled.connect(self._validate)
        self.confirm_edit.textChanged.connect(self._validate)

    def _validate(self):
        self.erase_button.setEnabled(
            erase_confirmation_valid(self.owner_check.isChecked(), self.confirm_edit.text())
        )


class MainWindow(QMainWindow):
    def __init__(self, log_path: Path):
        super().__init__()
        self.log_path = log_path
        self.snapshot = DeviceSnapshot("no_device")
        self.drivers: list[DriverInfo] = []
        self._busy = False
        self._recovery_waiting = False
        self._amd_previous_start_type: str | None = None
        self._build_ui()
        self._detector = Detector()
        self._detector.detected.connect(self._on_detected)

    def _build_ui(self):
        self.setWindowTitle(f"UsbObliter8 {__version__} · Windows 11")
        self.setMinimumSize(720, 620)
        self.resize(760, 680)

        central = QWidget()
        central.setObjectName("canvas")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(32, 28, 32, 26)
        root.setSpacing(16)

        heading = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title = QLabel("UsbObliter8")
        title.setObjectName("title")
        subtitle = QLabel("A12 / A13 设备安全擦除 · Windows 11 版")
        subtitle.setObjectName("subtitle")
        title_box.addWidget(title)
        title_box.addWidget(subtitle)
        heading.addLayout(title_box)
        heading.addStretch()
        version = QLabel(f"v{__version__}")
        version.setObjectName("badge")
        heading.addWidget(version, alignment=Qt.AlignmentFlag.AlignTop)
        root.addLayout(heading)

        device_card, device_layout = self._card()
        device_top = QHBoxLayout()
        self.state_dot = QLabel("●")
        self.state_dot.setObjectName("stateDot")
        self.device_name = QLabel("等待连接设备")
        self.device_name.setObjectName("deviceName")
        self.state_badge = QLabel("未连接")
        self.state_badge.setObjectName("stateBadge")
        device_top.addWidget(self.state_dot)
        device_top.addWidget(self.device_name)
        device_top.addStretch()
        device_top.addWidget(self.state_badge)
        device_layout.addLayout(device_top)
        self.device_detail = QLabel("请先使用 usbliter8 兼容硬件使设备进入 PWND DFU。")
        self.device_detail.setObjectName("cardDetail")
        self.device_detail.setWordWrap(True)
        device_layout.addWidget(self.device_detail)
        self.ids_label = QLabel("CPID —   ·   BDID —   ·   ECID —")
        self.ids_label.setObjectName("mono")
        self.ids_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        device_layout.addWidget(self.ids_label)
        root.addWidget(device_card)

        driver_card, driver_layout = self._card()
        driver_header = QHBoxLayout()
        driver_title = QLabel("Windows USB 驱动")
        driver_title.setObjectName("sectionTitle")
        self.driver_badge = QLabel("等待设备")
        self.driver_badge.setObjectName("stateBadge")
        driver_header.addWidget(driver_title)
        driver_header.addStretch()
        driver_header.addWidget(self.driver_badge)
        driver_layout.addLayout(driver_header)
        self.driver_detail = QLabel(
            "连接 DFU 设备后，程序会检查当前驱动。推荐使用 libusbK。"
        )
        self.driver_detail.setObjectName("cardDetail")
        self.driver_detail.setWordWrap(True)
        driver_layout.addWidget(self.driver_detail)
        root.addWidget(driver_card)

        action_card, action_layout = self._card()
        action_header = QHBoxLayout()
        action_title = QLabel("操作")
        action_title.setObjectName("sectionTitle")
        self.step_label = QLabel("就绪")
        self.step_label.setObjectName("cardDetail")
        action_header.addWidget(action_title)
        action_header.addStretch()
        action_header.addWidget(self.step_label)
        action_layout.addLayout(action_header)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        action_layout.addWidget(self.progress)

        buttons = QHBoxLayout()
        self.driver_button = QPushButton("驱动帮助")
        self.driver_button.clicked.connect(self._show_driver_help)
        self.refresh_button = QPushButton("重新检测")
        self.refresh_button.clicked.connect(self._refresh)
        self.erase_button = QPushButton("擦除设备")
        self.erase_button.setObjectName("primaryButton")
        self.erase_button.setEnabled(False)
        self.erase_button.clicked.connect(self._confirm_and_start)
        buttons.addWidget(self.driver_button)
        buttons.addWidget(self.refresh_button)
        buttons.addStretch()
        buttons.addWidget(self.erase_button)
        action_layout.addLayout(buttons)
        root.addWidget(action_card)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(200)
        self.log_view.setPlaceholderText("运行状态会显示在这里")
        self.log_view.setFixedHeight(94)
        root.addWidget(self.log_view)

        footer = QHBoxLayout()
        disclaimer = QLabel("仅用于本人所有或已获授权设备；不会绕过激活锁。")
        disclaimer.setObjectName("footer")
        footer.addWidget(disclaimer)
        footer.addStretch()
        log_button = QPushButton("打开日志")
        log_button.setObjectName("linkButton")
        log_button.clicked.connect(self._open_log)
        footer.addWidget(log_button)
        root.addLayout(footer)

        self._append_log("程序已启动，正在检测设备。")

    @staticmethod
    def _card():
        frame = QFrame()
        frame.setObjectName("card")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        return frame, layout

    def _append_log(self, message: str):
        self.log_view.appendPlainText(f"[{time.strftime('%H:%M:%S')}] {message}")

    def _set_badge(self, label: QLabel, text: str, color: str):
        label.setText(text)
        label.setStyleSheet(
            f"background:{color}18; color:{color}; border:1px solid {color}42;"
            "border-radius:10px; padding:3px 9px; font-weight:600;"
        )

    def _on_detected(self, snapshot: DeviceSnapshot, drivers: list[DriverInfo]):
        self.drivers = drivers
        if snapshot.state == "driver_blocked":
            dfu_driver = next(
                (d for d in drivers if d.product_id == "1227" and d.libusb_compatible),
                None,
            )
            fallback = snapshot_from_pnp_instance_id(dfu_driver.instance_id) if dfu_driver else None
            if fallback is not None:
                snapshot = fallback
            elif dfu_driver is not None:
                snapshot = DeviceSnapshot(
                    "driver_blocked",
                    present=True,
                    detail=(
                        "libusbK 驱动正常，但 USB 序列号暂时无法读取。请完全退出沙漏验机、"
                        "爱思助手、iTunes 等可能占用设备的软件，然后重新检测。"
                    ),
                )
        self.snapshot = snapshot
        if not self._busy:
            self._render_snapshot()
        self._render_drivers()

    def _render_snapshot(self):
        s = self.snapshot
        self.state_dot.setStyleSheet(f"color:{MUTED}; font-size:18px;")
        if s.state == "no_device":
            self.device_name.setText("等待连接设备")
            self.device_detail.setText("请将受支持设备置于 PWND DFU，然后连接到电脑。")
            self._set_badge(self.state_badge, "未连接", MUTED)
        elif s.state == "no_backend":
            self.device_name.setText("libusb 加载失败")
            self.device_detail.setText(s.detail)
            self._set_badge(self.state_badge, "程序不完整", RED)
        elif s.state == "driver_blocked":
            self.device_name.setText("检测到 Apple DFU 设备")
            self.device_detail.setText(s.detail)
            self._set_badge(self.state_badge, "驱动不可用", AMBER)
            self.state_dot.setStyleSheet(f"color:{AMBER}; font-size:18px;")
        else:
            self.device_name.setText(s.name)
            self.device_detail.setText(s.detail or "设备识别正常，可以执行已授权的完整擦除。")
            if s.state == "ready":
                self._set_badge(self.state_badge, "PWND DFU", GREEN)
                self.state_dot.setStyleSheet(f"color:{GREEN}; font-size:18px;")
            elif s.state == "not_pwned":
                self._set_badge(self.state_badge, "普通 DFU", AMBER)
                self.state_dot.setStyleSheet(f"color:{AMBER}; font-size:18px;")
            else:
                self._set_badge(self.state_badge, "不支持", RED)
                self.state_dot.setStyleSheet(f"color:{RED}; font-size:18px;")

        self.ids_label.setText(
            f"CPID {s.cpid or '—'}   ·   BDID {s.bdid or '—'}   ·   ECID {s.ecid_display}"
        )
        driver_ok = any(d.product_id == "1227" and d.recommended for d in self.drivers)
        # PnP can identify the phone even when WinUSB cannot be opened; require libusbK.
        self.erase_button.setEnabled(s.can_erase and driver_ok and not self._busy)
        if s.can_erase and not driver_ok and not self._busy:
            self.device_detail.setText(
                "设备已识别，但 DFU 驱动还不是 libusbK。请先点“驱动帮助”用 Zadig 替换驱动。"
            )

    def _render_drivers(self):
        if not self.drivers:
            self._set_badge(self.driver_badge, "等待设备", MUTED)
            self.driver_detail.setText(
                "未发现已连接的 Apple DFU/恢复模式设备。推荐驱动：libusbK。"
            )
            return
        driver = preferred_driver(self.drivers, recovery_waiting=self._recovery_waiting)
        assert driver is not None
        pid_label = f"PID {driver.product_id}" if driver.product_id else "Apple USB"
        if driver.recommended:
            self._set_badge(self.driver_badge, "libusbK 正常", GREEN)
            self.driver_detail.setText(
                f"{pid_label} · {driver.name} · 服务：{driver.service}"
            )
        elif driver.libusb_compatible:
            self._set_badge(self.driver_badge, "需换 libusbK", AMBER)
            self.driver_detail.setText(
                f"{pid_label} 当前是 {driver.service}。"
                "本机上 WinUSB 无法打开设备，请用 Zadig 换成 libusbK。"
            )
        else:
            self._set_badge(self.driver_badge, "需要 libusbK", AMBER)
            service = driver.service or "未知/Apple 原生驱动"
            self.driver_detail.setText(
                f"{pid_label} 当前服务：{service}。请通过 Zadig 将当前这个设备切换为 libusbK。"
            )

    def _refresh(self):
        self._append_log("正在重新检测 USB 和驱动。")
        self._detector.refresh()

    def _run_background(self, work, done):
        """Run work() in a thread, then call done(...) on the GUI thread."""
        result_holder: list = []

        def _target():
            try:
                result_holder.append(("ok", work()))
            except Exception as exc:
                result_holder.append(("err", (False, str(exc))))

        thread = threading.Thread(target=_target, name="driver-fix", daemon=True)

        def _poll():
            if thread.is_alive():
                QTimer.singleShot(100, _poll)
                return
            kind, payload = result_holder[0] if result_holder else ("err", (False, "未知错误"))
            if kind == "ok":
                done(*payload)
            else:
                done(*payload)

        thread.start()
        QTimer.singleShot(100, _poll)

    def _driver_needing_fix(self) -> DriverInfo | None:
        """Return the DFU/Recovery device that should get a one-click libusbK install."""
        candidates: list[DriverInfo] = []
        if self._recovery_waiting:
            candidates.extend(
                d for d in self.drivers if d.product_id in RECOVERY_PRODUCT_IDS
            )
        candidates.extend(d for d in self.drivers if d.product_id == "1227")
        candidates.extend(
            d for d in self.drivers if d.product_id in RECOVERY_PRODUCT_IDS
        )
        seen: set[str] = set()
        for driver in candidates:
            key = driver.instance_id or f"{driver.product_id}:{driver.name}"
            if key in seen:
                continue
            seen.add(key)
            if not driver.recommended:
                return driver
        return None

    def _show_driver_help(self):
        target = self._driver_needing_fix()
        needs_fix = target is not None

        box = QMessageBox(self)
        box.setWindowTitle("Windows 11 驱动帮助")
        box.setIcon(QMessageBox.Icon.Information)
        if needs_fix:
            mode = "恢复模式" if target.product_id in RECOVERY_PRODUCT_IDS else "DFU"
            box.setText(f"检测到 Apple {mode} 设备未使用 libusbK 驱动")
            box.setInformativeText(
                f"当前驱动：{target.service or '未知'}\n"
                f"设备：{target.name}\n"
                f"PID：{target.product_id}\n\n"
                "点击“一键修复”将以管理员权限安装 libusbK（会弹出 UAC）。\n"
                "若自动安装失败，可改用“打开 Zadig”手动替换驱动。"
            )
            fix_button = box.addButton("一键修复", QMessageBox.ButtonRole.AcceptRole)
            zadig_button = box.addButton("打开 Zadig", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Close)
            box.exec()
            if box.clickedButton() is fix_button:
                self._fix_driver(target)
            elif box.clickedButton() is zadig_button:
                self._launch_driver_installer()
        else:
            recovery_text = (
                "\n\n当前正在等待恢复模式：请在 Zadig 的 Options 菜单启用 “List All Devices”，"
                "选择 Apple Recovery (iBoot) 对应设备，再选择 libusbK。安装完成后本程序会自动继续。"
                if self._recovery_waiting
                else ""
            )
            box.setText("使用 Zadig 为当前 Apple DFU/Recovery 设备安装 libusbK")
            box.setInformativeText(
                "1. 只连接需要处理的设备。\n"
                "2. 打开 Zadig，选择 Options → List All Devices。\n"
                "3. 选择 Apple Mobile Device (DFU Mode) 或 Apple Recovery (iBoot)。\n"
                "4. 在右侧选择 libusbK，然后点击 Replace/Install Driver。\n"
                "5. 回到本程序点击“重新检测”。\n\n"
                "警告：不要选择键盘、鼠标或其他 USB 设备。驱动切换可能暂时影响 iTunes/Finder 识别。"
                + recovery_text
            )
            open_button = box.addButton("启动驱动安装器", QMessageBox.ButtonRole.ActionRole)
            box.addButton(QMessageBox.StandardButton.Close)
            box.exec()
            if box.clickedButton() is open_button:
                self._launch_driver_installer()

    def _fix_driver(self, driver: DriverInfo):
        self._append_log(
            f"正在准备一键修复 libusbK 驱动（PID {driver.product_id or '未知'}）…"
        )
        self.driver_button.setEnabled(False)
        self.refresh_button.setEnabled(False)

        def _work():
            from .driver_installer import install_libusbk_driver, product_label_for_pid

            try:
                pid = int(driver.product_id or "1227", 16)
            except ValueError:
                pid = 0x1227
            ok, msg = install_libusbk_driver(
                0x05AC,
                pid,
                product_label_for_pid(pid),
            )
            return ok, msg

        def _done(ok, msg):
            self.driver_button.setEnabled(True)
            self.refresh_button.setEnabled(True)
            self._append_log(msg)
            if ok:
                QMessageBox.information(
                    self,
                    "驱动修复完成",
                    "libusbK 驱动已安装。请拔下设备重新连接，然后点击“重新检测”。"
                    if driver.product_id == "1227"
                    else "libusbK 驱动已安装。若正在等待恢复模式，程序会自动继续；否则请点击“重新检测”。",
                )
                self._refresh()
                return
            box = QMessageBox(self)
            box.setWindowTitle("驱动修复失败")
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText(msg)
            box.setInformativeText(
                "可以改用官方签名的 Zadig 手动安装：\n"
                "Options → List All Devices → 选择 Apple DFU 或 Recovery → 右侧选 libusbK → Replace Driver。"
            )
            open_zadig = box.addButton("打开 Zadig", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Close)
            box.exec()
            if box.clickedButton() is open_zadig:
                self._launch_driver_installer()
            self._refresh()

        self._run_background(_work, _done)

    def _launch_driver_installer(self):
        from .driver_installer import launch_zadig_elevated

        ok, msg = launch_zadig_elevated()
        self._append_log(msg)
        if not ok:
            self._append_log("程序包中未找到 Zadig，正在打开官方网站。")
            QDesktopServices.openUrl(QUrl(ZADIG_URL))
            QMessageBox.critical(self, "启动失败", msg)
        else:
            QMessageBox.information(
                self,
                "已启动 Zadig",
                "1. Options → List All Devices\n"
                "2. 选择 Apple Mobile Device (DFU Mode)\n"
                "3. 右侧选择 libusbK\n"
                "4. 点击 Replace Driver\n"
                "5. 完成后拔插设备，再点“重新检测”",
            )

    def _confirm_and_start(self):
        if not self.snapshot.can_erase:
            return
        if not self._ensure_no_usb_conflicts():
            return
        dialog = ConfirmEraseDialog(self.snapshot, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            self._append_log("用户取消了擦除。")
            return
        # Re-check right before starting; some apps respawn quickly.
        if not self._ensure_no_usb_conflicts():
            return
        self._start_erase()

    def _ensure_no_usb_conflicts(self) -> bool:
        conflicts = conflicting_usb_processes()
        if not conflicts:
            return True
        names = "、".join(conflicts)
        self._append_log(f"检测到可能占用 USB 的程序：{names}")
        box = QMessageBox(self)
        box.setWindowTitle("需要先退出占用 USB 的程序")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(f"检测到以下程序可能占用 iPhone USB：\n\n{names}")
        box.setInformativeText(
            "可以让本程序先停止 Apple Mobile Device 服务并强制退出占用进程，然后再继续擦除。"
            "若服务拒绝停止，可选择以管理员权限重试。"
        )
        kill_button = box.addButton("一键退出并继续", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is not kill_button:
            self._append_log("用户取消了冲突进程清理。")
            return False

        return self._cleanup_usb_conflicts(elevate_amd=False)

    def _cleanup_usb_conflicts(self, *, elevate_amd: bool) -> bool:
        self._append_log(
            "正在停止 Apple Mobile Device 服务并退出占用 USB 的程序"
            + ("（管理员权限）…" if elevate_amd else "…")
        )
        cleanup = terminate_conflicting_usb_processes(elevate_amd=elevate_amd)
        if cleanup.amd_previous_start_type and self._amd_previous_start_type is None:
            self._amd_previous_start_type = cleanup.amd_previous_start_type
        if cleanup.closed:
            self._append_log("已退出：" + "、".join(cleanup.closed))
        if cleanup.reason:
            self._append_log(cleanup.reason)

        amd_still = apple_md_service_blocking()
        if amd_still or (APPLE_MD_LABEL in cleanup.failed):
            detail = cleanup.reason or "Apple Mobile Device Service 仍在运行"
            self._append_log(f"Apple Mobile Device 服务未能停止：{detail}")
            if cleanup.needs_elevation and not elevate_amd:
                return self._offer_elevated_amd_stop(detail)
            QMessageBox.warning(
                self,
                "无法停止 Apple 服务",
                f"{detail}\n\n"
                "在 Apple Mobile Device Service 仍运行时不能开始擦除，"
                "否则 DFU 上传很可能失败。\n\n"
                "请以管理员身份重新运行本程序，或在服务管理中手动停止"
                "“Apple Mobile Device Service”后再试。",
            )
            return False

        other_failed = [name for name in cleanup.failed if name != APPLE_MD_LABEL]
        if other_failed:
            self._append_log("未能退出：" + "、".join(other_failed))
            QMessageBox.warning(
                self,
                "部分程序未能退出",
                "下列程序仍在运行，请手动结束后再试：\n\n" + "、".join(other_failed),
            )
            return False

        time.sleep(1.5)
        leftover = conflicting_usb_processes()
        if leftover:
            self._append_log("清理后仍检测到：" + "、".join(leftover))
            if APPLE_MD_LABEL in leftover:
                if not elevate_amd:
                    return self._offer_elevated_amd_stop(
                        "清理后 Apple Mobile Device Service 仍在运行：需要管理员权限"
                    )
                QMessageBox.warning(
                    self,
                    "无法停止 Apple 服务",
                    "Apple Mobile Device Service 仍在运行，已阻止擦除。\n\n"
                    "请以管理员身份运行后再试。",
                )
                return False
            QMessageBox.warning(
                self,
                "仍有程序占用 USB",
                "下列程序仍在运行：\n\n"
                + "、".join(leftover)
                + "\n\n请手动退出后重试。",
            )
            return False

        self._append_log("冲突程序已清理，可以继续。")
        return True

    def _offer_elevated_amd_stop(self, detail: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("需要管理员权限")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("无法停止 Apple Mobile Device Service")
        box.setInformativeText(
            f"{detail}\n\n"
            "该服务会抢占 DFU 设备，导致上传失败。\n"
            "点击“以管理员退出并继续”将弹出 UAC，提权后停止该服务并继续。"
            "在服务仍运行时不会开始擦除。"
        )
        elevate_button = box.addButton(
            "以管理员退出并继续", QMessageBox.ButtonRole.AcceptRole
        )
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is not elevate_button:
            self._append_log("用户取消了管理员提权停止 Apple 服务。")
            return False
        return self._cleanup_usb_conflicts(elevate_amd=True)

    def _restore_amd_service_if_needed(self) -> None:
        previous = self._amd_previous_start_type
        if not previous:
            return
        ok, message = restore_apple_mobile_device_service(previous)
        if ok:
            self._append_log(f"已恢复 Apple Mobile Device Service 启动类型为 {previous}。")
            self._amd_previous_start_type = None
            return
        if "需要管理员权限" in message:
            ok, message = restore_apple_mobile_device_service(previous, elevate=True)
            if ok:
                self._append_log(
                    f"已提权恢复 Apple Mobile Device Service 启动类型为 {previous}。"
                )
                self._amd_previous_start_type = None
                return
        self._append_log(f"恢复 Apple Mobile Device Service 启动类型失败：{message}")
        QMessageBox.warning(
            self,
            "需要手动恢复 Apple 服务",
            "擦除流程已结束，但未能把 Apple Mobile Device Service 的启动类型恢复为原来的设置。\n\n"
            f"详情：{message}\n\n"
            "请以管理员打开“服务”，找到 Apple Mobile Device Service，"
            f"将其启动类型改回 {previous}，并按需手动启动。",
        )

    def _start_erase(self):
        self._busy = True
        self._recovery_waiting = False
        self.erase_button.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.progress.setValue(0)
        self.step_label.setText("正在准备")
        self._detector.pause(True)
        self._append_log(f"已确认擦除 {self.snapshot.name}（ECID {self.snapshot.ecid_display}）。")
        self._worker = EraseWorker(self.snapshot.ecid)
        self._worker.step.connect(self._on_step)
        self._worker.progress.connect(self.progress.setValue)
        self._worker.recovery_wait.connect(self._on_recovery_wait)
        self._worker.finished_ok.connect(self._finish_ok)
        self._worker.failed.connect(self._finish_failed)
        self._worker.start()

    def _on_step(self, text: str):
        self.step_label.setText(text)
        self._append_log(text)

    def _on_recovery_wait(self):
        self._recovery_waiting = True
        self.driver_button.setObjectName("warningButton")
        self.driver_button.style().unpolish(self.driver_button)
        self.driver_button.style().polish(self.driver_button)
        self._append_log("如恢复模式驱动未绑定到 libusbK，请立即打开“驱动帮助”。")

    def _finish_ok(self):
        self._busy = False
        self._recovery_waiting = False
        self._restore_amd_service_if_needed()
        self._detector.pause(False)
        self._detector.refresh()
        self.refresh_button.setEnabled(True)
        self.progress.setValue(100)
        self.step_label.setText("擦除命令已发送")
        self._append_log("完成：设备已重启并开始执行系统内置擦除。")
        QMessageBox.information(
            self,
            "操作完成",
            "擦除命令已发送。设备会重启并执行系统内置擦除，请勿在此过程中断开电源。\n\n"
            "此操作不会移除 Apple 账户激活锁。",
        )

    def _finish_failed(self, code: str, message: str):
        self._busy = False
        self._recovery_waiting = False
        self._restore_amd_service_if_needed()
        self._detector.pause(False)
        self._detector.refresh()
        self.refresh_button.setEnabled(True)
        self.progress.setValue(0)
        self.step_label.setText("操作失败")
        self._append_log(f"失败 [{code}]：{message}")
        self._render_snapshot()
        if code == "driver_blocked":
            box = QMessageBox(self)
            box.setWindowTitle("需要切换驱动")
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText(message)
            box.setInformativeText("当前 DFU 驱动无法被程序打开。请先修复为 libusbK。")
            fix_button = box.addButton("去修复驱动", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Close)
            box.exec()
            if box.clickedButton() is fix_button:
                self._show_driver_help()
            return
        QMessageBox.critical(
            self,
            "操作失败",
            f"{message}\n\n错误代码：{code}\n详细信息已写入日志。",
        )

    def _open_log(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.log_path)))

    def closeEvent(self, event):
        if self._busy:
            QMessageBox.warning(self, "操作进行中", "请等待当前操作完成后再关闭程序。")
            event.ignore()
            return
        self._restore_amd_service_if_needed()
        self._detector.stop()
        event.accept()


STYLESHEET = f"""
QWidget {{
    font-family: "Segoe UI", "Microsoft YaHei UI";
    font-size: 10pt;
    color: {INK};
}}
QWidget#canvas {{ background: {CANVAS}; }}
QLabel#title {{ font-size: 24pt; font-weight: 700; color: {INK}; }}
QLabel#subtitle, QLabel#cardDetail, QLabel#footer {{ color: {MUTED}; }}
QLabel#footer {{ font-size: 9pt; }}
QLabel#badge {{
    color: {BLUE}; background: #EAF2FF; border: 1px solid #CFE0FF;
    border-radius: 11px; padding: 4px 10px; font-weight: 600;
}}
QFrame#card {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 14px;
}}
QLabel#deviceName {{ font-size: 15pt; font-weight: 650; }}
QLabel#sectionTitle {{ font-size: 12pt; font-weight: 650; }}
QLabel#mono {{
    color: {MUTED}; font-family: "Cascadia Mono", "Consolas"; font-size: 9pt;
}}
QLabel#dialogTitle {{ font-size: 15pt; font-weight: 700; color: {RED}; }}
QPushButton {{
    min-height: 34px; padding: 0 15px; border-radius: 8px;
    border: 1px solid #D6DBE5; background: white; font-weight: 550;
}}
QPushButton:hover {{ background: #F3F6FA; border-color: #BCC5D3; }}
QPushButton:disabled {{ color: #A6ADBA; background: #EFF1F5; border-color: #E1E4EA; }}
QPushButton#primaryButton {{ color: white; background: {BLUE}; border-color: {BLUE}; min-width: 120px; }}
QPushButton#primaryButton:hover {{ background: #256FDB; }}
QPushButton#dangerButton {{ color: white; background: {RED}; border-color: {RED}; }}
QPushButton#warningButton {{ color: white; background: {AMBER}; border-color: {AMBER}; }}
QPushButton#linkButton {{ border: none; background: transparent; color: {BLUE}; padding: 0 5px; }}
QLineEdit {{
    min-height: 34px; padding: 0 10px; border: 1px solid #C9D0DC; border-radius: 8px;
}}
QLineEdit:focus {{ border: 2px solid {BLUE}; }}
QProgressBar {{
    height: 8px; border: none; border-radius: 4px; background: #E9EDF3;
}}
QProgressBar::chunk {{ background: {BLUE}; border-radius: 4px; }}
QPlainTextEdit {{
    background: #111827; color: #D1D5DB; border: none; border-radius: 10px;
    padding: 10px; font-family: "Cascadia Mono", "Consolas"; font-size: 9pt;
}}
"""


def run_app() -> int:
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                f"UsbObliter8.Windows11.{__version__}"
            )
        except Exception:
            pass
    log_path = configure_logging()
    app = QApplication(sys.argv)
    app.setApplicationName("UsbObliter8")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("UsbObliter8 Community")
    app.setWindowIcon(_app_icon())
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    window = MainWindow(log_path)
    window.show()
    return app.exec()
