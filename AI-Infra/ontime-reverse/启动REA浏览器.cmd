@echo off
REM Launch a headless Edge with CDP for REA analysis of the annotation platform.
REM It reuses a COPY of the Edge localStorage so the task hall page is already logged in.
REM Nothing here touches your normal browser profile.
setlocal
set "EDGE=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE%" set "EDGE=C:\Program Files\Microsoft\Edge\Application\msedge.exe"
set "PROF=%~dp0_rea-profile"
set "SRC=%LOCALAPPDATA%\Microsoft\Edge\User Data\Default\Local Storage\leveldb"
set "DST=%PROF%\Default\Local Storage\leveldb"

echo [1/3] seeding profile with site localStorage...
if exist "%DST%" rmdir /s /q "%DST%"
mkdir "%DST%" 2>nul
for %%f in ("%SRC%\*") do if /i not "%%~nxf"=="LOCK" copy /y "%%f" "%DST%" >nul 2>nul

echo [2/3] launching headless Edge with CDP on 9333...
start "" "%EDGE%" --headless=new --remote-debugging-port=9333 --user-data-dir="%PROF%" --no-first-run --no-default-browser-check --disable-breakpad --disable-gpu --remote-allow-origins=*

echo [3/3] waiting for the endpoint...
timeout /t 5 >nul

echo.
echo CDP: http://127.0.0.1:9333
echo Then in the agent: list_browser_targets with cdp_endpoint=http://127.0.0.1:9333
echo.
echo To stop: close this window then run  stop-rea-browser.cmd
pause
