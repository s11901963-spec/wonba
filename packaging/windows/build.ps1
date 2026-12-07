<#
  The one Windows build used by the release, the Windows CI and the Defender check, so they never differ.
  1. PyInstaller at a pinned version, its bootloader compiled on this machine from source instead of the
     prebuilt one every PyInstaller app in the world shares (a frequent cause of antivirus false positives).
  2. The one-folder app (dist\WONBA) with Windows file properties; WONBA.exe signed when a certificate is configured.
  3. Portable zip and the per-user Inno Setup installer (signed, with its uninstaller, when configured).
  4. dist\WONBA-Windows-build-info.txt: toolchain versions, every Python package version and the SHA-256 of the
     published files, so a build can be checked and repeated.
  Usage (from the repository root, after `pip install -r requirements-windows.txt`):
    packaging\windows\build.ps1 [-Version 1.5.0]
#>
param([string]$Version = "")
$ErrorActionPreference = "Stop"
$PyInstallerVersion = "6.22.3"
$HooksVersion = "2026.10"
if (-not $Version) { $Version = (python -c "import wonba; print(wonba.__version__)").Trim() }
$env:WONBA_VERSION = $Version

# ---- 1. PyInstaller with a bootloader built here
$env:PYINSTALLER_COMPILE_BOOTLOADER = "1"
python -m pip install --no-binary pyinstaller "pyinstaller==$PyInstallerVersion" "pyinstaller-hooks-contrib==$HooksVersion"
if ($LASTEXITCODE) { throw "PyInstaller (with its bootloader compiled from source) did not install" }
$boot = (python -c "import os, PyInstaller; print(os.path.join(os.path.dirname(PyInstaller.__file__), 'bootloader', 'Windows-64bit-intel', 'run.exe'))").Trim()
$bootItem = Get-Item -LiteralPath $boot
$bootHash = (Get-FileHash -LiteralPath $boot -Algorithm SHA256).Hash.ToLower()
$bootFresh = ((Get-Date) - $bootItem.LastWriteTime).TotalMinutes -lt 60
Write-Host "bootloader $boot sha256 $bootHash built $($bootItem.LastWriteTime) (compiled here: $bootFresh)"
if (-not $bootFresh) { throw "the bootloader was not compiled on this machine" }

# ---- 2. the app
python -m PyInstaller --noconfirm --distpath dist --workpath build packaging/wonba.spec
if ($LASTEXITCODE) { throw "PyInstaller failed" }
& "$PSScriptRoot\sign.ps1" dist\WONBA\WONBA.exe

# ---- 3. zip and installer
Compress-Archive -Path dist\WONBA -DestinationPath dist\WONBA-Windows-x64.zip -Force
$iscc = Get-ChildItem "${env:ProgramFiles(x86)}\Inno Setup*\ISCC.exe", "$env:ProgramFiles\Inno Setup*\ISCC.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $iscc) {
  choco install innosetup -y --no-progress | Out-Host
  $iscc = Get-ChildItem "${env:ProgramFiles(x86)}\Inno Setup*\ISCC.exe", "$env:ProgramFiles\Inno Setup*\ISCC.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
}
if (-not $iscc) { throw "ISCC.exe not found after installing Inno Setup" }
$isccArgs = @()
if ($env:WONBA_SIGN_PFX) {
  $env:WONBA_SIGN = "1"
  $isccArgs += "/Swonba=powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File `$q$PSScriptRoot\sign.ps1`$q `$f"
} else { $env:WONBA_SIGN = "" }
& $iscc.FullName @isccArgs packaging\windows\wonba.iss
if ($LASTEXITCODE) { throw "Inno Setup failed" }

# ---- 3b. the same app as a Windows Installer package: msiexec copies the files, nothing runs from the Temp folder
$wixVersion = "5.0.2"
if (-not (Get-Command wix -ErrorAction SilentlyContinue)) {
  dotnet tool install --global wix --version $wixVersion | Out-Host
  $env:PATH = "$env:USERPROFILE\.dotnet\tools;$env:PATH"
}
$appDir = (Resolve-Path dist\WONBA).Path
$icon = (Resolve-Path packaging\assets\wonba.ico).Path
wix build packaging\windows\wonba.wxs -arch x64 -d "Version=$Version" -d "AppDir=$appDir" -d "Icon=$icon" -o dist\WONBA-Windows-x64.msi
if ($LASTEXITCODE) { throw "WiX (MSI) build failed" }
& "$PSScriptRoot\sign.ps1" dist\WONBA-Windows-x64.msi

# ---- 4. build facts
$py = (python --version).Trim()
$lines = @(
  "WONBA $Version for Windows x64",
  "built (UTC): $((Get-Date).ToUniversalTime().ToString('yyyy-MM-dd HH:mm'))  on $((Get-CimInstance Win32_OperatingSystem).Caption)",
  "source commit: $env:GITHUB_SHA",
  "$py, PyInstaller $PyInstallerVersion (hooks $HooksVersion), bootloader compiled on the build machine, sha256 $bootHash; WiX $wixVersion",
  "code signing: $(if ($env:WONBA_SIGN_PFX) { 'yes' } else { 'not configured (unsigned)' })",
  "",
  "SHA-256 of the published files:"
)
foreach ($f in "dist\WONBA-Windows-x64-Setup.exe", "dist\WONBA-Windows-x64.msi", "dist\WONBA-Windows-x64.zip", "dist\WONBA\WONBA.exe") {
  $lines += "  $((Get-FileHash -LiteralPath $f -Algorithm SHA256).Hash.ToLower())  $($f -replace '^dist\\', '')"
}
$lines += "", "Python packages in the app:"
$lines += (python -m pip freeze --all) | ForEach-Object { "  $_" }
$lines -join "`r`n" | Out-File -Encoding utf8 dist\WONBA-Windows-build-info.txt
Get-Content dist\WONBA-Windows-build-info.txt | Select-Object -First 12
