"""Tiny HTTP server: serves the control panel (PC + phone) and a JSON API.

Phones on your Wi-Fi need the 6-digit PIN (it's baked into the QR code).
The PC itself (localhost) never needs it.
"""
import io
import json
import os
import socket
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_UPLOAD = 1024 * 1024 * 1024  # 1 GB per file


def web_dir():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    p = os.path.join(base, "web")
    if not os.path.isdir(p):
        p = os.path.join(base, "liteboard", "web")
    return p


def _is_ip(h):
    import ipaddress
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        return False


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # no packet is actually sent
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css",
         ".svg": "image/svg+xml", ".json": "application/json", ".png": "image/png",
         ".webmanifest": "application/manifest+json"}


def make_handler(app):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        # -- helpers ------------------------------------------------------
        def _send(self, code, body, ctype="application/json", extra=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            elif isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _local(self):
            return self.client_address[0] in ("127.0.0.1", "::1")

        def _authed(self):
            # Custom header blocks other websites from poking the API (they can't
            # send it without a CORS preflight we never approve), and the Host
            # check blocks DNS-rebinding tricks.
            if self.headers.get("X-LB") != "1":
                return False
            host = (self.headers.get("Host") or "").strip()
            host = host[1:].split("]")[0] if host.startswith("[") else host.rsplit(":", 1)[0]
            if host != "localhost" and not _is_ip(host):
                return False
            if self._local():
                return True
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            key = self.headers.get("X-Key") or (q.get("k") or [""])[0]
            return key == app.lib.data["pin"]

        def _json(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            try:
                return json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                return {}

        # -- routes -------------------------------------------------------
        def do_GET(self):
            path = urllib.parse.urlparse(self.path).path
            if path == "/api/qr" and self._local():  # loaded by an <img>, PC only
                return self._send(200, app.qr_svg(), "image/svg+xml")
            if not path.startswith("/api/"):
                name = "index.html" if path in ("/", "") else path.lstrip("/")
                full = os.path.normpath(os.path.join(web_dir(), name))
                if not full.startswith(web_dir()) or not os.path.isfile(full):
                    return self._send(404, {"error": "not found"})
                with open(full, "rb") as f:
                    return self._send(200, f.read(), TYPES.get(os.path.splitext(full)[1], "application/octet-stream"))
            if not self._authed():
                return self._send(401, {"error": "bad pin"})
            if path == "/api/state":
                return self._send(200, app.state(local=self._local()))
            if path == "/api/devices":
                return self._send(200, app.engine.devices())
            self._send(404, {"error": "not found"})

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path
            if not self._authed():
                return self._send(401, {"error": "bad pin"})
            try:
                if path == "/api/upload":
                    n = int(self.headers.get("Content-Length") or 0)
                    if n <= 0 or n > MAX_UPLOAD:
                        return self._send(400, {"error": "file too big or empty"})
                    name = urllib.parse.unquote(self.headers.get("X-Filename") or "sound.mp3")
                    buf = io.BytesIO()
                    left = n
                    while left:
                        chunk = self.rfile.read(min(left, 1 << 20))
                        if not chunk:
                            break
                        buf.write(chunk)
                        left -= len(chunk)
                    s = app.lib.add_bytes(name, buf.getvalue())
                    app.reload_hotkeys()
                    return self._send(200, s)
                d = self._json()
                res = app.api(path[len("/api/"):], d)
                return self._send(200, res if res is not None else {"ok": True})
            except ValueError as e:
                return self._send(400, {"error": str(e)})
            except KeyError as e:
                return self._send(404, {"error": f"unknown {e}"})

    return H


def serve(app, port):
    for p in (port, port + 1, port + 2, 0):
        try:
            httpd = ThreadingHTTPServer(("0.0.0.0", p), make_handler(app))
            httpd.daemon_threads = True
            return httpd
        except OSError:
            continue
    raise OSError("could not open a port")
