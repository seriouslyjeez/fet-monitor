# FeT Monitor 1.0

Electronic scoring for your range, on your own Raspberry Pi: lanes, matches, finals and results, with no internet
needed. Shooters use their own phones at the lane; spectators watch on theirs; Range Officers and Match Directors run
matches from a phone or tablet; TVs show the board.

- **Shooters**: the lane on a phone or tablet (practice, sighters and record, review, sight correction, ammo tests)
- **Spectators**: the range live (ranking, lanes, results) and *Watching*: follow 1 to 15+ chosen lanes, team stars
- **Range Officers and Match Directors**: the console on a phone (clock, next command, the lanes that need a look
  first, flagged shots), competitions with relays, classes and teams, finals by the rulebook, official results,
  score cards and CSV
- **Rulebooks**: ISSF, USA Shooting, CMP Air Gun, CMP 3PAR, NRA Precision Air Rifle and NRA Smallbore
  ([docs/MATCH-FORMATS.md](docs/MATCH-FORMATS.md)), or design your own match
- **TV displays**: dark, large boards at a 5-character address that follow a competition from relay to final
- **Range Control**: targets, firmware updates from the Pi, the USB flash station, the Pi itself, signed updates
  from GitHub
- **deepTENS** (optional): link the Pi to [deeptens.com](https://deeptens.com) for staff sign-in, published
  results and athletes' histories; the range keeps working without internet
- Light and dark, phone first; the Archivo and JetBrains Mono typefaces are served by the Pi

FeT Monitor is an independent, standalone companion project for electronic targets running the
[freETarget](https://github.com/ten-point-nine/freETarget) Arduino firmware. It is not part of, affiliated with or
endorsed by the freETarget project; "freETarget" is used here only to say what it works with.

Receives shots and status from freETarget-compatible targets over the club LAN, stores them
durably in SQLite, scores them (exact arithmetic, on the face of the match: ISSF, NRA and CMP faces) and serves a JSON API
and a web dashboard. Standard library only: Python 3.9 or newer, nothing to install.

Open `http://<pi-address>:8080/` in any browser (phone, tablet, PC).

**The range live** (`#/`, for everyone): *Ranking* while a match is on (place, a small target picture, name, lane,
shots so far and the last shot; a final shows who is still in and who goes out next), *Lanes* (every lane: its target,
name, total, shots and last shot; a free lane says how to start shooting there), *Watching* and *Results*.

**Watching** (`#/watch`): choose the lanes you want to follow (by name or lane, with stars for your team); the choice
stays on that phone and follows each athlete by name to another lane or relay. 1-4 lanes show as large panels, 5-8 in
two columns, 9 or more as compact tiles with the lane, name and last shot over the target, sized to fit the screen.
Order by lane, by place or team first.

**The lane** (open a lane; on a phone its own screen with the actions in a bar at the bottom, on a tablet beside a large
target): the target with the newest shot in orange, the total beside the last shot, zoom (*Auto* widens one ring at a
time so the worst shot stays in view; *9*, *8*, *7* or *Whole*), the newest tens, and the shots of this target picture.
In a match run by Match Control its command and clock show in a dark band. *Review* steps through any series shot by
shot (a slider and the steps, or the arrow keys). A target that goes silent shows *Reconnecting*: keep shooting, its
shots arrive when it is back. On a Pi linked to deepTENS a free lane asks who is shooting (deepTENS, number and PIN, or
just shoot).

**Practice and sighter shots are not scored**, so the target's top-right corner is red (black vanished when zoomed in).

**Counting.** Shots are numbered within the series. The picture and the shot list reset when
shot 11 arrives (not before, so you can study shot 10) while the number keeps counting.
A practice series is 20 shots; the 21st shot starts a new series at 1. A practice series left idle for 30
minutes also starts afresh. In a match, sighters count up with no limit (the picture still resets every
10) and record shots count to 60, picking up where they left off if you go back to sighters and return.

**Adjust sights** (practice only, for whoever is in control): the button appears once 3 shots have been fired since
the last adjustment. The overlay says which way and how many whole clicks to turn the sight (Up/Down, Left/Right =
the way the shots will move). It aims the group's best-scoring centre (the geometric median: decimal scores fall
by 0.1 for every 0.25 mm, so the point with the least total distance gives the highest total) at the bullseye and
ignores flyers: shots more than 3x the group's median distance from its centre (never closer than 1.5 mm), always
keeping at least 3 shots; flyers are drawn dashed and misses are left out. *Clicks per ring* (default 4.0, decimals
such as 3.5 or 3,5 accepted; one ring = 2.5 mm) is remembered by that browser. On **Done** it offers to **clear the
target** (a new practice series) or **keep the shots**, after which only newer shots count; a new series (including the
automatic one after 20 shots) starts the count afresh.

**Match Control** (header link): runs a match's clock over chosen targets. Standard formats are
transcribed from the rulebooks with their rule numbers ([docs/MATCH-FORMATS.md](docs/MATCH-FORMATS.md)): ISSF / USA
Shooting 10 m air rifle and air pistol, 50 m rifle three positions and prone; CMP Air Gun (AR60, AP60); CMP National
Standard 3x10, 3x20, 3x20 standing and 60 standing; NRA Precision 3x10, 3x20, 3x40, 40 and 60 standing; NRA smallbore
courses; plus *Design your own match*, which names its rulebook (or none). On a phone the console puts the clock and the
next command first, then the lanes that need a look (an undecided flagged shot, a shooter moving or interrupted, a
target not reporting); a lane's actions and each flagged shot's decision open in a sheet.
Each format follows one rulebook only: its procedures, rule references, tie-breaks and finals. *Rulebooks* keeps a
copy of each book on the server (downloaded from the publisher, or uploaded), so it opens without internet. The server owns the clock: it starts each phase
(set-up, preparation and sighting, the pause while targets switch to record, record, changeover), switches the targets
between sighting and record as each rulebook says (ISSF / CMP: at START after the pause; NRA: one clock per position
and the shooter starts record from their own screen), shows the countdown on every shooter screen. How commands are given is chosen per match (and can be switched during it):
**Spoken commands** (default: the RO console speaks every rulebook command and time warning; tap "Turn on sound" once on
that device, and only on one device), **Range officer reads them** (the console holds at the start of every phase,
shows the exact words to read, the previous phase's STOP and the next phase's START, and starts the phase on **Next**;
warnings appear as "Say now: ...") or **Automatic (no commands)** (phases follow each other; nothing is spoken or shown
to read). Pause, extra time and "end this phase now" are on the console. Mistakes happen: the match director can restart the current phase, restart from any
phase, or restart the whole match (also after it ended, which reopens it), each with a double confirmation; shots fired
in the restarted parts stay and are flagged. Shots fired out of their time (during set-up, a pause or a changeover, while the clock is paused, before the
start or after the end, or beyond a stage's record shots) are kept and flagged; they do not count until the match
director decides: a record shot can be counted, annulled, scored as a miss or counted with 2 points off; a stray
sighting shot can be let go, or cost 2 points (or a miss) on the first record shot. Targets in a match are locked
against other mode changes.

**TV displays** (Range Control → *TV displays*): saved views, each at its own 5-character address
(`http://<pi>/<code>`, e.g. `192.168.1.20:8080/K7M3Q`; not case sensitive; random from letters and digits that cannot
be mixed up, or one of your own) that is easy to type into a TV's browser. A view shows *targets and match clock* (a
match's countdown over its targets, or a chosen list) or the *scoreboard* (dark, in TV type: everyone in place order with
each 10-shot series, the last shot and the total with inner tens / X, the leaders' targets beside it; up to about 16
lanes fit one screen, more scroll by themselves). It follows
*the range* (the match under way, all of them if several; else the next one to start; else the one that finished last,
up to 6 h), *a competition* (the relay under way, then the next relay, then its final as soon as it is set up: the TV's
address never changes between relays and finals), *one match*, or no match (targets only). A display is read only: no
header, menus, links, buttons or light/dark switch, nothing a TV remote can focus; it is dark unless the view chooses
light. It reloads itself after a server update. The older `#/tv/targets` and `#/tv/board` addresses still work,
read only too.
**Competitions** (Match Control → *New competition*): a format, competitors (family name, given name, optional class
and team; add one by one, paste a list, or upload a CSV file, which is read in memory and never stored; edit with the
pencil button, and a new name also shows on the targets and the shooter screens) and one or more relays; each relay is a match with its own clock and
console, and a competitor shoots in one relay. Results combine every relay that was not stopped, one list per class,
ranked with the format's rulebook tie-break rules (ISSF 6.15, CMP 8.6, NRA 15.3; see docs/MATCH-FORMATS.md). Teams
are competitors with the same team name: the size follows the rulebook (ISSF 3, CMP 4, NRA from the program, 4 by
default) and can be changed, optionally "best N count"; incomplete teams are listed, unranked, with the reason.
Results are public (header *Results*): a results page, a printable result sheet, printable score cards (every shot,
series totals, a target picture per 10 shots, signature lines), and CSV exports for individuals and teams. The TV
scoreboard can show competitions (all relays together, by class).
**Moving a shooter** when a target fails (console, *Move…*): their shots go with them, their own time stops until
the range officer presses *Shooter ready*, then they get the rulebook's extra time and sighters before record again
(ISSF 6.10.9.2, CMP 7.18.3, NRA 9.2 b; details in docs/MATCH-FORMATS.md). Before a relay starts, the competitor window
places competitors on any relay and target, or swaps two.
**Corrections** (console, *Shots…* on a firing point): range officers mark shots under review or record protests;
the match director settles them and can override a shot (the original value is kept and shown), annul or add a shot,
record crossfires (rulebook scoring), give penalties with a rule reference (explained on the results) and
disqualify (rule and second official). Results, score cards, TV boards and CSV show DQ, penalties and changed shots.
**Official results**: preliminary results are posted (protest time: 10 minutes, NRA as set), then made official
once every flagged shot is decided and every protest settled; a range incident report is printable per match; each flagged shot shows the rulebook rule, a link and the suggested decision. **CMP 7.18**: a shooter
whose target fails can finish the match on a later relay (or a new one); the results join both parts. **Finals**,
each by its own rulebook: the **ISSF** 10 m Air Rifle Final (6.17.2), the **CMP Air Gun Final** (Air Gun Rules 10.2),
the 3PAR **Standard Final** (10.4: for the top of a class, or for everyone on a relay) and **Standing** and
**Three-Position Start-from-Zero** finals (10.5, 10.3), and the **NRA** final (7.1.2). Draws, eliminations and
shoot-offs as each rulebook says; spoken or read by the range officer; a **finals TV board** shows places, last shots,
eliminations, shoot-offs and medals live.
Built-in **AR60** format from the CMP Air Gun Rules.
**Deleting** (Match Control, match director; tick several at once): *Delete selected* removes matches and competitions
(with their relays and competitor lists) from Match Control; their results stay on the Results page as a saved copy,
and the shots stay in each target's history. *Delete selected results* takes results off the Results page, TV,
print-outs and CSV while the match stays in Match Control (*Show again* brings them back; a saved copy is deleted for
good). A running match must be stopped first. Single matches have a Results page too.

Users and roles (match director: formats, matches, decisions; range officer: the clock) are managed in Range Control
or on the Pi: `cd /opt/fet-monitor && sudo -u fet-monitor python3 -m fetserver match-user add NAME --role director
--data-dir /var/lib/fet-monitor` (also `list`, `passwd`, `role`, `remove`). On a Pi linked to deepTENS, staff can also
sign in with deepTENS (their role at the range decides what they can do), or offline with their passcode.

**Range Control** (header link; needs the Range Control password, set on the Pi by the installer or with
`cd /opt/fet-monitor && sudo -u fet-monitor python3 -m fetserver set-password --data-dir /var/lib/fet-monitor`;
sections Targets, Firmware, Flash station, TV displays, This Pi and Staff): *Needs attention* lists lanes not reporting,
targets this Pi has no key for and slow shot delivery; each target opens a sheet with what it reports, its lane, face,
mode, settings and actions. Several targets at once: tick them and set their mode (Practice / Match / Ammo test) or start a new series without taking control
(whoever holds control keeps it); **Remove** a dead target (hidden, history kept, back automatically when it reports
again); **Ban** a rogue one (everything it sends is refused with 403 and not stored; it keeps its queue) and unban it.
**FeT Bridge firmware updates** (Range Control; FeT Bridge firmware 0.2.0 or newer on the target): upload the `.bin`
files exported from Arduino (one per flash size), select targets and press *Update to best*: each target gets the newest
image built for its flash size that fits its free space; a target that is up to date or has no suitable image is
skipped with the reason, on the Pi, before anything reaches it. *Install the chosen image* forces one image (e.g. to
go back). *Restart* and *Setup portal* are here too (they are Range Control only). The Pi accepts only FeT Bridge images (ESP8266 image, flash mode
DOUT, carrying `fet-monitor-bridge/<version>`), at most 1 MB, and queues one only for a target that reported it has
room and runs a build for the same flash size (a 1 MB image on a 4 MB-layout ESP-01S would lose its settings and
queued shots). The target downloads it from the Pi with its device token, checks the SHA-256 before the last byte
reaches the updater (a damaged download is abandoned, the running firmware stays), reports, and restarts.
Each row shows the update's progress. Targets on 0.1.x need one update to 0.2.0 by USB or their `/update` page first.

**FeT Monitor updates** (Range Control): *Check for updates* asks GitHub for the newest release, shows its notes and
offers *Install*. Only releases signed with the FeT Monitor release key (pinned in `fetserver/release_signers`) are
accepted: the server checks the signature, the checksum and the archive, then a small root service
(`fet-monitor-update.path` / `.service`, installed by `install.sh`) checks everything again itself, backs up the
database, runs the release's `install.sh`, and if the new version does not start puts back the previous code and
database. *Check GitHub for FeT Bridge firmware* downloads the newest signed `fw-` release's images the same way.
*Factory reset* (one target, FeT Bridge 0.2.2+) erases a target's settings and queue before it is sold or disposed of.
Releasing: [docs/RELEASING.md](docs/RELEASING.md). The repository must be public for the Pi to see releases.

The login lasts 2 hours idle, 12 hours at most, and ends when the password changes or the server restarts; five wrong
passwords from one address lock it for 10 minutes. The LAN is plain HTTP, so the password can be overheard there:
use one that is not used anywhere else.

**Settings** (the lane's *Settings*; everything that is not scoring):
* *Control*: take, take over or release. Viewing never needs it. The claim lasts 60 s, renews itself while the
  page is open, and frees itself when the page closes.
* *Mode*: Practice, Match or Ammo test. In Match the **Sighter** and **Record** buttons appear on the main screen
  (usable only by whoever is in control); a match always starts in Sighter. Everyone else sees the current mode.
* *Shooter* name, and a *New series* button. A new shooter starts a new series.
* *Advanced*: shots per target picture, shots per aggregate group, total shots for practice and for match
  (defaults 10 / 10 / 20 / 60). Saved per target and applied to the live series and new ones.
* *Review*: any past series, starting at shot 1. **<<** back one target, **<** back one shot, **>** forward one shot,
  **>>** forward one target (the arrow keys do the same: left/right = one shot, up/down or PageUp/PageDown = one
  target). The picture, the last-shot panel, the groups and the total are exactly as they stood after the shot shown.
  >> goes to the end of the current target picture, or of the next one if you are already there; << goes to the end of
  the previous one (or shot 1). In an ammo test << and >> move ten shots and the group figures, oval and centre grow shot by shot.
  In a match, switch between record and sighters.

A shot takes the mode that was active when it was fired, not when it arrived, so a delayed upload still lands in
the right series. Misses are listed as M, count as 0 and take a shot number.

**Ammo test** (rifle or pistol in a vise, to compare ammunition):
* Pick *Ammo test* under Mode, then the projectile: **4.5 mm pellet** (default), **.22 LR (5.7 mm)** or any size from
  1 to 10 mm typed in (stored in 0.02 mm steps). .22 LR bullets are 0.222-0.2255 in (5.64-5.73 mm) depending on
  the maker; 5.7 mm is the figure SAAMI/Wikipedia round to. Type your own if you measure yours.
* The test takes **any number of shots** (no 10/20/60 limit, no picture reset). The **first shot is always 10.9**
  wherever it lands, and every later shot is placed and scored **relative to it** on the normal rings using the
  projectile's size. A miss has no position: it counts 0, is listed, and is never the reference.
* The target shows every shot, the **oval** (smallest-area ellipse around all shot centres, widened by one
  projectile diameter so it is the oval a pellet-sized pen would draw) and a **cross at the group centre**
  (the mean point of impact). Only the latest shot is numbered.
* Live figures: **group size** (extreme spread, centre to centre, plus one projectile diameter = outside edge to
  outside edge), spread centre to centre, oval long x short and its direction, width x height, mean radius, and
  the group centre relative to the first shot.
* An ammo test has two names. The **shooter** is whoever was in control when the test started; it is shown
  read-only and does not change, even if someone else takes over. The **test label** (ammo, lot) can be edited at
  any time without starting over, and a new test starts with no label. Review lists show both.
* *New test* (in the gear) starts over: the next shot becomes the first shot. Finished tests are in Review with
  their group size. Changing the projectile size re-scores the live test.
* The raw coordinates (`x_mm`, `y_mm` in /shots) stay in the target's own frame; only the dashboard views and
  the stored ring/decimal scores are relative to the first shot.

Not built yet: backups (planned as a deepTENS feature), each finalist's single shots on the finals TV board.

## Try it (any computer)

    python3 -m fetserver serve --data-dir ./data --port 8080
    # in another terminal; the device token is in ./data/device_token
    python3 -m fetserver.simtarget --token "$(cat data/device_token)" --shots 20 --interval 1 --good
    curl http://127.0.0.1:8080/api/v1/targets
    curl http://127.0.0.1:8080/api/v1/targets/sim-01/shots

`--good` makes the simulated shooter mostly score 9s and 10s (with a fair number of inner tens); `--spread MM` sets the
scatter directly; without either it is a poor shooter (8 mm). Use `--miss-rate 0.1` to add some misses.

## Tests

    python3 tools/run_tests.py            # every test file at once, a few minutes faster
    python3 -m unittest discover -s tests -t .   # the same tests one at a time

Tests: scoring boundaries and ISSF geometry, your real captured shot/miss/ECHO lines,
duplicate and out-of-order delivery, time reconstruction across outages and reboots,
all-or-nothing batches, outages with lost acknowledgements, 20 concurrent targets,
group statistics (an exact square, a rotated rectangle, collinear and tiny groups, oval containment), ammo-test scoring and re-scoring, the v0.4 to v0.5 database upgrade, a kill -9 test (no acknowledged event may be lost), control claims and mode assignment
(including late-delivered shots), the live stream, and the dashboard page logic.
The last needs Node.js to run (skipped without it); Node is not needed on the Pi.

## ESP-01 firmware

The bridge firmware for the target's ESP-01 is in `firmware/` (its own README: build, flash, portal setup, bench tests).
`python3 -m unittest tests.test_firmware_host` runs the real firmware logic against this server with injected power cuts
and flash faults (needs g++; skipped without it).

## Install on a Raspberry Pi

Quick start (three one-page guides: the Pi, your first target, linking to deepTENS): **[docs/QUICKSTART.md](docs/QUICKSTART.md)**.
Step-by-step guide (SD card to first shot): **[docs/INSTALL.md](docs/INSTALL.md)**. The usual way needs no command
line: write the release's SD card image (`fet-monitor-<version>-pi.img.xz`) with Raspberry Pi Imager, start the Pi,
join the WiFi `FeTMonitor-Setup-XXXX` with a phone and fill in the setup page (name, time zone, Range Control
password, admin login, SSH, and the network: cable, club WiFi or the Pi's own range network). Later changes, restart
and shut down are in *Range Control → This Pi*. On a Pi that already runs Raspberry Pi OS (Bookworm or Trixie), from
an unpacked, checksum-verified release archive:

    sudo ./install.sh                  # install, or upgrade when re-run (keeps data, token and password)
    sudo ./install.sh --help           # --reset-password, --no-password, --uninstall [--purge]

It installs the code in /opt/fet-monitor, the database in /var/lib/fet-monitor (backups nightly to
/var/backups/fet-monitor), the systemd units `fet-monitor` and `fet-monitor-backup.timer` and the system user
`fet-monitor`; it creates the device token and asks for the Range Control password. `python3 tools/make_release.py`
builds the archive (`dist/fet-monitor-<version>.tar.gz` and `dist/SHA256SUMS`). Hardware test list:
[docs/PI-TEST-CHECKLIST.md](docs/PI-TEST-CHECKLIST.md).

**Upgrading an older install** (named `freetarget-server`, data in /var/lib/freetarget): `install.sh` detects it, backs
it up and moves it with `deploy/migrate-from-freetarget.sh` (which can also be run on its own: `sudo sh
deploy/migrate-from-freetarget.sh` from the release folder). The migration stops the old service, archives the old data, copies it
to the new paths (the device token comes along, so targets keep working), installs and starts `fet-monitor`, and
checks it answers. The old folders and unit files are left in place (disabled) for rollback; the script prints how
to roll back or remove them.

Options: `--lease SECONDS` (control claim length, default 60), `--shot-lag SECONDS` (how long after
a shot is detected its line reaches the ESP-01; default 0, to be measured on the bench; it only matters
for shots fired within a few seconds of a mode change), `--offline-after`, `--heartbeat-interval`.

Other commands: `python3 -m fetserver check` (integrity check), `backup` (consistent snapshot,
keeps the newest 14), `rescore` (recompute scores from stored coordinates; raw events are never touched).
The server refuses to start if the database fails its integrity check; restore the newest
backup from /var/backups/fet-monitor in that case.

## API (JSON, base path /api/v1)

| Method and path | Who | Purpose |
|---|---|---|
| POST /events | target (X-FET-Token) | Batch of up to 50 events; reply `acked` is a list of `[boot_count, seq]` pairs (duplicates included), `rejected` lists malformed events |
| POST /heartbeat | target (X-FET-Token) | Status in; `server_time_ms`, `heartbeat_interval_ms` and pending `commands` out |
| GET /health | anyone | Liveness |
| GET /rulebooks | anyone | The rulebooks FeT Monitor follows: each with its publisher, edition, official link, publisher's page, SHA-256 and the copy stored on this server (`stored`, `local`), plus the publishers' rulebook pages (`repositories`) |
| GET /rulebooks/<id>.pdf | anyone | A stored rulebook (404 if not stored) |
| POST /match/rulebooks/<id>/download, /upload | match director | Store a rulebook from its publisher's site, or a PDF uploaded as `application/pdf` (32 MB at most) |
| GET /targets?client_id= | browser | Targets with online state, mode, shooter, settings, control claim (`mine` is relative to client_id) and `view`: the current stream's count, groups, aggregate, current target-picture shots and last shot |
| GET /targets/<id>/shots?since_id=&limit=&segment_id= | browser | Shots with aligned x/y in mm, ring, decimal score, mode |
| GET /targets/<id>/series | browser | Series history, newest first, with scored and sighter totals |
| GET /series/<n>?stream=scored\|sighter&upto=<k>&bull=<j> | browser | A series stream as it stood after its first k shots (shot-by-shot review; `full_count` is the real length), or its j-th target picture |
| GET /series/<n>/sight?after=<k> | browser | Sight adjustment for a practice series from its shots numbered above k: `ready` (3+ shots on paper), `kept`, `flyers`, `points`, aim point `center_*_mm`, and `move_x_mm`/`move_y_mm` (how far the impact must move, +x right, +y up). 400 for match and ammo series |
| GET /targets/<id>/segments | browser | Mode segments (older view of the same history) |
| POST /targets/<id>/settings | browser | `{client_id, bull_size, group_size, total_practice, total_match, projectile_mm}`; needs the control claim. `projectile_mm` (1-10) re-scores a live ammo test |
| POST /targets/<id>/control | browser | `{client_id, name, takeover}`: claim or renew; 409 if someone else holds it |
| POST /targets/<id>/control/release | browser | Release the claim |
| POST /targets/<id>/mode | browser | `{client_id, mode, shooter, new_series, label}`; 403 without the claim. Practice is its own series; sighter and record share a match series; `mode: "ammo"` starts an open-ended ammo test (the view then carries `ammo`: group size, oval, centre) |
| GET /admin/status | Range Control | `{password_set, logged_in}` |
| POST /admin/login, /admin/logout | Range Control | `{password}` → session cookie (HttpOnly, SameSite=Strict, Path=/api/v1/admin); 401 wrong, 429 locked (`retry_after`), 409 no password set |
| GET /admin/targets | Range Control | All targets plus `banned` |
| POST /admin/firmware | Range Control | Raw `.bin` upload (`Content-Type: application/octet-stream`, ≤ 1 MB); 400 with the reason if it is not a FeT Monitor bridge image |
| GET /admin/firmware; POST /admin/firmware/<sha256>/delete | Range Control | Stored images (version, size, flash size, SHA-256) |
| GET /firmware/<sha256> | target (X-FET-Token) | The image a target was told to install |
| POST /admin/targets/<id>/mode\|remove\|ban\|unban\|firmware\|command | Range Control | `command`: `{type: reboot\|wifi_portal\|serial, line}` (serial lines allowlisted). `firmware`: `{sha256}` or `{sha256: "best"}` queues an update (refused with the reason if the target cannot take it). `mode`: `{mode, new_series, session, label}` without the control claim. Every /admin call needs the header `X-FET-Admin: 1` and, if the browser sends one, an Origin naming this server |
| GET /admin/updates; POST /admin/updates/check, /admin/updates/install | Range Control | Update status (GET never contacts GitHub); check GitHub; `{version}` stages a signed release for the root update service (202) |
| POST /admin/firmware/github | Range Control | Download the newest signed FeT Bridge release's images |
| GET /session; POST /session/login, /session/logout | browser | The one staff sign-in: `{username, password}` (or `admin` + the Range Control password) → cookie `fet_staff`; `GET` says who is signed in, their roles and what they may open |
| GET /match/formats; POST /match/formats, /match/formats/<id>/delete | Match Control (director to change) | Standard and custom formats |
| GET, POST /match/matches; GET /match/matches/<n>; POST /match/matches/<n>/start, /command, /flags/<shot> | Match Control | Create (director), start and run (`{action: go\|pause\|resume\|next\|extra\|abort\|start_record}`), decide flagged shots (director) |
| POST /match/matches/<n>/restart | Match Control (director) | `{phase}`: back to that phase (0 = the beginning); also reopens a finished match |
| POST /match/matches/<n>/move | Match Control (director before the start) | `{from, to}`: a firing point to a free target |
| POST /match/matches/<n>/lane | Match Control | `{device_id, action: ready\|extra\|start_record, seconds}`: one shooter's own clock |
| GET /match/results; POST /match/results/delete, /match/results/restore | Match Control (director to change) | `{keys: [...]}`: results off / back on the Results page (a saved copy is deleted for good) |
| GET /match/matches/<n>/shots/<fp>; POST /match/matches/<n>/corrections; POST /match/matches/<n>/corrections/<id>/settle, /void | Match Control (review/protest: officer; the rest: director) | A firing point's shots with their corrections; `{kind, lane, shot_id, data}`; settle `{outcome, penalty, note}` |
| GET /match/matches/<n>/incidents; POST /match/matches/<n>/official; POST /match/matches/<n>/later-relay | Match Control (official: director) | the range incident report; `{action: post\|make\|reopen, override}`; `{from, to_match (null: a new relay), to}` (CMP 7.18) |
| POST /match/competitions/<n>/finals; POST /match/matches/<n>/shoot-off | Match Control (director) | `{kind: standard\|sfz_standing\|sfz_3p\|airgun\|issf\|nra, devices, cls, n, paced}` (only the finals of the competition's rulebook and event) or `{kind: standard, for_relay}`; `{lanes: [fp, fp]}` (Standard and NRA finals; the others shoot off by themselves) |
| POST /match/delete | Match Control (director) | `{matches: [ids], competitions: [ids]}`: delete from Match Control, keeping a saved copy of the results; all or nothing |
| POST /match/competitions/<n>/competitors/<id>/move | Match Control (director) | `{match_id, device_id}` before that relay starts (`match_id` null: off the relay) |
| GET /board?m=<n,n> | anyone | Scoreboard data for those matches (default: the current ones); a final also has `final`: its standings with each finalist's `last` shot, `shots_done`/`shots_total`, `next_out` ({after, places}), `shoot_off` (firing points now in one) |
| GET, POST /match/competitions; GET, POST /match/competitions/<n>; POST /match/competitions/<n>/competitors[/<id>[/delete]], /relays; POST /match/competitions/<n>/competitors/import | Match Control (director to change) | Competitions, competitors, relays (`{lanes: [{device_id, competitor_id}]}`); import takes a raw CSV body (Family, Given, Class, Team; header optional; all or nothing; max 256 KB) |
| GET /competitions; GET /results; GET /results/<key>[?shots=1]; GET /results/<key>.csv, /results/<key>-teams.csv | anyone | Competition list (TV set-up); every result; one result by class with teams (key: `c<n>` competition, `m<n>` single match, `a<n>` saved copy; a plain number = competition); CSV (UTF-8 with BOM, formula-like cells kept as text) |
| GET /board?c=<n,n> | anyone | Scoreboard data for competitions (also `m=` for single matches) |
| GET /displays/<code> | anyone | What a TV display shows now: `view` (name, `show` targets\|board, `follow` range\|competition\|match\|none, `theme`, `targets`), `now` (match ids), `matches` (scoreboard data, each with `relay_of`), `competitions` (for a scoreboard: a relay's competition, all relays together, with `current_relay`) |
| GET, POST /admin/displays; POST /admin/displays/<code>, /admin/displays/<code>/delete | Range Control | The saved views (with `now`, and the competitions and matches to choose from); create or change `{name, code, show, follow, competition_id, match_id, targets, theme}` |
| POST /targets/<id>/start-record | the shooter holding the lane | NRA-style stage: start record shots |
| GET, POST /admin/match-users; POST /admin/match-users/<name>/delete | Range Control | Staff users and their roles (manager, director, officer, coach; several per person) |
| GET /stream | browser | Server-sent events: small "something changed" hints that make pages refresh |

## Durability notes

* SQLite WAL with `synchronous=FULL`: a batch is committed to disk before the target is told it arrived.
  A batch commits entirely or not at all, and a target keeps and resends anything not acknowledged.
* Events are append-only and unique on (device, boot_count, seq); scores are derived and can be rebuilt.
* Unparseable events are stored with a `parse_error`, never dropped and never blocking the queue.
* If a target ever reuses an event identity with different content (for example its boot counter restarted after
  a factory reset), the event is acknowledged but kept in `event_conflicts` and counted in `/api/v1/health`,
  never discarded silently. The firmware must restart its boot counter from a random value, not from 1.
* Tested: the process being killed mid-write. Not testable here: sudden power loss. `synchronous=FULL` is
  the protection for that, but an SD card can still fail, so prefer a USB SSD for /var/lib/fet-monitor
  and keep the nightly backups on a different device.
* Viewing and shooting need no login: browser endpoints are open to the LAN; device endpoints need the token.
  The control claim stops accidental clashes, it is not security. Range Control (/api/v1/admin) needs its password.

## License

Copyright (c) 2026 Jake Miller. Licensed under the MIT License (see `LICENSE`); `NOTICE` has the credits.
Versions up to and including 0.6.30 were released under the Apache License 2.0. Provided "as is", without warranty
of any kind.
