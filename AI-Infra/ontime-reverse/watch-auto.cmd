@echo off
REM Automatic pipeline: while the VPN is up, find assigned packages and import them into Xtreme1.
REM   .\watch-auto.cmd                    resident, scan every 120 s (fusion mode)
REM   .\watch-auto.cmd --once             one pass
REM   .\watch-auto.cmd --once --dry-run   list the plan only
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")

if "%~1"=="" (
  echo Resident mode: scanning assigned packages every 120 s. Press Ctrl+C to stop.
  %PY% watch.py --interval 120 --mode fusion --parallel 3
) else (
  %PY% watch.py %* --mode fusion
)
echo.
echo exit code: %errorlevel%
pause
