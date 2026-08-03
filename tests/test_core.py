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
