"""Ingest and query logic, independent of HTTP so it can be tested directly."""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Callable, Optional

from .db import Database
from fetcore.groupstats import group_stats
from .hub import Hub
from fetcore.lineparse import ParseError, echo_summary, parse_echo, parse_shot_line, shot_from_dict
from fetcore.shotsolve import Geometry, solve, timers_from_reported
from fetcore.targetproto import ProtoError, key_fingerprint, mac, make_command, make_update, parse_hello, parse_reply, parse_shot
from fetcore.scoring import SCORING_VERSION
from fetcore import faces as F
from . import wifilink
from fetcore.sightadj import suggest
from .matches import ACTIVE_SQL, Matches, _check
from .competitions import Competitions
from .resultstore import ResultStore
from .athletes import Athletes
from .corrections import Corrections
from .displays import Displays
from .lanedisplays import LaneDisplays

log = logging.getLogger("fetserver.core")
STATUS_KEYS = ("up", "d", "q", "vr", "sl", "ps")      # a FeT target's status reply: counts, the measured trip point, asleep, the 12 V supply
SUPPLY_OK_MV = 10000           # a FeT target's 12 V supply below this: running from USB alone (the ESP32 board's own test: 10 V)
SUPPLY_RECHECK_MS = 60_000     # ... then asked again each minute: plugging the supply in does not restart the board

EVENT_TYPES = {"shot", "config", "arduino_boot", "log",
               "target_shot", "target_hello", "target_reply"}    # FeT target firmware lines (fetcore/targetproto.py)
MAX_EVENTS_PER_BATCH = 50
MAX_RAW_CHARS = 16384
DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
COMMAND_TYPES = {"serial", "wifi_portal", "reboot", "factory_reset"}    # queued from Range Control only
# Only harmless Arduino commands may be queued. INIT, BYE, CAL, TEST, ... are deliberately absent.
ALLOWED_SERIAL = [
    re.compile(r'^\{"ECHO":0\}$'),
    re.compile(r'^\{"VERSION":0\}$'),
    re.compile(r'^\{"NEW":\d{1,5}\}$'),
]
MODES = ("practice", "sighter", "record", "ammo")
KIND_OF_MODE = {"practice": "practice", "sighter": "match", "record": "match", "ammo": "ammo"}
PROJECTILE_MM = (1.0, 10.0)      # accepted range for the ammo-test projectile size
CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
PENDING_STATUSES = ("queued", "sent")
MAX_COMMANDS_PER_HEARTBEAT = 5
BOOT_SKEW_MS = 30_000        # more than any crystal drift: the device must have restarted under the same boot number
PARSE_ERRORS = (ParseError, KeyError, TypeError, ValueError, ArithmeticError)


class BadRequest(ValueError):
    pass


class NotFound(LookupError):
    pass


class Forbidden(PermissionError):
    pass


class LaneTaken(BadRequest):
    """Range Control asked for a lane another target holds: it may take it (the other becomes a spare)."""
    def __init__(self, lane: int, holder: str, name: str):
        super().__init__(f"Lane {lane} is {name}'s")
        self.lane, self.holder, self.name = lane, holder, name


MAX_LANE = 999


class Banned(Forbidden):
    """A target banned in Range Control: its reports are refused and nothing is stored."""


def _int(value, name: str, lo: int = 0, hi: int = 2**53) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise BadRequest(f"{name} must be an integer in {lo}..{hi}")
    return value


def _device_id(payload) -> str:
    did = payload.get("device_id") if isinstance(payload, dict) else None
    if not isinstance(did, str) or not DEVICE_ID_RE.match(did):
        raise BadRequest("device_id must be 1-64 characters of A-Z a-z 0-9 _ -")
    return did


def _flash(n: int) -> str:
    return f"{n >> 20} MB" if n >= 1 << 20 else f"{n >> 10} KB"


SESSION_KIND = {"practice": "Practice", "match": "Match"}
RANGE_NAME = "Range"          # who a Range Control change is credited to when nobody holds control
DEFAULT_SESSION_RE = re.compile(r"^(.+) \u2013 (Practice|Match)$")


def session_name(holder: str, kind: str) -> str:
    """Default session name: who took control and the kind, e.g. "Alice \u2013 Practice"."""
    return f"{holder} \u2013 {SESSION_KIND.get(kind, kind.title())}"


def _nonneg(v) -> int:
    """A count the target may or may not send: missing or nonsense -> 0 (so an older firmware reads as 'cannot')."""
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 1 << 31 else 0


def match_face(c, device_id: str) -> Optional[str]:
    """The face of the active match this target is in (its format's), if any."""
    r = c.execute("""SELECT m.format_json FROM matches m JOIN match_lanes l ON l.match_id=m.id
                     WHERE l.device_id=? AND m.state IN """ + ACTIVE_SQL, (device_id,)).fetchone()
    return json.loads(r["format_json"]).get("face") if r else None


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def ammo_score(ax, ay, ref, projectile_h: int, face_id: Optional[str] = None):
    """Ammo test scoring: the first shot is the reference and always 10.9; every other shot is scored by its distance
    from that first shot, on the rings of the test's face with the test's projectile size. (ring, tenths, inner)"""
    if ref is None:
        return 10, 109, True
    sc = F.score(F.face(face_id), ax - ref["ax_h"], ay - ref["ay_h"], projectile_h * F.TU_PER_H)
    return sc.ring, sc.tenths, sc.inner


def even_h(mm) -> int:
    """A projectile size in mm -> hundredths of a mm, rounded to an even number (scoring needs a whole radius)."""
    if isinstance(mm, bool) or not isinstance(mm, (int, float, str)):
        raise BadRequest("projectile_mm must be a number")
    try:
        v = float(mm)
    except ValueError:
        raise BadRequest("projectile_mm must be a number") from None
    if not (PROJECTILE_MM[0] <= v <= PROJECTILE_MM[1]):          # also rejects NaN
        raise BadRequest(f"projectile_mm must be between {PROJECTILE_MM[0]} and {PROJECTILE_MM[1]}")
    return 2 * int((Decimal(str(v)) * 50).to_integral_value(rounding=ROUND_HALF_UP))


class Core:
    def __init__(self, db: Database, now_ms: Optional[Callable[[], int]] = None,
                 offline_after_ms: int = 15000, heartbeat_interval_ms: int = 5000,
                 lease_ms: int = 60000, shot_lag_ms: int = 0, hub: Optional[Hub] = None,
                 idle_new_series_ms: int = 30 * 60 * 1000):
        self._skew_warned = set()
        self.idle_new_series_ms = idle_new_series_ms   # a practice series left idle this long starts afresh
        self.hub = hub or Hub()
        self.lease_ms = lease_ms
        self.shot_lag_ms = shot_lag_ms      # how long after detection a shot line reaches us (to be measured)
        self.db = db
        self.now_ms = now_ms or (lambda: int(time.time() * 1000))
        self.offline_after_ms = offline_after_ms
        self.heartbeat_interval_ms = heartbeat_interval_ms
        self.matches = Matches(self)
        from .hosted import Hosted
        self.hosted = Hosted(self)            # deepTENS virtual matches this range hosts (fetserver/hosted.py)
        self.competitions = Competitions(self)
        self.results = ResultStore(self)
        self.displays = Displays(self)
        self.corrections = Corrections(self)
        self.athletes = Athletes(self)        # target sign-in (P2): deepTENS athletes signed in at lanes
        self.lane_displays = LaneDisplays(self)   # CYD shot monitors, one per target (docs/PLAN-cyd.md)
        from .coaching import Coaching
        self.coaching = Coaching(self)        # a coach connected to a lane (docs/PLAN-coach.md)
        self.deeptens = None                  # the link to deepTENS (fetserver/deeptens.py), set by the server when it runs

    # ---- target bookkeeping -------------------------------------------------
    def _touch(self, c, device_id: str, recv_ms: int, **fields) -> None:
        row = c.execute("SELECT banned FROM targets WHERE device_id=?", (device_id,)).fetchone()
        if row is not None and row["banned"]:
            raise Banned(f"target {device_id} is banned")
        if c.execute("INSERT OR IGNORE INTO targets (device_id, first_seen_ms, last_seen_ms) VALUES (?,?,?)",
                     (device_id, recv_ms, recv_ms)).rowcount:
            c.execute("UPDATE targets SET lane=? WHERE device_id=?", (self.free_lane(c), device_id))   # a new target: the next lane
        fields = {k: v for k, v in fields.items() if v is not None}
        fields["last_seen_ms"] = recv_ms
        fields["removed"] = 0                       # a removed target that reports again is back
        cols = ", ".join(f"{k}=?" for k in fields)
        c.execute(f"UPDATE targets SET {cols} WHERE device_id=?", (*fields.values(), device_id))

    @staticmethod
    def free_lane(c) -> Optional[int]:
        """The lowest lane number no target holds (None when all MAX_LANE are taken: the target is then a spare)."""
        n = 1
        for (lane,) in c.execute("SELECT lane FROM targets WHERE lane IS NOT NULL ORDER BY lane"):
            if lane != n:
                break
            n += 1
        return n if n <= MAX_LANE else None

    def set_lane(self, device_id: str, lane, take: bool = False) -> dict:
        """Range Control: the lane a target is on (a whole number, each used once on this range), or None for a spare.
        A lane another target holds is refused (LaneTaken) unless take: then that target becomes a spare. Neither
        target may be in an active match: change lanes between matches."""
        if lane is not None and (isinstance(lane, bool) or not isinstance(lane, int) or not 1 <= lane <= MAX_LANE):
            raise BadRequest(f"lane: a whole number from 1 to {MAX_LANE}, or none (a spare)")
        freed = None
        with self.db.write() as c:
            row = c.execute("SELECT * FROM targets WHERE device_id=? AND removed=0 AND banned=0", (device_id,)).fetchone()
            if row is None:
                raise NotFound(f"unknown target {device_id}")
            if row["lane"] == lane:
                return {"device_id": device_id, "lane": lane, "freed": None}
            locked = self.matches.lock_of(c, device_id)
            if locked:
                raise Forbidden(f"{row['name'] or device_id} is in the match '{locked}': change its lane after the match")
            if lane is not None:
                holder = c.execute("SELECT * FROM targets WHERE lane=? AND device_id!=?", (lane, device_id)).fetchone()
                if holder is not None:
                    if not take:
                        raise LaneTaken(lane, holder["device_id"], holder["name"] or holder["device_id"])
                    other = self.matches.lock_of(c, holder["device_id"])
                    if other:
                        raise Forbidden(f"Lane {lane}'s target is in the match '{other}': change lanes after the match")
                    c.execute("UPDATE targets SET lane=NULL WHERE device_id=?", (holder["device_id"],))
                    freed = holder["device_id"]
            c.execute("UPDATE targets SET lane=? WHERE device_id=?", (lane, device_id))
        self.hub.publish({"type": "targets", "device_id": device_id})
        return {"device_id": device_id, "lane": lane, "freed": freed}

    @staticmethod
    def _register_boot(c, device_id: str, boot_count: int, boot_start_ms: int) -> None:
        # The smallest estimate is the least affected by network delay, so keep the minimum.
        c.execute("""INSERT INTO boots (device_id, boot_count, boot_start_ms) VALUES (?,?,?)
                     ON CONFLICT(device_id, boot_count)
                     DO UPDATE SET boot_start_ms = MIN(boot_start_ms, excluded.boot_start_ms)""",
                  (device_id, boot_count, boot_start_ms))

    @staticmethod
    def _boot_start(c, device_id: str, boot_count: int) -> Optional[int]:
        row = c.execute("SELECT boot_start_ms FROM boots WHERE device_id=? AND boot_count=?",
                        (device_id, boot_count)).fetchone()
        return None if row is None else row[0]

    # ---- POST /events -------------------------------------------------------
    def handle_events(self, payload, remote_ip: Optional[str] = None) -> dict:
        device_id = _device_id(payload)
        boot_count = _int(payload.get("boot_count"), "boot_count")
        uptime_ms = _int(payload.get("uptime_ms"), "uptime_ms")
        events = payload.get("events")
        if not isinstance(events, list) or len(events) > MAX_EVENTS_PER_BATCH:
            raise BadRequest(f"events must be a list of at most {MAX_EVENTS_PER_BATCH}")
        recv_ms = self.now_ms()
        acked, rejected = [], []
        created = False
        with self.db.write() as c:
            self._touch(c, device_id, recv_ms, last_ip=remote_ip, boot_count=boot_count, uptime_ms=uptime_ms)
            self._register_boot(c, device_id, boot_count, recv_ms - uptime_ms)
            for ev in events:
                try:
                    boot, seq, new_shot = self._store_event(c, device_id, boot_count, recv_ms, ev, uptime_ms)
                    created = created or new_shot
                except BadRequest as exc:
                    rejected.append({"boot_count": ev.get("boot_count", boot_count) if isinstance(ev, dict) else None,
                                     "seq": ev.get("seq") if isinstance(ev, dict) else None, "reason": str(exc)})
                else:
                    acked.append([boot, seq])   # (boot_count, seq) is the event's identity
        if created:                         # after the commit, so a browser never sees an unsaved shot
            if self.athletes.claims:        # a poster's claim waiting on this lane: its shot confirms it
                self.athletes.claims_check(device_id)
            self.hub.publish({"type": "shot", "device_id": device_id})
            self._deeptens_shot(device_id)
        return {"acked": acked, "rejected": rejected, "server_time_ms": recv_ms}

    def _deeptens_shot(self, device_id: str) -> None:
        """A shot in a match that is not official yet: deepTENS gets a new snapshot (live, shot by shot). The snapshot
        is made in the link's own thread; here the match is only marked changed."""
        dt = self.deeptens
        if dt is None or not dt.linked:
            return
        r = self.db.conn().execute("""SELECT m.id FROM matches m JOIN match_lanes l ON l.match_id=m.id WHERE l.device_id=?
                                      AND m.state!='ready' AND m.official_ms IS NULL ORDER BY m.id DESC LIMIT 1""", (device_id,)).fetchone()
        if r is not None:
            dt.changed("m", r["id"])

    def _store_event(self, c, device_id: str, req_boot: int, recv_ms: int, ev, req_uptime_ms: int = 0):
        if not isinstance(ev, dict):
            raise BadRequest("event must be an object")
        seq = _int(ev.get("seq"), "seq")
        etype = ev.get("type")
        if etype not in EVENT_TYPES:
            raise BadRequest(f"unknown event type {etype!r}")
        ev_uptime = _int(ev.get("uptime_ms"), "uptime_ms")
        boot = _int(ev.get("boot_count", req_boot), "boot_count")
        raw = ev.get("raw")
        if raw is not None and (not isinstance(raw, str) or len(raw) > MAX_RAW_CHARS):
            raise BadRequest("raw must be a string of at most %d characters" % MAX_RAW_CHARS)
        data = ev.get("data")
        if data is not None and not isinstance(data, dict):
            raise BadRequest("data must be an object")

        start = self._boot_start(c, device_id, boot)
        quality = "ok"
        if start is not None and boot == req_boot and abs((recv_ms - req_uptime_ms) - start) > BOOT_SKEW_MS:
            # The stored start of this boot disagrees with what the device says right now by more than any clock
            # drift could explain: the device restarted but reused the boot number (for example after its flash was
            # erased). Trust this request, which is always about the current run, and say so.
            if (device_id, boot) not in self._skew_warned:
                self._skew_warned.add((device_id, boot))
                log.warning("%s: boot %d was seen starting at %d but its uptime now implies %d; "
                            "the device reused a boot number. Timing taken from the current request.",
                            device_id, boot, start, recv_ms - req_uptime_ms)
            start, quality = recv_ms - req_uptime_ms, "reanchored"
            # Remember the corrected start, so events of this boot that arrive later (in a request from a newer boot)
            # are timed from the right run as well. The old run's own events are long delivered, or lost to the clash.
            c.execute("UPDATE boots SET boot_start_ms=? WHERE device_id=? AND boot_count=?", (start, device_id, boot))
        if start is None:       # event from a boot we never heard from: time is a guess
            event_ms, quality = recv_ms, "unknown"
        else:
            event_ms = start + ev_uptime
            if etype == "shot":
                event_ms -= self.shot_lag_ms
        data_json = json.dumps(data) if data is not None else None
        cur = c.execute(
            """INSERT OR IGNORE INTO events
               (device_id, boot_count, seq, type, event_ms, time_quality, recv_ms, uptime_ms, raw, data_json)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (device_id, boot, seq, etype, event_ms, quality, recv_ms, ev_uptime, raw, data_json))
        new_shot = False
        if cur.rowcount == 1:   # new event
            new_shot = self._derive(c, cur.lastrowid, device_id, event_ms, etype, raw, data)
        else:                   # same identity seen before: a harmless retry, unless the content differs
            old = c.execute("SELECT raw, data_json FROM events WHERE device_id=? AND boot_count=? AND seq=?",
                            (device_id, boot, seq)).fetchone()
            if old is None or old["raw"] != raw or old["data_json"] != data_json:
                log.warning("event identity collision for %s boot %d seq %d: content differs, kept in event_conflicts",
                            device_id, boot, seq)
                c.execute("""INSERT INTO event_conflicts (device_id, boot_count, seq, type, recv_ms, uptime_ms, raw, data_json)
                             VALUES (?,?,?,?,?,?,?,?)""", (device_id, boot, seq, etype, recv_ms, ev_uptime, raw, data_json))
        return boot, seq, new_shot

    def _derive(self, c, event_id: int, device_id: str, event_ms: int, etype: str, raw, data) -> bool:
        """Returns True if a shot row was created."""
        try:
            if etype == "shot":
                self._derive_shot(c, event_id, device_id, event_ms, raw, data)
                return True
            elif etype == "config":
                d = parse_echo(raw) if raw else data
                self._apply_config(c, device_id, d)
            elif etype == "target_shot":
                self._derive_target_shot(c, event_id, device_id, event_ms, raw)
                return True
            elif etype == "target_hello":
                self._derive_target_hello(c, device_id, raw)
            elif etype == "target_reply":
                self._derive_target_reply(c, device_id, raw)
            elif etype == "arduino_boot":
                m = re.search(r'"([^"]+)"', raw or "")
                if m:
                    c.execute("UPDATE targets SET arduino_version=? WHERE device_id=?", (m.group(1), device_id))
        except PARSE_ERRORS as exc:
            log.warning("event %d (%s) not parseable: %s", event_id, etype, exc)
            c.execute("UPDATE events SET parse_error=? WHERE id=?", (str(exc)[:300], event_id))
        return False

    def _derive_shot(self, c, event_id, device_id, event_ms, raw, data) -> None:
        sl = parse_shot_line(raw) if raw else shot_from_dict(data or {})
        if sl.unplaced:
            self._store_unplaced(c, event_id, device_id, event_ms, sl.shot, (sl.n, sl.e, sl.s, sl.w))
            return
        misfit = None
        if not sl.miss and None not in (sl.n, sl.e, sl.s, sl.w):     # do the four times agree on the position sent?
            g = self._geometry(c, device_id)
            sol = solve(timers_from_reported([sl.n, sl.e, sl.s, sl.w], sl.x_h / 100.0, sl.y_h / 100.0, g), g,
                        20.0 if sl.temp_c is None else sl.temp_c)
            misfit = int(round(sol.residual_mm * 1000)) if sol.ok and sol.residual_mm is not None else None
        self._store_shot(c, event_id, device_id, event_ms, sl.shot, sl.miss, sl.x_h, sl.y_h, sl.n, sl.e, sl.s, sl.w,
                         sl.time_s, sl.v_ref, sl.temp_c, sl.face, misfit_um=misfit)

    def _store_unplaced(self, c, event_id, device_id, event_ms, shot_number, counts) -> None:
        """A shot heard but not placed: kept apart from the shots (it has no value and is not a miss), in the series
        it was fired in. Never starts a new series."""
        seg = c.execute("""SELECT * FROM segments WHERE device_id=? AND started_ms<=?
                           AND (ended_ms IS NULL OR ended_ms>?) ORDER BY id DESC LIMIT 1""",
                        (device_id, event_ms, event_ms)).fetchone()
        series_id = self._series_of(c, seg)["id"] if seg is not None else None
        stream = "sighter" if seg is not None and seg["mode"] == "sighter" else "scored"
        c.execute("""INSERT INTO unplaced (event_id, device_id, event_ms, shot_number, n, e, s, w, segment_id, series_id, stream)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                  (event_id, device_id, event_ms, shot_number, *counts, seg["id"] if seg is not None else None, series_id, stream))

    # ---- the FeT target firmware (firmware/target): signed lines, raw times, the position solved here ----
    def _target_key(self, c, device_id: str) -> Optional[bytes]:
        r = c.execute("SELECT k.key_hex FROM targets t JOIN target_keys k ON k.fingerprint = t.key_fp WHERE t.device_id=?",
                      (device_id,)).fetchone()
        return bytes.fromhex(r["key_hex"]) if r else None

    ESP32_REV = 500                                     # freETarget board revisions 500+ are ESP32 boards

    @classmethod
    def _geometry(cls, c, device_id: str) -> Geometry:
        r = c.execute("SELECT geometry_json, board_rev FROM targets WHERE device_id=?", (device_id,)).fetchone()
        if r and r["geometry_json"]:
            g = json.loads(r["geometry_json"])
            return Geometry(sensors=[tuple(p) for p in g["sensors"]], z_mm=g["z_mm"], angle_deg=g["angle_deg"],
                            clock_mhz=g["clock_mhz"], walk_ticks=g["walk_ticks"])
        if r and r["board_rev"] is not None and r["board_rev"] >= cls.ESP32_REV:   # upstream's ESP32 defaults: 10 MHz PCNT
            return Geometry.from_upstream({"SENSOR": 232, "ANGLE": 45}, clock_mhz=10.0)
        return Geometry.from_upstream({"SENSOR": 230, "ANGLE": 45})       # freETarget's defaults, Mega 8 MHz

    @staticmethod
    def at_rate(g: Geometry, rate_hz: Optional[int]) -> Geometry:
        """The geometry for counts at rate_hz (a shot's r=): fetcore's Geometry.at_rate (deepTENS uses the same)."""
        return g.at_rate(rate_hz)

    def _derive_target_shot(self, c, event_id, device_id, event_ms, raw) -> None:
        """A signed shot: wrong signature -> no shot at all (ProtoError); no key here -> stored, auth 0."""
        p = parse_shot(raw, self._target_key(c, device_id))
        c.execute("UPDATE targets SET target_seen_ms=? WHERE device_id=?", (self.now_ms(), device_id))
        sol = solve(p["counts"], self.at_rate(self._geometry(c, device_id), p["rate_hz"]), 20.0 if p["temp_c"] is None else p["temp_c"])
        n, e, s, w = p["raw_counts"]
        if not sol.ok and sum(1 for t in p["counts"] if t is not None) >= 3:   # heard by enough, but fits no point
            self._store_unplaced(c, event_id, device_id, event_ms, p["seq"], (n, e, s, w))
            self._take_echoes(c, event_id, device_id, event_ms)
            return
        miss = not sol.ok                                                   # never a position from a failed solve
        if miss and 0 < bin(p["mask"]).count("1") <= self.ECHO_MICS:
            src = self._heard_elsewhere(c, device_id, event_ms)
            if src is not None:
                self._store_echo(c, event_id, device_id, event_ms, p["seq"], p["mask"], src)
                return
        self._store_shot(c, event_id, device_id, event_ms, p["seq"], miss,
                         None if miss else int(round(sol.x * 100)), None if miss else int(round(sol.y * 100)),
                         n, e, s, w, p["ms"] / 1000.0, None, p["temp_c"], None,
                         auth=int(p["authenticated"]), mic_mask=p["mask"], face_us=p["face_us"],
                         misfit_um=None if miss or sol.residual_mm is None else int(round(sol.residual_mm * 1000)))
        if bin(p["mask"]).count("1") > self.ECHO_MICS:
            self._take_echoes(c, event_id, device_id, event_ms)
        if not miss and p["authenticated"]:
            self._eco_paper(c, device_id, p["boot"], event_ms, (sol.x * sol.x + sol.y * sol.y) ** 0.5)

    # ---- echoes: another lane's noise is not a shot ----------------------------
    ECHO_MICS = 2                                       # a report heard by this many microphones or fewer can be an echo
    ECHO_MS = 150                                       # ... within this of another lane's report heard by more

    def _heard_elsewhere(self, c, device_id: str, event_ms: int):
        """(event id, device) of the nearest report on another lane, heard by more than ECHO_MICS microphones, within
        ECHO_MS of event_ms; None if there is none."""
        span = (device_id, event_ms - self.ECHO_MS, event_ms + self.ECHO_MS)
        rows = []
        for table, mask in (("shots", "mic_mask"), ("unplaced", "NULL")):
            rows += c.execute(f"""SELECT event_id, device_id, event_ms, n, e, s, w, {mask} AS mic_mask FROM {table}
                                  WHERE device_id<>? AND event_ms BETWEEN ? AND ?""", span).fetchall()
        rows = [r for r in rows if (bin(r["mic_mask"]).count("1") if r["mic_mask"] is not None else
                                    sum(1 for k in ("n", "e", "s", "w") if r[k] is not None)) > self.ECHO_MICS]
        if not rows:
            return None
        r = min(rows, key=lambda r: abs(r["event_ms"] - event_ms))
        return r["event_id"], r["device_id"]

    def _store_echo(self, c, event_id, device_id, event_ms, shot_number, mask, source, seg_id=None, series_id=None, stream=None):
        if seg_id is None:
            seg = c.execute("""SELECT * FROM segments WHERE device_id=? AND started_ms<=?
                               AND (ended_ms IS NULL OR ended_ms>?) ORDER BY id DESC LIMIT 1""",
                            (device_id, event_ms, event_ms)).fetchone()
            if seg is not None:
                seg_id, series_id = seg["id"], seg["series_id"]
                stream = "sighter" if seg["mode"] == "sighter" else "scored"
        c.execute("""INSERT INTO echoes (event_id, device_id, event_ms, shot_number, mic_mask, segment_id, series_id, stream,
                                         source_event_id, source_device) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                  (event_id, device_id, event_ms, shot_number, mask, seg_id, series_id, stream, *source))
        log.info("%s: a miss heard by %d microphone(s) with a shot of %s: an echo, not counted",
                 device_id, bin(mask).count("1"), source[1])

    def _take_echoes(self, c, event_id, device_id, event_ms) -> None:
        """This report arrived after its echoes did: take them out of the shots. A miss somebody has already decided
        or corrected stays."""
        rows = c.execute("""SELECT * FROM shots WHERE device_id<>? AND event_ms BETWEEN ? AND ? AND is_miss=1
                            AND mic_mask IS NOT NULL ORDER BY id""",
                         (device_id, event_ms - self.ECHO_MS, event_ms + self.ECHO_MS)).fetchall()
        for r in rows:
            if not 0 < bin(r["mic_mask"]).count("1") <= self.ECHO_MICS:
                continue
            if c.execute("SELECT 1 FROM shot_decisions WHERE shot_id=?", (r["id"],)).fetchone() or \
                    c.execute("SELECT 1 FROM shot_corrections WHERE shot_id=?", (r["id"],)).fetchone():
                continue
            c.execute("DELETE FROM shots WHERE id=?", (r["id"],))
            if r["series_id"] is not None and r["series_no"] is not None:
                c.execute("UPDATE shots SET series_no=series_no-1 WHERE series_id=? AND stream=? AND series_no>?",
                          (r["series_id"], r["stream"], r["series_no"]))
            self._store_echo(c, r["event_id"], r["device_id"], r["event_ms"], r["shot_number"], r["mic_mask"],
                             (event_id, device_id), r["segment_id"], r["series_id"], r["stream"])

    ECO_FRESH_MS = 30_000                               # a shot delivered later than this moves no paper (it is long gone)

    def _eco_paper(self, c, device_id: str, boot: int, event_ms: int, r_mm: float) -> None:
        """Paper only for shots inside paper_eco_mm (the target's setting): the target then leaves the paper to FeT
        Monitor, which knows where the shot hit. A signed "paper" command, for a shot of this start, just fired."""
        t = c.execute("SELECT target_settings_json, target_boot, target_cmd_id FROM targets WHERE device_id=?", (device_id,)).fetchone()
        try:
            eco = int(json.loads(t["target_settings_json"] or "{}").get("paper_eco_mm", 0))
        except (ValueError, TypeError):
            eco = 0
        key = self._target_key(c, device_id)
        if eco <= 0 or r_mm > eco or key is None or t["target_boot"] != boot or self.now_ms() - event_ms > self.ECO_FRESH_MS:
            return
        cmd_id = t["target_cmd_id"] + 1
        c.execute("UPDATE targets SET target_cmd_id=? WHERE device_id=?", (cmd_id, device_id))
        c.execute("INSERT INTO commands (device_id, type, line, created_ms) VALUES (?,?,?,?)",
                  (device_id, "target", make_command(boot, cmd_id, "paper", None, key).rstrip("\n"), self.now_ms()))

    def _derive_target_hello(self, c, device_id, raw) -> None:
        """Only a hello signed with a known key binds that key and moves the boot count (never backwards); an
        unsigned or unknown-key hello cannot unbind a key (that would turn the target's signed shots into
        'not authenticated')."""
        h = parse_hello(raw)
        key = None
        if h["key_fp"]:
            r = c.execute("SELECT key_hex FROM target_keys WHERE fingerprint=?", (h["key_fp"],)).fetchone()
            key = bytes.fromhex(r["key_hex"]) if r else None
        h = parse_hello(raw, key)                                          # raises on a wrong signature
        c.execute("UPDATE targets SET hello_key_fp=?, target_seen_ms=? WHERE device_id=?",   # what it says, checked or not
                  (h["key_fp"] or "none", self.now_ms(), device_id))
        t = c.execute("SELECT key_fp, target_boot FROM targets WHERE device_id=?", (device_id,)).fetchone()
        version = "FeT target " + h["fw"]
        if h["authenticated"]:
            if t["key_fp"] != h["key_fp"] or t["target_boot"] is None or h["boot"] > t["target_boot"]:
                # Asleep before this start (put to sleep and not woken since): asleep again. A board restarts by itself
                # (power, its WiFi safety net) and starts awake: the targets of a closed range came on one by one
                # during the week (user 2026-11-29: "We had put all the targets to sleep, no one pushed the wake
                # button. But somehow all the targets were on").
                again = t["key_fp"] == h["key_fp"] and t["target_boot"] is not None and self._sleep_wanted(c, device_id)
                c.execute("""UPDATE targets SET key_fp=?, target_boot=?, target_cmd_id=2, target_settings_id=?,
                             arduino_version=?, board_rev=?, target_asleep=0 WHERE device_id=?""",
                          (h["key_fp"], h["boot"], h["settings_id"], version, h["rev"], device_id))
                # a new start (or a newly bound key): ask for its settings, so Range Control shows them without a click
                for i, verb in ((1, "get"), (2, "status")):                     # ... and its status (the trip point)
                    c.execute("INSERT INTO commands (device_id, type, line, created_ms) VALUES (?,?,?,?)",
                              (device_id, "target", make_command(h["boot"], i, verb, None, key).rstrip("\n"), self.now_ms()))
                if again:
                    log.info("FeT target %s: asleep before its start %d: put to sleep again", device_id, h["boot"])
                    self._queue_target(c, device_id, "sleep")
            elif h["boot"] == t["target_boot"] and self._sleep_wanted(c, device_id):
                self._queue_target(c, device_id, "status")        # woken by its lights button? (it says hello then)
            elif h["boot"] < t["target_boot"] and not self._probe_pending(c, device_id):
                # A lower start with the bound key (its count was reset, or this hello is an old one sent again): the
                # hello never moves the start back; a status for the start this Pi knows gets a signed "wrong_boot"
                # reply naming the board's real start, which does (_reanchor).
                self._queue_target(c, device_id, "status")
        elif t["key_fp"] is None:                       # never from an unsigned hello once a key is bound: the board
            c.execute("UPDATE targets SET arduino_version=?, board_rev=? WHERE device_id=?",   # revision picks the clock
                      (version, h["rev"], device_id))

    def _derive_target_reply(self, c, device_id, raw) -> None:
        """A signed reply: its command's answer. A reply this Pi cannot check still says why the target refused, for
        Range Control (never "ok", never acted on): "key_mismatch" (signed with a key that is not this Pi's: given a
        new key elsewhere, e.g. at deeptens.com/setup) or "no_key" (unsigned: the board has no key). A signed
        "wrong_boot" moves this Pi to the start it names (_reanchor)."""
        key = self._target_key(c, device_id)
        try:
            r = parse_reply(raw, key)
        except ProtoError as exc:
            if str(exc) != "signature does not match":
                raise
            self._note_refusal(c, device_id, parse_reply(raw, None), "key_mismatch")
            raise ValueError("signature does not match: the target's key is not this Pi's (Flash station, New key)")
        if not r["authenticated"]:
            if key is not None:                         # (no key here: this Pi signed no command for it)
                self._note_refusal(c, device_id, r, "no_key")
            raise ValueError("reply not authenticated")
        t = c.execute("SELECT target_boot FROM targets WHERE device_id=?", (device_id,)).fetchone()
        if r["reason"] == "wrong_boot" and r["boot"] > 0 and t["target_boot"] is not None and r["boot"] != t["target_boot"]:
            self._reanchor(c, device_id, t["target_boot"], r, key)
            return
        cmd = c.execute("SELECT id, line FROM commands WHERE device_id=? AND type='target' AND line LIKE ? ORDER BY id DESC LIMIT 1",
                        (device_id, f"FT1 C b={r['boot']} i={r['id']} %")).fetchone()
        if cmd is None:
            return
        c.execute("UPDATE commands SET reply=? WHERE id=?", ("ok" if r["ok"] else r["reason"], cmd["id"]))
        if not r["ok"]:
            return
        verb = cmd["line"].split(" ")[4]
        if verb == "status":                                                # counts and measurements, not settings
            st = {k: v for k, v in r["values"].items() if k in STATUS_KEYS}
            c.execute("UPDATE targets SET target_status_json=? WHERE device_id=?", (json.dumps(dict(st, at=self.now_ms())), device_id))
        asleep = {"sleep": 1, "wake": 0}.get(verb, r["values"].get("sl") if verb == "status" else None)
        if asleep in (0, 1):
            c.execute("UPDATE targets SET target_asleep=? WHERE device_id=?", (asleep, device_id))
        if verb not in ("get", "set"):            # only those answer with settings: a status field this server does not know
            if r["values"].get("k") is not None:  # (newer firmware) is not a setting; the settings id still counts
                c.execute("UPDATE targets SET target_settings_id=? WHERE device_id=?", (r["values"]["k"], device_id))
            return
        vals = {k: v for k, v in r["values"].items() if k not in ("k",) + STATUS_KEYS}
        t = c.execute("SELECT target_settings_json FROM targets WHERE device_id=?", (device_id,)).fetchone()
        cur = json.loads(t["target_settings_json"]) if t["target_settings_json"] else {}
        if verb == "set":                                                   # the values the command set
            for part in cmd["line"].rsplit(" h=", 1)[0].split(" ")[5:]:
                k, v = part.split("=", 1)
                cur[k] = int(v)
        cur.update(vals)                                                    # a "get" reply has them all
        c.execute("UPDATE targets SET target_settings_id=COALESCE(?, target_settings_id), target_settings_json=? WHERE device_id=?",
                  (r["values"].get("k"), json.dumps(cur, sort_keys=True) if cur else None, device_id))

    def _store_shot(self, c, event_id, device_id, event_ms, shot_number, miss, x_h, y_h, n, e, s, w, time_s, v_ref,
                    temp_c, face, auth=None, misfit_um=None, mic_mask=None, face_us=None) -> None:
        t = c.execute("SELECT calibre_x10, align_x_h, align_y_h FROM targets WHERE device_id=?",
                      (device_id,)).fetchone()
        calibre, ax_off, ay_off = t["calibre_x10"], t["align_x_h"], t["align_y_h"]
        if miss:
            ax = ay = None
        else:
            ax, ay = x_h + ax_off, y_h + ay_off
        # The mode in force when the shot happened (not when it arrived), so a delayed upload
        # lands in the right segment and series.
        seg_id, series_id, stream, series_no = self._assign_series(c, device_id, event_ms)
        ser = c.execute("SELECT kind, projectile_h, face_id FROM series WHERE id=?", (series_id,)).fetchone() if series_id else None
        face_id = ser["face_id"] if ser is not None else c.execute("SELECT face_id FROM targets WHERE device_id=?", (device_id,)).fetchone()[0]
        if not miss and F.off_card(F.face(face_id), ax, ay):     # far off the face: a miss; x_h, y_h keep what was heard
            miss, ax, ay = True, None, None
        if miss:
            ring, tenths, inner = 0, 0, False       # a miss is never a centre hit
        elif ser is not None and ser["kind"] == "ammo":
            ref = c.execute("SELECT ax_h, ay_h FROM shots WHERE series_id=? AND is_miss=0 ORDER BY series_no, id LIMIT 1",
                            (series_id,)).fetchone()
            ring, tenths, inner = ammo_score(ax, ay, ref, ser["projectile_h"], face_id)
        else:                                       # the face's own projectile (a pellet, a .22)
            sc = F.score(F.face(face_id), ax, ay)
            ring, tenths, inner = sc.ring, sc.tenths, sc.inner
        c.execute(
            """INSERT INTO shots (event_id, device_id, event_ms, shot_number, is_miss, x_h, y_h, ax_h, ay_h,
                                  n, e, s, w, arduino_time_s, v_ref, temp_c, face, calibre_x10,
                                  scoring_version, ring, tenths, segment_id, series_id, series_no, stream,
                                  auth, misfit_um, mic_mask, face_us, inner, face_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (event_id, device_id, event_ms, shot_number, int(miss), x_h, y_h, ax, ay,
             n, e, s, w, time_s, v_ref, temp_c, face, calibre,
             SCORING_VERSION, ring, tenths, seg_id, series_id, series_no, stream,
             auth, misfit_um, mic_mask, face_us, int(inner), face_id))

    # ---- series -------------------------------------------------------------
    @staticmethod
    def _new_series(c, device_id: str, kind: str, shooter, start_ms: int) -> int:
        t = c.execute("SELECT bull_size, group_size, total_practice, total_match, projectile_h, face_id FROM targets WHERE device_id=?",
                      (device_id,)).fetchone()
        total = t["total_match"] if kind == "match" else 0     # practice and ammo: no limit (user 2026-11-22: one practice is one session)
        return c.execute("""INSERT INTO series (device_id, kind, shooter, started_ms, bull_size, group_size, total, projectile_h, face_id)
                            VALUES (?,?,?,?,?,?,?,?,?)""",
                         (device_id, kind, shooter, start_ms, t["bull_size"], t["group_size"], total,
                          t["projectile_h"], match_face(c, device_id) or t["face_id"])).lastrowid

    @staticmethod
    def _new_segment(c, device_id: str, mode: str, shooter, series_id: int, start_ms: int) -> int:
        return c.execute("INSERT INTO segments (device_id, mode, shooter, started_ms, series_id) VALUES (?,?,?,?,?)",
                         (device_id, mode, shooter, start_ms, series_id)).lastrowid

    def _series_of(self, c, seg):
        """The series a segment belongs to (older databases have segments without one)."""
        if seg["series_id"] is None:
            kind = KIND_OF_MODE.get(seg["mode"], "match")
            sid = self._new_series(c, seg["device_id"], kind, seg["shooter"], seg["started_ms"])
            if seg["ended_ms"] is not None:
                c.execute("UPDATE series SET ended_ms=? WHERE id=?", (seg["ended_ms"], sid))
            c.execute("UPDATE segments SET series_id=? WHERE id=?", (sid, seg["id"]))
        else:
            sid = seg["series_id"]
        return c.execute("SELECT * FROM series WHERE id=?", (sid,)).fetchone()

    def _assign_series(self, c, device_id: str, event_ms: int):
        """Returns (segment_id, series_id, stream, series_no) for a shot fired at event_ms."""
        seg = c.execute("""SELECT * FROM segments WHERE device_id=? AND started_ms<=?
                           AND (ended_ms IS NULL OR ended_ms>?) ORDER BY id DESC LIMIT 1""",
                        (device_id, event_ms, event_ms)).fetchone()
        if seg is None:
            if c.execute("SELECT 1 FROM segments WHERE device_id=? AND ended_ms IS NULL", (device_id,)).fetchone():
                return None, None, "scored", None        # fired before the first recorded mode: left unassigned
            sid = self._new_series(c, device_id, "practice", None, event_ms)   # first shot on a never-configured target
            self._new_segment(c, device_id, "practice", None, sid, event_ms)
            seg = c.execute("SELECT * FROM segments WHERE device_id=? AND ended_ms IS NULL", (device_id,)).fetchone()
        ser = self._series_of(c, seg)
        stream = "sighter" if seg["mode"] == "sighter" else "scored"
        n = c.execute("SELECT COUNT(*) FROM shots WHERE series_id=? AND stream=?", (ser["id"], stream)).fetchone()[0]
        if seg["ended_ms"] is None:                      # only the live series rolls over, never a closed one
            last = c.execute("SELECT MAX(event_ms) FROM shots WHERE series_id=?", (ser["id"],)).fetchone()[0]
            # A match lane's series never rolls over: a shot beyond the record count stays in the match and is flagged.
            in_match = c.execute("SELECT 1 FROM match_lanes WHERE series_id=?", (ser["id"],)).fetchone() is not None
            # A practice never rolls over by count (user 2026-11-22: "one practice should be one session"; it closed every
            # 20 shots): it ends after an idle spell, a new shooter, or New series. An older practice series keeps its total
            # in the database but no longer closes on it.
            full = stream == "scored" and ser["kind"] == "match" and n >= ser["total"] and not in_match
            idle = ser["kind"] == "practice" and last is not None and event_ms - last > self.idle_new_series_ms
            if full or idle:
                c.execute("UPDATE segments SET ended_ms=? WHERE id=?", (event_ms, seg["id"]))
                c.execute("UPDATE series SET ended_ms=? WHERE id=?", (event_ms, ser["id"]))
                sid = self._new_series(c, device_id, ser["kind"], ser["shooter"], event_ms)
                self._new_segment(c, device_id, seg["mode"], seg["shooter"], sid, event_ms)
                seg = c.execute("SELECT * FROM segments WHERE device_id=? AND ended_ms IS NULL", (device_id,)).fetchone()
                ser = c.execute("SELECT * FROM series WHERE id=?", (sid,)).fetchone()
                n = 0
        return seg["id"], ser["id"], stream, n + 1

    def _apply_config(self, c, device_id: str, d: dict) -> None:
        if not isinstance(d, dict):
            raise ParseError("config is not an object")
        s = echo_summary(d)
        calibre = s["calibre_x10"] if isinstance(s["calibre_x10"], int) and 10 <= s["calibre_x10"] <= 100 else None
        sn = s["arduino_sn"] if isinstance(s["arduino_sn"], int) else None
        ver = s["arduino_version"] if isinstance(s["arduino_version"], str) else None
        self._touch(c, device_id, self.now_ms(), calibre_x10=calibre, arduino_sn=sn, arduino_version=ver,
                    config_json=json.dumps(d))

    # ---- POST /heartbeat ----------------------------------------------------
    def handle_heartbeat(self, payload, remote_ip: Optional[str] = None) -> dict:
        device_id = _device_id(payload)
        boot_count = _int(payload.get("boot_count"), "boot_count")
        uptime_ms = _int(payload.get("uptime_ms"), "uptime_ms")
        recv_ms = self.now_ms()
        name = payload.get("name")
        results = payload.get("cmd_results") or []
        if not isinstance(results, list):
            raise BadRequest("cmd_results must be a list")
        with self.db.write() as c:
            self._touch(c, device_id, recv_ms, last_ip=remote_ip, boot_count=boot_count, uptime_ms=uptime_ms,
                        name=name if isinstance(name, str) and name else None,
                        bridge_fw=_str(payload.get("bridge_fw")), arduino_version=_str(payload.get("arduino_version")),
                        rssi=payload.get("rssi") if isinstance(payload.get("rssi"), int) else None,
                        queue_depth=payload.get("queue_depth") if isinstance(payload.get("queue_depth"), int) else None,
                        overflow_count=payload.get("overflow_count") if isinstance(payload.get("overflow_count"), int) else None,
                        ota_space=_nonneg(payload.get("ota_space")), flash_size=_nonneg(payload.get("flash_size")),
                        link_json=json.dumps(link) if (link := wifilink.clean(payload.get("link"))) else None)
            self._register_boot(c, device_id, boot_count, recv_ms - uptime_ms)
            skipped = []
            for r in results:
                if isinstance(r, dict) and isinstance(r.get("id"), int):
                    status = "done" if r.get("status") == "done" else "failed"
                    if status == "done" and r.get("reply") == "already done" and c.execute(
                            "SELECT 1 FROM commands WHERE id=? AND device_id=? AND status IN ('queued','sent') AND sent_boot=?",
                            (r["id"], device_id, boot_count)).fetchone():
                        skipped.append(r["id"])           # handed over in this same start: skipped, never run
                        continue
                    cur = c.execute("""UPDATE commands SET status=?, acked_ms=?, result=?
                                       WHERE id=? AND device_id=? AND status IN ('queued','sent')""",
                                    (status, recv_ms, _str(r.get("reply"), 500), r["id"], device_id))
                    if cur.rowcount and status == "done" and c.execute(
                            "SELECT type FROM commands WHERE id=?", (r["id"],)).fetchone()[0] == "factory_reset":
                        # the unit is erasing itself and will not report again: take it off the lists (history stays)
                        c.execute("UPDATE targets SET removed=1, lane=NULL WHERE device_id=?", (device_id,))   # its lane is free
                        c.execute("DELETE FROM leases WHERE device_id=?", (device_id,))
            if skipped:
                self._number_past(c, device_id, skipped)
            self._recheck_supply(c, device_id, recv_ms)
            rows = c.execute("""SELECT id, type, line FROM commands WHERE device_id=? AND status IN ('queued','sent')
                                ORDER BY id LIMIT ?""", (device_id, MAX_COMMANDS_PER_HEARTBEAT)).fetchall()
            changed = bool(results)
            for r in rows:
                cur = c.execute("""UPDATE commands SET status='sent', sent_ms=COALESCE(sent_ms, ?), sent_boot=COALESCE(sent_boot, ?)
                                   WHERE id=? AND status='queued'""", (recv_ms, boot_count, r["id"]))
                changed = changed or cur.rowcount > 0
        if changed:                                   # command progress (e.g. a firmware update) shows up live
            self.hub.publish({"type": "commands", "device_id": device_id})
        return {"server_time_ms": recv_ms, "server_time": iso(recv_ms),
                "heartbeat_interval_ms": self.heartbeat_interval_ms,
                "commands": [{"id": r["id"], "type": r["type"], **({"line": r["line"]} if r["line"] else {})}
                             for r in rows]}

    NUMBER_JUMP = 8                                     # how much higher each try numbers the commands

    def _number_past(self, c, device_id: str, skipped: list) -> None:
        """The bridge said "already done" to commands it was handed in this same start: it skipped them, because the
        command number it saved is at least theirs (it was set up with another server, e.g. deepTENS, whose numbers
        are higher; or this Pi's database is new). It does not say its number, so this device's skipped and waiting
        commands move to numbers NUMBER_JUMP times higher (all commands are numbered from there on) and go again; a
        number still too low is skipped again and jumps again. A FeT target command is signed again with a new id, so
        the target takes them in their order."""
        seq = c.execute("SELECT seq FROM sqlite_sequence WHERE name='commands'").fetchone()[0]
        nxt = max(seq, max(skipped)) * self.NUMBER_JUMP
        moving = c.execute(f"""SELECT id, type, line FROM commands WHERE device_id=? AND (status='queued' OR id IN
                               ({",".join("?" * len(skipped))})) ORDER BY id""", (device_id, *skipped)).fetchall()
        t = c.execute("SELECT target_boot, target_cmd_id FROM targets WHERE device_id=?", (device_id,)).fetchone()
        key = self._target_key(c, device_id)
        cmd_id = t["target_cmd_id"] if t is not None else None
        for m in moving:
            nxt += 1
            line = m["line"]
            if m["type"] == "target" and key is not None and t["target_boot"] is not None and line and " h=" in line:
                cmd_id += 1
                head = f"FT1 C b={t['target_boot']} i={cmd_id} " + line.rsplit(" h=", 1)[0].split(" ", 4)[4]
                line = f"{head} h={mac(key, head.encode())}"
            c.execute("""UPDATE commands SET id=?, line=?, status='queued', sent_ms=NULL, sent_boot=NULL, acked_ms=NULL,
                         result=NULL WHERE id=?""", (nxt, line, m["id"]))
        if cmd_id is not None:
            c.execute("UPDATE targets SET target_cmd_id=? WHERE device_id=?", (cmd_id, device_id))
        c.execute("UPDATE sqlite_sequence SET seq=? WHERE name='commands'", (nxt,))
        log.warning("%s skipped commands %s (its saved command number is higher: set up with another server?): "
                    "commands now numbered from %d", device_id, skipped, nxt - len(moving) + 1)

    # ---- commands (called by the browser side, later by the control feature) ----
    def enqueue_command(self, device_id: str, ctype: str, line: Optional[str] = None) -> int:
        if ctype not in COMMAND_TYPES:
            raise BadRequest(f"command type must be one of {sorted(COMMAND_TYPES)}")
        if ctype == "serial":
            if not isinstance(line, str) or not any(p.match(line) for p in ALLOWED_SERIAL):
                raise BadRequest("serial line is not on the allowlist")
        elif ctype == "factory_reset":
            line = "erase"                    # the bridge refuses a factory reset without this word
            locked = self.matches.lock_of(self.db.conn(), device_id)
            if locked:
                raise BadRequest(f"{device_id} is in the match '{locked}'")
        else:
            line = None
        with self.db.write() as c:
            if c.execute("SELECT 1 FROM targets WHERE device_id=?", (device_id,)).fetchone() is None:
                raise NotFound(f"unknown target {device_id}")
            cur = c.execute("INSERT INTO commands (device_id, type, line, created_ms) VALUES (?,?,?,?)",
                            (device_id, ctype, line, self.now_ms()))
            return cur.lastrowid

    def add_target_key(self, key: bytes, note: str = "") -> str:
        """A key the flash station put into a target (over USB). Returns its fingerprint, which the target reports in
        its hello: that is how the key finds its target."""
        if not isinstance(key, bytes) or len(key) != 32 or key == bytes(32):
            raise BadRequest("a target key is 32 random bytes")
        fp = key_fingerprint(key)
        with self.db.write() as c:
            old = c.execute("SELECT key_hex FROM target_keys WHERE fingerprint=?", (fp,)).fetchone()
            if old is not None and old["key_hex"] != key.hex():
                raise BadRequest("another key has the same fingerprint: make a new key")
            if old is None:
                c.execute("INSERT INTO target_keys (fingerprint, key_hex, created_ms, note) VALUES (?,?,?,?)",
                          (fp, key.hex(), self.now_ms(), note[:200]))
        return fp

    def target_update(self, device_id: str, image: dict) -> int:
        """Queue a signed "update" for an ESP32 target: fetch this image (esp32fw, by the app's SHA-256) from here and
        install it. The command's signature is what makes the image trusted on the board. Never during a match."""
        with self.db.write() as c:
            t = c.execute("SELECT target_boot, target_cmd_id, board_rev FROM targets WHERE device_id=? AND removed=0 AND banned=0",
                          (device_id,)).fetchone()
            if t is None:
                raise NotFound(f"unknown target {device_id}")
            if t["board_rev"] is None or t["board_rev"] < self.ESP32_REV:
                raise BadRequest(f"{device_id} is not an ESP32 target: its firmware is installed with the flash station")
            key = self._target_key(c, device_id)
            if key is None or t["target_boot"] is None:
                raise BadRequest(f"{device_id} has not reported a key this server knows (set up with the flash station)")
            locked = self.matches.lock_of(c, device_id)
            if locked:
                raise BadRequest(f"{device_id} is in the match '{locked}': its firmware cannot change now")
            cmd_id = t["target_cmd_id"] + 1
            line = make_update(t["target_boot"], cmd_id, image["sha256"], image["size"], key).rstrip("\n")
            c.execute("UPDATE targets SET target_cmd_id=? WHERE device_id=?", (cmd_id, device_id))
            cur = c.execute("INSERT INTO commands (device_id, type, line, created_ms) VALUES (?,?,?,?)",
                            (device_id, "target", line, self.now_ms()))
        log.info("FeT target %s: update to %s (%s) queued", device_id, image.get("version"), image["sha256"][:12])
        return cur.lastrowid

    def target_command(self, device_id: str, verb: str, settings: Optional[dict] = None) -> int:
        """Queue a signed command for a target running the FeT target firmware. Needs its key and the boot it
        reported (a command names that boot: one recorded earlier is refused after a restart). Changing settings is
        refused while the target is in a match."""
        if verb not in ("get", "set", "paper", "status", "sleep", "wake"):
            raise BadRequest("verb must be get, set, paper, status, sleep or wake")
        if (verb == "set") != bool(settings):
            raise BadRequest("set needs settings; the other verbs take none")
        with self.db.write() as c:
            t = c.execute("SELECT target_boot, target_cmd_id FROM targets WHERE device_id=? AND removed=0 AND banned=0",
                          (device_id,)).fetchone()
            if t is None:
                raise NotFound(f"unknown target {device_id}")
            key = self._target_key(c, device_id)
            if key is None or t["target_boot"] is None:
                raise BadRequest(f"{device_id} has not reported a key this server knows (FeT target firmware, set up "
                                 "with the flash station)")
            if verb in ("set", "sleep"):                                    # a sleeping target ignores shots
                locked = self.matches.lock_of(c, device_id)
                if locked:
                    raise BadRequest(f"{device_id} is in the match '{locked}': " +
                                     ("its settings cannot change now" if verb == "set" else "it cannot sleep now"))
            cmd_id = self._queue_target(c, device_id, verb, settings)
        if verb in ("sleep", "wake"):
            self.hub.publish({"type": "targets", "device_id": device_id})
        return cmd_id

    @staticmethod
    def _note_refusal(c, device_id: str, r: dict, why: str) -> None:
        """A reply this Pi cannot check: noted on the newest unanswered command with its id (any start: the board
        answers with its own), for Range Control to say why nothing happens."""
        c.execute("""UPDATE commands SET reply=? WHERE id=(SELECT id FROM commands WHERE device_id=? AND type='target'
                     AND reply IS NULL AND line LIKE ? ORDER BY id DESC LIMIT 1)""",
                  (why, device_id, f"FT1 C b=% i={int(r['id'])} %"))

    @staticmethod
    def _probe_pending(c, device_id: str) -> bool:
        return c.execute("""SELECT 1 FROM commands WHERE device_id=? AND type='target' AND reply IS NULL AND status IN ('queued','sent')
                            AND line LIKE '% status h=%'""", (device_id,)).fetchone() is not None

    REANCHOR_RESEND_MS = 10 * 60_000                    # a refused command older than this is not sent again

    def _reanchor(self, c, device_id: str, stale: int, r: dict, key: bytes) -> None:
        """A signed "wrong_boot": the board runs start r["boot"], not the one this Pi had (its count went back: a
        board erased and given the same key, or a hello missed). Commands from now on name that start; the refused
        command is signed again for it (if recent), then its settings and status are asked for, as at a new start.
        The command ids keep counting up (any id above the last the board took in this start is accepted). An old
        signed reply sent again could move this Pi to an old start: the next command's own "wrong_boot" moves it back."""
        cmd = c.execute("SELECT id, line, created_ms FROM commands WHERE device_id=? AND type='target' AND line LIKE ? ORDER BY id DESC LIMIT 1",
                        (device_id, f"FT1 C b={stale} i={int(r['id'])} %")).fetchone()
        if cmd is not None:
            c.execute("UPDATE commands SET reply='wrong_boot' WHERE id=?", (cmd["id"],))
        c.execute("UPDATE targets SET target_boot=? WHERE device_id=?", (r["boot"], device_id))
        log.warning("FeT target %s: runs start %d, not %d: commands now name it", device_id, r["boot"], stale)
        verb = cmd["line"].split(" ")[4] if cmd is not None else None
        if cmd is not None and verb not in ("get", "status") and self.now_ms() - cmd["created_ms"] <= self.REANCHOR_RESEND_MS:
            t = c.execute("SELECT target_cmd_id FROM targets WHERE device_id=?", (device_id,)).fetchone()
            cmd_id = t["target_cmd_id"] + 1
            head = f"FT1 C b={r['boot']} i={cmd_id} " + cmd["line"].rsplit(" h=", 1)[0].split(" ", 4)[4]
            c.execute("UPDATE targets SET target_cmd_id=? WHERE device_id=?", (cmd_id, device_id))
            c.execute("INSERT INTO commands (device_id, type, line, created_ms) VALUES (?,?,?,?)",
                      (device_id, "target", f"{head} h={mac(key, head.encode())}", self.now_ms()))
        self._queue_target(c, device_id, "get")
        self._queue_target(c, device_id, "status")

    def _queue_target(self, c, device_id: str, verb: str, settings: Optional[dict] = None) -> int:
        """Sign and queue one command for a FeT target whose key and boot are known (checked by the caller)."""
        t = c.execute("SELECT target_boot, target_cmd_id FROM targets WHERE device_id=?", (device_id,)).fetchone()
        key = self._target_key(c, device_id)
        cmd_id = t["target_cmd_id"] + 1
        try:
            line = make_command(t["target_boot"], cmd_id, verb, settings, key).rstrip("\n")
        except ValueError as exc:                                           # ProtoError: a bad name or value
            raise BadRequest(str(exc))
        if len(line) > 300:
            raise BadRequest("too many settings in one command")
        c.execute("UPDATE targets SET target_cmd_id=? WHERE device_id=?", (cmd_id, device_id))
        cur = c.execute("INSERT INTO commands (device_id, type, line, created_ms) VALUES (?,?,?,?)",
                        (device_id, "target", line, self.now_ms()))
        return cur.lastrowid

    def _recheck_supply(self, c, device_id: str, now: int) -> None:
        """A FeT target that said it had no 12 V supply is asked for its status again, at most once a minute, until it
        has: a board running from USB does not restart when its supply is plugged in, so its start-up status would stay."""
        t = c.execute("SELECT target_boot, target_status_json FROM targets WHERE device_id=?", (device_id,)).fetchone()
        if t is None or t["target_boot"] is None or not t["target_status_json"]:
            return
        st = json.loads(t["target_status_json"])
        if not isinstance(st.get("ps"), int) or st["ps"] >= SUPPLY_OK_MV or now - (st.get("at") or 0) < SUPPLY_RECHECK_MS:
            return
        if c.execute("""SELECT 1 FROM commands WHERE device_id=? AND type='target' AND status IN ('queued','sent') AND reply IS NULL
                        AND created_ms > ? AND line LIKE '% status h=%'""", (device_id, now - 5 * SUPPLY_RECHECK_MS)).fetchone():
            return                                          # one already on its way
        if self._target_key(c, device_id) is not None:
            self._queue_target(c, device_id, "status")

    def wake_in(self, c, device_id: str) -> None:
        """Wake a FeT target that is asleep or about to be (in the caller's transaction): taken by a shooter, or put
        into a match (a sleeping target ignores shots)."""
        t = c.execute("SELECT target_boot FROM targets WHERE device_id=?", (device_id,)).fetchone()
        if t is not None and t["target_boot"] is not None and self._target_key(c, device_id) is not None \
                and self._sleep_wanted(c, device_id):
            self._queue_target(c, device_id, "wake")

    @staticmethod
    def _sleep_wanted(c, device_id: str) -> bool:
        """A sleep or wake not answered yet decides; otherwise the target's own last word (a reply or its status)."""
        t = c.execute("SELECT target_asleep, target_boot FROM targets WHERE device_id=?", (device_id,)).fetchone()
        last = c.execute("""SELECT line, reply FROM commands WHERE device_id=? AND type='target' AND line LIKE ?
                            AND (line LIKE '% sleep h=%' OR line LIKE '% wake h=%') ORDER BY id DESC LIMIT 1""",
                         (device_id, f"FT1 C b={t['target_boot']} %")).fetchone()
        if last is not None and last["reply"] is None:
            return " sleep h=" in last["line"]
        return bool(t["target_asleep"])

    def queue_target_line(self, device_id: str, line: str) -> int:
        """One "FT1 C ..." line for a target running the FeT target firmware (built and signed by the server: the
        target checks the signature, the bridge only that it is one plain line). Not reachable from Range Control."""
        if not (isinstance(line, str) and 6 < len(line) <= 300 and line.startswith("FT1 C ")
                and all(0x20 <= ord(ch) <= 0x7E and ch not in "{}" for ch in line)):
            raise BadRequest("not a target command line")
        with self.db.write() as c:
            if c.execute("SELECT 1 FROM targets WHERE device_id=?", (device_id,)).fetchone() is None:
                raise NotFound(f"unknown target {device_id}")
            cur = c.execute("INSERT INTO commands (device_id, type, line, created_ms) VALUES (?,?,?,?)",
                            (device_id, "target", line, self.now_ms()))
            return cur.lastrowid

    def queue_firmware(self, device_id: str, image: dict) -> int:
        """Range Control: tell one target to fetch and install `image` (a FirmwareStore entry). Refused unless the target
        reported it can update itself (firmware 0.2.0+), the image fits and was built for the same flash size (a
        different layout would move the target's settings and queued shots out from under it)."""
        with self.db.write() as c:
            t = c.execute("SELECT * FROM targets WHERE device_id=? AND removed=0 AND banned=0", (device_id,)).fetchone()
            if t is None:
                raise NotFound(f"unknown target {device_id}")
            locked = self.matches.lock_of(c, device_id)
            if locked:
                raise BadRequest(f"{device_id} is in the match '{locked}': update it after the match")
            if not t["ota_space"]:
                raise BadRequest(f"{device_id} runs FeT Bridge firmware {t['bridge_fw'] or '?'}, which cannot update from the Pi: "
                                 "install 0.2.0 or newer by USB (or its /update page) once")
            if image["size"] > t["ota_space"]:
                raise BadRequest(f"{device_id} has room for {t['ota_space']} bytes; this image is {image['size']}")
            if t["flash_size"] and t["flash_size"] != image["flash_size"]:
                raise BadRequest(f"{device_id} runs a {_flash(t['flash_size'])} build; this image is a {_flash(image['flash_size'])} "
                                 "build. Installing it would lose the target's settings and queued shots: export the "
                                 "firmware with the matching Flash Size")
            busy = c.execute("SELECT 1 FROM commands WHERE device_id=? AND type='fw_update' AND status IN ('queued','sent')",
                             (device_id,)).fetchone()
            if busy:
                raise BadRequest(f"{device_id} already has a firmware update waiting")
            cur = c.execute("INSERT INTO commands (device_id, type, line, created_ms) VALUES (?,?,?,?)",
                            (device_id, "fw_update", f"{image['sha256']} {image['size']}", self.now_ms()))
        self.hub.publish({"type": "targets", "device_id": device_id})
        return cur.lastrowid

    def firmware_info(self, device_id: str) -> dict:
        """What a target reported about updating itself (for choosing its best image)."""
        r = self.db.conn().execute("SELECT bridge_fw, ota_space, flash_size FROM targets WHERE device_id=? AND removed=0 AND banned=0",
                                   (device_id,)).fetchone()
        if r is None:
            raise NotFound(f"unknown target {device_id}")
        return {"bridge_fw": r["bridge_fw"], "ota_space": r["ota_space"], "flash_size": r["flash_size"]}

    def firmware_jobs(self) -> dict:
        """The latest firmware update per target: {device_id: {status, result, sha256, created, ...}}."""
        out = {}
        for r in self.db.conn().execute(
                """SELECT * FROM commands WHERE id IN (SELECT MAX(id) FROM commands WHERE type='fw_update' GROUP BY device_id)"""):
            sha, _, size = (r["line"] or "").partition(" ")
            out[r["device_id"]] = {"id": r["id"], "status": r["status"], "result": r["result"], "sha256": sha,
                                   "size": int(size) if size.isdigit() else None, "created": iso(r["created_ms"]),
                                   "sent": iso(r["sent_ms"]) if r["sent_ms"] else None}
        return out

    # ---- control claim and modes -------------------------------------------
    @staticmethod
    def _check_client(client_id) -> str:
        if not isinstance(client_id, str) or not CLIENT_ID_RE.match(client_id):
            raise BadRequest("client_id must be 8-64 characters of A-Z a-z 0-9 _ -")
        return client_id

    @staticmethod
    def _lease_view(row, now: int, client_id: Optional[str] = None) -> dict:
        if row is None or row["expires_ms"] <= now:
            return {"held_by": None, "mine": False, "expires_in_s": 0}
        return {"held_by": row["holder_name"], "mine": client_id is not None and row["client_id"] == client_id,
                "expires_in_s": max(0, (row["expires_ms"] - now + 999) // 1000)}

    @staticmethod
    def _require_target(c, device_id: str) -> None:
        if c.execute("SELECT 1 FROM targets WHERE device_id=?", (device_id,)).fetchone() is None:
            raise NotFound(f"unknown target {device_id}")

    def acquire_control(self, device_id: str, client_id: str, name, takeover: bool = False) -> dict:
        """Claim (or renew) control. The claim expires unless renewed, so a closed browser frees the target."""
        self._check_client(client_id)
        name = name.strip()[:40] if isinstance(name, str) else ""
        if not name:
            raise BadRequest("name is required")
        now = self.now_ms()
        with self.db.write() as c:
            self._require_target(c, device_id)
            row = c.execute("SELECT * FROM leases WHERE device_id=?", (device_id,)).fetchone()
            free = row is None or row["expires_ms"] <= now
            mine = row is not None and row["client_id"] == client_id
            if not (free or mine or takeover):
                return {"granted": False, **self._lease_view(row, now, client_id)}
            changed = free or not mine or row["holder_name"] != name
            if mine and not free:
                c.execute("UPDATE leases SET holder_name=?, expires_ms=? WHERE device_id=?",
                          (name, now + self.lease_ms, device_id))
            else:
                c.execute("INSERT OR REPLACE INTO leases (device_id, client_id, holder_name, acquired_ms, expires_ms) "
                          "VALUES (?,?,?,?,?)", (device_id, client_id, name, now, now + self.lease_ms))
            row = c.execute("SELECT * FROM leases WHERE device_id=?", (device_id,)).fetchone()
            moved = (free or not mine) and self._practice_to_holder(c, device_id, name, now)
            if free or not mine:
                self.wake_in(c, device_id)                                  # a shooter takes it: lights on
        if changed:
            self.hub.publish({"type": "lease", "device_id": device_id})
        if moved:
            self.hub.publish({"type": "mode", "device_id": device_id})
        return {"granted": True, **self._lease_view(row, now, client_id)}

    def _practice_to_holder(self, c, device_id: str, name: str, now: int) -> bool:
        """A new holder takes over a live practice series that carries someone else's DEFAULT session name: an empty
        series is renamed, one with shots is closed and a fresh one starts, so nobody's shots land in another's
        session. Custom names, matches and ammo tests are left alone."""
        seg = c.execute("SELECT * FROM segments WHERE device_id=? AND ended_ms IS NULL ORDER BY id DESC LIMIT 1",
                        (device_id,)).fetchone()
        ser = self._series_of(c, seg) if seg else None
        if ser is None or ser["ended_ms"] is not None or ser["kind"] != "practice":
            return False
        m = DEFAULT_SESSION_RE.match(ser["shooter"] or "")
        if not m or m.group(2) != "Practice" or m.group(1) == name:
            return False
        new = session_name(name, "practice")
        if c.execute("SELECT 1 FROM shots WHERE series_id=? LIMIT 1", (ser["id"],)).fetchone() is None:
            c.execute("UPDATE series SET shooter=? WHERE id=?", (new, ser["id"]))
            c.execute("UPDATE segments SET shooter=? WHERE id=?", (new, seg["id"]))
        else:
            c.execute("UPDATE segments SET ended_ms=? WHERE id=?", (now, seg["id"]))
            c.execute("UPDATE series SET ended_ms=? WHERE id=?", (now, ser["id"]))
            sid = self._new_series(c, device_id, "practice", new, now)
            self._new_segment(c, device_id, seg["mode"], new, sid, now)
        return True

    def shooter_start_record(self, device_id: str, client_id) -> dict:
        """The shooter holding a lane's control claim starts record in an NRA-style sighting-and-record stage."""
        self._check_client(client_id)
        now = self.now_ms()
        c = self.db.conn()
        lease = c.execute("SELECT * FROM leases WHERE device_id=?", (device_id,)).fetchone()
        if lease is None or lease["expires_ms"] <= now or lease["client_id"] != client_id:
            raise Forbidden("take control of this target first")
        info = self.matches.target_info(c, device_id, now)
        if info is None:
            raise NotFound(f"{device_id} is not in a match")
        self.matches.command(info["match_id"], "start_record", lease["holder_name"], device_id=device_id)
        return self.matches.target_info(self.db.conn(), device_id, self.now_ms())

    def shooter_back_to_sighters(self, device_id: str, client_id) -> dict:
        """The shooter holding a lane's control claim goes back to sighters in a stage (only where the book allows it:
        NRA Smallbore 9.2); record shots carry on where they were when they start record again."""
        self._check_client(client_id)
        now = self.now_ms()
        c = self.db.conn()
        lease = c.execute("SELECT * FROM leases WHERE device_id=?", (device_id,)).fetchone()
        if lease is None or lease["expires_ms"] <= now or lease["client_id"] != client_id:
            raise Forbidden("take control of this target first")
        info = self.matches.target_info(c, device_id, now)
        if info is None:
            raise NotFound(f"{device_id} is not in a match")
        self.matches.command(info["match_id"], "back_to_sighters", lease["holder_name"], device_id=device_id)
        return self.matches.target_info(self.db.conn(), device_id, self.now_ms())

    def release_control(self, device_id: str, client_id: str) -> bool:
        self._check_client(client_id)
        with self.db.write() as c:
            cur = c.execute("DELETE FROM leases WHERE device_id=? AND client_id=?", (device_id, client_id))
            released = cur.rowcount == 1
        if released:
            self.hub.publish({"type": "lease", "device_id": device_id})
        return released

    def _require_lease(self, c, device_id: str, client_id: str, now: int):
        self._require_target(c, device_id)
        lease = c.execute("SELECT * FROM leases WHERE device_id=?", (device_id,)).fetchone()
        if lease is None or lease["expires_ms"] <= now or lease["client_id"] != client_id:
            raise Forbidden("take control of this target first")
        c.execute("UPDATE leases SET expires_ms=? WHERE device_id=?", (now + self.lease_ms, device_id))
        return lease

    def set_mode(self, device_id: str, client_id: str, mode, shooter=None, new_series: bool = False, label=None,
                 admin: bool = False) -> dict:
        """Switch practice / sighter / record / ammo test. Only the current holder of the control claim may do this.

        Practice is its own series. Sighter and record belong to a match series: moving between them
        stays in the same series, so record shots pick up where they left off. Changing between practice
        and match, changing the shooter, or asking for a new series starts a fresh series. An ammo test
        is its own open-ended series: the first shot is the reference (10.9) and the rest are measured from it.

        An ammo test has two names. The *shooter* is whoever was in control when the test started and does not
        change for the life of the test (a `shooter` argument is ignored). The *label* (ammo, lot) is free text
        that can be changed at any time without starting over; an empty label clears it.

        admin=True is Range Control: no control claim is needed (whoever holds one keeps it); default names use the
        holder's name if there is one, else RANGE_NAME."""
        if not admin:
            self._check_client(client_id)
        if mode not in MODES:
            raise BadRequest(f"mode must be one of {list(MODES)}")
        if shooter is not None:
            if not isinstance(shooter, str):
                raise BadRequest("shooter must be text")
            shooter = shooter.strip()[:60] or None
        if label is not None:
            if not isinstance(label, str):
                raise BadRequest("label must be text")
            label = label.strip()[:60] or ""
        now = self.now_ms()
        with self.db.write() as c:
            if admin:
                self._require_target(c, device_id)
                lease = c.execute("SELECT * FROM leases WHERE device_id=? AND expires_ms>?", (device_id, now)).fetchone()
                holder = lease["holder_name"] if lease else RANGE_NAME
            else:
                holder = self._require_lease(c, device_id, client_id, now)["holder_name"]
            locked = self.matches.lock_of(c, device_id)
            if locked:
                raise Forbidden(f"{device_id} is in the match '{locked}': Match Control runs it until the match ends")
            series_id, seg_id, shooter, changed = self._mode_change(c, device_id, mode, shooter, new_series, label, holder, now)
        if changed:
            self.hub.publish({"type": "mode", "device_id": device_id})
        return {"segment_id": seg_id, "series_id": series_id, "kind": KIND_OF_MODE.get(mode, "match"), "mode": mode,
                "shooter": shooter, "label": self.db.conn().execute("SELECT label FROM series WHERE id=?", (series_id,)).fetchone()[0],
                "started": iso(now)}

    def _set_mode_in(self, c, device_id: str, mode: str, session: str, now: int, new_series: bool = False) -> int:
        """Match Control's mode change, inside its own transaction (no claim, no lock check). Returns the series id."""
        series_id, _, _, changed = self._mode_change(c, device_id, mode, session, new_series, None, RANGE_NAME, now)
        if changed:
            self.hub.publish({"type": "mode", "device_id": device_id})
        return series_id

    def _move_series(self, c, from_dev: str, to_dev: str, series_id: int, now: int) -> None:
        """Match Control moved a shooter to another target: their series continues on the new target (in sighter mode,
        until the range officer says they are ready). The old target is left with no session: like a new target, it
        shows practice and its next shot starts a practice series. Shots fired on the old target before now stay in
        the series even if they arrive later (they are placed by event time)."""
        seg = c.execute("SELECT * FROM segments WHERE device_id=? AND ended_ms IS NULL ORDER BY id DESC LIMIT 1", (from_dev,)).fetchone()
        if seg is not None and seg["series_id"] == series_id:
            c.execute("UPDATE segments SET ended_ms=? WHERE id=?", (now, seg["id"]))
        other = c.execute("SELECT * FROM segments WHERE device_id=? AND ended_ms IS NULL ORDER BY id DESC LIMIT 1", (to_dev,)).fetchone()
        if other is not None:                          # whatever the new target was doing ends now
            c.execute("UPDATE segments SET ended_ms=? WHERE id=?", (now, other["id"]))
            if other["series_id"] is not None:
                c.execute("UPDATE series SET ended_ms=? WHERE id=? AND ended_ms IS NULL", (now, other["series_id"]))
        ser = c.execute("SELECT shooter FROM series WHERE id=?", (series_id,)).fetchone()
        c.execute("UPDATE series SET device_id=? WHERE id=?", (to_dev, series_id))
        self._new_segment(c, to_dev, "sighter", ser["shooter"], series_id, now)
        for d in (from_dev, to_dev):
            self.hub.publish({"type": "mode", "device_id": d})

    def _mode_change(self, c, device_id, mode, shooter, new_series, label, holder, now):
        kind = KIND_OF_MODE.get(mode, "match")
        seg = c.execute("SELECT * FROM segments WHERE device_id=? AND ended_ms IS NULL ORDER BY id DESC LIMIT 1",
                        (device_id,)).fetchone()
        ser = self._series_of(c, seg) if seg else None
        live_ammo = kind == "ammo" and ser is not None and ser["ended_ms"] is None and ser["kind"] == "ammo" and not new_series
        if kind == "ammo":
            shooter = ser["shooter"] if live_ammo else holder   # fixed for the test; takes whoever holds control
        elif shooter is None:                       # a custom session name carries over; a default one follows the kind
            prev = ser["shooter"] if ser is not None and ser["kind"] != "ammo" else None
            shooter = prev if prev and not DEFAULT_SESSION_RE.match(prev) else session_name(holder, kind)
        if live_ammo or (ser is not None and ser["ended_ms"] is None and ser["kind"] == kind and kind != "ammo"
                         and ser["shooter"] == shooter and not new_series):
            series_id = ser["id"]
            changed = seg["mode"] != mode
            if changed:
                c.execute("UPDATE segments SET ended_ms=? WHERE id=?", (now, seg["id"]))
                seg_id = self._new_segment(c, device_id, mode, shooter, series_id, now)
            else:
                seg_id = seg["id"]
            if kind == "ammo" and label is not None and (ser["label"] or "") != label:
                c.execute("UPDATE series SET label=? WHERE id=?", (label or None, series_id))
                changed = True
        else:
            if seg:
                c.execute("UPDATE segments SET ended_ms=? WHERE id=?", (now, seg["id"]))
            if ser is not None and ser["ended_ms"] is None:
                c.execute("UPDATE series SET ended_ms=? WHERE id=?", (now, ser["id"]))
            series_id = self._new_series(c, device_id, kind, shooter, now)
            if kind == "ammo" and label:
                c.execute("UPDATE series SET label=? WHERE id=?", (label, series_id))
            seg_id = self._new_segment(c, device_id, mode, shooter, series_id, now)
            changed = True
        return series_id, seg_id, shooter, changed

    def set_face(self, device_id: str, face_id) -> dict:
        """Range Control: the face now installed on a target (its mask and faceplate were swapped). Not while it is in a
        match. The live series, if it already has shots on another face, ends and a new one starts on this face (a
        series is scored on one face); an empty one just takes it."""
        if face_id not in F.FACES:
            raise BadRequest("face: one of " + ", ".join(F.FACES))
        now = self.now_ms()
        with self.db.write() as c:
            self._require_target(c, device_id)
            locked = self.matches.lock_of(c, device_id)
            if locked:
                raise Forbidden(f"{device_id} is in the match '{locked}': change its face after the match")
            c.execute("UPDATE targets SET face_id=? WHERE device_id=?", (face_id, device_id))
            seg = c.execute("SELECT * FROM segments WHERE device_id=? AND ended_ms IS NULL ORDER BY id DESC LIMIT 1",
                            (device_id,)).fetchone()
            ser = self._series_of(c, seg) if seg else None
            if ser is not None and ser["ended_ms"] is None and F.face(ser["face_id"]).id != face_id:
                if c.execute("SELECT 1 FROM shots WHERE series_id=? LIMIT 1", (ser["id"],)).fetchone() is None:
                    c.execute("UPDATE series SET face_id=? WHERE id=?", (face_id, ser["id"]))
                else:
                    lease = c.execute("SELECT * FROM leases WHERE device_id=? AND expires_ms>?", (device_id, now)).fetchone()
                    self._mode_change(c, device_id, seg["mode"], None, True, None, lease["holder_name"] if lease else RANGE_NAME, now)
        self.hub.publish({"type": "mode", "device_id": device_id})
        return {"device_id": device_id, "face": F.view(F.FACES[face_id])}

    SETTING_LIMITS = {"bull_size": (1, 100), "group_size": (1, 100), "total_practice": (1, 1000), "total_match": (1, 1000)}
    SETTING_KEYS = tuple(SETTING_LIMITS) + ("projectile_mm",)

    def set_settings(self, device_id: str, client_id: str, **values) -> dict:
        """Shots per bull / per aggregate group / in total. Applies to the live series and to new ones."""
        self._check_client(client_id)
        clean = {}
        for k, v in values.items():
            if v is None:
                continue
            if k == "projectile_mm":
                clean["projectile_h"] = even_h(v)
                continue
            if k not in self.SETTING_LIMITS:
                raise BadRequest(f"unknown setting {k}")
            lo, hi = self.SETTING_LIMITS[k]
            clean[k] = _int(v, k, lo, hi)
        now = self.now_ms()
        with self.db.write() as c:
            self._require_lease(c, device_id, client_id, now)
            if clean:
                cols = ", ".join(f"{k}=?" for k in clean)
                c.execute(f"UPDATE targets SET {cols} WHERE device_id=?", (*clean.values(), device_id))
                live = c.execute("""SELECT s.* FROM series s JOIN segments g ON g.series_id=s.id
                                    WHERE g.device_id=? AND g.ended_ms IS NULL ORDER BY g.id DESC LIMIT 1""",
                                 (device_id,)).fetchone()
                if live is not None and live["kind"] == "ammo":
                    if "projectile_h" in clean:             # a different projectile re-scores the whole test
                        c.execute("UPDATE series SET projectile_h=? WHERE id=?", (clean["projectile_h"], live["id"]))
                        self._rescore_series(c, live["id"])
                elif live is not None:
                    key = "total_match" if live["kind"] == "match" else None
                    c.execute("UPDATE series SET bull_size=COALESCE(?,bull_size), group_size=COALESCE(?,group_size), "
                              "total=COALESCE(?,total) WHERE id=?",
                              (clean.get("bull_size"), clean.get("group_size"), clean.get(key), live["id"]))
            t = c.execute("SELECT bull_size, group_size, total_practice, total_match, projectile_h FROM targets WHERE device_id=?",
                          (device_id,)).fetchone()
        self.hub.publish({"type": "mode", "device_id": device_id})
        return self._settings_view(t)

    @staticmethod
    def _settings_view(r) -> dict:
        return {"bull_size": r["bull_size"], "group_size": r["group_size"], "total_practice": r["total_practice"],
                "total_match": r["total_match"], "projectile_mm": r["projectile_h"] / 100.0}

    # ---- queries ------------------------------------------------------------
    @staticmethod
    def _segment_stats(c, seg_id: int) -> dict:
        r = c.execute("""SELECT COUNT(*) AS n, COALESCE(SUM(tenths),0) AS t, COALESCE(SUM(ring),0) AS ri,
                                COALESCE(SUM(is_miss),0) AS m FROM shots WHERE segment_id=?""", (seg_id,)).fetchone()
        return {"shots": r["n"], "misses": r["m"], "total_decimal": r["t"] / 10.0, "total_integer": r["ri"]}

    @staticmethod
    def _brief(r, off=(0, 0), checks=None) -> dict:
        miss = bool(r["is_miss"])
        return {"id": r["id"], "n": r["series_no"] if r["series_no"] is not None else r["shot_number"],
                "shot_number": r["shot_number"], "miss": miss, "ring": r["ring"], "decimal": r["tenths"] / 10.0,
                "inner": (not miss) and bool(r["inner"]),
                "x_mm": None if miss else (r["ax_h"] - off[0]) / 100.0,
                "y_mm": None if miss else (r["ay_h"] - off[1]) / 100.0,
                "check": (checks or {}).get(r["id"]),      # may not be one clean shot (matches._check): look at the target
                # when it was fired, and whether its signature was checked (1), not (0) or not known (older lines): Review
                "at": iso(r["event_ms"]) if "event_ms" in r.keys() else None, "auth": r["auth"] if "auth" in r.keys() else None}

    def _checks(self, c, series_id: int) -> tuple:
        """({shot id: why}, [unplaced reports]) for one series: shots too soon after another report or whose
        microphones disagree, and shots heard but not placed. Shown in practice too; only a match decides."""
        shots = c.execute("SELECT id, event_ms, series_no, misfit_um, stream, "
                          "EXISTS(SELECT 1 FROM echoes e WHERE e.source_event_id=shots.event_id) AS echoed "
                          "FROM shots WHERE series_id=?", (series_id,)).fetchall()
        un = c.execute("SELECT id, event_ms, stream FROM unplaced WHERE series_id=? ORDER BY event_ms, id", (series_id,)).fetchall()
        heard = [(r["event_ms"], r["id"], r["series_no"], False) for r in shots] + [(u["event_ms"], u["id"], None, True) for u in un]
        out = {}
        for r in shots:
            ck = _check(dict(r), heard, self.matches.close_ms)
            if ck:
                out[r["id"]] = ck[0]
        return out, [{"id": u["id"], "t": u["event_ms"], "stream": u["stream"]} for u in un]

    @staticmethod
    def _aggregate(rows) -> dict:
        return {"decimal": sum(r["tenths"] for r in rows) / 10.0, "integer": sum(r["ring"] for r in rows),
                "x": sum(1 for r in rows if not r["is_miss"] and r["inner"]),
                "misses": sum(1 for r in rows if r["is_miss"]), "shots": len(rows)}

    def _stream_view(self, c, ser, stream: str, bull=None, upto=None) -> dict:
        """Everything a screen needs about one stream (scored or sighter) of a series.

        upto=k shows the series as it stood after its first k shots (shot-by-shot review): the picture, the
        groups, the totals and the ammo-test statistics are all computed from those k shots only.
        full_count is always the real number of shots."""
        rows = c.execute("SELECT * FROM shots WHERE series_id=? AND stream=? ORDER BY series_no, id",
                         (ser["id"], stream)).fetchall()
        full = len(rows)
        every = rows
        if upto is not None:
            rows = rows[:max(0, upto)]
        checks, un = self._checks(c, ser["id"])
        view = self._stream_view_rows(c, ser, stream, rows, bull, checks)
        view["full_count"] = full
        if upto is not None and ser["kind"] != "ammo":         # review: every series of ten, to jump to one (user 2026-11-29)
            view["all_groups"] = self._groups(every, ser["group_size"])
        if upto is not None:                                    # shot-by-shot review: only what was heard by then
            un = [u for u in un if rows and u["t"] <= rows[-1]["event_ms"]]
        view["unplaced"] = [u for u in un if u["stream"] == stream]
        return view

    def _stream_view_rows(self, c, ser, stream: str, rows, bull=None, checks=None) -> dict:
        if ser["kind"] == "ammo":
            return self._ammo_view(ser, rows, checks)
        n, bs, gs = len(rows), ser["bull_size"], ser["group_size"]
        groups = self._groups(rows, gs)
        bull_count = max(1, -(-n // bs))
        idx = bull_count - 1 if bull is None else max(0, min(int(bull), bull_count - 1))
        return {"series_id": ser["id"], "kind": ser["kind"], "stream": stream, "shooter": ser["shooter"], "label": ser["label"],
                "open": ser["ended_ms"] is None, "count": n, "total": ser["total"] if stream == "scored" and ser["kind"] == "match" else None,
                "bull_size": bs, "group_size": gs, "agg": self._aggregate(rows), "groups": groups,
                "bull_index": idx, "bull_count": bull_count, **self._shot_stats(rows, F.face(ser["face_id"])),
                "bull_shots": [self._brief(r, checks=checks) for r in rows[idx * bs:(idx + 1) * bs]],
                "last_shot": self._brief(rows[-1], checks=checks) if rows else None, "face": F.view(F.face(ser["face_id"]))}

    TEN = 10                                            # shooters shoot in tens (user 2026-12-28)

    def _shot_stats(self, rows, face) -> dict:
        """For the lane page, the coach and the display: the average shot, the time between shots, the ten being shot
        (it starts again with the 11th) and that ten's centre (None until two of its shots are on the card)."""
        if not rows:
            return {"stats": {"average": None, "gap_last_ms": None, "gap_avg_ms": None}, "ten": [], "center": None}
        whole = F.view(face).get("decimal") is False
        total = sum(r["ring"] for r in rows) if whole else sum(r["tenths"] for r in rows) / 10.0
        times = sorted(r["event_ms"] for r in rows)
        gaps = [b - a for a, b in zip(times, times[1:])]
        ten = rows[(len(rows) - 1) // self.TEN * self.TEN:]
        on = [r for r in ten if not r["is_miss"]]
        center = None
        if len(on) >= 2:
            center = [round(sum(r[k] for r in on) / len(on) / 100.0, 2) for k in ("ax_h", "ay_h")]
        return {"stats": {"average": round(total / len(rows), 2), "gap_last_ms": gaps[-1] if gaps else None,
                          "gap_avg_ms": int(sum(gaps) / len(gaps)) if gaps else None},
                "ten": [self._brief(r) for r in ten], "center": center}

    def _groups(self, rows, gs: int) -> list:
        """The series of `gs` shots (tens): their numbers and totals."""
        out = []
        for i in range(0, len(rows), gs):
            chunk = rows[i:i + gs]
            out.append({"index": i // gs, "first": i + 1, "last": i + len(chunk), "complete": len(chunk) == gs, **self._aggregate(chunk)})
        return out

    def _ammo_view(self, ser, rows, checks=None) -> dict:
        """An ammo test: every shot is drawn relative to the first one, with the live group statistics."""
        ref = next((r for r in rows if not r["is_miss"]), None)
        off = (ref["ax_h"], ref["ay_h"]) if ref else (0, 0)
        pts = [(r["ax_h"] - off[0], r["ay_h"] - off[1]) for r in rows if not r["is_miss"]]
        n = len(rows)
        return {"series_id": ser["id"], "kind": "ammo", "stream": "scored", "shooter": ser["shooter"], "label": ser["label"],
                "open": ser["ended_ms"] is None, "count": n, "total": None,
                "bull_size": max(1, n), "group_size": max(1, n), "agg": self._aggregate(rows), "groups": [],
                "bull_index": 0, "bull_count": 1, "bull_shots": [self._brief(r, off, checks) for r in rows],
                "last_shot": self._brief(rows[-1], off, checks) if rows else None, "face": F.view(F.face(ser["face_id"])),
                "ammo": group_stats(pts, ser["projectile_h"]) | {"misses": sum(1 for r in rows if r["is_miss"])}}

    @staticmethod
    def _empty_view(t, kind: str = "practice") -> dict:
        zero = {"decimal": 0.0, "integer": 0, "x": 0, "misses": 0, "shots": 0}
        if kind == "ammo":
            return {"series_id": None, "kind": "ammo", "stream": "scored", "shooter": None, "label": None, "open": True, "count": 0,
                    "total": None, "bull_size": 1, "group_size": 1, "agg": zero, "groups": [], "bull_index": 0,
                    "bull_count": 1, "bull_shots": [], "last_shot": None, "full_count": 0,
                    "ammo": group_stats([], t["projectile_h"]) | {"misses": 0}, "face": F.view(F.face(t["face_id"]))}
        return {"stats": {"average": None, "gap_last_ms": None, "gap_avg_ms": None}, "ten": [], "center": None,
                "series_id": None, "kind": kind, "stream": "scored", "shooter": None, "label": None, "open": True, "count": 0,
                "total": t["total_match"] if kind == "match" else None,
                "bull_size": t["bull_size"], "group_size": t["group_size"], "agg": zero, "groups": [],
                "bull_index": 0, "bull_count": 1, "bull_shots": [], "last_shot": None, "full_count": 0,
                "face": F.view(F.face(t["face_id"]))}

    def list_targets(self, client_id: Optional[str] = None, staff: bool = False) -> list:
        now = self.now_ms()
        c = self.db.conn()
        rows = c.execute(
            """SELECT t.*, (SELECT COUNT(*) FROM shots s WHERE s.device_id=t.device_id) AS shot_count
               FROM targets t WHERE t.removed=0 AND t.banned=0 ORDER BY COALESCE(t.name, t.device_id), t.device_id""").fetchall()
        return [self.target_entry(c, r, now, client_id, staff) for r in rows]

    def target_entry(self, c, r, now: int, client_id: Optional[str] = None, staff: bool = False) -> dict:
        """One target as the screens see it (list_targets); r: its targets row with shot_count."""
        did = r["device_id"]
        seg = c.execute("SELECT * FROM segments WHERE device_id=? AND ended_ms IS NULL ORDER BY id DESC LIMIT 1",
                        (did,)).fetchone()
        ser = c.execute("SELECT * FROM series WHERE id=?", (seg["series_id"],)).fetchone() if seg and seg["series_id"] else None
        mode = seg["mode"] if seg else "practice"
        if ser is not None:
            view = self._stream_view(c, ser, "sighter" if mode == "sighter" else "scored")
        else:
            view = self._empty_view(r, KIND_OF_MODE.get(mode, "match"))
        lease = c.execute("SELECT * FROM leases WHERE device_id=?", (did,)).fetchone()
        return {
            "device_id": did, "name": r["name"] or did, "lane": r["lane"],
            "online": (now - r["last_seen_ms"]) <= self.offline_after_ms,
            "last_seen": iso(r["last_seen_ms"]), "last_seen_ms": r["last_seen_ms"],
            "arduino_version": r["arduino_version"], "arduino_sn": r["arduino_sn"],
            "bridge_fw": r["bridge_fw"], "rssi": r["rssi"], "queue_depth": r["queue_depth"],
            "overflow_count": r["overflow_count"], "ip": r["last_ip"], "shot_count": r["shot_count"],
            "calibre_x10": r["calibre_x10"],
            "mode": mode, "kind": view["kind"], "shooter": view["shooter"], "label": view["label"], "series_id": view["series_id"],
            "settings": self._settings_view(r),
            "lease": self._lease_view(lease, now, client_id), "view": view,
            "match": self._match_info(c, did, now),
            "v_ref": self._v_ref(c, r),
            "power": self._power(r),
            "installed_face": F.face(r["face_id"]).id,          # the mask and faceplate on the target (Range Control)
            # who is signed in (P2): everyone sees the name the athlete chose for public pages; only staff (Range
            # Control, Match Control) and the deepTENS link see their full name, number and id (user, 2026-11-10)
            "athlete": self.athletes.on(c, did) if staff else self.athletes.public_view(self.athletes.on(c, did)),
            "signin_url": self.athletes.signin_url(did, r["lane"], now) if self.athletes.on(c, did) is None else None,
            "claim": self.athletes.claim_view(did),             # a poster's claim waiting for a shot here (public name only)
            "coaching": self.coaching.on(c, did, now),           # a coach asking for, or connected to, this lane
        }

    @staticmethod
    def _power(r) -> Optional[dict]:
        """The 12 V supply as the target measured it (FeT target firmware 0.4.2+ on the ESP32 board; the Mega cannot):
        volts, ok (at least 10 V; else it runs from USB alone and its sensors and lights have no power), when."""
        st = json.loads(r["target_status_json"]) if r["target_status_json"] else {}
        if not isinstance(st.get("ps"), int):
            return None
        return {"volts": round(st["ps"] / 1000, 1), "ok": st["ps"] >= SUPPLY_OK_MV, "at": iso(st["at"]) if st.get("at") else None}

    @staticmethod
    def _v_ref(c, r) -> Optional[dict]:
        """The trip point (V_REF) for the target's page: FeT target firmware measures it when asked (status), the
        original freETarget firmware sends it with every shot (the latest shot's, one row by the index)."""
        st = json.loads(r["target_status_json"]) if r["target_status_json"] else {}
        if isinstance(st.get("vr"), int):
            return {"volts": round(st["vr"] / 1000, 2), "at": iso(st["at"]) if st.get("at") else None, "from": "target"}
        last = c.execute("SELECT v_ref, event_ms FROM shots WHERE device_id=? ORDER BY id DESC LIMIT 1", (r["device_id"],)).fetchone()
        if last is None or last["v_ref"] is None:
            return None
        return {"volts": last["v_ref"], "at": iso(last["event_ms"]), "from": "shot"}

    DELIVERY_GOAL_MS = 5000                             # the 5-second goal (docs/PLAN-deeptens.md)
    DELIVERY_WINDOW_MS = 24 * 3600 * 1000

    def delivery(self) -> dict:
        """How long each target's shots took from its bridge to this server, over the last 24 h: per target the
        number of shots, the worst and the median time, and how many took longer than the 5-second goal. The time a
        shot reached the bridge is its boot start (the quickest request's estimate) plus the bridge's uptime then;
        shots of an unknown boot are left out. Late shots after a WiFi or server outage count too: that is when they
        came."""
        since = self.now_ms() - self.DELIVERY_WINDOW_MS
        rows = self.db.conn().execute(
            """SELECT device_id, recv_ms - event_ms - CASE WHEN type='shot' THEN ? ELSE 0 END AS ms FROM events
               WHERE type IN ('shot', 'target_shot') AND time_quality != 'unknown' AND event_ms > ?""",
            (self.shot_lag_ms, since)).fetchall()
        per: dict = {}
        for r in rows:
            per.setdefault(r["device_id"], []).append(max(0, r["ms"]))
        out = {}
        for did, ms in per.items():
            ms.sort()
            out[did] = {"shots": len(ms), "worst_ms": ms[-1], "median_ms": ms[(len(ms) - 1) // 2],
                        "over_goal": sum(1 for m in ms if m > self.DELIVERY_GOAL_MS), "goal_ms": self.DELIVERY_GOAL_MS}
        return out

    # ---- Range Control (the HTTP layer checks the admin session) ------------
    def admin_view(self) -> dict:
        """Every target for Range Control, plus the banned ones (which no other screen shows)."""
        banned = [{"device_id": r["device_id"], "name": r["name"] or r["device_id"], "ip": r["last_ip"],
                   "last_seen": iso(r["last_seen_ms"]), "bridge_fw": r["bridge_fw"]}
                  for r in self.db.conn().execute("SELECT * FROM targets WHERE banned=1 ORDER BY COALESCE(name, device_id)")]
        targets = self.list_targets(None, staff=True)
        jobs = self.firmware_jobs()
        delivery = self.delivery()
        for t in targets:
            r = self.db.conn().execute("SELECT ota_space, flash_size, link_json, uptime_ms FROM targets WHERE device_id=?", (t["device_id"],)).fetchone()
            t["ota_space"], t["flash_size"] = r["ota_space"], r["flash_size"]
            t["link"] = wifilink.view(json.loads(r["link_json"]) if r["link_json"] else None, r["uptime_ms"])
            t["fw_job"] = jobs.get(t["device_id"])
            t["delivery"] = delivery.get(t["device_id"])
            t["sights"] = self.sights_state(self.db.conn(), t["device_id"])          # the range master's sights (practice)
            t["sights_cpr"] = self.db.conn().execute("SELECT sights_cpr FROM targets WHERE device_id=?", (t["device_id"],)).fetchone()[0]
            ft = self.db.conn().execute("""SELECT key_fp, target_boot, target_settings_id, target_settings_json, board_rev, arduino_version,
                                                  hello_key_fp, target_seen_ms, target_status_json, target_asleep FROM targets WHERE device_id=?""",
                                        (t["device_id"],)).fetchone()
            if ft["key_fp"] or ft["target_settings_json"] or ft["target_seen_ms"] or (ft["arduino_version"] or "").startswith("FeT target "):
                cmds = self.db.conn().execute("""SELECT id, line, status, result, reply, created_ms FROM commands
                                                 WHERE device_id=? AND type='target' ORDER BY id DESC LIMIT 5""", (t["device_id"],))
                v = ft["arduino_version"] or ""
                t["fet_target"] = {"key_fp": ft["key_fp"], "boot": ft["target_boot"], "settings_id": ft["target_settings_id"],
                                   "board_rev": ft["board_rev"], "esp32": (ft["board_rev"] or 0) >= self.ESP32_REV,
                                   "hello_key_fp": ft["hello_key_fp"], "seen": iso(ft["target_seen_ms"]) if ft["target_seen_ms"] else None,
                                   "status": json.loads(ft["target_status_json"]) if ft["target_status_json"] else None,
                                   "asleep": bool(ft["target_asleep"]),
                                   "version": v[len("FeT target "):] if v.startswith("FeT target ") else None,
                                   "settings": json.loads(ft["target_settings_json"]) if ft["target_settings_json"] else None,
                                   "commands": [{"id": c["id"], "verb": c["line"].split(" ")[4], "status": c["status"],
                                                 "reply": c["reply"], "result": c["result"], "created": iso(c["created_ms"])} for c in cmds]}
        return {"targets": targets, "banned": banned}

    def remove_target(self, device_id: str) -> None:
        """Hide a dead target. Its history stays; if it ever reports again it is back automatically."""
        with self.db.write() as c:
            self._require_target(c, device_id)
            locked = self.matches.lock_of(c, device_id)
            if locked:
                raise BadRequest(f"{device_id} is in the match '{locked}'")
            c.execute("UPDATE targets SET removed=1, lane=NULL WHERE device_id=?", (device_id,))   # its lane is free again
            c.execute("DELETE FROM leases WHERE device_id=?", (device_id,))
        self.hub.publish({"type": "targets", "device_id": device_id})

    def set_banned(self, device_id: str, banned: bool) -> None:
        """A banned target's reports are refused (403) and nothing it sends is stored; unbanning lets it back."""
        with self.db.write() as c:
            self._require_target(c, device_id)
            locked = self.matches.lock_of(c, device_id) if banned else None
            if locked:
                raise BadRequest(f"{device_id} is in the match '{locked}'")
            c.execute("UPDATE targets SET banned=?, removed=0 WHERE device_id=?", (int(bool(banned)), device_id))
            if banned:
                c.execute("UPDATE targets SET lane=NULL WHERE device_id=?", (device_id,))
                c.execute("DELETE FROM leases WHERE device_id=?", (device_id,))
        self.hub.publish({"type": "targets", "device_id": device_id})

    def _match_info(self, c, device_id: str, now: int):
        """A target's match clock for its screen. Never allowed to break the target list: on an error the target shows
        without it (and the error is logged), so scoring screens keep working whatever happens in Match Control."""
        try:
            return self.matches.target_info(c, device_id, now)
        except Exception:
            log.exception("match info for %s", device_id)
            return None

    def list_series(self, device_id: str, limit: int = 50) -> list:
        limit = max(1, min(int(limit), 500))
        c = self.db.conn()
        out = []
        for g in c.execute("SELECT * FROM series WHERE device_id=? ORDER BY id DESC LIMIT ?", (device_id, limit)).fetchall():
            item = {"id": g["id"], "kind": g["kind"], "shooter": g["shooter"], "label": g["label"], "started": iso(g["started_ms"]),
                    "ended": iso(g["ended_ms"]) if g["ended_ms"] is not None else None, "open": g["ended_ms"] is None,
                    "bull_size": g["bull_size"], "group_size": g["group_size"], "total": g["total"] if g["kind"] == "match" else None}
            for stream in ("scored", "sighter"):
                rows = c.execute("SELECT tenths, ring, is_miss, inner FROM shots WHERE series_id=? AND stream=?",
                                 (g["id"], stream)).fetchall()
                item[stream] = self._aggregate(rows)
            if g["kind"] == "ammo":
                item["ammo"] = self._stream_view(c, g, "scored")["ammo"]
            out.append(item)
        return out

    # ---- sights on the lane's display (user 2026-11-22) --------------------
    SIGHT_ACTIONS = ("start", "show", "hide", "group", "end")

    @staticmethod
    def clicks(move_mm: float, cpr: float, ring_mm: float) -> int:
        """Whole clicks, nearest, a half rounding away from zero (as the lane view's clicksFor)."""
        import math
        c = math.floor(abs(move_mm * cpr / ring_mm) + 0.5)
        return -c if c and move_mm < 0 else c

    def _live_practice(self, c, device_id: str):
        """The target's live practice series (in practice mode, in no match), or None."""
        ser = c.execute("""SELECT s.* FROM series s JOIN segments g ON g.series_id=s.id
                           WHERE g.device_id=? AND g.ended_ms IS NULL ORDER BY g.id DESC LIMIT 1""", (device_id,)).fetchone()
        seg = c.execute("SELECT mode FROM segments WHERE device_id=? AND ended_ms IS NULL ORDER BY id DESC LIMIT 1", (device_id,)).fetchone()
        if ser is None or ser["kind"] != "practice" or seg is None or seg["mode"] != "practice" or self.matches.lock_of(c, device_id):
            return None
        return ser

    def _last_n(self, c, series_id: int) -> int:
        return c.execute("SELECT COALESCE(MAX(series_no), 0) FROM shots WHERE series_id=? AND stream='scored'", (series_id,)).fetchone()[0]

    def set_sights(self, device_id: str, action, cpr=None, clicks=None) -> dict:
        """Range Control (the range master): sights on a practice lane's display. start: from the next shot, with clicks
        per ring (default the lane's last, else 4); show / hide: the adjustment on the display (the shooter estimates
        first); group: a new group from the next shot (after an adjustment), the adjustment hidden; end: back to the
        normal screen. Never in a match. The shooter sees clicks only (never rings)."""
        if action not in self.SIGHT_ACTIONS:
            raise BadRequest("action must be one of " + ", ".join(self.SIGHT_ACTIONS))
        if cpr is not None:
            if isinstance(cpr, bool) or not isinstance(cpr, (int, float)) or not 0 < cpr <= 100:
                raise BadRequest("clicks per ring: a number above 0, at most 100 (e.g. 4)")
            cpr = round(float(cpr), 2)
        with self.db.write() as c:
            t = c.execute("SELECT sights_json, sights_cpr FROM targets WHERE device_id=? AND removed=0 AND banned=0", (device_id,)).fetchone()
            if t is None:
                raise NotFound(f"unknown target {device_id}")
            cur = json.loads(t["sights_json"]) if t["sights_json"] else None
            if action == "end":
                c.execute("UPDATE targets SET sights_json=NULL WHERE device_id=?", (device_id,))
            else:
                ser = self._live_practice(c, device_id)
                if ser is None:
                    raise BadRequest(f"{device_id} is not in practice: sights are for practice only (never in a match)")
                if action != "start" and cur is None:
                    raise BadRequest("start sights first")
                if action in ("start", "group"):
                    cur = {"series_id": ser["id"], "after": self._last_n(c, ser["id"]), "show": False}
                else:
                    cur["show"] = action == "show"
                    cur.pop("clicks", None)
                    if clicks is not None:                  # the coach's own numbers instead of the computed ones
                        cur["clicks"] = clicks
                c.execute("UPDATE targets SET sights_json=?, sights_cpr=? WHERE device_id=?",
                          (json.dumps(cur), cpr if cpr is not None else t["sights_cpr"], device_id))
        self.hub.publish({"type": "targets", "device_id": device_id})
        return self.sights_state(self.db.conn(), device_id)

    def sights_state(self, c, device_id: str, shots: bool = False, reveal: bool = False) -> Optional[dict]:
        """The sights on a lane now, or None (off, or the lane left practice). The group is the live practice series'
        shots after the mark (a new series, e.g. New series: from its first shot). clicks only while shown."""
        t = c.execute("SELECT sights_json, sights_cpr FROM targets WHERE device_id=?", (device_id,)).fetchone()
        if t is None or not t["sights_json"]:
            return None
        cur = json.loads(t["sights_json"])
        ser = self._live_practice(c, device_id)
        if ser is None:
            return None
        after = cur["after"] if cur.get("series_id") == ser["id"] else 0
        sug = self.sight_suggestion(ser["id"], after)
        out = {"show": bool(cur.get("show")), "cpr": t["sights_cpr"], "ready": sug["ready"], "min_shots": sug["min_shots"],
               "shots": sug["shots"], "on_paper": sug["on_paper"], "misses": sug["misses"], "clicks": None}
        if sug["ready"]:
            out["center_h"] = [int(round(sug["center_x_mm"] * 100)), int(round(sug["center_y_mm"] * 100))]
            out["flyers"] = sug["flyers"]
            if reveal:                                  # the coach's page: the computed clicks before they are shown
                out["suggested"] = {"x": self.clicks(sug["move_x_mm"], t["sights_cpr"], sug["ring_mm"]),
                                    "y": self.clicks(sug["move_y_mm"], t["sights_cpr"], sug["ring_mm"])}
            if out["show"]:
                out["clicks"] = {"x": self.clicks(sug["move_x_mm"], t["sights_cpr"], sug["ring_mm"]),
                                 "y": self.clicks(sug["move_y_mm"], t["sights_cpr"], sug["ring_mm"])}
                out["clicks"].update(cur.get("clicks") or {})
        if shots:
            out["points"] = [{"n": p["n"], "x_h": int(round(p["x_mm"] * 100)), "y_h": int(round(p["y_mm"] * 100)), "miss": False,
                              "flyer": p["flyer"]} for p in sug["points"]] if sug["ready"] else self._sight_points(c, ser["id"], after)
        return out

    @staticmethod
    def _sight_points(c, series_id: int, after: int) -> list:
        """The group's shots on paper before there are enough for a suggestion (the display shows them anyway)."""
        return [{"n": r["series_no"], "x_h": r["ax_h"], "y_h": r["ay_h"], "miss": False, "flyer": False}
                for r in c.execute("SELECT series_no, ax_h, ay_h FROM shots WHERE series_id=? AND stream='scored' AND series_no>? "
                                   "AND is_miss=0 ORDER BY series_no, id", (series_id, after))]

    def recent_shots(self, c, series_id: int, stream: str, n: int = 60) -> list:
        """The last n shots of one stream of a series, oldest first (the live board's 60-shot series)."""
        rows = c.execute("SELECT * FROM shots WHERE series_id=? AND stream=? ORDER BY series_no DESC, id DESC LIMIT ?",
                         (series_id, stream, n)).fetchall()
        return [self._brief(r) for r in reversed(rows)]

    def series_view(self, series_id: int, stream: str = "scored", bull=None, upto=None) -> dict:
        if stream not in ("scored", "sighter"):
            raise BadRequest("stream must be scored or sighter")
        c = self.db.conn()
        ser = c.execute("SELECT * FROM series WHERE id=?", (series_id,)).fetchone()
        if ser is None:
            raise NotFound(f"unknown series {series_id}")
        view = self._stream_view(c, ser, stream, bull, upto)
        view["started"] = iso(ser["started_ms"])
        view["ended"] = iso(ser["ended_ms"]) if ser["ended_ms"] is not None else None
        view["device_id"] = ser["device_id"]
        return view

    def sight_suggestion(self, series_id: int, after: int = 0) -> dict:
        """Sight adjustment for a practice series, from its shots numbered above `after` (the last adjustment)."""
        c = self.db.conn()
        ser = c.execute("SELECT * FROM series WHERE id=?", (series_id,)).fetchone()
        if ser is None:
            raise NotFound(f"unknown series {series_id}")
        if ser["kind"] != "practice":
            raise BadRequest("sight adjustment is only for practice series")
        rows = c.execute("SELECT series_no, is_miss, ax_h, ay_h FROM shots WHERE series_id=? AND stream='scored' AND series_no>? "
                         "ORDER BY series_no, id", (series_id, int(after))).fetchall()
        out = suggest([{"n": r["series_no"], "miss": bool(r["is_miss"]), "x_h": r["ax_h"], "y_h": r["ay_h"]} for r in rows],
                      F.face(ser["face_id"]).ring_step / F.TU_PER_MM)
        out.update({"series_id": series_id, "after": int(after)})
        return out

    @staticmethod
    def _segment_stats(c, seg_id: int) -> dict:
        r = c.execute("""SELECT COUNT(*) AS n, COALESCE(SUM(tenths),0) AS t, COALESCE(SUM(ring),0) AS ri,
                                COALESCE(SUM(is_miss),0) AS m FROM shots WHERE segment_id=?""", (seg_id,)).fetchone()
        return {"shots": r["n"], "misses": r["m"], "total_decimal": r["t"] / 10.0, "total_integer": r["ri"]}

    def list_segments(self, device_id: str, limit: int = 50) -> list:
        limit = max(1, min(int(limit), 500))
        c = self.db.conn()
        out = []
        for g in c.execute("SELECT * FROM segments WHERE device_id=? ORDER BY id DESC LIMIT ?", (device_id, limit)):
            out.append({"id": g["id"], "series_id": g["series_id"], "mode": g["mode"], "shooter": g["shooter"],
                        "started": iso(g["started_ms"]),
                        "ended": iso(g["ended_ms"]) if g["ended_ms"] is not None else None,
                        "open": g["ended_ms"] is None, **self._segment_stats(c, g["id"])})
        return out

    def list_shots(self, device_id: str, since_id: int = 0, limit: int = 200, segment_id: Optional[int] = None) -> list:
        limit = max(1, min(int(limit), 1000))
        sql = """SELECT s.*, g.mode AS seg_mode, g.shooter AS seg_shooter FROM shots s
                 LEFT JOIN segments g ON g.id = s.segment_id WHERE s.device_id=? AND s.id>?"""
        args: list = [device_id, since_id]
        if segment_id is not None:
            sql += " AND s.segment_id=?"
            args.append(segment_id)
        rows = self.db.conn().execute(sql + " ORDER BY s.id LIMIT ?", (*args, limit)).fetchall()
        out = []
        for r in rows:
            miss = bool(r["is_miss"])
            out.append({
                "id": r["id"], "time": iso(r["event_ms"]), "shot_number": r["shot_number"], "miss": miss,
                "x_mm": None if miss else r["ax_h"] / 100.0, "y_mm": None if miss else r["ay_h"] / 100.0,
                "raw_x_mm": None if miss else r["x_h"] / 100.0, "raw_y_mm": None if miss else r["y_h"] / 100.0,
                "ring": r["ring"], "decimal": r["tenths"] / 10.0,
                "counts": {"N": r["n"], "E": r["e"], "S": r["s"], "W": r["w"]},
                "scoring_version": r["scoring_version"],
                "segment_id": r["segment_id"], "series_id": r["series_id"], "series_no": r["series_no"],
                "stream": r["stream"], "inner": (not miss) and bool(r["inner"]),
                "mode": r["seg_mode"] or "practice", "shooter": r["seg_shooter"],
            })
        return out

    def activity(self) -> dict:
        """Is the range in use? Matches running now and when the last shot arrived (the nightly Pi update waits for a
        quiet range)."""
        c = self.db.conn()
        running = c.execute("SELECT COUNT(*) FROM matches WHERE state IN ('running','paused','holding','overtime')").fetchone()[0]
        last = c.execute("SELECT recv_ms FROM events WHERE type='shot' ORDER BY id DESC LIMIT 1").fetchone()
        return {"matches_running": running, "last_shot_ms": last[0] if last else None, "now_ms": self.now_ms()}

    def conflict_count(self) -> int:
        return self.db.conn().execute("SELECT COUNT(*) FROM event_conflicts").fetchone()[0]

    # ---- maintenance --------------------------------------------------------
    def rescore(self) -> int:
        """Recompute scores from stored (aligned) coordinates. Raw events are never touched."""
        n = 0
        with self.db.write() as c:
            for r in c.execute("""SELECT s.id, s.ax_h, s.ay_h, s.face_id FROM shots s LEFT JOIN series g ON g.id=s.series_id
                                  WHERE s.is_miss=0 AND COALESCE(g.kind,'') != 'ammo'""").fetchall():
                sc = F.score(F.face(r["face_id"]), r["ax_h"], r["ay_h"])          # on the face it was shot on
                c.execute("UPDATE shots SET ring=?, tenths=?, inner=?, scoring_version=? WHERE id=?",
                          (sc.ring, sc.tenths, int(sc.inner), SCORING_VERSION, r["id"]))
                n += 1
            for g in c.execute("SELECT id FROM series WHERE kind='ammo'").fetchall():
                n += self._rescore_series(c, g["id"])
            n += self._recover_unplaced(c)
            for r in c.execute("""SELECT id, device_id, x_h, y_h, n, e, s, w, temp_c FROM shots WHERE is_miss=0 AND misfit_um IS NULL
                                  AND auth IS NULL AND n IS NOT NULL AND e IS NOT NULL AND s IS NOT NULL AND w IS NOT NULL""").fetchall():
                g = self._geometry(c, r["device_id"])            # freETarget shots from before misfits were kept
                sol = solve(timers_from_reported([r["n"], r["e"], r["s"], r["w"]], r["x_h"] / 100.0, r["y_h"] / 100.0, g), g,
                            20.0 if r["temp_c"] is None else r["temp_c"])
                if sol.ok and sol.residual_mm is not None:
                    c.execute("UPDATE shots SET misfit_um=? WHERE id=?", (int(round(sol.residual_mm * 1000)), r["id"]))
        return n

    def _recover_unplaced(self, c) -> int:
        """Shot lines once refused for "x":NAN (before unplaced shots were kept): kept now, the error cleared."""
        n = 0
        for ev in c.execute("""SELECT e.id, e.device_id, e.event_ms, e.raw FROM events e LEFT JOIN unplaced u ON u.event_id = e.id
                               WHERE e.type='shot' AND e.parse_error IS NOT NULL AND e.raw IS NOT NULL AND u.id IS NULL""").fetchall():
            try:
                sl = parse_shot_line(ev["raw"])
            except PARSE_ERRORS:
                continue
            if sl.unplaced:
                self._store_unplaced(c, ev["id"], ev["device_id"], ev["event_ms"], sl.shot, (sl.n, sl.e, sl.s, sl.w))
                c.execute("UPDATE events SET parse_error=NULL WHERE id=?", (ev["id"],))
                n += 1
        return n

    @staticmethod
    def _rescore_series(c, series_id: int) -> int:
        """Ammo test scores depend on the first shot and the projectile size, so they are recomputed together."""
        ser = c.execute("SELECT projectile_h, face_id FROM series WHERE id=?", (series_id,)).fetchone()
        ref = None
        n = 0
        for r in c.execute("SELECT id, ax_h, ay_h FROM shots WHERE series_id=? AND is_miss=0 ORDER BY series_no, id",
                           (series_id,)).fetchall():
            if ref is None:
                ref = r
            ring, tenths, inner = ammo_score(r["ax_h"], r["ay_h"], None if r is ref else ref, ser["projectile_h"], ser["face_id"])
            c.execute("UPDATE shots SET ring=?, tenths=?, inner=?, scoring_version=? WHERE id=?",
                      (ring, tenths, int(inner), SCORING_VERSION, r["id"]))
            n += 1
        return n


def _str(v, limit: int = 100) -> Optional[str]:
    return v[:limit] if isinstance(v, str) else None
