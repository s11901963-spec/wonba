# Start the WONBA UI (opens an Edge app window). Extra args go to `wonba serve`.
Set-Location (Join-Path $PSScriptRoot "..")
python -m wonba serve @args
