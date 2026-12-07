<#
  Microsoft Defender check for WONBA's Windows files, on a throwaway CI machine (Windows PowerShell 5.1).
  1. Turns Defender into a real scanner here: removes the runner's blanket exclusions, turns real-time,
     behavior and download (IOAV) protection on, cloud lookups on, sample submission OFF (nothing is uploaded),
     potentially-unwanted-app blocking on, and updates the signatures.
  2. Scans every file given (installer, zip) and the zip's extracted folder, without quarantining (-DisableRemediation).
  3. With -Install: installs silently for this user, runs the app as a user would (real-time protection on),
     scans the installed folder, uninstalls and checks what is left.
  4. Writes report.json and report.md: Defender versions, every detection (threat name, file, SHA-256),
     Defender's own event log entries, file signature and version-info facts, install/run/uninstall results.
  Usage: packaging\windows\defender_scan.ps1 -Files <folder> -Out <folder> [-Label v1.5.0] [-Install]
#>
param(
  [Parameter(Mandatory = $true)][string]$Files,
  [Parameter(Mandatory = $true)][string]$Out,
  [string]$Label = "scan",
  [switch]$Install
)
$ErrorActionPreference = "Continue"
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$Files = (Resolve-Path $Files).Path
$mp = Join-Path $env:ProgramFiles "Windows Defender\MpCmdRun.exe"
$start = Get-Date
$os = Get-CimInstance Win32_OperatingSystem
$report = [ordered]@{
  label = $Label
  time_utc = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
  machine = "$($os.Caption) $($os.Version) (GitHub-hosted runner)"
}

function DefenderStatus {
  $s = Get-MpComputerStatus
  [ordered]@{
    service = $s.AMServiceEnabled; antivirus = $s.AntivirusEnabled; realtime = $s.RealTimeProtectionEnabled
    behavior = $s.BehaviorMonitorEnabled; download_scan = $s.IoavProtectionEnabled
    engine = $s.AMEngineVersion; platform = $s.AMProductVersion
    signatures = $s.AntivirusSignatureVersion; signatures_updated = "$($s.AntivirusSignatureLastUpdated)"
  }
}

# ---- 1. a real scanner on this throwaway machine
$before = Get-MpPreference
$removed = @()
foreach ($kind in "ExclusionPath", "ExclusionProcess", "ExclusionExtension") {
  $vals = @($before.$kind | Where-Object { $_ })
  if ($vals.Count) {
    $removed += $vals
    $splat = @{ $kind = $vals }
    Remove-MpPreference @splat -ErrorAction SilentlyContinue
  }
}
$report.runner_exclusions_removed = $removed
$set = @{
  DisableRealtimeMonitoring = $false; DisableBehaviorMonitoring = $false; DisableIOAVProtection = $false
  DisableScriptScanning = $false; DisableArchiveScanning = $false
  MAPSReporting = "Advanced"; SubmitSamplesConsent = "NeverSend"; PUAProtection = "Enabled"
}
foreach ($k in $set.Keys) {
  $one = @{ $k = $set[$k] }
  try { Set-MpPreference @one -ErrorAction Stop } catch { Write-Host "Set-MpPreference $k failed: $($_.Exception.Message)" }
}
$upd = & $mp -SignatureUpdate 2>&1 | Out-String
Write-Host $upd
$report.defender = DefenderStatus
$pref = Get-MpPreference
$report.settings = [ordered]@{
  cloud_lookups = "$($pref.MAPSReporting)"; sample_submission = "$($pref.SubmitSamplesConsent) (2 = never send)"
  cloud_block_level = "$($pref.CloudBlockLevel)"; pua = "$($pref.PUAProtection)"
  exclusions_left = @($pref.ExclusionPath) + @($pref.ExclusionProcess) + @($pref.ExclusionExtension) | Where-Object { $_ }
}

# ---- helpers
function Hash($p) { if (Test-Path -LiteralPath $p -PathType Leaf) { (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash.ToLower() } else { $null } }
function Facts($p) {
  if (-not (Test-Path -LiteralPath $p -PathType Leaf)) { return $null }
  $i = Get-Item -LiteralPath $p
  $sig = Get-AuthenticodeSignature -LiteralPath $p
  [ordered]@{
    file = $i.Name; bytes = $i.Length; sha256 = Hash $p
    signature = "$($sig.Status)"; signer = $(if ($sig.SignerCertificate) { $sig.SignerCertificate.Subject } else { $null })
    company = $i.VersionInfo.CompanyName; product = $i.VersionInfo.ProductName; description = $i.VersionInfo.FileDescription
    file_version = $i.VersionInfo.FileVersion; copyright = $i.VersionInfo.LegalCopyright; original_name = $i.VersionInfo.OriginalFilename
  }
}
function Scan($path, $what) {
  $t = Get-Date
  $o = & $mp -Scan -ScanType 3 -File $path -DisableRemediation 2>&1 | Out-String
  $code = $LASTEXITCODE
  $threats = @(); $cur = $null
  foreach ($line in ($o -split "`r?`n")) {
    if ($line -match '^\s*Threat\s*:\s*(.+?)\s*$') { $cur = [ordered]@{ threat = $Matches[1]; files = @() }; $threats += $cur }
    elseif ($cur -and $line -match '^\s*(file|containerfile)\s*:\s*(.+?)\s*$') { $cur.files += $Matches[2] }
  }
  [ordered]@{ what = $what; path = $path; exit_code = $code; seconds = [math]::Round(((Get-Date) - $t).TotalSeconds, 1); threats = $threats; output = $o.Trim() }
}

# ---- 2. the files as downloaded, and the portable zip's contents
$report.files = @(Get-ChildItem -LiteralPath $Files -File | ForEach-Object { Facts $_.FullName })
$scans = @()
foreach ($f in Get-ChildItem -LiteralPath $Files -File) { $scans += Scan $f.FullName "downloaded file" }
$zip = Get-ChildItem -LiteralPath $Files -Filter "*.zip" | Select-Object -First 1
$portable = $null
if ($zip) {
  $portable = Join-Path $env:TEMP "wonba-portable"
  Expand-Archive -LiteralPath $zip.FullName -DestinationPath $portable -Force
  $scans += Scan $portable "portable folder (unzipped)"
  $exe = Get-ChildItem -LiteralPath $portable -Recurse -Filter "WONBA.exe" | Select-Object -First 1
  if ($exe) { $report.app_exe = Facts $exe.FullName }
  $report.portable_counts = [ordered]@{
    files = @(Get-ChildItem -LiteralPath $portable -Recurse -File).Count
    exe = @(Get-ChildItem -LiteralPath $portable -Recurse -Include *.exe).Count
    dll_pyd = @(Get-ChildItem -LiteralPath $portable -Recurse -Include *.dll, *.pyd).Count
  }
}

# ---- 3. install, run as a user would, scan the installed app, uninstall
if ($Install) {
  $setup = Get-ChildItem -LiteralPath $Files -Filter "*Setup.exe" | Select-Object -First 1
  $dir = Join-Path $env:LOCALAPPDATA "Programs\WONBA"
  $ins = [ordered]@{ installer = $setup.Name }
  $t = Get-Date
  $p = Start-Process -FilePath $setup.FullName -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/CURRENTUSER' -PassThru -Wait
  $ins.exit_code = $p.ExitCode
  $ins.seconds = [math]::Round(((Get-Date) - $t).TotalSeconds, 1)
  $ins.installed = Test-Path (Join-Path $dir "WONBA.exe")
  $ins.files = @(Get-ChildItem -LiteralPath $dir -Recurse -File -ErrorAction SilentlyContinue).Count
  $ins.start_menu = Test-Path (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\WONBA\WONBA.lnk")
  $ins.admin_needed = $false
  $ins.autostart_entries = @(Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -ErrorAction SilentlyContinue | Get-Member -MemberType NoteProperty | Where-Object { $_.Name -match 'wonba' } | ForEach-Object Name)
  $report.install = $ins
  if ($ins.installed) {
    # real-time protection is on: start the app the way a user does and let it answer
    $smoke = & python packaging\smoke.py (Join-Path $dir "WONBA.exe") 2>&1 | Out-String
    $report.run = [ordered]@{ exit_code = $LASTEXITCODE; answered = ($LASTEXITCODE -eq 0); log_tail = ($smoke.Trim() -split "`r?`n" | Select-Object -Last 12) -join "`n" }
    $scans += Scan $dir "installed folder"
    $un = Get-ChildItem -LiteralPath $dir -Filter "unins*.exe" | Select-Object -First 1
    $u = [ordered]@{ uninstaller = $(if ($un) { $un.Name } else { $null }) }
    if ($un) {
      $q = Start-Process -FilePath $un.FullName -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -PassThru -Wait
      $u.exit_code = $q.ExitCode
      for ($i = 0; $i -lt 60 -and (Test-Path (Join-Path $dir "WONBA.exe")); $i++) { Start-Sleep 1 }   # the uninstaller finishes from a temp copy
      Start-Sleep 2
      $u.app_removed = -not (Test-Path (Join-Path $dir "WONBA.exe"))
      $u.files_left = @(Get-ChildItem -LiteralPath $dir -Recurse -File -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName.Substring($dir.Length + 1) })
      $u.start_menu_left = Test-Path (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\WONBA")
    }
    $report.uninstall = $u
  }
}

# ---- 4. what Defender itself recorded
$report.scans = $scans
$names = @{}
foreach ($t in @(Get-MpThreat -ErrorAction SilentlyContinue)) { $names["$($t.ThreatID)"] = $t.ThreatName }
$report.detections = @(Get-MpThreatDetection -ErrorAction SilentlyContinue | Where-Object { $_.InitialDetectionTime -ge $start.AddMinutes(-1) } | ForEach-Object {
  $res = @($_.Resources | ForEach-Object { "$_" })
  [ordered]@{
    threat = $names["$($_.ThreatID)"]; threat_id = $_.ThreatID; time = "$($_.InitialDetectionTime)"
    process = $_.ProcessName; source = $_.DetectionSourceTypeID; action_success = $_.ActionSuccess
    resources = $res
    sha256 = @($res | ForEach-Object { $f = ($_ -replace '^(file|containerfile|behavior|process):_?', ''); Hash $f } | Where-Object { $_ })
  }
})
$report.events = @(Get-WinEvent -FilterHashtable @{ LogName = 'Microsoft-Windows-Windows Defender/Operational'; Id = 1006, 1007, 1008, 1015, 1116, 1117, 1118, 1119; StartTime = $start } -ErrorAction SilentlyContinue |
  ForEach-Object { [ordered]@{ time = "$($_.TimeCreated)"; id = $_.Id; text = ($_.Message -replace '\s+', ' ').Substring(0, [math]::Min(700, ($_.Message -replace '\s+', ' ').Length)) } })
$report.defender_after = DefenderStatus
$threatCount = @($scans | ForEach-Object { $_.threats }).Count + @($report.detections).Count
$report.verdict = $(if ($threatCount -eq 0 -and @($report.events | Where-Object { $_.id -in 1006, 1015, 1116 }).Count -eq 0) { "clean" } else { "detected" })

$report | ConvertTo-Json -Depth 8 | Out-File -Encoding utf8 (Join-Path $Out "report.json")

# ---- short readable summary
$md = @("# Defender check: $Label", "", "Machine: $($report.machine)", "Defender: engine $($report.defender.engine), platform $($report.defender.platform), signatures $($report.defender.signatures) ($($report.defender.signatures_updated)); real-time $($report.defender.realtime), behavior $($report.defender.behavior), cloud lookups $($report.settings.cloud_lookups), samples $($report.settings.sample_submission)", "", "**Verdict: $($report.verdict)**", "", "## Scans")
foreach ($s in $scans) {
  $md += "- $($s.what): ``$([IO.Path]::GetFileName($s.path))`` exit $($s.exit_code), $($s.seconds)s, threats: " + $(if ($s.threats.Count) { ($s.threats | ForEach-Object { "$($_.threat) in $($_.files -join ', ')" }) -join '; ' } else { "none" })
}
$md += "", "## Detections recorded by Defender"
if (@($report.detections).Count) { foreach ($d in $report.detections) { $md += "- $($d.threat) (id $($d.threat_id)) at $($d.time): $($d.resources -join ', ') sha256 $($d.sha256 -join ', ')" } } else { $md += "- none" }
$md += "", "## Files"
foreach ($f in @($report.files) + @($report.app_exe)) { if ($f) { $md += "- $($f.file): $($f.bytes) bytes, sha256 $($f.sha256), signature $($f.signature), company '$($f.company)', product '$($f.product)', version '$($f.file_version)'" } }
if ($report.install) { $md += "", "## Install / run / uninstall", "- install: exit $($report.install.exit_code), installed $($report.install.installed), $($report.install.files) files, start menu $($report.install.start_menu), autostart entries: $(@($report.install.autostart_entries).Count)" }
if ($report.run) { $md += "- run: answered $($report.run.answered)" }
if ($report.uninstall) { $md += "- uninstall: exit $($report.uninstall.exit_code), app removed $($report.uninstall.app_removed), files left $(@($report.uninstall.files_left).Count), start menu left $($report.uninstall.start_menu_left)" }
$md -join "`n" | Out-File -Encoding utf8 (Join-Path $Out "report.md")
Get-Content (Join-Path $Out "report.md")
