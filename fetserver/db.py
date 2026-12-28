"""SQLite storage: WAL, synchronous=FULL, explicit transactions, versioned migrations."""
from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager

log = logging.getLogger("fetserver.db")

# Each entry upgrades the schema by one version (PRAGMA user_version).
MIGRATIONS = [
    """
    CREATE TABLE targets (
        device_id       TEXT PRIMARY KEY,
        name            TEXT,
        arduino_sn      INTEGER,
        arduino_version TEXT,
        bridge_fw       TEXT,
        calibre_x10     INTEGER NOT NULL DEFAULT 45,
        align_x_h       INTEGER NOT NULL DEFAULT 0,
        align_y_h       INTEGER NOT NULL DEFAULT 0,
        first_seen_ms   INTEGER NOT NULL,
        last_seen_ms    INTEGER NOT NULL,
        last_ip         TEXT,
        rssi            INTEGER,
        queue_depth     INTEGER,
        overflow_count  INTEGER,
        boot_count      INTEGER,
        uptime_ms       INTEGER,
        config_json     TEXT
    );
    CREATE TABLE boots (
        device_id     TEXT NOT NULL,
        boot_count    INTEGER NOT NULL,
        boot_start_ms INTEGER NOT NULL,
        PRIMARY KEY (device_id, boot_count)
    );
    -- Append-only record of everything a target sent. Never updated except parse_error.
    CREATE TABLE events (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id    TEXT NOT NULL,
        boot_count   INTEGER NOT NULL,
        seq          INTEGER NOT NULL,
        type         TEXT NOT NULL,
        event_ms     INTEGER NOT NULL,
        time_quality TEXT NOT NULL,
        recv_ms      INTEGER NOT NULL,
        uptime_ms    INTEGER,
        raw          TEXT,
        data_json    TEXT,
        parse_error  TEXT,
        UNIQUE (device_id, boot_count, seq)
    );
    CREATE INDEX events_time ON events (device_id, event_ms);
    -- Derived from events; can be rebuilt (rescore) without touching raw data.
    CREATE TABLE shots (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id        INTEGER NOT NULL UNIQUE REFERENCES events(id),
        device_id       TEXT NOT NULL,
        event_ms        INTEGER NOT NULL,
        shot_number     INTEGER,
        is_miss         INTEGER NOT NULL,
        x_h             INTEGER,
        y_h             INTEGER,
        ax_h            INTEGER,
        ay_h            INTEGER,
        n INTEGER, e INTEGER, s INTEGER, w INTEGER,
        arduino_time_s  REAL,
        v_ref           REAL,
        temp_c          REAL,
        face            INTEGER,
        calibre_x10     INTEGER,
        scoring_version INTEGER NOT NULL,
        ring            INTEGER NOT NULL,
        tenths          INTEGER NOT NULL
    );
    CREATE INDEX shots_target ON shots (device_id, id);
    CREATE TABLE commands (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id  TEXT NOT NULL,
        type       TEXT NOT NULL,
        line       TEXT,
        created_ms INTEGER NOT NULL,
        sent_ms    INTEGER,
        acked_ms   INTEGER,
        status     TEXT NOT NULL DEFAULT 'queued',
        result     TEXT
    );
    CREATE INDEX commands_pending ON commands (device_id, status);
    """,
    """
    -- A segment is a stretch of time on one target in one mode (practice / sighter / record).
    CREATE TABLE segments (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id  TEXT NOT NULL,
        mode       TEXT NOT NULL,
        shooter    TEXT,
        started_ms INTEGER NOT NULL,
        ended_ms   INTEGER
    );
    CREATE INDEX segments_target ON segments (device_id, started_ms);
    ALTER TABLE shots ADD COLUMN segment_id INTEGER;
    CREATE INDEX shots_segment ON shots (segment_id);
    -- Who is currently allowed to change a target's mode. Expires unless renewed.
    CREATE TABLE leases (
        device_id   TEXT PRIMARY KEY,
        client_id   TEXT NOT NULL,
        holder_name TEXT NOT NULL,
        acquired_ms INTEGER NOT NULL,
        expires_ms  INTEGER NOT NULL
    );
    """,
    """
    -- An event whose (device, boot_count, seq) already exists but whose content differs.
    -- That means a target reused a boot_count (for example after a factory reset). Kept, never dropped silently.
    CREATE TABLE event_conflicts (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id  TEXT NOT NULL,
        boot_count INTEGER NOT NULL,
        seq        INTEGER NOT NULL,
        type       TEXT,
        recv_ms    INTEGER NOT NULL,
        uptime_ms  INTEGER,
        raw        TEXT,
        data_json  TEXT
    );
    """,
    """
    -- A series is one practice run or one match. A match series holds sighter and record segments;
    -- record shots keep accumulating across sighter detours. Shots per bull (target face), per
    -- aggregate group and in total are the shooter's choice, remembered per target.
    ALTER TABLE targets ADD COLUMN bull_size INTEGER NOT NULL DEFAULT 10;
    ALTER TABLE targets ADD COLUMN group_size INTEGER NOT NULL DEFAULT 10;
    ALTER TABLE targets ADD COLUMN total_practice INTEGER NOT NULL DEFAULT 20;
    ALTER TABLE targets ADD COLUMN total_match INTEGER NOT NULL DEFAULT 60;
    CREATE TABLE series (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id  TEXT NOT NULL,
        kind       TEXT NOT NULL CHECK (kind IN ('practice','match')),
        shooter    TEXT,
        started_ms INTEGER NOT NULL,
        ended_ms   INTEGER,
        bull_size  INTEGER NOT NULL,
        group_size INTEGER NOT NULL,
        total      INTEGER NOT NULL
    );
    CREATE INDEX series_target ON series (device_id, started_ms);
    ALTER TABLE segments ADD COLUMN series_id INTEGER;
    ALTER TABLE shots ADD COLUMN series_id INTEGER;
    ALTER TABLE shots ADD COLUMN series_no INTEGER;
    ALTER TABLE shots ADD COLUMN stream TEXT;
    CREATE INDEX shots_series ON shots (series_id, stream, series_no);
    """,
    """
    -- Ammo test: an open-ended series scored relative to its first shot, with a projectile size.
    -- SQLite cannot change a CHECK constraint, so the series table is rebuilt.
    ALTER TABLE targets ADD COLUMN projectile_h INTEGER NOT NULL DEFAULT 450;
    CREATE TABLE series_new (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id    TEXT NOT NULL,
        kind         TEXT NOT NULL CHECK (kind IN ('practice','match','ammo')),
        shooter      TEXT,
        started_ms   INTEGER NOT NULL,
        ended_ms     INTEGER,
        bull_size    INTEGER NOT NULL,
        group_size   INTEGER NOT NULL,
        total        INTEGER NOT NULL,
        projectile_h INTEGER NOT NULL DEFAULT 450
    );
    INSERT INTO series_new (id, device_id, kind, shooter, started_ms, ended_ms, bull_size, group_size, total)
        SELECT id, device_id, kind, shooter, started_ms, ended_ms, bull_size, group_size, total FROM series;
    DROP TABLE series;
    ALTER TABLE series_new RENAME TO series;
    CREATE INDEX series_target ON series (device_id, started_ms);
    """,
    """
    -- An ammo test has a shooter (fixed once the test starts) and a free-text label (ammo, lot) that can change.
    ALTER TABLE series ADD COLUMN label TEXT;
    """,
    """
    -- Range Control: a removed target is hidden until it reports again (its history stays); a banned one is refused.
    ALTER TABLE targets ADD COLUMN removed INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE targets ADD COLUMN banned INTEGER NOT NULL DEFAULT 0;
    """,
    """
    -- Firmware updates from the Pi (bridge firmware 0.2.0+ reports these; 0 = it cannot update that way).
    ALTER TABLE targets ADD COLUMN ota_space INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE targets ADD COLUMN flash_size INTEGER NOT NULL DEFAULT 0;
    """,
    """
    -- Match Control: users (two roles), custom formats, matches with their lanes, a timeline per match (from which
    -- out-of-time shots are worked out), and the match director's decisions on flagged shots.
    CREATE TABLE match_users (
        username   TEXT PRIMARY KEY,
        role       TEXT NOT NULL,
        pw_json    TEXT NOT NULL,
        created_ms INTEGER NOT NULL
    );
    CREATE TABLE match_formats (
        id         TEXT PRIMARY KEY,
        json       TEXT NOT NULL,
        created_by TEXT,
        updated_ms INTEGER NOT NULL
    );
    CREATE TABLE matches (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        name             TEXT NOT NULL,
        format_json      TEXT NOT NULL,
        state            TEXT NOT NULL,
        created_ms       INTEGER NOT NULL,
        created_by       TEXT,
        started_ms       INTEGER,
        ended_ms         INTEGER,
        phase            INTEGER NOT NULL DEFAULT -1,
        phase_started_ms INTEGER,
        phase_used_ms    INTEGER NOT NULL DEFAULT 0,
        phase_extra_ms   INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE match_lanes (
        match_id   INTEGER NOT NULL,
        device_id  TEXT NOT NULL,
        lane       INTEGER NOT NULL,
        competitor TEXT,
        series_id  INTEGER,
        PRIMARY KEY (match_id, device_id)
    );
    CREATE TABLE match_log (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        match_id  INTEGER NOT NULL,
        at_ms     INTEGER NOT NULL,
        kind      TEXT NOT NULL,
        phase     INTEGER,
        device_id TEXT,
        data      TEXT
    );
    CREATE INDEX match_log_match ON match_log (match_id, id);
    CREATE TABLE shot_decisions (
        shot_id    INTEGER PRIMARY KEY,
        match_id   INTEGER NOT NULL,
        decision   TEXT NOT NULL,
        decided_by TEXT,
        at_ms      INTEGER NOT NULL
    );
    """,
    """
    -- Match Control pacing: 'auto' (phases follow each other) or 'officer' (the range officer reads each command and
    -- presses Next). A separate migration because v9 had already run on a Pi before this column existed.
    ALTER TABLE matches ADD COLUMN paced TEXT NOT NULL DEFAULT 'auto';
    """,
    """
    -- Competitions: a format, competitors (family/given name, optional class and team) and one or more relays; each
    -- relay is a match (its own clock) linked here; results and teams combine all relays.
    CREATE TABLE competitions (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL,
        format_json TEXT NOT NULL,
        team_size   INTEGER NOT NULL,
        best_count  INTEGER NOT NULL DEFAULT 0,
        paced       TEXT NOT NULL DEFAULT 'spoken',
        created_ms  INTEGER NOT NULL,
        created_by  TEXT
    );
    CREATE TABLE competitors (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        competition_id INTEGER NOT NULL,
        family         TEXT NOT NULL,
        given          TEXT,
        class          TEXT,
        team           TEXT,
        created_ms     INTEGER NOT NULL
    );
    CREATE INDEX competitors_competition ON competitors (competition_id);
    ALTER TABLE matches ADD COLUMN competition_id INTEGER;
    ALTER TABLE matches ADD COLUMN relay INTEGER;
    ALTER TABLE match_lanes ADD COLUMN competitor_id INTEGER;
    """,
    """
    -- A shooter moved to another target during a match (ISSF 6.10.9.2, 6.11.3.2; CMP 7.18.3; NRA 9.2 b, 10.3.2):
    -- the lane's own clock. moving_*: their time stands still from the move until the range officer says they are
    -- ready (moving_left_ms = what they had left). extra_ms: their own extra time in the current phase. own_*: the
    -- match has gone on to the next phase while they finish theirs (own_left_ms left at own_since_ms; own_since_ms
    -- NULL = not counting). sighting: after a move, sighters until they start record again.
    ALTER TABLE match_lanes ADD COLUMN moving_since_ms INTEGER;
    ALTER TABLE match_lanes ADD COLUMN moving_left_ms INTEGER;
    ALTER TABLE match_lanes ADD COLUMN extra_ms INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE match_lanes ADD COLUMN own_phase INTEGER;
    ALTER TABLE match_lanes ADD COLUMN own_left_ms INTEGER;
    ALTER TABLE match_lanes ADD COLUMN own_since_ms INTEGER;
    ALTER TABLE match_lanes ADD COLUMN sighting INTEGER NOT NULL DEFAULT 0;
    """,
    """
    -- Deleting matches and results independently. results_hidden: the results were deleted (no longer on the
    -- Results page, TV, print or CSV); the match stays in Match Control and they can be shown again. results_archive:
    -- a frozen copy of the results of a match or competition that was deleted from Match Control.
    ALTER TABLE competitions ADD COLUMN results_hidden INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE matches ADD COLUMN results_hidden INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE results_archive (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        kind       TEXT NOT NULL CHECK (kind IN ('competition','match')),
        source_id  INTEGER NOT NULL,
        name       TEXT NOT NULL,
        json       TEXT NOT NULL,
        created_ms INTEGER NOT NULL,
        created_by TEXT
    );
    """,
    """
    -- Corrections by the range officials (fetserver/corrections.py): reviews and protests, overrides, annulled and
    -- added shots, crossfires, penalties, disqualifications. The shots themselves are never changed. lane = the
    -- firing point number in the match (it stays when a shooter is moved to another target).
    CREATE TABLE shot_corrections (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        match_id    INTEGER NOT NULL,
        lane        INTEGER NOT NULL,
        shot_id     INTEGER,
        kind        TEXT NOT NULL,
        status      TEXT NOT NULL,
        data        TEXT NOT NULL,
        created_by  TEXT,
        created_ms  INTEGER NOT NULL,
        resolved_by TEXT,
        resolved_ms INTEGER
    );
    CREATE INDEX shot_corrections_match ON shot_corrections (match_id, lane);
    """,
    """
    -- Official results (the match director, once every flag and protest is settled), and CMP 7.18: a shooter whose
    -- target failed finishes the match on a later relay. On the later relay's lane: start_phase (the phase they rejoin
    -- at), carry_shots (record shots already fired in it), carry_ms (time they had left there), from_match (the relay
    -- they came from). On the earlier relay's lane: left_ms (when they left), to_match (where they went).
    ALTER TABLE matches ADD COLUMN official_ms INTEGER;
    ALTER TABLE matches ADD COLUMN official_by TEXT;
    ALTER TABLE match_lanes ADD COLUMN start_phase INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE match_lanes ADD COLUMN carry_shots INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE match_lanes ADD COLUMN carry_ms INTEGER;
    ALTER TABLE match_lanes ADD COLUMN from_match INTEGER;
    ALTER TABLE match_lanes ADD COLUMN left_ms INTEGER;
    ALTER TABLE match_lanes ADD COLUMN to_match INTEGER;
    """,
    """
    -- Preliminary results and the protest time (ISSF 6.14.1, 6.16.5.1; CMP 8.2; NRA 16.1 b): when the match director
    -- posted them and when protests close. NRA's challenge time is set per competition (minutes; NULL: 30).
    ALTER TABLE matches ADD COLUMN results_posted_ms INTEGER;
    ALTER TABLE matches ADD COLUMN protest_until_ms INTEGER;
    ALTER TABLE competitions ADD COLUMN challenge_min INTEGER;
    """,
    """
    -- Finals (CMP 10): a final is a match of a competition with final_kind set ('standard', 'sfz_standing', 'sfz_3p');
    -- final_for: the relay it follows ("Final for All Athletes", CMP 10.1.2 a), else NULL; final_class: the class it is
    -- for. It is not a relay: its shots never count in the qualification. match_lanes.final_pos: A, B, C ...
    ALTER TABLE matches ADD COLUMN final_kind TEXT;
    ALTER TABLE matches ADD COLUMN final_for INTEGER;
    ALTER TABLE matches ADD COLUMN final_class TEXT;
    ALTER TABLE match_lanes ADD COLUMN final_pos TEXT;
    """,
    """
    -- Finals with eliminations (CMP Air Gun Final 10.2): the place a finalist was eliminated in, and when.
    ALTER TABLE match_lanes ADD COLUMN out_place INTEGER;
    ALTER TABLE match_lanes ADD COLUMN out_ms INTEGER;
    """,
    """
    -- FeT target firmware (firmware/target, fetserver/targetproto.py): keys, what each target reported, and per
    -- shot whether it was signed, how well the four microphone times agreed, which microphones triggered.
    CREATE TABLE target_keys (
        fingerprint TEXT PRIMARY KEY,                  -- first 4 bytes of SHA-256(key), hex: what a target reports
        key_hex     TEXT NOT NULL,
        created_ms  INTEGER NOT NULL,
        note        TEXT
    );
    ALTER TABLE targets ADD COLUMN key_fp TEXT;              -- bound when a hello signed with that key arrives
    ALTER TABLE targets ADD COLUMN target_boot INTEGER;      -- the target firmware's boot count (commands name it)
    ALTER TABLE targets ADD COLUMN target_cmd_id INTEGER NOT NULL DEFAULT 0;   -- last command id used in that boot
    ALTER TABLE targets ADD COLUMN target_settings_id TEXT;
    ALTER TABLE targets ADD COLUMN target_settings_json TEXT;
    ALTER TABLE targets ADD COLUMN geometry_json TEXT;       -- solver calibration (NULL = defaults)
    ALTER TABLE shots ADD COLUMN auth INTEGER;               -- 1 signature checked, 0 not authenticated, NULL older
    ALTER TABLE shots ADD COLUMN misfit_um INTEGER;          -- how far the four times are from one point, micrometres
    ALTER TABLE shots ADD COLUMN mic_mask INTEGER;           -- microphones that triggered (bit 0 North)
    ALTER TABLE shots ADD COLUMN face_us INTEGER;            -- face sensor's first edge relative to the stop
    ALTER TABLE commands ADD COLUMN reply TEXT;              -- the target's own (signed) reply to a "target" command
    """,
    """
    -- A shot the target heard but could not place (freETarget sends "x":NAN; the FeT target's times that fit no
    -- point): never a shot with a value, never a miss on its own. In a match the director decides: 'ignore' (noise,
    -- an echo) or 'miss' (it was a shot). Undecided, it counts as nothing and keeps the results from being official.
    CREATE TABLE unplaced (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        event_id    INTEGER NOT NULL UNIQUE REFERENCES events(id),
        device_id   TEXT NOT NULL,
        event_ms    INTEGER NOT NULL,
        shot_number INTEGER,
        n INTEGER, e INTEGER, s INTEGER, w INTEGER,
        segment_id  INTEGER,
        series_id   INTEGER,
        stream      TEXT NOT NULL DEFAULT 'scored',
        decision    TEXT,
        decided_by  TEXT,
        decided_ms  INTEGER
    );
    CREATE INDEX unplaced_series ON unplaced (series_id, event_ms);
    CREATE INDEX unplaced_device ON unplaced (device_id, event_ms);
    """,
    """
    -- The board revision a FeT target firmware reports in its signed hello (310 = Arduino Mega board 3.1, 620 = the
    -- ESP32-S3 board 6.2): which counter clock its raw times are in (Mega 8 MHz, ESP32 10 MHz) and its default circle.
    ALTER TABLE targets ADD COLUMN board_rev INTEGER;
    """,
    """
    -- What a FeT target firmware says about itself even when this Pi cannot check it: the key fingerprint in its hello
    -- (a key set by another Pi is not known here), and when a FeT target line last arrived (hello, shot or reply).
    ALTER TABLE targets ADD COLUMN hello_key_fp TEXT;
    ALTER TABLE targets ADD COLUMN target_seen_ms INTEGER;
    """,
    """
    -- A FeT target's last status reply (uptime, shots dropped, triggers ignored while the paper moved, the trip point
    -- vr in mV as the board measures it) and when it came: shown in Range Control, never mistaken for settings.
    ALTER TABLE targets ADD COLUMN target_status_json TEXT;
    """,
    """
    -- A FeT target put to sleep (lights out, shots ignored) as it last confirmed: a reply to sleep or wake, or sl= in a
    -- status reply. A new start wakes it (sleep is not saved on the target).
    ALTER TABLE targets ADD COLUMN target_asleep INTEGER NOT NULL DEFAULT 0;
    """,
    """
    -- Target faces (fetserver/faces.py). targets.face_id: the face installed on the target (its mask and faceplate,
    -- set in Range Control); series.face_id: the face its shots are scored on (a match's, else the target's);
    -- shots.face_id and shots.inner: the face a shot was scored on and whether it is an inner ten / X (decided from its
    -- position). (shots.face is the face-plate sensor.) NULL = the 10 m air rifle face, as every shot before faces
    -- existed; their inner tens are 10.2 and up.
    ALTER TABLE targets ADD COLUMN face_id TEXT;
    ALTER TABLE series ADD COLUMN face_id TEXT;
    ALTER TABLE shots ADD COLUMN face_id TEXT;
    ALTER TABLE shots ADD COLUMN inner INTEGER NOT NULL DEFAULT 0;
    UPDATE shots SET inner = CASE WHEN is_miss = 0 AND tenths >= 102 THEN 1 ELSE 0 END;
    """,
    """
    -- TV displays (fetserver/displays.py), set up in Range Control: a saved view a TV opens by its 5-character address
    -- (http://<pi>/<code>). config_json: what it shows (targets or a scoreboard) and what it follows (the range, a
    -- competition with its relays and finals, one match, or targets only), and its light or dark look.
    CREATE TABLE displays (
        code        TEXT PRIMARY KEY,
        name        TEXT NOT NULL,
        config_json TEXT NOT NULL,
        created_ms  INTEGER NOT NULL,
        updated_ms  INTEGER NOT NULL
    );
    """,
    """
    -- A target's WiFi link as its firmware last reported it in a heartbeat (fetserver/wifilink.py; FeT target firmware
    -- for the ESP32 board 0.2.2+): why it started, WiFi drops since then with the last reason, time without WiFi, the
    -- access point. JSON; NULL for firmware that does not report it.
    ALTER TABLE targets ADD COLUMN link_json TEXT;
    """,
    """
    -- Lanes (2026-11-08): a range thinks in lanes, not targets. targets.lane: the target's lane number on this range,
    -- each used once; NULL = a spare (no matches, never public). Targets already here are numbered in the order they
    -- were first seen; a new target gets the lowest free number (core._touch); Range Control changes them.
    -- match_lanes.fp: the firing point (lane number) a shooter is on now, which a move can change; match_lanes.lane
    -- stays the shooter's key within the match (corrections and shoot-offs use it). NULL fp: a match from before
    -- lanes, whose lane column was the order within the match.
    ALTER TABLE targets ADD COLUMN lane INTEGER;
    ALTER TABLE match_lanes ADD COLUMN fp INTEGER;
    UPDATE targets SET lane = (SELECT COUNT(*) FROM targets t2 WHERE t2.removed=0 AND t2.banned=0 AND
        (t2.first_seen_ms < targets.first_seen_ms OR (t2.first_seen_ms = targets.first_seen_ms AND t2.device_id <= targets.device_id)))
        WHERE removed=0 AND banned=0;
    CREATE UNIQUE INDEX targets_lane ON targets (lane) WHERE lane IS NOT NULL;
    """,
    """
    -- The link to deepTENS (fetserver/deeptens.py, docs/PROTOCOL.md "The Monitor link"): snapshots of matches and
    -- competitions waiting until deepTENS acknowledges them (one row per key: a newer snapshot replaces a waiting one),
    -- and each key's last revision. rejected: why deepTENS refused it (kept and shown, not retried).
    CREATE TABLE deeptens_outbox (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        kind      TEXT NOT NULL,
        key       TEXT NOT NULL UNIQUE,
        rev       INTEGER NOT NULL,
        data      TEXT NOT NULL,
        queued_ms INTEGER NOT NULL,
        rejected  TEXT
    );
    CREATE TABLE deeptens_revs (
        key TEXT PRIMARY KEY,
        rev INTEGER NOT NULL
    );
    """,
    """
    -- Publishing on deepTENS (the Match Director's choice): NULL not asked yet, 0 not published, 1 published (public
    -- once official; a competition's finished relays show as provisional before that).
    ALTER TABLE matches ADD COLUMN publish_deeptens INTEGER;
    ALTER TABLE competitions ADD COLUMN publish_deeptens INTEGER;
    """,
    """
    -- Target sign-in (P2, fetserver/athletes.py): a deepTENS athlete signed in at a target (by phone, PIN or staff) from
    -- started_ms until ended_ms. Shots fired on the target in that time (by event time) are theirs; the session goes to
    -- deepTENS as an outbox item "s<id>". Only one open session per target and per athlete.
    CREATE TABLE athlete_sessions (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id   TEXT NOT NULL,
        lane        INTEGER,
        athlete_id  INTEGER NOT NULL,
        number      TEXT,
        name        TEXT NOT NULL,
        public_name TEXT NOT NULL,
        via         TEXT NOT NULL,
        started_ms  INTEGER NOT NULL,
        last_ms     INTEGER NOT NULL,
        ended_ms    INTEGER,
        end_why     TEXT
    );
    CREATE INDEX athlete_sessions_target ON athlete_sessions (device_id, started_ms);
    CREATE INDEX athlete_sessions_open ON athlete_sessions (ended_ms);
    """,
    """
    -- Hosted virtual matches (deepTENS P4 stage 5, docs/PLAN-virtual-matches.md): a match run here for a deepTENS match
    -- (its code), each lane's deepTENS entry, when staff had the match open in Match Control (supervision), and which
    -- target lines went to deepTENS.
    ALTER TABLE matches ADD COLUMN hosted_code TEXT;
    ALTER TABLE match_lanes ADD COLUMN entry_id INTEGER;
    CREATE TABLE hosted_console (
        match_id INTEGER NOT NULL,
        from_ms  INTEGER NOT NULL,
        to_ms    INTEGER NOT NULL
    );
    CREATE INDEX hosted_console_match ON hosted_console (match_id, to_ms);
    CREATE TABLE deeptens_lines (
        event_id INTEGER PRIMARY KEY,
        sent_ms  INTEGER NOT NULL,
        rejected TEXT
    );
    """,
    """
    -- A note with each decision on a flagged shot or a shot heard but not placed (user 2026-11-12): why the director
    -- decided so, for the Range Incident Report.
    ALTER TABLE shot_decisions ADD COLUMN note TEXT;
    ALTER TABLE unplaced ADD COLUMN decision_note TEXT;
    """,
    """
    -- Lane displays (docs/PLAN-cyd.md, user 2026-11-13): a CYD shot monitor paired with one target by Range Control.
    -- One per target (a new one replaces it) and one target per display. Only the token's SHA-256 is kept.
    CREATE TABLE lane_displays (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL,
        hw_id       TEXT NOT NULL,
        device_id   TEXT NOT NULL,
        token_hash  TEXT NOT NULL UNIQUE,
        created_ms  INTEGER NOT NULL,
        updated_ms  INTEGER NOT NULL
    );
    CREATE UNIQUE INDEX lane_displays_target ON lane_displays (device_id);
    CREATE UNIQUE INDEX lane_displays_hw ON lane_displays (hw_id);
    """,
    """
    -- The bridge start (boot_count) a command was first handed over in (user 2026-11-22): an "already done" in that
    -- same start means the bridge skipped it (its saved command number was higher: set up with another server), not
    -- that it ran it before a restart. Core.handle_heartbeat then numbers the device's commands past it.
    ALTER TABLE commands ADD COLUMN sent_boot INTEGER;
    """,
    """
    -- Sights on the lane's display (user 2026-11-22): the range master turns it on for a practice lane. sights_json:
    -- {"after": the last shot before the group, "series_id", "show": the adjustment is on the display}; NULL: off.
    -- sights_cpr: clicks per ring, the last value used on this lane (default 4).
    ALTER TABLE targets ADD COLUMN sights_json TEXT;
    ALTER TABLE targets ADD COLUMN sights_cpr REAL NOT NULL DEFAULT 4;
    """,
    """
    -- Where a signed-in athlete's lane is controlled from (user 2026-11-22): "lane" (the lane display and the lane's own
    -- screen) or "phone" (their phone, through deepTENS: the lane's lease is then the phone's).
    ALTER TABLE athlete_sessions ADD COLUMN control TEXT NOT NULL DEFAULT 'lane';
    """,
    """
    -- A lane display's screen colours (user 2026-11-29: some CYDs show black and white swapped): the panel's inversion,
    -- "auto" (FeT Display decides from its panel), "on" or "off" (FeT Display 0.2.4+).
    ALTER TABLE lane_displays ADD COLUMN invert TEXT NOT NULL DEFAULT 'auto';
    """,
    """
    -- A lane display's update over WiFi, asked for in Range Control (lanedisplays.py): the image to install, and
    -- whether the last try failed (user 2026-12-24).
    ALTER TABLE lane_displays ADD COLUMN update_sha TEXT;
    ALTER TABLE lane_displays ADD COLUMN update_failed INTEGER NOT NULL DEFAULT 0;
    """,
    """
    -- A coach connected to a lane (docs/PLAN-coach.md). state: requested / active / ended.
    CREATE TABLE coach_sessions (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        device_id       TEXT NOT NULL,
        coach           TEXT NOT NULL,
        state           TEXT NOT NULL,
        athlete_session INTEGER,
        asked_ms        INTEGER NOT NULL,
        answered_ms     INTEGER,
        last_ms         INTEGER NOT NULL,
        ended_ms        INTEGER,
        ended_why       TEXT
    );
    CREATE INDEX coach_sessions_lane ON coach_sessions (device_id, state);
    """,
    """
    -- Coaches from deepTENS (docs/PLAN-coach.md, stage 3): the coach's name as the lane shows it, and, for a signed-in
    -- athlete under 13, the only deepTENS coaches (those a parent approved) who may connect to their lane (NULL: any).
    ALTER TABLE coach_sessions ADD COLUMN coach_name TEXT;
    ALTER TABLE athlete_sessions ADD COLUMN coaches_json TEXT;
    """,
    """
    -- The past series a deepTENS coach has open (docs/PLAN-coach.md, stage 4).
    ALTER TABLE coach_sessions ADD COLUMN review_series INTEGER;
    """,
    # 43: echoes, and the coach's group-centre switch. A faceplate strike on one lane makes neighbouring targets' microphones report a "miss" at the same
    # moment (range data 2026-12-27: all 28 such reports, 1-2 microphones, 84-89 ms from a shot of the lane between
    # them). Such a report is not a shot: it is kept here, with the event it echoes, instead of in shots.
    """
    CREATE TABLE echoes (
        id              INTEGER PRIMARY KEY,
        event_id        INTEGER NOT NULL UNIQUE REFERENCES events(id),
        device_id       TEXT NOT NULL,
        event_ms        INTEGER NOT NULL,
        shot_number     INTEGER,
        mic_mask        INTEGER NOT NULL,
        segment_id      INTEGER,
        series_id       INTEGER,
        stream          TEXT,
        source_event_id INTEGER NOT NULL REFERENCES events(id),
        source_device   TEXT NOT NULL
    );
    CREATE INDEX echoes_source ON echoes (source_event_id);
    CREATE INDEX echoes_series ON echoes (series_id);
    ALTER TABLE coach_sessions ADD COLUMN show_center INTEGER NOT NULL DEFAULT 0;
    """,
]


class Database:
    def __init__(self, path: str):
        self.path = path
        self._local = threading.local()
        self._write_lock = threading.Lock()
        with self.write() as conn:
            self._migrate(conn)

    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, isolation_level=None, timeout=10.0)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=FULL")   # a commit is on disk before we acknowledge
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA busy_timeout=10000")
            self._local.conn = c
        return c

    @contextmanager
    def write(self):
        """One atomic transaction. Everything inside commits together or not at all."""
        with self._write_lock:
            c = self.conn()
            c.execute("BEGIN IMMEDIATE")
            try:
                yield c
            except BaseException:
                c.execute("ROLLBACK")
                raise
            else:
                c.execute("COMMIT")

    def _migrate(self, conn: sqlite3.Connection) -> None:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError(f"database is newer (v{version}) than this server (v{len(MIGRATIONS)})")
        for i in range(version, len(MIGRATIONS)):
            log.info("applying migration %d", i + 1)
            for stmt in _split(MIGRATIONS[i]):
                conn.execute(stmt)
            conn.execute(f"PRAGMA user_version={i + 1}")

    def integrity_check(self) -> str:
        return self.conn().execute("PRAGMA integrity_check").fetchone()[0]


def _split(script: str):
    """Split a script into statements, ignoring comment-only lines."""
    lines = [ln for ln in script.splitlines() if not ln.strip().startswith("--")]
    for stmt in "\n".join(lines).split(";"):
        if stmt.strip():
            yield stmt
