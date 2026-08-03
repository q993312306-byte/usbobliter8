from usbobliter8.confirm import ERASE_CONFIRM_TEXT, erase_confirmation_valid
from usbobliter8.windows_driver import DriverInfo, preferred_driver


def test_erase_confirmation_requires_owner_and_token():
    assert not erase_confirmation_valid(False, ERASE_CONFIRM_TEXT)
    assert not erase_confirmation_valid(True, "erase")
    assert not erase_confirmation_valid(True, "DELETE")
    assert erase_confirmation_valid(True, "ERASE")
    assert erase_confirmation_valid(True, "  ERASE  ")
    assert erase_confirmation_valid(True, "ERASE\t")


def test_preferred_driver_prefers_dfu_then_recovery():
    recovery = DriverInfo("Apple Recovery", r"USB\VID_05AC&PID_1281\X", "Apple", "Apple", "1")
    dfu = DriverInfo("Apple DFU", r"USB\VID_05AC&PID_1227\X", "libusbK", "libusbK", "3")
    assert preferred_driver([recovery, dfu]).product_id == "1227"
    assert preferred_driver([recovery, dfu], recovery_waiting=True).product_id == "1281"
    assert preferred_driver([recovery]).product_id == "1281"
    assert preferred_driver([]) is None
