"""FeT TV (fettv): the settings it accepts, the commands it gives the Pi (recorded, never run), when the setup opens,
what the TV shows, asking a real FeT Monitor for a display, and both web servers. The TV itself (cage, Chromium, the
HDMI picture), the phones' captive-portal pop-up and nmcli on a real Pi are verified on hardware only."""
import http.client
import json
import os
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from fetsetup.config import SetupError
from fetsetup.system import SystemError_
from fettv import settings as S
from fettv.__main__ import chromium_argv
from fettv.system import CMDLINE, TVSystem
from fettv.tv import BOOT_WAIT_S, MISSES, QUICK_STARTS, TV, QuickStarts, http_probe
from fettv.web import Server, SetupPort, wait_for_kiosk
from tests.test_setup import SHOW_UP, Recorder

ZONES = ["America/Chicago", "Europe/Berlin", "UTC"]
COUNTRIES = ["DE", "US"]
LEASE = {"ip": "192.168.1.57", "prefix": 24, "gateway": "192.168.1.1", "dns": ["192.168.1.1"]}


def good(**over):
    raw = {"country": "US", "timezone": "America/Chicago", "clock_ms": 1_800_000_000_000,
           "network": {"mode": "wifi", "ssid": "Club", "psk": "club-pass"}, "monitor": "192.168.1.20", "code": "k7m2q"}
    raw.update(over)
    return raw


class Settings(unittest.TestCase):
    def test_monitor_addresses(self):
        p = S.parse_monitor
        self.assertEqual(p("192.168.1.20"), ("192.168.1.20", 8080, None), "port 8080: every Monitor answers there")
        self.assertEqual(p(" 192.168.1.20:80 "), ("192.168.1.20", 80, None))
        self.assertEqual(p("http://192.168.1.20:8080/k7m2q"), ("192.168.1.20", 8080, "K7M2Q"), "a whole display address")
        self.assertEqual(p("http://192.168.1.20/K7M2Q/"), ("192.168.1.20", 8080, "K7M2Q"))
        self.assertEqual(p("Range-Pi"), ("range-pi", 8080, None))
        for bad, why in (("", "as Range Control shows it"), ("https://192.168.1.20", "http://"), ("192.168.1.20:99999", "port"),
                         ("192.168.1.20:x", "port"), ("http://u:p@192.168.1.20", "just its number"), ("192.168.1.20/?a=1", "just its number"),
                         ("127.0.0.1", "not an address on the club network"), ("0.0.0.0", "not an address"), ("224.0.0.1", "not an address"),
                         ("192.168.1", "like 192.168.1.20"), ("[::1]", "not an address"), ("bad_name", "like 192.168.1.20"),
                         ("192.168.1.20/ABCDEF", "5-character code"), ("192.168.1.20/admin/x", "5-character code")):
            with self.assertRaises(SetupError, msg=bad) as cm:
                p(bad)
            self.assertIn(why, str(cm.exception), bad)

    def test_a_good_setup(self):
        cfg = S.check(good(), COUNTRIES, ZONES)
        self.assertEqual(cfg, {"country": "US", "timezone": "America/Chicago", "clock_ms": 1_800_000_000_000,
                               "network": {"mode": "wifi", "ssid": "Club", "psk": "club-pass", "address": "dhcp"},
                               "monitor": {"host": "192.168.1.20", "port": 8080}, "code": "K7M2Q", "screen": "1080p"})
        self.assertEqual(S.display_url(cfg), "http://192.168.1.20:8080/K7M2Q")
        self.assertEqual(S.probe_url(cfg), "http://192.168.1.20:8080/api/v1/displays/K7M2Q")
        self.assertEqual(S.check(good(monitor="http://10.0.0.5:80/ABCDE", code=""), COUNTRIES, ZONES)["code"], "ABCDE", "the code from the address")
        self.assertEqual(S.check(good(monitor="http://10.0.0.5:80/ABCDE", code="abcde"), COUNTRIES, ZONES)["code"], "ABCDE", "the same code twice")
        cable = S.check(good(network={"mode": "cable", "ssid": "x", "psk": "y"}, screen="auto"), COUNTRIES, ZONES)
        self.assertEqual((cable["network"], cable["screen"]), ({"mode": "cable", "address": "dhcp"}, "auto"))
        self.assertNotIn("psk", S.public(cfg)["network"], "the settings file never holds the WiFi password")
        self.assertEqual(S.public(cfg)["network"], {"mode": "wifi", "ssid": "Club", "address": "dhcp"})

    def test_what_is_refused(self):
        for over, want in (({"country": "XX"}, "country"), ({"timezone": "Mars/Base"}, "time zone"), ({"clock_ms": 5}, "clock"),
                           ({"clock_ms": True}, "clock"), ({"network": {"mode": "own"}}, "cable or the club WiFi"), ({"network": None}, "cable or"),
                           ({"network": {"mode": "wifi", "ssid": "", "psk": "club-pass"}}, "choose the network"),
                           ({"network": {"mode": "wifi", "ssid": "Club", "psk": "short"}}, "8 to 63"),
                           ({"network": {"mode": "wifi", "ssid": "Club", "psk": 12345678}}, "8 to 63"),
                           ({"monitor": ""}, "as Range Control shows it"), ({"code": "ABCD"}, "5 letters or digits"), ({"code": None}, "5 letters"),
                           ({"monitor": "http://10.0.0.5/ABCDE", "code": "ZZZZZ"}, "use one"), ({"screen": "4k"}, "1080p, 720p")):
            with self.assertRaises(SetupError, msg=over) as cm:
                S.check(good(**over), COUNTRIES, ZONES)
            self.assertIn(want, str(cm.exception), over)
        with self.assertRaises(SetupError):
            S.check(None, COUNTRIES, ZONES)

    def test_settings_file_read_back(self):
        cfg = S.public(S.check(good(), COUNTRIES, ZONES))
        self.assertEqual(S.loaded(json.loads(json.dumps(cfg)))["code"], "K7M2Q")
        for broken in (None, [], {}, dict(cfg, code="x"), dict(cfg, monitor={"host": "127.0.0.1", "port": 80}), dict(cfg, screen="8k"),
                       dict(cfg, network={"mode": "own"}), dict(cfg, network={"mode": "wifi", "ssid": ""}), dict(cfg, monitor={"host": "h"})):
            self.assertIsNone(S.loaded(broken), broken)

    def test_picture_size(self):
        base = "console=serial0,115200 console=tty1 root=PARTUUID=1-02 rootfstype=ext4 fsck.repair=yes rootwait\n"
        one = S.cmdline_with(base, "1080p")
        self.assertEqual(one, base.strip() + " video=HDMI-A-1:1920x1080@60D consoleblank=0\n", "D: the output is on even if the TV said nothing")
        self.assertEqual(S.cmdline_with(one, "1080p"), one, "the same again: unchanged")
        self.assertEqual(S.cmdline_with(one, "720p"), base.strip() + " video=HDMI-A-1:1280x720@60D consoleblank=0\n", "replaced, not added")
        self.assertEqual(S.cmdline_with(one, "auto"), base.strip() + " consoleblank=0\n")
        self.assertEqual(S.cmdline_with(base.strip() + " consoleblank=600", "auto").count("consoleblank"), 1)
        self.assertEqual(len(S.cmdline_with(one, "720p").splitlines()), 1, "cmdline.txt is one line")


class Starts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "quick-starts"

    def test_counted_once_per_start_of_the_pi(self):
        self.assertEqual(QuickStarts(self.path, "boot-1").bump(), 1)
        self.assertEqual(QuickStarts(self.path, "boot-1\n").bump(), 1, "the service restarting is not a power cycle")
        self.assertEqual(QuickStarts(self.path, "boot-2").bump(), 2)
        self.assertEqual(QuickStarts(self.path, "boot-3").bump(), 3)
        q = QuickStarts(self.path, "boot-4")
        self.assertEqual(q.bump(), 4)
        q.clear()
        self.assertEqual(QuickStarts(self.path, "boot-4").bump(), 0, "cleared during this start: not counted again")
        self.assertEqual(QuickStarts(self.path, "boot-5").bump(), 1, "on long enough: counting starts again")

    def test_a_damaged_file_counts_from_zero(self):
        for text in ("", "x boot", "-5 b", "\x00\x00"):
            self.path.write_text(text)
            self.assertEqual(QuickStarts(self.path, "new").bump(), 1, repr(text))
        self.path.write_text("12345 old")
        self.assertEqual(QuickStarts(self.path, "new").bump(), 100, "kept small")


class Commands(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def sys(self, answers=None):
        self.rec = Recorder(answers)
        return TVSystem(self.rec, str(self.root), data_dir="/var/lib/fet-tv")

    def test_picture_size_on_the_card(self):
        s = self.sys()
        self.assertFalse(s.set_screen("1080p"), "no cmdline.txt (not Raspberry Pi OS): nothing to change")
        p = self.root / CMDLINE.lstrip("/")
        p.parent.mkdir(parents=True)
        p.write_text("console=tty1 root=PARTUUID=1-02 rootwait\n")
        self.assertTrue(s.set_screen("1080p"))
        self.assertIn("video=HDMI-A-1:1920x1080@60D", p.read_text())
        self.assertFalse(s.set_screen("1080p"), "unchanged: no restart")
        self.assertTrue(s.set_screen("auto"))
        self.assertNotIn("video=", p.read_text())

    def test_settings_file(self):
        s = self.sys()
        self.assertIsNone(s.load_settings())
        s.save_settings(S.check(good(), COUNTRIES, ZONES))
        text = s.settings_path().read_text()
        self.assertNotIn("club-pass", text, "the WiFi password is NetworkManager's alone")
        self.assertEqual(s.load_settings()["monitor"], {"host": "192.168.1.20", "port": 8080})
        s.settings_path().write_text("{not json")
        self.assertIsNone(s.load_settings(), "a damaged file: the setup opens")

    def test_saved_wifi_password(self):
        s = self.sys({("nmcli", "-s", "-t"): (0, "802-11-wireless-security.psk:club\\:pass\n")})
        self.assertEqual(s.saved_psk(), "club:pass")
        self.assertEqual(self.rec.calls[0][0], ["nmcli", "-s", "-t", "-f", "802-11-wireless-security.psk", "connection", "show", "fet-wifi"])
        self.assertIsNone(self.sys({("nmcli", "-s", "-t"): (10, "Error: unknown connection")}).saved_psk())

    def test_wifi_trial_asks_while_joined(self):
        """fetsetup's trial join, with a question asked while joined (FeT TV asks the Monitor), then left again."""
        order = []
        s = self.sys({("nmcli", "-t", "-f", "GENERAL.STATE,IP4.ADDRESS,IP4.GATEWAY,IP4.DNS"): (0, SHOW_UP)})
        got = s.try_wifi("Club", "club-pass", while_up=lambda: order.append(len(self.rec.argvs("nmcli", "connection", "down"))) or {"ok": True})
        self.assertEqual((got["ok"], got["while_up"], order), (True, {"ok": True}, [0]), "asked before the trial connection went down")
        self.assertEqual(len(self.rec.argvs("nmcli", "connection", "delete", "fet-test")), 2, "removed before and after")
        failed = self.sys({("nmcli", "--wait"): (4, "Error: Secrets were required")}).try_wifi("Club", "nope-nope", while_up=lambda: 1 / 0)
        self.assertEqual(failed, {"ok": False, "why": "wrong WiFi password"}, "not joined: nothing asked")
        self.assertNotIn("while_up", self.sys({("nmcli", "-t", "-f", "GENERAL.STATE,IP4.ADDRESS,IP4.GATEWAY,IP4.DNS"): (0, SHOW_UP)}).try_wifi("Club", "club-pass"))


class FakeTV:
    """The Pi, in memory."""
    def __init__(self, settings=None, wifi=None, cable=None, network=True, psk=None, screen_changes=False):
        self.settings, self.wifi, self.cable, self.network, self.psk = settings, wifi or {}, cable, network, psk
        self.screen_changes, self.log, self.ap, self.net, self.saved, self.restarted = screen_changes, [], False, None, None, False
        self.data_dir = "/nowhere"

    def load_settings(self): return self.settings
    def serial_suffix(self): return "AB12"
    def countries(self): return [("DE", "Germany"), ("US", "United States")]
    def zones(self): return ZONES
    def scan(self): self.log.append(("scan", self.ap)); return [{"ssid": s, "signal": 60, "secure": True} for s in self.wifi]
    def lease(self, ifname): return self.cable if ifname == "eth0" else (LEASE if self.network else None)
    def hotspot_on(self, ssid): self.ap = True; self.log.append(("ap", True))
    def hotspot_off(self): self.ap = False; self.log.append(("ap", False))
    def saved_psk(self): return self.psk
    def has_network(self): return self.network
    def restart(self): self.restarted = True
    def set_screen(self, screen): self.log.append(("screen", screen)); return self.screen_changes
    def save_settings(self, cfg): self.saved = S.public(cfg); self.log.append(("saved",))
    def use_network(self, net): self.net = net; self.log.append(("use", net["mode"], self.ap))

    def apply(self, step, arg):
        if step == "timezone" and arg == "Europe/Berlin":
            raise SystemError_("timedatectl: failed")
        self.log.append(("apply", step))

    def try_wifi(self, ssid, psk, while_up=None):
        self.log.append(("try", ssid, psk, self.ap))
        if self.wifi.get(ssid) != psk:
            return {"ok": False, "why": "wrong WiFi password"}
        return {"ok": True, "lease": LEASE, "while_up": while_up()}


class Probes:
    """Answers for the Monitor: a list, the last one repeated."""
    def __init__(self, *answers):
        self.answers, self.asked = list(answers) or [{"ok": True, "name": "Hall"}], []

    def __call__(self, url):
        self.asked.append(url)
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


NO_MONITOR = {"ok": False, "kind": "nomonitor", "why": "the FeT Monitor does not answer at this address"}
SAVED = S.loaded(S.public(S.check(good(), COUNTRIES, ZONES)))


class Setup(unittest.TestCase):
    def tv(self, probe=None, **kw):
        self.portal = []
        tv = TV(FakeTV(**kw), probe=probe or Probes(), sleep=lambda s: None, background=False, portal=self.portal.append)
        return tv

    def opened(self, **kw):
        tv = self.tv(**kw)
        tv.open_setup("new")
        return tv

    def test_opening_scans_first_then_the_setup_network(self):
        tv = self.opened(wifi={"Club": "club-pass"})
        self.assertEqual(tv.sys.log[:2], [("scan", False), ("ap", True)], "one radio: the scan before the setup network")
        self.assertEqual((tv.phase, self.portal, tv.setup_ssid), ("setup", [True], "FeTTV-Setup-AB12"))
        s = tv.screen()
        self.assertEqual((s["phase"], s["setup"]["ssid"], s["setup"]["page"], s["url"]), ("setup", "FeTTV-Setup-AB12", "http://192.168.4.1/", None))

    def test_club_wifi_and_monitor_work(self):
        probe = Probes({"ok": True, "name": "Hall TV", "version": "1.2.3"})
        tv = self.opened(wifi={"Club": "club-pass"}, probe=probe)
        tv.start(good())
        log = tv.sys.log
        self.assertIn(("try", "Club", "club-pass", False), log, "the setup network is down while the WiFi is tried")
        self.assertEqual(probe.asked, ["http://192.168.1.20:8080/api/v1/displays/K7M2Q"], "the Monitor asked while joined")
        self.assertLess(log.index(("apply", "country")), log.index(("try", "Club", "club-pass", False)), "the country (WiFi rules) first")
        self.assertEqual(log[-3:], [("use", "wifi", False), ("saved",), ("screen", "1080p")])
        self.assertEqual((tv.phase, tv.setup_done.is_set(), tv.name, tv.restart_needed), ("connecting", True, "Hall TV", False))
        self.assertEqual(tv.sys.saved["code"], "K7M2Q")
        self.assertEqual(tv.settings["monitor"]["host"], "192.168.1.20")
        self.assertEqual(tv.draft, {}, "nothing typed is kept once it is set up")

    def test_wrong_wifi_password_brings_the_setup_back(self):
        tv = self.opened(wifi={"Club": "club-pass"})
        tv.start(good(network={"mode": "wifi", "ssid": "Club", "psk": "wrong-pass"}))
        self.assertEqual((tv.phase, tv.sys.ap, tv.sys.saved, tv.sys.net), ("setup", True, None, None))
        self.assertIn("Could not join Club: wrong WiFi password", tv.info()["error"])
        self.assertFalse(tv.info()["anyway"], "the network did not work: no starting anyway")
        self.assertEqual(tv.screen()["setup"]["error"], tv.info()["error"], "the TV says it too")
        self.assertNotIn("wrong-pass", json.dumps(tv.info()), "the open setup network never gets a password back")

    def test_monitor_not_answering(self):
        tv = self.opened(wifi={"Club": "club-pass"}, probe=Probes(NO_MONITOR))
        tv.start(good())
        info = tv.info()
        self.assertEqual((tv.phase, tv.sys.ap, tv.sys.saved, info["anyway"]), ("setup", True, None, True))
        self.assertIn("does not answer at this address (192.168.1.20:8080, code K7M2Q)", info["error"])
        tv.start(good(network={"mode": "wifi", "ssid": "Club", "psk": ""}), anyway=True)   # the password kept from the try
        self.assertEqual((tv.phase, tv.sys.saved["code"], tv.sys.net["psk"], tv.name), ("connecting", "K7M2Q", "club-pass", None))

    def test_cable(self):
        tv = self.opened(cable=dict(LEASE, ip="192.168.1.80"))
        tv.start(good(network={"mode": "cable"}))
        self.assertNotIn("try", [x[0] for x in tv.sys.log], "no WiFi trial")
        self.assertEqual((tv.phase, tv.sys.net["mode"]), ("connecting", "cable"))
        tv2 = self.opened(cable=None)
        with self.assertRaisesRegex(SetupError, "plugged in"):
            tv2.start(good(network={"mode": "cable"}))
        self.assertEqual(tv2.phase, "setup")

    def test_refusals_and_busy(self):
        tv = self.opened(wifi={"Club": "club-pass"})
        with self.assertRaisesRegex(SetupError, "5 letters"):
            tv.start(good(code="x"))
        self.assertEqual(tv.phase, "setup")
        tv.start(good(timezone="Europe/Berlin"))
        self.assertIn("Could not apply the settings: timedatectl: failed", tv.info()["error"])
        tv.phase = "testing"
        with self.assertRaisesRegex(SetupError, "busy"):
            tv.start(good())

    def test_a_reopened_setup_keeps_the_saved_wifi_password(self):
        tv = self.opened(settings=SAVED, wifi={"Club": "club-pass"}, psk="club-pass")
        info = tv.info()
        self.assertEqual((info["saved"]["code"], info["kept_psk"]), ("K7M2Q", True))
        self.assertNotIn("club-pass", json.dumps(info))
        tv.start(good(network={"mode": "wifi", "ssid": "Club", "psk": ""}, code="ZZZZZ"))
        self.assertEqual((tv.phase, tv.sys.saved["code"]), ("connecting", "ZZZZZ"))
        other = self.opened(settings=SAVED, wifi={"Other": "other-pass"}, psk="club-pass")
        self.assertFalse(other.remember({"network": {"mode": "wifi", "ssid": "Other"}}).get("network", {}).get("psk"), "another network: not that password")
        with self.assertRaisesRegex(SetupError, "8 to 63"):
            other.start(good(network={"mode": "wifi", "ssid": "Other", "psk": ""}))

    def test_draft_keeps_no_password_until_start(self):
        tv = self.opened(wifi={"Club": "club-pass"})
        tv.remember({"monitor": "10.0.0.5", "network": {"mode": "wifi", "ssid": "Club", "psk": "sent-anyway"}, "junk": "x" * 10})
        self.assertNotIn("psk", tv.draft["network"], "the page saving as it goes sends no password; one sent is dropped")
        self.assertNotIn("junk", tv.draft)
        self.assertEqual(tv.info()["draft"]["monitor"], "10.0.0.5")
        self.assertEqual(len(tv.remember({"monitor": "1" * 5000})["monitor"]), 300, "kept small")

    def test_a_new_picture_size_restarts_once(self):
        tv = self.opened(wifi={"Club": "club-pass"}, screen_changes=True)
        tv.start(good(screen="720p"))
        self.assertIn(("screen", "720p"), tv.sys.log)
        self.assertTrue(tv.restart_needed)


class Running(unittest.TestCase):
    def tv(self, probe=None, **kw):
        self.portal = []
        return TV(FakeTV(**kw), probe=probe or Probes(), sleep=lambda s: None, background=False, portal=self.portal.append)

    def test_showing_and_the_status_screen(self):
        probe = Probes({"ok": True, "name": "Hall"}, NO_MONITOR, {"ok": True, "name": "Hall"}, *[NO_MONITOR] * MISSES, {"ok": True, "name": "Hall"})
        tv = self.tv(settings=SAVED, probe=probe)
        tv.check_once()
        s = tv.screen()
        self.assertEqual((s["phase"], s["url"], s["epoch"], s["ip"], s["name"]), ("showing", "http://192.168.1.20:8080/K7M2Q", 1, "192.168.1.57", "Hall"))
        tv.check_once()
        self.assertEqual(tv.phase, "showing", "one unanswered ask is not enough to cover the display")
        tv.check_once()
        for _ in range(MISSES):
            tv.check_once()
        self.assertEqual((tv.phase, tv.screen()["reason"]), ("nomonitor", NO_MONITOR["why"]))
        self.assertEqual(tv.screen()["url"], "http://192.168.1.20:8080/K7M2Q", "the page keeps the frame underneath")
        tv.check_once()
        self.assertEqual((tv.phase, tv.epoch), ("showing", 2), "back: the kiosk page reloads the Monitor's page")

    def test_no_network(self):
        tv = self.tv(settings=SAVED, network=False)
        tv.check_once()
        self.assertEqual((tv.phase, tv.reason, tv.screen()["url"]), ("connecting", "no network", None))

    def test_not_showing_yet_any_failure_shows_why(self):
        tv = self.tv(settings=SAVED, probe=Probes({"ok": False, "kind": "nodisplay", "why": "the FeT Monitor has no TV display with this code"}))
        tv.check_once()
        self.assertEqual((tv.phase, tv.reason), ("nomonitor", "the FeT Monitor has no TV display with this code"))

    def run_tv(self, tv, quick):
        tv.watch = lambda: tv.log_watch.append(True)
        tv.log_watch = []
        t = threading.Thread(target=tv.run, args=(quick,), daemon=True)
        t.start()
        return t

    def test_when_the_setup_opens(self):
        tv = self.tv(settings=None)
        t = self.run_tv(tv, 1)
        for _ in range(200):
            if tv.phase == "setup":
                break
            threading.Event().wait(0.01)
        self.assertEqual((tv.phase, tv.why_setup), ("setup", "new"), "a new card: the setup")
        tv.stop.set()
        t.join(3)
        tv = self.tv(settings=SAVED)
        t = self.run_tv(tv, QUICK_STARTS)
        for _ in range(200):
            if tv.phase == "setup":
                break
            threading.Event().wait(0.01)
        self.assertEqual(tv.why_setup, "asked", "three quick starts: the setup, with the settings as they are")
        tv.stop.set()
        t.join(3)

    def test_a_start_with_settings(self):
        tv = self.tv(settings=SAVED)
        self.run_tv(tv, QUICK_STARTS - 1).join(3)
        self.assertEqual((tv.log_watch, self.portal, tv.sys.ap), ([True], [], False), "straight to the display")
        self.assertEqual(tv.sys.log[0], ("ap", False), "a setup network left by a crash is closed first")
        waits = []
        tv = TV(FakeTV(settings=SAVED, network=False), probe=Probes(), sleep=waits.append, background=False, portal=lambda on: None)
        tv.open_setup = lambda why: (setattr(tv, "why_setup", why), tv.stop.set())
        tv.watch = lambda: None
        tv.run(1)
        self.assertEqual((tv.why_setup, sum(waits)), ("nonetwork", BOOT_WAIT_S), "no network for 3 minutes: the setup reopens")

    def test_the_setup_then_the_display(self):
        tv = self.tv(settings=None, wifi={"Club": "club-pass"})
        t = self.run_tv(tv, 1)
        for _ in range(200):
            if tv.phase == "setup":
                break
            threading.Event().wait(0.01)
        tv.start(good())
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual((tv.log_watch, self.portal), ([True], [True, False]), "the setup page closes, the display starts")

    def test_the_network_does_not_come_up_after_the_setup(self):
        tv = self.tv(settings=None, wifi={"Club": "club-pass"})
        opened = []

        def open_setup(why):
            opened.append(why)
            if len(opened) == 1:
                tv.phase = "setup"
                tv.sys.network = False             # joined in the trial, but not afterwards
                tv.start(good())
            else:
                tv.stop.set()
        tv.open_setup = open_setup
        tv.setup_loop("new")
        self.assertEqual(opened, ["new", "nonetwork"])
        self.assertIn("did not come up", tv.error)

    def test_restart_for_a_new_picture_size(self):
        tv = self.tv(settings=None, wifi={"Club": "club-pass"}, screen_changes=True)
        t = self.run_tv(tv, 1)
        for _ in range(200):
            if tv.phase == "setup":
                break
            threading.Event().wait(0.01)
        tv.start(good())
        t.join(5)
        self.assertEqual((tv.sys.restarted, tv.phase, tv.log_watch), (True, "restarting", []))


class RealMonitor(unittest.TestCase):
    """http_probe against a real FeT Monitor server (and against things that are not one)."""

    def setUp(self):
        from fetserver.admin import Admin
        from fetserver.core import Core
        from fetserver.db import Database
        from fetserver.server import make_server
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.core = Core(Database(os.path.join(tmp.name, "t.db")))
        self.srv = make_server(self.core, "tok", "127.0.0.1", 0, admin=Admin(tmp.name))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.port = self.srv.server_address[1]

    def test_probe(self):
        code = self.core.displays.save({"name": "Hall TV"})
        got = http_probe(f"http://127.0.0.1:{self.port}/api/v1/displays/{code}")
        from fetserver import __version__
        self.assertEqual(got, {"ok": True, "name": "Hall TV", "version": __version__})
        self.assertEqual(http_probe(f"http://127.0.0.1:{self.port}/api/v1/displays/ZZZZZ")["kind"], "nodisplay")
        self.assertEqual(http_probe(f"http://127.0.0.1:{self.port}/api/v1/nothing/ZZZZZ")["kind"], "notmonitor")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            free = s.getsockname()[1]
        self.assertEqual(http_probe(f"http://127.0.0.1:{free}/api/v1/displays/{code}", timeout=2)["kind"], "nomonitor")
        self.assertEqual(http_probe(f"http://127.0.0.1:{self.port}/{code}")["kind"], "notmonitor", "a page, not the data")


class Web(unittest.TestCase):
    def setUp(self):
        self.tv = TV(FakeTV(wifi={"Club": "club-pass"}), probe=Probes(), sleep=lambda s: None, background=False)
        self.tv.open_setup("new")
        self.kiosk = Server(("127.0.0.1", 0), self.tv, "kiosk")
        self.setup = Server(("127.0.0.1", 0), self.tv, "setup", extra_host="127.0.0.1")
        for srv in (self.kiosk, self.setup):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)

    def req(self, srv, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
        h = dict(headers or {})
        data = None if body is None else json.dumps(body).encode()
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        out = (r.status, r.read(), dict(r.getheaders()))
        c.close()
        return out

    def test_kiosk(self):
        st, body, _ = self.req(self.kiosk, "GET", "/")
        self.assertEqual((st, b"<title>FeT TV</title>" in body), (200, True))
        st, body, _ = self.req(self.kiosk, "GET", "/api/screen")
        self.assertEqual(json.loads(body)["phase"], "setup")
        st, body, h = self.req(self.kiosk, "GET", "/qrcode.js")
        self.assertEqual((st, b"var qrcode" in body), (200, True))
        self.assertEqual(self.req(self.kiosk, "GET", "/api/screen", headers={"Host": "evil.example"})[0], 403, "local only")
        self.assertEqual(self.req(self.kiosk, "POST", "/api/start", {}, {"X-FET-Setup": "1"})[0], 403, "the kiosk server changes nothing")
        self.assertEqual(self.req(self.kiosk, "POST", "/api/start", {"settings": good()}, {"X-FET-Setup": "1", "Host": "192.168.4.1"})[0], 403,
                         "not even with the setup page's host name")
        self.assertEqual(self.tv.phase, "setup")
        self.assertEqual(self.req(self.kiosk, "GET", "/api/info")[0], 404, "the setup's data is not here")

    def test_setup_page(self):
        st, _, h = self.req(self.setup, "GET", "/hotspot-detect.html", headers={"Host": "captive.apple.com"})
        self.assertEqual((st, h["Location"]), (302, "http://192.168.4.1/"), "a phone's captive-portal check opens the page")
        st, body, _ = self.req(self.setup, "GET", "/")
        self.assertEqual((st, b"<title>FeT TV setup</title>" in body), (200, True))
        info = json.loads(self.req(self.setup, "GET", "/api/info")[1])
        self.assertEqual((info["phase"], info["networks"][0]["ssid"], info["default_port"]), ("setup", "Club", 8080))
        self.assertEqual(self.req(self.setup, "POST", "/api/start", {"settings": good()})[0], 403, "only from the page (header)")
        self.assertEqual(self.req(self.setup, "POST", "/api/start", {"settings": good()}, {"X-FET-Setup": "1", "Host": "evil.example"})[0], 403)
        st, body, _ = self.req(self.setup, "POST", "/api/start", {"settings": good(code="x")}, {"X-FET-Setup": "1"})
        self.assertEqual((st, "5 letters" in json.loads(body)["error"]), (400, True))
        self.assertEqual(self.req(self.setup, "POST", "/api/start", [1], {"X-FET-Setup": "1"})[0], 400)
        self.assertEqual(self.req(self.setup, "POST", "/api/draft", {"monitor": "10.0.0.5"}, {"X-FET-Setup": "1"})[0], 200)
        st, body, _ = self.req(self.setup, "POST", "/api/start", {"settings": good()}, {"X-FET-Setup": "1"})
        self.assertEqual((st, self.tv.phase, self.tv.sys.saved["code"]), (200, "connecting", "K7M2Q"))

    def test_setup_port_on_and_off(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        sp = SetupPort(self.tv, "127.0.0.1", port)
        sp(True)
        sp(True)                                    # once only
        self.assertEqual(self.req(sp.srv, "GET", "/api/info", headers={"Host": "192.168.4.1"})[0], 200)
        sp(False)
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
        sp(False)

    def test_chromium_waits_for_the_kiosk_page(self):
        url = "http://127.0.0.1:%d/api/screen" % self.kiosk.server_address[1]
        self.assertTrue(wait_for_kiosk(url, 2))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            free = s.getsockname()[1]
        naps = []
        self.assertFalse(wait_for_kiosk("http://127.0.0.1:%d/" % free, 0, sleep=naps.append))


class Kiosk(unittest.TestCase):
    def test_chromium_flags(self):
        argv = chromium_argv("/usr/bin/chromium", "/run/user/999/fet-tv-chromium")
        self.assertEqual(argv[:3], ["/usr/bin/chromium", "--kiosk", "http://127.0.0.1:8090/"])
        for flag in ("--ozone-platform=wayland", "--user-data-dir=/run/user/999/fet-tv-chromium", "--noerrdialogs",
                     "--disable-session-crashed-bubble", "--no-first-run", "--disk-cache-dir=/dev/null"):
            self.assertIn(flag, argv)
        self.assertFalse([a for a in argv if "no-sandbox" in a or "remote-debugging" in a or "disable-web-security" in a],
                         "the sandbox stays, nothing listens, the frame is an ordinary one")


if __name__ == "__main__":
    unittest.main()
