@echo off
REM ============================================================
REM  LoreVault Windows one-click launcher
REM
REM  Runs:  conda run -n LoreVault lv run ^<site_id^> [extra args]
REM
REM  Usage:
REM    scripts\run_site.cmd nyfed_lse
REM    scripts\run_site.cmd nyfed_lse --max-pages 20
REM    scripts\run_site.cmd sep_philosophy --refresh
REM
REM  No manual environment activation is needed - conda run handles
REM  it. Suitable for background windows or Task Scheduler jobs.
REM ============================================================
setlocal

if "%~1"=="" (
    echo Usage: scripts\run_site.cmd ^<site_id^> [extra lv run arguments]
    echo   e.g. scripts\run_site.cmd nyfed_lse --max-pages 20
    exit /b 1
)

conda run -n LoreVault lv run %*

endlocal
