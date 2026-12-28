"""Coaching (docs/PLAN-coach.md). A coach (a password user with the role "coach") asks to connect to a lane; whoever is
at the lane says Yes or No. On a lane with a display only the display can say Yes (user 2026-12-24): a press there
means someone is standing at the lane. Without one, whoever holds control of the lane's page answers. One coach per lane; a coach may hold several. A request lapses after a minute.
A connection ends after 30 minutes with no shot and no coach action, when either side ends it, when the lane's signed-in
athlete changes, when the lane enters a match, and when this server restarts. This module is the one place that decides:
every look and every action of a coach goes through _active()."""
from __future__ import annotations

import json

from .core import BadRequest, Forbidden, NotFound
from .firmware import version_tuple

REQUEST_MS = 60 * 1000
IDLE_MS = 30 * 60 * 1000
OPEN = "('requested','active')"
SIGHT_ACTIONS = ("start", "show", "hide", "group", "end")
MODES = ("practice", "sighter", "ammo")
HISTORY_N = 20
DT = "dt:"                                  # a deepTENS coach: "dt:<user id>" (a local user name has no colon)
MAX_CLICKS = 200
DISPLAY_FW = (0, 4, 0)                     # the first FeT Display that shows the request


class Coaching:
    def __init__(self, core):
        self.core = core
        self._summaries = {}                      # series id -> (what it was made from, its summary)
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

    def child_refusal(self, c, device_id: str, coach: str):
        """An athlete under 13 signed in here: only a deepTENS coach their parent approved (user 2026-12-24)."""
        r = c.execute("SELECT coaches_json FROM athlete_sessions WHERE device_id=? AND ended_ms IS NULL ORDER BY id DESC LIMIT 1",
                      (device_id,)).fetchone()
        if r is None or r["coaches_json"] is None or coach in [DT + str(i) for i in json.loads(r["coaches_json"])]:
            return None
        return "this athlete is under 13: only a coach their parent approved on deepTENS can connect"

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
        return {"id": r["id"], "coach": r["coach_name"] or r["coach"], "state": r["state"],
                "via": "page" if self._display(c, device_id) is None else "display"}

    # ------------------------------------------------------------------------------------------------ the coach
    def lanes(self, coach: str) -> list:
        c, now = self.core.db.conn(), self.core.now_ms()
        out = []
        for t in self.core.list_targets():
            r = self._current(c, t["device_id"], now)
            state = "free" if r is None else "busy" if r["coach"] != coach else r["state"]
            a = t["athlete"]
            out.append({"device_id": t["device_id"], "name": t["name"], "lane": t["lane"], "online": t["online"],
                        "athlete": a["public_name"] if a else None, "mode": t["mode"], "shots": t["view"]["count"],
                        "in_match": bool(t["match"]), "why_not": self.child_refusal(c, t["device_id"], coach) or self.cannot_ask(c, t["device_id"], now),
                        "state": state})
        return out

    def ask(self, coach: str, device_id: str, name=None) -> dict:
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
            why = self.child_refusal(c, device_id, coach) or self.cannot_ask(c, device_id, now)
            if why:
                raise Forbidden(why)
            c.execute("INSERT INTO coach_sessions (device_id, coach, coach_name, state, athlete_session, asked_ms, last_ms) "
                      "VALUES (?,?,?,'requested',?,?,?)", (device_id, coach, name or coach, self._athlete_session(c, device_id), now, now))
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
        r = self._target_row(c, device_id)
        t = self.core.target_entry(c, r, now)
        return {"device_id": device_id, "name": t["name"], "lane": t["lane"], "online": t["online"], "mode": t["mode"],
                "athlete": t["athlete"]["public_name"] if t["athlete"] else None, "view": t["view"],
                "history": self.history(c, self._current(c, device_id, now)),
                "center_on": self.center_on(c, device_id),
                "sights": self.core.sights_state(c, device_id, shots=True, reveal=True), "sights_cpr": r["sights_cpr"]}

    @staticmethod
    def _target_row(c, device_id: str):
        return c.execute("SELECT t.*, (SELECT COUNT(*) FROM shots s WHERE s.device_id=t.device_id) AS shot_count "
                         "FROM targets t WHERE t.device_id=?", (device_id,)).fetchone()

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

    def mode(self, coach: str, device_id: str, mode, new_series: bool = False, label=None) -> dict:
        if mode not in MODES:
            raise BadRequest("mode must be one of " + ", ".join(MODES))
        self._touch(coach, device_id)
        return self.core.set_mode(device_id, "", mode, new_series=bool(new_series), label=label if mode == "ammo" else None, admin=True)

    def center(self, coach: str, device_id: str, on: bool) -> dict:
        """Show the shooter their group centre (the display marks it), or stop. Not tied to the sights."""
        self._touch(coach, device_id)
        with self.core.db.write() as c:
            c.execute("UPDATE coach_sessions SET show_center=? WHERE device_id=? AND coach=? AND state='active'",
                      (int(bool(on)), device_id, coach))
        self._changed(device_id)
        return {"center_on": bool(on)}

    def center_on(self, c, device_id: str) -> bool:
        r = self._current(c, device_id, self.core.now_ms())
        return r is not None and r["state"] == "active" and bool(r["show_center"])

    # ------------------------------------------------------------------------------------------------ past series
    def _history_rows(self, c, r) -> list:
        """The series a connected coach may look back at (user 2026-12-24): those of the athlete signed in on the lane,
        from any lane of this Monitor while they were signed in there; with nobody signed in, this lane's since the
        connection began. Newest first; none without shots."""
        if r["athlete_session"] is None:
            return c.execute("SELECT s.* FROM series s WHERE s.device_id=? AND EXISTS (SELECT 1 FROM shots h WHERE h.series_id=s.id "
                             "AND h.event_ms>=?) ORDER BY s.id DESC LIMIT ?", (r["device_id"], r["answered_ms"], HISTORY_N)).fetchall()
        return c.execute("SELECT s.* FROM series s WHERE EXISTS (SELECT 1 FROM athlete_sessions a JOIN shots h ON h.series_id=s.id "
                         "WHERE a.athlete_id=(SELECT athlete_id FROM athlete_sessions WHERE id=?) AND a.device_id=h.device_id "
                         "AND h.event_ms>=a.started_ms AND (a.ended_ms IS NULL OR h.event_ms<=a.ended_ms)) ORDER BY s.id DESC LIMIT ?",
                         (r["athlete_session"], HISTORY_N)).fetchall()

    def _summary(self, c, ser) -> dict:
        key = tuple(c.execute("SELECT COUNT(*), MAX(id) FROM shots WHERE series_id=?", (ser["id"],)).fetchone()) + (ser["label"], ser["ended_ms"])
        have = self._summaries.get(ser["id"])
        if have is None or have[0] != key:
            v = self.core.series_view(ser["id"])
            whole = v["face"].get("decimal") is False
            out = {"id": ser["id"], "started_ms": ser["started_ms"], "kind": ser["kind"], "label": ser["label"], "count": v["count"],
                   "total": None if ser["kind"] == "ammo" else v["agg"]["integer"] if whole else v["agg"]["decimal"],
                   "size_mm": v["ammo"].get("size_mm") if ser["kind"] == "ammo" else None}
            have = self._summaries[ser["id"]] = (key, out)
        return have[1]

    def history(self, c, r, published_only: bool = False) -> list:
        if r is None or r["state"] != "active":
            return []
        out = []
        for ser in self._history_rows(c, r):
            if published_only and c.execute(               # deepTENS is not told of a match that is not published
                    "SELECT 1 FROM match_lanes l JOIN matches m ON m.id=l.match_id LEFT JOIN competitions o ON o.id=m.competition_id "
                    "WHERE l.series_id=? AND COALESCE(m.publish_deeptens,0)!=1 AND COALESCE(o.publish_deeptens,0)!=1", (ser["id"],)).fetchone():
                continue
            h = self._summary(c, ser)
            if h["count"]:
                out.append(h)
        return out

    def series(self, coach: str, device_id: str, series_id: int) -> dict:
        """One past series of the history, as the screens show a series."""
        c, now = self.core.db.conn(), self.core.now_ms()
        r = self._active(c, coach, device_id, now)
        if series_id not in [h["id"] for h in self.history(c, r)]:
            raise Forbidden("that series is not one you may look at")
        return self.core.series_view(series_id)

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

    def answer_at_athlete(self, device_id: str, session_id, accept: bool) -> None:
        """Yes or No from the signed-in athlete's phone (athletes.phone_action checks it is theirs): as the lane's page."""
        self.tick()
        now = self.core.now_ms()
        with self.core.db.write() as c:
            if accept and self._display(c, device_id) is not None:
                raise Forbidden("say yes on the lane's display")
            self._answer(c, device_id, session_id, accept, now)
        self._changed(device_id)

    def dismiss_at_athlete(self, device_id: str) -> bool:
        return self._end(device_id, "shooter")

    # ------------------------------------------------------------------------------------------- deepTENS coaches
    def remote(self, a: dict) -> tuple:
        """One thing a coach asked on deepTENS (deeptens.py): (ok, why). deepTENS has checked they are a coach of this
        range; the lane's rules are checked here, as for a coach signed in on this Monitor."""
        uid, lane, action = a.get("coach"), a.get("lane"), a.get("action")
        if type(uid) is not int or type(lane) is not int:
            return False, "unknown action"
        coach = DT + str(uid)
        t = self.core.db.conn().execute("SELECT device_id FROM targets WHERE lane=? AND removed=0 AND banned=0", (lane,)).fetchone()
        if t is None:
            return False, f"lane {lane} is not on this FeT Monitor any more"
        did = t["device_id"]
        try:
            if action == "ask":
                self.ask(coach, did, str(a.get("name") or "Coach").strip()[:40] or "Coach")
            elif action == "end":
                self.end(coach, did)
            elif action == "sights":
                self.sights(coach, did, a.get("sights"), a.get("cpr"), a.get("clicks"))
            elif action == "mode":
                self.mode(coach, did, a.get("mode"), a.get("new_series") is True, a.get("label"))
            elif action == "center":
                self.center(coach, did, a.get("on") is True)
            elif action == "review":                  # a past series to send with the lane (0: none)
                sid = a.get("series")
                if type(sid) is not int:
                    return False, "unknown action"
                if sid:
                    self.series(coach, did, sid)
                self._touch(coach, did)
                with self.core.db.write() as c:
                    c.execute("UPDATE coach_sessions SET review_series=? WHERE device_id=? AND coach=? AND state='active'", (sid or None, did, coach))
            else:
                return False, "unknown action"
        except (BadRequest, Forbidden, NotFound) as exc:
            return False, str(exc)
        return True, ""

    def remote_lane(self, c, device_id: str, now: int) -> dict:
        """What deepTENS is told about coaching on a lane (its coach page, and the signed-in athlete's)."""
        r = self._current(c, device_id, now)
        out = {"coach_why_not": self.cannot_ask(c, device_id, now)}
        if r is None:
            return out
        remote = r["coach"].startswith(DT)
        out["coaching"] = {"id": r["id"], "coach": int(r["coach"][len(DT):]) if remote else None, "name": r["coach_name"] or r["coach"],
                           "state": r["state"], "via": "page" if self._display(c, device_id) is None else "display"}
        if remote and r["state"] == "active":
            s = self.core.sights_state(c, device_id, shots=True, reveal=True)
            if s is not None:
                out["sights"] = {k: s.get(k) for k in ("show", "cpr", "ready", "min_shots", "points", "center_h", "clicks", "suggested")}
        if remote and r["state"] == "active":
            v = self.core.target_entry(c, self._target_row(c, device_id), now)["view"]
            out["stats"], out["center"], out["center_on"] = v.get("stats"), v.get("center"), bool(r["show_center"])
            out["history"] = self.history(c, r, published_only=True)
            if r["review_series"] in [h["id"] for h in out["history"]]:
                v = self.core.series_view(r["review_series"])
                out["review"] = {"id": r["review_series"], "shots": [{"x": p["x_mm"], "y": p["y_mm"], "v": p["decimal"], "m": p["miss"], "n": p["n"]}
                                                                      for p in (self.core.recent_shots(c, r["review_series"], "scored", 60))]}
            ser = c.execute("SELECT s.* FROM series s JOIN segments g ON g.series_id=s.id WHERE g.device_id=? AND g.ended_ms IS NULL "
                            "ORDER BY g.id DESC LIMIT 1", (device_id,)).fetchone()
            if ser is not None and ser["kind"] == "ammo":
                a = self.core.series_view(ser["id"])
                out["ammo"] = dict({k: a["ammo"].get(k) for k in ("shots", "size_mm", "spread_cc_mm", "mean_radius_mm", "misses")}, label=ser["label"])
        return out

    def any_remote(self) -> bool:
        return self.core.db.conn().execute("SELECT 1 FROM coach_sessions WHERE state IN " + OPEN + " AND coach LIKE 'dt:%' LIMIT 1").fetchone() is not None

    def end_remote(self) -> None:
        """Unlinked: deepTENS coaches can no longer see or act."""
        for r in self.core.db.conn().execute("SELECT device_id FROM coach_sessions WHERE state IN " + OPEN + " AND coach LIKE 'dt:%'").fetchall():
            self._end(r["device_id"], "unlinked")
