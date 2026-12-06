# Fetch the reviewed repositories listed in third_party/repos.json (needs internet and git).
param([string]$Dest = "third_party\src", [string[]]$Only = @())
Set-Location (Join-Path $PSScriptRoot "..")
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
$repos = (Get-Content third_party\repos.json -Raw -Encoding UTF8 | ConvertFrom-Json).repos
foreach ($r in $repos) {
  if ($Only.Count -gt 0 -and -not ($Only -contains $r.name)) { continue }
  $target = Join-Path $Dest $r.name
  if (Test-Path $target) { Write-Host "exists   $($r.name)"; continue }
  Write-Host ("fetch    {0,-18} {1,-14} {2}" -f $r.name, $r.license, $r.decision)
  if (-not $r.fetch -or $r.fetch -eq "git") { git clone --depth 1 $r.url $target }
  elseif ($r.fetch -like "pip:*") { python -m pip download --no-deps --no-binary :all: $r.fetch.Substring(4) -d $target }
}
