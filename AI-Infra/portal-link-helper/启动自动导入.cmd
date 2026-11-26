@echo off
setlocal
chcp 65001 >nul
where python >nul 2>nul
if errorlevel 1 (
  echo Python 3.9+ is required.
  pause
  exit /b 1
)
echo Xtreme1 local import - Edge pairing code:
python -B -X utf8 "%~dp0bridge\bridge.py" --pair
if errorlevel 1 goto failed
echo.
python -B -X utf8 "%~dp0bridge\bridge.py" %*
if not errorlevel 1 exit /b 0
:failed
pause
exit /b 1
