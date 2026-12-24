# Installs what windows.ps1 built on this computer, tries it, installs it once more over itself, and removes it.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force report | Out-Null
$program = "$env:LOCALAPPDATA\Programs\NEXORA"; $data = "$env:LOCALAPPDATA\NEXORA"; $py = "$program\python\python.exe"; $log = @()
function Note($text) { $script:log += $text; Write-Output $text; $script:log | Set-Content -Encoding utf8 report\windows.txt }
function Install { $t = Get-Date; $p = Start-Process -Wait -PassThru .\dist\NEXORA-Setup.exe -ArgumentList "/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART","/LOG=report\setup.log"; if ($p.ExitCode) { throw "The installer ended with $($p.ExitCode)" }; "{0:n0} s" -f ((Get-Date) - $t).TotalSeconds }

Note "Windows: $((Get-CimInstance Win32_OperatingSystem).Caption) $((Get-CimInstance Win32_OperatingSystem).Version)"
Note "Python: $(& build\python\python.exe -V), signed by $((Get-AuthenticodeSignature build\python\python.exe).SignerCertificate.Subject)"
Note "Installed in $(Install)"
Note "On disk: $([math]::Round((Get-ChildItem -Recurse $program | Measure-Object Length -Sum).Sum / 1MB)) MB; setup file: $([math]::Round((Get-Item dist\NEXORA-Setup.exe).Length / 1MB, 1)) MB"
python try.py report\windows.json $py -I -m nexora.desktop
$tried = $LASTEXITCODE
Copy-Item "$data\logs\*" report\ -ErrorAction SilentlyContinue
$run = (Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -ErrorAction SilentlyContinue).NEXORA
Note "Begins with Windows: $run"
Note "In the start menu: $((Get-ChildItem "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\NEXORA*.lnk").Name -join ', ')"
if (Test-Path windows-pictures.ps1) { try { .\windows-pictures.ps1 } catch { Note "Pictures: $_" } }
Note "Installed again over itself, while it was running, in $(Install)"
& $py -I -m nexora.desktop start --no-browser
$plants = & $py -I -c "import sqlite3,os; print(sqlite3.connect(os.path.join(os.environ['LOCALAPPDATA'],'NEXORA','data','nexora.db')).execute('select count(*) from plants').fetchone()[0])"
Note "Factories kept after the update: $plants"
if ($plants -lt 1) { throw "The update lost the data." }
$un = Start-Process -Wait -PassThru "$program\unins000.exe" -ArgumentList "/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART"
Start-Sleep 5
$left = Test-Path $py; $run = (Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -ErrorAction SilentlyContinue).NEXORA
Note "Removed: program left: $left, begins with Windows: '$run', data kept: $(Test-Path "$data\data\nexora.db")"
if ($left -or $run -or -not (Test-Path "$data\data\nexora.db")) { throw "Removing it did not do what it promises." }
if ($tried) { throw "Some steps failed; see report\windows.json" }
