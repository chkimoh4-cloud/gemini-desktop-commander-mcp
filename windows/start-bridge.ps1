$ErrorActionPreference = "Continue"
# Expose Desktop Commander MCP on localhost only (127.0.0.1:8010).
# --host 127.0.0.1 is essential so the upstream never bypasses the OAuth proxy.
# Single quotes around --stdio avoid PowerShell 5.1 double-quote stripping.
& npx -y supergateway --stdio 'npx -y @wonderwhy-er/desktop-commander' --host 127.0.0.1 --port 8010 --streamableHttpPath /mcp
exit $LASTEXITCODE
