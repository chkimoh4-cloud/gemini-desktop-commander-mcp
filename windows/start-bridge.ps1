$ErrorActionPreference = "Continue"
# Expose Desktop Commander MCP on localhost only (127.0.0.1:8010).
# --host 127.0.0.1 is essential so the upstream never bypasses the OAuth proxy.
$ConfDir = if ($env:MCP_PROXY_CONF) { $env:MCP_PROXY_CONF } else { Join-Path $HOME ".config\mcp-auth-proxy" }
New-Item -ItemType Directory -Force -Path $ConfDir | Out-Null
$LogFile = Join-Path $ConfDir "bridge.log"

# Use cmd.exe /c so double quotes around --stdio survive PowerShell 5.1 -> npx.cmd.
& cmd.exe /c 'npx -y supergateway --stdio "npx -y @wonderwhy-er/desktop-commander" --outputTransport streamableHttp --stateful --host 127.0.0.1 --port 8010 --streamableHttpPath /mcp' >> $LogFile 2>&1
exit $LASTEXITCODE
