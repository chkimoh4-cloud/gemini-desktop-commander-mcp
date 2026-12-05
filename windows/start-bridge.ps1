$ErrorActionPreference = "Stop"
# Expose Desktop Commander MCP on localhost only (127.0.0.1:8010).
# --host 127.0.0.1 is essential so the upstream never bypasses the OAuth proxy.
$ConfDir = if ($env:MCP_PROXY_CONF) { $env:MCP_PROXY_CONF } else { Join-Path $HOME ".config\mcp-auth-proxy" }
New-Item -ItemType Directory -Force -Path $ConfDir | Out-Null
$LogFile = Join-Path $ConfDir "bridge.log"

# Keep stdin open via RedirectStandardInput = $true; otherwise supergateway exits
# immediately with "stdin closed. Exiting..." when run hidden / under Task Scheduler.
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = "cmd.exe"
$psi.Arguments = '/c npx -y supergateway --stdio "npx -y @wonderwhy-er/desktop-commander" --outputTransport streamableHttp --stateful --host 127.0.0.1 --port 8010 --streamableHttpPath /mcp >> "' + $LogFile + '" 2>&1'
$psi.UseShellExecute = $false
$psi.RedirectStandardInput = $true
$psi.CreateNoWindow = $true

$proc = [System.Diagnostics.Process]::Start($psi)
$proc.WaitForExit()
exit $proc.ExitCode
