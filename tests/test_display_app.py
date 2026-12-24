"""FeT Display's own loop (firmware/display/lib/app.py) under MicroPython with stand-in hardware: what it shows when a
coach asks, and what its buttons send. Skipped without `micropython`."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MP = shutil.which("micropython")

FAKES = {
    "machine": """
class Pin:
    IN = OUT = PULL_UP = 0
    def __init__(self, *a, **k): pass
    def __call__(self, *a): return 1
class Timer:
    ONE_SHOT = 0
    def __init__(self, *a): pass
class SPI:
    def __init__(self, *a, **k): pass
    def write(self, b): pass
    def write_readinto(self, a, b): pass
SoftSPI = SPI
def reset(): raise SystemExit
""",
    "network": """
STA_IF = 0
class WLAN:
    def __init__(self, *a): self.up = True
    def active(self, *a): return True
    def config(self, *a): return b"\\x00\\x00\\x00\\xaa\\xaa\\xaa"
    def isconnected(self): return self.up
""",
    "config": """
class QuickBoot:
    def on_boot(self): return False
    def tick(self): pass
def load(): return None
def save(c): pass
""",
    "wifi": """
def awake(sta): pass
def rssi(sta): return -40
def signal_text(sta): return ""
""",
    "ota": "def supported(): return False\ndef confirm(): pass\n",
    "portal": "",
    "xpt2046": """
class Touch:
    at = None                      # where the finger is, until it is lifted
    def point(self):
        p, Touch.at = Touch.at, None
        return p
    def pressed(self): return False
""",
    "client": """
import asyncio
WAIT_S = 0
class NotAssigned(Exception): pass
script = None
class Client:
    def __init__(self, *a, **k): self.token, self.ota = "t", None
    async def view(self, rev, wait): return await script.view()
    async def act(self, action, **kw): return script.act(action, kw)
""",
}

RUN = r"""
import sys, asyncio
sys.path.insert(0, %r)
sys.path.insert(0, %r)
import client, xpt2046, target
src = open(%r).read().rstrip()
assert src.endswith("\nrun()")                        # the display starts itself: left out here
app = {"__name__": "app"}
exec(src[:-5], app)

drawn = []
for name in ("coach_screen", "signin_screen", "target_with_button", "sights"):
    real = getattr(target, name)
    def wrap(*a, _real=real, _name=name, **k):
        out = _real(*a, **k)
        drawn.append((_name, [b[4] for b in out]))
        return out
    setattr(target, name, wrap)

def view(rev, coach, count=3, url=None):
    return {"rev": rev, "server_time_ms": 1000, "coach": coach, "target": {"lane": 1, "name": "Lane 1", "online": True},
            "athlete": None, "signin_url": url, "claim": None, "can_sign_out": False, "match": None, "sights": None,
            "mode": "practice", "kind": "practice", "count": count, "bull": 1, "bulls": 1, "last": None,
            "totals": {"shots": count, "score": "0", "x": 0, "misses": 0}, "shots": [],
            "face": {"id": "issf-ar10", "rings": [{"value": 10 - i, "dia_mm": 0.5 + 5 * i} for i in range(10)],
                     "black_mm": 30.5, "projectile_mm": 4.5, "ring_mm": 2.5}}

YES, NO, PANEL = (80, 190), (240, 190), (290, 218)
ASK = {"id": 7, "name": "rivera", "state": "requested"}
ON = {"id": 7, "name": "rivera", "state": "active"}

class Script:
    def __init__(self):
        self.sent, self.v = [], view("1", None, 0, "http://x/s")
    async def view(self):
        await asyncio.sleep_ms(30)
        return self.v
    def act(self, action, kw):
        self.sent.append((action, kw.get("coach_id")))
        self.v = view(str(len(self.sent) + 10), ON if action == "coach_yes" else None, 0, "http://x/s")
        return self.v

async def shown(name, keys=None):
    for _ in range(200):
        if drawn and drawn[-1][0] == name and (keys is None or drawn[-1][1] == keys):
            return
        await asyncio.sleep_ms(20)
    raise AssertionError(("never shown", name, keys, drawn[-4:]))

client.script = sc = Script()

async def drive():
    await shown("signin_screen")                         # an empty lane: sign in
    sc.v = view("2", ASK, 0, "http://x/s")
    await shown("coach_screen", ["coach_yes", "coach_no"])
    xpt2046.Touch.at = YES
    await shown("target_with_button", ["coach_end"])     # connected: the target, not the sign-in screen again
    xpt2046.Touch.at = PANEL
    await shown("signin_screen")                         # ended: the empty lane again
    sc.v = view("3", ASK)
    await shown("coach_screen")
    xpt2046.Touch.at = NO
    await shown("signin_screen")
    sc.v = view("4", ASK)
    await shown("coach_screen")
    sc.v = view("5", None)                               # lapsed: back without a press
    await shown("target_with_button")
    assert sc.sent == [("coach_yes", 7), ("coach_end", None), ("coach_no", 7)], sc.sent
    app["sta"].up = False
    print("OK")

real_run = asyncio.run
def run(main):
    async def both():
        task = asyncio.create_task(main)
        await drive()
        await task
    real_run(both())
asyncio.run = run
app["paired"]({"server": "x", "token": "t"})
"""


@unittest.skipUnless(MP, "micropython not installed")
class CoachOnTheDisplay(unittest.TestCase):
    def test_ask_yes_end_no_and_lapse(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, code in FAKES.items():
                Path(tmp, name + ".py").write_text(code)
            Path(tmp, "run.py").write_text(RUN % (str(ROOT / "firmware/display/lib"), tmp, str(ROOT / "firmware/display/lib/app.py")))   # the fakes come first
            r = subprocess.run([MP, "-X", "heapsize=16m", str(Path(tmp, "run.py"))], capture_output=True, text=True, timeout=120)
            self.assertEqual(r.stdout.strip().splitlines()[-1:], ["OK"], r.stdout[-1500:] + r.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
