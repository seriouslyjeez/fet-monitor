"""Coaching (docs/PLAN-coach.md). A coach (a password user with the role "coach") asks to connect to a lane; whoever is
at the lane says Yes or No. On a lane with a display only the display can say Yes (user 2026-12-24): a press there
means someone is standing at the lane. Without one, whoever holds control of the lane's page answers. One coach per lane; a coach may hold several. A request lapses after a minute.
A connection ends after 30 minutes with no shot and no coach action, when either side ends it, when the lane's signed-in
athlete changes, when the lane enters a match, and when this server restarts. This module is the one place that decides:
every look and every action of a coach goes through _active()."""
from __future__ import annotations

from .core import BadRequest, Forbidden, NotFound
from .firmware import version_tuple

REQUEST_MS = 60 * 1000
IDLE_MS = 30 * 60 * 1000
OPEN = "('requested','active')"
SIGHT_ACTIONS = ("start", "show", "hide", "group", "end")
MODES = ("practice", "sighter")
MAX_CLICKS = 200
DISPLAY_FW = (0, 4, 0)                     # the first FeT Display that shows the request


class Coaching:
    def __init__(self, core):
        self.core = core
        with core.db.write() as c:                      # a restart ends every connection
            c.execute("UPDATE coach_sessions SET state='ended', ended_ms=?, ended_why='restart' WHERE state IN " + OPEN,
                      (core.now_ms(),))

    # ------------------------------------------------------------------------------------------------ the rules
    def _athlete_session(self, c, device_id: str):
        r = c.execute("SELECT id FROM athlete_sessions WHERE device_id=? AND ended_ms IS NULL ORDER BY id DESC LIMIT 1",
                      (device_id,)).fetchone()
        return r["id"] if r else None

    def _over(self, c, r, now: int):
        """Why an open session is over by now, or None."""
        if self.core.matches.lock_of(c, r["device_id"]):
            return "match"
        if self._athlete_session(c, r["device_id"]) != r["athlete_session"]:
            return "athlete"
        if r["state"] == "requested":
            return "lapsed" if now - r["asked_ms"] >= REQUEST_MS else None
        shot = c.execute("SELECT MAX(event_ms) FROM shots WHERE device_id=?", (r["device_id"],)).fetchone()[0]
        return "idle" if now - max(r["last_ms"], shot or 0) >= IDLE_MS else None

    def _close(self, c, r, why: str, now: int) -> None:
        c.execute("UPDATE coach_sessions SET state='ended', ended_ms=?, ended_why=? WHERE id=?", (now, why, r["id"]))
        if r["state"] == "active":                      # what the coach put on the display goes with them
            c.execute("UPDATE targets SET sights_json=NULL WHERE device_id=?", (r["device_id"],))

    def tick(self) -> None:
        """Ends what is over (the server's clock calls this)."""
        if self.core.db.conn().execute("SELECT 1 FROM coach_sessions WHERE state IN " + OPEN + " LIMIT 1").fetchone() is None:
            return
        now, ended = self.core.now_ms(), []
        with self.core.db.write() as c:
            for r in c.execute("SELECT * FROM coach_sessions WHERE state IN " + OPEN).fetchall():
                why = self._over(c, r, now)
                if why:
                    self._close(c, r, why, now)
                    ended.append(r["device_id"])
        for d in ended:
            self._changed(d)

    def _current(self, c, device_id: str, now: int):
        """The lane's open session that still holds, or None (reads only)."""
        r = c.execute("SELECT * FROM coach_sessions WHERE device_id=? AND state IN " + OPEN + " ORDER BY id DESC LIMIT 1",
                      (device_id,)).fetchone()
        return None if r is None or self._over(c, r, now) else r

    def _active(self, c, coach: str, device_id: str, now: int):
        r = self._current(c, device_id, now)
        if r is None or r["coach"] != coach or r["state"] != "active":
            raise Forbidden("you are not connected to this lane")
        return r

    def _changed(self, device_id: str) -> None:
        self.core.hub.publish({"type": "lease", "device_id": device_id})

    def _display(self, c, device_id: str):
        """The lane's paired display (its row), or None."""
        return c.execute("SELECT * FROM lane_displays WHERE device_id=?", (device_id,)).fetchone()

    def cannot_ask(self, c, device_id: str, now: int):
        """Why nobody at this lane could say Yes now, or None."""
        d = self._display(c, device_id)
        if d is None:
            held = c.execute("SELECT 1 FROM leases WHERE device_id=? AND expires_ms>?", (device_id, now)).fetchone()
            return None if held else "nobody is at this lane to say yes: the shooter takes control of it first"
        seen = self.core.lane_displays._row_view(d)
        if not seen["online"]:
            return "the lane's display is off: only it can say yes"
        if (version_tuple(seen["fw"] or "") or (0,)) < DISPLAY_FW:
            return "the lane's display needs FeT Display %d.%d.%d to say yes" % DISPLAY_FW
        return None

    def on(self, c, device_id: str, now: int):
        """What the lane's own screens see: who is asking or connected."""
        r = self._current(c, device_id, now)
        if r is None:
            return None
        return {"id": r["id"], "coach": r["coach"], "state": r["state"], "via": "page" if self._display(c, device_id) is None else "display"}

    # ------------------------------------------------------------------------------------------------ the coach
    def lanes(self, coach: str) -> list:
        c, now = self.core.db.conn(), self.core.now_ms()
        out = []
        for t in self.core.list_targets():
            r = self._current(c, t["device_id"], now)
            state = "free" if r is None else "busy" if r["coach"] != coach else r["state"]
            a = t["athlete"]
            out.append({"device_id": t["device_id"], "name": t["name"], "lane": t["lane"], "online": t["online"],
                        "athlete": a["name"] if a else None, "mode": t["mode"], "shots": t["view"]["count"],
                        "in_match": bool(t["match"]), "why_not": self.cannot_ask(c, t["device_id"], now), "state": state})
        return out

    def ask(self, coach: str, device_id: str) -> dict:
        self.tick()
        now = self.core.now_ms()
        with self.core.db.write() as c:
            self.core._require_target(c, device_id)
            if self.core.matches.lock_of(c, device_id):
                raise Forbidden("this lane is in a match: no coaching")
            r = self._current(c, device_id, now)
            if r is not None:
                if r["coach"] != coach:
                    raise Forbidden("another coach has this lane")
                return {"state": r["state"]}
            why = self.cannot_ask(c, device_id, now)
            if why:
                raise Forbidden(why)
            c.execute("INSERT INTO coach_sessions (device_id, coach, state, athlete_session, asked_ms, last_ms) "
                      "VALUES (?,?,'requested',?,?,?)", (device_id, coach, self._athlete_session(c, device_id), now, now))
        self._changed(device_id)
        return {"state": "requested"}

    def end(self, coach: str, device_id: str) -> bool:
        return self._end(device_id, "coach", coach)

    def end_all_of(self, coach: str) -> None:
        """The coach logged out, or was removed or changed."""
        rows = self.core.db.conn().execute("SELECT device_id FROM coach_sessions WHERE coach=? AND state IN " + OPEN,
                                           (coach,)).fetchall()
        for r in rows:
            self._end(r["device_id"], "logout", coach)

    def _end(self, device_id: str, why: str, coach=None) -> bool:
        now = self.core.now_ms()
        with self.core.db.write() as c:
            r = self._current(c, device_id, now)
            if r is None or (coach is not None and r["coach"] != coach):
                return False
            self._close(c, r, why, now)
        self._changed(device_id)
        return True

    def view(self, coach: str, device_id: str) -> dict:
        c, now = self.core.db.conn(), self.core.now_ms()
        self._active(c, coach, device_id, now)
        r = c.execute("SELECT t.*, (SELECT COUNT(*) FROM shots s WHERE s.device_id=t.device_id) AS shot_count "
                      "FROM targets t WHERE t.device_id=?", (device_id,)).fetchone()
        t = self.core.target_entry(c, r, now)
        return {"device_id": device_id, "name": t["name"], "lane": t["lane"], "online": t["online"], "mode": t["mode"],
                "athlete": t["athlete"]["name"] if t["athlete"] else None, "view": t["view"],
                "sights": self.core.sights_state(c, device_id, shots=True, reveal=True), "sights_cpr": r["sights_cpr"]}

    def _touch(self, coach: str, device_id: str) -> None:
        now = self.core.now_ms()
        with self.core.db.write() as c:
            r = self._active(c, coach, device_id, now)
            c.execute("UPDATE coach_sessions SET last_ms=? WHERE id=?", (now, r["id"]))

    def sights(self, coach: str, device_id: str, action, cpr=None, clicks=None):
        if action not in SIGHT_ACTIONS:
            raise BadRequest("action must be one of " + ", ".join(SIGHT_ACTIONS))
        if clicks is not None:
            if action != "show" or not isinstance(clicks, dict) or set(clicks) != {"x", "y"} or any(
                    type(v) is not int or abs(v) > MAX_CLICKS for v in clicks.values()):
                raise BadRequest("clicks: with show, whole numbers x and y")
        self._touch(coach, device_id)
        if action == "start" and self.core.db.conn().execute(   # a lane nobody has used yet: it is in practice
                "SELECT 1 FROM segments WHERE device_id=? AND ended_ms IS NULL", (device_id,)).fetchone() is None:
            self.core.set_mode(device_id, "", "practice", admin=True)
        return self.core.set_sights(device_id, action, cpr, clicks=clicks)

    def mode(self, coach: str, device_id: str, mode, new_series: bool = False) -> dict:
        if mode not in MODES:
            raise BadRequest("mode must be one of " + ", ".join(MODES))
        self._touch(coach, device_id)
        return self.core.set_mode(device_id, "", mode, new_series=bool(new_series), admin=True)

    # ------------------------------------------------------------------------------------------------ the shooter
    def _answer(self, c, device_id: str, session_id, accept: bool, now: int) -> None:
        r = self._current(c, device_id, now)
        if r is None or r["state"] != "requested" or r["id"] != session_id:
            raise NotFound("that request is no longer waiting")
        if accept:
            c.execute("UPDATE coach_sessions SET state='active', answered_ms=?, last_ms=? WHERE id=?", (now, now, r["id"]))
        else:
            self._close(c, r, "declined", now)

    def answer(self, device_id: str, client_id: str, session_id, accept: bool) -> dict:
        """Yes or No from the lane's page: whoever holds control, on a lane with no display (No: on any lane)."""
        self.core._check_client(client_id)
        self.tick()
        now = self.core.now_ms()
        with self.core.db.write() as c:
            self.core._require_lease(c, device_id, client_id, now)
            if accept and self._display(c, device_id) is not None:
                raise Forbidden("say yes on the lane's display")
            self._answer(c, device_id, session_id, accept, now)
        self._changed(device_id)
        return {"state": "active" if accept else "declined"}

    def answer_at_display(self, device_id: str, session_id, accept: bool) -> None:
        """Yes or No pressed on the lane's display (its token is checked by lanedisplays.py)."""
        self.tick()
        now = self.core.now_ms()
        with self.core.db.write() as c:
            self._answer(c, device_id, session_id, accept, now)
        self._changed(device_id)

    def dismiss(self, device_id: str, client_id: str) -> bool:
        """The shooter ends the coach's connection from the lane's page."""
        self.core._check_client(client_id)
        with self.core.db.write() as c:
            self.core._require_lease(c, device_id, client_id, self.core.now_ms())
        return self._end(device_id, "shooter")

    def dismiss_at_display(self, device_id: str) -> bool:
        return self._end(device_id, "shooter")
