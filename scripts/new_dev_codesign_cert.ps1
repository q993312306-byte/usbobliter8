[CmdletBinding()]
param(
    [string]$OutDir = "",
    [string]$Password = "UsbObliter8-Dev-Only",
    [string]$Subject = "CN=UsbObliter8 Community Dev Signing"
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $OutDir) {
    $OutDir = Join-Path $repoRoot 'certs'
}
if (-not (Test-Path -LiteralPath $OutDir)) {
    New-Item -ItemType Directory -Path $OutDir | Out-Null
}

$pfxPath = Join-Path $OutDir 'usbobliter8-dev.pfx'
$cerPath = Join-Path $OutDir 'usbobliter8-dev.cer'

Write-Warning @'
This creates a SELF-SIGNED code signing certificate.
It is useful for local pipeline testing only.
Windows SmartScreen will still warn end users until you use a public CA
or SignPath Foundation certificate. Do NOT distribute the PFX.
'@

$cert = New-SelfSignedCertificate `
    -Type CodeSigningCert `
    -Subject $Subject `
    -KeyExportPolicy Exportable `
    -KeySpec Signature `
    -KeyLength 2048 `
    -HashAlgorithm SHA256 `
    -CertStoreLocation 'Cert:\CurrentUser\My' `
    -NotAfter (Get-Date).AddYears(2)

$secure = ConvertTo-SecureString -String $Password -Force -AsPlainText
Export-PfxCertificate -Cert $cert -FilePath $pfxPath -Password $secure | Out-Null
Export-Certificate -Cert $cert -FilePath $cerPath | Out-Null
Remove-Item -LiteralPath "Cert:\CurrentUser\My\$($cert.Thumbprint)" -Force

@"
Created:
  PFX: $pfxPath
  CER: $cerPath
  Password: $Password

Usage:
  `$env:USBOBLITER8_SIGN_PFX = '$pfxPath'
  `$env:USBOBLITER8_SIGN_PASSWORD = '$Password'
  .\scripts\build_windows.ps1 -AllowSelfSigned

Remember: self-signed builds are for developers. Public free signing for
releases should use SignPath Foundation (see docs/CODE_SIGNING.md).
"@ | Write-Host
