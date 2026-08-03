[CmdletBinding()]
param(
    [switch]$SkipInstaller,
    [string]$Version = '1.2.8'
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$releaseDir = Join-Path $repoRoot 'release'
$distDir = Join-Path $repoRoot 'dist\UsbObliter8'

Set-Location -LiteralPath $repoRoot

if (-not (Test-Path -LiteralPath (Join-Path $distDir 'UsbObliter8.exe'))) {
    throw "Missing build output: $distDir\UsbObliter8.exe"
}

if (-not (Test-Path -LiteralPath $releaseDir)) {
    New-Item -ItemType Directory -Path $releaseDir | Out-Null
}

$portableZip = Join-Path $releaseDir "UsbObliter8-$Version-Windows-x64-Portable.zip"
if (Test-Path -LiteralPath $portableZip) {
    Remove-Item -LiteralPath $portableZip -Force
}
Compress-Archive -Path (Join-Path $distDir '*') -DestinationPath $portableZip -CompressionLevel Optimal -Force

$isccCandidates = @(
    (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe')
)
$iscc = $isccCandidates | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
$setupExe = Join-Path $releaseDir "UsbObliter8-$Version-Windows-x64-Setup.exe"
if (-not $SkipInstaller -and $iscc) {
    & $iscc (Join-Path $repoRoot 'packaging\installer.iss')
} elseif (-not $SkipInstaller) {
    Write-Warning 'Inno Setup 6 was not found; portable ZIP was created, installer was skipped.'
}

# Optional post-package signing for installer (PFX path).
if ($env:USBOBLITER8_SIGN_PFX -and (Test-Path -LiteralPath $setupExe)) {
    $signArgs = @{
        Path = @($setupExe)
    }
    if ($env:USBOBLITER8_ALLOW_SELF_SIGNED -eq '1') {
        $signArgs.AllowSelfSigned = $true
    }
    & (Join-Path $PSScriptRoot 'sign_windows.ps1') @signArgs
}

$artifacts = Get-ChildItem -LiteralPath $releaseDir -File | Where-Object Name -ne 'SHA256SUMS.txt'
$hashLines = foreach ($artifact in $artifacts) {
    $hash = Get-FileHash -Algorithm SHA256 -LiteralPath $artifact.FullName
    "$($hash.Hash)  $($artifact.Name)"
}
$hashLines | Set-Content -LiteralPath (Join-Path $releaseDir 'SHA256SUMS.txt') -Encoding ascii
$artifacts | Select-Object Name, Length, LastWriteTime
