[CmdletBinding()]
param(
    [switch]$SkipInstall,
    [switch]$SkipInstaller
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $repoRoot '.venv\Scripts\python.exe'
$releaseDir = Join-Path $repoRoot 'release'
$distDir = Join-Path $repoRoot 'dist\UsbObliter8'

Set-Location -LiteralPath $repoRoot

if (-not (Test-Path -LiteralPath $venvPython)) {
    python -m venv .venv
}

if (-not $SkipInstall) {
    & $venvPython -m pip install -r requirements-dev.txt
}

& $venvPython -m pytest -q -p no:xonsh
& $venvPython -m PyInstaller --noconfirm --clean usbobliter8-win.spec

Copy-Item -LiteralPath (Join-Path $repoRoot 'README.md') -Destination $distDir -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'LICENSE') -Destination $distDir -Force
Copy-Item -LiteralPath (Join-Path $repoRoot 'THIRD_PARTY_NOTICES.md') -Destination $distDir -Force

$toolsDir = Join-Path $distDir 'tools'
if (-not (Test-Path -LiteralPath $toolsDir)) {
    New-Item -ItemType Directory -Path $toolsDir | Out-Null
}
$zadigPath = Join-Path $toolsDir 'zadig-2.9.exe'
$zadigUrl = 'https://github.com/pbatard/libwdi/releases/download/v1.5.1/zadig-2.9.exe'
$zadigSha256 = '4ECAA95DF3DA3621486A043AEF8B3050B8BAFE7C901402871E816229EF82039B'
Invoke-WebRequest -Uri $zadigUrl -OutFile $zadigPath
$actualZadigHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $zadigPath).Hash
if ($actualZadigHash -ne $zadigSha256) {
    throw "Zadig SHA-256 mismatch: $actualZadigHash"
}
$zadigSignature = Get-AuthenticodeSignature -LiteralPath $zadigPath
if ($zadigSignature.Status -ne 'Valid') {
    throw "Zadig Authenticode signature is not valid: $($zadigSignature.Status)"
}
Copy-Item -LiteralPath (Join-Path $repoRoot 'packaging\zadig.ini') -Destination $toolsDir -Force
Invoke-WebRequest -Uri 'https://raw.githubusercontent.com/pbatard/libwdi/v1.5.1/COPYING' -OutFile (Join-Path $toolsDir 'ZADIG-LICENSE.txt')

# Keep a copy under _internal/tools so frozen code and Zadig share one tools tree.
$internalTools = Join-Path $distDir '_internal\tools'
if (-not (Test-Path -LiteralPath $internalTools)) {
    New-Item -ItemType Directory -Path $internalTools | Out-Null
}
Copy-Item -LiteralPath $zadigPath -Destination (Join-Path $internalTools 'zadig-2.9.exe') -Force
Copy-Item -LiteralPath (Join-Path $toolsDir 'zadig.ini') -Destination $internalTools -Force
$repoTools = Join-Path $repoRoot 'tools'
if (-not (Test-Path -LiteralPath $repoTools)) {
    New-Item -ItemType Directory -Path $repoTools | Out-Null
}
$wdiSimple = Join-Path $repoTools 'wdi-simple.exe'
if (-not (Test-Path -LiteralPath $wdiSimple)) {
    $wdiUrl = 'https://github.com/raspberrypi/usbboot/raw/master/win32/redist/wdi-simple.exe'
    Invoke-WebRequest -Uri $wdiUrl -OutFile $wdiSimple
}
Copy-Item -LiteralPath $wdiSimple -Destination (Join-Path $toolsDir 'wdi-simple.exe') -Force
Copy-Item -LiteralPath $wdiSimple -Destination (Join-Path $internalTools 'wdi-simple.exe') -Force

if (-not (Test-Path -LiteralPath $releaseDir)) {
    New-Item -ItemType Directory -Path $releaseDir | Out-Null
}

$portableZip = Join-Path $releaseDir 'UsbObliter8-1.2.7-Windows-x64-Portable.zip'
Compress-Archive -Path (Join-Path $distDir '*') -DestinationPath $portableZip -CompressionLevel Optimal -Force

$isccCandidates = @(
    (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe')
)
$iscc = $isccCandidates | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
if (-not $SkipInstaller -and $iscc) {
    & $iscc (Join-Path $repoRoot 'packaging\installer.iss')
} elseif (-not $SkipInstaller) {
    Write-Warning 'Inno Setup 6 was not found; portable ZIP was created, installer was skipped.'
}

$artifacts = Get-ChildItem -LiteralPath $releaseDir -File | Where-Object Name -ne 'SHA256SUMS.txt'
$hashLines = foreach ($artifact in $artifacts) {
    $hash = Get-FileHash -Algorithm SHA256 -LiteralPath $artifact.FullName
    "$($hash.Hash)  $($artifact.Name)"
}
$hashLines | Set-Content -LiteralPath (Join-Path $releaseDir 'SHA256SUMS.txt') -Encoding ascii
$artifacts | Select-Object Name, Length, LastWriteTime
