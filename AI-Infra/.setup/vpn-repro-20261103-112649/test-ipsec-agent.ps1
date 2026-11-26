$ErrorActionPreference = 'Stop'
$logPath = Join-Path $PSScriptRoot 'ipsec-agent-test.log'
$pythonExe = 'C:\Users\98060\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
$startedByTest = $false
$connected = $false
try {
    $service = Get-Service PolicyAgent
    ('Original PolicyAgent status: ' + $service.Status) | Set-Content -LiteralPath $logPath
    if ($service.Status -eq 'Stopped') {
        Start-Service PolicyAgent
        $startedByTest = $true
        (Get-Service PolicyAgent).WaitForStatus('Running', [TimeSpan]::FromSeconds(15))
    }
    'PolicyAgent running; startup type unchanged.' | Add-Content -LiteralPath $logPath
    & $pythonExe -B (Join-Path $PSScriptRoot 'ras_probe.py') '123' '75' 2>&1 | Add-Content -LiteralPath $logPath
    $connected = (Get-VpnConnection -Name '123').ConnectionStatus -eq 'Connected'
    "Verified system Connected: $connected" | Add-Content -LiteralPath $logPath
} catch {
    ('Test error: ' + $_.Exception.Message) | Add-Content -LiteralPath $logPath
} finally {
    if ($startedByTest -and !$connected) {
        Stop-Service PolicyAgent -ErrorAction SilentlyContinue
        'Restored original stopped PolicyAgent state.' | Add-Content -LiteralPath $logPath
    }
    'Test complete.' | Add-Content -LiteralPath $logPath
}
