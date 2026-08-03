from usbobliter8.windows_driver import DriverInfo, _CONFLICTING_APPS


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
