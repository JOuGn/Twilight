# Twilight intraday (60-minute bar) capture for A-shares.
# Entry point for Windows Task Scheduler. Recommended trigger: 15:40 local, Mon-Fri.
#
# Why after the close: iFinD's high-frequency tool returns provisional bars during the
# session (observed 2026-11-04: the 11:30 bar close read 1469.67 at 11:25 and 1467.25 at
# 11:27), and the tool has no date parameter at all, so a missed day cannot be backfilled.
# Keep this file ASCII only: powershell -File decodes it with the ANSI codepage.

$ErrorActionPreference = "Stop"

$repo = "F:\Code\Twilight\twilight"
$exe = Join-Path $repo ".venv\Scripts\twilight.exe"
$universe = Join-Path $repo "config\universe.txt"
$logDir = Join-Path $repo "data\_logs"

Set-Location -Path $repo
if (-not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
}

$log = Join-Path $logDir ("hourly-" + (Get-Date -Format "yyyyMMdd") + ".log")
$env:PYTHONIOENCODING = "utf-8"

if (-not (Test-Path $universe)) {
    Add-Content -Path $log -Value "[scheduler] missing universe file: " + $universe
    Add-Content -Path $log -Value "[scheduler] run: twilight data export-universe --out config\universe.txt"
    exit 2
}

# Retention: hourly logs older than 30 days are removed, same policy as the daily job.
# Scoped to this filename pattern only; each removal is written to today's log first.
$cutoff = (Get-Date).AddDays(-30)
Get-ChildItem -Path $logDir -Filter "hourly-*.log" -File |
    Where-Object { $_.LastWriteTime -lt $cutoff } |
    ForEach-Object {
        Add-Content -Path $log -Value ("[retention] removing " + $_.Name)
        Remove-Item -Path $_.FullName -Force
    }

# cmd redirection keeps the tool's UTF-8 bytes verbatim in the log file.
cmd /c "`"$exe`" data ifind-hourly --symbols `"$universe`" >> `"$log`" 2>&1"
$code = $LASTEXITCODE

if ($code -ne 0) {
    Add-Content -Path $log -Value ("[scheduler] data ifind-hourly exit code " + $code)
}

exit $code
