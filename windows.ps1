# Builds NEXORA-Setup.exe on a Windows computer:  powershell -File windows.ps1 -Version 1.0.0
param([string]$Version = "0.0.0")
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
Set-Location $PSScriptRoot
Remove-Item -Recurse -Force build, dist, work -ErrorAction SilentlyContinue
New-Item -ItemType Directory build, dist, work | Out-Null

# Python for Windows as python.org publishes and signs it: the newest 3.13 that has a build for Windows
$versions = [regex]::Matches((Invoke-WebRequest https://www.python.org/ftp/python/ -UseBasicParsing).Content, 'href="(3\.13\.\d+)/"') | ForEach-Object { [version]$_.Groups[1].Value } | Sort-Object -Descending
foreach ($v in $versions) {
  try { Invoke-WebRequest "https://www.python.org/ftp/python/$v/python-$v-embed-amd64.zip" -OutFile work\python.zip -UseBasicParsing; break } catch { Write-Output "Python $v has no build for Windows" }
}
Expand-Archive work\python.zip build\python
$signed = Get-AuthenticodeSignature build\python\python.exe
if ($signed.Status -ne "Valid" -or $signed.SignerCertificate.Subject -notmatch "Python Software Foundation") { throw "This Python was not signed by the Python Software Foundation: $($signed.Status)" }
Set-Content -Encoding ascii (Get-Item build\python\python*._pth).FullName @("$((Get-Item build\python\python3??.zip).Name)", ".", "..\app", "..\packages")

tar -xzf payload.tar.gz -C build
python -m pip install --disable-pip-version-check --no-deps --only-binary=:all: --python-version 3.13 --platform win_amd64 --target build\packages -r requirements.lock
if ($LASTEXITCODE) { throw "The libraries could not be fetched." }
python slim.py build\packages
build\python\python.exe -m compileall -q -j 0 --invalidation-mode unchecked-hash build\app build\packages | Out-Null
Get-ChildItem -Recurse build\packages\bin -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force

python pictures.py build
$inno = (Get-ChildItem "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 7\ISCC.exe" -ErrorAction SilentlyContinue | Select-Object -First 1).FullName
if (-not $inno) { choco install innosetup --no-progress -y | Out-Null; $inno = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
$arabic = Join-Path (Split-Path $inno) "Languages\Arabic.isl"
if (-not (Test-Path $arabic)) { $arabic = "compiler:Default.isl"; Write-Output "NOTE: this Inno Setup has no Arabic" }
& $inno /Q "/DVersion=$Version" "/DArabicFile=$arabic" windows.iss
if ($LASTEXITCODE) { throw "The installer could not be made." }
Get-Item dist\NEXORA-Setup.exe | Select-Object Name, Length
