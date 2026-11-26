@echo off
REM Start the local console (panel.py) and open it in the browser.
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
echo Starting console ...
where py >nul 2>nul && (start "" py -3 panel.py --open) || (start "" python panel.py --open)
timeout /t 2 >nul
echo Console: http://127.0.0.1:18091
echo Closing this window does not stop the console.
