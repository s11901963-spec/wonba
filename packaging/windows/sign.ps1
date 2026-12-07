<#
  Signs one file with Authenticode (SHA-256 + RFC 3161 timestamp) when a code-signing certificate is configured
  as CI secrets: WONBA_SIGN_PFX (the .pfx file, base64) and WONBA_SIGN_PASSWORD. Without them the file stays
  unsigned and the build says so. Used for WONBA.exe and, through Inno Setup's SignTool, for the installer and
  its uninstaller. A signature proves who published the file and that it was not changed; it does not by itself
  make SmartScreen or antivirus accept a file.
  Usage: packaging\windows\sign.ps1 <file>
#>
param([Parameter(Mandatory = $true)][string]$File)
$ErrorActionPreference = "Stop"
if (-not $env:WONBA_SIGN_PFX) { Write-Host "code signing is not configured: $File stays unsigned"; exit 0 }
$signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" -ErrorAction SilentlyContinue |
  Sort-Object FullName -Descending | Select-Object -First 1
if (-not $signtool) { throw "signtool.exe not found (Windows SDK)" }
$stamp = if ($env:WONBA_SIGN_TIMESTAMP) { $env:WONBA_SIGN_TIMESTAMP } else { "http://timestamp.digicert.com" }
$pfx = Join-Path ([IO.Path]::GetTempPath()) ("wonba-sign-" + [guid]::NewGuid().ToString("N") + ".pfx")
[IO.File]::WriteAllBytes($pfx, [Convert]::FromBase64String($env:WONBA_SIGN_PFX))
try {
  & $signtool.FullName sign /fd SHA256 /td SHA256 /tr $stamp /f $pfx /p $env:WONBA_SIGN_PASSWORD `
    /d "WONBA" /du "https://s11901963-spec.github.io/wonba/" $File
  if ($LASTEXITCODE) { throw "signtool sign failed ($LASTEXITCODE) for $File" }
  $sig = Get-AuthenticodeSignature -LiteralPath $File
  Write-Host "signed $File : $($sig.Status) by $($sig.SignerCertificate.Subject)"
} finally {
  Remove-Item -LiteralPath $pfx -Force -ErrorAction SilentlyContinue
}
