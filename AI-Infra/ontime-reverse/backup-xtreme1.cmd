@echo off
REM Backup the local Xtreme1 database (users, datasets, annotations) to .\backups
REM Double-click to run. English messages on purpose: cmd cannot render UTF-8 reliably.
setlocal enabledelayedexpansion
set "PATH=C:\Program Files\Docker\Docker\resources\bin;%PATH%"
cd /d "%~dp0"
if not exist "backups" mkdir "backups"

for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd-HHmm"') do set "STAMP=%%i"
set "OUT=backups\xtreme1-%STAMP%.sql"

echo [1/3] dumping database...
docker exec xtreme1-local-test-mysql-1 sh -c "mysqldump -uxtreme1 -pRc4K3L6f --no-tablespaces --single-transaction --routines --databases xtreme1 --result-file=/tmp/xtreme1.sql" 1>nul 2>nul
if errorlevel 1 goto failed

echo [2/3] copying to host...
docker cp xtreme1-local-test-mysql-1:/tmp/xtreme1.sql "%OUT%" 1>nul 2>nul
docker exec xtreme1-local-test-mysql-1 rm -f /tmp/xtreme1.sql 1>nul 2>nul
if not exist "%OUT%" goto failed
for %%f in ("%OUT%") do set "SIZE=%%~zf"
if !SIZE! LSS 10000 goto toosmall

echo [3/3] pruning old backups (keep 10)...
powershell -NoProfile -Command "Get-ChildItem 'backups\xtreme1-*.sql' | Where-Object Length -gt 10000 | Sort-Object LastWriteTime -Descending | Select-Object -Skip 10 | Remove-Item -Force" 1>nul 2>nul

echo.
echo DONE -^> %OUT%  (!SIZE! bytes)
echo.
echo Restore with:
echo   docker exec -i xtreme1-local-test-mysql-1 mysql -uxtreme1 -pRc4K3L6f xtreme1 ^< %OUT%
goto end

:toosmall
echo.
echo FAILED: dump is only !SIZE! bytes, database probably not ready.
del "%OUT%" 1>nul 2>nul
goto end

:failed
echo.
echo FAILED. Is Docker Desktop running and the xtreme1 stack up?

:end
echo.
pause
