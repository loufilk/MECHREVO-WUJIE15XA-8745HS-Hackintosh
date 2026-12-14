# PowerShell 7.2+. Read the private local QMP socket, never expose a TCP monitor.
[CmdletBinding()]
param(
    [string]$Root = 'D:\Reims-macOS27\work\reims',
    [switch]$Capture
)

$ErrorActionPreference = 'Stop'
$Root = (Resolve-Path -LiteralPath $Root).Path.TrimEnd('\')
$pidFile = Join-Path $Root 'vm\qemu.pid'
if (!(Test-Path -LiteralPath $pidFile)) {
    Write-Output 'No running QEMU PID. Check reims27.py status.'
    return
}
$vmPid = [int](Get-Content -LiteralPath $pidFile -Raw)
$proc = Get-CimInstance Win32_Process -Filter "ProcessId=$vmPid"
if ($proc.Name -ne 'qemu-system-aarch64.exe' -or
    !$proc.ExecutablePath.StartsWith("$Root\chain\", [StringComparison]::OrdinalIgnoreCase) -or
    $proc.CommandLine -notmatch 'unix:([^,]+),server=on,wait=off') {
    throw 'Unable to identify this lab QEMU process.'
}
$socketFile = [IO.Path]::GetFullPath($Matches[1])
if (!$socketFile.StartsWith("$Root\", [StringComparison]::OrdinalIgnoreCase)) {
    throw 'QMP socket outside lab'
}
$sock = [System.Net.Sockets.Socket]::new(
    [System.Net.Sockets.AddressFamily]::Unix,
    [System.Net.Sockets.SocketType]::Stream,
    [System.Net.Sockets.ProtocolType]::Unspecified
)
try {
    $sock.ReceiveTimeout = 10000
    $sock.Connect([System.Net.Sockets.UnixDomainSocketEndPoint]::new($socketFile))
    $net = [System.Net.Sockets.NetworkStream]::new($sock)
    $reader = [IO.StreamReader]::new($net)
    $writer = [IO.StreamWriter]::new($net, [Text.UTF8Encoding]::new($false))
    $writer.AutoFlush = $true
    $greeting = $reader.ReadLine() | ConvertFrom-Json
    if (!$greeting.QMP) { throw 'No QMP greeting' }
    function Invoke-ReimsMonitor([hashtable]$Request) {
        $writer.WriteLine(($Request | ConvertTo-Json -Depth 6 -Compress))
        do {
            $line = $reader.ReadLine()
            if ($null -eq $line) { throw 'Connection closed' }
            $response = $line | ConvertFrom-Json
        } while ($response.event)
        if ($response.error) { throw $response.error.desc }
        $response.return
    }
    $null = Invoke-ReimsMonitor @{execute='qmp_capabilities'}
    $state = (Invoke-ReimsMonitor @{execute='query-status'}).status
    $stats = Invoke-ReimsMonitor @{execute='query-blockstats'}
    $disk = $stats | Where-Object { $_.device -eq 'root' }
    $log = Join-Path $Root 'vm\logs\qemu.log'
    $pool = $false
    $surface = $false
    if (Test-Path -LiteralPath $log) {
        $pool = Select-String -LiteralPath $log -SimpleMatch "the guest's driver took the pool" -Quiet
        $surface = Select-String -LiteralPath $log -Pattern 'the display shows IOSurface [1-9]' -Quiet
    }
    $jit = Invoke-ReimsMonitor @{
        execute='human-monitor-command'
        arguments=@{'command-line'='info jit'}
    }
    $used = $null
    $capacity = $null
    $flushes = $null
    if ($jit -match 'gen code size\s+(\d+)/(\d+)') {
        $used = [math]::Round([long]$Matches[1] / 1MB, 1)
        $capacity = [math]::Round([long]$Matches[2] / 1MB, 1)
    }
    if ($jit -match 'TB flush count\s+(\d+)') {
        $flushes = [long]$Matches[1]
    }
    [pscustomobject]@{
        State = $state
        SharedPoolUsed = $pool
        GuestSurfaceSeen = $surface
        TranslatedCodeMiB = $used
        TranslationCacheMiB = $capacity
        TranslationFlushes = $flushes
        RootReadMiB = [math]::Round($disk.stats.rd_bytes / 1MB, 1)
        RootWriteMiB = [math]::Round($disk.stats.wr_bytes / 1MB, 1)
        UptimeSeconds = [int]((Get-Date) - $proc.CreationDate).TotalSeconds
    }
    if ($Capture) {
        $target = Join-Path $Root 'frame.png'
        $null = Invoke-ReimsMonitor @{
            execute = 'screendump'
            arguments = @{device='gfx'; head=0; filename=$target; format='png'}
        }
        Write-Output "Private guest display capture: $target"
    }
} finally {
    $sock.Dispose()
}
