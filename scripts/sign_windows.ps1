[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string[]]$Path,
    [string]$PfxPath = $env:USBOBLITER8_SIGN_PFX,
    [string]$PfxPassword = $env:USBOBLITER8_SIGN_PASSWORD,
    [string]$TimestampUrl = $(if ($env:USBOBLITER8_SIGN_TIMESTAMP_URL) { $env:USBOBLITER8_SIGN_TIMESTAMP_URL } else { 'http://timestamp.digicert.com' }),
    [string]$Description = 'UsbObliter8 Windows 11',
    [switch]$AllowSelfSigned
)

$ErrorActionPreference = 'Stop'

function Find-SignTool {
    $cmd = Get-Command signtool.exe -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }
    $roots = @(
        ${env:ProgramFiles(x86)},
        $env:ProgramFiles
    ) | Where-Object { $_ }
    foreach ($root in $roots) {
        $candidates = Get-ChildItem -Path (Join-Path $root 'Windows Kits\10\bin') -Filter signtool.exe -Recurse -ErrorAction SilentlyContinue |
            Sort-Object FullName -Descending
        if ($candidates) {
            return $candidates[0].FullName
        }
    }
    throw 'signtool.exe not found. Install Windows SDK Signing Tools, or run on windows-latest GitHub Actions.'
}

if (-not $PfxPath) {
    throw 'No certificate specified. Set USBOBLITER8_SIGN_PFX or pass -PfxPath.'
}
if (-not (Test-Path -LiteralPath $PfxPath)) {
    throw "PFX not found: $PfxPath"
}

$signTool = Find-SignTool
$securePassword = $null
$passwordArgs = @()
if ($PfxPassword) {
    $securePassword = ConvertTo-SecureString -String $PfxPassword -AsPlainText -Force
    $passwordArgs = @('/p', $PfxPassword)
}

foreach ($target in $Path) {
    if (-not (Test-Path -LiteralPath $target)) {
        throw "File to sign not found: $target"
    }
    Write-Host "Signing $target with $PfxPath"
    & $signTool sign `
        /fd SHA256 `
        /td SHA256 `
        /tr $TimestampUrl `
        /d $Description `
        /f $PfxPath `
        @passwordArgs `
        $target
    if ($LASTEXITCODE -ne 0) {
        throw "signtool failed for $target (exit $LASTEXITCODE)"
    }

    $signature = Get-AuthenticodeSignature -LiteralPath $target
    if ($signature.Status -eq 'Valid') {
        Write-Host "Signature valid: $($signature.SignerCertificate.Subject)"
        continue
    }
    if ($AllowSelfSigned -and $signature.Status -in @('UnknownError', 'NotTrusted')) {
        Write-Warning "Signed with a certificate that is not trusted by this machine (typical for self-signed): $($signature.StatusMessage)"
        continue
    }
    throw "Authenticode verification failed for $target : $($signature.Status) $($signature.StatusMessage)"
}

if ($securePassword) {
    $securePassword.Dispose()
}
