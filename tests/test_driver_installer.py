from pathlib import Path
from unittest.mock import patch

from usbobliter8 import driver_installer


def test_product_label_for_known_pids():
    assert driver_installer.product_label_for_pid(0x1227) == "Apple DFU"
    assert driver_installer.product_label_for_pid(0x1281) == "Apple Recovery"
    assert "0x1299" in driver_installer.product_label_for_pid(0x1299)


def test_build_wdi_simple_parameters():
    params = driver_installer.build_wdi_simple_parameters(
        0x05AC, 0x1281, "Apple Recovery", timeout=90
    )
    assert '--name "Apple Recovery"' in params
    assert "--vid 0x05AC" in params
    assert "--pid 0x1281" in params
    assert f"--type {driver_installer.WDI_DRIVER_TYPE_LIBUSBK}" in params
    assert "--timeout 90000" in params


def test_find_tool_checks_candidate_dirs(tmp_path: Path):
    tools = tmp_path / "tools"
    tools.mkdir()
    target = tools / "wdi-simple.exe"
    target.write_bytes(b"demo")

    with patch.object(driver_installer, "_tool_dirs", return_value=[tools]):
        assert driver_installer.ensure_wdi_simple() == target
        assert driver_installer.wdi_simple_available()
        assert driver_installer.zadig_path() is None


def test_signed_exit_code_and_explanations():
    assert driver_installer._signed_exit_code(0) == 0
    assert driver_installer._signed_exit_code(0xFFFFFFF9) == -7
    assert "超时" in driver_installer._explain_exit_code(0xFFFFFFF9)
    assert "取消" in driver_installer._explain_exit_code(1223)
