@echo off
REM Run taskpanel.py in a UTF-8 console. Double-click friendly.
REM   run-taskpanel.cmd list --project 60
REM   run-taskpanel.cmd pull --project 60 --dataset 61867
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"

where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% taskpanel.py %*
echo.
echo exit code: %errorlevel%
pause
