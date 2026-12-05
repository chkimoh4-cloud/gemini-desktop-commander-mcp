#!/usr/bin/env python3
"""Serve an OAuth approval redirect Location behind a short token URL.

The Location produced by approve_latest.py is ~1,200 characters of
high-entropy text (the `state` parameter alone is ~1,000). If an agent or a
human copies it through chat, part of it can silently change, and Google
then rejects the redirect (KeymasterException: Ciphertext HMAC does not
verify). This helper avoids transcription entirely:

1. Save the Location to a file on the host (it never leaves the host as text):
       python3 approve_latest.py | grep '^LOCATION:' | sed 's/^LOCATION: //' > /tmp/loc.txt
2. Run this script. It prints a short path like /go-1a2b3c4d.
3. Expose this port on a spare public route (e.g. `tailscale funnel
   --bg --https=10000 http://127.0.0.1:18799`) and open
   https://<host>:10000/go-xxxxxxxx in the browser that started the flow.
   The browser receives a 302 to the exact Location, byte for byte.
4. Afterwards: stop this script, turn the funnel route off, and shred the
   location file (`shred -u /tmp/loc.txt`).

Usage: approve_redirect.py [location_file] [port]
"""
import secrets
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

LOC_FILE = sys.argv[1] if len(sys.argv) > 1 else "/tmp/loc.txt"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 18799

location = open(LOC_FILE).read().strip()
token = "go-" + secrets.token_hex(4)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/" + token:
            self.send_response(302)
            self.send_header("Location", location)
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


print(f"open: http://127.0.0.1:{PORT}/{token}", flush=True)
HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
