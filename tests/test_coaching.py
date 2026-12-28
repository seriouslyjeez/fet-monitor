"""A coach connects to a lane only with a Yes from the lane, and keeps it only while the rules hold (coaching.py)."""
import http.client
import json
import threading
import unittest
from pathlib import Path

from fetserver.admin import Admin
from fetserver.coaching import IDLE_MS, REQUEST_MS
from fetserver.core import BadRequest, Core, Forbidden, NotFound
from fetserver.db import Database
from fetserver.server import make_server
from tests.test_athletes import Case
from tests.test_control import ALICE, BOB, CtlCase


class Coach(CtlCase):
    def setUp(self):
        super().setUp()
        self.co = self.core.coaching
        self.core.acquire_control("a1", ALICE, "Alice")

    def keep(self):                                      # the lane page renews its control as time passes
        self.core.acquire_control("a1", ALICE, "Alice")

    def connect(self, coach="rivera"):
        self.co.ask(coach, "a1")
        self.co.answer("a1", ALICE, self.target()["coaching"]["id"], True)

    def open(self):
        return self.target()["coaching"]

    def test_nothing_before_yes(self):
        self.assertEqual(self.co.ask("rivera", "a1"), {"state": "requested"})
        self.assertEqual((self.open()["coach"], self.open()["state"]), ("rivera", "requested"))
        for act in (lambda: self.co.view("rivera", "a1"), lambda: self.co.mode("rivera", "a1", "practice", True),
                    lambda: self.co.sights("rivera", "a1", "start")):
            with self.assertRaises(Forbidden):
                act()
        self.co.answer("a1", ALICE, self.open()["id"], True)
        self.assertEqual(self.co.view("rivera", "a1")["mode"], "practice")

    def test_the_ten_and_the_stats(self):
        self.connect()
        self.assertEqual(self.co.view("rivera", "a1")["view"]["ten"], [])
        for i in range(10):
            self.shoot(1000 * (i + 1), x="2.00", y="1.00")
        v = self.co.view("rivera", "a1")["view"]
        self.assertEqual(len(v["ten"]), 10)
        self.assertEqual((v["stats"]["gap_last_ms"], v["stats"]["gap_avg_ms"]), (1000, 1000))
        self.assertEqual(v["stats"]["average"], round(v["agg"]["decimal"] / 10, 2))
        self.shoot(14_000, x="-3.00", y="0.00")            # the 11th: a new ten, one shot: no centre yet
        v = self.co.view("rivera", "a1")["view"]
        self.assertEqual(([s["n"] for s in v["ten"]], v["center"], v["stats"]["gap_last_ms"]), ([11], None, 4000))
        self.shoot(15_000, x="-5.00", y="2.00")
        self.assertEqual(self.co.view("rivera", "a1")["view"]["center"], [-4.0, 1.0])
        self.co.mode("rivera", "a1", "practice", True)
        v = self.co.view("rivera", "a1")["view"]
        self.assertEqual((v["ten"], v["center"], v["stats"]["average"]), ([], None, None))

    def test_the_group_centre_is_the_coach_s_switch(self):
        with self.assertRaises(Forbidden):
            self.co.center("rivera", "a1", True)
        self.connect()
        self.assertFalse(self.co.view("rivera", "a1")["center_on"])
        self.co.center("rivera", "a1", True)
        self.assertTrue(self.co.view("rivera", "a1")["center_on"])
        with self.assertRaises(Forbidden):
            self.co.center("kim", "a1", False)
        self.co.center("rivera", "a1", False)
        self.assertFalse(self.co.view("rivera", "a1")["center_on"])
        self.co.center("rivera", "a1", True)
        self.co.end("rivera", "a1")
        self.connect()
        self.assertFalse(self.co.view("rivera", "a1")["center_on"], "gone with the connection")

    def test_no(self):
        self.co.ask("rivera", "a1")
        self.co.answer("a1", ALICE, self.open()["id"], False)
        self.assertIsNone(self.open())
        with self.assertRaises(Forbidden):
            self.co.view("rivera", "a1")

    def test_only_the_lane_holder_answers_and_only_that_request(self):
        self.co.ask("rivera", "a1")
        with self.assertRaises(Forbidden):
            self.co.answer("a1", BOB, self.open()["id"], True)
        with self.assertRaises(NotFound):
            self.co.answer("a1", ALICE, self.open()["id"] + 1, True)

    def test_an_empty_lane_cannot_be_asked(self):
        self.core.release_control("a1", ALICE)
        with self.assertRaises(Forbidden):
            self.co.ask("rivera", "a1")

    def test_one_coach_per_lane(self):
        self.connect()
        with self.assertRaises(Forbidden):
            self.co.ask("kim", "a1")
        with self.assertRaises(Forbidden):
            self.co.view("kim", "a1")
        self.assertFalse(self.co.end("kim", "a1"))
        self.assertEqual(self.co.lanes("kim")[0]["state"], "busy")

    def test_a_request_lapses(self):
        self.co.ask("rivera", "a1")
        sid = self.open()["id"]
        self.at(REQUEST_MS - 1)
        self.keep()
        self.assertIsNotNone(self.open())
        self.at(REQUEST_MS)
        self.assertIsNone(self.open())
        with self.assertRaises(NotFound):
            self.co.answer("a1", ALICE, sid, True)

    def test_idle_counts_from_the_last_shot_or_coach_action(self):
        self.connect()
        self.shoot(1_000_000)
        self.at(1_000_000 + IDLE_MS - 1)
        self.co.view("rivera", "a1")                     # looking is not an action
        self.at(1_000_000 + IDLE_MS)
        with self.assertRaises(Forbidden):
            self.co.view("rivera", "a1")

    def test_a_coach_action_keeps_it(self):
        self.connect()
        self.at(IDLE_MS - 1)
        self.co.mode("rivera", "a1", "sighter")
        self.at(2 * IDLE_MS - 2)
        self.co.view("rivera", "a1")

    def test_shooter_ends_it_and_the_sights_go_too(self):
        self.connect()
        self.co.sights("rivera", "a1", "start")
        self.assertIsNotNone(self.core.sights_state(self.core.db.conn(), "a1"))
        with self.assertRaises(Forbidden):
            self.co.dismiss("a1", BOB)
        self.assertTrue(self.co.dismiss("a1", ALICE))
        self.assertIsNone(self.core.sights_state(self.core.db.conn(), "a1"))
        with self.assertRaises(Forbidden):
            self.co.sights("rivera", "a1", "start")

    def test_the_coach_sends_their_own_clicks(self):
        self.connect()
        self.co.sights("rivera", "a1", "start", 4)
        for i in range(6):
            self.shoot(1_000 * (i + 1), "-4.00", "-4.00")
        self.assertEqual(self.co.view("rivera", "a1")["sights"]["suggested"], {"x": 6, "y": 6})
        self.assertNotIn("suggested", self.core.sights_state(self.core.db.conn(), "a1"))   # nothing for the display
        computed = self.co.sights("rivera", "a1", "show")["clicks"]
        self.assertEqual(computed, {"x": 6, "y": 6})
        self.assertEqual(self.co.sights("rivera", "a1", "show", clicks={"x": 5, "y": 7})["clicks"], {"x": 5, "y": 7})
        self.assertEqual(self.co.sights("rivera", "a1", "show")["clicks"], computed)
        for bad in ({"x": 1}, {"x": 1.5, "y": 1}, {"x": True, "y": 1}, {"x": 999, "y": 0}):
            with self.assertRaises(BadRequest):
                self.co.sights("rivera", "a1", "show", clicks=bad)

    def test_no_match_modes(self):
        self.connect()
        with self.assertRaises(BadRequest):
            self.co.mode("rivera", "a1", "record")

    def test_a_match_ends_it(self):
        self.connect()
        real = self.core.matches.lock_of
        self.core.matches.lock_of = lambda c, d: "Club match"
        with self.assertRaises(Forbidden):
            self.co.view("rivera", "a1")
        with self.assertRaises(Forbidden):
            self.co.ask("rivera", "a1")
        self.co.tick()
        self.core.matches.lock_of = real
        self.assertIsNone(self.open())                   # ended for good, not paused

    def test_another_athlete_signing_in_ends_it(self):
        self.connect()
        with self.core.db.write() as c:
            c.execute("INSERT INTO athlete_sessions (device_id, athlete_id, name, public_name, via, started_ms, last_ms) "
                      "VALUES ('a1', 7, 'N', 'N', 'staff', ?, ?)", (self.clock.t, self.clock.t))
        with self.assertRaises(Forbidden):
            self.co.view("rivera", "a1")

    def test_a_restart_ends_it(self):
        self.connect()
        again = Core(self.core.db, now_ms=self.clock)
        self.assertIsNone(again.list_targets()[0]["coaching"])


class History(CtlCase):
    def setUp(self):
        super().setUp()
        self.co = self.core.coaching
        self.core.acquire_control("a1", ALICE, "Alice")

    def connect(self):
        self.co.ask("rivera", "a1")
        self.co.answer("a1", ALICE, self.target()["coaching"]["id"], True)

    def series(self):
        return self.co.view("rivera", "a1")["history"]

    def test_with_nobody_signed_in_only_what_was_shot_since_the_connection(self):
        self.shoot(1_000)
        before = self.target()["series_id"]
        self.core.set_mode("a1", "", "practice", new_series=True, admin=True)
        self.at(2_000)
        self.connect()
        self.assertEqual(self.series(), [])
        with self.assertRaises(Forbidden):
            self.co.series("rivera", "a1", before)
        self.shoot(3_000, "1.00", "0.00")
        h = self.series()
        self.assertEqual([(x["kind"], x["count"], x["size_mm"]) for x in h], [("practice", 1, None)])
        self.assertEqual(self.co.series("rivera", "a1", h[0]["id"])["count"], 1)

    def test_an_ammo_test_with_its_label_and_group(self):
        self.connect()
        self.co.mode("rivera", "a1", "ammo", True, "R10 lot 4421")
        self.shoot(1_000, "0.00", "0.00")
        self.shoot(2_000, "3.00", "0.00")
        h = self.series()[0]
        self.assertEqual((h["kind"], h["label"], h["total"], h["count"]), ("ammo", "R10 lot 4421", None, 2))
        self.assertAlmostEqual(h["size_mm"], self.co.view("rivera", "a1")["view"]["ammo"]["size_mm"])
        self.shoot(3_000, "6.00", "0.00")                 # the summary follows the new shot
        self.assertEqual(self.series()[0]["count"], 3)

    def test_nothing_before_yes(self):
        self.shoot(1_000)
        self.co.ask("rivera", "a1")
        self.assertEqual(self.co.history(self.core.db.conn(), self.co._current(self.core.db.conn(), "a1", self.clock.t)), [])
        with self.assertRaises(Forbidden):
            self.co.series("rivera", "a1", self.target()["series_id"])


class Display(CtlCase):
    """A lane with a display: only the display says yes."""

    def setUp(self):
        super().setUp()
        self.co, self.ld = self.core.coaching, self.core.lane_displays
        _, self.token = self.ld.program("cyd-aaaaaa", "a1")
        self.core.acquire_control("a1", ALICE, "Alice")

    def seen(self, fw="0.4.0"):
        self.ld.auth(self.token, fw=fw)
        return self.ld.view(self.ld.auth(self.token))["coach"]

    def press(self, action, **kw):
        return self.ld.act(self.token, dict(kw, action=action))

    def test_the_display_says_yes_and_ends_it(self):
        self.seen()
        self.co.ask("rivera", "a1")
        c = self.seen()
        self.assertEqual((c["name"], c["state"]), ("rivera", "requested"))
        with self.assertRaises(Forbidden):               # not the lane's page, even with control
            self.co.answer("a1", ALICE, c["id"], True)
        self.assertEqual(self.press("coach_yes", coach_id=c["id"])["coach"]["state"], "active")
        self.co.view("rivera", "a1")
        self.assertIsNone(self.press("coach_end")["coach"])
        with self.assertRaises(Forbidden):
            self.co.view("rivera", "a1")

    def test_no_on_the_display_and_from_the_page(self):
        self.seen()
        self.co.ask("rivera", "a1")
        self.assertIsNone(self.press("coach_no", coach_id=self.seen()["id"])["coach"])
        self.co.ask("rivera", "a1")
        self.co.answer("a1", ALICE, self.seen()["id"], False)     # refusing from the page is always allowed
        self.assertIsNone(self.seen())

    def test_the_display_gets_the_ten_and_the_centre_only_when_shown(self):
        self.seen(fw="0.4.1")
        self.co.ask("rivera", "a1")
        self.press("coach_yes", coach_id=self.seen(fw="0.4.1")["id"])
        self.shoot(1000, x="2.00", y="1.00")
        self.shoot(2000, x="4.00", y="3.00")
        view = lambda: self.ld.view(self.ld.auth(self.token))
        self.assertEqual((len(view()["ten"]), view()["center"]), (2, None))
        rev = view()["rev"]
        self.co.center("rivera", "a1", True)
        v = view()
        self.assertEqual(v["center"], {"x_h": 300, "y_h": 200})
        self.assertNotEqual(v["rev"], rev, "the display is told at once")
        self.press("coach_end")
        self.assertIsNone(view()["center"])

    def test_a_stale_yes(self):
        self.seen()
        self.co.ask("rivera", "a1")
        with self.assertRaises(ValueError):
            self.press("coach_yes", coach_id=self.seen()["id"] + 1)

    def test_an_old_or_absent_display_cannot_be_asked(self):
        for fw, word in ((None, "off"), ("0.3.0", "0.4.0")):
            if fw:
                self.seen(fw)
            with self.assertRaisesRegex(Forbidden, word):
                self.co.ask("rivera", "a1")
        self.seen()
        self.at(61_000)
        with self.assertRaisesRegex(Forbidden, "off"):
            self.co.ask("rivera", "a1")

    def test_no_control_needed_with_a_display(self):
        self.core.release_control("a1", ALICE)
        self.seen()
        self.assertEqual(self.co.ask("rivera", "a1"), {"state": "requested"})


class Http(CtlCase):
    def setUp(self):
        super().setUp()
        dir_ = Path(self.tmp.name)
        self.core.matches.set_user("rivera", "coach", "coach-password")
        self.core.matches.set_user("dee", "director", "director-password")
        self.server = make_server(self.core, "t" * 32, "127.0.0.1", 0, admin=Admin(dir_))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def req(self, method, path, body=None, cookie=None, header=True):
        h = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        self.addCleanup(h.close)
        headers = {"Content-Type": "application/json"}
        if header:
            headers["X-FET-Admin"] = "1"
        if cookie:
            headers["Cookie"] = cookie
        h.request(method, "/api/v1" + path, json.dumps(body) if body is not None else None, headers)
        r = h.getresponse()
        return r.status, json.loads(r.read() or b"{}"), (r.getheader("Set-Cookie") or "").split(";")[0]

    def login(self, name, password, where="coach"):
        return self.req("POST", f"/{where}/login", {"username": name, "password": password})

    def test_one_sign_in_opens_what_the_roles_allow(self):
        self.core.matches.set_user("jo", ["director", "coach"], "several-roles")
        status, _, ck = self.req("POST", "/session/login", {"username": "jo", "password": "several-roles"})
        self.assertEqual((status, ck.split("=")[0]), (200, "fet_staff"))
        me = self.req("GET", "/session", cookie=ck)[1]
        self.assertEqual((me["user"], me["roles"], me["can"]), ("jo", ["coach", "director"], {"range": False, "match": True, "coach": True}))
        self.assertEqual(self.req("GET", "/match/formats", cookie=ck)[0], 200)
        self.assertEqual(self.req("GET", "/coach/lanes", cookie=ck)[0], 200)
        self.assertEqual(self.req("GET", "/admin/targets", cookie=ck)[0], 401)
        self.core.matches.set_user("jo", ["officer"])                       # roles changed: at once, without signing in again
        self.assertEqual(self.req("GET", "/coach/lanes", cookie=ck)[0], 401)
        self.core.matches.set_user("jo", ["manager"])                       # a Range Manager may coach too
        self.assertEqual(self.req("GET", "/coach/lanes", cookie=ck)[0], 200)
        self.assertEqual(self.req("GET", "/admin/targets", cookie=ck)[0], 200)
        self.assertEqual(self.req("GET", "/match/formats", cookie=ck)[0], 200)
        self.assertEqual(self.req("GET", "/session", cookie=ck, header=False)[0], 403)
        self.assertEqual(self.req("POST", "/session/logout", {}, ck)[0], 200)
        self.assertFalse(self.req("GET", "/session", cookie=ck)[1]["signed_in"])

    def test_the_group_centre_over_http(self):
        self.core.acquire_control("a1", ALICE, "Alice")
        _, _, ck = self.login("rivera", "coach-password")
        self.assertEqual(self.req("POST", "/coach/lanes/a1/center", {"on": True}, ck)[0], 403)
        self.req("POST", "/coach/lanes/a1/ask", {}, ck)
        self.core.coaching.answer("a1", ALICE, self.target()["coaching"]["id"], True)
        self.assertEqual(self.req("POST", "/coach/lanes/a1/center", {"on": True}, ck)[1], {"center_on": True})
        self.assertTrue(self.req("GET", "/coach/lanes/a1", cookie=ck)[1]["center_on"])

    def test_a_role_you_do_not_have_opens_nothing(self):
        _, _, dee = self.login("dee", "director-password")
        self.assertEqual(self.req("GET", "/coach/lanes", cookie=dee)[0], 401)
        _, _, coach = self.login("rivera", "coach-password")
        self.assertEqual(self.req("GET", "/match/formats", cookie=coach)[0], 401)
        self.assertEqual(self.req("GET", "/admin/targets", cookie=coach)[0], 401)
        self.assertEqual(self.req("GET", "/coach/lanes", cookie=coach, header=False)[0], 403)
        self.assertEqual(self.req("GET", "/coach/lanes", cookie=coach)[0], 200)
        self.assertEqual(self.login("rivera", "wrong-password")[0], 401)

    def test_the_own_photo_for_the_avatar(self):
        import base64
        admin, jpeg = self.server.admin, b"\xff\xd8\xff\xe0 a small photo"
        admin.dt_ok = lambda uid, role, since: True
        ck = "fet_staff=" + admin.dt_session({"user_id": 7, "photo": base64.b64encode(jpeg).decode()}, ["coach"], 0)
        url = self.req("GET", "/session", cookie=ck)[1]["photo"]
        self.assertTrue(url.startswith("/api/v1/session/photo?v="))
        def get(cookie):
            h = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
            self.addCleanup(h.close)
            h.request("GET", url, headers={"Cookie": cookie} if cookie else {})
            r = h.getresponse()
            return r.status, r.getheader("Content-Type"), r.read()
        self.assertEqual(get(ck), (200, "image/jpeg", jpeg))
        self.assertEqual(get(None)[0], 404, "nobody else's")
        for bad in (base64.b64encode(b"<svg onload=x>").decode(), "not base64 !", "A" * 200000, 7):
            ck = "fet_staff=" + admin.dt_session({"user_id": 7, "photo": bad}, ["coach"], 0)
            self.assertIsNone(self.req("GET", "/session", cookie=ck)[1]["photo"])

    def test_a_coach_signed_in_with_deeptens(self):
        admin, held = self.server.admin, {"coach"}
        admin.dt_ok = lambda uid, role, since: uid == 7 and role in held
        self.assertIsNone(admin.dt_session({"user_id": 7, "name": "Kim Coach"}, [], 0), "no role: no session")
        ck = "fet_staff=" + admin.dt_session({"user_id": 7, "name": "Kim Coach"}, ["coach"], 0)
        self.assertEqual(self.req("GET", "/session", cookie=ck)[1]["can"], {"range": False, "match": False, "coach": True})
        self.assertEqual(self.req("GET", "/coach/status", cookie=ck)[1], {"logged_in": True, "user": "Kim Coach"})
        self.core.acquire_control("a1", ALICE, "Alice")
        self.assertEqual(self.req("POST", "/coach/lanes/a1/ask", {}, ck)[1], {"state": "requested"})
        self.assertEqual(self.target()["coaching"]["coach"], "Kim Coach")
        # known by their deepTENS id: a parent's approval of this coach for a child applies here too
        self.assertEqual(self.core.db.conn().execute("SELECT coach FROM coach_sessions").fetchone()[0], "dt:7")
        self.assertEqual(self.req("GET", "/session", cookie=ck)[1]["photo"], None)
        held.clear()                                                        # the role was removed on deepTENS
        self.assertEqual(self.req("GET", "/coach/lanes", cookie=ck)[0], 401)

    def test_ask_answer_view_end(self):
        _, _, ck = self.login("rivera", "coach-password")
        self.core.acquire_control("a1", ALICE, "Alice")
        self.assertEqual(self.req("POST", "/coach/lanes/a1/ask", {}, ck)[1], {"state": "requested"})
        sid = self.core.list_targets()[0]["coaching"]["id"]
        self.assertEqual(self.req("POST", "/targets/a1/coach", {"client_id": BOB, "id": sid, "accept": True})[0], 403)
        self.assertEqual(self.req("POST", "/targets/a1/coach", {"client_id": ALICE, "id": sid, "accept": True})[0], 200)
        self.assertEqual(self.req("GET", "/coach/lanes/a1", cookie=ck)[0], 200)
        self.assertEqual(self.req("POST", "/targets/a1/coach/end", {"client_id": ALICE})[1], {"ended": True})
        self.assertEqual(self.req("GET", "/coach/lanes/a1", cookie=ck)[0], 403)

    def test_logging_out_ends_the_connections(self):
        _, _, ck = self.login("rivera", "coach-password")
        self.core.acquire_control("a1", ALICE, "Alice")
        self.req("POST", "/coach/lanes/a1/ask", {}, ck)
        self.req("POST", "/coach/logout", {}, ck)
        self.assertIsNone(self.core.list_targets()[0]["coaching"])
        self.assertEqual(self.req("GET", "/coach/lanes", cookie=ck)[0], 401)


if __name__ == "__main__":
    unittest.main()


class DeepTensCoach(Case):
    """A coach on deepTENS: asked and acted through the sign-in round; the same rules, checked here."""

    def setUp(self):
        super().setUp()
        self.core.acquire_control("lane-1", ALICE, "Alice")
        self.co, self.n = self.core.coaching, 0

    def coach(self, action, uid=9, **kw):
        self.n += 1
        lane = self.target()["lane"]
        self.fake.coach_actions.append(dict(kw, id=self.n, coach=uid, name="Kim Coach", lane=lane, action=action))
        self.step(3)
        self.step(3)
        ack = next(a for a in self.fake.coach_acks if a["id"] == self.n)
        return ack["ok"], ack["why"]

    def yes(self):
        self.co.answer("lane-1", ALICE, self.target()["coaching"]["id"], True)

    def lane(self):
        return next(x for x in self.dt.lanes_payload() if x["lane"] == self.target()["lane"])

    def test_ask_yes_act_end(self):
        self.assertEqual(self.coach("ask"), (True, ""))
        self.assertEqual(self.target()["coaching"]["coach"], "Kim Coach")
        c = self.lane()["coaching"]
        self.assertEqual((c["coach"], c["name"], c["state"]), (9, "Kim Coach", "requested"))
        self.assertEqual(self.coach("mode", mode="sighter")[0], False, "not before Yes")
        self.yes()
        self.assertEqual(self.coach("mode", mode="sighter"), (True, ""))
        self.assertEqual(self.target()["mode"], "sighter")
        self.assertEqual(self.coach("mode", uid=10, mode="practice")[0], False, "another coach")
        self.assertEqual(self.coach("sights", sights="start"), (False, self.fake.coach_acks[-1]["why"]))   # sighters: no sights
        self.coach("mode", mode="practice")
        self.assertEqual(self.coach("sights", sights="start", cpr=4), (True, ""))
        self.assertIn("sights", self.lane())
        self.assertEqual(self.coach("end"), (True, ""))
        self.assertIsNone(self.target()["coaching"])

    def test_the_group_centre_from_deeptens(self):
        self.coach("ask")
        self.assertFalse(self.coach("center", on=True)[0], "not before Yes")
        self.yes()
        self.assertEqual(self.coach("center", on=True), (True, ""))
        lane = self.lane()
        self.assertEqual((lane["center_on"], lane["center"]), (True, None))
        self.assertIn("stats", lane)

    def test_nothing_about_coaching_is_sent_unless_wanted(self):
        self.assertNotIn("coaching", self.lane())
        self.assertNotIn("coach_why_not", self.lane())
        self.fake.watch = True
        self.step(3)
        self.assertIn("coach_why_not", self.lane())

    def test_a_child_takes_only_an_approved_coach(self):
        self.a.sign_in("lane-1", {"athlete_id": 50, "name": "Kid Small", "public_name": "K. S.", "coaches": [9]}, "staff")
        self.core.acquire_control("lane-1", ALICE, "Alice")
        ok, why = self.coach("ask", uid=10)
        self.assertEqual((ok, "under 13" in why), (False, True))
        with self.assertRaisesRegex(Forbidden, "under 13"):
            self.co.ask("rivera", "lane-1")              # a local coach: the Monitor cannot know a parent approved
        self.assertIn("under 13", self.co.lanes("rivera")[0]["why_not"] or "")
        self.assertEqual(self.coach("ask", uid=9), (True, ""))

    def test_the_coach_sees_a_signed_in_athletes_public_name_only(self):
        self.a.pin_sign_in("lane-1", "123456", "2580")
        self.core.acquire_control("lane-1", ALICE, "Alice")
        row = lambda: next(x for x in self.co.lanes("rivera") if x["device_id"] == "lane-1")
        self.assertEqual(row()["athlete"], "J. S.")
        self.co.ask("rivera", "lane-1")
        self.yes()
        self.assertEqual(self.co.view("rivera", "lane-1")["athlete"], "J. S.")

    def test_a_child_nobody_approved(self):
        for garbled in ([], "9", None):
            self.a.sign_in("lane-1", {"athlete_id": 50, "name": "Kid", "public_name": "K.", "coaches": garbled}, "staff")
            self.assertFalse(self.coach("ask")[0], garbled)
            self.a.sign_out("lane-1", staff=True)

    def test_the_athletes_phone_says_yes(self):
        self.a.pin_sign_in("lane-1", "123456", "2580")
        self.coach("ask")
        sid = self.target()["coaching"]["id"]
        lane = self.target()["lane"]
        jo = {"athlete_id": 41, "name": "Jo Shot", "public_name": "J. S."}
        self.assertEqual(self.a.phone_action({"lane": lane, "athlete": jo, "action": "coach_yes", "ref": sid + 1})[0], False)
        self.assertEqual(self.a.phone_action({"lane": lane, "athlete": jo, "action": "coach_yes", "ref": sid}), (True, ""))
        self.assertEqual(self.target()["coaching"]["state"], "active")
        self.assertEqual(self.a.phone_action({"lane": lane, "athlete": jo, "action": "coach_end"}), (True, ""))
        self.assertIsNone(self.target()["coaching"])

    def test_the_athletes_phone_cannot_stand_in_for_the_display(self):
        self.a.pin_sign_in("lane-1", "123456", "2580")
        _, token = self.core.lane_displays.program("cyd-aaaaaa", "lane-1")
        self.core.lane_displays.auth(token, fw="0.4.0")
        self.co.ask("rivera", "lane-1")
        ok, why = self.a.phone_action({"lane": self.target()["lane"], "athlete": {"athlete_id": 41}, "action": "coach_yes",
                                       "ref": self.target()["coaching"]["id"]})
        self.assertEqual((ok, "display" in why), (False, True))

    def test_unlinking_ends_it(self):
        self.coach("ask")
        self.yes()
        self.dt._forget(remotely=False)
        self.assertIsNone(self.target()["coaching"])


class DeepTensHistory(DeepTensCoach):
    """A signed-in athlete's past series, to a deepTENS coach."""

    def test_their_series_from_any_lane_while_signed_in_and_no_one_elses(self):
        self.shoot("lane-1")                               # nobody's
        other = self.target()["series_id"]
        self.clock.t += 60_000                             # later: the athlete arrives
        self.a.pin_sign_in("lane-2", "123456", "2580")
        self.shoot("lane-2")
        theirs = self.target("lane-2")["series_id"]
        self.a.sign_out("lane-2", staff=True)
        self.a.pin_sign_in("lane-1", "123456", "2580")
        self.core.acquire_control("lane-1", ALICE, "Alice")
        self.coach("ask")
        self.yes()
        self.shoot("lane-1")
        now = self.target()["series_id"]
        ids = [h["id"] for h in self.lane()["history"]]
        self.assertEqual(ids, [now, theirs])
        self.assertNotIn(other, ids)
        self.assertEqual(self.coach("review", series=other)[0], False)
        self.assertEqual(self.coach("review", series=theirs), (True, ""))
        self.assertEqual((self.lane()["review"]["id"], len(self.lane()["review"]["shots"])), (theirs, 1))
        self.coach("review", series=0)
        self.assertNotIn("review", self.lane())

    def test_an_ammo_test_before_its_first_shot(self):
        self.coach("ask")
        self.yes()
        self.assertEqual(self.coach("mode", mode="ammo", new_series=True, label="lot 1"), (True, ""))
        lane = self.lane()
        self.assertEqual((lane["mode"], lane["ammo"]["label"], lane["ammo"]["shots"], lane["ammo"]["size_mm"]), ("ammo", "lot 1", 0, None))
