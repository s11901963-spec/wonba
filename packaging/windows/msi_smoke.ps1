<#
  The MSI on a real machine: install for this user with Windows' own installer (no administrator rights), start the
  app and wait for its UI to answer, uninstall, and check that nothing is left. Exit code 0 only when all of it worked.
  Usage: packaging\windows\msi_smoke.ps1 <path to WONBA-Windows-x64.msi>
#>
param([Parameter(Mandatory = $true)][string]$Msi)
$ErrorActionPreference = "Stop"
$Msi = (Resolve-Path $Msi).Path
$dir = Join-Path $env:LOCALAPPDATA "Programs\WONBA"
# an Inno Setup copy in the same folder (from an earlier step) is removed first
$inno = Get-ChildItem -LiteralPath $dir -Filter "unins*.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($inno) {
  Start-Process -FilePath $inno.FullName -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait
  for ($i = 0; $i -lt 60 -and (Test-Path (Join-Path $dir "WONBA.exe")); $i++) { Start-Sleep 1 }
}
$log = Join-Path $env:RUNNER_TEMP "msi-install.log"
$p = Start-Process msiexec.exe -ArgumentList "/i `"$Msi`" /qn /norestart /l*v `"$log`"" -Wait -PassThru
Write-Host "msi install exit $($p.ExitCode)"
if ($p.ExitCode -ne 0) { Get-Content $log -Tail 40; throw "MSI install failed ($($p.ExitCode))" }
if (-not (Test-Path (Join-Path $dir "WONBA.exe"))) { throw "WONBA.exe is not in $dir after the MSI install" }
$files = @(Get-ChildItem -LiteralPath $dir -Recurse -File).Count
$menu = Test-Path (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\WONBA\WONBA.lnk")
Write-Host "installed: $files files, start menu shortcut $menu"
python packaging/smoke.py (Join-Path $dir "WONBA.exe")
if ($LASTEXITCODE) { throw "the app installed by the MSI did not answer" }
$q = Start-Process msiexec.exe -ArgumentList "/x `"$Msi`" /qn /norestart" -Wait -PassThru
Write-Host "msi uninstall exit $($q.ExitCode)"
Start-Sleep 2
$left = @(Get-ChildItem -LiteralPath $dir -Recurse -File -ErrorAction SilentlyContinue).Count
$menuLeft = Test-Path (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\WONBA")
Write-Host "after uninstall: $left files left, start menu left $menuLeft"
if ($q.ExitCode -ne 0 -or $left -ne 0 -or $menuLeft) { throw "the MSI uninstall left something behind" }
Write-Host "MSI: install, run and uninstall all worked"
