from unittest.mock import MagicMock, patch

from usbobliter8.windows_driver import (
    APPLE_MD_LABEL,
    APPLE_MD_SERVICE_NAME,
    ConflictCleanupResult,
    DriverInfo,
    _CONFLICTING_APPS,
    apple_md_service_blocking,
    conflicting_usb_processes,
    restore_apple_mobile_device_service,
    stop_apple_mobile_device_service,
    terminate_conflicting_usb_processes,
)


def test_driver_classification():
    good = DriverInfo("Apple DFU", r"USB\VID_05AC&PID_1227\X", "libusbK", "libusbK", "3")
    winusb = DriverInfo("Apple DFU", r"USB\VID_05AC&PID_1227\X", "WinUSB", "Microsoft", "10")
    apple = DriverInfo("Apple DFU", r"USB\VID_05AC&PID_1227\X", "AppleMobileDeviceDFU", "Apple", "1")
    assert good.recommended
    assert good.libusb_compatible
    assert winusb.libusb_compatible
    assert not apple.libusb_compatible
    assert good.product_id == "1227"


def test_conflict_list_covers_common_tools():
    assert "itunes.exe" in _CONFLICTING_APPS
    assert "applemobiledeviceservice.exe" in _CONFLICTING_APPS
    assert "i4tools.exe" in _CONFLICTING_APPS
    assert "shalou.exe" in _CONFLICTING_APPS
    assert _CONFLICTING_APPS["applemobiledeviceservice.exe"] == APPLE_MD_LABEL


def _sc_completed(returncode: int, stdout: str = "", stderr: str = "") -> MagicMock:
    result = MagicMock()
    result.returncode = returncode
    result.stdout = stdout
    result.stderr = stderr
    return result


def test_stop_amd_demotes_before_stop_when_running():
    stop_ok = _sc_completed(0, "[SC] ControlService SUCCESS")
    config_ok = _sc_completed(0, "[SC] ChangeServiceConfig SUCCESS")

    with (
        patch("usbobliter8.windows_driver.sys.platform", "win32"),
        patch(
            "usbobliter8.windows_driver.query_apple_md_service_state",
            return_value="RUNNING",
        ),
        patch(
            "usbobliter8.windows_driver.query_apple_md_service_start_type",
            return_value="auto",
        ),
        patch(
            "usbobliter8.windows_driver._run_sc",
            side_effect=[config_ok, stop_ok],
        ) as run_sc,
        patch("usbobliter8.windows_driver._wait_until_amd_gone", return_value=True),
        patch("usbobliter8.windows_driver.apple_md_process_running", return_value=False),
    ):
        result = stop_apple_mobile_device_service(
            elevate=False, temporary_start_type="disabled"
        )

    assert result.ok
    assert result.previous_start_type == "auto"
    assert not result.needs_elevation
    assert run_sc.call_args_list[0].args[0] == [
        "config",
        APPLE_MD_SERVICE_NAME,
        "start=",
        "disabled",
    ]
    assert run_sc.call_args_list[1].args[0] == ["stop", APPLE_MD_SERVICE_NAME]


def test_stop_amd_reports_needs_elevation_on_access_denied():
    denied = _sc_completed(5, "", "Access is denied.")
    with (
        patch("usbobliter8.windows_driver.sys.platform", "win32"),
        patch(
            "usbobliter8.windows_driver.query_apple_md_service_state",
            return_value="RUNNING",
        ),
        patch(
            "usbobliter8.windows_driver.query_apple_md_service_start_type",
            return_value="auto",
        ),
        patch("usbobliter8.windows_driver._run_sc", return_value=denied),
    ):
        result = stop_apple_mobile_device_service(elevate=False)

    assert not result.ok
    assert result.needs_elevation
    assert "需要管理员权限" in result.reason


def test_stop_amd_elevated_uses_run_elevated_helper():
    with (
        patch("usbobliter8.windows_driver.sys.platform", "win32"),
        patch(
            "usbobliter8.windows_driver.query_apple_md_service_state",
            return_value="RUNNING",
        ),
        patch(
            "usbobliter8.windows_driver.query_apple_md_service_start_type",
            return_value="auto",
        ),
        patch("usbobliter8.driver_installer.is_elevated", return_value=False),
        patch(
            "usbobliter8.windows_driver._elevated_amd_stop_bundle",
            return_value=(0, ""),
        ) as elevated,
        patch("usbobliter8.windows_driver._wait_until_amd_gone", return_value=True),
    ):
        result = stop_apple_mobile_device_service(elevate=True)

    assert result.ok
    elevated.assert_called_once()
    assert elevated.call_args.args[0] == "disabled"


def test_stop_amd_elevated_skips_uac_when_already_admin():
    with (
        patch("usbobliter8.windows_driver.sys.platform", "win32"),
        patch(
            "usbobliter8.windows_driver.query_apple_md_service_state",
            return_value="RUNNING",
        ),
        patch(
            "usbobliter8.windows_driver.query_apple_md_service_start_type",
            return_value="auto",
        ),
        patch("usbobliter8.driver_installer.is_elevated", return_value=True),
        patch(
            "usbobliter8.windows_driver._run_amd_stop_in_process",
        ) as in_proc,
        patch(
            "usbobliter8.windows_driver._elevated_amd_stop_bundle",
        ) as elevated,
        patch("usbobliter8.windows_driver._wait_until_amd_gone", return_value=True),
    ):
        result = stop_apple_mobile_device_service(elevate=True)

    assert result.ok
    in_proc.assert_called_once_with("disabled")
    elevated.assert_not_called()


def test_stop_amd_elevated_uac_cancel():
    with (
        patch("usbobliter8.windows_driver.sys.platform", "win32"),
        patch(
            "usbobliter8.windows_driver.query_apple_md_service_state",
            return_value="RUNNING",
        ),
        patch(
            "usbobliter8.windows_driver.query_apple_md_service_start_type",
            return_value="auto",
        ),
        patch("usbobliter8.driver_installer.is_elevated", return_value=False),
        patch(
            "usbobliter8.windows_driver._elevated_amd_stop_bundle",
            return_value=(1223, "用户取消了 UAC 提权"),
        ),
    ):
        result = stop_apple_mobile_device_service(elevate=True)

    assert not result.ok
    assert result.needs_elevation
    assert "需要管理员权限" in result.reason


def test_restore_apple_mobile_device_service_configures_previous_type():
    ok_result = _sc_completed(0)
    with (
        patch("usbobliter8.windows_driver.sys.platform", "win32"),
        patch("usbobliter8.windows_driver._run_sc", return_value=ok_result) as run_sc,
    ):
        ok, reason = restore_apple_mobile_device_service("auto")

    assert ok
    assert reason == ""
    assert run_sc.call_args.args[0] == [
        "config",
        APPLE_MD_SERVICE_NAME,
        "start=",
        "auto",
    ]


def test_conflicting_usb_processes_includes_service_when_blocking():
    with (
        patch("usbobliter8.windows_driver.sys.platform", "win32"),
        patch(
            "usbobliter8.windows_driver.list_conflicting_usb_processes",
            return_value=[],
        ),
        patch(
            "usbobliter8.windows_driver.apple_md_service_blocking",
            return_value=True,
        ),
    ):
        labels = conflicting_usb_processes()
    assert labels == [APPLE_MD_LABEL]


def test_terminate_stops_amd_before_other_taskkills():
    order: list[str] = []

    def fake_stop(**kwargs):
        order.append("stop_amd")
        from usbobliter8.windows_driver import AmdServiceControlResult

        return AmdServiceControlResult(ok=True, previous_start_type="auto")

    itunes = MagicMock()
    itunes.image = "itunes.exe"
    itunes.pid = 4242
    itunes.label = "iTunes"

    def fake_list(timeout=5.0):
        order.append("list")
        return [itunes]

    def fake_run(cmd, **kwargs):
        order.append("taskkill:" + cmd[0])
        completed = MagicMock()
        completed.returncode = 0
        completed.stdout = ""
        completed.stderr = ""
        return completed

    with (
        patch("usbobliter8.windows_driver.sys.platform", "win32"),
        patch(
            "usbobliter8.windows_driver.stop_apple_mobile_device_service",
            side_effect=fake_stop,
        ),
        patch(
            "usbobliter8.windows_driver.list_conflicting_usb_processes",
            side_effect=fake_list,
        ),
        patch("usbobliter8.windows_driver.subprocess.run", side_effect=fake_run),
        patch(
            "usbobliter8.windows_driver.apple_md_service_blocking",
            return_value=False,
        ),
    ):
        result = terminate_conflicting_usb_processes()

    assert isinstance(result, ConflictCleanupResult)
    assert order[0] == "stop_amd"
    assert APPLE_MD_LABEL in result.closed
    assert "iTunes" in result.closed
    assert result.amd_previous_start_type == "auto"
    assert not result.needs_elevation
    closed, failed = result
    assert closed == result.closed
    assert failed == result.failed


def test_terminate_marks_needs_elevation_when_amd_leftover():
    from usbobliter8.windows_driver import AmdServiceControlResult

    with (
        patch("usbobliter8.windows_driver.sys.platform", "win32"),
        patch(
            "usbobliter8.windows_driver.stop_apple_mobile_device_service",
            return_value=AmdServiceControlResult(
                ok=False,
                reason="无法停止 Apple Mobile Device Service：需要管理员权限",
                needs_elevation=True,
                previous_start_type="auto",
            ),
        ),
        patch(
            "usbobliter8.windows_driver.list_conflicting_usb_processes",
            return_value=[],
        ),
        patch(
            "usbobliter8.windows_driver.apple_md_service_blocking",
            return_value=True,
        ),
    ):
        result = terminate_conflicting_usb_processes()

    assert APPLE_MD_LABEL in result.failed
    assert result.needs_elevation
    assert "需要管理员权限" in result.reason


def test_apple_md_service_blocking_true_when_running_state():
    with patch(
        "usbobliter8.windows_driver.query_apple_md_service_state",
        return_value="RUNNING",
    ):
        assert apple_md_service_blocking() is True


def test_apple_md_service_blocking_checks_process_when_stopped():
    with (
        patch(
            "usbobliter8.windows_driver.query_apple_md_service_state",
            return_value="STOPPED",
        ),
        patch(
            "usbobliter8.windows_driver.apple_md_process_running",
            return_value=True,
        ),
    ):
        assert apple_md_service_blocking() is True
