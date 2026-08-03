# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[
        ("boot", "boot"),
        ("LICENSE", "."),
        ("THIRD_PARTY_NOTICES.md", "."),
        ("CHANGELOG.md", "."),
        ("tools/wdi-simple.exe", "tools"),
        ("tools/WDI-SIMPLE-LICENSE.txt", "tools"),
    ],
    hiddenimports=[
        "usb.backend.libusb1",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "PyQt5", "matplotlib", "IPython", "pytest"],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="UsbObliter8",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # UPX increases antivirus false positives for unsigned community builds.
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    manifest="packaging/windows.manifest",
    version="packaging/version_info.txt",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="UsbObliter8",
)
