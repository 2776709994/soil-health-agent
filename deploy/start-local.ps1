param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8080,
    [ValidateRange(1, 65535)]
    [int]$McpPort = 8100,
    [switch]$Lan,
    [string]$LanAddress,
    [string]$TunnelHostname
)
$ErrorActionPreference = "Stop"
$demoArgs = @('-B', '-m', 'deploy.demo', '--port', $Port, '--mcp-port', $McpPort)
if ($Lan -or $LanAddress) {
    if ($LanAddress) {
        $ip = Get-NetIPAddress -AddressFamily IPv4 -IPAddress $LanAddress | Select-Object -First 1
    } else {
        $ip = Get-NetIPConfiguration |
            Where-Object { $_.IPv4DefaultGateway } |
            Sort-Object { $_.NetIPv4Interface.InterfaceMetric } |
            ForEach-Object { $_.IPv4Address } |
            Where-Object { $_.IPAddress -match '^(10\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.)' } |
            Select-Object -First 1
    }
    if (-not $ip) { throw 'No private IPv4 interface found. Specify -LanAddress with the IP of this PC.' }
    $demoArgs += @('--lan-address', "$($ip.IPAddress)/$($ip.PrefixLength)")
}
if ($TunnelHostname) {
    $demoArgs += @('--tunnel-hostname', $TunnelHostname)
}
Push-Location -LiteralPath (Join-Path $PSScriptRoot "..")
$previousNodeBin = $env:NODE_BIN
try {
    $portableNode = Join-Path (Get-Location).Path '.runtime\node\node.exe'
    if (Test-Path -LiteralPath $portableNode -PathType Leaf) {
        $env:NODE_BIN = $portableNode
    }
    $portablePython = Join-Path (Get-Location).Path '.runtime\python\python.exe'
    $projectPython = Join-Path (Get-Location).Path '.venv\Scripts\python.exe'
    if (Test-Path -LiteralPath $portablePython -PathType Leaf) {
        & $portablePython @demoArgs
    } elseif (Test-Path -LiteralPath $projectPython -PathType Leaf) {
        & $projectPython @demoArgs
    } else {
        python @demoArgs
    }
    if ($LASTEXITCODE -ne 0) { throw "Soil Agent failed to start (exit code $LASTEXITCODE)." }
} finally {
    $env:NODE_BIN = $previousNodeBin
    Pop-Location
}
