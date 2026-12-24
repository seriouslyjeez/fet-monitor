"""A shot placed far off the face (a pellet grazing the face plate) is a miss: more than two ring widths beyond the
lowest ring's reach (user 2026-12-24). It scores 0 as before, and is now marked a miss, so it is not drawn."""
import unittest

from fetcore import faces as F
from tests.test_control import CtlCase


class Limit(unittest.TestCase):
    def test_air_rifle_limit_is_30_mm(self):
        f = F.face("issf-ar10")          # 45.5 mm ring 1 + 4.5 mm pellet: reach 25 mm; two 2.5 mm rings more
        self.assertFalse(F.off_card(f, 3000, 0))
        self.assertTrue(F.off_card(f, 3001, 0))
        self.assertFalse(F.off_card(f, 0, -3000))
        self.assertTrue(F.off_card(f, 2122, 2122))

    def test_every_face_is_exact_at_its_limit(self):
        for f in F.FACES.values():
            lim = F.reach(f, f.lowest) + F.OFF_CARD_RINGS * f.ring_step
            inside = lim // F.TU_PER_H
            self.assertFalse(F.off_card(f, inside, 0), f.id)
            self.assertTrue(F.off_card(f, inside + 1, 0), f.id)
            self.assertEqual(F.score(f, inside + 1, 0), F.MISS, f.id)

    def test_the_series_projectile(self):
        f = F.face("issf-ar10")
        self.assertTrue(F.off_card(f, 2990, 0, F.mm("4.0")))


class Stored(CtlCase):
    def rows(self):
        return self.core.db.conn().execute("SELECT is_miss, tenths, x_h, ax_h FROM shots ORDER BY id").fetchall()

    def test_far_off_is_a_miss_and_keeps_what_was_heard(self):
        self.shoot(1_000, "30.00", "0.00")
        self.shoot(2_000, "30.01", "0.00")
        near, far = self.rows()
        self.assertEqual((near["is_miss"], near["tenths"], near["ax_h"]), (0, 0, 3000))
        self.assertEqual((far["is_miss"], far["tenths"], far["x_h"], far["ax_h"]), (1, 0, 3001, None))
        self.assertEqual(self.target()["view"]["agg"]["misses"], 1)


if __name__ == "__main__":
    unittest.main()
