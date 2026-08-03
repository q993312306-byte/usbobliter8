from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from usbobliter8 import core


def test_serial_field_parses_dfu_serial():
    serial = "CPID:8030 CPRV:11 BDID:04 ECID:000000001234ABCD PWND:[usbliter8]"
    assert core.serial_field(serial, "CPID") == "8030"
    assert core.serial_field(serial, "BDID") == "04"
    assert core.serial_field(serial, "ECID") == "000000001234ABCD"
    assert core.serial_field(serial, "MISS") is None


def test_identify_supported_devices():
    assert core.identify("0x8020", "0c") == ("iPhone XR", "n841")
    assert core.identify("0x8030", "04") == ("iPhone 11", "n104")


def test_identify_rejects_bad_board_id():
    assert core.identify("0x8030", "not-hex") is None
    assert core.identify(None, None) is None


def test_every_device_has_a_payload():
    missing = [
        codename
        for _name, codename in core.DEVICES.values()
        if not core.ibec_path_for(codename).is_file()
    ]
    assert missing == []


def test_snapshot_only_erases_when_ready():
    assert core.DeviceSnapshot("ready", pwned=True, payload_available=True).can_erase
    assert not core.DeviceSnapshot("ready", pwned=False, payload_available=True).can_erase
    assert not core.DeviceSnapshot("not_pwned", pwned=True, payload_available=True).can_erase


def test_pnp_instance_id_fallback_identifies_pwned_xr():
    instance_id = (
        r"USB\VID_05AC&PID_1227\CPID:8020_CPRV:11_CPFM:03_SCEP:01_"
        r"BDID:0C_ECID:001949A93EBA002E_IBFL:3C_PWND:[USBLITER8]"
    )
    snapshot = core.snapshot_from_pnp_instance_id(instance_id)
    assert snapshot is not None
    assert snapshot.name == "iPhone XR"
    assert snapshot.ecid_display == "001949A93EBA002E"
    assert snapshot.can_erase


def test_decode_string_descriptor():
    # "AB" as USB string descriptor: length, type, UTF-16LE payload
    raw = bytes([6, 3, ord("A"), 0, ord("B"), 0])
    assert core._decode_string_descriptor(raw) == "AB"


def test_read_device_serial_falls_back_to_pnp_on_langid_error():
    dev = MagicMock()
    pnp_serial = (
        "CPID:8020 CPRV:11 CPFM:03 SCEP:01 BDID:0C "
        "ECID:001949A93EBA002E IBFL:3C PWND:[USBLITER8]"
    )
    with (
        patch.object(
            core,
            "read_usb_serial",
            side_effect=ValueError(
                "The device has no langid "
                "(permission issue, no string descriptors supported or device error)"
            ),
        ),
        patch.object(core, "serial_from_windows_pnp", return_value=pnp_serial) as pnp,
    ):
        assert core.read_device_serial(dev, product_id=0x1227) == pnp_serial
        pnp.assert_called_once_with(0x1227)


def test_read_device_serial_prefers_pnp_without_usb_probe():
    dev = MagicMock()
    pnp_serial = "CPID:8020 BDID:0C ECID:001949A93EBA002E PWND:[USBLITER8]"
    with (
        patch.object(core, "serial_from_windows_pnp", return_value=pnp_serial) as pnp,
        patch.object(core, "read_usb_serial") as usb_serial,
    ):
        assert (
            core.read_device_serial(dev, product_id=0x1227, prefer_pnp=True) == pnp_serial
        )
        pnp.assert_called_once_with(0x1227)
        usb_serial.assert_not_called()


def test_read_device_serial_raises_when_usb_and_pnp_fail():
    dev = MagicMock()
    with (
        patch.object(core, "read_usb_serial", side_effect=ValueError("no langid")),
        patch.object(core, "serial_from_windows_pnp", return_value=None),
    ):
        with pytest.raises(ValueError, match="no langid"):
            core.read_device_serial(dev, product_id=0x1227)


def test_usb_io_error_is_actionable():
    err = core._usb_io_error(OSError(5, "Input/Output Error"))
    assert err.code == "usb_io"
    assert "libusbK" in str(err)


def test_usb_io_timeout_mentions_amd_service():
    err = core._usb_io_error(OSError(10060, "Operation timed out"), upload_offset=0)
    assert err.code == "usb_io"
    assert err.upload_offset == 0
    assert "超时" in str(err)
    assert "Apple Mobile Device" in str(err)


def test_upload_patched_ibec_full_retransmit_after_midstream_failure():
    payload = b"\x00" * (core.DFU_TRANSFER_SIZE * 3)
    fake_dev = object()
    payload_path = MagicMock()
    payload_path.name = "iBEC.n841.RELEASE.patched"
    payload_path.read_bytes.return_value = payload
    calls = {"n": 0}

    def flaky_upload(dev, data, progress=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise core.EraseError(
                "usb_io",
                "mid",
                upload_offset=core.DFU_TRANSFER_SIZE * 2,
            )
        if progress:
            progress(100)

    with (
        patch.object(
            core,
            "_validated_pwned_device",
            return_value=(fake_dev, 0x1949A93EBA002E, payload_path),
        ),
        patch.object(core, "dfu_upload", side_effect=flaky_upload),
        patch.object(core, "_open_dfu_for_upload", return_value=fake_dev) as reopen,
        patch.object(core, "dfu_boot"),
        patch.object(core.usb.util, "dispose_resources"),
        patch.object(core.time, "sleep"),
        patch(
            "usbobliter8.windows_driver.apple_md_service_blocking",
            return_value=False,
        ),
    ):
        ecid = core.upload_patched_ibec(None, lambda _s: None, lambda _p: None)
    assert ecid == 0x1949A93EBA002E
    assert calls["n"] == 2
    reopen.assert_called_once()


def test_upload_aborts_retry_when_amd_still_blocking():
    payload = b"\x00" * core.DFU_TRANSFER_SIZE
    fake_dev = object()
    payload_path = MagicMock()
    payload_path.name = "iBEC.n841.RELEASE.patched"
    payload_path.read_bytes.return_value = payload

    with (
        patch.object(core.sys, "platform", "win32"),
        patch.object(
            core,
            "_validated_pwned_device",
            return_value=(fake_dev, 1, payload_path),
        ),
        patch.object(
            core,
            "dfu_upload",
            side_effect=core.EraseError("usb_io", "io", upload_offset=0),
        ),
        patch.object(core, "_open_dfu_for_upload") as reopen,
        patch.object(core.usb.util, "dispose_resources"),
        patch.object(core.time, "sleep"),
        patch(
            "usbobliter8.windows_driver.apple_md_service_blocking",
            return_value=True,
        ),
    ):
        with pytest.raises(core.EraseError, match="仍在占用"):
            core.upload_patched_ibec(None, lambda _s: None, lambda _p: None)
    reopen.assert_not_called()


def test_upload_patched_ibec_retries_only_when_first_block_fails():
    payload = b"\x00" * core.DFU_TRANSFER_SIZE
    fake_dev = object()
    payload_path = MagicMock()
    payload_path.name = "iBEC.n841.RELEASE.patched"
    payload_path.read_bytes.return_value = payload
    calls = {"n": 0}

    def flaky_upload(dev, data, progress=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise core.EraseError("usb_io", "first", upload_offset=0)
        if progress:
            progress(100)

    with (
        patch.object(
            core,
            "_validated_pwned_device",
            return_value=(fake_dev, 1, payload_path),
        ),
        patch.object(core, "dfu_upload", side_effect=flaky_upload),
        patch.object(core, "_open_dfu_for_upload", return_value=fake_dev),
        patch.object(core, "dfu_boot"),
        patch.object(core.usb.util, "dispose_resources"),
    ):
        ecid = core.upload_patched_ibec(None, lambda _s: None, lambda _p: None)
    assert ecid == 1
    assert calls["n"] == 2
