#!/usr/bin/env python3
"""Approve the latest pending Gemini authorize request, server-side.

Fallback for when typing the owner_code into the approval page does not
work (browser autofill overwriting the field, IME conversion, ...).
Extracts the most recent Gemini GET /oauth/authorize?... query from the
proxy's journal, replays it as a form POST with the owner_code read
locally (the code never leaves this host), and prints the redirect
Location. Open that Location in the browser that started the Gemini
connection flow; the authorization code in it is single-use, expires in
10 minutes, and is PKCE-bound to Gemini.

Env: MCP_PROXY_CONF (default ~/.config/mcp-auth-proxy),
     MCP_PROXY_UNIT (default mcp-auth-proxy),
     MCP_PROXY_PORT (default 8020).
"""
import os
import re
import subprocess
import urllib.parse
import urllib.request

CONF = os.path.expanduser(os.environ.get("MCP_PROXY_CONF",
                                         "~/.config/mcp-auth-proxy"))
UNIT = os.environ.get("MCP_PROXY_UNIT", "mcp-auth-proxy")
LOG_FILE = os.environ.get("MCP_PROXY_LOG", "")
BASE = f"http://127.0.0.1:{os.environ.get('MCP_PROXY_PORT', '8020')}"

if LOG_FILE:
    with open(os.path.expanduser(LOG_FILE), "r", encoding="utf-8", errors="replace") as f:
        out = "".join(f.readlines()[-400:])
else:
    out = subprocess.run(
        ["journalctl", "--user", "-u", UNIT, "--no-pager", "-n", "400"],
        capture_output=True, text=True).stdout
# Gemini's real redirect hosts (exact match only: a wildcard over
# *.googleusercontent.com would also match unrelated user-content
# subdomains, which must not be auto-approved).
_GOOGLE_REDIRECT_HOSTS = {
    "oauth-redirect.googleusercontent.com",
    "oauth-redirect-sandbox.googleusercontent.com",
    "oauth-redirect-test.googleusercontent.com",
}


def _is_google_redirect(query_str):
    params = dict(urllib.parse.parse_qsl(query_str))
    ru = params.get("redirect_uri", "")
    try:
        u = urllib.parse.urlsplit(ru)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    return u.scheme == "https" and host in _GOOGLE_REDIRECT_HOSTS


matches = re.findall(r"GET /oauth/authorize\?(\S+) HTTP", out)
matches = [m for m in matches if _is_google_redirect(m)]
if not matches:
    raise SystemExit("no Gemini authorize GET found in journal")
params = dict(urllib.parse.parse_qsl(matches[-1]))
print("client_id:", params.get("client_id"))

with open(os.path.join(CONF, "owner_code")) as f:
    params["owner_code"] = f.read().strip()

data = urllib.parse.urlencode(params).encode()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


opener = urllib.request.build_opener(NoRedirect)
req = urllib.request.Request(BASE + "/oauth/authorize", data=data,
                             method="POST")
try:
    with opener.open(req, timeout=15) as resp:
        print("UNEXPECTED STATUS", resp.status)
except urllib.error.HTTPError as e:
    loc = e.headers.get("Location")
    print("status:", e.code)
    if loc:
        print("LOCATION:", loc)
    else:
        print("body:", e.read().decode()[:200])
