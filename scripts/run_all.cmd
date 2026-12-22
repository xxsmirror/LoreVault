@echo off
REM ============================================================
REM  LoreVault batch launcher: crawl every ENABLED site in sites\
REM
REM  Runs:  conda run -n LoreVault lv runall
REM
REM  Usage:
REM    scripts\run_all.cmd
REM
REM  Sites can be temporarily disabled by adding "enabled: false" to
REM  their YAML; run_all.cmd only crawls enabled sites, in
REM  alphabetical order. Suitable for daily Windows Task
REM  Scheduler jobs.
REM ============================================================
setlocal

conda run -n LoreVault lv runall

endlocal