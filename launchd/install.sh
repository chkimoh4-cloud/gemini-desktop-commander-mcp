#!/usr/bin/env bash
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "Usage: $0 <public-host>   (e.g. my-mac.tailnet-name.ts.net)" >&2
  exit 1
fi

PUBLIC_HOST="$1"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

NPX_BIN="$(command -v npx || true)"
PYTHON_BIN="$(command -v python3 || true)"
if [ -z "$NPX_BIN" ]; then
  echo "Error: npx not found in PATH. Install Node.js first." >&2
  exit 1
fi
if [ -z "$PYTHON_BIN" ]; then
  echo "Error: python3 not found in PATH. Install Python 3.9+ first." >&2
  exit 1
fi

NODE_DIR="$(dirname "$NPX_BIN")"
LAUNCH_PATH="${NODE_DIR}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
SERVICE_DIR="$HOME/services/mcp-auth-proxy"
CONF_DIR="$HOME/.config/mcp-auth-proxy"
LOG_DIR="$HOME/Library/Logs"
AGENT_DIR="$HOME/Library/LaunchAgents"

mkdir -p "$SERVICE_DIR" "$CONF_DIR" "$LOG_DIR" "$AGENT_DIR"
chmod 700 "$CONF_DIR"
cp "$REPO_DIR/proxy/server.py" "$SERVICE_DIR/server.py"

BRIDGE_PLIST="$AGENT_DIR/com.mcp.desktop-commander-bridge.plist"
PROXY_PLIST="$AGENT_DIR/com.mcp.auth-proxy.plist"

cat > "$BRIDGE_PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.mcp.desktop-commander-bridge</string>
  <key>ProgramArguments</key>
  <array>
    <string>${NPX_BIN}</string>
    <string>-y</string>
    <string>supergateway</string>
    <string>--stdio</string>
    <string>npx -y @wonderwhy-er/desktop-commander</string>
    <string>--outputTransport</string>
    <string>streamableHttp</string>
    <string>--stateful</string>
    <string>--host</string>
    <string>127.0.0.1</string>
    <string>--port</string>
    <string>8010</string>
    <string>--streamableHttpPath</string>
    <string>/mcp</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>${LAUNCH_PATH}</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>${LOG_DIR}/desktop-commander-bridge.log</string>
  <key>StandardErrorPath</key>
  <string>${LOG_DIR}/desktop-commander-bridge.log</string>
</dict>
</plist>
EOF

cat > "$PROXY_PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.mcp.auth-proxy</string>
  <key>ProgramArguments</key>
  <array>
    <string>${PYTHON_BIN}</string>
    <string>${SERVICE_DIR}/server.py</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PYTHONUNBUFFERED</key>
    <string>1</string>
    <key>MCP_PROXY_PORT</key>
    <string>8020</string>
    <key>MCP_UPSTREAM_PORT</key>
    <string>8010</string>
    <key>MCP_PROXY_CONF</key>
    <string>${CONF_DIR}</string>
    <key>MCP_PUBLIC_HOST</key>
    <string>${PUBLIC_HOST}</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>${LOG_DIR}/mcp-auth-proxy.log</string>
  <key>StandardErrorPath</key>
  <string>${LOG_DIR}/mcp-auth-proxy.log</string>
</dict>
</plist>
EOF

UID_NUM="$(id -u)"
launchctl bootout "gui/${UID_NUM}" "$BRIDGE_PLIST" 2>/dev/null || true
launchctl bootout "gui/${UID_NUM}" "$PROXY_PLIST" 2>/dev/null || true
launchctl bootstrap "gui/${UID_NUM}" "$BRIDGE_PLIST"
launchctl bootstrap "gui/${UID_NUM}" "$PROXY_PLIST"

echo "Installed and started LaunchAgents:"
echo "  - com.mcp.desktop-commander-bridge (127.0.0.1:8010)"
echo "  - com.mcp.auth-proxy (127.0.0.1:8020, MCP_PUBLIC_HOST=${PUBLIC_HOST})"
echo "Logs: ${LOG_DIR}/mcp-auth-proxy.log"
