[CmdletBinding()]
param(
    [string]$ToolsDir = ""
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $ToolsDir) {
    $ToolsDir = Join-Path $repoRoot 'tools'
}

if (-not (Test-Path -LiteralPath $ToolsDir)) {
    New-Item -ItemType Directory -Path $ToolsDir | Out-Null
}

function Assert-Sha256([string]$Path, [string]$Expected) {
    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToUpperInvariant()
    $expected = $Expected.ToUpperInvariant()
    if ($actual -ne $expected) {
        throw "SHA-256 mismatch for $(Split-Path -Leaf $Path): $actual (expected $expected)"
    }
}

# Official EV-signed Zadig 2.9 from libwdi v1.5.1.
$zadigPath = Join-Path $ToolsDir 'zadig-2.9.exe'
$zadigUrl = 'https://github.com/pbatard/libwdi/releases/download/v1.5.1/zadig-2.9.exe'
$zadigSha256 = '4ECAA95DF3DA3621486A043AEF8B3050B8BAFE7C901402871E816229EF82039B'
if (-not (Test-Path -LiteralPath $zadigPath)) {
    Write-Host "Downloading Zadig 2.9..."
    Invoke-WebRequest -Uri $zadigUrl -OutFile $zadigPath
}
Assert-Sha256 $zadigPath $zadigSha256
$zadigSignature = Get-AuthenticodeSignature -LiteralPath $zadigPath
if ($zadigSignature.Status -ne 'Valid') {
    throw "Zadig Authenticode signature is not valid: $($zadigSignature.Status)"
}
Invoke-WebRequest -Uri 'https://raw.githubusercontent.com/pbatard/libwdi/v1.5.1/COPYING' `
    -OutFile (Join-Path $ToolsDir 'ZADIG-LICENSE.txt')
Copy-Item -LiteralPath (Join-Path $repoRoot 'packaging\zadig.ini') `
    -Destination (Join-Path $ToolsDir 'zadig.ini') -Force

# Pinned wdi-simple from raspberrypi/usbboot (unsigned upstream redistributable).
$wdiCommit = 'b6241dc308e909f7e3065721131dd17a320fe598'
$wdiPath = Join-Path $ToolsDir 'wdi-simple.exe'
$wdiUrl = "https://raw.githubusercontent.com/raspberrypi/usbboot/$wdiCommit/win32/redist/wdi-simple.exe"
$wdiSha256 = 'E5C3C51396E5AEACC5B63D2991623894EB5A6A8981B7AEF680E1D0D8AF8A4387'
if (-not (Test-Path -LiteralPath $wdiPath)) {
    Write-Host "Downloading pinned wdi-simple.exe ($wdiCommit)..."
    Invoke-WebRequest -Uri $wdiUrl -OutFile $wdiPath
}
Assert-Sha256 $wdiPath $wdiSha256
Invoke-WebRequest -Uri "https://raw.githubusercontent.com/raspberrypi/usbboot/$wdiCommit/win32/LICENSE.txt" `
    -OutFile (Join-Path $ToolsDir 'WDI-SIMPLE-LICENSE.txt')

Write-Host "Windows tools ready in $ToolsDir"
Get-ChildItem -LiteralPath $ToolsDir | Select-Object Name, Length, LastWriteTime
