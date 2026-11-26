@echo off
REM Verify that the three channels coexist:
REM   1) company intranet (direct, must bypass the consumer VPN tunnel)
REM   2) consumer VPN (system proxy on 127.0.0.1:12000) for ChatGPT
REM   3) Tailscale for the friend's GPU model API
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUTF8=1"
where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")

echo ============================================================
echo  Channel check: intranet / consumer VPN / Tailscale
echo ============================================================
echo.
echo [1] company intranet 9.20.7.7:8070 (direct, no proxy)
%PY% ontime.py doctor
echo.
echo [2] consumer VPN proxy on 127.0.0.1:12000 (this is what ChatGPT uses)
powershell -NoProfile -Command "try { $c=New-Object Net.Sockets.TcpClient; $c.Connect('127.0.0.1',12000); Write-Host '    proxy port listening -> client is running'; $c.Close() } catch { Write-Host '    proxy port closed -> client not running (or not in proxy mode)' }"
powershell -NoProfile -Command "$r = & curl.exe -s -o NUL -w '%%{http_code}' -x http://127.0.0.1:12000 https://www.google.com --max-time 8 2>$null; if ($r) { Write-Host ('    through proxy, google -> HTTP ' + $r) } else { Write-Host '    through proxy: no answer (node down or not proxy mode)' }"
echo.
echo [3] Tailscale
powershell -NoProfile -Command "try { $ip = & tailscale ip -4 2>$null; if ($ip) { Write-Host ('    tailscale ip: ' + ($ip -join ', ')) } else { Write-Host '    tailscale ip unavailable (not on PATH?)' }; $st = & tailscale status 2>$null; if ($st -match 'exit node') { Write-Host '    WARNING: an exit node is in use -> it may steal the default route' } else { Write-Host '    no exit node in use -> should not hijack 9.20.x' } } catch { Write-Host '    tailscale status unavailable' }"
echo.
echo ------------------------------------------------------------
echo  Expectation when everything coexists:
echo    [1] OK   intranet reachable directly (consumer VPN must NOT be in TUN mode)
echo    [2] HTTP 200  ChatGPT path works through the proxy
echo    [3] tailscale ip printed, no exit node
echo  If [1] fails while [2] works: consumer VPN still intercepts -> add
echo    IP-CIDR,9.20.0.0/16,DIRECT,no-resolve   (Clash family)
echo  or switch the client from TUN to System Proxy mode.
echo ------------------------------------------------------------
pause
