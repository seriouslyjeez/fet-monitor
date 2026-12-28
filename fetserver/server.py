"""HTTP/JSON API (standard library only)."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import queue
import html
import re
import sqlite3
import time
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import __version__
from .admin import ADMIN_MAX_S, COOKIE, COOKIE_PATH, MIN_PASSWORD, Admin, hash_password, verify_password, match_role
from .corrections import OFFICER_KINDS
from .matches import MatchError
from .athletes import SigninError
from .lanedisplays import DisplayError, NotAssigned
from .core import BadRequest, Core, Forbidden, LaneTaken, NotFound, iso
from .deeptens import DeepTens, LinkError
from fetcore import faces as F
from .firmware import MAX_IMAGE, BadImage, FirmwareStore, best_for, version_tuple
from .releases import ReleaseError, Updates, fetch_display_firmware, fetch_esp32_firmware, fetch_firmware, fetch_target_firmware
from .rulebookfiles import MAX_PDF, RulebookError, RulebookFiles
from fetcore.rulebooks import DOC_BY_ID, REPOSITORIES
from .appliance import Appliance, ApplianceError
from .flashstation import FlashError, FlashStation
from .targetfw import BadImage as BadHex, TargetFirmwareStore
from .esp32fw import FULL_SIZE as ESP32_FULL, BadImage as BadEsp32, Esp32FirmwareStore
from .displayfw import MAX_SIZE as DISPLAY_MAX, BadImage as BadDisplay, DisplayFirmwareStore
FLASH_BACKUP_RE = re.compile(r"^/api/v1/admin/flash-backups/([0-9a-f]{12}-\d{8}-\d{6}\.bin|mega-[0-9A-Za-z]{1,20}-\d{8}-\d{6}\.(?:hex|eep))$")

log = logging.getLogger("fetserver.http")
MAX_BODY = 256 * 1024
TARGET_RE = re.compile(r"^/api/v1/targets/([A-Za-z0-9_-]{1,64})/(shots|segments|series|control|control/release|mode|settings|start-record|back-to-sighters|signin|signout|claim/cancel|coach|coach/end)$")
HOSTED_LANES_RE = re.compile(r"^/api/v1/match/hosted/([a-z0-9]{6,12})/lanes$")
MATCH_ATHLETE_RE = re.compile(r"^/api/v1/match/targets/([A-Za-z0-9_-]{1,64})/athlete$")
MATCH_RE = re.compile(r"^/api/v1/match/matches/(\d{1,9})(?:/(start|command|restart|move|lane|corrections|official|later-relay|late|shoot-off|redraw|publish)|/flags/(\d{1,12})|/unplaced/(\d{1,12}))?$")
CORR_RE = re.compile(r"^/api/v1/match/matches/(\d{1,9})/(?:corrections/(\d{1,12})/(settle|void)|shots/(\d{1,4})|(incidents))$")
COMP_RE = re.compile(r"^/api/v1/match/competitions/(\d{1,9})(?:/(relays|competitors|finals)(?:/(\d{1,12})(/delete|/move)?)?)?$")
COMP_PUBLISH_RE = re.compile(r"^/api/v1/match/competitions/(\d{1,9})/publish$")
COMP_IMPORT_RE = re.compile(r"^/api/v1/match/competitions/(\d{1,9})/competitors/import$")
RULEBOOK_RE = re.compile(r"^/api/v1/match/rulebooks/([a-z0-9-]{2,40})/(download|upload)$")
RULEBOOK_FILE_RE = re.compile(r"^/api/v1/rulebooks/([a-z0-9-]{2,40})\.pdf$")
MAX_CSV = 256 * 1024
RESULTS_RE = re.compile(r"^/api/v1/results/([cma]?\d{1,9})(\.csv|-teams\.csv)?$")   # c competition, m match, a frozen copy
MATCH_FORMAT_DELETE_RE = re.compile(r"^/api/v1/match/formats/([a-z0-9-]{2,41})/delete$")
MATCH_USER_DELETE_RE = re.compile(r"^/api/v1/admin/match-users/([A-Za-z0-9._-]{2,32})/delete$")
SERIES_RE = re.compile(r"^/api/v1/series/(\d{1,12})(/sight)?$")
ADMIN_TARGET_RE = re.compile(r"^/api/v1/admin/targets/([A-Za-z0-9_-]{1,64})/(mode|face|remove|ban|unban|firmware|command|target-command|target-update|lane|athlete|sights)$")
COACH_LANE_RE = re.compile(r"^/api/v1/coach/lanes/([A-Za-z0-9_-]{1,64})(?:/(ask|end|sights|mode|center|series/[0-9]{1,12}))?$")
ADMIN_E32_DELETE_RE = re.compile(r"^/api/v1/admin/esp32-firmware/([0-9a-f]{64})/delete$")
ADMIN_DISPLAY_FW_DELETE_RE = re.compile(r"^/api/v1/admin/display-firmware/([0-9a-f]{64})/delete$")
ADMIN_FW_DELETE_RE = re.compile(r"^/api/v1/admin/firmware/([0-9a-f]{64})/delete$")
ADMIN_TFW_DELETE_RE = re.compile(r"^/api/v1/admin/target-firmware/([0-9a-f]{64})/delete$")
DISPLAY_PAGE_RE = re.compile(r"^/([A-Za-z0-9]{5})/?$")                    # a TV display's address (displays.py)
DISPLAY_RE = re.compile(r"^/api/v1/displays/([A-Za-z0-9]{5})$")
ADMIN_LANE_DISPLAY_RE = re.compile(r"^/api/v1/admin/lane-displays/(\d{1,9})(/delete)?$")
ADMIN_DISPLAY_RE = re.compile(r"^/api/v1/admin/displays/([A-Za-z0-9]{5})(/delete)?$")
DEVICE_FW_RE = re.compile(r"^/api/v1/firmware/([0-9a-f]{64})$")
DEVICE_FW_CHUNK = 16 * 1024
DEVICE_FW_MAX_S = 600
FACTORY_RESET_MIN = (0, 2, 2)
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
FONT_FILES = {"/fonts/%s.woff2" % n for n in ("archivo-latin", "archivo-latin-ext", "jetbrains-mono-latin", "jetbrains-mono-latin-ext")}


class Handler(BaseHTTPRequestHandler):
    server_version = "FeTMonitor/" + __version__
    protocol_version = "HTTP/1.1"
    timeout = 30

    # -- plumbing --
    def log_message(self, fmt, *args):
        log.debug("%s %s", self.address_string(), fmt % args)

    def _send(self, status: int, obj, headers=()) -> None:
        body = json.dumps(obj).encode()
        self.send_response(status)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    STAFF = {"range_manager", "match_director", "range_officer", "coach"}

    @staticmethod
    def _session_cookies(token) -> list:
        if not token:
            return []
        return [("Set-Cookie", f"{COOKIE}={token}; Path={COOKIE_PATH}; HttpOnly; SameSite=Strict; Max-Age={ADMIN_MAX_S}")]

    @staticmethod
    def _cleared_cookie() -> list:
        return [("Set-Cookie", f"{COOKIE}=; Path={COOKIE_PATH}; HttpOnly; SameSite=Strict; Max-Age=0")]

    def _token(self):
        try:
            c = SimpleCookie(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        return c[COOKIE].value if COOKIE in c else None

    def _sign_in(self, username, payload, what: str) -> None:
        """The one staff sign-in with a password (a local user, or "admin" with the Range Control password)."""
        status, value = self.server.admin.sign_in(username, payload.get("password"), self.client_address[0])
        if status == "ok":
            return self._send(200, {"logged_in": True}, headers=self._session_cookies(value))
        if status == "locked":
            return self._send(429, {"error": "too many wrong passwords", "retry_after": value}, headers=[("Retry-After", str(value))])
        if status == "unset":
            return self._send(409, {"error": "no Range Control password is set; set it on the Pi"})
        log.warning("%s: failed login for %r from %s", what, str(username)[:32], self.client_address[0])
        return self._send(401, {"error": "wrong password" if what == "Range Control" else "wrong username or password"})

    def _sign_out(self) -> None:
        coach = self.server.admin.coach_session(self._token())
        if coach:
            self.server.core.coaching.end_all_of(coach)
        self.server.admin.logout(self._token())
        return self._send(200, {"logged_in": False}, headers=self._cleared_cookie())

    def _session(self, path: str, method: str) -> None:
        """Who is signed in on this browser and what they may open; signing in and out."""
        admin: Admin = self.server.admin
        if path == "/api/v1/session/photo" and method == "GET":     # an <img>: it cannot send the header; own photo only
            photo = admin.photo(self._token())                      # (the cookie is SameSite=Strict)
            if photo is None:
                return self._send(404, {"error": "no photo"})
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(photo)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "private, no-cache")
            self.end_headers()
            return self.wfile.write(photo)
        if not self._admin_request_ok():
            if method == "POST":
                self.rfile.read(min(int(self.headers.get("Content-Length", "0") or 0), MAX_BODY))
            return self._send(403, {"error": "sign-in requests must come from the FeT Monitor page"})
        payload = {}
        if method == "POST":
            payload = self._read_json()
            if not isinstance(payload, dict):
                raise BadRequest("body must be an object")
        if path == "/api/v1/session" and method == "GET":
            w = admin.who(self._token())
            roles = w["roles"] if w else set()
            photo = admin.photo(self._token())
            return self._send(200, {"signed_in": bool(w), "user": w["user"] if w else None, "roles": sorted(roles),
                                    "can": {"range": "manager" in roles, "match": admin.match_session(self._token()) is not None,
                                            "coach": "coach" in roles},
                                    "photo": "/api/v1/session/photo?v=" + hashlib.sha256(photo).hexdigest()[:8] if photo else None,
                                    "admin_password_set": admin.password_set(),
                                    "users_defined": bool(self.server.core.matches.users())})
        if path == "/api/v1/session/login" and method == "POST":
            return self._sign_in(payload.get("username"), payload, "Sign-in")
        if path == "/api/v1/session/logout" and method == "POST":
            return self._sign_out()
        self._send(404, {"error": "not found"})

    def _html(self, status: int, title: str, text: str, back: str = "/#/range") -> None:
        body = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>%s</title>"
                "<body style='font-family:system-ui;max-width:560px;margin:40px auto;padding:0 16px'><h1>%s</h1><p>%s</p>"
                "<p><a href='%s'>Back to FeT Monitor</a></p>" % (html.escape(title), html.escape(title), html.escape(text), html.escape(back))).encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, where: str, headers=()) -> None:
        self.send_response(302)
        self.send_header("Location", where)
        for k, v in headers:
            self.send_header(k, v)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _dt_signin(self, path: str, q: dict) -> None:
        """Sign in with deepTENS (P1 step 3): /signin/deeptens/start?to=range|match sends the browser to deepTENS; it
        comes back to /signin/deeptens/callback with a one-time code the Pi exchanges itself over its link."""
        dt, admin = self.server.deeptens, self.server.admin
        if dt is None:
            return self._html(404, "Sign in with deepTENS", "This FeT Monitor has no deepTENS link.")
        if path.endswith("/start"):
            to = (q.get("to") or ["range"])[0]
            to = to if to in ("range", "match", "coaching", "home") else "home"
            host = self.headers.get("Host", "")
            if not re.fullmatch(r"[A-Za-z0-9.\-]{1,100}(:[0-9]{1,5})?|\[[0-9A-Fa-f:.]{2,60}\](:[0-9]{1,5})?", host):
                return self._html(400, "Sign in with deepTENS", "Open FeT Monitor by its address and try again.")
            try:
                return self._redirect(dt.start_signin(to, f"http://{host}/signin/deeptens/callback"))
            except LinkError as exc:
                return self._html(400, "Sign in with deepTENS", str(exc), "/#/" + to)
        try:
            to, user, roles = dt.finish_signin((q.get("code") or [""])[0], (q.get("state") or [""])[0])
        except LinkError as exc:
            return self._html(400, "Sign-in did not work", str(exc))
        if not self.STAFF & set(roles):
            return self._html(403, "No staff role", f"{user.get('email', '')} has no staff role at this range on deepTENS. "
                              "Its Range Manager can give one.", "/#/" + to)
        token = admin.dt_session(user, roles, int(dt.clock() * 1000))
        log.warning("Signed in with deepTENS from %s: %s (%s)", self.client_address[0], user.get("email"), ", ".join(roles))
        return self._redirect("/#/" + ("" if to == "home" else to), self._session_cookies(token))

    def _signin_offline(self) -> None:
        """No internet: a staff member signs in with their email and offline passcode, checked against the roster
        (at most 30 days old)."""
        admin, dt = self.server.admin, self.server.deeptens
        payload = self._read_json()
        if not isinstance(payload, dict):
            raise BadRequest("body must be an object")
        addr, now = self.client_address[0], admin.now()
        wait = admin._throttled(addr, now)
        if wait:
            return self._send(429, {"error": "too many wrong passcodes", "retry_after": wait}, headers=[("Retry-After", str(wait))])
        email, code = payload.get("email"), payload.get("passcode")
        m = dt.member(email=email) if dt is not None and isinstance(email, str) else None
        rec = m.get("passcode") if m else None
        if not isinstance(code, str) or not rec or not verify_password(code, rec):
            if not rec:
                verify_password(str(code), hash_password("x" * MIN_PASSWORD))   # the same work either way: no probing for staff
            admin._failed(addr, now)
            log.warning("Offline sign-in refused for %r from %s", str(email)[:60], addr)
            return self._send(401, {"error": "wrong email or passcode, or this Pi has no recent staff list from deepTENS"})
        token = admin.dt_session({"user_id": m.get("user_id"), "name": m.get("name"), "email": m.get("email")}, m.get("roles", []),
                                 int(dt.clock() * 1000), how="offline passcode")
        if token is None:
            return self._send(403, {"error": "you have no role at this range yet: its Range Manager gives one on deepTENS"})
        log.warning("Offline sign-in from %s: %s (%s)", addr, m.get("email"), ", ".join(m.get("roles", [])))
        roles = set(m.get("roles", []))
        return self._send(200, {"range_control": "range_manager" in roles,
                                "match_control": bool(roles & {"range_manager", "match_director", "range_officer"}),
                                "coaching": "coach" in roles}, headers=self._session_cookies(token))

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise BadRequest("Content-Length required")
        if length < 0 or length > MAX_BODY:
            self.close_connection = True
            raise _TooLarge()
        try:
            return json.loads(self.rfile.read(length))
        except ValueError:
            raise BadRequest("body is not valid JSON")

    def _device_auth(self) -> bool:
        given = self.headers.get("X-FET-Token", "")
        return hmac.compare_digest(given.encode(), self.server.token.encode())

    # -- Range Control --
    def _send_csv(self, text: str, filename: str) -> None:
        body = text.encode("utf-8-sig")                 # with a BOM so spreadsheet programs read it as UTF-8
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _bearer(self) -> Optional[str]:
        h = self.headers.get("Authorization", "")
        return h[7:].strip() if h.startswith("Bearer ") else None

    def _lane_display(self, fn):
        """A lane display's request (lanedisplays.py): 401 with "pairing" when its token is not (yet) a display's."""
        try:
            return self._send(200, fn())
        except NotAssigned as exc:
            return self._send(401, {"error": "not assigned", "pairing": exc.pairing})
        except (DisplayError, SigninError, MatchError) as exc:
            return self._send(400, {"error": str(exc)})

    def _admin_request_ok(self) -> bool:
        """Only our own page may call the admin API: a custom header (a cross-site page cannot send one without a
        CORS preflight, which we never answer) and, when the browser sends one, an Origin naming this server."""
        if self.headers.get("X-FET-Admin") != "1":
            return False
        origin = self.headers.get("Origin")
        if origin:
            return urlparse(origin).netloc.lower() == (self.headers.get("Host") or "").lower()
        return True

    def _coach(self, path: str, method: str) -> None:
        """A coach (coaching.py). Same cross-site guard as Range Control; its own login and cookie."""
        admin: Admin = self.server.admin
        core: Core = self.server.core
        if not self._admin_request_ok():
            if method == "POST":
                self.rfile.read(min(int(self.headers.get("Content-Length", "0") or 0), MAX_BODY))
            return self._send(403, {"error": "coach requests must come from the FeT Monitor page"})
        payload = {}
        if method == "POST":
            payload = self._read_json()
            if not isinstance(payload, dict):
                raise BadRequest("body must be an object")
        token = self._token()
        coach = admin.coach_session(token)
        if path == "/api/v1/coach/status" and method == "GET":
            return self._send(200, {"logged_in": coach is not None, "user": admin.coach_name(token) if coach else None})
        if path == "/api/v1/coach/login" and method == "POST":
            return self._sign_in(payload.get("username"), payload, "Coach")
        if path == "/api/v1/coach/logout" and method == "POST":
            return self._sign_out()
        if coach is None:
            return self._send(401, {"error": "log in as a coach"})
        if path == "/api/v1/coach/lanes" and method == "GET":
            return self._send(200, {"lanes": core.coaching.lanes(coach)})
        m = COACH_LANE_RE.match(path)
        if m:
            did, what = m.group(1), m.group(2)
            if what and what.startswith("series/") and method == "GET":
                return self._send(200, core.coaching.series(coach, did, int(what[7:])))
            if what is None and method == "GET":
                return self._send(200, core.coaching.view(coach, did))
            if method == "POST" and what == "ask":
                return self._send(200, core.coaching.ask(coach, did, admin.coach_name(token)))
            if method == "POST" and what == "end":
                return self._send(200, {"ended": core.coaching.end(coach, did)})
            if method == "POST" and what == "sights":
                return self._send(200, {"sights": core.coaching.sights(coach, did, payload.get("action"), payload.get("cpr"), payload.get("clicks"))})
            if method == "POST" and what == "center":
                return self._send(200, core.coaching.center(coach, did, payload.get("on") is True))
            if method == "POST" and what == "mode":
                return self._send(200, core.coaching.mode(coach, did, payload.get("mode"), payload.get("new_series"), payload.get("label")))
        self._send(404, {"error": "not found"})

    def _match(self, path: str, method: str) -> None:
        """Match Control. Directors (and the Range Control admin) create formats and matches and decide flagged
        shots; range officers run the clock. Same cross-site guard as Range Control."""
        admin: Admin = self.server.admin
        core: Core = self.server.core
        mc = core.matches
        if not self._admin_request_ok():
            if method == "POST":
                self.rfile.read(min(int(self.headers.get("Content-Length", "0") or 0), MAX_BODY))
            return self._send(403, {"error": "Match Control requests must come from the FeT Monitor page"})
        sess = admin.match_session(self._token())
        rbm = RULEBOOK_RE.match(path)
        if rbm and method == "POST":                   # a rulebook: download it from its publisher, or upload the PDF
            return self._rulebook(sess, rbm.group(1), rbm.group(2))
        imp = COMP_IMPORT_RE.match(path)
        if imp and method == "POST":                   # a CSV file of competitors: read in memory, never stored
            if not sess or sess["role"] not in ("director", "admin"):
                self.close_connection = True
                return self._send(401 if not sess else 403, {"error": "only a match director can do that"})
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                raise BadRequest("Content-Length required")
            if not 0 < length <= MAX_CSV:
                self.close_connection = True
                return self._send(413, {"error": f"a competitor file is at most {MAX_CSV // 1024} KB"})
            raw = self.rfile.read(length)
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp1252", errors="replace")   # files saved by older spreadsheet programs
            try:
                return self._send(200, {**core.competitions.import_csv(int(imp.group(1)), text), **core.competitions.detail(int(imp.group(1)))})
            except MatchError as exc:
                return self._send(400, {"error": str(exc)})
        payload = {}
        if method == "POST":
            payload = self._read_json()
            if not isinstance(payload, dict):
                raise BadRequest("body must be an object")
        if path == "/api/v1/match/status" and method == "GET":
            return self._send(200, {"logged_in": bool(sess), **(sess or {}), "users_defined": any(match_role(u["roles"]) for u in mc.users()),
                                    "admin_password_set": admin.password_set()})
        if path == "/api/v1/match/login" and method == "POST":
            return self._sign_in(payload.get("username"), payload, "Match Control")
        if path == "/api/v1/match/logout" and method == "POST":
            return self._sign_out()
        if not sess:
            return self._send(401, {"error": "log in to Match Control"})
        who, role = sess["user"], sess["role"]
        director = role in ("director", "admin")

        def need_director():
            if not director:
                raise Forbidden("only a match director can do that")
        try:
            if path == "/api/v1/match/formats" and method == "GET":
                return self._send(200, {"formats": mc.formats()})
            if path == "/api/v1/match/formats" and method == "POST":
                need_director()
                return self._send(200, mc.save_format(payload.get("format"), who))
            fd = MATCH_FORMAT_DELETE_RE.match(path)
            if fd and method == "POST":
                need_director()
                if not mc.delete_format(fd.group(1)):
                    raise NotFound("no such custom format")
                return self._send(200, {"ok": True})
            if path == "/api/v1/match/athletes" and method == "GET":
                return self._send(200, {"athletes": core.athletes.roster_athletes()})
            ma = MATCH_ATHLETE_RE.match(path)
            if ma and method == "POST":
                log.info("Match Control (%s) from %s: athlete %s %s", who, self.client_address[0], ma.group(1), payload)
                return self._staff_athlete(ma.group(1), payload)
            if path == "/api/v1/match/targets" and method == "GET":
                return self._send(200, {"targets": [{"device_id": t["device_id"], "name": t["name"], "lane": t["lane"], "online": t["online"],
                                                     "in_match": bool(t["match"]), "lease": t["lease"], "installed_face": t["installed_face"],
                                                     "athlete": t["athlete"]}
                                                    for t in core.list_targets(None, staff=True)]})
            if path == "/api/v1/match/competitions" and method == "GET":
                return self._send(200, {"competitions": core.competitions.list()})
            if path == "/api/v1/match/competitions" and method == "POST":
                need_director()
                cid = core.competitions.create(payload.get("name"), payload.get("format_id"), who, payload.get("override"),
                                               payload.get("team_size"), bool(payload.get("best_count")), payload.get("paced") or "spoken",
                                               publish=payload.get("publish") if isinstance(payload.get("publish"), bool) else None)
                return self._send(200, core.competitions.detail(cid))
            cp = COMP_PUBLISH_RE.match(path)
            if cp and method == "POST":                    # the Match Director publishes (or not) on deepTENS
                need_director()
                core.competitions.set_publish(int(cp.group(1)), payload.get("publish") is True, who)
                log.warning("Match Control: %s %s competition %s on deepTENS", who, "published" if payload.get("publish") is True else "unpublished", cp.group(1))
                return self._send(200, core.competitions.detail(int(cp.group(1))))
            cm = COMP_RE.match(path)
            if cm:
                cid, sub, pid, delete = int(cm.group(1)), cm.group(2), cm.group(3), cm.group(4)
                cc = core.competitions
                if method == "GET" and not sub:
                    return self._send(200, cc.detail(cid))
                need_director()
                if method == "POST" and not sub:
                    cc.update(cid, payload.get("name"), payload.get("team_size"), payload.get("best_count"), payload.get("paced"),
                              payload.get("challenge_min"))
                elif method == "POST" and sub == "competitors" and delete == "/move":
                    cc.move_competitor(cid, int(pid), payload.get("match_id"), payload.get("device_id"), who)
                    log.info("Match Control: %s moved competitor %s to relay match %s, %s", who, pid, payload.get("match_id"), payload.get("device_id"))
                elif method == "POST" and sub == "competitors" and delete:
                    cc.remove_competitor(cid, int(pid))
                elif method == "POST" and sub == "competitors":
                    cc.save_competitor(cid, payload, int(pid) if pid else None)
                elif method == "POST" and sub == "finals" and not pid:     # CMP 10: a final for the top of a class, or for a relay
                    fid = cc.create_final(cid, str(payload.get("kind", "")), payload.get("devices"), who, payload.get("cls"), payload.get("n"),
                                          payload.get("for_relay"), payload.get("paced") or "officer")
                    log.info("Match Control: %s created final match %d in competition %d", who, fid, cid)
                elif method == "POST" and sub == "relays" and not pid:
                    mid = cc.add_relay(cid, payload.get("lanes"), who)
                    log.info("Match Control: %s added relay match %d to competition %d", who, mid, cid)
                else:
                    raise NotFound("not found")
                return self._send(200, cc.detail(cid))
            if path == "/api/v1/match/results" and method == "GET":
                return self._send(200, {"results": core.results.listing(hidden_too=True)})
            if path in ("/api/v1/match/results/delete", "/api/v1/match/results/restore") and method == "POST":
                need_director()
                fn = core.results.delete_results if path.endswith("delete") else core.results.restore_results
                n = fn(payload.get("keys"), who)
                log.warning("Match Control: %s %s results %s", who, "deleted" if path.endswith("delete") else "restored", payload.get("keys"))
                return self._send(200, {"count": n, "results": core.results.listing(hidden_too=True)})
            if path == "/api/v1/match/delete" and method == "POST":
                need_director()
                out = core.results.delete_matches(payload.get("matches"), payload.get("competitions"), who)
                log.warning("Match Control: %s deleted matches %s and competitions %s (%d frozen results)", who,
                            payload.get("matches"), payload.get("competitions"), out["frozen"])
                return self._send(200, out)
            if path == "/api/v1/match/matches" and method == "GET":
                return self._send(200, {"matches": mc.list()})
            if path == "/api/v1/match/hosted" and method == "GET":        # deepTENS virtual matches this range hosts
                return self._send(200, {"hosted": core.hosted.list()})
            hl = HOSTED_LANES_RE.match(path)
            if hl and method == "POST":
                need_director()
                mid = core.hosted.place(hl.group(1), payload.get("lanes"), who)
                log.info("Match Control: %s put deepTENS entrants on lanes in match %d (%s)", who, mid, hl.group(1))
                return self._send(200, mc.detail(mid))
            if path == "/api/v1/match/matches" and method == "POST":
                need_director()
                mid = mc.create(payload.get("name"), payload.get("format_id"), payload.get("lanes"), who, payload.get("override"),
                                payload.get("paced") or "spoken", publish=payload.get("publish") if isinstance(payload.get("publish"), bool) else None)
                log.info("Match Control: %s created match %d", who, mid)
                return self._send(200, mc.detail(mid))
            cr = CORR_RE.match(path)
            if cr:
                mid = int(cr.group(1))
                if cr.group(4) and method == "GET":
                    return self._send(200, core.corrections.lane_shots(mid, int(cr.group(4))))
                if cr.group(5) and method == "GET":                 # the Range Incident Report
                    return self._send(200, mc.incidents(mid))
                if cr.group(2) and method == "POST":
                    need_director()
                    if cr.group(3) == "settle":
                        core.corrections.settle(mid, int(cr.group(2)), str(payload.get("outcome", "")), who, payload.get("penalty"), payload.get("note"),
                                                payload.get("value"))
                    else:
                        core.corrections.void(mid, int(cr.group(2)), who)
                    log.warning("Match Control: %s %s correction %s of match %d", who, cr.group(3), cr.group(2), mid)
                    return self._send(200, mc.detail(mid))
            mm = MATCH_RE.match(path)
            if mm:
                mid = int(mm.group(1))
                if method == "GET" and not mm.group(2) and not mm.group(3) and not mm.group(4):
                    core.hosted.console_seen(mid, role)     # staff have it open: a deepTENS match's runs are supervised
                    return self._send(200, mc.detail(mid))
                if method == "POST" and mm.group(2) == "start":
                    mc.start(mid, who)
                    log.info("Match Control: %s started match %d", who, mid)
                    return self._send(200, mc.detail(mid))
                if method == "POST" and mm.group(2) == "command":
                    mc.command(mid, str(payload.get("action", "")), who, payload.get("seconds"), payload.get("device_id"),
                               payload.get("paced"))
                    log.info("Match Control: %s %s match %d", who, payload.get("action"), mid)
                    return self._send(200, mc.detail(mid))
                if method == "POST" and mm.group(2) == "move":     # a shooter to another target (a target failed)
                    if mc.detail(mid)["state"] == "ready":
                        need_director()                    # before the start it is setting up: the match director's
                    mc.move(mid, payload.get("from"), payload.get("to"), who)
                    log.warning("Match Control: %s moved %s to %s in match %d", who, payload.get("from"), payload.get("to"), mid)
                    return self._send(200, mc.detail(mid))
                if method == "POST" and mm.group(2) == "shoot-off":     # a tie-breaking shot in a final (CMP 10.2.9 n)
                    need_director()
                    mc.shoot_off(mid, payload.get("lanes"), who)
                    log.warning("Match Control: %s started a shoot-off for %s in match %d", who, payload.get("lanes"), mid)
                    return self._send(200, mc.detail(mid))
                if method == "POST" and mm.group(2) == "redraw":        # a new draw of a final's firing points (Air Gun 10.1.2)
                    need_director()
                    core.competitions.redraw_final(mid, who)
                    return self._send(200, mc.detail(mid))
                if method == "POST" and mm.group(2) == "late":          # a late arrival joins (ISSF 6.11.4)
                    if payload.get("competitor_id") is not None:
                        core.competitions.add_late(mid, payload.get("competitor_id"), payload.get("device_id"), who)
                    else:
                        mc.add_late(mid, payload.get("device_id"), payload.get("competitor"), who)
                    log.warning("Match Control: %s added a late arrival on %s to match %d", who, payload.get("device_id"), mid)
                    return self._send(200, mc.detail(mid))
                if method == "POST" and mm.group(2) == "later-relay":   # CMP 7.18: finish the match on a later relay
                    to = core.competitions.finish_on_later_relay(mid, payload.get("from"), payload.get("to_match"), payload.get("to"), who)
                    log.warning("Match Control: %s sent %s of match %d to relay match %d (CMP 7.18)", who, payload.get("from"), mid, to)
                    return self._send(200, {"to_match": to, **mc.detail(mid)})
                if method == "POST" and mm.group(2) == "lane":     # one shooter: ready after a move, extra time, start record
                    mc.lane_command(mid, payload.get("device_id"), str(payload.get("action", "")), who, payload.get("seconds"))
                    log.info("Match Control: %s %s for %s in match %d", who, payload.get("action"), payload.get("device_id"), mid)
                    return self._send(200, mc.detail(mid))
                if method == "POST" and mm.group(2) == "corrections":   # range officer: review/protest; the rest: director
                    if payload.get("kind") not in OFFICER_KINDS:
                        need_director()
                    cid = core.corrections.add(mid, str(payload.get("kind", "")), payload.get("lane"), who, director,
                                               payload.get("shot_id"), payload.get("data"))
                    log.warning("Match Control: %s recorded %s on firing point %s of match %d (correction %d)", who, payload.get("kind"),
                                payload.get("lane"), mid, cid)
                    return self._send(200, {"id": cid, **mc.detail(mid)})
                if method == "POST" and mm.group(2) == "publish":      # the Match Director publishes (or not) on deepTENS
                    need_director()
                    mc.set_publish(mid, payload.get("publish") is True, who)
                    log.warning("Match Control: %s %s match %d on deepTENS", who, "published" if payload.get("publish") is True else "unpublished", mid)
                    return self._send(200, mc.detail(mid))
                if method == "POST" and mm.group(2) == "official":     # make the results official, or reopen them
                    need_director()
                    action = payload.get("action")
                    if action == "reopen":
                        mc.reopen(mid, who)
                    elif action == "post":
                        mc.post_results(mid, who)
                    else:
                        mc.make_official(mid, who, payload.get("override") is True)
                    log.warning("Match Control: %s %s the results of match %d%s", who, {"reopen": "reopened", "post": "posted"}.get(action, "made official"),
                                mid, " (protest time overridden)" if payload.get("override") is True else "")
                    return self._send(200, mc.detail(mid))
                if method == "POST" and mm.group(2) == "restart":
                    need_director()                        # mistakes happen: the match director can go back
                    mc.restart(mid, payload.get("phase"), who)
                    log.warning("Match Control: %s restarted match %d at phase %s", who, mid, payload.get("phase"))
                    return self._send(200, mc.detail(mid))
                if method == "POST" and mm.group(3):
                    need_director()
                    mc.decide(mid, int(mm.group(3)), str(payload.get("decision", "")), who, payload.get("note"))
                    return self._send(200, mc.detail(mid))
                if method == "POST" and mm.group(4):
                    need_director()                        # a shot heard but not placed: noise, or a miss
                    mc.decide_unplaced(mid, int(mm.group(4)), str(payload.get("decision", "")), who, payload.get("note"))
                    return self._send(200, mc.detail(mid))
        except MatchError as exc:
            return self._send(400, {"error": str(exc)})
        self._send(404, {"error": "not found"})

    def _rulebook(self, sess, doc_id: str, what: str) -> None:
        """A match director stores a rulebook: from the publisher's site (download) or a PDF file (upload, raw
        application/pdf). Refused before reading an upload's body when not allowed or too big."""
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            length = -1
        if not sess or sess["role"] not in ("director", "admin"):
            self.close_connection = True
            return self._send(401 if not sess else 403, {"error": "only a match director can do that"})
        if doc_id not in DOC_BY_ID:
            self.close_connection = True
            return self._send(404, {"error": "unknown rulebook"})
        store: RulebookFiles = self.server.rulebooks
        try:
            if what == "download":
                if 0 < length <= MAX_BODY:
                    self.rfile.read(length)
                meta = store.download(doc_id, sess["user"])
            else:
                if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/pdf":
                    self.close_connection = True
                    return self._send(415, {"error": "upload the PDF file itself (application/pdf)"})
                if not 0 < length <= MAX_PDF:
                    self.close_connection = True
                    return self._send(413, {"error": f"a rulebook is at most {MAX_PDF // (1024 * 1024)} MB"})
                data = self.rfile.read(length)
                if len(data) != length:
                    self.close_connection = True
                    raise BadRequest("upload cut off")
                meta = store.add(doc_id, data, "upload", sess["user"])
        except RulebookError as exc:
            return self._send(400, {"error": str(exc), "docs": store.status()})
        log.info("Match Control: %s stored rulebook %s by %s (%s)", sess["user"], doc_id, what,
                 "the edition FeT Monitor follows" if meta["current"] else "a different file")
        return self._send(200, {"stored": meta, "docs": store.status()})

    def _rulebook_file(self, doc_id: str) -> None:
        """A stored rulebook PDF (public on the club network, like the publishers' own pages)."""
        path = self.server.rulebooks.path(doc_id)
        if path is None:
            return self._send(404, {"error": "this rulebook is not stored on the server: download it in Match Control > Rulebooks"})
        size = path.stat().st_size
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition", f'inline; filename="{doc_id}.pdf"')
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def _firmware_upload(self, store=None, max_size: int = MAX_IMAGE) -> None:
        """Raw image upload (application/octet-stream). Refused before reading the body when not logged in or too big.
        store: FeT Bridge images (default), the Mega's FeT target firmware (.hex) or the ESP32's (the 8 MB image)."""
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            self.close_connection = True
            raise BadRequest("Content-Length required")
        if not self.server.admin.check(self._token()):
            self.close_connection = True
            return self._send(401, {"error": "log in to Range Control"})
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/octet-stream":
            self.close_connection = True
            return self._send(415, {"error": "upload the .bin file itself (application/octet-stream)"})
        if length <= 0 or length > max_size:
            self.close_connection = True
            return self._send(413, {"error": f"a firmware image is at most {max_size // 1024} KB"})
        data = self.rfile.read(length)
        if len(data) != length:
            self.close_connection = True
            raise BadRequest("upload cut off")
        try:
            meta = (store or self.server.firmware).add(data, uploaded_by=self.client_address[0])
        except (BadImage, BadHex, BadEsp32, BadDisplay) as exc:
            return self._send(400, {"error": str(exc)})
        log.info("Range Control from %s: firmware %s (%s, %d bytes) uploaded", self.client_address[0], meta["version"],
                 meta["sha256"][:12], meta["size"])
        return self._send(200, meta)

    def _device_firmware(self, sha: str) -> None:
        """A target fetching an image it was told to install. Device token required; only stored images by SHA-256."""
        if not self._device_auth():
            return self._send(401, {"error": "bad token"})
        path = self.server.firmware.path(sha) or self.server.esp32_firmware.app_path(sha)   # ESP-01 or ESP32 target
        if path is None:
            return self._send(404, {"error": "no such firmware image"})
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        # In pieces: the socket's 30 s timeout then applies to each piece, not to the whole image (an ESP32 image of
        # 1.1 MB over a weak link took longer than that in one write; 2026-11-02). A stuck download still ends.
        end = time.monotonic() + DEVICE_FW_MAX_S
        for i in range(0, len(data), DEVICE_FW_CHUNK):
            if time.monotonic() > end:
                self.close_connection = True
                return
            self.wfile.write(data[i:i + DEVICE_FW_CHUNK])

    def _admin(self, path: str, method: str) -> None:
        admin: Admin = self.server.admin
        core: Core = self.server.core
        if not self._admin_request_ok():
            if method == "POST":
                self.rfile.read(min(int(self.headers.get("Content-Length", "0") or 0), MAX_BODY))
            return self._send(403, {"error": "admin requests must come from the FeT Monitor page"})
        if path == "/api/v1/admin/status" and method == "GET":
            return self._send(200, {"password_set": admin.password_set(), "logged_in": admin.check(self._token())})
        if path == "/api/v1/admin/firmware" and method == "POST":
            return self._firmware_upload()
        if path == "/api/v1/admin/target-firmware" and method == "POST":
            return self._firmware_upload(self.server.target_firmware)
        if path == "/api/v1/admin/esp32-firmware" and method == "POST":
            return self._firmware_upload(self.server.esp32_firmware, ESP32_FULL)
        if path == "/api/v1/admin/display-firmware" and method == "POST":
            return self._firmware_upload(self.server.display_firmware, DISPLAY_MAX)
        if method == "POST":
            payload = self._read_json()
            if not isinstance(payload, dict):
                raise BadRequest("body must be an object")
        if path == "/api/v1/admin/login" and method == "POST":
            return self._sign_in("admin", payload, "Range Control")
        if path == "/api/v1/admin/logout" and method == "POST":
            return self._sign_out()
        if not admin.check(self._token()):
            return self._send(401, {"error": "log in to Range Control"})
        if path == "/api/v1/admin/athletes" and method == "GET":         # the range's athletes (roster), to sign one in
            return self._send(200, {"athletes": core.athletes.roster_athletes()})
        if path == "/api/v1/admin/targets" and method == "GET":
            view = core.admin_view()
            images = self.server.firmware.list()
            for t in view["targets"]:
                best, why = best_for(t, images)
                t["fw_best"] = {"sha256": best["sha256"], "version": best["version"]} if best else None
                t["fw_best_reason"] = why
            return self._send(200, view)
        if path.startswith("/api/v1/admin/deeptens"):     # This Pi -> deepTENS: link, cancel, unlink, status
            dt = self.server.deeptens
            if dt is None:
                raise NotFound("the deepTENS link is not available on this server")
            try:
                if path == "/api/v1/admin/deeptens" and method == "GET":
                    return self._send(200, dt.status())
                if path == "/api/v1/admin/deeptens/link" and method == "POST":
                    st = dt.start_link(payload.get("url") if isinstance(payload.get("url"), str) else None)
                    log.warning("Range Control from %s: linking to deepTENS (%s)", self.client_address[0], st["url"])
                    return self._send(200, st)
                if path == "/api/v1/admin/deeptens/cancel" and method == "POST":
                    dt.cancel_link()
                    return self._send(200, dt.status())
                if path == "/api/v1/admin/deeptens/unlink" and method == "POST":
                    dt.unlink()
                    log.warning("Range Control from %s: unlinked from deepTENS", self.client_address[0])
                    return self._send(200, dt.status())
            except LinkError as exc:
                return self._send(400, {"error": str(exc)})
            return self._send(404, {"error": "not found"})
        if path == "/api/v1/admin/target-firmware" and method == "GET":
            return self._send(200, {"images": self.server.target_firmware.list()})
        if path == "/api/v1/admin/esp32-firmware" and method == "GET":
            return self._send(200, {"images": self.server.esp32_firmware.list()})
        if path == "/api/v1/admin/display-firmware" and method == "GET":
            return self._send(200, {"images": self.server.display_firmware.list()})
        dfd = ADMIN_DISPLAY_FW_DELETE_RE.match(path)
        if dfd and method == "POST":
            if not self.server.display_firmware.delete(dfd.group(1)):
                raise NotFound("no such firmware image")
            log.info("Range Control from %s: deleted FeT Display firmware %s", self.client_address[0], dfd.group(1)[:12])
            return self._send(200, {"ok": True})
        e32d = ADMIN_E32_DELETE_RE.match(path)
        if e32d and method == "POST":
            if not self.server.esp32_firmware.delete(e32d.group(1)):
                raise NotFound("no such firmware image")
            log.info("Range Control from %s: deleted ESP32 firmware %s", self.client_address[0], e32d.group(1)[:12])
            return self._send(200, {"ok": True})
        tfd = ADMIN_TFW_DELETE_RE.match(path)
        if tfd and method == "POST":
            if not self.server.target_firmware.delete(tfd.group(1)):
                raise NotFound("no such firmware image")
            log.info("Range Control from %s: deleted FeT target firmware %s", self.client_address[0], tfd.group(1)[:12])
            return self._send(200, {"ok": True})
        if path == "/api/v1/admin/firmware" and method == "GET":
            return self._send(200, {"images": self.server.firmware.list(), "max_size": MAX_IMAGE})
        if path == "/api/v1/admin/flash" and method == "GET":            # the flash station (flashstation.py)
            view = self.server.flash.view()
            view["server_host"] = self.connection.getsockname()[0]       # the address this page reached the Pi on
            return self._send(200, view)
        if path in ("/api/v1/admin/flash/mega-install", "/api/v1/admin/flash/mega-key", "/api/v1/admin/flash/mega-restore") and method == "POST":
            port, fl = str(payload.get("port", "")), self.server.flash
            try:
                if path.endswith("install"):
                    job = fl.start_mega_flash(port, str(payload.get("sha256", "")), "Range Control")
                elif path.endswith("key"):
                    job = fl.start_mega_key(port, "Range Control")
                else:
                    job = fl.start_mega_restore(port, str(payload.get("name", "")), "Range Control")
            except FlashError as exc:
                return self._send(400, {"error": str(exc)})
            log.warning("Range Control from %s: Arduino Mega on %s: %s", self.client_address[0], port, job["what"])
            return self._send(202, job)
        if path == "/api/v1/admin/flash/esp32-forget" and method == "POST":
            try:
                job = self.server.flash.start_esp32_forget(str(payload.get("port", "")), "Range Control")
            except FlashError as exc:
                return self._send(400, {"error": str(exc)})
            log.warning("Range Control from %s: ESP32 board on %s: %s", self.client_address[0], payload.get("port"), job["what"])
            return self._send(202, job)
        if path in ("/api/v1/admin/flash/esp32-install", "/api/v1/admin/flash/esp32-key", "/api/v1/admin/flash/esp32-restore") and method == "POST":
            port, fl = str(payload.get("port", "")), self.server.flash
            settings = payload.get("settings")
            if isinstance(settings, dict):                                # it reports to this server, with its token
                settings = dict(settings, port=self.server.device_port, token=self.server.token)
            try:
                if path.endswith("install"):
                    job = fl.start_esp32_flash(port, str(payload.get("sha256", "")), "Range Control", settings if isinstance(settings, dict) else None,
                                               backup=payload.get("skip_backup") is not True)
                elif path.endswith("key"):
                    job = fl.start_esp32_key(port, "Range Control")
                else:
                    job = fl.start_esp32_restore(port, str(payload.get("name", "")), "Range Control")
            except FlashError as exc:
                return self._send(400, {"error": str(exc)})
            log.warning("Range Control from %s: ESP32 board on %s: %s", self.client_address[0], port, job["what"])
            return self._send(202, job)
        if path in ("/api/v1/admin/flash/display-install", "/api/v1/admin/flash/display-configure") and method == "POST":
            port, fl = str(payload.get("port", "")), self.server.flash
            settings = payload.get("settings")
            if isinstance(settings, dict):                                # it reports to this server, on this port
                settings = dict(settings, port=self.server.device_port)
            did = payload.get("device_id") if isinstance(payload.get("device_id"), str) else None
            try:
                if path.endswith("install"):
                    erase = payload.get("erase")
                    job = fl.start_display_flash(port, str(payload.get("sha256", "")), "Range Control",
                                                 settings if isinstance(settings, dict) else None, did,
                                                 erase if isinstance(erase, bool) else None)
                else:
                    job = fl.start_display_configure(port, settings, did, "Range Control")
            except FlashError as exc:
                return self._send(400, {"error": str(exc)})
            log.warning("Range Control from %s: CYD display on %s: %s", self.client_address[0], port, job["what"])
            return self._send(202, job)
        if path in ("/api/v1/admin/flash/identify", "/api/v1/admin/flash/start", "/api/v1/admin/flash/configure") and method == "POST":
            settings = payload.get("settings")
            if isinstance(settings, dict):                                # the bridge reports to this server, with its token
                settings = dict(settings, port=self.server.device_port, token=self.server.token)
            try:
                if path.endswith("identify"):
                    return self._send(200, self.server.flash.identify(str(payload.get("port", ""))))
                if path.endswith("configure"):
                    job = self.server.flash.start_configure(str(payload.get("port", "")), settings, "Range Control")
                    log.warning("Range Control from %s: configuring the FeT Bridge on %s", self.client_address[0], job["port"])
                    return self._send(202, job)
                job = self.server.flash.start_flash(str(payload.get("port", "")), str(payload.get("sha256", "")), "Range Control",
                                                    settings if isinstance(settings, dict) else None)
            except FlashError as exc:
                return self._send(400, {"error": str(exc)})
            log.warning("Range Control from %s: flashing FeT Bridge %s on %s", self.client_address[0], job["version"], job["port"])
            return self._send(202, job)
        fb = FLASH_BACKUP_RE.match(path)
        if fb and method == "GET":
            p = self.server.flash.backup_path(fb.group(1))
            if p is None:
                raise NotFound("no such backup")
            data = p.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'attachment; filename="{fb.group(1)}"')
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
            return
        if path == "/api/v1/admin/system" and method == "GET":           # the Pi itself (appliance.py)
            return self._send(200, self.server.appliance.view())
        if path == "/api/v1/admin/system" and method == "POST":
            try:
                self.server.appliance.request(payload)
            except ApplianceError as exc:
                return self._send(400, {"error": str(exc)})
            log.warning("Range Control from %s: system request %s", self.client_address[0], payload.get("action"))
            return self._send(202, {"requested": payload.get("action")})
        if path == "/api/v1/admin/displays" and method == "GET":          # TV displays (displays.py)
            return self._send(200, dict(core.displays.choices(), displays=core.displays.list()))
        ad = ADMIN_DISPLAY_RE.match(path)
        if (path == "/api/v1/admin/displays" or ad) and method == "POST":
            try:
                if ad and ad.group(2):
                    core.displays.delete(ad.group(1))
                    code = None
                else:
                    code = core.displays.save(payload, ad.group(1) if ad else None)
            except MatchError as exc:
                return self._send(404 if str(exc) == "no such display" else 400, {"error": str(exc)})
            log.info("Range Control from %s: TV display %s %s", self.client_address[0], ad.group(1) if ad else code,
                     "deleted" if code is None else "saved")
            return self._send(200, {"code": code, "displays": core.displays.list()})
        if path == "/api/v1/admin/lane-displays" and method == "GET":     # lane displays (CYD), lanedisplays.py
            return self._send(200, core.lane_displays.list())
        ld = ADMIN_LANE_DISPLAY_RE.match(path)
        if path == "/api/v1/admin/lane-displays/update" and method == "POST":     # every display that can
            try:
                n = core.lane_displays.update()
            except DisplayError as exc:
                return self._send(400, {"error": str(exc)})
            log.info("Range Control from %s: update %d lane display(s)", self.client_address[0], n)
            return self._send(200, core.lane_displays.list())
        if (path == "/api/v1/admin/lane-displays" or ld) and method == "POST":
            try:
                if ld and ld.group(2):
                    core.lane_displays.remove(int(ld.group(1)))
                    what = "removed"
                elif ld and payload.get("update"):
                    core.lane_displays.update(int(ld.group(1)))
                    what = "update over WiFi"
                elif ld:
                    core.lane_displays.change(int(ld.group(1)), payload.get("device_id"), payload.get("name"), payload.get("invert"))
                    what = "changed"
                else:
                    d = core.lane_displays.approve(payload.get("code"), payload.get("device_id"), payload.get("name"))
                    what = "paired: %s on %s" % (d["hw_id"], d["device_id"])
            except DisplayError as exc:
                return self._send(404 if str(exc) == "no such display" else 400, {"error": str(exc)})
            log.info("Range Control from %s: lane display %s", self.client_address[0], what)
            return self._send(200, core.lane_displays.list())
        if path == "/api/v1/admin/match-users" and method == "GET":
            return self._send(200, {"users": core.matches.users()})
        if path == "/api/v1/admin/match-users" and method == "POST":
            name = payload.get("username")
            try:
                core.matches.set_user(name, payload.get("roles", payload.get("role")), payload.get("password") or None,
                                      new=payload.get("new") is True)
            except MatchError as exc:
                return self._send(400, {"error": str(exc)})
            if payload.get("password"):                # a new password ends their sessions; roles apply at once anyway
                admin.drop_user(name)
                core.coaching.end_all_of(name)
            elif not {"coach", "manager"} & set(core.matches.user(name)["roles"]):
                core.coaching.end_all_of(name)
            log.info("Range Control from %s: Match Control user %s set (%s)", self.client_address[0], name, core.matches.user(name)["role"])
            return self._send(200, {"users": core.matches.users()})
        mu = MATCH_USER_DELETE_RE.match(path)
        if mu and method == "POST":
            if not core.matches.remove_user(mu.group(1)):
                raise NotFound("no such user")
            admin.drop_user(mu.group(1))
            core.coaching.end_all_of(mu.group(1))
            return self._send(200, {"users": core.matches.users()})
        if path == "/api/v1/admin/updates" and method == "GET":
            return self._send(200, {"current": __version__, **self.server.updates.status()})
        if path == "/api/v1/admin/updates/check" and method == "POST":
            try:
                return self._send(200, {"current": __version__, **self.server.updates.check(__version__)})
            except ReleaseError as exc:
                return self._send(502, {"error": str(exc)})
        if path == "/api/v1/admin/updates/install" and method == "POST":
            try:
                meta = self.server.updates.install(str(payload.get("version", "")))
            except ReleaseError as exc:
                return self._send(400, {"error": str(exc)})
            log.warning("Range Control from %s: server update to %s requested", self.client_address[0], meta["version"])
            return self._send(202, meta)
        if path == "/api/v1/admin/display-firmware/github" and method == "POST":
            store = self.server.display_firmware
            try:
                res = fetch_display_firmware(self.server.updates.gh, lambda sha: store.get(sha) is not None,
                                             lambda data: store.add(data, uploaded_by="GitHub"), self.server.updates.signers)
            except ReleaseError as exc:
                return self._send(502, {"error": str(exc)})
            log.info("Range Control from %s: FeT Display firmware from GitHub: %s", self.client_address[0], res["message"])
            return self._send(200, res)
        if path == "/api/v1/admin/esp32-firmware/github" and method == "POST":
            store = self.server.esp32_firmware
            try:
                res = fetch_esp32_firmware(self.server.updates.gh, store.has_full, lambda data: store.add(data, uploaded_by="GitHub"),
                                           self.server.updates.signers)
            except ReleaseError as exc:
                return self._send(502, {"error": str(exc)})
            log.info("Range Control from %s: ESP32 firmware from GitHub: %s", self.client_address[0], res["message"])
            return self._send(200, res)
        if path == "/api/v1/admin/target-firmware/github" and method == "POST":
            store = self.server.target_firmware
            try:
                res = fetch_target_firmware(self.server.updates.gh, lambda sha: store.get(sha) is not None,
                                            lambda data: store.add(data, uploaded_by="GitHub"), self.server.updates.signers)
            except ReleaseError as exc:
                return self._send(502, {"error": str(exc)})
            log.info("Range Control from %s: FeT target firmware from GitHub: %s", self.client_address[0], res["message"])
            return self._send(200, res)
        if path == "/api/v1/admin/firmware/github" and method == "POST":
            store = self.server.firmware
            try:
                res = fetch_firmware(self.server.updates.gh, lambda sha: store.get(sha) is not None,
                                     lambda data: store.add(data, uploaded_by="GitHub"), self.server.updates.signers)
            except (ReleaseError, BadImage) as exc:
                return self._send(502, {"error": str(exc)})
            log.info("Range Control from %s: FeT Bridge firmware from GitHub: %s", self.client_address[0], res["message"])
            return self._send(200, res)
        fd = ADMIN_FW_DELETE_RE.match(path)
        if fd and method == "POST":
            if not self.server.firmware.delete(fd.group(1)):
                raise NotFound("no such firmware image")
            log.info("Range Control from %s: deleted firmware %s", self.client_address[0], fd.group(1)[:12])
            return self._send(200, {"ok": True})
        m = ADMIN_TARGET_RE.match(path)
        if m and method == "POST":
            did, what = m.groups()
            log.info("Range Control from %s: %s %s %s", self.client_address[0], what, did, payload if what in ("mode", "face", "athlete") else "")
            if what == "athlete":
                return self._staff_athlete(did, payload)
            if what == "sights":                      # the range master: sights on the lane's display (practice)
                return self._send(200, {"sights": core.set_sights(did, payload.get("action"), payload.get("cpr"))})
            if what == "mode":
                return self._send(200, core.set_mode(did, None, payload.get("mode"), payload.get("session"),
                                                     bool(payload.get("new_series")), payload.get("label"), admin=True))
            if what == "lane":                        # the target's lane (each used once); take: from the target that holds it
                try:
                    return self._send(200, core.set_lane(did, payload.get("lane"), payload.get("take") is True))
                except LaneTaken as exc:
                    return self._send(409, {"error": str(exc), "lane": exc.lane, "holder": exc.holder, "holder_name": exc.name})
            if what == "face":                        # the mask and faceplate on the target were swapped
                return self._send(200, core.set_face(did, payload.get("face")))
            if what == "command":                     # restart, setup portal, allowlisted serial lines: Range Control only
                if payload.get("type") == "factory_reset":
                    fw = core.firmware_info(did)["bridge_fw"]
                    if (version_tuple(fw) or (0, 0, 0)) < FACTORY_RESET_MIN:
                        raise BadRequest(f"{did} runs FeT Bridge {fw or '?'}; factory reset needs 0.2.2 or newer "
                                         "(or use its setup portal: Forget settings)")
                    log.warning("Range Control from %s: FACTORY RESET of %s", self.client_address[0], did)
                return self._send(200, {"id": core.enqueue_command(did, payload.get("type"), payload.get("line"))})
            if what == "target-update":               # an ESP32 target: signed "update" (fetches the image from here)
                store = self.server.esp32_firmware
                image = store.best() if payload.get("sha256") == "best" else store.get(payload.get("sha256"))
                if image is None:
                    raise NotFound("no ESP32 firmware image on this Pi" if payload.get("sha256") == "best" else "no such firmware image")
                cid = core.target_update(did, image)
                log.warning("Range Control from %s: %s update to FeT target ESP32 %s", self.client_address[0], did, image["version"])
                return self._send(200, {"command_id": cid, "version": image["version"]})
            if what == "target-command":              # FeT target firmware: signed get/set/paper/status
                cid = core.target_command(did, payload.get("verb"), payload.get("settings"))
                log.info("Range Control from %s: %s %s %s", self.client_address[0], did, payload.get("verb"), payload.get("settings") or "")
                return self._send(200, {"command_id": cid})
            if what == "firmware":
                if payload.get("sha256") == "best":       # the newest image built for this target's flash size that fits
                    image, why = best_for(core.firmware_info(did), self.server.firmware.list())
                    if image is None:
                        raise BadRequest(f"{did}: {why}")
                else:
                    image = self.server.firmware.get(payload.get("sha256"))
                if image is None:
                    raise NotFound("no such firmware image")
                return self._send(200, {"command_id": core.queue_firmware(did, image)})
            if what == "remove":
                core.remove_target(did)
            else:
                core.set_banned(did, what == "ban")
            return self._send(200, {"ok": True})
        self._send(404, {"error": "not found"})

    def _dispatch(self, fn):
        try:
            fn()
        except _TooLarge:
            self._send(413, {"error": "body too large"})
        except BadRequest as exc:
            self._send(400, {"error": str(exc)})
        except NotFound as exc:
            self._send(404, {"error": str(exc)})
        except Forbidden as exc:
            self._send(403, {"error": str(exc)})
        except sqlite3.Error:
            # Nothing was committed, so nothing is acknowledged; the target will retry.
            log.exception("database error")
            self._send(500, {"error": "database error"})
        except Exception:
            log.exception("unhandled error")
            self._send(500, {"error": "internal error"})

    # -- routes --
    def do_GET(self):
        self._dispatch(self._get)

    def do_POST(self):
        self._dispatch(self._post)

    def _page(self):
        try:
            with open(os.path.join(WEB_DIR, "dashboard.html"), "rb") as fh:
                body = fh.read()
        except OSError:
            return self._send(404, {"error": "dashboard not installed"})
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _stream(self):
        """Server-sent events: a tiny 'something changed' hint; the page re-reads what it shows."""
        hub = self.server.core.hub
        q = hub.subscribe()
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while not self.server.stopping:
                try:
                    msg = q.get(timeout=min(15, self.server.stream_keepalive_s))
                    self.wfile.write(b"data: " + json.dumps(msg).encode() + b"\n\n")
                except queue.Empty:
                    self.wfile.write(b": keep-alive\n\n")
                self.wfile.flush()
        except OSError:
            pass                      # the browser went away
        finally:
            hub.unsubscribe(q)

    def _get(self):
        url = urlparse(self.path)
        core: Core = self.server.core
        q = parse_qs(url.query)
        if url.path in ("/signin/deeptens/start", "/signin/deeptens/callback"):
            return self._dt_signin(url.path, q)
        if url.path in ("/", "/index.html") or DISPLAY_PAGE_RE.match(url.path):
            return self._page()
        if url.path == "/api/v1/session" or url.path.startswith("/api/v1/session/"):
            return self._session(url.path, "GET")
        if url.path.startswith("/api/v1/admin/"):
            return self._admin(url.path, "GET")
        if url.path.startswith("/api/v1/match/"):
            return self._match(url.path, "GET")
        if url.path.startswith("/api/v1/coach/"):
            return self._coach(url.path, "GET")
        dm = DEVICE_FW_RE.match(url.path)
        if dm:
            return self._device_firmware(dm.group(1))
        if url.path == "/api/v1/stream":
            return self._stream()
        if url.path == "/api/v1/display/view":         # a lane display (CYD): its target's view, long poll with ?rev=&wait=
            try:
                wait = float(q.get("wait", ["0"])[0])
            except ValueError:
                raise BadRequest("wait: seconds")
            ld = core.lane_displays
            return self._lane_display(lambda: ld.wait_view(self._bearer(), q.get("rev", [None])[0], wait,
                                                           fw=self.headers.get("X-FET-Display-FW"), ip=self.client_address[0],
                                                           rssi=self.headers.get("X-FET-Display-RSSI"),
                                                           panel=self.headers.get("X-FET-Display-Panel"), stopping=lambda: self.server.stopping,
                                                           ota=self.headers.get("X-FET-Display-OTA")))
        if url.path == "/api/v1/display/firmware":     # the update Range Control asked this display to install
            try:
                app = core.lane_displays.firmware(self._bearer())
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(len(app)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                for i in range(0, len(app), DEVICE_FW_CHUNK):   # in pieces, as firmware to targets: a weak link is slow
                    self.wfile.write(app[i:i + DEVICE_FW_CHUNK])
                return
            except NotAssigned as exc:
                return self._send(401, {"error": "not assigned", "pairing": exc.pairing})
            except DisplayError as exc:
                return self._send(404, {"error": str(exc)})
        if url.path == "/api/v1/faces":                # public: the target faces (fetcore/faces.py)
            return self._send(200, {"faces": [F.view(f) for f in F.FACES.values()], "default": F.DEFAULT_FACE})
        if url.path == "/api/v1/rulebooks":            # public: the rulebooks, their local copies and the publishers' pages
            return self._send(200, {"docs": self.server.rulebooks.status(), "repositories": [{"name": n, "url": u} for n, u in REPOSITORIES]})
        rf = RULEBOOK_FILE_RE.match(url.path)
        if rf:
            return self._rulebook_file(rf.group(1))
        if url.path in FONT_FILES:                      # the typefaces (SIL OFL 1.1, NOTICE): no internet needed
            try:
                with open(os.path.join(WEB_DIR, "fonts", url.path.rsplit("/", 1)[1]), "rb") as fh:
                    data = fh.read()
            except OSError:
                return self._send(404, {"error": "not installed"})
            self.send_response(200)
            for k, v in (("Content-Type", "font/woff2"), ("Content-Length", str(len(data))),
                         ("Cache-Control", "public, max-age=604800"), ("X-Content-Type-Options", "nosniff")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)
            return
        if url.path == "/qrcode.js":                   # the QR code generator for the lanes' sign-in codes (MIT, NOTICE)
            try:
                with open(os.path.join(WEB_DIR, "qrcode.js"), "rb") as fh:
                    data = fh.read()
            except OSError:
                return self._send(404, {"error": "not installed"})
            self.send_response(200)
            for k, v in (("Content-Type", "text/javascript; charset=utf-8"), ("Content-Length", str(len(data))),
                         ("Cache-Control", "public, max-age=86400"), ("X-Content-Type-Options", "nosniff")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)
            return
        if url.path in ("/deeptens-flower.png", "/deeptens-flower-dark.png"):   # deepTENS's icon, downloaded once linked (never shipped here)
            data = self.server.deeptens.mark(dark=url.path.endswith("-dark.png")) if self.server.deeptens is not None else None
            if data is None:
                return self._send(404, {"error": "not downloaded"})
            self.send_response(200)
            for k, v in (("Content-Type", "image/png"), ("Content-Length", str(len(data))), ("Cache-Control", "public, max-age=86400"),
                         ("X-Content-Type-Options", "nosniff"), ("Content-Security-Policy", "default-src 'none'")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)
            return
        if url.path == "/api/v1/deeptens":             # public: only whether this Pi is linked and reaching deepTENS (the icon)
            st = self.server.deeptens.status() if self.server.deeptens is not None else {"linked": False, "connected": False, "roster_ok": False}
            return self._send(200, {"linked": st["linked"], "connected": st["connected"], "roster_ok": st["roster_ok"]})
        if url.path == "/api/v1/health":
            return self._send(200, {"ok": True, "version": __version__, "time": iso(core.now_ms()),
                                    "event_conflicts": core.conflict_count(), "activity": core.activity()})
        if url.path == "/api/v1/board":                # public scoreboard (read only, like the target pages)
            try:
                ids = [int(x) for x in q.get("m", [""])[0].split(",") if x.strip()]
                cids = [int(x) for x in q.get("c", [""])[0].split(",") if x.strip()]
            except ValueError:
                raise BadRequest("m and c must be numbers, e.g. m=3,4 or c=2")
            comps = []
            for cid in cids[:20]:
                try:
                    comps.append(core.results.get(f"c{cid}"))     # deleted results are not shown
                except MatchError:
                    continue
            return self._send(200, {"matches": core.matches.board(ids) if ids or not cids else [], "competitions": comps,
                                    "server_time_ms": core.now_ms()})
        dp = DISPLAY_RE.match(url.path)
        if dp:                                         # public: what a TV display shows now (read only)
            try:
                return self._send(200, dict(core.displays.show(dp.group(1)), version=__version__))
            except MatchError as exc:
                raise NotFound(str(exc))
        if url.path == "/api/v1/competitions":         # public: the competition list (TV set-up)
            return self._send(200, {"competitions": [x for x in core.competitions.list() if not x["results_hidden"]]})
        if url.path == "/api/v1/results":              # public: everything on the Results page
            return self._send(200, {"results": core.results.listing()})
        rm = RESULTS_RE.match(url.path)
        if rm:
            try:
                res = core.results.get(rm.group(1), with_shots=q.get("shots", ["0"])[0] == "1")
            except MatchError as exc:
                raise NotFound(str(exc))
            if not rm.group(2):
                return self._send(200, res)
            return self._send_csv(results_csv(res, teams=rm.group(2) == "-teams.csv"),
                                  f"results-{res['key']}{'-teams' if rm.group(2) == '-teams.csv' else ''}.csv")
        if url.path == "/api/v1/targets":
            return self._send(200, {"targets": core.list_targets(q.get("client_id", [None])[0])})
        m = TARGET_RE.match(url.path)
        if m and m.group(2) == "shots":
            try:
                since = int(q.get("since_id", ["0"])[0])
                limit = int(q.get("limit", ["200"])[0])
                seg = int(q["segment_id"][0]) if "segment_id" in q else None
            except ValueError:
                raise BadRequest("since_id, limit and segment_id must be integers")
            return self._send(200, {"shots": core.list_shots(m.group(1), since, limit, seg)})
        sm = SERIES_RE.match(url.path)
        if sm and sm.group(2):
            try:
                after = int(q.get("after", ["0"])[0])
            except ValueError:
                raise BadRequest("after must be an integer")
            return self._send(200, core.sight_suggestion(int(sm.group(1)), after))
        if sm:
            try:
                bull = int(q["bull"][0]) if "bull" in q else None
                upto = int(q["upto"][0]) if "upto" in q else None
            except ValueError:
                raise BadRequest("bull and upto must be integers")
            return self._send(200, core.series_view(int(sm.group(1)), q.get("stream", ["scored"])[0], bull, upto))
        if m and m.group(2) == "series":
            try:
                limit = int(q.get("limit", ["50"])[0])
            except ValueError:
                raise BadRequest("limit must be an integer")
            return self._send(200, {"series": core.list_series(m.group(1), limit)})
        if m and m.group(2) == "segments":
            try:
                limit = int(q.get("limit", ["50"])[0])
            except ValueError:
                raise BadRequest("limit must be an integer")
            return self._send(200, {"segments": core.list_segments(m.group(1), limit)})
        self._send(404, {"error": "not found"})

    def _staff_athlete(self, did: str, payload: dict):
        """Range staff sign one of the range's athletes in at a target ({"athlete_id"}), or sign the target's athlete
        out ({"athlete_id": null}), in a match too."""
        core: Core = self.server.core
        try:
            aid = payload.get("athlete_id")
            if aid is None:
                return self._send(200, {"ended": core.athletes.sign_out(did, "staff", staff=True)})
            if not isinstance(aid, int) or isinstance(aid, bool):
                raise SigninError("athlete_id: a number, or null to sign out")
            return self._send(200, {"athlete": core.athletes.staff_sign_in(did, aid)})
        except SigninError as exc:
            return self._send(400, {"error": str(exc)})

    def _post(self):
        url = urlparse(self.path)
        core: Core = self.server.core
        ip = self.client_address[0]
        if url.path == "/api/v1/session" or url.path.startswith("/api/v1/session/"):
            return self._session(url.path, "POST")
        if url.path.startswith("/api/v1/admin/"):
            return self._admin(url.path, "POST")
        if url.path.startswith("/api/v1/match/"):
            return self._match(url.path, "POST")
        if url.path.startswith("/api/v1/coach/"):
            return self._coach(url.path, "POST")
        if url.path == "/api/v1/display/pair":         # a lane display asks for a code to show (no login: Range Control types it)
            payload = self._read_json()
            if not isinstance(payload, dict):
                raise BadRequest("body must be an object")
            return self._lane_display(lambda: core.lane_displays.pair(payload.get("hw_id"), payload.get("fw")))
        if url.path == "/api/v1/display/action":       # a lane display's button (its token)
            payload = self._read_json()
            return self._lane_display(lambda: core.lane_displays.act(self._bearer(), payload, ip=self.client_address[0],
                                                                                 rssi=self.headers.get("X-FET-Display-RSSI"),
                                                                                 panel=self.headers.get("X-FET-Display-Panel")))
        if url.path == "/api/v1/signin/offline":
            if not self._admin_request_ok():
                self.rfile.read(min(int(self.headers.get("Content-Length", "0") or 0), MAX_BODY))
                return self._send(403, {"error": "sign-in requests must come from the FeT Monitor page"})
            return self._signin_offline()
        if url.path in ("/api/v1/events", "/api/v1/heartbeat"):
            if not self._device_auth():
                self.rfile.read(min(int(self.headers.get("Content-Length", "0") or 0), MAX_BODY))
                return self._send(401, {"error": "bad token"})
            payload = self._read_json()
            if url.path.endswith("/events"):
                return self._send(200, core.handle_events(payload, ip))
            return self._send(200, core.handle_heartbeat(payload, ip))
        m = TARGET_RE.match(url.path)
        if m and m.group(2) == "claim/cancel":             # the lane's screen: "Not you? Cancel" a poster's claim waiting there
            return self._send(200 if core.athletes.cancel_claim(m.group(1)) else 404, {})
        if m and m.group(2) in ("signin", "signout"):         # the lane's screen (P2): athlete number + PIN, or sign out
            payload = self._read_json()
            if not isinstance(payload, dict):
                raise BadRequest("body must be an object")
            try:
                if m.group(2) == "signin":
                    return self._send(200, {"athlete": core.athletes.pin_sign_in(m.group(1), payload.get("number"), payload.get("pin"))})
                return self._send(200, {"ended": core.athletes.sign_out(m.group(1))})
            except SigninError as exc:
                return self._send(400, {"error": str(exc)})
        if m and m.group(2) in ("coach", "coach/end"):    # the lane's holder answers a coach, or ends the connection
            payload = self._read_json()
            if not isinstance(payload, dict):
                raise BadRequest("body must be an object")
            did, cid = m.group(1), payload.get("client_id")
            if m.group(2) == "coach/end":
                return self._send(200, {"ended": core.coaching.dismiss(did, cid)})
            return self._send(200, core.coaching.answer(did, cid, payload.get("id"), payload.get("accept") is True))
        if m and m.group(2) in ("control", "control/release", "mode", "settings", "start-record", "back-to-sighters"):
            payload = self._read_json()
            if not isinstance(payload, dict):
                raise BadRequest("body must be an object")
            did, what = m.group(1), m.group(2)
            if what in ("start-record", "back-to-sighters"):   # NRA-style stage: the shooter (holding the lane) switches
                try:
                    act = core.shooter_start_record if what == "start-record" else core.shooter_back_to_sighters
                    return self._send(200, {"match": act(did, payload.get("client_id"))})
                except MatchError as exc:
                    return self._send(400, {"error": str(exc)})
            if what == "control":
                res = core.acquire_control(did, payload.get("client_id"), payload.get("name"), bool(payload.get("takeover")))
                return self._send(200 if res["granted"] else 409, res)
            if what == "control/release":
                return self._send(200, {"released": core.release_control(did, payload.get("client_id"))})
            if what == "settings":
                return self._send(200, core.set_settings(did, payload.get("client_id"),
                                                         **{k: payload.get(k) for k in core.SETTING_KEYS}))
            return self._send(200, core.set_mode(did, payload.get("client_id"), payload.get("mode"),
                                                 payload.get("shooter"), bool(payload.get("new_series")), payload.get("label")))
        self._send(404, {"error": "not found"})


def results_csv(res: dict, teams: bool = False) -> str:
    """Results as CSV: one row per competitor (or team), every class, in place order. Values are plain numbers."""
    import csv
    import io
    out = io.StringIO()
    w = csv.writer(out)
    dec = res["scoring"] == "decimal"
    num = (lambda v: f"{v:.1f}") if dec else (lambda v: f"{v:.0f}")

    def txt(v):                                      # a cell a spreadsheet would run as a formula is kept as text
        v = "" if v is None else str(v)
        return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v
    xs = "Inner tens" if dec else "X"
    if teams:
        w.writerow(["Competition", "Class", "Place", "Team", "Total", xs, "Counting members", "All members", "Note"])
        for cl in res["classes"]:
            for t in cl["teams"]:
                w.writerow([txt(res["name"]), txt(cl["name"]), t["place"] or "", txt(t["name"]), num(t["total"]) if t["total"] is not None else "",
                            t.get("x", ""), txt("; ".join(t["counting"])), txt("; ".join(t["members"])), t.get("reason", "")])
        return out.getvalue()
    n = max(1, -(-res["record_shots"] // 10))
    w.writerow(["Competition", "Class", "Place", "Family name", "Given name", "Team", "Relay", "Lane", "Total", xs, "Shots"]
               + [f"Series {i + 1}" for i in range(n)] + ["Tie", "Penalties"])
    for cl in res["classes"]:
        for e in cl["individuals"]:
            dq = e.get("dq")
            pens = "; ".join(f"−{p['points']} {p['rule']}" for p in e.get("penalties") or [])
            if dq:
                pens = "; ".join(x for x in (f"DQ {dq['rule']}", pens) if x)
            w.writerow([txt(res["name"]), txt(cl["name"]), e["place"] if e["place"] is not None else "", txt(e["family"]), txt(e["given"]), txt(e["team"]),
                        e["relay"] or "", e["lane"] or "", "DQ" if dq else num(e["total"]), "" if dq else e["x"], "" if dq else e["shots"]]
                       + ["" if dq else (num(e["series"][i]) if i < len(e["series"]) else "") for i in range(n)]
                       + ["tied" if e["tied"] else "", txt(pens)])
    return out.getvalue()


class _TooLarge(Exception):
    pass


class FetHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 256      # the default of 5 drops connections when many targets (up to 100) call in at once

    def __init__(self, addr, core: Core, token: str, admin: Admin = None, firmware: FirmwareStore = None, updates: Updates = None,
                 rulebooks: RulebookFiles = None, appliance: Appliance = None, flash: FlashStation = None,
                 target_firmware: TargetFirmwareStore = None, esp32_firmware: Esp32FirmwareStore = None, deeptens: DeepTens = None,
                 display_firmware: DisplayFirmwareStore = None):
        super().__init__(addr, Handler)
        self.device_port = self.server_address[1]    # the port targets report to (__main__: the main one, from any port)
        self.deeptens = deeptens                      # the link to deepTENS (None: not available, e.g. tests)
        if deeptens is not None and admin is not None:
            admin.dt_ok = deeptens.still_has          # sessions made through deepTENS last while the roster gives the role
        self.esp32_firmware = esp32_firmware if esp32_firmware is not None else Esp32FirmwareStore(None)
        self.display_firmware = display_firmware if display_firmware is not None else (
            flash.display_images if flash is not None and flash.display_images is not None else DisplayFirmwareStore(None))
        core.lane_displays.images = self.display_firmware       # what a CYD can be updated to over WiFi
        self.target_firmware = target_firmware if target_firmware is not None else (
            flash.target_images if flash is not None and flash.target_images is not None else TargetFirmwareStore(None))
        self.flash = flash if flash is not None else FlashStation(firmware if firmware is not None else FirmwareStore(None), None)
        self.appliance = appliance if appliance is not None else Appliance(None)
        self.rulebooks = rulebooks if rulebooks is not None else RulebookFiles(None)
        self.core = core
        self.token = token
        self.firmware = firmware if firmware is not None else FirmwareStore(None)
        self.updates = updates if updates is not None else Updates(None)
        self.admin = admin if admin is not None else Admin(None)     # no data dir: no password, Range Control refuses
        self.admin.users = core.matches.user
        self.stopping = False
        self.stream_keepalive_s = 15

    def shutdown(self):
        self.stopping = True
        super().shutdown()

    def handle_error(self, request, client_address):
        """A client that disconnects mid-request is normal (closed browser tab, WiFi drop): one quiet line, no stack trace.
        Anything else is a real bug and keeps its full traceback."""
        import sys
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, TimeoutError)):
            logging.getLogger("fetserver").debug("client %s dropped the connection: %s", client_address[0], exc)
            return
        super().handle_error(request, client_address)


def make_server(core: Core, token: str, host: str = "0.0.0.0", port: int = 8080, admin: Admin = None,
                firmware: FirmwareStore = None, updates: Updates = None, rulebooks: RulebookFiles = None,
                appliance: Appliance = None, flash: FlashStation = None, target_firmware: TargetFirmwareStore = None,
                esp32_firmware: Esp32FirmwareStore = None, deeptens: DeepTens = None, display_firmware: DisplayFirmwareStore = None) -> FetHTTPServer:
    return FetHTTPServer((host, port), core, token, admin, firmware, updates, rulebooks, appliance, flash, target_firmware,
                         esp32_firmware, deeptens, display_firmware)
