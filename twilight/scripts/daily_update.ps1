# Twilight daily A-share bar update.
# Entry point for Windows Task Scheduler (runs at 23:00 local time).
# Keep this file ASCII only: powershell -File decodes it with the ANSI codepage.

$ErrorActionPreference = "Stop"

$repo = "F:\Code\Twilight\twilight"
$exe = Join-Path $repo ".venv\Scripts\twilight.exe"
$logDir = Join-Path $repo "data\_logs"

Set-Location -Path $repo
if (-not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
}

$log = Join-Path $logDir ("update-" + (Get-Date -Format "yyyyMMdd") + ".log")
$env:PYTHONIOENCODING = "utf-8"

# Retention: update logs older than 30 days are removed (ordered 2026-10-11).
# Scoped to this filename pattern only; each removal is written to today's log first.
$cutoff = (Get-Date).AddDays(-30)
Get-ChildItem -Path $logDir -Filter "update-*.log" -File |
    Where-Object { $_.LastWriteTime -lt $cutoff } |
    ForEach-Object {
        Add-Content -Path $log -Value ("[retention] removing " + $_.Name)
        Remove-Item -Path $_.FullName -Force
    }

# cmd redirection keeps the tool's UTF-8 bytes verbatim in the log file.
cmd /c "`"$exe`" data update >> `"$log`" 2>&1"
$code = $LASTEXITCODE

if ($code -ne 0) {
    Add-Content -Path $log -Value ("[scheduler] data update exit code " + $code)
}

exit $code
