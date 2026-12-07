# Weekly Kalshi/Polymarket archive snapshot (run by Windows Task Scheduler).
# Appends to the local, gitignored archive; existing data is never overwritten.
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
$logDir = Join-Path $repo "data\raw\markets\_logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir ("archive_{0:yyyy-MM-dd_HHmm}.log" -f (Get-Date))
$env:PYTHONUNBUFFERED = "1"
$env:PYTHONIOENCODING = "utf-8"
& "$repo\.venv\Scripts\python.exe" -m src.archive_markets *> $log
"exit code: $LASTEXITCODE" | Out-File -Append -Encoding utf8 $log
