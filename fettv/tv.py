"""FeT TV: what the TV shows and when, the setup, and asking the Monitor.

What the screen shows (the kiosk page asks for screen() every few seconds):
  starting    just started
  setup       the setup network is open: "join FeTTV-Setup-XXXX" with a WiFi QR code (and, if the last try failed, why)
  testing     the setup is trying the network and the Monitor (the setup network is gone for up to a minute)
  connecting  waiting for the network
  showing     the Monitor's TV display, full screen
  nomonitor   the network is up but the Monitor does not answer, or has no display with this code (why, and how to
              change the settings)
  restarting  the picture size changed: the Pi restarts once
The setup opens: with no settings (a new card); after three quick power cycles (each switched off within QUICK_S of
the start); or when no network comes up within BOOT_WAIT_S of the start. It is never opened while the TV runs (a
Monitor that is switched off is not a reason: the TV just waits for it).
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Optional

from fetsetup.config import SetupError
from fetsetup.system import ETH, SETUP_IP, WIFI, SystemError_

from . import settings as S
from .system import write_atomic

log = logging.getLogger("fettv")

BOOT_WAIT_S = 180                 # at a start: no network within this long -> the setup opens (as fetsetup)
AFTER_SETUP_WAIT_S = 90           # after the setup: the chosen network must come up within this long
PROBE_S = 15                      # showing: ask the Monitor this often
RETRY_S = 5                       # not showing yet: ask this often
MISSES = 2                        # showing: this many unanswered asks in a row before the status screen covers it
QUICK_S = 30                      # a start counts as "quick" when the Pi is switched off within this long
QUICK_STARTS = 3                  # this many quick starts in a row open the setup
PROBE_MAX = 8 << 20


def http_probe(url: str, timeout: float = 5.0) -> dict:
    """Ask the Monitor for the display: {"ok": True, "name", "version"} or {"ok": False, "kind", "why"} with kind
    nomonitor (no answer), nodisplay (no display with this code) or notmonitor (something else answered)."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "FeT-TV"})
    try:
        with opener.open(req, timeout=timeout) as r:
            data = json.loads(r.read(PROBE_MAX))
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(4096).decode("utf-8", "replace")
        except OSError:
            body = ""
        if exc.code == 404 and "no such display" in body:
            return {"ok": False, "kind": "nodisplay", "why": "the FeT Monitor has no TV display with this code"}
        return {"ok": False, "kind": "notmonitor", "why": f"something answers at this address, but not a FeT Monitor with TV displays (HTTP {exc.code})"}
    except (urllib.error.URLError, OSError, ValueError) as exc:
        if isinstance(exc, ValueError):
            return {"ok": False, "kind": "notmonitor", "why": "something answers at this address, but not a FeT Monitor"}
        return {"ok": False, "kind": "nomonitor", "why": "the FeT Monitor does not answer at this address"}
    if not isinstance(data, dict) or not isinstance(data.get("view"), dict):
        return {"ok": False, "kind": "notmonitor", "why": "something answers at this address, but not a FeT Monitor"}
    name, version = data["view"].get("name"), data.get("version")
    return {"ok": True, "name": name if isinstance(name, str) else None, "version": version if isinstance(version, str) else None}


class QuickStarts:
    """The count of quick starts in a row, on the card (written at the start and once more QUICK_S later). Counted
    once per start of the Pi (its boot id): the service restarting is not a power cycle."""
    def __init__(self, path: Path, boot_id: str):
        self.path, self.boot_id = Path(path), boot_id.strip() or "?"

    def _read(self):
        try:
            words = self.path.read_text().split()
            return max(0, min(int(words[0]), 99)), (words[1] if len(words) > 1 else "")
        except (OSError, ValueError, IndexError):
            return 0, ""

    def bump(self) -> int:
        n, boot = self._read()
        if boot == self.boot_id:
            return n                              # this start was counted already
        write_atomic(self.path, f"{n + 1} {self.boot_id}\n")
        return n + 1

    def clear(self) -> None:
        write_atomic(self.path, f"0 {self.boot_id}\n")


class TV:
    def __init__(self, system, probe: Callable[[str], dict] = http_probe, sleep: Callable[[float], None] = time.sleep,
                 background: bool = True, portal: Callable[[bool], None] = lambda on: None):
        """portal(True/False): start/stop the setup page on port 80 (app.py)."""
        self.sys, self.probe, self.sleep, self.background, self.portal = system, probe, sleep, background, portal
        self.lock = threading.Lock()
        self.settings = system.load_settings()
        self.setup_ssid = "FeTTV-Setup-" + system.serial_suffix()
        self.phase, self.reason, self.error = "starting", None, None
        self.networks, self.draft, self.why_setup = [], {}, None
        self.setup_done, self.stop = threading.Event(), threading.Event()
        self.epoch, self.name, self.misses, self.restart_needed = 0, None, 0, False
        self.monitor_version, self.fail_kind, self.ip = None, None, None

    def _set(self, phase: str, reason: Optional[str] = None) -> None:
        with self.lock:
            if phase == "showing" and self.phase != "showing":
                self.epoch += 1                  # the kiosk page (re)loads the Monitor's page
            self.phase, self.reason = phase, reason

    # ------------------------------------------------------------------------------------- the screen
    def address(self) -> Optional[str]:
        for ifname in (ETH, WIFI):
            got = self.sys.lease(ifname)
            if got:
                return got["ip"]
        return None

    def screen(self) -> dict:
        """What the kiosk page draws (local only: 127.0.0.1)."""
        with self.lock:
            s = self.settings
            out = {"phase": self.phase, "reason": self.reason, "epoch": self.epoch, "name": self.name, "ip": self.ip,
                   "setup": {"ssid": self.setup_ssid, "page": f"http://{SETUP_IP}/", "why": self.why_setup, "error": self.error},
                   "url": S.display_url(s) if s and self.phase in ("showing", "nomonitor") else None,
                   "monitor": f"{s['monitor']['host']}:{s['monitor']['port']}" if s else None, "code": s["code"] if s else None,
                   "quick_starts": QUICK_STARTS, "quick_s": QUICK_S}
        from fetserver import __version__
        out["version"] = __version__
        return out

    # ------------------------------------------------------------------------------------- the start
    def run(self, quick: int) -> None:
        """At every start, until the Pi stops: the setup if needed, then show the display."""
        self.sys.hotspot_off()                    # a stale setup network (a crash during setup) never stays
        if self.settings is None:
            self.setup_loop("new")
        elif quick >= QUICK_STARTS:
            self.setup_loop("asked")
        else:
            self._set("connecting")
            if not self.wait_network(BOOT_WAIT_S):
                self.setup_loop("nonetwork")
        if self.restart_needed:
            self._set("restarting")
            self.sleep(3)                         # the screen says so first
            self.sys.restart()
            return
        self.watch()

    def wait_network(self, seconds: int) -> bool:
        waited = 0
        while waited < seconds and not self.stop.is_set():
            if self.sys.has_network():
                return True
            self.sleep(5)
            waited += 5
        return False

    def setup_loop(self, why: str) -> None:
        """The setup until a network that works was chosen."""
        while not self.stop.is_set():
            self.open_setup(why)
            while not self.setup_done.wait(1.0):
                if self.stop.is_set():
                    return
            self.setup_done.clear()
            self.portal(False)
            if self.restart_needed or self.wait_network(AFTER_SETUP_WAIT_S):
                return
            with self.lock:
                self.error = "the network did not come up after the setup: check its settings"
            why = "nonetwork"

    def open_setup(self, why: str) -> None:
        """Scan first (one radio), then the open setup network and the page on port 80."""
        self.networks = self.sys.scan()
        self.sys.hotspot_on(self.setup_ssid)
        with self.lock:
            self.why_setup = why
        self._set("setup")
        self.portal(True)

    # ------------------------------------------------------------------------------------- showing
    def watch(self) -> None:
        while not self.stop.is_set():
            self.check_once()
            self.sleep(PROBE_S if self.phase == "showing" else RETRY_S)

    def check_once(self) -> None:
        s = self.settings
        if not self.sys.has_network():
            self.misses += 1
            if self.phase != "showing" or self.misses >= MISSES:
                self._set("connecting", "no network")
            return
        self.ip = self.address()
        got = self.probe(S.probe_url(s))
        if got.get("ok"):
            self.misses = 0
            with self.lock:
                self.name, self.monitor_version = got.get("name"), got.get("version")
            self._set("showing")
            return
        self.misses += 1
        if self.phase != "showing" or self.misses >= MISSES:
            self._set("nomonitor", got.get("why"))

    # ------------------------------------------------------------------------------------- the setup page
    def info(self) -> dict:
        with self.lock:
            saved = S.public(self.settings) if self.settings else None
            draft = {k: v for k, v in self.draft.items() if k != "network"} if self.draft else None
            if draft is not None and isinstance(self.draft.get("network"), dict):
                draft["network"] = {k: v for k, v in self.draft["network"].items() if k != "psk"}
            kept_psk = bool(self._psk_for((self.draft or {}).get("network") or (saved or {}).get("network") or {}))
            out = {"phase": self.phase, "error": self.error, "why": self.why_setup, "setup_ssid": self.setup_ssid,
                   "networks": self.networks, "saved": saved, "draft": draft, "kept_psk": kept_psk,
                   "screens": list(S.SCREENS), "default_port": S.DEFAULT_PORT,
                   "anyway": self.fail_kind is not None}    # the network worked, the Monitor did not: it may start anyway
        out["cable"] = self.sys.lease(ETH)
        out["countries"] = [{"code": c, "name": n} for c, n in self.sys.countries()]
        out["zones"] = self.sys.zones()
        return out

    def _psk_for(self, net: dict) -> Optional[str]:
        """A WiFi password the TV already has for this network: typed before in this setup, or saved (lock held)."""
        if not isinstance(net, dict) or net.get("mode") != "wifi" or not net.get("ssid"):
            return None
        d = self.draft.get("network") if isinstance(self.draft.get("network"), dict) else {}
        if d.get("psk") and d.get("ssid") == net["ssid"]:
            return d["psk"]
        if self.settings and self.settings["network"].get("ssid") == net["ssid"]:
            return self.sys.saved_psk()
        return None

    @staticmethod
    def _clean(raw) -> dict:
        """Only the form's fields, of plausible size (anyone on the open setup network can send anything)."""
        if not isinstance(raw, dict):
            return {}
        out = {k: raw[k][:300] for k in ("country", "timezone", "monitor", "code", "screen") if isinstance(raw.get(k), str)}
        if isinstance(raw.get("clock_ms"), int) and not isinstance(raw.get("clock_ms"), bool):
            out["clock_ms"] = raw["clock_ms"]
        n = raw.get("network")
        if isinstance(n, dict):
            out["network"] = {k: n[k][:100] for k in ("mode", "ssid", "psk") if isinstance(n.get(k), str)}
        return out

    def remember(self, raw, secrets: bool = False) -> dict:
        """Keep what the page sent (the phone's window may close while the network is tried). Without secrets (the
        page saving as it goes) no password is taken; an empty password keeps one the TV has for that network."""
        new = self._clean(raw)
        with self.lock:
            n = new.get("network")
            if isinstance(n, dict):
                if not secrets:
                    n.pop("psk", None)
                if not n.get("psk"):
                    kept = self._psk_for(n)
                    if kept:
                        n["psk"] = kept
            self.draft = new
            return json.loads(json.dumps(new))

    def start(self, raw, anyway: bool = False) -> None:
        """Check the settings, then (in the background) try the network and the Monitor; if both work (or anyway:
        the network works and the Monitor may come later), they become the TV's and it starts showing."""
        with self.lock:
            if self.phase != "setup":
                raise SetupError("busy: wait a moment")
        cfg = S.check(self.remember(raw, secrets=True), sorted(c for c, _ in self.sys.countries()), self.sys.zones())
        if cfg["network"]["mode"] == "cable" and not self.sys.lease(ETH):
            raise SetupError("the cable has no address: is it plugged in to the club router?")
        with self.lock:
            if self.phase != "setup":
                raise SetupError("busy: wait a moment")
            self.phase, self.error, self.fail_kind = "testing", None, None
        if self.background:
            threading.Thread(target=self._try, args=(cfg, anyway), daemon=True).start()
        else:
            self._try(cfg, anyway)

    def _try(self, cfg: dict, anyway: bool) -> None:
        net = cfg["network"]
        try:
            self.sys.apply("country", cfg["country"])
            self.sys.apply("timezone", cfg["timezone"])
            if cfg.get("clock_ms"):
                self.sys.apply("clock", cfg["clock_ms"])
            ask = lambda: self.probe(S.probe_url(cfg))
            if net["mode"] == "wifi":
                self.sys.hotspot_off()
                got = self.sys.try_wifi(net["ssid"], net["psk"], while_up=ask)
                if not got.get("ok"):
                    return self._failed(f"Could not join {net['ssid']}: {got.get('why')}.")
                answer = got.get("while_up") or {"ok": False, "why": "the FeT Monitor was not asked"}
            else:
                answer = ask()
            if not answer.get("ok") and not anyway:
                return self._failed(f"The network works, but {answer.get('why')} ({cfg['monitor']['host']}:{cfg['monitor']['port']}, "
                                    f"code {cfg['code']}). Check the address and code in Range Control -> TV displays, "
                                    "or start anyway (the TV waits for the Monitor).", kind=answer.get("kind"))
            self.sys.hotspot_off()
            self.sys.use_network(net)
            self.sys.save_settings(cfg)
            changed = self.sys.set_screen(cfg["screen"])
        except (SystemError_, OSError) as exc:
            return self._failed(f"Could not apply the settings: {exc}.")
        with self.lock:
            self.settings = S.loaded(S.public(cfg))
            self.draft, self.error, self.fail_kind, self.restart_needed = {}, None, None, changed
            self.name = answer.get("name") if answer.get("ok") else None
        self._set("connecting")
        self.setup_done.set()

    def _failed(self, msg: str, kind: Optional[str] = None) -> None:
        for _ in range(3):                        # the setup network must come back, or nobody reaches the TV
            try:
                self.sys.hotspot_on(self.setup_ssid)
                break
            except SystemError_ as exc:
                log.warning("setup network did not start (%s), retrying", exc)
                self.sleep(5)
        with self.lock:
            self.error, self.fail_kind = msg, kind
        self._set("setup")
