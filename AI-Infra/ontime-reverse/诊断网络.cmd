@echo off
REM Network diagnosis: is something local swallowing connections to 9.20.7.7 ?
REM Run once with the VPN connected, then again with the VPN fully quit, and compare.
chcp 65001 >nul
setlocal
echo ============================================================
echo  Diag: who is answering connections to 9.20.7.7 ?
echo ============================================================
echo.
echo [1] route to 9.20.7.7
route print 2>nul | findstr /i "9.20"
if errorlevel 1 echo     (no specific route)
echo.
echo [2] adapters (look for VPN / TUN / TAP)
ipconfig 2>nul | findstr /i "adapter"
echo.
echo [3] leftover port-proxy rules (should be empty)
netsh interface portproxy show all
echo.
echo [4] interception test: connect to port 9 (nothing should listen there)
powershell -NoProfile -Command "try { $c=New-Object Net.Sockets.TcpClient; $w=[Diagnostics.Stopwatch]::StartNew(); $c.Connect('9.20.7.7',9); $w.Stop(); Write-Host ('    port 9 CONNECTED in ' + $w.ElapsedMilliseconds + ' ms -> something local intercepts'); $c.Close() } catch { Write-Host '    port 9 refused -> no local interception (normal)' }"
echo.
echo [5] platform port 8070: connected but no bytes?
powershell -NoProfile -Command "try { $c=New-Object Net.Sockets.TcpClient; $w=[Diagnostics.Stopwatch]::StartNew(); $c.Connect('9.20.7.7',8070); $w.Stop(); $s=$c.GetStream(); $s.ReadTimeout=4000; $b=[Text.Encoding]::ASCII.GetBytes(\"GET / HTTP/1.0`r`n`r`n\"); $s.Write($b,0,$b.Length); $buf=New-Object byte[] 64; $n=$s.Read($buf,0,64); if ($n -gt 0) { Write-Host ('    got response in ' + $w.ElapsedMilliseconds + ' ms: ' + [Text.Encoding]::ASCII.GetString($buf,0,[Math]::Min($n,40))) } else { Write-Host '    connected but no data -> tunnel not forwarding' }; $c.Close() } catch { Write-Host ('    failed: ' + $_.Exception.Message) }"
echo.
echo [6] public baseline (TCP level, unaffected by proxy settings)
powershell -NoProfile -Command "if (Test-NetConnection www.baidu.com -Port 443 -InformationLevel Quiet -WarningAction SilentlyContinue) { Write-Host '    public TCP 443 OK -> internet works, only 9.20.x is broken' } else { Write-Host '    public TCP 443 failed -> whole egress looks broken' }"
echo.
echo [7] who owns 127.0.0.1:12000 (a leftover proxy?)
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":12000" ^| findstr LISTENING') do (
  echo     PID %%p
  tasklist /fi "PID eq %%p" /fo list 2>nul | findstr /i "Image"
)
echo.
echo [8] which adapter owns the 9.20.x routes (this is the key line)
netsh interface ipv4 show route 2>nul | findstr /c:"9.20"
echo     (last columns = interface index / name; compare with [9])
echo.
echo [9] all VPN-ish adapters and their state
powershell -NoProfile -Command "Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.InterfaceDescription -match 'VPN|TUN|TAP|WireGuard|Tailscale|Hyper-V|WSL' -or $_.Name -match 'VPN|TUN|Tailscale' } | Select-Object Name,InterfaceDescription,Status,ifIndex | Format-Table -AutoSize"
echo.
echo ------------------------------------------------------------
echo  port 9 CONNECTED + 8070 no data  -> local program intercepts (usually the VPN client)
echo     quit the VPN fully: port 9 should become "refused".
echo     if port 9 still connects, the interceptor is something else.
echo  port 9 refused + 8070 no reply   -> tunnel or platform side; reconnect VPN.
echo  8070 responds                    -> link is fine, run watch.py
echo.
echo  If [8] shows 9.20.x owned by a consumer VPN / proxy adapter (not the company VPN),
echo  two tunnels are fighting for the route: quit the consumer one, reconnect the company VPN.
echo ------------------------------------------------------------
pause
