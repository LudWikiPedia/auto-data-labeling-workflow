$ErrorActionPreference = 'Stop'
$taskDir = $PSScriptRoot
$pythonExe = 'C:\Users\98060\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
$vpnName = '123'
$serverPrefix = '221.13.13.162/32'
$logPath = Join-Path $taskDir 'direct-test.log'
$routeCreated = $false
$connected = $false
try {
    if ((Get-VpnConnection -Name $vpnName).ServerAddress -ne '221.13.13.162') {
        throw 'VPN server changed; aborting.'
    }
    if ((Get-VpnConnection -Name $vpnName).ConnectionStatus -eq 'Connected') {
        throw 'VPN already connected; leaving it untouched.'
    }
    $wifiConfig = Get-NetIPConfiguration -InterfaceAlias 'WLAN'
    if ($wifiConfig.InterfaceIndex -ne 19 -or $wifiConfig.IPv4DefaultGateway.NextHop -ne '192.168.1.1') {
        throw 'Physical network changed; aborting.'
    }
    $existing = @(Get-NetRoute -DestinationPrefix $serverPrefix -ErrorAction SilentlyContinue)
    if ($existing.Count -gt 0) { throw 'Server already has a host route; leaving it untouched.' }
    New-NetRoute -DestinationPrefix $serverPrefix -InterfaceIndex $wifiConfig.InterfaceIndex -NextHop $wifiConfig.IPv4DefaultGateway.NextHop -RouteMetric 1 -PolicyStore ActiveStore | Out-Null
    $routeCreated = $true
    'Temporary server-only direct route added.' | Set-Content -LiteralPath $logPath
    & $pythonExe -B (Join-Path $taskDir 'ras_probe.py') $vpnName 2>&1 | Add-Content -LiteralPath $logPath
    $connected = (Get-VpnConnection -Name $vpnName).ConnectionStatus -eq 'Connected'
    "Verified system Connected: $connected" | Add-Content -LiteralPath $logPath
} catch {
    ('Test error: ' + $_.Exception.Message) | Add-Content -LiteralPath $logPath
} finally {
    if ($routeCreated -and !$connected) {
        Remove-NetRoute -DestinationPrefix $serverPrefix -InterfaceIndex 19 -NextHop '192.168.1.1' -PolicyStore ActiveStore -Confirm:$false -ErrorAction SilentlyContinue
        'Temporary server-only direct route removed.' | Add-Content -LiteralPath $logPath
    } elseif ($routeCreated -and $connected) {
        'Temporary server route retained while connected; not persistent across reboot.' | Add-Content -LiteralPath $logPath
    }
    'Test complete.' | Add-Content -LiteralPath $logPath
}
