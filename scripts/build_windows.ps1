[CmdletBinding()]
param(
    [switch]$SkipInstall,
    [switch]$SkipInstaller,
    [switch]$SkipSelfTest,
    [switch]$SkipPackage,
    [switch]$AllowSelfSigned
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $repoRoot '.venv\Scripts\python.exe'
$distDir = Join-Path $repoRoot 'dist\UsbObliter8'
$version = '1.2.8'

Set-Location -LiteralPath $repoRoot

if (-not (Test-Path -LiteralPath $venvPython)) {
    python -m venv .venv
}

if (-not $SkipInstall) {
    & $venvPython -m pip install -r requirements-dev.txt
}

# Fetch and verify tools BEFORE PyInstaller so datas/ paths resolve.
& (Join-Path $PSScriptRoot 'fetch_windows_tools.ps1')

& $venvPython -m pytest -q -p no:xonsh
& $venvPython -m PyInstaller --noconfirm --clean usbobliter8-win.spec

Copy-Item -LiteralPath (Join-Path $repoRoot 'README.md') -Destination $distDir -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'LICENSE') -Destination $distDir -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'THIRD_PARTY_NOTICES.md') -Destination $distDir -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'CHANGELOG.md') -Destination $distDir -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'docs\CODE_SIGNING.md') -Destination $distDir -Force -ErrorAction SilentlyContinue

$toolsDir = Join-Path $distDir 'tools'
if (-not (Test-Path -LiteralPath $toolsDir)) {
    New-Item -ItemType Directory -Path $toolsDir | Out-Null
}
$repoTools = Join-Path $repoRoot 'tools'
Copy-Item -LiteralPath (Join-Path $repoTools 'zadig-2.9.exe') -Destination $toolsDir -Force
Copy-Item -LiteralPath (Join-Path $repoTools 'zadig.ini') -Destination $toolsDir -Force
Copy-Item -LiteralPath (Join-Path $repoTools 'ZADIG-LICENSE.txt') -Destination $toolsDir -Force
Copy-Item -LiteralPath (Join-Path $repoTools 'wdi-simple.exe') -Destination $toolsDir -Force
Copy-Item -LiteralPath (Join-Path $repoTools 'WDI-SIMPLE-LICENSE.txt') -Destination $toolsDir -Force

# Keep a copy under _internal/tools so frozen path discovery stays consistent.
$internalTools = Join-Path $distDir '_internal\tools'
if (-not (Test-Path -LiteralPath $internalTools)) {
    New-Item -ItemType Directory -Path $internalTools | Out-Null
}
Copy-Item -LiteralPath (Join-Path $toolsDir '*') -Destination $internalTools -Force

$required = @(
    (Join-Path $distDir 'UsbObliter8.exe'),
    (Join-Path $toolsDir 'zadig-2.9.exe'),
    (Join-Path $toolsDir 'wdi-simple.exe'),
    (Join-Path $toolsDir 'zadig.ini'),
    (Join-Path $toolsDir 'ZADIG-LICENSE.txt'),
    (Join-Path $toolsDir 'WDI-SIMPLE-LICENSE.txt'),
    (Join-Path $distDir 'LICENSE'),
    (Join-Path $distDir 'THIRD_PARTY_NOTICES.md')
)
foreach ($path in $required) {
    if (-not (Test-Path -LiteralPath $path)) {
        throw "Missing required package file: $path"
    }
}
$bootPayloads = Get-ChildItem -LiteralPath (Join-Path $distDir '_internal\boot') -Filter 'iBEC.*.patched' -ErrorAction SilentlyContinue
if (-not $bootPayloads -or $bootPayloads.Count -lt 11) {
    # PyInstaller may place boot beside exe depending on layout; accept either.
    $bootPayloads = Get-ChildItem -LiteralPath (Join-Path $distDir 'boot') -Filter 'iBEC.*.patched' -ErrorAction SilentlyContinue
}
if (-not $bootPayloads -or $bootPayloads.Count -lt 11) {
    throw "Expected at least 11 patched iBEC payloads in the package."
}

if (-not $SkipSelfTest) {
    Write-Host 'Running --self-test...'
    & (Join-Path $distDir 'UsbObliter8.exe') --self-test
    if ($LASTEXITCODE -ne 0) {
        throw "UsbObliter8 --self-test failed with exit code $LASTEXITCODE"
    }
}

$exePath = Join-Path $distDir 'UsbObliter8.exe'
if ($env:USBOBLITER8_SIGN_PFX) {
    Write-Host 'Authenticode signing UsbObliter8.exe via PFX...'
    $signArgs = @{ Path = @($exePath) }
    if ($AllowSelfSigned -or $env:USBOBLITER8_ALLOW_SELF_SIGNED -eq '1') {
        $signArgs.AllowSelfSigned = $true
    }
    & (Join-Path $PSScriptRoot 'sign_windows.ps1') @signArgs
} else {
    Write-Host 'Skipping PFX signing (USBOBLITER8_SIGN_PFX not set). See docs/CODE_SIGNING.md'
}

if ($SkipPackage) {
    Write-Host "Build finished without packaging (-SkipPackage). Dist: $distDir"
    return
}

$packageArgs = @{ Version = $version }
if ($SkipInstaller) {
    $packageArgs.SkipInstaller = $true
}
& (Join-Path $PSScriptRoot 'package_windows.ps1') @packageArgs
