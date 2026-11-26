@echo off
REM Stop the headless Edge used by REA and remove its profile copy (contains a token copy).
setlocal
echo Stopping the process listening on port 9333...
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":9333" ^| findstr LISTENING') do (
    echo   killing PID %%p
    taskkill /PID %%p /F >nul 2>nul
)
echo Removing %~dp0_rea-profile ...
if exist "%~dp0_rea-profile" rmdir /s /q "%~dp0_rea-profile"
echo Done.
pause
