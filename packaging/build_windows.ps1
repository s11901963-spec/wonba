# Build WONBA for Windows: venv -> tests -> PyInstaller -> Inno Setup installer (per-user, no admin).
param([switch]$SkipTests)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$env:PYTHONUTF8 = "1"
if (-not (Test-Path .venv-build)) { python -m venv .venv-build }
$py = ".\.venv-build\Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install -r requirements-windows.txt -r requirements-dev.txt
& $py -m compileall -q wonba
if (-not $SkipTests) {
  & $py -m pytest -q tests
  if ($LASTEXITCODE -ne 0) { throw "tests failed - not building" }
}
& $py -m PyInstaller --noconfirm --distpath dist --workpath build packaging\wonba.spec
$iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source
if (-not $iscc) { $c = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"; if (Test-Path $c) { $iscc = $c } }
if ($iscc) { & $iscc packaging\installer.iss; Write-Host "Installer: dist\installer" }
else { Write-Warning "Inno Setup 6 not found: installer not built. dist\wonba\wonba.exe is usable directly." }
