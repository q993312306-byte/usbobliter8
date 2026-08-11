"""Windows 11-oriented Qt interface — Helper-style compact layout."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QIcon,
    QLinearGradient,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import __version__
from .confirm import ERASE_CONFIRM_TEXT, erase_confirmation_valid
from .core import (
    DeviceSnapshot,
    EraseError,
    probe_dfu_device,
    serial_field,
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

GREEN = "#1B8F4A"
RED = "#D14B4B"
AMBER = "#C47A12"
BLUE = "#2F6FED"
INK = "#1C1C1E"
MUTED = "#6B7280"
SURFACE = "#FFFFFF"
PANEL = "#F2F3F5"
CANVAS = "#E8EAED"
BORDER = "#D4D7DE"
STATUS_BG = "#ECEEF2"
BTN = "#F7F8FA"
BTN_BORDER = "#C9CDD6"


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


def _dfu_phone_pixmap(width: int = 150, height: int = 240) -> QPixmap:
    """Black phone silhouette with red DFU badge and cable cue."""
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    body = QRectF(width * 0.22, height * 0.06, width * 0.56, height * 0.78)
    p.setBrush(QColor("#111111"))
    p.setPen(QPen(QColor("#000000"), 1.5))
    p.drawRoundedRect(body, 18, 18)

    screen = body.adjusted(8, 22, -8, -18)
    p.setBrush(QColor("#1A1A1A"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(screen, 8, 8)

    # Red DFU badge
    badge = QRectF(body.left() + 14, body.top() + 10, body.width() - 28, 22)
    p.setBrush(QColor(RED))
    p.drawRoundedRect(badge, 4, 4)
    p.setPen(QColor("white"))
    font = QFont("Segoe UI", 10, QFont.Weight.Bold)
    p.setFont(font)
    p.drawText(badge, Qt.AlignmentFlag.AlignCenter, "DFU")

    # Lightning cable
    port_x = body.center().x()
    port_y = body.bottom() - 4
    p.setPen(QPen(QColor("#DDDDDD"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    p.drawLine(int(port_x), int(port_y), int(port_x), int(height - 10))
    p.setBrush(QColor("#F0F0F0"))
    p.setPen(QPen(QColor("#BBBBBB"), 1))
    p.drawRoundedRect(QRectF(port_x - 10, height - 16, 20, 10), 2, 2)

    p.end()
    return pixmap


def _board_pixmap(width: int = 170, height: int = 240) -> QPixmap:
    """Stylized blue development-board illustration (UsbObliter8 branding)."""
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    margin_x, margin_y = 10, 18
    board = QRectF(margin_x, margin_y, width - 2 * margin_x, height - 2 * margin_y)
    grad = QLinearGradient(board.topLeft(), board.bottomRight())
    grad.setColorAt(0.0, QColor("#3A7BEA"))
    grad.setColorAt(1.0, QColor("#1F4FB8"))
    p.setBrush(grad)
    p.setPen(QPen(QColor("#163A8A"), 1.5))
    p.drawRoundedRect(board, 10, 10)

    # Mounting holes
    p.setBrush(QColor("#0E2A66"))
    p.setPen(Qt.PenStyle.NoPen)
    for cx, cy in (
        (board.left() + 12, board.top() + 12),
        (board.right() - 12, board.top() + 12),
        (board.left() + 12, board.bottom() - 12),
        (board.right() - 12, board.bottom() - 12),
    ):
        p.drawEllipse(QRectF(cx - 4, cy - 4, 8, 8))

    # MCU
    chip = QRectF(board.center().x() - 28, board.center().y() - 34, 56, 56)
    p.setBrush(QColor("#111827"))
    p.drawRoundedRect(chip, 4, 4)
    p.setPen(QColor("#9CA3AF"))
    tiny = QFont("Segoe UI", 7, QFont.Weight.Bold)
    p.setFont(tiny)
    p.drawText(chip, Qt.AlignmentFlag.AlignCenter, "USB\n8")

    # Header pins
    p.setBrush(QColor("#0B1220"))
    p.setPen(Qt.PenStyle.NoPen)
    for i in range(8):
        y = board.top() + 36 + i * 16
        p.drawRect(QRectF(board.left() + 18, y, 10, 8))
        p.drawRect(QRectF(board.right() - 28, y, 10, 8))

    # USB connector
    usb = QRectF(board.center().x() - 18, board.bottom() - 22, 36, 12)
    p.setBrush(QColor("#D1D5DB"))
    p.drawRoundedRect(usb, 2, 2)

    # Brand strip
    p.setPen(QColor("#E0EAFF"))
    label_font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
    p.setFont(label_font)
    p.drawText(
        QRectF(board.left(), board.bottom() - 40, board.width(), 16),
        Qt.AlignmentFlag.AlignCenter,
        "UsbObliter8",
    )

    p.end()
    return pixmap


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
        self._info_values: dict[str, QLabel] = {}
        self._build_ui()
        self._detector = Detector()
        self._detector.detected.connect(self._on_detected)

    def _build_ui(self):
        self.setWindowTitle(f"UsbObliter8 V{__version__}")
        self.setMinimumSize(640, 560)
        self.resize(680, 600)

        central = QWidget()
        central.setObjectName("canvas")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 16, 18, 12)
        root.setSpacing(10)

        # Top hero: DFU phone | info panel | board
        hero = QFrame()
        hero.setObjectName("hero")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(16, 14, 16, 14)
        hero_layout.setSpacing(14)

        phone = QLabel()
        phone.setPixmap(_dfu_phone_pixmap())
        phone.setAlignment(Qt.AlignmentFlag.AlignCenter)
        phone.setFixedWidth(150)
        hero_layout.addWidget(phone)

        info_panel = QFrame()
        info_panel.setObjectName("infoPanel")
        info_grid = QGridLayout(info_panel)
        info_grid.setContentsMargins(14, 10, 14, 10)
        info_grid.setHorizontalSpacing(10)
        info_grid.setVerticalSpacing(7)
        fields = [
            ("model", "型号"),
            ("ecid", "ECID"),
            ("mode", "模式"),
            ("serial", "序列号"),
            ("hardware", "硬件"),
            ("chip", "唯一芯片ID"),
            ("board", "主板代号"),
            ("pwned", "PWNED"),
        ]
        for row, (key, title) in enumerate(fields):
            name = QLabel(f"{title}:")
            name.setObjectName("infoKey")
            value = QLabel("—")
            value.setObjectName("infoValue")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            info_grid.addWidget(name, row, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            info_grid.addWidget(value, row, 1)
            self._info_values[key] = value
        hero_layout.addWidget(info_panel, stretch=1)

        board = QLabel()
        board.setPixmap(_board_pixmap())
        board.setAlignment(Qt.AlignmentFlag.AlignCenter)
        board.setFixedWidth(170)
        hero_layout.addWidget(board)
        root.addWidget(hero)

        # Status bar
        status = QFrame()
        status.setObjectName("statusBar")
        status_layout = QHBoxLayout(status)
        status_layout.setContentsMargins(14, 8, 14, 8)
        self.status_left = QLabel("等待连接设备")
        self.status_left.setObjectName("statusText")
        self.status_right = QLabel("驱动 —")
        self.status_right.setObjectName("statusText")
        status_layout.addWidget(self.status_left)
        status_layout.addStretch()
        status_layout.addWidget(self.status_right)
        root.addWidget(status)

        self.step_label = QLabel("就绪")
        self.step_label.setObjectName("stepLabel")
        self.step_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.step_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        root.addWidget(self.progress)

        # Action buttons — Helper-style rows
        row1 = QHBoxLayout()
        row1.setSpacing(10)
        self.refresh_button = QPushButton("重新检测设备")
        self.refresh_button.setObjectName("actionButton")
        self.refresh_button.clicked.connect(self._refresh)
        self.driver_button = QPushButton("驱动帮助 / 修复")
        self.driver_button.setObjectName("actionButton")
        self.driver_button.clicked.connect(self._show_driver_help)
        row1.addWidget(self.refresh_button)
        row1.addWidget(self.driver_button)
        root.addLayout(row1)

        self.erase_button = QPushButton("擦除设备 A12/A13")
        self.erase_button.setObjectName("primaryAction")
        self.erase_button.setEnabled(False)
        self.erase_button.clicked.connect(self._confirm_and_start)
        root.addWidget(self.erase_button)

        self.open_log_button = QPushButton("打开诊断日志")
        self.open_log_button.setObjectName("actionButton")
        self.open_log_button.clicked.connect(self._open_log)
        root.addWidget(self.open_log_button)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(120)
        self.log_view.setPlaceholderText("运行状态会显示在这里")
        self.log_view.setFixedHeight(72)
        self.log_view.setObjectName("compactLog")
        self.log_view.setStyleSheet(
            "QPlainTextEdit#compactLog {"
            "background:#1F2430; color:#D1D5DB; border:1px solid #2A3140;"
            "border-radius:6px; padding:8px;"
            'font-family:"Cascadia Mono","Consolas"; font-size:8.5pt;}'
        )
        root.addWidget(self.log_view)

        footer = QLabel("仅用于本人所有或已获授权设备 · 不会绕过激活锁 · UsbObliter8 Community")
        footer.setObjectName("footer")
        footer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(footer)

        self._append_log("程序已启动，正在检测设备。")

    def _set_info(self, key: str, value: str):
        label = self._info_values.get(key)
        if label is not None:
            label.setText(value or "—")

    def _append_log(self, message: str):
        self.log_view.appendPlainText(f"[{time.strftime('%H:%M:%S')}] {message}")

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
        srnm = serial_field(s.serial, "SRNM") if s.serial else None

        if s.state == "no_device":
            for key in self._info_values:
                self._set_info(key, "—")
            self.status_left.setText("等待连接设备")
        elif s.state == "no_backend":
            self._set_info("model", "libusb 加载失败")
            self.status_left.setText(s.detail or "程序不完整")
        else:
            self._set_info("model", s.name or "Apple DFU 设备")
            self._set_info("ecid", s.ecid_display)
            mode = {
                "ready": "PWND DFU",
                "not_pwned": "普通 DFU",
                "driver_blocked": "DFU（驱动异常）",
                "unsupported": "不支持",
            }.get(s.state, s.state)
            self._set_info("mode", mode)
            self._set_info("serial", srnm or "—")
            self._set_info("hardware", f"CPID {s.cpid}" if s.cpid else "—")
            self._set_info("chip", s.ecid_display)
            self._set_info("board", s.codename or (f"BDID {s.bdid}" if s.bdid else "—"))
            self._set_info("pwned", "YES" if s.pwned else "NO")
            if s.state == "ready":
                self.status_left.setText("连接成功 · PWND DFU")
            elif s.state == "not_pwned":
                self.status_left.setText("已连接 DFU，但未 PWNED")
            elif s.state == "driver_blocked":
                self.status_left.setText("已检测到设备，驱动不可用")
            else:
                self.status_left.setText(s.detail or "设备不受支持")

        driver_ok = any(d.product_id == "1227" and d.recommended for d in self.drivers)
        self.erase_button.setEnabled(s.can_erase and driver_ok and not self._busy)
        if s.can_erase and not driver_ok and not self._busy:
            self.status_left.setText("设备已识别，请先修复为 libusbK 驱动")

    def _render_drivers(self):
        if not self.drivers:
            self.status_right.setText("驱动 —")
            return
        driver = preferred_driver(self.drivers, recovery_waiting=self._recovery_waiting)
        assert driver is not None
        pid = driver.product_id or "????"
        if driver.recommended:
            self.status_right.setText(f"PID {pid} · libusbK")
        else:
            service = driver.service or "未知驱动"
            self.status_right.setText(f"PID {pid} · {service}")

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
            done(*payload)

        thread.start()
        QTimer.singleShot(100, _poll)

    def _driver_needing_fix(self) -> DriverInfo | None:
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
        self.status_left.setText("正在擦除…")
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
        self.status_left.setText(text)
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
        self.status_left.setText("操作完成")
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
        self.status_left.setText("操作失败")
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
    font-family: "Microsoft YaHei UI", "Segoe UI";
    font-size: 10pt;
    color: {INK};
}}
QWidget#canvas {{
    background: {CANVAS};
}}
QFrame#hero {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 8px;
}}
QFrame#infoPanel {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QLabel#infoKey {{
    color: {MUTED};
    font-weight: 600;
    min-width: 84px;
}}
QLabel#infoValue {{
    color: {INK};
    font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI";
    font-size: 9.5pt;
    padding: 2px 4px;
    background: transparent;
}}
QFrame#statusBar {{
    background: {STATUS_BG};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QLabel#statusText {{
    color: {INK};
    font-weight: 600;
}}
QLabel#stepLabel {{
    color: {MUTED};
    font-size: 9.5pt;
}}
QLabel#footer {{
    color: {MUTED};
    font-size: 8.5pt;
    padding-top: 2px;
}}
QLabel#dialogTitle {{
    font-size: 15pt;
    font-weight: 700;
    color: {RED};
}}
QPushButton#actionButton {{
    min-height: 40px;
    border-radius: 6px;
    border: 1px solid {BTN_BORDER};
    background: {BTN};
    font-weight: 600;
}}
QPushButton#actionButton:hover {{
    background: #EEF1F6;
    border-color: #B8BEC9;
}}
QPushButton#actionButton:disabled {{
    color: #A0A7B4;
    background: #F0F1F4;
}}
QPushButton#primaryAction {{
    min-height: 44px;
    border-radius: 6px;
    border: 1px solid {BLUE};
    background: {BLUE};
    color: white;
    font-size: 11pt;
    font-weight: 700;
}}
QPushButton#primaryAction:hover {{
    background: #255CCC;
}}
QPushButton#primaryAction:disabled {{
    color: #F5F7FA;
    background: #9BB6E8;
    border-color: #9BB6E8;
}}
QPushButton#warningButton {{
    min-height: 40px;
    border-radius: 6px;
    border: 1px solid {AMBER};
    background: {AMBER};
    color: white;
    font-weight: 700;
}}
QPushButton#dangerButton {{
    color: white;
    background: {RED};
    border-color: {RED};
    min-height: 34px;
    border-radius: 6px;
    font-weight: 650;
}}
QLineEdit {{
    min-height: 34px;
    padding: 0 10px;
    border: 1px solid #C9D0DC;
    border-radius: 6px;
    background: white;
}}
QLineEdit:focus {{
    border: 2px solid {BLUE};
}}
QProgressBar {{
    border: none;
    border-radius: 3px;
    background: #D8DCE4;
}}
QProgressBar::chunk {{
    background: {BLUE};
    border-radius: 3px;
}}
QPlainTextEdit#compactLog {{
    background: #1F2430;
    color: #D1D5DB;
    border: 1px solid #2A3140;
    border-radius: 6px;
    padding: 8px;
    font-family: "Cascadia Mono", "Consolas";
    font-size: 8.5pt;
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
