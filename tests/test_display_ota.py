"""FeT Display updates over WiFi, pushed from Range Control (firmware/display/lib/ota.py, fetserver/lanedisplays.py):
the offer signed with the display's own token, the real server's download written by the display's own code into a
stand-in app slot, never during a match, only to displays with two app slots; and a kit trimming its sent shots."""
import asyncio
import hashlib
import os
import tempfile
import threading
import unittest
import urllib.request

from fetserver.displayfw import DisplayFirmwareStore, ota_app
from tests.test_display_forward import Lines, ev, forward, kit, _load
from tests.test_lanedisplays import Http

ota = _load("ota")


def image(version="0.3.0", slots=True, size=0x30000):
    """A merged image as build.py makes it: boot loader, partition table at 0x8000, the app at 0x10000."""
    d = bytearray(b"\xff" * (0xF000 + size))
    d[0], d[12:14] = 0xE9, b"\0\0"
    names = [b"nvs", b"otadata", b"ota_0", b"ota_1"] if slots else [b"nvs", b"factory"]
    for i, name in enumerate(names):
        d[0x7000 + 32 * i:0x7000 + 32 * i + 32] = b"\xaa\x50" + bytes(10) + name.ljust(16, b"\0") + bytes(4)
    app = bytearray(os.urandom(size))
    mark = b"fet-display/" + version.encode() + b"\0"
    app[0], app[100:100 + len(mark)] = 0xE9, mark
    d[0xF000:] = app
    return bytes(d)


class Slot:
    def __init__(self, blocks=0x1B0000 // 4096):
        self.blocks, self.data = blocks, {}

    def ioctl(self, op, arg):
        return self.blocks

    def writeblocks(self, n, buf):
        self.data[n] = bytes(buf)


class Signing(unittest.TestCase):
    def test_hmac_and_the_offer(self):
        import hmac
        for key in ("k", "fetd_" + "x" * 32, "y" * 100):
            self.assertEqual(ota.hmac_sha256(key, "text"), hmac.new(key.encode(), b"text", hashlib.sha256).hexdigest())
        info = {"version": "0.3.0", "size": 10, "sha256": "ab"}
        info["mac"] = ota.hmac_sha256("fetd_t", ota.signed_text("0.3.0", 10, "ab"))
        self.assertTrue(ota.genuine(info, "fetd_t"))
        for bad in (dict(info, size=11), dict(info, version="0.3.1"), dict(info, sha256="cd"), {}):
            self.assertFalse(ota.genuine(bad, "fetd_t"))
        self.assertFalse(ota.genuine(info, "fetd_other"))

    def test_only_an_image_with_two_slots(self):
        self.assertIsNone(ota_app(image(slots=False)))
        self.assertEqual(ota_app(image())[:1], b"\xe9")

    def test_the_slot_writer(self):
        data = os.urandom(10_000)
        w = ota.Writer(Slot(), len(data), hashlib.sha256(data).hexdigest())
        for i in range(0, len(data), 333):
            w.write(data[i:i + 333])
        w.finish()
        self.assertEqual(b"".join(w.part.data[i] for i in range(3))[:10_000], data)
        for data_in, why in ((data[:-1], "cut short"), (data[:-1] + b"?", "damaged")):
            w = ota.Writer(Slot(), len(data), hashlib.sha256(data).hexdigest())
            w.write(data_in)
            with self.assertRaisesRegex(ValueError, why):
                w.finish()
        with self.assertRaisesRegex(ValueError, "fit"):
            ota.Writer(Slot(blocks=1), 5000, "")


class Pushed(Http):
    test_pair_approve_view_act = None          # the routes themselves are tested there

    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ld = self.core.lane_displays
        self.ld.images = self.images = DisplayFirmwareStore(tmp.name)
        p = self.ld.pair("cyd-7e08f8", "0.3.0")
        self.did = self.ld.approve(p["code"], "lane-1")["id"]
        self.token = p["token"]

    def view(self, fw="0.3.0", state="ready"):
        h = {"Authorization": "Bearer " + self.token, "X-FET-Display-FW": fw}
        if state:
            h["X-FET-Display-OTA"] = state
        return self.req("/api/v1/display/view", headers=h)[1]

    def row(self):
        return self.ld.list()["displays"][0]["update"]

    def test_pushed_downloaded_and_over_when_it_runs(self):
        meta = self.images.add(image("0.3.1"))
        self.assertNotIn("update", self.view(), "nothing until Range Control asks")
        self.assertTrue(self.row()["can"])
        self.assertEqual(self.ld.update(), 1)
        info = self.view()["update"]
        self.assertTrue(ota.genuine(info, self.token))
        slot = Slot()
        port = self.srv.server_address[1]
        asyncio.run(ota.download("127.0.0.1", port, self.token, info, slot))
        app = ota_app(self.images.path(meta["sha256"]).read_bytes())
        self.assertEqual(b"".join(slot.data[i] for i in sorted(slot.data))[:len(app)], app)
        with self.assertRaisesRegex(ValueError, "signed"):
            asyncio.run(ota.download("127.0.0.1", port, "fetd_other", info, Slot()))
        self.assertNotIn("update", self.view(fw="0.3.1"), "it runs the new version: done")
        self.assertEqual((self.row()["asked"], self.row()["failed"]), (False, False))
        with self.assertRaises(urllib.error.HTTPError):
            urllib.request.urlopen(urllib.request.Request(self.base + "/api/v1/display/firmware",
                                                          headers={"Authorization": "Bearer " + self.token}))

    def test_a_failure_is_shown_and_not_offered_again_by_itself(self):
        self.images.add(image("0.3.1"))
        self.view()
        self.ld.update(self.did)
        sha = self.view()["update"]["sha256"]
        self.assertNotIn("update", self.view(state="failed:" + sha[:12]))
        self.assertEqual((self.row()["asked"], self.row()["failed"]), (False, True))
        self.ld.update(self.did)
        self.assertIn("update", self.view(), "asked again")

    def test_who_cannot_and_never_in_a_match(self):
        from fetserver.lanedisplays import DisplayError
        with self.assertRaisesRegex(DisplayError, "GitHub"):
            self.ld.update()
        self.images.add(image("0.3.1"))
        self.view(state=None)                  # no two slots (an old layout): USB first
        self.assertEqual((self.row()["can"], self.row()["usb_first"]), (False, True))
        with self.assertRaisesRegex(DisplayError, "USB"):
            self.ld.update()
        self.view()
        self.ld.update()
        self.ld._match_running = lambda: True
        self.assertNotIn("update", self.view(), "a match started: not offered")
        with self.assertRaisesRegex(DisplayError, "match"):
            self.ld.update()


class Trim(Lines):
    test_what_is_sent_and_the_time = test_where_it_stands_across_restarts = None

    def test_only_sent_lines_go_and_repeats_are_still_known(self):
        self.store.put("fet-a", 3, 1, [ev(i) for i in range(1, 41)])
        f = self.fw()
        self.assertFalse(f.trim(self.store, at=10, keep=0), "nothing sent yet: nothing goes")
        lines, end = f.batch()                                  # 1..20 answered
        f.done(end, {"acked": [], "rejected": []})
        self.assertFalse(f.trim(self.store, at=10 ** 9), "not large yet")
        self.assertTrue(f.trim(self.store, at=10, keep=0))
        self.assertEqual([x["seq"] for x in self.fw().batch()[0]], list(range(21, 41)), "the unsent ones, all of them")
        again = kit.Store(self.log, cyd_boot=10)
        self.assertTrue(again.has("fet-a", 3, 1), "a deleted shot sent again by the target is still known")
        acked, _, new = again.put("fet-a", 3, 2, [ev(1), ev(41)])
        self.assertEqual((len(acked), [r["q"] for r in new]), (2, [41]))

    def test_it_keeps_the_newest(self):
        self.store.put("fet-a", 3, 1, [ev(i) for i in range(1, 41)])
        f = self.fw()
        f.done(os.path.getsize(self.log), {"acked": [], "rejected": []})
        size = os.path.getsize(self.log)
        self.assertTrue(f.trim(self.store, at=10, keep=size // 2))
        left = os.path.getsize(self.log)
        self.assertTrue(size // 2 <= left < size // 2 + 400, left)
        self.assertEqual(f.batch()[0], [], "all that is left was sent")


if __name__ == "__main__":
    unittest.main()
