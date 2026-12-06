# compileall + full test suite on Windows (runs the Windows-only tests too).
Set-Location (Join-Path $PSScriptRoot "..")
$env:PYTHONUTF8 = "1"
python -m compileall -q wonba tests
if ($LASTEXITCODE -ne 0) { exit 1 }
python -c "import pytest" 2>$null
if ($LASTEXITCODE -eq 0) { python -m pytest -q tests @args } else { python -m unittest discover -s tests -v }
exit $LASTEXITCODE
