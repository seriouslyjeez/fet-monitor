"""Another lane's noise is not a shot (range data 2026-12-27): a FeT target miss heard by one or two microphones at
the moment a neighbour is heard by more is kept apart, and the neighbour's shot says it was heard next door."""
import unittest

from fetcore.shotsolve import forward
from tests.test_target_server import GEOM, KEY, Base, hello, shot

LOUD = forward(3.0, 4.0, GEOM, 20.0)


class Echoes(Base):
    def setUp(self):
        super().setUp()
        self.core.add_target_key(KEY, "test")
        self.now = 1_800_000_000_000
        self.core.now_ms = lambda: self.now
        for dev in ("a", "b"):
            self.send("target_hello", hello(3), dev)

    def fire(self, dev, at_ms, mask=15):
        """A shot heard at at_ms after the start of the test."""
        self.seq += 1
        up = 100_000 + at_ms
        self.now = 1_800_000_000_000 + at_ms
        r = self.core.handle_events({"device_id": dev, "boot_count": 1, "uptime_ms": up,
                                     "events": [{"seq": self.seq, "type": "target_shot", "uptime_ms": up,
                                                 "raw": shot(self.seq, LOUD, mask=mask)}]})
        self.assertEqual(len(r["acked"]), 1, r)

    def rows(self, table, dev):
        return self.core.db.conn().execute(f"SELECT * FROM {table} WHERE device_id=? ORDER BY event_ms", (dev,)).fetchall()

    def checks(self, dev):
        c = self.core.db.conn()
        return list(self.core._checks(c, self.rows("shots", dev)[0]["series_id"])[0].values())

    def test_after_the_shot(self):
        self.fire("a", 1000)
        self.fire("b", 1085, mask=4)
        self.assertEqual(len(self.rows("shots", "b")), 0)
        (e,) = self.rows("echoes", "b")
        self.assertEqual((e["mic_mask"], e["source_device"]), (4, "a"))
        self.assertIn("heard this shot", self.checks("a")[0])

    def test_before_the_shot_and_the_numbers_close_up(self):
        self.fire("b", 500, mask=4)                     # nothing next door: a miss like any other
        self.fire("b", 1000, mask=4)                    # the echo, delivered first
        self.fire("b", 5000)
        self.assertEqual([r["series_no"] for r in self.rows("shots", "b")], [1, 2, 3])
        self.fire("a", 1085)
        self.assertEqual([(r["series_no"], r["is_miss"]) for r in self.rows("shots", "b")], [(1, 1), (2, 0)])
        (e,) = self.rows("echoes", "b")
        self.assertIsNotNone(e["series_id"])
        self.assertIn("heard this shot", self.checks("a")[0])

    def test_what_is_not_an_echo(self):
        self.fire("a", 1000)
        self.fire("b", 1151, mask=4)                    # too long after
        self.fire("b", 1010, mask=7)                    # heard by three: not an echo
        self.fire("a", 3000, mask=4)                    # nobody else at that moment
        self.fire("a", 6000, mask=4)
        self.fire("b", 6050, mask=4)                    # two faint ones: neither explains the other
        self.assertEqual([dict(r) for d in "ab" for r in self.rows("echoes", d)], [])

    def test_its_own_target_is_not_next_door(self):
        self.fire("a", 1000)
        self.fire("a", 1085, mask=4)
        self.assertEqual(len(self.rows("shots", "a")), 2)

    def test_in_a_match_it_is_flagged_for_the_officer(self):
        from fetcore.matchengine import _check
        from fetcore.rules import guidance
        why, code, pair = _check({"id": 1, "event_ms": 5000, "misfit_um": 100, "echoed": 1}, [], None)
        self.assertEqual((code, pair), ("neighbour", None))
        self.assertIn("faceplate", why)
        g = guidance(code, "record", "scored", "issf")
        self.assertIsNone(g["suggest"], "the officer looks at the target")
        self.assertIn("faceplate", g["text"])


if __name__ == "__main__":
    unittest.main()
