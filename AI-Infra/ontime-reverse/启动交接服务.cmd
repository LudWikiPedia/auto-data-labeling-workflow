@echo off
REM Start the local handoff service used by the portal-link-helper extension.
REM It reuses the bridge pairing code, so the extension only has to pair once.
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
echo.
echo Handoff service: after clicking "let this machine fetch the package" in the
echo extension, this service downloads, decrypts, packs and imports into Xtreme1.
echo Pairing code is shared with the bridge:
echo   %%LOCALAPPDATA%%\SGM-Xtreme1-Bridge\pairing.key
echo.
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
%PY% handoff.py %*
echo.
echo exit code: %errorlevel%
pause
