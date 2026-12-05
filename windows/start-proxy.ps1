$ErrorActionPreference = "Stop"

$ConfDir = if ($env:MCP_PROXY_CONF) { $env:MCP_PROXY_CONF } else { Join-Path $HOME ".config\mcp-auth-proxy" }
$HostFile = Join-Path $ConfDir "public_host"
if (-not $env:MCP_PUBLIC_HOST -and (Test-Path $HostFile)) {
    $raw = Get-Content -Path $HostFile -Raw
    if ($raw) { $env:MCP_PUBLIC_HOST = $raw.Trim() }
}
if (-not $env:MCP_PUBLIC_HOST) {
    [Console]::Error.WriteLine("MCP_PUBLIC_HOST is not set and $HostFile was not found.")
    exit 1
}

$env:PYTHONUNBUFFERED = "1"
$env:PYTHONUTF8 = "1"
$env:MCP_PROXY_CONF = $ConfDir
if (-not $env:MCP_PROXY_PORT) { $env:MCP_PROXY_PORT = "8020" }
if (-not $env:MCP_UPSTREAM_PORT) { $env:MCP_UPSTREAM_PORT = "8010" }

$ServerPy = Join-Path $PSScriptRoot "server.py"
$LogFile = Join-Path $ConfDir "proxy.log"
New-Item -ItemType Directory -Force -Path $ConfDir | Out-Null

# Prefer py launcher; use -All so WindowsApps\python.exe stub doesn't shadow real Python.
$PyLauncher = Get-Command py -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if ($PyLauncher) {
    $PyExe = $PyLauncher.Source
    $PyArgs = @("-3", $ServerPy)
} else {
    $PyBin = Get-Command python -All -CommandType Application -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -notlike "*\WindowsApps\*" } |
        Select-Object -First 1
    if (-not $PyBin) {
        [Console]::Error.WriteLine("Python 3.9+ not found (Microsoft Store stub in WindowsApps was skipped).")
        exit 1
    }
    $PyExe = $PyBin.Source
    $PyArgs = @($ServerPy)
}

# Must be Continue before redirecting native stderr in PowerShell 5.1.
$ErrorActionPreference = "Continue"
& $PyExe @PyArgs >> $LogFile 2>&1
exit $LASTEXITCODE
