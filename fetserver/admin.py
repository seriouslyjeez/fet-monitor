"""Range Control authentication: one password, set on the Pi, and short-lived login sessions.

* The password is set with `python3 -m fetserver set-password` (needs a shell on the Pi), so nobody on the LAN can
  claim it first. It is stored as a salted scrypt hash in <data-dir>/admin_password (mode 0600); the file is read on
  every login, so changing it needs no restart and ends every session.
* The LAN is plain HTTP: the password and the session cookie can be sniffed there. Sessions are therefore short
  (ADMIN_IDLE_S idle, ADMIN_MAX_S at most), live only in memory (a restart logs everyone out), and the cookie is
  HttpOnly, SameSite=Strict and sent only to /api/v1/admin.
* Failed logins are limited per address (FAIL_LIMIT within FAIL_WINDOW_S locks that address for LOCK_S).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path
from typing import Callable, Dict, Optional

PASSWORD_FILE = "admin_password"
MIN_PASSWORD = 8
ADMIN_IDLE_S = 2 * 3600
ADMIN_MAX_S = 12 * 3600
FAIL_LIMIT = 5
FAIL_WINDOW_S = 600
LOCK_S = 600
# One sign-in for every staff screen (user 2026-12-26): one cookie, and the person's roles say what it opens.
COOKIE = "fet_staff"
COOKIE_PATH = "/api/v1"
ROLES = ("director", "officer")          # Match Control: director (formats, matches, decisions) and range officer (clock)
USER_ROLES = ("manager",) + ROLES + ("coach",)   # a user may hold several: manager (Range Control, and Match Control
                                                  # as director), director, officer, coach (Coaching)
DT_ROLES = {"range_manager": "manager", "match_director": "director", "range_officer": "officer", "coach": "coach"}


def roles_of(stored) -> list:
    """A user's roles in USER_ROLES order, from how they are kept ("director,coach"); unknown ones are dropped."""
    have = set(str(stored or "").split(","))
    return [r for r in USER_ROLES if r in have]


def match_role(roles):
    """The role in Match Control: "director", "officer", or None (a coach only)."""
    if "manager" in roles:
        return "director"
    return next((r for r in ROLES if r in roles), None)
USERNAME_RE = __import__("re").compile(r"^[A-Za-z0-9._-]{2,32}$")
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1}   # ~16 MB and well under a second on a Raspberry Pi
PBKDF2_ITER = 310_000                     # fallback where Python lacks scrypt (built without OpenSSL 1.1+)


def _derive(password: str, rec: dict) -> bytes:
    salt = bytes.fromhex(rec["salt"])
    if rec["alg"] == "scrypt":
        return hashlib.scrypt(password.encode(), salt=salt, dklen=32, maxmem=64 * 1024 * 1024,
                              n=int(rec["n"]), r=int(rec["r"]), p=int(rec["p"]))
    if rec["alg"] == "pbkdf2-sha256":
        return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(rec["iter"]), dklen=32)
    raise ValueError("unknown algorithm")


def hash_password(password: str, salt: Optional[bytes] = None, alg: Optional[str] = None) -> dict:
    salt = salt or secrets.token_bytes(16)
    alg = alg or ("scrypt" if hasattr(hashlib, "scrypt") else "pbkdf2-sha256")
    rec = {"alg": "scrypt", **SCRYPT} if alg == "scrypt" else {"alg": "pbkdf2-sha256", "iter": PBKDF2_ITER}
    rec["salt"] = salt.hex()
    rec["hash"] = _derive(password, rec).hex()
    return rec


def verify_password(password: str, rec: dict) -> bool:
    if not isinstance(rec, dict):
        return False
    try:
        dk = _derive(password, rec)
    except (KeyError, ValueError, TypeError, AttributeError):
        return False
    return hmac.compare_digest(dk.hex(), str(rec.get("hash", "")))


def write_password(data_dir: Path, password: str) -> Path:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"the password must be at least {MIN_PASSWORD} characters")
    rec = hash_password(password)                # before touching any file
    path = Path(data_dir) / PASSWORD_FILE
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(rec, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    return path


def _photo(b64) -> Optional[bytes]:
    """A small JPEG sent as base64 (deepTENS, at sign-in), or None for anything else."""
    if not isinstance(b64, str) or len(b64) > 90_000:
        return None
    try:
        data = base64.b64decode(b64, validate=True)
    except ValueError:
        return None
    return data if data.startswith(b"\xff\xd8\xff") else None


class Admin:
    def __init__(self, data_dir: Optional[Path], now: Callable[[], float] = time.monotonic):
        self.path = Path(data_dir) / PASSWORD_FILE if data_dir is not None else None
        self.now = now
        self._lock = threading.Lock()
        self._sessions: Dict[str, dict] = {}     # sha256(token) -> {created, last, pw}
        self._fails: Dict[str, list] = {}        # address -> [failure times]
        self._locked: Dict[str, float] = {}      # address -> locked until

    def _record(self) -> Optional[dict]:
        if self.path is None:
            return None
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return None

    def password_set(self) -> bool:
        return self._record() is not None

    users: Optional[Callable] = None          # name -> {"roles", "pw"} (the server sets it: Matches.user)

    def login(self, password, addr: str):
        """The built-in "admin" account (the Range Control password): every role."""
        return self.sign_in("admin", password, addr)

    def _throttled(self, addr: str, now: float):
        with self._lock:
            until = self._locked.get(addr, 0)
            return int(until - now) + 1 if until > now else 0

    def _failed(self, addr: str, now: float) -> None:
        with self._lock:
            fails = [t for t in self._fails.get(addr, []) if t > now - FAIL_WINDOW_S] + [now]
            self._fails[addr] = fails
            if len(fails) >= FAIL_LIMIT:
                self._locked[addr] = now + LOCK_S
                self._fails.pop(addr, None)

    def sign_in(self, username, password, addr: str):
        """A local user, or "admin" with the Range Control password. Returns ("ok", token) | ("unset", None) |
        ("locked", seconds) | ("bad", None)."""
        now = self.now()
        wait = self._throttled(addr, now)
        if wait:
            return "locked", wait
        if not isinstance(username, str) or not isinstance(password, str):
            self._failed(addr, now)
            return "bad", None
        if username == "admin":
            rec, kind = self._record(), "admin"
            if rec is None:
                return "unset", None
        else:
            u = self.users(username) if self.users is not None and USERNAME_RE.match(username) else None
            rec, kind = (u["pw"] if u and u["roles"] else None), "local"
        if rec is None or not verify_password(password, rec):
            if rec is None:
                verify_password(password, hash_password("x" * MIN_PASSWORD))   # same work either way: no user probing
            self._failed(addr, now)
            return "bad", None
        with self._lock:
            self._fails.pop(addr, None)
            token = secrets.token_urlsafe(32)
            self._sessions[self._key(token)] = {"created": now, "last": now, "pw": rec.get("hash"), "kind": kind, "user": username}
            return "ok", token

    # Sign-in through deepTENS (P1 step 3; fetserver/deeptens.py): someone signed in there, or offline with their passcode
    # checked against the range's roster. The session holds their roles; each one lasts until a roster fetched after the
    # sign-in no longer gives it (dt_ok, set by the server: DeepTens.still_has).
    dt_ok: Optional[Callable] = None

    def dt_session(self, user: dict, roles, since_ms: int, how: str = "deepTENS") -> Optional[str]:
        """A new session for someone deepTENS (or the roster) vouches for; None when they have no role here."""
        roles = sorted(r for r in set(roles or ()) if r in DT_ROLES)
        if not roles:
            return None
        now = self.now()
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._sessions[self._key(token)] = {"created": now, "last": now, "kind": "dt", "uid": user.get("user_id"), "photo": _photo(user.get("photo")),
                                                "user": str(user.get("name") or user.get("email") or "?")[:60],
                                                "roles": roles, "since_ms": since_ms, "how": how}
        return token

    def who(self, token: Optional[str]) -> Optional[dict]:
        """{"user", "roles", "kind", "uid", "via"} for a valid session, with the roles held NOW; else None. Renews the
        idle timer."""
        if not token:
            return None
        now = self.now()
        with self._lock:
            self._expire(now)
            s = self._sessions.get(self._key(token))
            if s is None:
                return None
            s = dict(s)
        via = None
        if s["kind"] == "admin":
            rec = self._record()
            roles = set(USER_ROLES) if rec and rec.get("hash") == s["pw"] else set()
        elif s["kind"] == "local":
            u = self.users(s["user"]) if self.users is not None else None
            roles = set(u["roles"]) if u and u["pw"].get("hash") == s["pw"] else set()
        else:
            roles = {DT_ROLES[r] for r in s["roles"] if self.dt_ok is not None and self.dt_ok(s["uid"], r, s["since_ms"])}
            via = s["how"]
        if not roles:
            return None
        if "manager" in roles:                          # a Range Manager may also coach (user 2026-12-26)
            roles = roles | {"coach"}
        with self._lock:
            if self._key(token) in self._sessions:
                self._sessions[self._key(token)]["last"] = now
        return {"user": s["user"], "roles": roles, "kind": s["kind"], "uid": s.get("uid"), "via": via}

    def check(self, token: Optional[str]) -> bool:
        """May this session use Range Control?"""
        w = self.who(token)
        return bool(w) and "manager" in w["roles"]

    def match_session(self, token: Optional[str]) -> Optional[dict]:
        """{"user", "role"} in Match Control ("admin", "director" or "officer"), or None."""
        w = self.who(token)
        role = None if not w else "admin" if w["kind"] == "admin" else match_role(w["roles"])
        if role is None:
            return None
        return dict({"user": w["user"], "role": role}, **({"via": w["via"]} if w["via"] else {}))

    def coach_session(self, token: Optional[str]) -> Optional[str]:
        """Who this coach is to the lanes: the user name, or "dt:<deepTENS id>" (a parent's approval names that)."""
        w = self.who(token)
        if not w or "coach" not in w["roles"]:
            return None
        return "dt:%s" % w["uid"] if w["kind"] == "dt" else w["user"]

    def coach_name(self, token: Optional[str]) -> Optional[str]:
        """What to call the person signed in: the user name, or the name deepTENS gave."""
        with self._lock:
            s = self._sessions.get(self._key(token)) if token else None
            return s["user"] if s else None

    def photo(self, token: Optional[str]) -> Optional[bytes]:
        """The signed-in person's own photo (from deepTENS), for their avatar; None without a session or a photo."""
        if not self.who(token):
            return None
        with self._lock:
            s = self._sessions.get(self._key(token))
            return s.get("photo") if s else None

    def drop_user(self, username: str) -> None:
        """End every session of a local user (removed, or a new password)."""
        with self._lock:
            for k in [k for k, s in self._sessions.items() if s["kind"] == "local" and s["user"] == username]:
                del self._sessions[k]

    def _expire(self, now: float) -> None:
        for k in [k for k, s in self._sessions.items() if now - s["last"] > ADMIN_IDLE_S or now - s["created"] > ADMIN_MAX_S]:
            del self._sessions[k]

    @staticmethod
    def _key(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def logout(self, token: Optional[str]) -> None:
        if token:
            with self._lock:
                self._sessions.pop(self._key(token), None)
