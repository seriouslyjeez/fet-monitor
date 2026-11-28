"""FeT TV's settings: checked here (pure, no system calls).

A FeT TV is a Raspberry Pi (Zero 2 W, 3, 4 or 5) on a plain HDMI TV that shows one of FeT Monitor's TV displays
(Range Control -> TV displays: http://<Monitor>/<code>). Its settings:
  country, timezone   WiFi rules; the clock on the screen
  network             cable or the club WiFi, address automatic (a TV needs no fixed address)
  monitor             the FeT Monitor's address: an IPv4 address or a name, and a port (8080 unless typed: every
                      Monitor answers there)
  code                the TV display's 5-character address
  screen              the picture: 1080p or 720p forced (a TV that is off when the Pi starts tells it no size), or
                      "auto" (follow the TV)
A pasted address of a TV display (http://192.168.1.20:8080/ABCDE) fills in the Monitor and the code at once.
Nothing here is secret except the WiFi password, which is never stored in the settings file (NetworkManager keeps it).
"""
from __future__ import annotations

import ipaddress
import re
from typing import List, Optional, Tuple
from urllib.parse import urlsplit

from fetsetup.config import COUNTRY_RE, SetupError, ssid_ok, wpa_psk_ok

CODE_RE = re.compile(r"^[A-Za-z0-9]{5}$")          # fetserver/displays.py: CODE_RE
NAME_RE = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
DEFAULT_PORT = 8080
SCREENS = {"1080p": "1920x1080@60", "720p": "1280x720@60", "auto": None}
MODES = ("cable", "wifi")


def parse_monitor(text: str) -> Tuple[str, int, Optional[str]]:
    """(host, port, code or None) from what was typed: "192.168.1.20", "192.168.1.20:8080", "range-pi", or a whole
    TV display address "http://192.168.1.20:8080/ABCDE" (its code comes with it). SetupError if it is none of these."""
    t = (text or "").strip()
    if not t:
        raise SetupError("the FeT Monitor's address: as Range Control shows it, e.g. 192.168.1.20")
    if "://" not in t:
        t = "http://" + t
    try:
        u = urlsplit(t)
        port = u.port
    except ValueError:
        raise SetupError("the FeT Monitor's address: a port is a number, e.g. 192.168.1.20:8080")
    if u.scheme not in ("http",):
        raise SetupError("the FeT Monitor's address starts with http:// (or just type its number)")
    host = (u.hostname or "").lower()
    if u.username or u.password or u.query or u.fragment:
        raise SetupError("the FeT Monitor's address: just its number and port, e.g. 192.168.1.20:8080")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
        if not NAME_RE.match(host) or host.replace(".", "").isdigit():
            raise SetupError("the FeT Monitor's address: an address like 192.168.1.20 (as Range Control shows it)")
    if ip is not None and (ip.version != 4 or ip.is_unspecified or ip.is_multicast or ip.is_loopback):
        raise SetupError(f"the FeT Monitor's address: {host} is not an address on the club network")
    path = u.path.strip("/")
    code = None
    if path:
        if not CODE_RE.match(path):
            raise SetupError("that address is not a TV display's: it ends in a 5-character code, e.g. /K7M2Q")
        code = path.upper()
    if port is not None and not 1 <= port <= 65535:
        raise SetupError("the FeT Monitor's address: the port is 1 to 65535")
    return host, port or DEFAULT_PORT, code


def norm_code(code) -> str:
    c = code.strip() if isinstance(code, str) else ""
    if not CODE_RE.match(c):
        raise SetupError("the TV display's code: 5 letters or digits (Range Control -> TV displays)")
    return c.upper()


def display_url(s: dict) -> str:
    return f"http://{s['monitor']['host']}:{s['monitor']['port']}/{s['code']}"


def probe_url(s: dict) -> str:
    """What the TV asks the Monitor: the display's data (public, read only; 404 when there is no such display)."""
    return f"http://{s['monitor']['host']}:{s['monitor']['port']}/api/v1/displays/{s['code']}"


def check(raw: dict, countries: List[str], zones: List[str]) -> dict:
    """Clean settings from the setup page, or SetupError naming the first thing to fix. The WiFi password stays in
    the result (to test and save the network) but is never written to the settings file (public())."""
    if not isinstance(raw, dict):
        raise SetupError("the settings are missing")
    s = lambda k: raw.get(k) if isinstance(raw.get(k), str) else ""
    if not COUNTRY_RE.match(s("country")) or s("country") not in countries:
        raise SetupError("choose the country (it sets the WiFi channels allowed there)")
    if s("timezone") not in zones:
        raise SetupError("choose the time zone (the clock on the screen)")
    out = {"country": s("country"), "timezone": s("timezone")}
    clock = raw.get("clock_ms")
    if clock is not None and (not isinstance(clock, int) or isinstance(clock, bool) or not 1_700_000_000_000 <= clock <= 4_102_444_800_000):
        raise SetupError("the clock from this device is not a usable time")
    out["clock_ms"] = clock
    n = raw.get("network")
    if not isinstance(n, dict) or n.get("mode") not in MODES:
        raise SetupError("choose how the TV connects: cable or the club WiFi")
    if n["mode"] == "wifi":
        ssid, psk = n.get("ssid") if isinstance(n.get("ssid"), str) else "", n.get("psk") if isinstance(n.get("psk"), str) else ""
        if not ssid_ok(ssid):
            raise SetupError("club WiFi: choose the network")
        if not wpa_psk_ok(psk):
            raise SetupError("club WiFi password: 8 to 63 characters (a WPA2 network)")
        out["network"] = {"mode": "wifi", "ssid": ssid, "psk": psk, "address": "dhcp"}
    else:
        out["network"] = {"mode": "cable", "address": "dhcp"}
    host, port, code = parse_monitor(s("monitor"))
    typed = s("code").strip()
    if code and typed and typed.upper() != code:
        raise SetupError(f"the address ends in the code {code} but the code typed is {typed.upper()}: use one")
    out["monitor"] = {"host": host, "port": port}
    out["code"] = code or norm_code(typed)
    if raw.get("screen", "1080p") not in SCREENS:
        raise SetupError("the picture: 1080p, 720p or follow the TV")
    out["screen"] = raw.get("screen", "1080p")
    return out


def public(cfg: dict) -> dict:
    """The settings as kept in the settings file and shown on the page: without the WiFi password."""
    out = {k: cfg[k] for k in ("country", "timezone", "monitor", "code", "screen") if k in cfg}
    n = cfg.get("network") or {}
    out["network"] = {k: v for k, v in n.items() if k != "psk"}
    return out


def loaded(d) -> Optional[dict]:
    """Settings read back from the file, if they are complete and sane (a damaged file: None, the setup opens)."""
    try:
        if not isinstance(d, dict):
            return None
        host, port, _ = parse_monitor(f"{d['monitor']['host']}:{int(d['monitor']['port'])}")
        n = d["network"]
        if n.get("mode") not in MODES or (n["mode"] == "wifi" and not ssid_ok(n.get("ssid") or "")):
            return None
        screen = d.get("screen", "1080p")
        if screen not in SCREENS:
            return None
        return {"country": str(d.get("country") or ""), "timezone": str(d.get("timezone") or ""),
                "network": {k: n[k] for k in ("mode", "ssid", "address") if k in n},
                "monitor": {"host": host, "port": port}, "code": norm_code(d["code"]), "screen": screen}
    except (KeyError, TypeError, ValueError, SetupError):
        return None


VIDEO_RE = re.compile(r"^video=HDMI-A-1:")


def cmdline_with(cmdline: str, screen: str) -> str:
    """/boot/firmware/cmdline.txt (one line) with the picture set: video=HDMI-A-1:<mode>D (D: the output is on even
    when the TV tells the Pi nothing at start), or no video= for "auto"; and consoleblank=0 (the screen never blanks)."""
    words = [w for w in cmdline.split() if not VIDEO_RE.match(w) and not w.startswith("consoleblank=")]
    mode = SCREENS[screen]
    if mode:
        words.append(f"video=HDMI-A-1:{mode}D")
    words.append("consoleblank=0")
    return " ".join(words) + "\n"
