"""FeT TV's two small web servers.

kiosk   127.0.0.1:8090, for the TV's own Chromium only: the kiosk page (it holds the Monitor's TV display in a
        full-screen frame and covers it with a status screen when needed), the QR code library, /api/screen.
setup   port 80 on the open setup network, only while the setup is open: the setup page; every other host name is
        sent to it (the phone's captive-portal check opens it by itself).
"""
from __future__ import annotations

import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional

from fetsetup.config import SetupError
from fetsetup.system import SETUP_IP

log = logging.getLogger("fettv.web")
HERE = Path(__file__).resolve().parent
KIOSK_PAGE = HERE / "web" / "kiosk.html"
SETUP_PAGE = HERE / "web" / "setup.html"
QRCODE_JS = HERE.parent / "fetserver" / "web" / "qrcode.js"
KIOSK_PORT = 8090
MAX_BODY = 16 * 1024


class Handler(BaseHTTPRequestHandler):
    server_version = "fet-tv"

    def log_message(self, fmt, *args):
        log.debug("%s %s", self.client_address[0], fmt % args)

    def _send(self, status: int, body: bytes, ctype: str, headers=()) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj) -> None:
        self._send(status, json.dumps(obj).encode(), "application/json")

    def _host(self) -> str:
        return (self.headers.get("Host") or "").rsplit(":", 1)[0] if not (self.headers.get("Host") or "").startswith("[") else ""

    def do_GET(self):
        path = self.path.split("?")[0]
        tv = self.server.tv
        if self.server.kind == "kiosk":
            if self._host() not in ("127.0.0.1", "localhost"):      # not a page any other site can make a browser ask for
                return self._json(403, {"error": "local only"})
            if path == "/":
                return self._send(200, KIOSK_PAGE.read_bytes(), "text/html; charset=utf-8")
            if path == "/qrcode.js":
                return self._send(200, QRCODE_JS.read_bytes(), "text/javascript; charset=utf-8")
            if path == "/api/screen":
                return self._json(200, tv.screen())
            return self._json(404, {"error": "not found"})
        if self._host() not in (SETUP_IP, self.server.extra_host):
            return self._send(302, b"", "text/plain", [("Location", f"http://{SETUP_IP}/")])
        if path == "/":
            return self._send(200, SETUP_PAGE.read_bytes(), "text/html; charset=utf-8")
        if path == "/qrcode.js":
            return self._send(200, QRCODE_JS.read_bytes(), "text/javascript; charset=utf-8")
        if path == "/api/info":
            return self._json(200, tv.info())
        self._send(302, b"", "text/plain", [("Location", "/")])

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if self.server.kind != "setup" or self._host() not in (SETUP_IP, self.server.extra_host) \
                or self.headers.get("X-FET-Setup") != "1" or not 0 <= length <= MAX_BODY:
            self.close_connection = True
            return self._json(403, {"error": "setup requests must come from the setup page"})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json(400, {"error": "bad request"})
        if not isinstance(body, dict):
            return self._json(400, {"error": "bad request"})
        tv = self.server.tv
        try:
            if self.path == "/api/draft":
                tv.remember(body)
                return self._json(200, {"ok": True})
            if self.path == "/api/start":
                tv.start(body.get("settings"), anyway=body.get("anyway") is True)
                return self._json(200, {"phase": "testing"})
        except SetupError as exc:
            return self._json(400, {"error": str(exc)})
        self._json(404, {"error": "not found"})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, tv, kind: str, extra_host: str = ""):
        super().__init__(addr, Handler)
        self.tv, self.kind, self.extra_host = tv, kind, extra_host


def start(srv: Server) -> Server:
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def bind(make: Callable[[], Server], tries: int = 40, sleep: Callable[[float], None] = time.sleep) -> Server:
    """A port still held by the last run (a restart) is tried again for ~10 s."""
    for i in range(tries):
        try:
            return make()
        except OSError:
            if i == tries - 1:
                raise
            sleep(0.25)


class SetupPort:
    """The setup page on port 80, on and off (TV.portal)."""
    def __init__(self, tv, host: str = "0.0.0.0", port: int = 80):
        self.tv, self.host, self.port, self.srv = tv, host, port, None
        self.lock = threading.Lock()

    def __call__(self, on: bool) -> None:
        with self.lock:
            if on and self.srv is None:
                self.srv = start(bind(lambda: Server((self.host, self.port), self.tv, "setup")))
            elif not on and self.srv is not None:
                srv, self.srv = self.srv, None
                srv.shutdown()
                srv.server_close()


def kiosk_server(tv, port: int = KIOSK_PORT) -> Server:
    return start(bind(lambda: Server(("127.0.0.1", port), tv, "kiosk")))


def wait_for_kiosk(url: str, seconds: float = 90.0, sleep: Callable[[float], None] = time.sleep,
                   opener: Optional[Callable] = None) -> bool:
    """Chromium starts only once the kiosk page answers (never a browser error page on the TV)."""
    import urllib.request
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({})).open
    end = time.monotonic() + seconds
    while True:
        try:
            with opener(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        if time.monotonic() >= end:
            return False
        sleep(0.5)
