"""FeT TV's pages in a real browser (headless Chrome over tests/cdp.mjs; skipped without Chrome or Node): the kiosk page
holding a real FeT Monitor's TV display in its frame at 1920x1080 and 1280x720, its status screens (the setup with a
WiFi QR code, waiting for the Monitor), and the setup page on a phone, light and dark. Chromium in cage on a real Pi
and TV is verified on hardware only."""
import json
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from fettv import settings as S
from fettv.tv import TV
from fettv.web import Server
from tests.test_dashboard_patch import chrome
from tests.test_http import ServerCase
from tests.test_layout import node
from tests.test_tv import COUNTRIES, ZONES, FakeTV, Probes, good

ROOT = Path(__file__).resolve().parent.parent
SHOTS = os.environ.get("FET_TV_SHOTS")          # a folder: also keep screenshots (development)


@unittest.skipIf(chrome() is None or node() is None, "no Chrome or no Node here")
class Pages(ServerCase):
    def setUp(self):
        super().setUp()
        self.core.handle_heartbeat({"device_id": "lane-1", "boot_count": 1, "uptime_ms": 0})
        self.code = self.core.displays.save({"name": "Hall TV", "show": "targets", "follow": "none", "targets": ["lane-1"]})

    def serve(self, tv, kind):
        srv = Server(("127.0.0.1", 0), tv, kind, extra_host="127.0.0.1")
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_address[1]}/"

    def tv(self, **kw):
        from fettv.tv import http_probe
        probe = kw.pop("probe", None) or http_probe
        tv = TV(FakeTV(**kw), probe=probe, sleep=lambda s: None, background=False)
        cfg = S.check(good(code=self.code), COUNTRIES, ZONES)
        tv.settings = dict(S.public(cfg), monitor={"host": "127.0.0.1", "port": self.port})   # loopback: the test's Monitor
        return tv

    def look(self, url, size, scheme, script, shot=None):
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write("const sleep = ms => new Promise(r => setTimeout(r, ms));\n"
                    "const shown = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).display !== 'none'; };\n"
                    + script)
        self.addCleanup(os.unlink, f.name)
        env = dict(os.environ)
        if SHOTS and shot:
            env["CDP_SHOT"] = os.path.join(SHOTS, shot)
        r = subprocess.run([node(), str(ROOT / "tests/cdp.mjs"), chrome(), url, str(size[0]), str(size[1]), scheme, f.name],
                           capture_output=True, text=True, timeout=90, env=env)
        self.assertTrue(r.stdout, r.stderr[-2000:])
        out = json.loads(r.stdout)
        self.assertNotIn("error", out, out)
        self.assertEqual(out["pageErrors"], [], "no errors in the page")
        return out["value"]

    def test_showing_the_monitors_display(self):
        tv = self.tv()
        tv.check_once()                                    # asks the real Monitor
        self.assertEqual(tv.phase, "showing")
        url = self.serve(tv, "kiosk")
        for size in ((1920, 1080), (1280, 720)):
            got = self.look(url, size, "dark", """
                for (let i = 0; i < 100 && !window.frameLoads; i++) await sleep(50);
                await sleep(1500);
                const f = document.getElementById('frame');
                const r = f.getBoundingClientRect();
                return {loads: window.frameLoads, src: f.src, frame: shown(f), status: shown(document.getElementById('status')),
                        w: Math.round(r.width), h: Math.round(r.height), scroll: document.documentElement.scrollWidth > innerWidth};""",
                shot=f"tv-showing-{size[0]}.png")
            self.assertEqual(got, {"loads": 1, "src": f"http://127.0.0.1:{self.port}/{self.code}", "frame": True, "status": False,
                                   "w": size[0], "h": size[1], "scroll": False}, size)

    def test_status_screens(self):
        tv = self.tv(wifi={"Club": "club-pass"})
        tv.open_setup("new")
        url = self.serve(tv, "kiosk")
        got = self.look(url, (1920, 1080), "dark", """
            for (let i = 0; i < 60 && !document.querySelector('.qr svg'); i++) await sleep(50);
            const t = document.getElementById('status').innerText;
            const qr = document.querySelector('.qr svg').getBoundingClientRect();
            return {qr: Math.round(qr.width) > 300, ssid: t.includes('FeTTV-Setup-AB12'), page: t.includes('http://192.168.4.1/'),
                    frame: shown(document.getElementById('frame'))};""", shot="tv-setup.png")
        self.assertEqual(got, {"qr": True, "ssid": True, "page": True, "frame": False})
        nomon = self.tv(probe=Probes({"ok": False, "kind": "nomonitor", "why": "the FeT Monitor does not answer at this address"}))
        nomon.check_once()
        url = self.serve(nomon, "kiosk")
        got = self.look(url, (1280, 720), "dark", """
            for (let i = 0; i < 60 && !document.getElementById('status').innerText.includes('Waiting'); i++) await sleep(50);
            const t = document.getElementById('status').innerText;
            return {why: t.includes('does not answer'), code: t.includes(%r), how: t.includes('switch the Pi off'),
                    foot: document.getElementById('foot').innerText.includes('192.168.1.57')};""" % self.code, shot="tv-nomonitor.png")
        self.assertEqual(got, {"why": True, "code": True, "how": True, "foot": True})

    def test_setup_page_on_a_phone(self):
        tv = self.tv(wifi={"Club": "club-pass", "Range": "x"})
        tv.settings = None                                 # a new card
        tv.open_setup("new")
        url = self.serve(tv, "setup")
        for scheme in ("light", "dark"):
            got = self.look(url, (390, 844), scheme, """
                for (let i = 0; i < 60 && !document.getElementById('start'); i++) await sleep(50);
                const sel = document.getElementById('ssid');
                return {overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
                        nets: Array.from(sel.options).map(o => o.value), disabled: document.getElementById('start').disabled,
                        need: document.getElementById('need').innerText};""", shot=f"tv-setup-page-{scheme}.png")
            self.assertFalse(got["overflow"], "no sideways scrolling on a phone")
            self.assertEqual(got["nets"], ["", "Club", "Range", "__other__"])
            self.assertTrue(got["disabled"])
            self.assertIn("the FeT Monitor's address", got["need"])
        got = self.look(url, (390, 844), "light", """
            for (let i = 0; i < 60 && !document.getElementById('start'); i++) await sleep(50);
            const set = (id, v) => { const el = document.getElementById(id); el.value = v; el.dispatchEvent(new Event(el.tagName === 'SELECT' ? 'change' : 'input', {bubbles: true})); };
            set('country', 'US'); set('ssid', 'Club'); set('psk', 'club-pass'); set('monitor', 'http://192.168.1.20:8080/%s'); set('tz', 'America/Chicago');
            await sleep(100);
            return {disabled: document.getElementById('start').disabled, need: document.getElementById('need').innerText};""" % self.code)
        self.assertFalse(got["disabled"], got["need"])
        self.assertIn("goes away for up to a minute", got["need"])


if __name__ == "__main__":
    unittest.main()
