#!/usr/bin/env python3
"""Self-issued OAuth2 + Bearer auth proxy in front of DesktopCommander MCP.

Listens on 127.0.0.1:8020 (localhost only). A tunnel / reverse proxy (e.g. Tailscale
Funnel or Cloudflare Tunnel) maps the public hostname onto this proxy. Direct access to the upstream MCP (127.0.0.1:8010)
never leaves this machine.

Routes:
  /mcp                                        -> Bearer-required MCP proxy
  /.well-known/oauth-protected-resource        -> RFC 9728 metadata (public)
  /.well-known/oauth-authorization-server      -> RFC 8414 metadata (public)
  /oauth/register  (POST)                     -> Dynamic Client Registration (public)
  /oauth/authorize (GET/POST)                 -> owner-code approval (public, needs owner code)
  /oauth/token     (POST)                     -> authorization_code / refresh_token /
                                               client_credentials (public, needs client creds/code)
  /healthz                                      -> liveness (localhost)

Secrets live in ~/.config/mcp-auth-proxy/ (0700):
  master_bearer  (0600) - long-lived token accepted on /mcp (scripts/curl)
  owner_code     (0600) - password typed into the approve page (editable:
                           replace the file content with your own password)
  cookie_secret  (0600) - HMAC key for the owner login cookie
  store.json     (0600) - clients, auth codes, access/refresh tokens

Usability defaults (tuned so MCP clients such as Gemini stay connected):
  * Access tokens live 30 days (MCP_ACCESS_TTL, seconds).
  * Refresh tokens never expire and are NOT rotated by default, so a client
    that retries a refresh with the same token keeps working
    (set MCP_REFRESH_ROTATE=1 to restore rotation, MCP_REFRESH_TTL to
    give refresh tokens a finite lifetime in seconds).
  * After one successful owner_code approval the browser gets a signed
    30-day login cookie (MCP_OWNER_COOKIE_TTL); later approvals for new
    clients are a single click on the approve button.
Stdlib only. No third-party dependencies.
"""
import base64
import hashlib
import hmac
import html as _htmlmod
import http.client
import json
import os
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LISTEN_HOST = os.environ.get("MCP_PROXY_HOST", "127.0.0.1")
LISTEN_PORT = int(os.environ.get("MCP_PROXY_PORT", "8020"))
UPSTREAM_HOST = os.environ.get("MCP_UPSTREAM_HOST", "127.0.0.1")
UPSTREAM_PORT = int(os.environ.get("MCP_UPSTREAM_PORT", "8010"))

CONF_DIR = os.path.expanduser(os.environ.get(
    "MCP_PROXY_CONF", "~/.config/mcp-auth-proxy"))
MASTER_BEARER_FILE = os.path.join(CONF_DIR, "master_bearer")
OWNER_CODE_FILE = os.path.join(CONF_DIR, "owner_code")
COOKIE_SECRET_FILE = os.path.join(CONF_DIR, "cookie_secret")
STORE_FILE = os.path.join(CONF_DIR, "store.json")

PUBLIC_HOST = os.environ.get("MCP_PUBLIC_HOST", "mcp.example.com")
PUBLIC_BASE = f"https://{PUBLIC_HOST}"
RESOURCE_URL = f"{PUBLIC_BASE}/mcp"
SCOPES = ["mcp:read", "mcp:write"]

ACCESS_TTL = int(os.environ.get("MCP_ACCESS_TTL", str(30 * 86400)))  # 30 days
REFRESH_TTL = int(os.environ.get("MCP_REFRESH_TTL", "0"))  # 0 = never expires
REFRESH_ROTATE = os.environ.get("MCP_REFRESH_ROTATE", "0") == "1"
CODE_TTL = 600             # 10 minutes
OWNER_COOKIE_NAME = "mcp_owner"
OWNER_COOKIE_TTL = int(os.environ.get("MCP_OWNER_COOKIE_TTL", str(30 * 86400)))


def _refresh_exp():
    if REFRESH_TTL > 0:
        return time.time() + REFRESH_TTL
    return time.time() + 100 * 365 * 86400  # effectively never


def _owner_cookie_value():
    exp = int(time.time()) + OWNER_COOKIE_TTL
    key = _read_secret(COOKIE_SECRET_FILE).encode("utf-8")
    sig = hmac.new(key, f"owner:{exp}".encode("ascii"), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def _valid_owner_cookie(handler):
    raw = handler.headers.get("Cookie", "") or ""
    for part in raw.split(";"):
        part = part.strip()
        if part.startswith(OWNER_COOKIE_NAME + "="):
            val = part[len(OWNER_COOKIE_NAME) + 1:]
            exp_s, _, sig = val.partition(".")
            try:
                exp = int(exp_s)
            except ValueError:
                return False
            if exp < time.time() or not sig:
                return False
            try:
                key = _read_secret(COOKIE_SECRET_FILE).encode("utf-8")
            except FileNotFoundError:
                return False
            expect = hmac.new(key, f"owner:{exp}".encode("ascii"),
                              hashlib.sha256).hexdigest()
            return hmac.compare_digest(sig, expect)
    return False

HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailer", "transfer-encoding", "upgrade", "host", "content-length",
}

_lock = threading.Lock()


def _read_secret(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read().strip()


def _new_id(prefix, nbytes=24):
    return f"{prefix}_{secrets.token_urlsafe(nbytes)}"


def _load_store():
    try:
        with open(STORE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
    data.setdefault("clients", {})
    data.setdefault("codes", {})
    data.setdefault("access", {})
    data.setdefault("refresh", {})
    return data


def _save_store(data):
    tmp = STORE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, STORE_FILE)


def _purge_expired(data):
    now = time.time()
    for bucket in ("codes", "access", "refresh"):
        for k in [k for k, v in data[bucket].items() if v.get("exp", 0) < now]:
            del data[bucket][k]


def _valid_redirect(uri):
    try:
        u = urllib.parse.urlparse(uri)
    except ValueError:
        return False
    if u.scheme == "https" and u.hostname:
        return True
    if u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "[::1]", "::1"):
        return True
    return False


def _s256(verifier):
    digest = hashlib.sha256(verifier.encode("ascii", errors="strict")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _bearer_from_headers(headers):
    auth = headers.get("Authorization", "")
    if not auth.lower().startswith("bearer "):
        return None
    return auth[7:].strip() or None


def _check_mcp_auth(handler):
    """Return (ok, client_id_or_master)."""
    token = _bearer_from_headers(handler.headers)
    if not token:
        return False, None
    try:
        master = _read_secret(MASTER_BEARER_FILE)
    except FileNotFoundError:
        master = ""
    if master and hmac.compare_digest(token, master):
        return True, "master"
    with _lock:
        data = _load_store()
        _purge_expired(data)
        rec = data["access"].get(token)
        if rec and rec.get("exp", 0) >= time.time():
            _save_store(data)
            return True, rec.get("client_id", "?")
        _save_store(data)
    return False, None


def _send_json(handler, status, obj, extra_headers=None):
    body = json.dumps(obj).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Pragma", "no-cache")
    for k, v in (extra_headers or {}).items():
        handler.send_header(k, v)
    handler.end_headers()
    handler.wfile.write(body)


def _cors(handler):
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
    handler.send_header("Access-Control-Allow-Headers",
                        "Content-Type, Authorization, Accept, Mcp-Session-Id")


class Handler(BaseHTTPRequestHandler):
    server_version = "MCPAuthProxy/1.1"

    def log_message(self, format, *args):
        # Never log Authorization headers / tokens.
        if "authorize" in self.path or "token" in self.path or "/mcp" in self.path:
            msg = (" ".join(str(a) for a in args))
            if "Bearer" in msg or "code=" in msg or "secret" in msg:
                msg = "[redacted]"
            print(f"{self.address_string()} {msg}")
        else:
            print(f"{self.address_string()} {format % args}")

    # ---- generic helpers ----
    def _body(self):
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            return self._read_chunked()
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return b""
        if length > 4 * 1024 * 1024:
            return None
        return self.rfile.read(length)

    def _read_chunked(self):
        # Some clients (notably Google's MCP client) send request bodies with
        # chunked transfer encoding and no Content-Length. Without decoding,
        # the body reads as empty and the upstream rejects it with a 400.
        out = bytearray()
        while True:
            line = self.rfile.readline(65536)
            if not line:
                return None
            try:
                size = int(line.split(b";")[0].strip(), 16)
            except ValueError:
                return None
            if size == 0:
                while True:
                    trailer = self.rfile.readline(65536)
                    if trailer in (b"\r\n", b"\n", b""):
                        break
                break
            if len(out) + size > 4 * 1024 * 1024:
                return None
            chunk = self.rfile.read(size)
            if len(chunk) != size:
                return None
            out += chunk
            if self.rfile.read(2) != b"\r\n":
                return None
        return bytes(out)

    def do_OPTIONS(self):
        self.send_response(204)
        _cors(self)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self._route()

    def do_POST(self):
        self._route()

    def do_DELETE(self):
        self._route()

    def do_PUT(self):
        self._route()

    def do_PATCH(self):
        self._route()

    # ---- routing ----
    def _route(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path == "/healthz":
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/.well-known/oauth-protected-resource":
            _send_json(self, 200, {
                "resource": RESOURCE_URL,
                "authorization_servers": [PUBLIC_BASE],
                "scopes_supported": SCOPES,
                "bearer_methods_supported": ["header"],
            }, {"Access-Control-Allow-Origin": "*"})
        elif path == "/.well-known/oauth-authorization-server":
            _send_json(self, 200, {
                "issuer": PUBLIC_BASE,
                "authorization_endpoint": f"{PUBLIC_BASE}/oauth/authorize",
                "token_endpoint": f"{PUBLIC_BASE}/oauth/token",
                "registration_endpoint": f"{PUBLIC_BASE}/oauth/register",
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["client_secret_basic",
                                                          "client_secret_post", "none"],
                "scopes_supported": SCOPES,
            }, {"Access-Control-Allow-Origin": "*"})
        elif path == "/oauth/register":
            if self.command != "POST":
                return _send_json(self, 405, {"error": "method_not_allowed"})
            self._dcr()
        elif path == "/oauth/authorize":
            if self.command == "GET":
                self._authorize_form(parsed)
            elif self.command == "POST":
                self._authorize_submit()
            else:
                _send_json(self, 405, {"error": "method_not_allowed"})
        elif path == "/oauth/token":
            if self.command != "POST":
                return _send_json(self, 405, {"error": "method_not_allowed"})
            self._token()
        elif path == "/mcp":
            self._proxy_mcp()
        else:
            _send_json(self, 404, {"error": "not_found"})

    # ---- DCR ----
    def _dcr(self):
        raw = self._body()
        if raw is None:
            return _send_json(self, 413, {"error": "too_large"})
        try:
            req = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return _send_json(self, 400, {"error": "invalid_request"})
        redirect_uris = req.get("redirect_uris") or []
        if not isinstance(redirect_uris, list) or not redirect_uris:
            return _send_json(self, 400, {"error": "invalid_redirect_uri"})
        for u in redirect_uris:
            if not _valid_redirect(u):
                return _send_json(self, 400, {"error": "invalid_redirect_uri",
                                              "error_description": f"bad redirect_uri: {u}"})
        client_id = _new_id("mcp_cli", 12)
        client_secret = secrets.token_urlsafe(32)
        with _lock:
            data = _load_store()
            data["clients"][client_id] = {
                "secret": client_secret,
                "redirect_uris": redirect_uris,
                "name": str(req.get("client_name", ""))[:120],
                "created": int(time.time()),
            }
            _save_store(data)
        _send_json(self, 201, {
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uris": redirect_uris,
            "token_endpoint_auth_method": "client_secret_post",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "scope": " ".join(SCOPES),
        })

    # ---- authorize ----
    def _authorize_form(self, parsed):
        q = urllib.parse.parse_qs(parsed.query)
        client_id = (q.get("client_id") or [""])[0]
        redirect_uri = (q.get("redirect_uri") or [""])[0]
        state = (q.get("state") or [""])[0]
        scope = (q.get("scope") or [" ".join(SCOPES)])[0]
        challenge = (q.get("code_challenge") or [""])[0]
        method = (q.get("code_challenge_method") or ["S256"])[0]
        rtype = (q.get("response_type") or [""])[0]
        resource = (q.get("resource") or [""])[0]
        if rtype != "code" or not client_id or not redirect_uri:
            return _send_json(self, 400, {"error": "invalid_request"})
        with _lock:
            data = _load_store()
            cli = data["clients"].get(client_id)
        if cli is None:
            # 2026-09-27: 未知の client_id は自動登録しない（GET で未認証にストアへ
            # 書き込める経路だった）。先に /oauth/register で登録されていること。
            return _send_json(self, 400, {
                "error": "invalid_client",
                "error_description": "client is not registered",
            })
        if redirect_uri not in cli.get("redirect_uris", []):
            return _send_json(self, 400, {"error": "invalid_redirect_uri"})
        # 秘密を持たない public クライアントは PKCE(S256) 必須
        if not (cli.get("secret") or "").strip():
            if not challenge or (method or "S256") != "S256":
                return _send_json(self, 400, {
                    "error": "invalid_request",
                    "error_description": "PKCE (S256) is required for public clients",
                })
        esc = lambda v: _htmlmod.escape(v or "", quote=True)
        cli_name = (cli.get("name") or "").strip()
        who = f"{esc(cli_name)}（<code>{esc(client_id)}</code>）" if cli_name \
            else f"<code>{esc(client_id)}</code>"
        if _valid_owner_cookie(self):
            auth_block = "<p>ログイン済みです。ボタンを押すだけで承認できます。</p>"
        else:
            auth_block = """<p>承認するにはこのマシンの <code>owner_code</code> を入力してください。</p>
<p><input type="password" name="owner_code" placeholder="owner code" style="width:100%;padding:8px"></p>"""
        page = f"""<!doctype html><html lang="ja"><head><meta charset="utf-8">
<title>MCP 接続の承認</title></head><body style="font-family:sans-serif;max-width:560px;margin:40px auto">
<h2>MCP 接続の承認</h2>
<p>クライアント {who} が <code>/mcp</code> へのアクセスを求めています。</p>
{auth_block}
<form method="post" action="/oauth/authorize">
<input type="hidden" name="client_id" value="{esc(client_id)}">
<input type="hidden" name="redirect_uri" value="{esc(redirect_uri)}">
<input type="hidden" name="state" value="{esc(state)}">
<input type="hidden" name="scope" value="{esc(scope)}">
<input type="hidden" name="code_challenge" value="{esc(challenge)}">
<input type="hidden" name="code_challenge_method" value="{esc(method)}">
<input type="hidden" name="resource" value="{esc(resource)}">
<p><button type="submit" style="padding:8px 24px">承認する</button></p>
</form></body></html>""".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; base-uri 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(page)

    def _authorize_submit(self):
        raw = self._body()
        if raw is None:
            return _send_json(self, 413, {"error": "too_large"})
        form = urllib.parse.parse_qs(raw.decode("utf-8", errors="replace"))
        g = lambda k: (form.get(k) or [""])[0]
        client_id, redirect_uri = g("client_id"), g("redirect_uri")
        state, scope = g("state"), g("scope") or " ".join(SCOPES)
        challenge, method, resource = g("code_challenge"), g("code_challenge_method") or "S256", g("resource")
        try:
            owner = _read_secret(OWNER_CODE_FILE)
        except FileNotFoundError:
            owner = ""
        via_cookie = _valid_owner_cookie(self)
        via_code = bool(owner) and hmac.compare_digest(g("owner_code"), owner)
        if not via_cookie and not via_code:
            return _send_json(self, 403, {"error": "access_denied"})
        with _lock:
            data = _load_store()
            cli = data["clients"].get(client_id)
            if cli is None or redirect_uri not in cli.get("redirect_uris", []):
                return _send_json(self, 400, {"error": "invalid_request"})
            code = _new_id("mcp_code", 24)
            data["codes"][code] = {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "challenge": challenge or None,
                "method": method,
                "scope": scope,
                "resource": resource,
                "exp": time.time() + CODE_TTL,
                "used": False,
            }
            _save_store(data)
        dest = redirect_uri + ("&" if "?" in redirect_uri else "?") + urllib.parse.urlencode(
            {"code": code, "state": state} if state else {"code": code})
        self.send_response(302)
        self.send_header("Location", dest)
        self.send_header("Cache-Control", "no-store")
        # Remember this browser: later approvals skip the owner_code.
        self.send_header("Set-Cookie",
                         f"{OWNER_COOKIE_NAME}={_owner_cookie_value()}; "
                         f"Max-Age={OWNER_COOKIE_TTL}; Path=/oauth; "
                         "HttpOnly; Secure; SameSite=Lax")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # ---- token ----
    def _client_auth(self, form):
        """Return (client_id, authed_bool). Supports basic, body secret, or public."""
        auth = self.headers.get("Authorization", "")
        cid = (form.get("client_id") or [""])[0]
        csec = (form.get("client_secret") or [""])[0]
        if auth.lower().startswith("basic "):
            try:
                dec = base64.b64decode(auth[6:].strip()).decode("utf-8")
                cid, _, csec = dec.partition(":")
            except (ValueError, UnicodeDecodeError):
                return "", False
        with _lock:
            data = _load_store()
            cli = data["clients"].get(cid) if cid else None
        if cli is None:
            return cid, False
        if cli.get("secret"):
            if not csec or not hmac.compare_digest(csec, cli["secret"]):
                return cid, False
            return cid, True
        return cid, True  # public client (PKCE-bound)

    def _token(self):
        raw = self._body()
        if raw is None:
            return _send_json(self, 413, {"error": "too_large"})
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip()
        if ctype == "application/json":
            try:
                j = json.loads(raw.decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError):
                return _send_json(self, 400, {"error": "invalid_request"})
            form = {k: [str(v)] for k, v in j.items()}
        else:
            form = urllib.parse.parse_qs(raw.decode("utf-8", errors="replace"))
        g = lambda k: (form.get(k) or [""])[0]
        grant = g("grant_type")
        if grant == "authorization_code":
            return self._grant_code(form, g)
        if grant == "refresh_token":
            return self._grant_refresh(form, g)
        # client_credentials は 2026-09-27 に廃止（owner_code 承認を迂回できるため）
        return _send_json(self, 400, {"error": "unsupported_grant_type"})

    def _issue_access(self, data, client_id, scope):
        at = _new_id("mcp_at", 32)
        data["access"][at] = {"client_id": client_id, "scope": scope,
                              "exp": time.time() + ACCESS_TTL}
        return at

    def _grant_code(self, form, g):
        code, verifier, redirect_uri = g("code"), g("code_verifier"), g("redirect_uri")
        cid, authed = self._client_auth(form)
        if not code or not redirect_uri:
            return _send_json(self, 400, {"error": "invalid_request"})
        with _lock:
            data = _load_store()
            _purge_expired(data)
            rec = data["codes"].get(code)
            if rec is None or rec.get("used"):
                return _send_json(self, 400, {"error": "invalid_grant"})
            if rec["client_id"] != cid or not authed:
                return _send_json(self, 400, {"error": "invalid_client"})
            if rec["redirect_uri"] != redirect_uri:
                return _send_json(self, 400, {"error": "invalid_grant"})
            chal = rec.get("challenge")
            if chal:
                method = rec.get("method") or "S256"
                if method == "S256":
                    try:
                        got = _s256(verifier)
                    except (ValueError, UnicodeError):
                        return _send_json(self, 400, {"error": "invalid_grant"})
                    expect = chal
                else:  # plain
                    got, expect = verifier, chal
                if not verifier or not hmac.compare_digest(got, expect):
                    return _send_json(self, 400, {"error": "invalid_grant"})
            rec["used"] = True
            del data["codes"][code]
            at = self._issue_access(data, cid, rec.get("scope", " ".join(SCOPES)))
            rt = _new_id("mcp_rt", 32)
            data["refresh"][rt] = {"client_id": cid, "scope": rec.get("scope", ""),
                                   "exp": _refresh_exp()}
            _save_store(data)
        return _send_json(self, 200, {
            "access_token": at, "token_type": "Bearer", "expires_in": ACCESS_TTL,
            "refresh_token": rt, "scope": rec.get("scope", ""),
        })

    def _grant_refresh(self, form, g):
        rt = g("refresh_token")
        cid, authed = self._client_auth(form)
        if not rt:
            return _send_json(self, 400, {"error": "invalid_request"})
        with _lock:
            data = _load_store()
            _purge_expired(data)
            rec = data["refresh"].get(rt)
            if rec is None or rec["client_id"] != cid or not authed:
                return _send_json(self, 400, {"error": "invalid_grant"})
            at = self._issue_access(data, cid, rec.get("scope", ""))
            scope = rec.get("scope", "")
            if REFRESH_ROTATE:
                del data["refresh"][rt]
                rt = _new_id("mcp_rt", 32)
                data["refresh"][rt] = {"client_id": cid, "scope": scope,
                                       "exp": _refresh_exp()}
            _save_store(data)
        return _send_json(self, 200, {
            "access_token": at, "token_type": "Bearer", "expires_in": ACCESS_TTL,
            "refresh_token": rt, "scope": scope,
        })



    # ---- MCP proxy ----
    def _proxy_mcp(self):
        ok, _who = _check_mcp_auth(self)
        if not ok:
            return _send_json(self, 401, {
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32001, "message":
                          "missing or invalid Bearer token. Use OAuth flow at "
                          f"{PUBLIC_BASE}/.well-known/oauth-authorization-server"},
            }, {"WWW-Authenticate": 'Bearer resource_metadata="'
               f'{PUBLIC_BASE}/.well-known/oauth-protected-resource"'})
        body = self._body()
        if body is None:
            return _send_json(self, 413, {"error": "too_large"})
        fwd = {k: v for k, v in self.headers.items() if k.lower() not in HOP_BY_HOP}
        fwd["Connection"] = "close"
        try:
            conn = http.client.HTTPConnection(UPSTREAM_HOST, UPSTREAM_PORT, timeout=120)
            conn.request(self.command, "/mcp", body=body, headers=fwd)
            resp = conn.getresponse()
        except OSError as e:
            return _send_json(self, 502, {"error": f"upstream unavailable: {e}"})
        try:
            self.send_response(resp.status)
            for k, v in resp.getheaders():
                if k.lower() in HOP_BY_HOP:
                    continue
                self.send_header(k, v)
            self.send_header("Connection", "close")
            self.end_headers()
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    break
        finally:
            conn.close()


def main():
    os.makedirs(CONF_DIR, mode=0o700, exist_ok=True)
    for name in (MASTER_BEARER_FILE, OWNER_CODE_FILE, COOKIE_SECRET_FILE):
        if not os.path.exists(name):
            with open(name, "w", encoding="utf-8") as f:
                f.write(secrets.token_urlsafe(32))
            os.chmod(name, 0o600)
            print(f"generated {name}")
    with _lock:
        data = _load_store()
        _save_store(data)
    os.chmod(STORE_FILE, 0o600)
    srv = ThreadingHTTPServer((LISTEN_HOST, LISTEN_PORT), Handler)
    srv.daemon_threads = True
    print(f"mcp-auth-proxy listening on {LISTEN_HOST}:{LISTEN_PORT} -> upstream "
          f"{UPSTREAM_HOST}:{UPSTREAM_PORT}/mcp")
    srv.serve_forever()


if __name__ == "__main__":
    main()
