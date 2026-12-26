// Runs the dashboard's page logic against JSON produced by the real server (see test_dashboard.py).
const fs = require('fs'), path = require('path'), assert = require('assert');
const html = fs.readFileSync(path.join(__dirname, '..', 'fetserver', 'web', 'dashboard.html'), 'utf8');
const code = html.match(/<script>([\s\S]*)<\/script>/)[1];
const mod = {};
new Function('module', code)(mod);                       // no `document`, so the page does not boot
const D = JSON.parse(fs.readFileSync(0, 'utf8'));
const X = mod.exports;
const {sleepers, targetSettingsSheet, firmwareTab} = mod.exports;
const {faceSvg, esc, dec, ringR, autoRing, halfFor, zoomHalf, strip, coachView, shooterView, overlayView, shotsTable, lastPanel, ammoPanel, ammoTable, ammoMarks, KIND_MODE, reviewShot, reviewPager, reviewPage, S, infoPanel, parseCpr, clicksFor, sightAllowed, sightSince, sightResult, sightView, statusUrl, rangeView, fwJobText, updatesPanel, matchView, matchBanner, matchUsersPanel, fmtClock, remainingNow, mcConsole, commandsPanel, correctionsPanel, tvBoard, tvTargets, tvUrl, resultsPage, scoreCards, printResults, tvCompBoard, mcCompPage} = X;
const count = (s, re) => (s.match(re) || []).length;
const T = id => D.targets.find(t => t.device_id === id);
const state = (extra) => Object.assign({targets: D.targets, review: null, reviewView: null, seriesList: D.series, gear: false, adv: false, zoom: 'auto'}, extra || {});
const sh = (x, y, n) => ({n: n || 1, miss: false, x_mm: x, y_mm: y, ring: 9, decimal: 9.0, inner: false});

// --- helpers
assert.strictEqual(esc('<img src=x onerror="a">&\''), '&lt;img src=x onerror=&quot;a&quot;&gt;&amp;&#39;');
assert.deepStrictEqual([ringR(10), ringR(8), ringR(4), ringR(1)], [0.25, 5.25, 15.25, 22.75]);

// --- 2. zoom: Off = full target, 1-9 = that ring and stay, Auto starts at ring 8 and widens one ring at a time
assert.strictEqual(halfFor('off', [sh(20, 0)], 2.25), 26);
for (let k = 1; k <= 9; k++) assert.strictEqual(halfFor(String(k), [sh(20, 0)], 2.25), zoomHalf(k), 'fixed zoom ' + k + ' ignores shot positions');
assert.strictEqual(autoRing([], 2.25), 8, 'auto starts at the 8 ring');
assert.strictEqual(autoRing([sh(0, 1)], 2.25), 8);
const steps = [];
for (let r = 0; r <= 26; r += 0.05) { const k = autoRing([sh(r, 0)], 2.25); if (steps[steps.length - 1] !== k) steps.push(k); }
assert.deepStrictEqual(steps, [8, 7, 6, 5, 4, 3, 2, 1, 0], 'auto widens exactly one ring at a time, then shows the whole target');
assert.strictEqual(autoRing([sh(0, 0), sh(10, 0), sh(1, 1)], 2.25), 5, 'driven by the worst shot, not the latest');
assert.strictEqual(autoRing([sh(10, 0)], 2.25), 5);
assert.strictEqual(autoRing([{miss: true, x_mm: null, y_mm: null}], 2.25), 8, 'a miss has no position and does not widen the view');
// "the full shot is always visible" in auto: every pellet lies completely inside the view
let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
for (let i = 0; i < 800; i++) {
  const shots = Array.from({length: 1 + Math.floor(rnd() * 10)}, () => { const a = rnd() * 6.283, r = rnd() * 21; return sh(r * Math.cos(a), r * Math.sin(a)); });
  const h = halfFor('auto', shots, 2.25);
  shots.forEach(s => { assert(Math.abs(s.x_mm) + 2.25 <= h && Math.abs(s.y_mm) + 2.25 <= h, 'pellet clipped in auto zoom'); });
}
let svg = faceSvg([sh(-3.61, -14.56, 1)], {half: 26});
assert(svg.includes('viewBox="-26 -26 52 52"'), 'Off shows the whole target as before');
assert(svg.includes('cx="-3.61" cy="14.56"'), 'data y is flipped for the screen');
svg = faceSvg([sh(0, 0, 1)], {half: zoomHalf(8)});
assert(svg.includes('viewBox="-6.75 -6.75 13.5 13.5"'), 'ring-8 zoom');
svg = faceSvg([sh(0, 0, 1), sh(15, 0, 2)], {half: zoomHalf(8)});
assert(svg.includes('stroke-dasharray'), 'a shot outside a fixed zoom is marked at the edge');
assert.strictEqual(count(svg, /class="pellet"/g), 1, 'only the shot inside the view is drawn as a pellet');
// the outline's outer edge is the pellet's edge (a stroke is centred on the circle), for the latest shot and the others
for (const o of [{half: 26}, {half: zoomHalf(8)}, {half: 26, mini: true}, {half: 26, pellet: 5.7}]) {
  const g = faceSvg([sh(0, 0, 1), sh(3, 3, 2), Object.assign(sh(-3, 3, 3), {flyer: true}), sh(1, -2, 4)], o);
  const circles = [...g.matchAll(/<circle class="(?:pellet(?: latest)?|flyer)"[^>]* r="([\d.]+)"[^>]* stroke-width="([\d.]+)"/g)];
  assert.strictEqual(circles.length, 4, 'every shot drawn');
  circles.forEach(m => assert(Math.abs(+m[1] + m[2] / 2 - (o.pellet || 4.5) / 2) < 1e-3, 'outline outer edge is the pellet edge: ' + m[0]));
}

// --- 9. black top-right corner when the shots are not scored
const corner = s => s.includes('class="corner"');
assert(corner(faceSvg([], {half: 26, corner: true})) && !corner(faceSvg([], {half: 26})));
assert(faceSvg([], {half: 8, corner: true}).includes('points="8,-8 '), 'corner is anchored at the top right');
const sighterT = T('lane-4'), recordT = T('lane-1'), practiceT = T('lane-2');
assert.strictEqual([sighterT.mode, recordT.mode, practiceT.mode].join(), 'sighter,record,practice');
const pageOf = (t, extra) => shooterView(t, state(extra));
assert(corner(pageOf(sighterT)) && corner(pageOf(practiceT)) && !corner(pageOf(recordT)), 'corner shown for practice and sighter, not record');
assert(corner(coachView([sighterT])) && !corner(coachView([recordT])));

// --- 8. All Targets card
const card = X.coachCard(recordT);
assert(!coachView([recordT], state()).includes('tvcfg') && !coachView([recordT], state()).includes('TV display'), 'TV displays are set up in Range Control, not on All targets');
const v = recordT.view;
assert(card.includes('>' + dec(v.agg.decimal) + '<') && card.includes(v.count + (v.total ? ' of ' + v.total : ' shots')), 'the total and how many shots');
assert(v.agg.x ? card.includes(v.agg.x + ' inner') : !card.includes(' inner'), 'inner tens counted when there are any');
assert(card.includes('Last <b class="num">' + dec(v.last_shot.decimal) + '</b>'), 'the last shot');
assert(card.indexOf('class="lcface"') < card.indexOf('class="lcinfo"'), 'the face beside the figures');
assert(card.includes('Alice'), 'shooter name shown');
assert(!/waiting on the target|controlled by|Take control|data-act/.test(card), 'nothing else under the target');
const empty = coachView([T('lane-3')]);
assert(empty.includes('Last report') && empty.includes('power and WiFi'), 'a silent target says so');
const free = X.coachCard(Object.assign({}, practiceT, {online: true, shooter: '', athlete: null, view: Object.assign({}, practiceT.view, {count: 0, shooter: ''})}));
assert(free.includes('>Free<') && free.includes('class="card lcard free"'), 'a free lane');
const named = X.coachCard(Object.assign({}, practiceT, {online: true, shooter: 'Kim', view: Object.assign({}, practiceT.view, {count: 0, shooter: ''})}));
assert(!named.includes('>Free<') && named.includes('Kim'), 'someone there, no shot yet: not free');
const nox = X.coachCard(Object.assign({}, recordT, {view: Object.assign({}, recordT.view, {agg: Object.assign({}, recordT.view.agg, {x: 0})})}));
assert(!nox.includes(' inner') && !nox.includes('0x'), 'no inner tens: nothing said');
const lanesOrder = coachView([Object.assign({}, recordT, {device_id: 'z', lane: 3, name: 'Lane 3'}), Object.assign({}, practiceT, {device_id: 'y', lane: 1, name: 'Lane 1'})]);
assert(lanesOrder.indexOf('href="#/t/y"') < lanesOrder.indexOf('href="#/t/z"'), 'by lane');
assert(count(strip(v), /class="cell x/g) === v.bull_shots.filter(s => s.inner).length && v.bull_shots.some(s => s.inner), 'inner tens are highlighted');
assert(strip(v).includes('>M<'), 'a miss is shown as M');
// auto zoom on cards
assert(card.includes('viewBox="-' + halfFor('auto', v.bull_shots, 2.25) + ' '), 'cards auto-zoom');
assert(coachView([]).includes('No targets have reported yet'));

// --- escaping of names everywhere
const bad = T('lane-2'), hostile = /<img src=x|<script>alert|<b>Mallory|<u>Eve/i;
assert(!hostile.test(coachView(D.targets)), 'coach view escapes names');
assert(coachView([bad]).includes('&lt;img src=x') && coachView([bad]).includes('&lt;b&gt;Mallory&lt;/b&gt;'));
const asFree = t => Object.assign({}, t, {lease: {held_by: null, mine: false, expires_in_s: 0}});
const asMine = t => Object.assign({}, t, {lease: {held_by: 'Alice', mine: true, expires_in_s: 50}});
const asOther = t => Object.assign({}, t, {lease: {held_by: 'Bob <b>Mallory</b>', mine: false, expires_in_s: 50}});
[asFree, asMine, asOther].forEach(f => {
  assert(!hostile.test(shooterView(f(bad), state())), 'shooter view escapes');
  assert(!hostile.test(overlayView(f(bad), state({seriesList: D.series}), '<img src=x>')), 'overlay escapes');
});

// --- 3. the wide screen (1.0, board FmLaneTablet): the face alone on the left; on the right the title and info, the
// score, the tens, the shots of this target picture, then the actions with Exit
const page = pageOf(asMine(recordT));
const iInfo = page.indexOf('class="lanetitle"'), iScore = page.indexOf('class="sc"'), iSer = page.indexOf('class="serchips serrows"'), iGrid = page.indexOf('class="shotgrid"'), iActs = page.indexOf('class="laneacts"');
assert(iInfo > 0 && iInfo < iScore && iScore < iSer && iSer < iGrid && iGrid < iActs, 'order: info, score, tens, shots, actions');
{ const left = page.slice(page.indexOf('<div class="left">') + 18, page.indexOf('<div class="right">'));
  assert(/^<div class="facebox"><svg class="face"[\s\S]*<\/svg>(<span class="ftag">[^<]*<\/span>)?<\/div><\/div>$/.test(left), 'the left side is the target face and nothing else');
  assert(page.includes('data-act="exitrange"') && page.includes('data-act="theme"'), 'holding the target: Exit and the theme button on the screen');
  const notMine = pageOf(Object.assign({}, recordT, {lease: {held_by: null, mine: false}}));
  assert(!notMine.includes('exitrange') && !notMine.includes('data-act="theme"') && !notMine.includes('data-act="newseries"'), 'not holding it: no Exit, no theme button (the header has it), no New series');
  assert(page.lastIndexOf('data-act="exitrange"') > iActs, 'Exit with the actions at the bottom'); }
// --- 2. zoom (1.0): Auto, the inner rings the face has, Whole
const zb = page.match(/<div class="zseg" role="group" aria-label="Zoom">([\s\S]*?)<\/div>/)[1];
assert.deepStrictEqual([...zb.matchAll(/data-z="([^"]+)"/g)].map(m => m[1]), ['auto', '9', '8', '7', 'off']);
assert(zb.includes('class="sel">Auto') && zb.includes('aria-pressed="true" class="sel">Auto'), 'the chosen zoom is highlighted and pressed');
assert(pageOf(recordT, {zoom: '8'}).includes('class="sel">8<'));
assert(X.laneZoom('auto', {rings: [{value: 10, dia_mm: 1}, {value: 9, dia_mm: 2}, {value: 8, dia_mm: 3}], ring_mm: 1}).match(/data-z="([^"]+)"/g).length === 4, 'a face without a 7 ring: no 7');
// --- the score card, the tens and the shot grid (1.0)
{ const sc = X.laneScore(recordT, v);
  assert(sc.includes('>' + dec(v.agg.decimal)) && sc.includes('<span>Shot ' + v.last_shot.n + '</span>') && sc.includes('Alice'), 'total, last shot, shooter');
  assert(sc.includes(' of 60'), 'a match shows its length');
  assert(X.laneScore(T('lane-3'), T('lane-3').view).includes('No shots yet'));
  const gr = X.laneGrid(v);
  assert.strictEqual(count(gr, /class="sg/g), v.bull_size, 'one cell per shot position on the picture');
  assert.strictEqual(count(gr, /class="sg[^"]*last/g), 1, 'one newest');
  assert.deepStrictEqual([...gr.matchAll(/<span class="n">(\d+)<\/span>/g)].map(m => +m[1]), v.bull_shots.map(s => s.n), 'numbered within the series');
  assert.strictEqual(count(gr, /class="sg e"/g), v.bull_size - v.bull_shots.length, 'empty places keep the layout still');
  assert(/class="sg[^"]* x"/.test(gr) && /class="sg[^"]* m"[^>]*>[\s\S]*?<b class="num">M</.test(gr), 'inner tens and misses marked');
  const sr = X.laneSeries(v, true), sp = X.laneSeries(v, false);
  assert.strictEqual(count(sr, /class="serchip[ "]/g), v.groups.length, 'wide: every ten');
  assert.strictEqual(count(sp, /class="serchip[ "]/g), Math.min(3, v.groups.length), 'phone: the newest three');
  assert.strictEqual(count(sr, /serchip cur/g), 1, 'the current ten marked');
  v.groups.forEach(gg => assert(sr.includes('Series ' + (gg.index + 1) + ' · shots ' + gg.first + '–' + gg.last), 'every ten listed: ' + gg.index));
  const six = Object.assign({}, v, {groups: Array.from({length: 6}, (_, i) => ({index: i, first: i * 10 + 1, last: i * 10 + 10, decimal: 100 + i, integer: 95, x: 0, complete: i < 5}))});
  assert.strictEqual(count(X.laneSeries(six, false), /class="serchip[ "]/g), 3, 'six tens: a phone shows three');
  assert(X.laneSeries(six, false).includes('Series 6') && !X.laneSeries(six, false).includes('Series 3<'), 'the newest three');
  assert.strictEqual(count(X.laneSeries(six, true), /class="serchip[ "]/g), 6);
  const newest = gr.match(/class="sg[^"]*last[^"]*"><span class="n">(\d+)</);
  assert(newest && +newest[1] === v.bull_shots[v.bull_shots.length - 1].n, 'the marked cell is the newest shot'); }
{ const mc = Object.assign({}, asMine(recordT), {match: {name: 'M', state: 'running', label: 'x', remaining_ms: 1}});
  assert(!pageOf(mc).includes('data-act="mode"') && !shooterView(mc, state({phone: true})).includes('data-act="mode"'), 'Match Control switches sighters and record, not the lane'); }
// --- 3/4. last shots table: fills from the top, numbered within the series, face and table are the current bull
const rows = shotsTable(v).match(/<tr[ >][\s\S]*?<\/tr>/g).slice(1);
assert.strictEqual(rows.length, v.bull_size, 'one row per shot position');
const filled = v.bull_shots.length;
rows.forEach((r, i) => assert.strictEqual(/<td>&nbsp;<\/td>/.test(r), i >= filled, 'row ' + i + (i < filled ? ' filled' : ' empty') + ' (top to bottom)'));
assert.deepStrictEqual([...shotsTable(v).matchAll(/<tr class="[^"]*"?>?<td>(\d+)<\/td>|<tr><td>(\d+)<\/td>/g)].map(m => +(m[1] || m[2])), v.bull_shots.map(s => s.n));
assert(v.count > v.bull_size ? v.bull_shots[0].n === v.bull_size * v.bull_index + 1 : true, 'bull starts at the right shot number');
assert(shotsTable(v).includes('class="xm">X'), 'inner ten shows an X beside the score');
assert(shotsTable(v).includes('class="miss">M'), 'miss shown');
assert.strictEqual(count(page, /<circle[^>]*fill-opacity/g), v.bull_shots.filter(s => !s.miss).length, 'the face shows exactly the shots in the table');
// --- 5/11. last shot panel: group and total, decimal and integer and X
const lp = lastPanel(v);
const g = v.groups[v.groups.length - 1];
assert(lp.includes('Group ' + (g.index + 1)) && lp.includes('<b>' + dec(g.decimal) + '</b></td><td>' + g.integer + '</td><td>' + g.x + '</td>'));
assert(lp.includes('<b>' + dec(v.agg.decimal) + '</b></td><td>' + v.agg.integer + '</td><td>' + v.agg.x + '</td>'));
assert(lp.includes('of 60') && lp.includes('Total'), 'total shows the match length');
assert(lastPanel(v).includes('class="xbig">X') === !!v.last_shot.inner);
assert(lastPanel(T('lane-3').view).includes('No shots yet'));
// --- 6. control moved under the gear; Sighter/Record on the main screen only for a match
assert(page.includes('data-act="gear"'));
assert(!/data-act="(take|release|takeover|kind|savesettings)"/.test(page), 'no control buttons on the main screen');
assert(page.includes('data-act="newseries"'), 'New series beside Review when holding the lane (1.0)');
assert.strictEqual(count(pageOf(asMine(recordT)), /data-act="mode"/g), 2, 'sighter and record on the main screen in a match');
assert.strictEqual(count(pageOf(asMine(practiceT)), /data-act="mode"/g), 0, 'not in practice');
assert(/data-mode="record" class="sel"/.test(pageOf(asMine(recordT))) && /data-mode="sighter" class="sel"/.test(pageOf(asMine(sighterT))));
assert.strictEqual(count(pageOf(asFree(recordT)), /data-act="mode"[^>]* disabled/g), 2, 'only the person in control can use them');
const ovMine = overlayView(asMine(recordT), state(), 'Alice');
assert(/data-act="release"/.test(ovMine) && /data-kind="practice"/.test(ovMine) && /data-kind="match" class="sel"/.test(ovMine));
assert(/id="f_bull"[^>]*value="10"/.test(ovMine) && /id="f_group"/.test(ovMine) && !/id="f_tp"/.test(ovMine) && /id="f_tm"[^>]*value="60"/.test(ovMine), 'advanced settings');
assert(ovMine.includes('<details') && ovMine.includes('Advanced'));
assert(/data-act="review"/.test(ovMine), 'review is under the gear');
const ovFree = overlayView(asFree(recordT), state(), 'Al');
assert(/data-act="take"/.test(ovFree) && !/data-kind|id="f_bull"|data-act="newseries"/.test(ovFree) && /data-act="review"/.test(ovFree), 'visitors can take control and review, not change settings');
assert(/data-act="takeover"/.test(overlayView(asOther(recordT), state(), '')));
assert.strictEqual(count(ovMine, /data-act="review"/g), D.series.length);
const evil = overlayView(asMine(recordT), state({seriesList: D.series.map(g => Object.assign({}, g, {shooter: '<u>Eve</u>'}))}), 'Alice');
assert(!/<u>Eve/.test(evil) && evil.includes('&lt;u&gt;Eve&lt;/u&gt;'), 'review list escapes shooter names');
// --- review
const rv = D.review;
const rpage = shooterView(recordT, state({review: {sid: rv.series_id, stream: 'scored', shot: rv.count}, reviewView: rv}));
assert(rv.count === 15 && rv.full_count > 15 && rv.bull_index === 1, 'the review fixture is shot 15 of a longer series');
assert(rpage.includes('Reviewing') && rpage.includes('Back to live') && rpage.includes('Shot 15 of ' + rv.full_count + ' · target 2 of ' + Math.ceil(rv.full_count / rv.bull_size)));
assert.strictEqual(count(rpage, /data-act="rnav"/g), 4, 'four review buttons');
assert(/data-move="page-"[^>]*title="Back one target"/.test(rpage) && /data-move="step-"[^>]*title="Back one shot"/.test(rpage) && /data-move="step\+"[^>]*title="Forward one shot"/.test(rpage) && /data-move="page\+"[^>]*title="Forward one target"/.test(rpage));
assert(rpage.indexOf('&lt;&lt;') < rpage.indexOf('&lt;</button>') && rpage.indexOf('&gt;</button>') < rpage.indexOf('&gt;&gt;'), 'order: << < shot > >>');
assert(!/disabled/.test(rpage.slice(rpage.indexOf('class="pager"'), rpage.indexOf('class="pager"') + 900)), 'mid-series nothing is disabled');
assert.strictEqual(count(rpage, /<span class="n">(1[1-5])<\/span>/g), 5, 'the picture shows shots 11-15 only: the shots fired so far on this target');
assert(!rpage.includes('<span class="n">16</span>'), 'no shot after the one being reviewed is shown');
assert(rpage.includes('<span>Shot 15</span>') && rpage.includes('<span class="mut">Shot 15</span>'), 'score card and shot detail are the reviewed shot');
assert(!rpage.includes('class="laneacts"'), 'no lane actions while reviewing');
assert(!/data-act="mode"/.test(rpage), 'no mode buttons while reviewing');
// --- v0.4 layout: red corner, 5-on-5 strip, every group beside Last shot
assert(faceSvg([], {half: 26, corner: true}).includes('fill="#dc2626"') && !/class="corner"[^>]*fill="#000"/.test(faceSvg([], {half: 26, corner: true})), 'corner is red');
assert(/repeat\(5,minmax\(0,1fr\)\)/.test(strip(v)), 'ten shots stack 5 over 5');
assert(/\.grprow\{[^}]*repeat\(6,/.test(require('fs').readFileSync(__dirname + '/../fetserver/web/dashboard.html', 'utf8')), 'six group slots always reserved');
v.groups.forEach(gr => assert(lp.includes('Group ' + (gr.index + 1) + '<'), 'every group stays listed: ' + gr.index));
assert(lp.indexOf('Last shot') < lp.indexOf('Group 1'));

// --- v0.5 ammo test
const ammoT = T('lane-5'), av = ammoT.view, am = av.ammo;
assert.strictEqual(av.kind, 'ammo'); assert(am.shots === 13 && av.count === 14 && am.misses === 1 && am.diameter_mm === 5.7);
const apage = shooterView(asMine(ammoT), state());
assert(apage.includes('class="goval"') && apage.includes('class="gcenter"'), 'oval and group centre are drawn on the target');
assert(!apage.includes('class="corner"'), 'no unscored corner in an ammo test');
assert(!apage.includes('class="sc"') && !apage.includes('data-act="mode"') && apage.includes('class="zseg"'), 'ammo panels replace the match panels, zoom stays');
assert(apage.includes('<h3>Group</h3>') && apage.includes(am.size_mm.toFixed(2) + '</span><span class="unit">mm'), 'group size shown big');
assert(apage.includes(am.ellipse.outer_major_mm.toFixed(2) + ' × ' + am.ellipse.outer_minor_mm.toFixed(2)), 'oval axes shown');
assert(apage.includes('x ' + am.center_x_mm.toFixed(2) + ', y ' + am.center_y_mm.toFixed(2)), 'group centre shown');
assert(apage.includes('5.70 mm projectile'), 'projectile size shown');
assert(count(apage, /<td>first shot<\/td>/g) === 1, 'the first shot is the reference');
assert.strictEqual(count(ammoTable(av), /<tr class="/g), av.bull_shots.length, 'every shot is listed, none dropped');
assert(ammoTable(av).indexOf('<td>14</td>') < ammoTable(av).indexOf('<td>13</td>') && ammoTable(av).includes('class="last"'), 'newest first');
assert(ammoTable(av).includes('class="miss">miss'), 'the miss is listed');
assert([...apage.matchAll(/<circle class="pellet(?: latest)?"[^>]* r="([\d.]+)"[^>]* stroke-width="([\d.]+)"/g)].some(m => Math.abs(+m[1] + m[2] / 2 - 2.85) < 1e-3), 'pellets drawn at the projectile size');
assert(apage.includes('#c026d3') && apage.includes('stroke="#fff"'), 'marks have a halo so they show on black and white');
assert(!/<i>Lot 7<\/i>/.test(apage + coachView(D.targets) + overlayView(asMine(ammoT), state(), '')), 'label is escaped');
assert(apage.includes('&lt;i&gt;Lot 7&lt;/i&gt;'));
assert.strictEqual(ammoT.shooter, 'Alice'); assert.strictEqual(ammoT.label, '<i>Lot 7</i>');
assert(apage.includes('Shooter Alice · Label &lt;i&gt;Lot 7&lt;/i&gt;'), 'the info panel shows shooter and label separately');
const acard0 = coachView([ammoT]);
assert(acard0.includes('Alice · <span class="lbl">&lt;i&gt;Lot 7&lt;/i&gt;</span>'), 'the card shows both');
// the oval encloses every shot and the centre mark sits at the reported mean (checked on the numbers the page draws)
const mk = ammoMarks(av);
assert(mk.oval && mk.center && mk.oval.a >= mk.oval.b && mk.center.x === am.center_x_mm);
av.bull_shots.filter(s => !s.miss).forEach(s => {
  const t = mk.oval.ang * Math.PI / 180, dx = s.x_mm - mk.oval.cx, dy = s.y_mm - mk.oval.cy;
  const u = dx * Math.cos(t) + dy * Math.sin(t), w = -dx * Math.sin(t) + dy * Math.cos(t);
  assert((u / mk.oval.a) ** 2 + (w / mk.oval.b) ** 2 <= 1, 'shot ' + s.n + ' is inside the drawn oval');
});
assert.deepStrictEqual(ammoMarks({ammo: {shots: 1, ellipse: {cx_mm: 0, cy_mm: 0, outer_major_mm: 4.5, outer_minor_mm: 4.5, angle_deg: 0}, center_x_mm: 0, center_y_mm: 0}}), {}, 'no oval for a single shot');
assert.deepStrictEqual(ammoMarks({}), {});
// All targets card
const acard = coachView([ammoT]);
assert(acard.includes('mm group') && acard.includes('class="goval"') && acard.includes(am.size_mm.toFixed(1)) && acard.includes(' shots'));
assert(!acard.includes('class="grprow"') && !acard.includes('class="corner"'));
// gear overlay
const aov = overlayView(asMine(ammoT), state(), 'Alice');
assert(aov.includes('Ammo test') && aov.includes('data-kind="ammo"') && aov.includes('class="sel">Ammo test'), 'ammo is a mode and is selected');
assert(aov.includes('id="f_proj"') && aov.includes('value="5.7"') && aov.includes('data-mm="4.5"') && aov.includes('data-mm="5.7"'), 'projectile size can be typed or chosen');
assert(aov.includes('class="sel">.22 LR') && !aov.includes('class="sel">4.5 mm'), 'the active projectile is highlighted');
assert(!aov.includes('id="f_bull"') && aov.includes('New test') && aov.includes('Test label'));
assert(!aov.includes('id="shooter"') && !aov.includes('data-act="setshooter"'), 'the shooter cannot be edited in an ammo test');
assert(aov.includes('<h4>Shooter</h4><p><b>Alice</b></p>') && aov.includes('id="label"') && aov.includes('data-act="setlabel"') && aov.includes('value="&lt;i&gt;Lot 7&lt;/i&gt;"'), 'read-only shooter, editable label');
const nov = overlayView(asMine(recordT), state(), 'Alice');
assert(nov.includes('id="shooter"') && !nov.includes('id="label"'), 'other modes keep the shooter field');
assert(!nov.includes('f_proj') && nov.includes('id="f_bull"') && nov.includes('data-kind="ammo"'), 'other modes keep their own settings and offer Ammo test');
const revList = overlayView(asMine(recordT), state({seriesList: [{id: 9, kind: 'ammo', shooter: 'x', started: '2026-10-23T22:00:00Z', open: false, scored: {shots: 5, decimal: 0, integer: 0}, sighter: {shots: 0}, ammo: {size_mm: 7.5, shots: 5}, label: 'RWS <b>R10</b>'}]}), '');
assert(revList.includes('ammo test') && revList.includes('7.50 mm'), 'finished tests are reviewable by group size');
assert(revList.includes('RWS &lt;b&gt;R10&lt;/b&gt; · x · 5 shots'), 'the review list shows the label and the shooter');
assert(overlayView(asMine(recordT), state({seriesList: [{id: 9, kind: 'ammo', shooter: 'x', label: null, started: '2026-10-23T22:00:00Z', open: false, scored: {shots: 0, decimal: 0, integer: 0}, sighter: {shots: 0}, ammo: {shots: 0}}]}), '').includes('no label'));
const arev = shooterView(ammoT, state({review: {sid: av.series_id, stream: 'scored', shot: av.count}, reviewView: Object.assign({}, av, {open: false, started: '2026-10-23T22:00:00Z', full_count: av.count})}));
assert(arev.includes('An ammo test from') && arev.includes('<h3>Group</h3>') && !arev.includes('data-act="rstream"'));
// ammo auto zoom starts one ring tighter
assert.strictEqual(autoRing([sh(0, 0)], 2.25, 9), 9);
assert.strictEqual(autoRing([sh(0, 0)], 2.25), 8);
// a tight group: ammo auto zoom may go in to the 9 ring, where a match auto zoom stops at the 8
const tight = JSON.parse(JSON.stringify(ammoT));
tight.view.bull_shots = [sh(0, 0, 1), sh(0.3, 0, 2)]; tight.view.count = 2; tight.view.ammo.diameter_mm = 4.5;
assert(shooterView(asMine(tight), state()).includes('viewBox="-4.25 -4.25 8.5 8.5"'), 'ammo auto zoom reaches the 9 ring');
const tightMatch = JSON.parse(JSON.stringify(recordT)); tightMatch.view.bull_shots = [sh(0, 0, 1)];
assert(shooterView(asMine(tightMatch), state()).includes('viewBox="-6.75 -6.75 13.5 13.5"'), 'match auto zoom stops at the 8 ring');
assert.deepStrictEqual(KIND_MODE, {practice: 'practice', match: 'sighter', ammo: 'ammo'}, 'the gear buttons start each kind in the right mode (match always starts in sighter)');
const ov = faceSvg([sh(0, 0, 1)], {half: 8, oval: {cx: 1, cy: 2, a: 5, b: 2, ang: 30}, center: {x: 1, y: 2}});
assert(ov.includes('transform="rotate(-30 1 -2)"') && ov.includes('cy="-2"') && ov.includes('rx="5" ry="2"'), 'oval is flipped to screen coordinates and rotated the right way');
assert(ov.includes('<line x1="') && ov.includes('y1="-2"'), 'group centre cross at the reported position');
const lab = (o) => count(faceSvg([sh(0, 0, 1), sh(1, 1, 2), sh(2, 2, 3)], Object.assign({half: 8}, o)), /dominant-baseline="central" fill="#fff" stroke="#000"/g);
assert.strictEqual(lab({}), 3, 'normal faces number every shot');
assert.strictEqual(lab({labelLast: true}), 1, 'an ammo test numbers only the latest shot');
// an ammo test with only misses has no group yet and must not break any screen
const onlyMiss = JSON.parse(JSON.stringify(ammoT));
onlyMiss.view.bull_shots = [{n: 1, miss: true, ring: 0, decimal: 0, inner: false, x_mm: null, y_mm: null}]; onlyMiss.view.count = 1;
onlyMiss.view.ammo = {shots: 0, diameter_mm: 4.5, misses: 1};
assert(shooterView(asMine(onlyMiss), state()).includes('<span class="v">–</span>'));
assert(coachView([onlyMiss]).includes('no shots yet'));
assert(overlayView(asMine(recordT), state({seriesList: [{id: 9, kind: 'ammo', shooter: 'x', started: '2026-10-23T22:00:00Z', open: false, scored: {shots: 1, decimal: 0, integer: 0}, sighter: {shots: 0}, ammo: {shots: 0, diameter_mm: 4.5}}]}), '').includes('ammo test'));
assert.strictEqual(reviewPage({kind: 'ammo', bull_size: 14}), 10);
assert.strictEqual(reviewPage({kind: 'match', bull_size: 7}), 7);
// review navigation (k = shot shown, 10 shots per target picture, 25 shots in all)
const nav = (k, m, full) => reviewShot(k, 10, full === undefined ? 25 : full, m);
assert.deepStrictEqual([nav(1, 'step+'), nav(25, 'step+'), nav(1, 'step-'), nav(7, 'step-')], [2, 25, 1, 6], 'steps are clamped to the series');
assert.deepStrictEqual([nav(1, 'page+'), nav(5, 'page+'), nav(10, 'page+'), nav(11, 'page+'), nav(15, 'page+'), nav(20, 'page+'), nav(21, 'page+'), nav(25, 'page+')], [10, 10, 20, 20, 20, 25, 25, 25],
  '>> goes to the end of this target picture, or of the next if already there; the last picture ends at the last shot');
assert.deepStrictEqual([nav(1, 'page-'), nav(10, 'page-'), nav(11, 'page-'), nav(15, 'page-'), nav(20, 'page-'), nav(25, 'page-')], [1, 1, 10, 10, 10, 20],
  '<< goes to the end of the previous target picture, or shot 1');
assert.strictEqual(reviewShot(0, 10, 0, 'step+'), 0, 'an empty series stays empty');
// edges: nothing to go back to at shot 1, nothing forward at the end
const edge = (k, full) => reviewPager({count: k, full_count: full, bull_size: 10, bull_index: Math.ceil(k / 10) - 1}, false);
const dis = h => [...h.matchAll(/data-move="([^"]+)"[^>]*?( disabled)?>/g)].filter(m => m[2]).map(m => m[1]);
assert.deepStrictEqual(dis(edge(1, 25)), ['page-', 'step-'], 'at shot 1 you cannot go back');
assert.deepStrictEqual(dis(edge(25, 25)), ['step+', 'page+'], 'at the last shot you cannot go forward');
assert.deepStrictEqual(dis(edge(5, 5)), ['step+', 'page+'], 'a short last target: can go back, not forward');
assert(reviewPager({count: 0, full_count: 0, bull_size: 10, bull_index: 0}, false).includes('No shots in this series'));
// ammo review steps one shot at a time and ten at a jump, and the statistics are those of the shots so far
const ap = reviewPager({count: 7, full_count: 14, bull_size: 14, bull_index: 0}, true);
assert(ap.includes('Shot 7 of 14') && !ap.includes('target') && ap.includes('Forward ten shots') && ap.includes('Back ten shots'));
// --- sight adjustment: practice only, only for whoever is in control, only after 3 shots since the last adjustment
assert.deepStrictEqual(['4', '4.0', '3.5', '.5', '3,5', ' 2.25 ', '100'].map(parseCpr), [4, 4, 3.5, 0.5, 3.5, 2.25, 100]);
assert.deepStrictEqual(['', '0', '0.0', '-1', 'abc', '4.0.1', '1e2', '101', null, '4 clicks'].map(parseCpr), Array(10).fill(null));
// 4 clicks per ring: one click = 0.625 mm; whole clicks only, nearest, never "-0"
assert.deepStrictEqual([2.5, -2.5, 0.625, 0.31, 0.3125, -0.3125, 0.3, 0, -0.1, 1.0].map(m => clicksFor(m, 4)), [4, -4, 1, 0, 1, -1, 0, 0, 0, 2]);
assert(Object.is(clicksFor(-0.1, 4), 0), 'no negative zero');
assert.strictEqual(clicksFor(2.5, 3.5), 4, '3.5 clicks per ring: 2.5 mm = 3.5 clicks -> 4 (half rounds up)');
assert.strictEqual(clicksFor(-5.0, 2.25), -5, '2 rings at 2.25 clicks per ring = 4.5 -> 5 (away from zero)');
const btn = (t, st) => count(infoPanel(t, t.view, t.mode, st || state()), /data-act="sight"/g);
assert.strictEqual(practiceT.view.last_shot.n, 12);
assert.strictEqual(btn(asMine(practiceT)), 1, 'practice, in control, 12 shots: the button shows');
assert.strictEqual(btn(practiceT), 0, 'not without control');
assert.strictEqual(btn(asOther(practiceT)), 0, 'not when someone else is in control');
[recordT, sighterT, T('lane-5')].forEach(t => assert.strictEqual(btn(asMine(t)), 0, 'never in ' + t.mode));
const asMode = (t, mode, kind) => Object.assign(asMine(t), {mode: mode, kind: kind || t.kind});
assert.strictEqual(btn(asMode(practiceT, 'sighter', 'match')), 0);
assert.strictEqual(btn(asMode(practiceT, 'record', 'match')), 0);
assert.strictEqual(btn(asMode(practiceT, 'ammo', 'ammo')), 0);
assert.strictEqual(btn(asMode(practiceT, 'practice', 'match')), 0, 'not in a match, even in its practice mode');
assert.strictEqual(btn(asMode(practiceT, 'sighter', 'practice')), 0, 'not unless the mode is practice');
assert.strictEqual(btn(asMine(practiceT), state({review: {sid: 1}})), 0, 'not while reviewing');
const fewer = n => { const t = asMine(practiceT); t.view = Object.assign({}, t.view, {last_shot: Object.assign({}, t.view.last_shot, {n: n})}); return t; };
assert.deepStrictEqual([0, 1, 2, 3].map(n => btn(fewer(n))), [0, 0, 0, 1], 'shown from the third shot');
const sid = practiceT.view.series_id, marked = m => state({marks: {[sid]: m}});
assert.deepStrictEqual([9, 10, 12].map(m => btn(asMine(practiceT), marked(m))), [1, 0, 0], 'counts only shots since the last adjustment');
assert.strictEqual(btn(asMine(practiceT), state({marks: {[sid + 1]: 12}})), 1, 'a mark for another series does not count');
assert.strictEqual(sightSince(practiceT.view, marked(20)), 0);
// the overlay with the server's suggestion: 12 shots at x 2.50, y -1.00 -> left and up
const sg = D.sight;
assert(sg.ready && sg.kept.length === 12 && !sg.flyers.length);
assert(Math.abs(sg.move_x_mm + 2.5) < 0.01 && Math.abs(sg.move_y_mm - 1.0) < 0.01, JSON.stringify(sg));
const res = sightResult(sg, '4.0', 4.5);
assert(res.includes('Up 2 clicks') && res.includes('Left 4 clicks') && !res.includes('Down') && !res.includes('Right '), res);
assert(sightResult(sg, '2', 4.5).includes('Up 1 click<') && sightResult(sg, '2', 4.5).includes('Left 2 clicks'));
assert(sightResult(sg, 'x', 4.5).includes('Enter clicks per ring') && !sightResult(sg, 'x', 4.5).includes('Up '));
assert(sightResult(Object.assign({}, sg, {move_x_mm: 0.2, move_y_mm: -0.3}), '4', 4.5).includes('No adjustment'));
assert(sightResult(Object.assign({}, sg, {move_x_mm: 0.0, move_y_mm: -0.4}), '4', 4.5).includes('Down 1 click<'));
const fl = JSON.parse(JSON.stringify(sg)); fl.points[0].flyer = true; fl.flyers = [1];
assert.strictEqual(count(sightResult(fl, '4', 4.5), /class="flyer"/g), 1, 'a flyer is drawn hollow');
assert(sightResult(fl, '4', 4.5).includes('ignored as flyers (dashed): #1'));
const far = JSON.parse(JSON.stringify(sg)); far.points.push({n: 13, x_mm: -15, y_mm: 15, flyer: true}); far.flyers = [13];
assert.strictEqual(sightResult(far, '4', 4.5).match(/viewBox="([^"]+)"/)[1], sightResult(sg, '4', 4.5).match(/viewBox="([^"]+)"/)[1], 'zoom follows the group, not the flyer');
assert(sightResult({ready: false, min_shots: 3, on_paper: 2, misses: 1, after: 0}, '4', 4.5).includes('2 so far, 1 missed'));
const sov = sightView(asMine(practiceT), state({sight: {sid: sid, after: 0, data: sg, exit: false}, cpr: '4.0'}));
assert(sov.includes('id="cpr"') && sov.includes('inputmode="decimal"') && sov.includes('value="4.0"') && sov.includes('data-act="sightdone"'));
const sex = sightView(asMine(practiceT), state({sight: {sid: sid, after: 0, data: sg, exit: true}, cpr: '4.0'}));
assert(sex.includes('data-act="sightclear"') && sex.includes('data-act="sightkeep"') && sex.includes('Clear the target'));
assert(!sightView(asMine(practiceT), state({sight: {sid: sid, after: 0, data: sg, exit: false}, cpr: '"><b>'})).includes('"><b>'), 'the typed value is escaped');
assert(sightAllowed(asMine(practiceT), state()) && !sightAllowed(asMine(recordT), state()) && !sightAllowed(undefined, state()));
// session name (practice and match) vs shooter (ammo test)
[practiceT, recordT].forEach(t => { const o = overlayView(asMine(t), state(), 'Alice'); assert(o.includes('<h4>Session name</h4>') && !o.includes('<h4>Shooter</h4>'), t.mode); });
assert(overlayView(asMine(T('lane-5')), state(), 'Alice').includes('<h4>Shooter</h4>'), 'an ammo test keeps the shooter');
const unnamed = Object.assign(asMine(practiceT), {shooter: null});
assert(overlayView(unnamed, state(), 'Alice').includes('value="Alice – Practice"'), 'prefilled with the default');
// the target's status page link
assert.deepStrictEqual(['192.168.1.20', '10.0.0.255', 'fe80::1', '::1'].map(statusUrl), ['http://192.168.1.20/', 'http://10.0.0.255/', 'http://[fe80::1]/', 'http://[::1]/']);
assert.deepStrictEqual(['256.1.1.1', '1.2.3', 'evil.com', '1.2.3.4/x', '"><b>', null, undefined, ''].map(statusUrl), Array(8).fill(null));
[asFree, asMine, asOther].forEach(f => assert(!overlayView(f(Object.assign({}, practiceT, {ip: '192.168.1.20'})), state(), '').includes('192.168.1.20'), 'not on the shooter\'s page (Range Control has it)'));
// lanes (2026-11-08): every target shows its lane; spares last and never in a match
{
  const {byLane, laneOf, tName, fpKey, mcNew} = X;
  assert.strictEqual(tName({lane: 3, name: 'Lane-3'}), 'Lane 3', 'a name that only repeats the lane is not shown twice');
  assert.strictEqual(tName({lane: 3, name: 'North wall'}), 'Lane 3 · North wall');
  assert.strictEqual(tName({lane: null, name: 'Old one'}), 'Old one (spare)');
  assert.deepStrictEqual([{lane: null, name: 'z'}, {lane: 5, name: 'a'}, {lane: 2, name: 'b'}].sort(byLane).map(laneOf), ['Lane 2', 'Lane 5', 'Spare']);
  assert(D.targets.every(t => Number.isInteger(t.lane)), 'the real server gives every target a lane');
  assert(X.coachCard(Object.assign({}, T('lane-1'), {name: 'North', lane: 9})).includes('Lane 9 · North'), 'the target card shows its lane');
  assert.strictEqual(fpKey({fps: {'1': 7}}, 1), 7, 'a moved shooter: key 1 is on Lane 7');
  assert.strictEqual(fpKey({}, 4), 4, 'a match from before lanes keeps its numbers');
  const nm = mcNew({targets: [{device_id: 'a', name: 'A', lane: 2, online: true}, {device_id: 'b', name: 'B', lane: null, online: true}],
                    draft: {lanes: {b: {on: true}}}, formats: []});
  assert(/data-mcl="a"(?![^>]*disabled)/.test(nm) && /data-mcl="b"[^>]*disabled/.test(nm) && !/data-mcl="b"[^>]*checked/.test(nm), 'a spare cannot be chosen');
  assert(nm.includes('give it a lane in Range Control'));
}
// deepTENS: the icon and Range Control -> This Pi
{
  const {deeptensPanel, dtIcon} = X;
  assert(dtIcon({connected: true}).includes('class="ball on"') && dtIcon({connected: false}).includes('class="ball"') && dtIcon({}).includes('class="dt-l" src="/deeptens-flower.png"') && dtIcon({}).includes('class="dt-d" src="/deeptens-flower-dark.png"'), 'the tens flower, light and dark, with a green or red ball');
  assert(html.includes(':root[data-theme=dark] #dt .dt-l{display:none}') && html.includes(':root:not([data-theme=light]) #dt .dt-d{display:inline}') && html.includes('#dt .dt-d{display:none}'),
         'the dark flower in dark mode (chosen or the system\'s), the light one otherwise');
  assert(!html.includes('M58.50 0L10.20'), 'the mark itself is not in FeT Monitor: it is downloaded from deepTENS');
  const base = {linked: false, url: 'https://deeptens.com:8443', range: null, connected: false, outbox: 0, rejected: [], lane_conflicts: [], error: '', linking: null};
  const off = deeptensPanel(base);
  assert(off.includes('data-act="rcdtlink"') && off.includes('value="https://deeptens.com:8443"') && !off.includes('rcdtunlink'), 'not linked: the address and Link');
  assert(deeptensPanel(Object.assign({}, base, {unlinked_remotely: true})).includes('unlinked on deepTENS'));
  const ing = deeptensPanel(Object.assign({}, base, {linking: {user_code: 'KQ7-M4P', uri: 'https://d/link/', uri_complete: 'https://d/link/?code=KQ7M4P', expires_ms: 1}}));
  assert(ing.includes('<p class="dtcode num">KQ7-M4P</p>') && ing.includes('href="https://d/link/?code=KQ7M4P"') && ing.includes('data-act="rcdtcancel"'), 'linking: the code and where to type it');
  assert(ing.includes('The code has run out') && !ing.includes('Backups'), 'expired: say so; backups are not offered (held, user 2026-11-10)');
  const ing2 = deeptensPanel(Object.assign({}, base, {linking: {user_code: 'K', uri: 'u', uri_complete: 'u?c', expires_ms: 1000 + 14 * 60000 + 1}}), 1000);
  assert(ing2.includes('code valid 15 more minutes'), 'minutes left, rounded up');
  const on = deeptensPanel(Object.assign({}, base, {linked: true, range: {name: '<b>Riverside</b>'}, connected: false, last_ok_ms: 1, outbox: 3,
                                                   lane_conflicts: [2], rejected: [{key: 'm9', why: 'bad'}]}));
  assert(on.includes('&lt;b&gt;Riverside') && on.includes('Not connected') && on.includes('Waiting to send</span><span>3<') && on.includes('also has lane 2') && on.includes('m9 (bad)') && on.includes('rcdtunlink'), 'linked: state, waiting, conflicts, refusals');
  assert(deeptensPanel(Object.assign({}, base, {linked: true, range: {name: 'R'}, connected: true})).includes('class="stchip ok"><span class="dot on" aria-hidden="true"></span>Linked'));
  assert.strictEqual(deeptensPanel(null), '');
}
// publishing on deepTENS (user, 2026-11-08): asked at creation; live when published; asked again at official; a button
{
  const {publishPanel, publishChoice, askPublish} = X;
  const m = o => Object.assign({id: 4, state: 'running', official_ms: null, publish_deeptens: 0, competition_id: null}, o || {});
  assert.strictEqual(publishPanel(m(), false, true, false), '', 'directors only');
  assert.strictEqual(publishPanel(m(), true, false, false), '', 'only when this Pi is linked');
  const no = publishPanel(m(), true, true, false);
  assert(no.includes('not published') && no.includes('>Publish to deepTENS</button>') && no.includes('data-kind="m"') && no.includes('data-id="4"'), 'a button on every unpublished match, even running');
  const live = publishPanel(m({publish_deeptens: 1}), true, true, false);
  assert(live.includes('published live') && live.includes('score by score') && live.includes('>Unpublish</button>'));
  const relay = publishPanel(m({id: 9, competition_id: 2, competition_publish: null, publish_deeptens: null}), true, true, false);
  assert(relay.includes('This competition is not published') && relay.includes('data-kind="c" data-id="2"'), 'a relay: its competition');
  assert(publishPanel({id: 2, publish_deeptens: 1}, true, true, true).includes('data-kind="c" data-id="2" data-v="0"'));
  assert(publishPanel(m({id: 9, competition_id: 2, competition_publish: 1, publish_deeptens: null}), true, true, false).includes('published live'), 'a relay of a published competition is live');
  const ch = publishChoice({}, 'mcpubchoice');
  assert(ch.includes('Publish live on deepTENS?') && ch.includes('data-act="mcpubchoice" data-v="1"') && !ch.includes('class="sel"'), 'a choice with nothing chosen');
  assert(publishChoice({publish: false}, 'x').includes('data-v="0" class="sel"'));
  assert.strictEqual(askPublish(m({official_ms: 5}), 'post', true), null, 'only when made official');
  assert.strictEqual(askPublish(m({official_ms: 5}), 'make', false), null, 'only while linked');
  assert.strictEqual(askPublish(m({official_ms: 5, publish_deeptens: 1}), 'make', true), null, 'not when already published');
  assert.strictEqual(askPublish(m({official_ms: 5}), 'make', true).path, '/matches/4/publish');
  const ar = askPublish(m({id: 9, official_ms: 5, competition_id: 2, competition_publish: 0}), 'override', true);
  assert(ar.path === '/competitions/2/publish' && ar.question.includes('this competition'), 'each relay made official asks for its competition');
  const prevDt = X.S.dt;
  X.S.dt = {linked: true};
  assert(X.mcNew({targets: [], draft: {lanes: {}}, formats: []}).includes('Publish live on deepTENS?'), 'the New match form asks while linked');
  X.S.dt = {linked: false};
  assert(!X.mcNew({targets: [], draft: {lanes: {}}, formats: []}).includes('Publish live on deepTENS?'), 'not when unlinked');
  X.S.dt = prevDt;
}
// Sign in with deepTENS (P1 step 3)
{
  const {dtSignin} = X, prev = X.S.dt;
  X.S.dt = {linked: false};
  assert.strictEqual(dtSignin('range'), '', 'not linked: the local password only');
  X.S.dt = {linked: true, roster_ok: false};
  const on = dtSignin('match');
  assert(on.includes('data-act="dtsignin" data-to="match"') && !on.includes('dtoffline'), 'online sign-in; no offline form without a recent staff list');
  X.S.dt = {linked: true, roster_ok: true};
  const off = dtSignin('range');
  assert(off.includes('id="dt_email_range"') && off.includes('id="dt_pc_range"') && off.includes('data-act="dtoffline" data-to="range"'), 'offline: email and passcode');
  X.S.dt = prev;
  assert(html.includes("if (/^dt/.test(a)) return dtAct(el, a);"), 'the sign-in buttons reach their handler');
}
// Range Control screen
assert(rangeView(state({rc: null})).includes('Loading'));
assert(rangeView(state({rc: {status: {password_set: false, logged_in: false}}})).includes('set-password --data-dir /var/lib/fet-monitor'));
const rcLogin = rangeView(state({rc: {status: {password_set: true, logged_in: false}}, signMsg: '<b>x</b>'}));
assert(rcLogin.includes('type="password"') && rcLogin.includes('data-act="slogin"') && !rcLogin.includes('<b>x</b>') && rcLogin.includes('&lt;b&gt;x'));
const rcData = {targets: D.targets.map(asOther), banned: [{device_id: 'bad-1', name: '<i>Rogue</i>', ip: '10.0.0.9', last_seen: '2026-10-25T10:00:00Z'}]};
const rcIn = s => rangeView(state({rc: Object.assign({status: {password_set: true, logged_in: true}, data: rcData}, s || {})}));
const none = rcIn({sel: {}});
assert.strictEqual(count(none, /data-act="rcsel"/g), D.targets.length, 'one checkbox per target');
assert.strictEqual(count(none, /class="trow[^"]*" data-act="rctopen"/g), D.targets.length, 'a row per target, opening its sheet');
assert(X.targetSettingsSheet(Object.assign({}, rcData.targets[0], {lane: null}), rcData, {}).includes('title="Change the lane">Spare</button>'), 'its lane in the sheet; a spare says so');
assert(none.includes(' · spare') === rcData.targets.some(t => t.lane == null && t.online), 'a spare is marked in the list');
assert.strictEqual(count(none, /data-act="rc(mode|new|remove|ban)"[^>]*disabled/g), 6, 'bulk buttons disabled with nothing selected');
assert(none.includes('data-act="rcunban" data-id="bad-1"') && none.includes('&lt;i&gt;Rogue') && !none.includes('<i>Rogue'));
assert(!none.includes(D.targets.find(t => t.device_id === 'lane-2').name), 'hostile target names are escaped');
assert(!rangeView(state({rc: {status: {password_set: true, logged_in: true}, data: {targets: [Object.assign({}, rcData.targets[0], {v_ref: {volts: 0.48, from: 'shot'}})], banned: []}}}))
  .includes('V_REF'), 'Range Control does not list V_REF (it is on the target\'s page)');
{
  const tg = Object.assign({}, D.targets[0], {v_ref: {volts: 0.65, from: 'target', at: '2026-11-03T20:00:00Z'}});
  const sheet = overlayView(tg, state({gear: true}), 'Jo');
  assert(!sheet.includes('<h4>Target</h4>') && !sheet.includes('Trip point') && !sheet.includes('Status page'), 'shooters see no device details');
  const ft = Object.assign({}, tg, {ip: '192.168.1.7', fet_target: {key_fp: 'ab12cd34', commands: [], settings: {}}});
  const rs = targetSettingsSheet(ft, {targets: [ft]}, {});
  assert(rs.includes('Trip point (V_REF) <b>0.65 V</b>') && rs.includes('measured by the target'), 'Range Control: the target\'s trip point');
  assert(targetSettingsSheet(Object.assign({}, ft, {v_ref: {volts: 4.93, from: 'shot'}}), {targets: [ft]}, {}).includes('4.93 V</b> <span class="mut">with its last shot'));
  assert(rs.includes('data-act="rccmd" data-type="wifi_portal" data-id="' + ft.device_id + '"') && rs.includes('data-act="rcreset" data-id="' + ft.device_id + '"'),
    'setup portal and factory reset for this target');
  assert(rs.includes('Its own status page (192.168.1.7)'));
}
{
  const hdr = html.match(/<header>[\s\S]*?<\/header>/)[0];             // the Pi's power, quick to find, hidden until logged in
  assert(/<span id="power" hidden><button data-act="rcsys" data-a="restart"[^>]*>Restart<\/button><button class="danger" data-act="rcsys" data-a="shutdown"[^>]*>Shut down<\/button><\/span>/.test(hdr));
  assert(code.includes("getElementById('power').hidden = !(S.rc && S.rc.status && S.rc.status.logged_in)"));
}
const one = rcIn({sel: {'lane-1': true}});
assert(one.includes('1 ticked') && count(one, /data-act="rc(mode|new|remove|ban)"[^>]*disabled/g) === 0);
const every = {}; D.targets.forEach(t => { every[t.device_id] = true; });
assert(/data-act="rcall" checked/.test(rcIn({sel: every})), 'select-all shows checked when all are selected');
assert(rcIn({sel: {}, data: {targets: [], banned: []}}).includes('No targets yet.'));
// firmware updates in Range Control
const IMG = {sha256: 'ab'.repeat(32), version: '0.2.1', size: 430000, flash_size: 1048576, uploaded: 1793000000000};
const fwT = (job, fw) => ({bridge_fw: fw || '0.2.0', fw_job: job});
assert.strictEqual(fwJobText(fwT(null), [IMG]), '');
assert(fwJobText(fwT({status: 'queued', sha256: IMG.sha256}), [IMG]).includes('update to 0.2.1 waiting'));
assert(fwJobText(fwT({status: 'sent', sha256: IMG.sha256}), [IMG]).includes('updating to 0.2.1'));
assert(fwJobText(fwT({status: 'failed', sha256: IMG.sha256, result: '<b>checksum</b>'}), [IMG]).includes('failed: &lt;b&gt;checksum'));
assert(fwJobText(fwT({status: 'done', sha256: IMG.sha256}), [IMG]).includes('installed, restarting'), 'done but still the old version');
assert(fwJobText(fwT({status: 'done', sha256: IMG.sha256}, '0.2.1'), [IMG]).includes('updated to 0.2.1'));
assert(fwJobText(fwT({status: 'sent', sha256: IMG.sha256}), []).includes('abababab'), 'image deleted meanwhile: short SHA');
// the Firmware tab: its own lists and selection (never the Targets tab's)
const fwData = {targets: rcData.targets.map(t => Object.assign({}, t, {bridge_fw: '0.2.0', flash_size: 1048576})), banned: []};
const fwPanel = s => rangeView(state({rcTab: 'firmware', rc: Object.assign({status: {password_set: true, logged_in: true}, data: fwData, fwSel: {'lane-1': true}, images: [IMG]}, s || {})}));
assert(fwPanel().includes('data-act="rcflash" data-sha="' + IMG.sha256 + '"') && fwPanel().includes('Install the chosen image (0.2.1)') && fwPanel().includes('(1 ticked)'));
assert(count(fwPanel(), /data-act="rcfwsel"/g) === fwData.targets.length && !fwPanel().includes('data-act="rcsel"'), 'its own checkboxes');
assert(/data-act="rcflash"[^>]*disabled/.test(fwPanel({fwSel: {}, sel: {'lane-1': true}})), 'the Targets tab\'s selection does not count here');
assert(fwPanel({images: []}).includes('None yet.'));
assert(fwPanel().includes('data-act="rcpickfiles">Upload .bin files') && !fwPanel().includes('type="file"'), 'the file input is not part of the redrawn screen');
assert(/data-act="rcpickfiles" disabled>Uploading/.test(fwPanel({uploading: true})));
const res2 = fwPanel({fwResults: [{name: '<a>.bin', ok: true, text: 'stored 0.2.1'}, {name: 'b.bin', ok: false, text: 'not accepted: <x>'}]});
assert(res2.includes('<li class="mut"><b>&lt;a&gt;.bin</b>: stored 0.2.1') && res2.includes('<li class="bad"><b>b.bin</b>: not accepted: &lt;x&gt;'));
assert(fwPanel({fwMsg: '<i>no</i>', fwMsgBad: true}).includes('class="bad">&lt;i&gt;no'));
assert(fwPanel().includes('FeT target, ESP32 boards') && fwPanel().includes('FeT target, Arduino Mega'));
// the cards: the newest image, who is behind, one button for the WiFi modules behind it
assert(fwPanel().includes('data-act="rcbestall"') && /class="bad">[^<]*on an older version/.test(fwPanel()), 'targets on 0.2.0, 0.2.1 here: behind, Update');
const upto = fwPanel({data: {targets: fwData.targets.map(t => Object.assign({}, t, {bridge_fw: '0.2.1'})), banned: []}});
assert(!upto.includes('data-act="rcbestall"') && /up to date/.test(upto), 'all on the newest: no button');
{ const {fwSummary} = X, T = (v, on) => ({device_id: v + on, name: 'x', online: on, bridge_fw: v});
  assert.deepStrictEqual(fwSummary([T('0.2.0', true), T('0.3.0', true), T('0.1.0', false)], {version: '0.3.0'}, t => t.bridge_fw)[0].map(t => t.bridge_fw), ['0.2.0'], 'only those reporting, older than the newest');
  assert.deepStrictEqual(fwSummary([T('0.4.0', true)], {version: '0.3.0'}, t => t.bridge_fw)[0], [], 'newer than the Pi has: not behind');
  assert(fwSummary([T('0.1.0', false)], {version: '0.3.0'}, t => t.bridge_fw)[1].includes('1 not reporting'));
  assert.strictEqual(fwSummary([], {version: '1'}, t => t.bridge_fw)[1], 'None has reported'); }
// best image hint, restart / setup portal
assert(fwJobText(Object.assign(fwT(null), {fw_best: {version: '0.2.4'}}), [IMG]).includes('0.2.4 available'));
assert(!fwJobText(Object.assign(fwT({status: 'sent', sha256: IMG.sha256}), {fw_best: {version: '0.2.4'}}), [IMG]).includes('available'), 'not while updating');
assert(fwPanel().includes('data-act="rcbest"') && fwPanel().includes('Update 1 to the best image'));
assert(/data-act="rcbest"[^>]*disabled/.test(fwPanel({images: []})), 'no images: disabled');
assert(one.includes('data-act="rccmd" data-type="reboot"') && !one.includes('data-type="wifi_portal"') && !one.includes('data-act="rcreset"'), 'setup portal and factory reset: in the target\'s settings');
assert(!one.includes('data-act="rcbest"') && !one.includes('Flash station</h3>'), 'the Targets tab shows only targets');
// tabs
{
  const tabs = rcIn({sel: {}});
  assert(/<nav class="tabs"><a href="#\/range" class="on" aria-current="page">Targets<\/a>/.test(tabs), 'Targets is the default tab');
  assert(['#/range/firmware', '#/range/flash', '#/range/tv', '#/range/pi', '#/range/users'].every(u => tabs.includes('href="' + u + '"')) && !tabs.includes('#/range/settings') && !tabs.includes('#/range/updates'),
    'Target settings is each target\'s sheet now; Updates is on This Pi');
  assert(rangeView(state({rcTab: 'pi', rc: {status: {password_set: true, logged_in: true}}})).includes('Loading'), 'a tab whose data has not come yet');
}
// sleep: FeT targets with a key
{
  const ft = (o) => Object.assign({key_fp: 'ab12cd34', commands: [], asleep: false}, o);
  const sd = {targets: [Object.assign({}, rcData.targets[0], {fet_target: ft({asleep: true})}), Object.assign({}, rcData.targets[1], {fet_target: ft({})}),
    Object.assign({}, rcData.targets[2] || rcData.targets[0], {device_id: 'nokey', fet_target: ft({key_fp: null})})], banned: []};
  const v = rcIn({sel: {}, data: sd});
  assert(v.includes('1 of 2 asleep') && v.includes('data-act="rcsleep" data-v="sleep"') && v.includes('data-act="rcsleep" data-v="wake"'), 'Sleep all / Wake all');
  assert(count(v, /· asleep</g) === 1, 'an asleep target says so in the list');
  assert(X.targetSettingsSheet(sd.targets[0], sd, {}).includes('data-act="rcsleepsel" data-v="wake" data-id="' + sd.targets[0].device_id + '"') &&
    X.targetSettingsSheet(sd.targets[1], sd, {}).includes('data-v="sleep" data-id="' + sd.targets[1].device_id + '"') && !X.targetSettingsSheet(sd.targets[2], sd, {}).includes('rcsleepsel'), 'the sheet: Wake, Sleep, or neither without a key');
  assert(/data-act="rcsleep" data-v="sleep" disabled/.test(rcIn({sel: {}})), 'no target can sleep: disabled');
  assert.strictEqual(sleepers(sd).length, 2, 'only targets with a key');
}


// server updates panel
const U = (o) => Object.assign({current: '0.6.24', helper_installed: true, pending: false, status: null, last_check: null}, o || {});
assert.strictEqual(updatesPanel(null), '');
assert(updatesPanel(U()).includes('<h3>FeT Monitor 0.6.24</h3>') && updatesPanel(U()).includes('data-act="rcupcheck"') && !updatesPanel(U()).includes('rcupinstall'));
const avail = U({last_check: {available: true, latest: {version: '0.6.25', notes: '<script>x</script>\nline 2', published: '2026-10-26T10:00:00Z'}}});
assert(updatesPanel(avail).includes('data-act="rcupinstall" data-v="0.6.25">Install v0.6.25'));
assert(updatesPanel(avail).includes('&lt;script&gt;x&lt;/script&gt;') && !updatesPanel(avail).includes('<script>x'), 'release notes are escaped');
assert(/rcupinstall[^>]*disabled/.test(updatesPanel(Object.assign({}, avail, {helper_installed: false}))) && updatesPanel(Object.assign({}, avail, {helper_installed: false})).includes('not installed'));
assert(/rcupinstall[^>]*disabled/.test(updatesPanel(Object.assign({}, avail, {pending: true}))));
assert(updatesPanel(U({last_check: {available: false, latest: {version: '0.6.24'}}})).includes('Up to date') && updatesPanel(U()).includes('Not checked yet'));
assert(updatesPanel(U({status: {state: 'rolled_back', version: '0.6.25', message: 'did not start', time: 1793000000000}})).includes('class="bad">Update rolled back (v0.6.25): did not start'));
assert(fwPanel().includes('data-act="rcfwgh"'));
// Match Control
assert.deepStrictEqual([0, 999, 1000, 59001, 60000, 4500000, 3599000, 3600000].map(fmtClock), ['0:00', '0:01', '0:01', '1:00', '1:00', '1:15:00', '59:59', '1:00:00']);
assert.strictEqual(remainingNow({state: 'paused', remaining_ms: 5000, ends_at_ms: 1}, 0), 5000, 'paused: frozen');
assert(Math.abs(remainingNow({state: 'running', ends_at_ms: Date.now() + 10000}, 0) - 10000) < 100);
const MCS = (o) => state({mc: Object.assign({status: {logged_in: true, user: 'md', role: 'director', users_defined: true}, matches: [], formats: [], targets: []}, o || {})});
assert(matchView(state({mc: {status: {logged_in: false, users_defined: false}}})).includes('data-act="slogin"') && matchView(state({mc: {status: {logged_in: false, users_defined: false}}})).includes('match-user add'));
{
  const tab = t => matchView(Object.assign(MCS(), {mcTab: t}));
  assert(/<nav class="tabs"><a href="#\/match" class="on" aria-current="page">Competitions<\/a>/.test(tab('comps')) && tab('comps').includes('data-act="mccnew"'), 'Competitions: the default tab');
  assert(tab('singles').includes('data-act="mcnew"') && !tab('singles').includes('data-act="mccnew"'), 'Single matches: their own tab');
  assert(tab('formats').includes('Design your own match') && tab('formats').includes('None of your own yet'));
  assert(tab('results').includes('<h3>Results</h3>') && tab('rulebooks').includes('<h3>Rulebooks</h3>') && !tab('rulebooks').includes('data-act="mcback"'));
  ['#/match/singles', '#/match/results', '#/match/formats', '#/match/rulebooks'].forEach(u => assert(tab('comps').includes('href="' + u + '"'), u));
  assert(matchView(Object.assign(MCS({view: 'new'}), {mcTab: 'singles'})).includes('New match') && matchView(Object.assign(MCS({view: 'new'}), {mcTab: 'singles'})).includes('class="tabs"'),
    'a new match opens inside the tab, under the tabs');
}
const roView = matchView(MCS({status: {logged_in: true, user: 'ro', role: 'officer'}}));
assert(!roView.includes('data-act="mcnew"') && roView.includes('Range officers run matches'), 'officers do not create matches');
assert(!roView.includes('href="#/match/results"') && !roView.includes('href="#/match/formats"') && roView.includes('href="#/match/rulebooks"'), 'officers: no Results or Formats tab');
const FMT = {name: 'Quick', edition: 'Test', record_shots: 2, phases: [{kind: 'sight', label: '<b>Sighting</b>', seconds: 60, shots: 0, rule: '7.8', warnings: []},
  {kind: 'stage', label: 'Stage', seconds: 120, shots: 2, rule: '9.2', warnings: [{at: 30, say: 'Thirty'}]}]};
const DET = (o) => Object.assign({id: 1, name: '<i>Club</i>', state: 'running', format: FMT, record_shots: 2,
  clock: {state: 'running', paced: 'spoken', phase: 1, label: 'Stage', kind: 'stage', remaining_ms: 65000, ends_at_ms: Date.now() + 65000, next: null, extra_ms: 0, warnings: []},
  lanes: [{device_id: 'lane-1', lane: 1, target: 'Lane 1', competitor: '<u>Al</u>', online: true, sighters: 3, record: 1, in_record: false}],
  flags: [{shot_id: 9, lane: 1, n: 3, stream: 'scored', why: 'more than 2 record shots in stage', miss: false, decimal: 10.4, decision: null}]}, o || {});
const con = mcConsole({status: {role: 'director'}, detail: DET(), speak: false});
assert(con.includes('&lt;i&gt;Club') && con.includes('&lt;u&gt;Al') && con.includes('&lt;b&gt;Sighting') && !con.includes('<i>Club'), 'escaped');
const LS = (detail, role) => X.laneSheet({status: {role: role || 'officer'}, detail: detail, lanep: 'lane-1'});
const FS = (detail, flagp, role) => X.flagSheet({status: {role: role || 'director'}, detail: detail, flagp: flagp});
assert(con.includes('data-act="mcflag" data-id="9"') && con.includes('1:05') && LS(DET()).includes('data-act="mcrecord" data-id="lane-1"'), 'a flag opens its sheet; the lane its actions');
assert(FS(DET(), {shot: 9}).includes('value="annul"') && FS(DET(), {shot: 9}).includes('data-flagpick="1"') && /value="undecided" data-flagpick="1" checked/.test(FS(DET(), {shot: 9})), 'the decisions, undecided chosen');
{ // a note with the decision (user 2026-11-12): typed in the sheet, shown in the list
  const fl = DET().flags[0], noted = DET({flags: [Object.assign({}, fl, {decision: 'annul', note: 'paper <shows> one hole'})]});
  const sh = FS(noted, {shot: fl.shot_id});
  assert(sh.includes('id="flnote"') && sh.includes('paper &lt;shows&gt; one hole</textarea>') && sh.includes('data-act="mcflagsave" disabled'), 'the note in the sheet, escaped; nothing changed yet');
  assert(!FS(noted, {shot: fl.shot_id, note: 'paper shows two holes'}).includes('data-act="mcflagsave" disabled'), 'a changed note can be saved');
  assert(mcConsole({status: {role: 'director'}, detail: noted, speak: false}).includes('<i>paper &lt;shows&gt; one hole</i>'), 'and in the flags list');
}
assert(con.includes('data-a="pause"') && !con.includes('data-a="resume"') && con.includes('data-a="abort"'));
assert(!mcConsole({status: {role: 'officer'}, detail: DET(), speak: false}).includes('data-act="mcflag"') && mcConsole({status: {role: 'officer'}, detail: DET(), speak: false}).includes('more than 2 record shots'), 'only directors decide; officers see the flag');
assert(mcConsole({status: {role: 'officer'}, detail: DET({state: 'ready', flags: []}), speak: false}).includes('data-act="mcstart"'));
assert(mcConsole({status: {role: 'officer'}, detail: DET({state: 'paused', clock: Object.assign({}, DET().clock, {state: 'paused'})}), speak: false}).includes('data-a="resume"'));
const info = {name: 'Club', competitor: 'Al', lane: 2, state: 'running', label: 'Stage', kind: 'stage', next: 'Changeover', remaining_ms: 61000, shots: 20, in_record: false};
const mine = Object.assign({}, practiceT, {lease: {mine: true}}), notMine = Object.assign({}, practiceT, {lease: {mine: false}});
assert(matchBanner(info, mine, state()).includes('data-act="mcmyrecord"') && matchBanner(info, mine, state()).includes('1:01'));
assert(!matchBanner(info, notMine, state()).includes('mcmyrecord'), 'only whoever holds the lane');
assert(!matchBanner(Object.assign({}, info, {in_record: true}), mine, state()).includes('mcmyrecord'));
assert(!matchBanner(Object.assign({}, info, {kind: 'record'}), mine, state()).includes('mcmyrecord'));
{                                                                 // back to sighters: only where the book allows it (NRA SB 9.2)
  const rec = Object.assign({}, info, {in_record: true});
  assert(!matchBanner(rec, mine, state()).includes('mcmysighters') && matchBanner(rec, mine, state()).includes('Record shots: 20'), 'other books: no way back');
  const sb = Object.assign({}, rec, {sighters_any_time: true});
  assert(matchBanner(sb, mine, state()).includes('data-act="mcmysighters"') && matchBanner(sb, mine, state()).includes('NRA SB 9.2'), 'smallbore: back to sighters');
  assert(!matchBanner(sb, notMine, state()).includes('mcmysighters') && !matchBanner(Object.assign({}, sb, {state: 'paused'}), mine, state()).includes('mcmysighters'));
  const inRec = DET({lanes: [Object.assign({}, DET().lanes[0], {in_record: true})]});
  assert(!LS(inRec).includes('mcsighters'));
  assert(LS(Object.assign({}, inRec, {rb: {sighters_any_time: true}})).includes('data-act="mcsighters" data-id="lane-1"'),
    'the console: back to sighters for a lane in record');
  // ISSF 3-position (7.7.3): the switch between positions on one clock
  const p3 = Object.assign({}, info, {kind: 'record', position: 'kneeling', pos_shots: 20, pos_of: 20, between: false, can_back: true});
  assert(matchBanner(p3, mine, state()).includes('data-act="mcmysighters"') && matchBanner(p3, mine, state()).includes('Kneeling: 20 of 20 MATCH shots'),
    'a position done: Back to sighters');
  assert(!matchBanner(Object.assign({}, p3, {can_back: false, pos_shots: 12}), mine, state()).includes('mcmysighters'), 'not in the middle of a position');
  const p3s = Object.assign({}, p3, {between: true, can_record: true, can_back: false, position: 'prone'});
  assert(matchBanner(p3s, mine, state()).includes('data-act="mcmyrecord"') && matchBanner(p3s, mine, state()).includes('Sighting for prone'),
    'sighting for the next position: Start record');
  const l3 = Object.assign({}, DET().lanes[0], {position: 'prone', between: true, can_record: true, can_back: false, pos_shots: 0, pos_of: 20});
  const c3 = mcConsole({status: {role: 'officer'}, detail: DET({lanes: [l3]}), speak: false});
  assert(c3.includes('sighting for prone') && LS(DET({lanes: [l3]})).includes('data-act="mcrecord" data-id="lane-1"'), 'the console: the position; the lane sheet: the switch');
}
assert(matchBanner(Object.assign({}, info, {state: 'ready'}), mine, state()).includes('Waiting for the start'));
assert.strictEqual(matchBanner(null, mine, state()), '');
assert(matchUsersPanel([{username: '<x>', role: 'director'}], '').includes('&lt;x&gt;') && matchUsersPanel([], '').includes('data-act="rcmuadd"'));
{                                                 // one sign-in: the roles say what it opens (user 2026-12-26)
  const {signinView, drawerHtml} = X, was = X.S.me;
  X.S.me = {signed_in: false, can: {}};
  assert(signinView().includes('data-act="slogin"'));
  const out = drawerHtml([], {}, {me: X.S.me});
  assert(out.includes('Staff sign in') && !out.includes('#/range') && !out.includes('#/match') && !out.includes('#/coaching'), 'signed out: no staff screens');
  X.S.me = {signed_in: true, user: '<jo>', roles: ['coach'], can: {coach: true}};
  const coach = drawerHtml([], {}, {me: X.S.me});
  assert(coach.includes('#/coaching') && !coach.includes('#/range') && !coach.includes('#/match'), 'a coach sees Coaching only');
  assert(signinView().includes('(Coach)') && !signinView().includes('data-act="ssout"'), 'sign-out is in the avatar menu');
  const {avatarHtml, initialsOf} = X;
  assert.deepStrictEqual([initialsOf('Kim Ann Lee'), initialsOf('kim.lee@club.org'), initialsOf('jane_smith'), initialsOf('admin'), initialsOf('')], ['KL', 'K', 'JS', 'A', '?']);
  assert(avatarHtml(X.S.me, false).includes('&lt;') && !avatarHtml(X.S.me, false).includes('<jo>') && !avatarHtml(X.S.me, false).includes('ssout'), 'closed: the picture only');
  const open = avatarHtml(X.S.me, true);
  assert(open.includes('data-act="ssout"') && open.includes('#/coaching') && !open.includes('#/range'), 'open: where they may go, and sign out');
  assert(avatarHtml({signed_in: true, user: 'Kim Lee', photo: '/api/v1/session/photo?v=1', can: {}}, false).includes('<img src="/api/v1/session/photo?v=1"'));
  assert.strictEqual(avatarHtml({signed_in: false}, true), '');
  assert(rangeView(state({rc: {status: {password_set: true, logged_in: false}}})).includes('do not include Range Control'), 'signed in without the role');
  X.S.me = was;
}
// during a Match Control match the shooter's own Sighter/Record buttons are not offered (the clock switches the target)
assert.strictEqual(count(infoPanel(Object.assign(asMine(recordT), {match: {state: 'running'}}), recordT.view, 'record', state()), /data-act="mode"/g), 0);
assert.strictEqual(count(infoPanel(asMine(recordT), recordT.view, 'record', state()), /data-act="mode"/g), 2);
// officer-paced commands, corrections, sighter decisions
const HOLD = DET({state: 'holding', clock: Object.assign({}, DET().clock, {state: 'holding', paced: 'officer', label: 'Record', start_say: 'Match firing. <Start>.', prev_end_say: 'End of preparation and sighting. Stop.'})});
const hp = commandsPanel(HOLD);
assert(hp.includes('Read now, then press Next') && hp.includes('End of preparation and sighting. Stop. … Match firing. &lt;Start&gt;.') && hp.includes('data-a="go"'));
const hcon = mcConsole({status: {role: 'officer'}, detail: HOLD, speak: false});
assert(!hcon.includes('data-a="pause"') && !hcon.includes('data-a="extra"') && hcon.includes('Skip this phase') && !hcon.includes('data-act="mcspeak"'), 'held: only Next / skip / stop; no speech when the officer reads');
assert(hcon.includes('ask the match director') && !hcon.includes('data-act="mcrestart"'), 'officers cannot restart');
const dcon = mcConsole({status: {role: 'director'}, detail: DET(), speak: false});
assert(count(dcon, /data-act="mcrestart"/g) === 3 && dcon.includes('id="mcrsel"'));
assert(correctionsPanel(DET({state: 'done'}), true).includes('reopens a finished match') && !correctionsPanel(DET({state: 'done'}), true).includes('Restart this phase'));
assert.strictEqual(correctionsPanel(DET({state: 'ready'}), true), '');
{ // "You may discharge air downrange": offered once the relay has ended, then shown as given
  const done = mcConsole({status: {role: 'officer'}, detail: DET({state: 'done'}), speak: false});
  assert(done.includes('data-a="discharge"') && done.includes('You may discharge air downrange'));
  assert(!mcConsole({status: {role: 'officer'}, detail: DET(), speak: false}).includes('data-a="discharge"'), 'not while the match runs');
  const given = mcConsole({status: {role: 'officer'}, detail: DET({state: 'done', discharged_ms: 1793000000000}), speak: false});
  assert(!given.includes('data-a="discharge"') && given.includes('Discharge given at') && given.includes('shots after it do not count'));
}
assert(commandsPanel(DET()).includes('id="mcsay"') && commandsPanel(DET()).includes('Given: “Stage”'));
const sflag = DET({flags: [{shot_id: 7, lane: 1, n: 1, stream: 'sighter', why: 'during set-up', miss: false, decimal: 10.1, decision: null}]});
const sc = FS(sflag, {shot: 7});
assert(sc.includes('value="penalty2_first"') && sc.includes('value="miss_first"') && !sc.includes('value="annul"'), 'sighter flags get sighter decisions');
// TV displays
assert.strictEqual(tvUrl({kind: 'board', matches: [3, 4]}), '#/tv/board?m=3,4');
assert.strictEqual(tvUrl({kind: 'board', matches: []}), '#/tv/board');
assert.strictEqual(tvUrl({kind: 'targets', match: 2, targets: ['lane-1', 'a b']}), '#/tv/targets?m=2&t=lane-1,a%20b');
const B = {id: 2, name: '<b>League</b>', format_name: 'F', scoring: 'decimal', record_shots: 20, state: 'running', provisional_ranking: true,
  clock: {state: 'running', label: 'Record', remaining_ms: 61000, next: null},
  rows: [{place: 1, lane: 2, competitor: '<i>Bob</i>', target: 'Lane 2', device_id: 'lane-2', total: 104.3, x: 3, shots: 10, series: [104.3], last10: [10.1, 10.9], pending: 1},
         {place: 2, lane: 1, competitor: '', target: 'Lane 1', device_id: 'lane-1', total: 98, x: 0, shots: 10, series: [98], last10: [9.8], pending: 0}]};
const tb = tvBoard([B]);
assert(tb.includes('&lt;b&gt;League') && tb.includes('&lt;i&gt;Bob') && !tb.includes('<i>Bob'), 'escaped');
assert(tb.indexOf('&lt;i&gt;Bob') < tb.indexOf('Lane 1'), 'ordered by place');
assert(tb.includes('<th class="ser">S1</th><th class="ser">S2</th>') && tb.includes('>104.3<') && tb.includes('class="ser num last">10.9<') && tb.includes('10 of 20') && tb.includes('title="shots waiting'), 'series, the last shot, shots so far');
assert(/class="ser num cur">104\.3</.test(tb) && /class="ser num"><span class="dim">–/.test(tb), 'the series being shot stands out; the ones to come are dashes');
assert(tb.includes('class="board tv-big"') && tvBoard([Object.assign({}, B, {rows: Array.from({length: 12}, (_, i) => Object.assign({}, B.rows[1], {device_id: 'x' + i})).concat([])})]).includes('tv-small'), 'the rows sized to fit one screen');
assert(!tb.includes('class="tvfaces"') && tvBoard([B], [], D.targets).includes('class="tvfaces"'), 'the leaders\' targets beside the board, when the targets are known');
assert.deepStrictEqual([1, 6, 7, 10, 11, 16].map(X.tvSize), ['big', 'big', 'mid', 'mid', 'small', 'small']);
{ const B0 = Object.assign({}, B, {rows: [B.rows[0], Object.assign({}, B.rows[1], {shots: 0, total: 0, series: [], last10: []})]});
  const h0 = tvBoard([B0], [], D.targets);
  assert(!/data-|<td class="pl num">2</.test(h0.replace(/data-clock="[^"]*"/, '')) && /<td class="pl num"><\/td>/.test(h0), 'no place before a first shot');
  assert(!h0.includes('aria-label="lane-1') && count(h0, /class="tvface"/g) === 1, 'a lane with no shot yet: no face beside the board'); }
assert(tb.includes('data-clock="tv-2"') && tb.includes('1:01') && tb.includes('Provisional'));
assert(tvBoard([Object.assign({}, B, {scoring: 'integer', rows: [Object.assign({}, B.rows[0], {total: 98, series: [98], last10: [10, 9]})]})]).includes('>98<'), 'integer scoring without decimals');
assert(tvBoard([]).includes('No current matches'));
const tt = tvTargets(D.targets, [B], {m: '2'});
assert(tt.includes('data-clock="tv-2"') && count(tt, /class="card/g) === D.targets.filter(t => ['lane-1', 'lane-2'].includes(t.device_id)).length, 'the match\'s targets');
assert.strictEqual(count(tvTargets(D.targets, [], {t: 'lane-4'}), /class="card/g), 1, 'a chosen list of targets');
assert.strictEqual(count(tvTargets(D.targets, [], {}), /class="card/g), D.targets.length, 'all targets');
// shot delivery against the 5-second goal (Range Control → Targets)
{
  assert(X.deliveryCell(null).includes('no shots'));
  const ok = X.deliveryCell({shots: 12, worst_ms: 1800, median_ms: 240, over_goal: 0, goal_ms: 5000});
  assert(ok.includes('worst 1.8 s') && ok.includes('median 0.2 s · 12 shots') && !ok.includes('bad'));
  const late = X.deliveryCell({shots: 1, worst_ms: 37500, median_ms: 37500, over_goal: 1, goal_ms: 5000});
  assert(late.includes('<b class="bad">worst 38 s</b>') && late.includes('1 shot ·') && late.includes('1 over 5.0 s'));
}
// the WiFi link on a target's settings sheet (ESP32 boards 0.2.2+: why it started, drops)
{
  const L = X.linkLines({rssi: -74, link: {reset_name: 'a brownout (supply voltage dropped)', reset_trouble: true, drops: 3, reason_name: 'beacon timeout <x>',
    last_drop_ago_s: 720, down_ms: 61000, longest_ms: 45000, bssid: 'aa:bb:cc:dd:ee:ff', ch: 6, bssid_changes: 2}});
  assert(L.includes('-74 dBm') && L.includes('weak') && L.includes('aa:bb:cc:dd:ee:ff, channel 6'));
  assert(L.includes('<b class="bad">a brownout') && L.includes('dropped <b>3</b> times') && L.includes('beacon timeout &lt;x&gt;, 12 min ago'));
  assert(L.includes('without WiFi 61 s in all, longest 45 s') && L.includes('moved between access points 2 times'));
  assert(X.linkLines({rssi: -55, link: {reset_name: 'power-on', reset_trouble: false, drops: 0}}).includes('No WiFi drops since then'));
  const R = X.linkLines({rssi: -60, link: {drops: 0, posts: 120, post_failed: 7, post_fail_connect: 5, post_fail_reply: 2, post_max_ms: 9100, rejoins: 1}});
  assert(R.includes('Reports to FeT Monitor: 120, <b class="bad">7 failed</b>') && R.includes('5 could not connect, 2 no complete reply') &&
         R.includes('slowest 9.1 s') && R.includes('joined the WiFi again 1 time after'));
  assert(X.linkLines({rssi: -60, link: {drops: 0, posts: 3, post_failed: 0, post_max_ms: 40}}).includes('none failed'));
  const B = X.linkLines({rssi: -60, link: {ps: 1, ps_name: 'on (minimum)', ap: 1, idle0: 4, idle1: 96, top: 'esp_timer', top_pct: 71, loop_max_ms: 3900}});
  assert(B.includes('WiFi power save <b class="bad">on (minimum)</b>') && B.includes('its setup network is open') &&
         B.includes('core 0 4 %, core 1 96 %') && B.includes('busiest task esp_timer 71 %') && B.includes('longest network turn 3900 ms'));
  assert(X.linkLines({rssi: -60, link: {ps: 0, ps_name: 'off', ap: 0}}).includes('WiFi power save off'));
  assert(X.linkLines({rssi: -60, fet_target: {asleep: true}, link: {phy_name: '802.11b', ps: 0, ps_name: 'off'}}).includes('Board: 802.11b · asleep (10 MHz clock off) · WiFi power save off'));
  assert(!X.linkLines({rssi: -55, link: null}).includes('drop') && X.linkLines({rssi: null, link: null}) === '', 'an ESP-01: the signal only');
}
// Lane displays: a CYD paired with one target (Range Control → Lane displays), from the real list
{
  assert(X.RC_TABS.some(t => t[0] === 'lanes' && t[1] === 'Lane displays') && X.rcTab('#/range/lanes') === 'lanes', 'a Range Control tab');
  const L = D.ldisp, d1 = L.displays[0];
  assert.strictEqual(L.waiting, 1);
  const tab = X.laneDisplaysTab({ldisp: L, data: {targets: D.targets}});
  assert(tab.includes('data-act="rcldpair"') && tab.includes('id="ld_code"') && tab.includes('1 display is showing a code now'), 'the pairing form and how many are waiting');
  assert(tab.includes('&lt;b&gt;Front&lt;/b&gt;') && !tab.includes('<b>Front'), 'names escaped');
  assert(!tab.includes('<img src=x'), 'target names escaped');
  assert(tab.includes('(replaces &lt;b&gt;Front&lt;/b&gt;)'), 'a target that has a display says it will be replaced');
  assert(tab.includes('cyd-7e08f8 · 0.1.0') && tab.includes('livedot on'), 'the display, its version, online');
  assert(!tab.includes('WiFi signal'), 'no signal sent (FeT Display before 0.2.3): no line');
  const sig = r => X.laneDisplaysTab({ldisp: {displays: [Object.assign({}, d1, {rssi: r})], waiting: 0}, data: {targets: D.targets}});
  assert(sig(-44).includes('WiFi signal</span><span class="num">-44 dBm</span>') && !sig(-44).includes('weak'), 'the signal');
  assert(sig(-51).includes('-51 dBm <span class="bad">weak</span>') && !sig(-50).includes('weak'), 'below -50 dBm: weak (as for targets)');
  {                                                     // the screen's colours (user 2026-11-29: some CYDs swap black and white)
    const inv = (x, p) => X.laneDisplaysTab({ldisp: {displays: [Object.assign({}, d1, {invert: x, panel: p})], waiting: 0}, data: {targets: D.targets}});
    assert(/data-act="rcldinv" data-id="\d+" data-v="auto" class="sel" aria-pressed="true">Automatic/.test(inv('auto')), 'automatic chosen');
    assert(/data-v="off" class="sel" aria-pressed="true">Not inverted/.test(inv('off')) && !/data-v="auto" class="sel"/.test(inv('off')), 'the one chosen marked');
    assert(/data-v="auto" class="sel"/.test(inv(undefined)), 'none sent: automatic');
    assert(inv('auto', '858552/009341').includes('panel 858552/009341') && !inv('auto', null).includes('panel '), 'the panel, when the display sent it');
    assert(inv('auto', '<b>x</b>').includes('&lt;b&gt;'), 'escaped');
  }
  assert(new RegExp('data-act="rcldmove" data-id="' + d1.id + '" disabled').test(tab), 'Move waits for another target');
  const moved = X.laneDisplaysTab({ldisp: L, data: {targets: D.targets}, ldmv: {[d1.id]: 'lane-3'}});
  assert(!new RegExp('data-act="rcldmove" data-id="' + d1.id + '" disabled').test(moved) && /value="lane-3" selected/.test(moved), 'another target chosen: Move');
  assert(new RegExp('data-ldmv="' + d1.id + '"[^]*?value="lane-1" selected').test(tab), 'its own target chosen');
  const typed = X.laneDisplaysTab({ldisp: L, data: {targets: D.targets}, ldp: {code: 'k7m2qx', target: 'lane-2', name: 'x', msg: 'no display is showing that code'}});
  assert(typed.includes('value="k7m2qx"') && /value="lane-2" selected/.test(typed) && typed.includes('class="bad">no display is showing that code'), 'what was typed survives a redraw; the error shows');
  assert(X.laneDisplaysTab({ldisp: {displays: [], waiting: 0}, data: {targets: []}}).includes('No targets yet'));
  assert(X.laneDisplaysTab({ldisp: {displays: [], waiting: 0}, data: {targets: D.targets}}).includes('No lane displays yet'));
  assert(X.laneDisplaysTab({}).includes('Loading'));
  {                                                     // CYDs recommended (user 2026-11-22: "the presence of phones on the line was very distracting")
    const ts = [{device_id: 'a', lane: 1, name: 'A'}, {device_id: 'b', lane: 2, name: 'B'}, {device_id: 'c', lane: null, name: 'Spare'}];
    const one = X.laneDisplaysTab({ldisp: {displays: [{id: 1, device_id: 'a', name: 'S1', hw_id: 'cyd-1', lane: 1}], waiting: 0}, data: {targets: ts}});
    assert(/class="warnc">No lane display on lane 2\. Recommended: one at every firing point/.test(one), 'the lanes without one (not spares)');
    const all = X.laneDisplaysTab({ldisp: {displays: [{id: 1, device_id: 'a', lane: 1, name: 'S1', hw_id: 'h'}, {id: 2, device_id: 'b', lane: 2, name: 'S2', hw_id: 'h'}], waiting: 0}, data: {targets: ts}});
    assert(/class="mut">Every lane has a display\. Recommended/.test(all));
  }
  assert.deepStrictEqual([X.ldTargetLabel({lane: 4, name: 'Lane 4'}), X.ldTargetLabel({lane: 4, name: 'North'}), X.ldTargetLabel({lane: null, name: 'Spare'}),
                         X.ldTargetLabel({lane: 2, device_id: 'fet-704131', name: 'fet-704131'})], ['Lane 4', 'Lane 4 · North', 'Spare', 'Lane 2'], 'no "Lane 4 · Lane 4"');
  assert(X.laneDisplaysTab({ldisp: {displays: [Object.assign({}, d1, {online: false, last_seen_ms: null})], waiting: 0}, data: {targets: D.targets}}).includes('Not seen yet'));
}
// TV displays: saved views (Range Control → TV displays), read only at http://<pi>/<code>
{
  assert(X.RC_TABS.some(t => t[0] === 'tv' && t[1] === 'TV displays'), 'a Range Control tab');
  assert(X.DISPLAY_RE.test('/K7M3Q') && X.DISPLAY_RE.test('/k7m3q/') && !X.DISPLAY_RE.test('/K7M3QQ') && !X.DISPLAY_RE.test('/K7-3Q'));
  const V = (o) => Object.assign({code: 'K7M3Q', name: '<b>Hall</b>', show: 'targets', follow: 'range', theme: 'auto', targets: [], now: []}, o);
  const D2 = {displays: [V({now: [{id: 2, name: 'League', state: 'running'}]}), V({code: 'BOARD', name: 'Board', show: 'board', follow: 'competition', competition_id: 7})],
              competitions: [{id: 7, name: 'Club <i>cup</i>'}], matches: [{id: 2, name: 'League', state: 'running'}]};
  const tab = X.displaysTab({displays: D2, data: {targets: D.targets}});
  assert(tab.includes('href="/K7M3Q"') && tab.includes('&lt;b&gt;Hall') && !tab.includes('<b>Hall') && tab.includes('League <span class="mut">(running)'), 'saved views, escaped, with what they show now');
  assert(tab.includes('Competition: Club &lt;i&gt;cup') && tab.includes('data-act="rcdvnew"') && !tab.includes('panel dvedit'), 'no editor until asked');
  const ed = X.displaysTab({displays: D2, data: {targets: D.targets}, dv: {name: '', show: 'board', follow: 'competition', theme: 'dark', targets: []}});
  assert(ed.includes('panel dvedit') && !ed.includes('data-act="rcdvnew"') && ed.includes('data-dvsel="competition_id"') && !ed.includes('data-v="none"'), 'a scoreboard cannot follow no match');
  assert(!ed.includes('data-act="rcdvtgt"') && /data-k="theme" data-v="dark" checked/.test(ed), 'no target list on a scoreboard');
  const ed2 = X.displayEditor({name: 'x', show: 'targets', follow: 'none', theme: 'auto', targets: ['lane-1']}, D2, D.targets);
  assert(ed2.includes('data-v="none" checked') && /data-id="lane-1" checked/.test(ed2) && ed2.includes('None ticked = all targets'));
  // the page on the TV
  const P = (o, ms, cs) => ({view: V(o), matches: ms || [], competitions: cs || []});
  assert(X.displayPage({missing: true, code: 'ZZZZZ'}, []).includes('No display at ZZZZZ'));
  const pt = X.readOnly(X.displayPage(P({}, [B]), D.targets));
  assert(pt.includes('data-clock="tv-2"') && count(pt, /class="card/g) === D.targets.filter(t => ['lane-1', 'lane-2'].includes(t.device_id)).length, 'the match now, with its targets');
  assert(!/href=|data-act=|<button|<input|<select/.test(pt), 'read only: no links, no actions, no controls');
  assert.strictEqual(count(X.displayPage(P({targets: ['lane-2']}, [B]), D.targets), /class="card/g), 1, 'only the targets chosen');
  assert.strictEqual(count(X.displayPage(P({follow: 'none'}), D.targets), /class="card/g), D.targets.length, 'no match: all targets');
  assert(X.displayPage(P({}), D.targets).includes('No match right now'));
  const pb = X.displayPage(P({show: 'board'}, [B]), []);
  assert(pb.includes('&lt;i&gt;Bob') && pb.includes('data-clock="tv-2"'), 'a scoreboard');
  assert(X.displayPage(P({show: 'board'}), []).includes('No match right now'));
  const relay = Object.assign({}, B, {id: 99, relay_of: D.comp.id});
  const pc = X.displayPage(P({show: 'board'}, [relay], [Object.assign({}, D.comp, {current_relay: D.comp.relays[0].match_id})]), []);
  assert(pc.includes('<h2>Junior</h2>') && !pc.includes('&lt;i&gt;Bob') && !pc.includes('No current matches') && pc.includes('data-clock="tv-c' + D.comp.id + '-' + D.comp.relays[0].match_id + '"'),
         'a relay of a competition: the competition board (all relays), with the clock of the relay on now');
  const ro = X.readOnly('<a class="card" href="#/t/x"><button data-act="take" tabindex="0">x</button></a>');
  assert.strictEqual(ro, '<a class="card"><button>x</button></a>');
}
// the console says how commands are given and can switch to the other two
const spk = mcConsole({status: {role: 'director'}, detail: DET(), speak: false});
assert(spk.includes('Commands: Spoken commands') && spk.includes('data-v="officer"') && spk.includes('data-v="auto"') && !spk.includes('data-a="pacing" data-v="spoken"'));
assert(spk.includes('Turn on sound for spoken commands') && mcConsole({status: {role: 'director'}, detail: DET(), speak: true}).includes('sound on (tap to mute this device)') &&
  !mcConsole({status: {role: 'director'}, detail: DET(), speak: true}).includes('Turn on sound'));
const offc = mcConsole({status: {role: 'officer'}, detail: HOLD, speak: false});
assert(offc.includes('data-a="pacing" data-v="spoken"') && offc.includes('data-a="pacing" data-v="auto"') && offc.includes('the clock waits for Next') && !offc.includes('data-act="mcspeak"'));
const AUTO = DET({clock: Object.assign({}, DET().clock, {paced: 'auto'})});
const autoc = mcConsole({status: {role: 'director'}, detail: AUTO, speak: false});
assert(autoc.includes('Commands: Automatic (no commands)') && autoc.includes('nothing is spoken or shown to read') && autoc.includes('None: automatic') &&
       !autoc.includes('data-act="mcspeak"') && !autoc.includes('id="mcsay"') && !autoc.includes('Given:'), 'automatic means no commands at all');
// new match: the three choices in order, spoken by default
const nm = X.mcNew({draft: {lanes: {}}, formats: [], targets: []});
assert(nm.indexOf('data-v="spoken"') < nm.indexOf('data-v="officer"') && nm.indexOf('data-v="officer"') < nm.indexOf('data-v="auto"'));
assert(/class="nmopt sel" data-act="mcpaced" data-v="spoken" aria-pressed="true"/.test(nm) && /data-v="auto" aria-pressed="false"/.test(nm), 'spoken commands is the default');
// competitions: results, print, score cards, TV board (real server output)
const C = D.comp;
assert.deepStrictEqual(C.classes.map(c => c.name), ['Junior', 'Open']);
const rp = resultsPage(C);
assert(rp.includes('&lt;b&gt;League') && !rp.includes('<b>League') && rp.includes('&lt;i&gt;Al') && !rp.includes('<i>Al'), 'escaped');
assert(rp.indexOf('AMES') < rp.indexOf('BROWN'), 'Open: Ames (0.3 mm) ahead of Brown (1.5 mm)');
assert(rp.includes('<th>1–10</th><th>11–20</th>') && rp.includes('Ties broken by the ISSF rules'));
assert(rp.includes('href="/api/v1/results/c' + C.id + '.csv"') && rp.includes('#/print/cards/c' + C.id));
assert(rp.includes('Blue') && rp.includes('1 of 2 members'), 'an incomplete team is listed with the reason');
assert(/Red<\/td><td>AMES &lt;i&gt;Al&lt;\/i&gt;, BROWN Bo/.test(rp), 'the counting members of a ranked team');
const cards = scoreCards(C, null);
assert.strictEqual(count(cards, /class="scard"/g), 3, 'one card per competitor');
assert.strictEqual(count(scoreCards(C, String(C.classes[1].individuals[0].id)), /class="scard"/g), 1, 'a single competitor\'s card');
const amesCard = scoreCards(C, String(C.classes[1].individuals.find(e => e.family === 'Ames').id));
assert(amesCard.includes('<td>1–10</td>') && amesCard.includes('<td>11–12</td>') && count(amesCard, /class="face"/g) === 2 && amesCard.includes('Scorer / match director'));
assert(printResults(C).includes('&lt;b&gt;League'));
{ const at = new Date(2026, 9, 27, 21, 5, 7);
  assert.strictEqual(printResults(C, at), printResults(C, at), 'the same data and time: the same sheet (no redraw)');
  assert(printResults(C, at).includes(esc(at.toLocaleString())), 'the time the page was opened'); }
const tb2 = tvCompBoard(C);
assert(tb2.includes('data-clock="tv-c' + C.id + '-') && tb2.includes('<h2>Junior</h2>') && tb2.includes('<h2>Open</h2>'));
assert(tb2.includes('<th class="ser">S1</th>') && tb2.includes('<th class="ser">Last</th>') && /class="board tv-(big|mid|small)"/.test(tb2) && tb2.includes('class="tvfoot"'), 'a competition on the TV: the same layout as a match');
assert(tvBoard([], [C]).includes('Junior'), 'the TV board shows competitions');
assert.strictEqual(tvUrl({kind: 'board', comps: [C.id], matches: []}), '#/tv/board?c=' + C.id);
const det = {id: 1, name: 'L', format: {name: 'F'}, record_shots: 12, tie_rules: 'ISSF', team_size: 2, best_count: false, paced: 'spoken',
  competitors: [{id: 5, family: 'Ames', given: 'Al', class: 'Open', team: 'Red', name: 'AMES Al', relay: null, lane: null}], relays: []};
const cpD = mcCompPage({comp: det, status: {role: 'director'}, targets: [{device_id: 'lane-9', name: 'Lane 9', online: true, in_match: false}]});
assert(cpD.includes('data-act="mcpedit" data-id="5"') && !cpD.includes('data-pe=') && cpD.includes('data-act="mcrcreate"') && cpD.includes('data-rl="lane-9"') &&
       cpD.includes('data-act="mcpimport"') && cpD.includes('Or paste a list'), 'names are edited in a window, not in the list');
const cpO = mcCompPage({comp: det, status: {role: 'officer'}, targets: []});
assert(!cpO.includes('mcpedit') && !cpO.includes('mcrcreate') && !cpO.includes('mcpimport'), 'officers see, directors change');
const kept = mcCompPage({comp: det, status: {role: 'director'}, targets: [], np: {family: 'Zed'}, npOpen: true});
assert(kept.includes('value="Zed"') && kept.includes('id="np_details" class="rodet" open'), 'unsaved input and the open paste section survive a redraw');
const sheet = X.competitorSheet({comp: det, editp: {id: 5, given: 'Alan'}});
assert(sheet.includes('data-pe="family"') && sheet.includes('value="Ames"') && sheet.includes('value="Alan"') && sheet.includes('data-act="mcpesave"') && sheet.includes('data-act="mcpdel"'));
const onRelay = X.competitorSheet({comp: Object.assign({}, det, {competitors: [Object.assign({}, det.competitors[0], {relay: 2, lane: 4})]}), editp: {id: 5}});
assert(onRelay.includes('On relay 2, Lane 4') && !onRelay.includes('mcpdel'), 'a competitor on a relay cannot be removed');
assert.strictEqual(X.competitorSheet({comp: det, editp: {id: 99}}), '');
// a competitor chosen for one target is not offered for another
const det2 = Object.assign({}, det, {competitors: [det.competitors[0], {id: 6, family: 'Brown', name: 'BROWN', relay: null}]});
const two = mcCompPage({comp: det2, status: {role: 'director'}, rdraft: {'lane-9': '5'}, targets: [{device_id: 'lane-9', name: 'Lane 9', in_match: false}, {device_id: 'lane-8', name: 'Lane 8', in_match: false}]});
const sel8 = two.slice(two.indexOf('data-rl="lane-8"'), two.indexOf('</select>', two.indexOf('data-rl="lane-8"')));
assert(!sel8.includes('value="5"') && sel8.includes('value="6"'));
console.log('OK');

// the latest shot has its own colour, on the big face and on the small cards; a printed score card has none
{
  const two = [{n: 1, x_mm: 1, y_mm: 1}, {n: 2, x_mm: -1, y_mm: 0}];
  for (const o of [{half: 26}, {half: 26, mini: true}]) {
    const g = faceSvg(two, o);
    assert.strictEqual(count(g, /class="pellet latest"/g), 1, 'one latest shot ' + JSON.stringify(o));
    assert(/class="pellet latest" cx="-1"[^>]*fill="var\(--last\)"/.test(g), 'the latest is the last fired, in its colour');
    assert(!/class="pellet" cx="-1"/.test(g) && /class="pellet" cx="1"[^>]*fill="var\(--m-record\)|class="pellet" cx="1"/.test(g), 'the earlier shot keeps the mode colour');
  }
  assert.strictEqual(count(faceSvg(two, {half: 26, noLast: true}), /latest/g), 0, 'score card: no latest colour');
  assert.strictEqual(count(faceSvg([{n: 1, x_mm: 0, y_mm: 0, flyer: true}], {half: 26}), /latest/g), 0, 'an ignored shot is drawn as ignored');
}

// moving a shooter (real server output): the console, the move window, the shooter's own screen
{
  const {moveSheet, placeSection, mcList, competitorSheet} = X;
  const lanesUI = (d, mc, director) => d.lanes.map(l => X.laneCard(d, l, {}, director) + X.laneSheet({status: {role: director ? 'director' : 'officer'}, detail: d, lanep: l.device_id})).join('');   // what the console shows: each lane's card and sheet
  const lane = (d, id) => d.lanes.find(l => l.device_id === id);
  const mv = D.moving, lm = lane(mv, 'comp-4');
  assert.strictEqual(lm.own, 'moving');
  assert.deepStrictEqual(lm.moved_from, ['comp-1']);
  const p1 = lanesUI(mv, {}, true);
  assert(p1.includes('data-act="mclready" data-id="comp-4"') && p1.includes('value="5"'), 'Ready with the ISSF 5 minutes, editable');
  assert(p1.includes('moved from comp-1') && p1.includes('<b>Moving</b>'), 'the console says who moved and that their time stands still');
  assert.strictEqual(count(p1, /data-act="mclready"/g), 1, 'only the moving shooter can be made ready');
  const rd = D.ready, lr = lane(rd, 'comp-4');
  assert.strictEqual(lr.own, 'extra'); assert(lr.sighting);
  const p2 = lanesUI(rd, {}, false);
  assert(p2.includes('data-act="mclrecord" data-id="comp-4"') && /data-lends="\d+"/.test(p2), 'sighting, then Start record; their own clock ticks');
  assert(p2.includes('data-act="mcmove"'), 'a range officer can move a shooter during the match');
  assert(!lanesUI(Object.assign({}, rd, {state: 'ready'}), {}, false).includes('mcmove'), 'before the start only the director moves');
  // the move window lists the free targets only, with the rulebook text; names are escaped
  const sheet = moveSheet({detail: rd, movep: {from: 'comp-2'}, targets: D.mtargets});
  assert(!sheet.includes('value="comp-3"') && !sheet.includes('value="comp-4"'), 'targets in a match are not offered');
  assert(sheet.includes('ISSF 6.10.9.2') && sheet.includes('stop their time'));
  assert(p1.includes('Spare &lt;4&gt;') && !p1.includes('Spare <4>'), 'target names are escaped');
  assert(moveSheet({detail: rd, movep: {from: 'nope'}, targets: D.mtargets}) === '', 'an unknown lane: no window');
  // the shooter's own screen: their own time and Start record after sighters
  const info = D.movedTarget.match;
  assert(info.sighting && info.label.includes('your own time'));
  const ban = matchBanner(info, Object.assign({}, D.movedTarget, {lease: {mine: true}}), {});
  assert(ban.includes('data-act="mcmyrecord"') && ban.includes('Sighting after the move'), 'the shooter can start record after sighters');
  assert(ban.includes('(moved here from comp-1)'), 'the banner says where they came from');
  // the competitor window: before the start a place can be changed; once the relay runs, the console does it
  const cd = D.cdetail, ames = cd.competitors.find(p => p.family === 'Ames');
  const before = placeSection({comp: cd, targets: D.mtargets, editp: {id: ames.id}}, ames);
  assert(before.includes('Open the console of relay 1'), 'the relay has started: moving is on its console');
  const ready = JSON.parse(JSON.stringify(cd)); ready.relays[0].state = 'ready';
  const pl = placeSection({comp: ready, targets: D.mtargets, editp: {id: ames.id}}, ames);
  assert(pl.includes('data-pm="mrel"') && pl.includes('here now') && pl.includes('(swap)'), 'relay and target choice, swap shown');
  // Match Control home: relays are listed with their competition, not as single matches
  const home = (m) => mcList(m, 'comps') + mcList(m, 'singles');
  const hm = home({status: {user: 'md', role: 'director'}, comps: [{id: 1, name: 'L', format_name: 'F', competitors: 3, active: true, relays: [{id: 7, relay: 1, state: 'running'}]}],
    matches: [{id: 7, name: 'L - relay 1', format_name: 'F', state: 'running', competition_id: 1, relay: 1, clock: {}}, {id: 8, name: 'Solo', format_name: 'F', state: 'ready', competition_id: null, clock: {}}], formats: []});
  assert(hm.includes('data-act="mcopen" data-id="7"') && hm.includes('Relay 1: Shooting') && hm.includes('Competitors &amp; relays'));
  assert.strictEqual(count(hm, /L - relay 1/g), 0, 'the relay is not repeated as a single match');
  assert(hm.includes('Solo'));
  assert(mcList({status: {user: 'md', role: 'director'}, compsErr: 'boom', matches: []}).includes('Could not load the competitions: boom'));
  console.log('moves OK');
}

// results of single matches and saved copies; deleting from Match Control (real server output)
{
  const {resultsIndex, mcList} = X;
  const sp = resultsPage(D.single);
  assert(sp.includes('&lt;i&gt;Night') && !sp.includes('<i>Night') && sp.includes('/results/' + D.single.key + '.csv') && !sp.includes('Teams CSV'), 'a single match: no teams');
  assert.strictEqual(count(scoreCards(D.single, null), /class="scard"/g), 1);
  const sv = resultsPage(D.saved);
  assert(D.saved.key[0] === 'a' && sv.includes('saved copy from') && sv.includes('#/print/results/' + D.saved.key));
  assert(resultsPage({missing: true}).includes('were deleted') && scoreCards({missing: true}).includes('deleted') && printResults({missing: true}).includes('deleted'));
  const idx = resultsIndex(D.listing);
  assert(idx.includes('Saved copy') && idx.includes('Competition') && idx.includes('#/results/' + D.saved.key) && !idx.includes('<i>Night'), 'the index lists every kind');
  assert(resultsIndex([]).includes('No results yet'));
  const base = {status: {user: 'md', role: 'director'}, formats: [],
    comps: [{id: 1, name: 'L', format_name: 'F', competitors: 2, active: true, busy: true, results_hidden: false, relays: []},
            {id: 2, name: 'Old', format_name: 'F', competitors: 2, active: false, busy: false, results_hidden: true, relays: []}],
    matches: [{id: 8, name: 'Solo', format_name: 'F', state: 'done', competition_id: null, results_hidden: false, clock: {}}],
    results: [{key: 'c2', kind: 'competition', name: 'Old', at_ms: 0, hidden: true}, {key: 'a3', kind: 'frozen', name: 'Gone', at_ms: 0, hidden: false}]};
  const mb = Object.assign({}, base, {msel: {c2: true, m8: true, c1: true}, rsel: {a3: true}});
  const h = mcList(mb, 'comps') + mcList(mb, 'singles') + mcList(mb, 'results');
  assert(/data-msel="c1" disabled/.test(h), 'a running competition cannot be selected');
  assert(/data-msel="c2" checked/.test(h) && /data-msel="m8" checked/.test(h) && !/data-msel="c1" checked/.test(h));
  assert(mcList(mb, 'comps').includes('data-kind="c">Delete selected (1)') && mcList(mb, 'singles').includes('data-kind="m">Delete selected (1)'),
    'each tab deletes only what it lists (a running competition ticked earlier is not counted)');
  assert.deepStrictEqual(X.deletable(Object.assign({}, base, {msel: {c2: true, m8: true, c1: true, m99: true}}), 'c').map(x => x[0]), ['c2'], 'only what can be deleted is sent');
  assert.deepStrictEqual(X.deletable(Object.assign({}, base, {msel: {c2: true, m8: true}}), 'm').map(x => x[0]), ['m8']);
  assert(h.includes('(results deleted)') && h.includes('data-act="mcresshow" data-key="c2"') && !/data-rsel="c2"/.test(h), 'deleted results: show again, not selectable');
  assert(h.includes('Delete selected results (1)') && h.includes('#/results/m8'));
  const rb = Object.assign({}, base, {status: {user: 'ro', role: 'officer'}});
  const ro = mcList(rb, 'comps') + mcList(rb, 'singles') + mcList(rb, 'results');
  assert(!ro.includes('data-msel') && !ro.includes('mcresdel') && !ro.includes('<h3>Results</h3>'), 'officers do not delete');
  console.log('delete OK');
}

// score cards: every shot the match director decided is marked †, and the legend only appears when one is
{
  const one = JSON.parse(JSON.stringify(D.comp)), e = one.classes[1].individuals.find(x => x.family === 'Ames');
  const plain = scoreCards(one, String(e.id));
  assert(!plain.includes('†') && !plain.includes('decided by the match director'), 'no decisions: no dagger, no legend');
  e.shot_list[2].decision = 'count'; e.shot_list[5].decision = 'penalty2_first';
  const marked = scoreCards(one, String(e.id));
  assert.strictEqual(count(marked, /†/g), 3, 'counted-after-a-flag and a sighter penalty are both marked (and the legend)');
  assert(marked.includes('† decided by the match director'));
  e.shot_list.forEach(s => { s.inner = false; s.decision = null; });
  assert(!scoreCards(one, String(e.id)).includes('* inner ten'), 'no inner tens: no * legend');
}

// a phone (1.0, boards FmLanePhone, FmLaneMatch, FmReview, FmLaneSignIn, FmAmmo, FmLaneLost): one column, the actions at the bottom
{
  const ph = (t, extra) => shooterView(t, state(Object.assign({phone: true}, extra || {})));
  const closed = ph(recordT);
  assert(closed.startsWith('<div class="phone lane"><div class="lanehead">') && closed.includes('data-act="menu"') && closed.includes('<svg class="face"') && !closed.includes('class="pmenu"'));
  assert(!closed.includes('<div class="shoot">') && !closed.includes('<h3>Shots'), 'not the wide layout');
  const at = c => closed.indexOf(c);
  assert(at('class="lanehead"') < at('class="sc"') && at('class="sc"') < at('class="facebox"') && at('class="facebox"') < at('aria-label="Zoom"') &&
    at('aria-label="Zoom"') < at('class="serchips"') && at('class="serchips"') < at('class="shotgrid"') && at('class="shotgrid"') < at('class="lanebar"'), 'top to bottom as on the board');
  const free = Object.assign({}, recordT, {lease: {held_by: null, mine: false}}), open = ph(free, {menu: true});
  assert(open.includes('data-act="menugear">Take control') && open.includes('data-act="menureview"') && open.includes('href="#/"'), 'menu: take control, review, all lanes');
  const mineMenu = ph(asMine(recordT), {menu: true});
  assert(mineMenu.includes('data-act="exitrange">Exit (release control)') && !mineMenu.includes('Take control') && !mineMenu.includes('href="#/"'), 'holding it: Exit, no way out but Exit');
  const bar = h => h.slice(h.indexOf('class="lanebar"'));
  assert(bar(ph(free)).includes('Take control') && bar(ph(free)).includes('data-act="menureview"') && !bar(ph(free)).includes('newseries'), 'not holding it: take control, review');
  const pm = bar(ph(asMine(practiceT)));
  assert(pm.includes('data-act="sight"') && pm.includes('data-act="menureview"') && pm.includes('data-act="newseries"') && pm.includes('data-act="gear"'), 'holding a practice lane: sights, review, new series, settings');
  assert(/data-act="sight" disabled/.test(X.laneBar(asMine(Object.assign({}, practiceT, {view: Object.assign({}, practiceT.view, {last_shot: null, count: 0})})), state())), 'sights waits for shots');
  assert(!bar(ph(asMine(recordT))).includes('data-act="sight"'), 'no sight suggestion in a match');
  assert(!bar(ph(asMine(Object.assign({}, recordT, {match: {name: 'M', state: 'running', label: 'Match firing', remaining_ms: 1000}})))).includes('newseries'), 'Match Control runs the series');
  assert(ph(ammoT).includes('<span class="mut">Group</span>') && ph(ammoT).includes('mm projectile'), 'an ammo test shows the group');
  // the target is silent
  const silent = ph(Object.assign({}, asMine(recordT), {online: false}));
  assert(silent.includes('Reconnecting') && silent.includes('Your target is not reporting') && silent.includes('every shot is kept on the target') && !silent.includes('Range Officer'), 'reconnecting, keep shooting');
  assert(ph(Object.assign({}, asMine(recordT), {online: false, match: {name: 'M', state: 'running', label: 'x', remaining_ms: 1}})).includes('they can give you extra time'), 'in a match: the Range Officer can give extra time');
  assert(!ph(asMine(recordT)).includes('class="lost"'), 'online: nothing');
  // a free lane: who is shooting?
  const lane = Object.assign({}, asMine(T('lane-3')), {signin_url: 'https://dt.example/t/1/3/abc', athlete: null});
  const si = ph(lane);
  assert(si.includes('Who is shooting?') && si.includes('href="https://dt.example/t/1/3/abc"') && si.includes('id="ln_num"') && si.includes('id="ln_pin"') && si.includes('data-act="lnin"') && si.includes('data-act="lnskip"'), 'sign-in screen');
  assert(!si.includes('<svg class="face"'), 'no face yet');
  assert(ph(lane, {lnskip: {[lane.device_id]: true}}).includes('<svg class="face"'), 'just shoot: the lane');
  assert(!ph(Object.assign({}, lane, {athlete: {public_name: 'J. S.'}, signin_url: null})).includes('Who is shooting?'), 'someone signed in: the lane');
  assert(!ph(Object.assign({}, lane, {lease: {held_by: 'Bob', mine: false}})).includes('Who is shooting?'), 'someone else holds it: the lane');
  assert(!ph(Object.assign({}, practiceT, {signin_url: 'https://x', athlete: null, lease: {held_by: null, mine: false}})).includes('Who is shooting?') || practiceT.view.count === 0, 'a spectator on a lane with shots sees the lane');
  // review on a phone
  const rvp = ph(recordT, {review: {sid: rv.series_id, stream: 'scored', shot: rv.count}, reviewView: rv});
  assert(rvp.includes('class="revhead"') && rvp.includes('data-act="rback"') && rvp.includes('Total to here') && rvp.includes('Fired'), 'review: band, back to live, the shot');
  assert.strictEqual(count(rvp, /data-act="rnav"/g), 4, 'four steps in thumb reach');
  assert(rvp.includes('type="range" min="1" max="' + rv.full_count + '" value="' + rv.count + '"'), 'a slider over the whole series');
  assert(!rvp.includes('class="lanebar" aria-label="Lane actions"'), 'no lane actions while reviewing');
  const one = Object.assign({}, rv, {last_shot: Object.assign({}, rv.last_shot, {x_mm: -1.73, y_mm: 2.1, auth: 1, at: '2026-11-10T19:14:32Z'})});
  const rd = X.reviewDetail(one);
  assert(rd.includes('2.10 mm high, 1.73 mm left') && rd.includes('✓ signed'), 'where it went, signed');
  assert(X.reviewDetail(Object.assign({}, one, {last_shot: Object.assign({}, one.last_shot, {auth: 0})})).includes('not signed'));
  assert(!X.reviewDetail(Object.assign({}, one, {last_shot: Object.assign({}, one.last_shot, {auth: null})})).includes('signed<'), 'older lines: nothing said');
  // names escaped on the phone too
  [asFree, asMine, asOther].forEach(f => assert(!hostile.test(ph(f(bad))), 'phone escapes'));
  console.log('phone OK');
}

// corrections (real server output): results, score cards, the console's shot list
{
  const {shotSheet} = X;
  const ind = C.classes.flatMap(cl => cl.individuals), by = f => ind.find(e => e.family === f);
  const cole = by('Cole'), brown = by('Brown'), ames = by('Ames');
  assert(cole.dq && cole.place === null && cole.dq.text.includes('two match officials'));
  const rp = resultsPage(C);
  assert(/COLE Cy<\/td><td>Blue<\/td><td>1 · 8<\/td><td><\/td><td><\/td><td><b>DQ<\/b><\/td><td><\/td>/.test(rp), 'DQ in the total, no series, no place');
  assert(rp.includes('−2</span>') && rp.includes('<h3>Penalties</h3>') && rp.includes('CMP 7.22.1: Open rule violation'), 'penalty marked and explained');
  assert(!rp.includes('<i>J. Doe'), 'escaped');
  const card = scoreCards(C, String(ames.id));
  assert(card.includes('<sup>A</sup>') && card.includes('A added by the match director'), 'added shot marked');
  assert(/9\.5[^<]*<s>1\d\.\d<\/s>/.test(card), 'override: new value and the fired one struck through');
  assert(scoreCards(C, String(cole.id)).includes('DISQUALIFIED') && scoreCards(C, String(cole.id)).includes('&lt;i&gt;J. Doe'), 'DQ on the card, escaped');
  assert(scoreCards(C, String(brown.id)).includes('<sup>P</sup>') && scoreCards(C, String(brown.id)).includes('Penalties: −2 CMP 7.22.1'));
  // the shot list: an officer can review/protest only; a director sees the tools and can settle the open protest
  const L = D.laneShots, mcO = {status: {role: 'officer'}, shotp: {lane: 7, data: L}}, mcD = {status: {role: 'director'}, shotp: {lane: 7, data: L}};   // Brown: Lane 7
  const o = shotSheet(mcO), dsh = shotSheet(mcD);
  assert(o.includes('data-k="protest"') && !o.includes('data-k="override"') && !o.includes('mcvoid') && !o.includes('data-k="dq"'), 'officer: mark only');
  assert(dsh.includes('data-k="override"') && dsh.includes('data-k="crossfire"') && dsh.includes('data-k="dq"') && dsh.includes('data-k="settle"'), 'director: all tools, settle');
  const settle = shotSheet(Object.assign({}, mcD, {shotp: {lane: 7, data: L, form: {kind: 'settle', shot: L.shots.find(x => x.corrections.length).id, corr: L.shots.find(x => x.corrections.length).corrections[0].id, outcome: 'not_upheld'}}}));
  assert(settle.includes('2 points off this shot (ISSF 6.16.5.2 c)'), 'not upheld: the -2 suggested with the rule');
  const cf = shotSheet(Object.assign({}, mcD, {shotp: {lane: 7, data: L, form: {kind: 'crossfire', shot: L.shots[0].id}}}));
  assert(cf.includes('<option value="">unknown</option>') && cf.includes('Lane 6') && !cf.includes('<option value="7"'), 'crossfire: the other firing points or unknown');
  console.log('corrections OK');
}

// official results: the console panel and the results status
{
  const {officialPanel} = X;
  const prov = officialPanel({state: 'done', open_items: ['1 flagged shot not decided'], ended_ms: 0}, true);
  assert(prov.includes('Results: provisional') && prov.includes('1 flagged shot not decided') && prov.includes('data-a="post"') && !prov.includes('data-a="make"'), 'post first');
  const now = Date.now(), running = officialPanel({state: 'done', open_items: [], results_posted_ms: now, protest_until_ms: now + 5 * 60000, rb: {protest_time: 'CMP 3PAR 8.2: 10 minutes'}}, true);
  assert(running.includes('Protest time until') && running.includes('data-a="override"') && !running.includes('data-a="make"') && running.includes('CMP 3PAR 8.2'), 'during the protest time: only the override');
  const over = officialPanel({state: 'done', open_items: [], results_posted_ms: now - 20 * 60000, protest_until_ms: now - 60000}, true);
  assert(over.includes('The protest time is over') && /data-a="make">/.test(over), 'afterwards: make official');
  assert(/data-a="make" disabled/.test(officialPanel({state: 'done', open_items: ['x'], results_posted_ms: 1, protest_until_ms: 2}, true)), 'still open items: disabled');
  assert(officialPanel({state: 'done', id: 7, open_items: []}, false).includes('#/print/incidents/7'), 'the incident report is linked');
  assert(!officialPanel({state: 'done', open_items: []}, false).includes('mcofficial'), 'officers see the status only');
  const off = officialPanel({state: 'done', official_ms: 1, official_by: '<b>md</b>'}, true);
  assert(off.includes('Results: official') && off.includes('data-a="reopen"') && off.includes('&lt;b&gt;md'));
  assert(resultsPage(Object.assign({}, C, {official_ms: 1})).includes('Official results') && resultsPage(Object.assign({}, C, {official_ms: null})).includes('Provisional results'));
  assert(printResults(Object.assign({}, C, {official_ms: null})).includes('Provisional results'), 'the print-out says so too');
  console.log('official OK');
}

// decision guidance on the flagged shots
{
  const {mcConsole} = X;
  const f = {shot_id: 1, lane: 1, n: 2, stream: 'sighter', why: 'during setup', decision: null, miss: false, decimal: 9.1,
    guide: {rule: 'ISSF 6.11.1.1 h', text: 'A shot before START <x>', suggest: 'miss_first', todo: null, url: 'https://issf-sports.org/rules'}};
  const det = {state: 'running', clock: {label: 'Stage'}, lanes: [{device_id: 'd1', lane: 1, target: 'T'}], flags: [Object.assign({device_id: 'd1'}, f)], unplaced: []};
  const g = X.flagSheet({status: {role: 'director'}, detail: det, flagp: {shot: 1}});
  assert(g.includes('href="https://issf-sports.org/rules"') && g.includes('&lt;x&gt;') && /value="miss_first" data-flagpick="1"><span><b>[^<]+<\/b><span class="mut">What the rulebook suggests/.test(g), 'the rule, its text, the suggestion');
  det.flags[0].guide = {rule: 'NRA 14.5', text: 't', suggest: null, todo: 'Ignore this shot, then…', url: 'u'};
  const todo = X.flagSheet({status: {role: 'director'}, detail: det, flagp: {shot: 1}});
  assert(!todo.includes('What the rulebook suggests') && todo.includes('Ignore this shot'));
  console.log('guidance OK');
}

// a later relay (CMP 3PAR 7.18): the results say where the shooter started and finished; the move window offers the later relay
{
  const {moveSheet} = X;
  const one = JSON.parse(JSON.stringify(C)), e = one.classes[0].individuals[0];
  e.moved_from = {relay: 1, lane: 3}; e.relay = 2; e.lane = 1;
  assert(resultsPage(one).includes('1 · 3 → 2 · 1') && scoreCards(one, String(e.id)).includes('<dd>1 · 3, then 2 · 1</dd>'));
  const d = Object.assign({}, D.ready, {competition_id: 5, relay: 1, rb: {later_relay: 'CMP 3PAR 7.18, 7.18.3', later_relay_text: 'CMP 3PAR 7.18, 7.18.3: their shots so far stay'}});
  const comps = [{id: 5, relays: [{id: 1, relay: 1, state: 'running'}, {id: 9, relay: 2, state: 'ready'}, {id: 10, relay: 3, state: 'running'}]}];
  const base = {detail: d, targets: D.mtargets, comps: comps};
  const plain = moveSheet(Object.assign({}, base, {movep: {from: 'comp-2'}}));
  assert(plain.includes('Finish on a later relay (CMP 3PAR 7.18, 7.18.3)') && !plain.includes('data-mvrel'), 'the choice is offered');
  assert(moveSheet(Object.assign({}, base, {detail: Object.assign({}, d, {rb: {later_relay: null}}), movep: {from: 'comp-2'}})).includes('Finish on a later relay</button>'), 'other books: offered, no rule cited');
  const rel = moveSheet(Object.assign({}, base, {movep: {from: 'comp-2', mode: 'relay'}}));
  assert(rel.includes('<option value="">a new relay</option>') && rel.includes('value="9"') && !rel.includes('value="10"') && rel.includes('Send to the later relay') && rel.includes('CMP 3PAR 7.18, 7.18.3: their shots'), 'later relays that have not started, or a new one');
  assert(!moveSheet(Object.assign({}, base, {detail: Object.assign({}, d, {competition_id: null}), movep: {from: 'comp-2'}})).includes('CMP 7.18'), 'single matches: no relays');
  console.log('7.18 OK');
}

// phase E: did not register, disturbance, double load, too many in one step
{
  const {shotSheet} = X;
  const L = JSON.parse(JSON.stringify(D.laneShots));
  const sheet = (role, extra) => shotSheet({status: {role: role}, shotp: Object.assign({lane: L.lane, data: L}, extra || {})});
  const o = sheet('officer');
  assert(o.includes('data-k="not_registered"') && o.includes('data-k="disturbance"') && !o.includes('data-k="double_load"'), 'officer: did not register, disturbance; not double load');
  assert(sheet('director').includes('data-k="double_load"'));
  L.corrections = [{id: 70, lane: L.lane, shot_id: null, kind: 'not_registered', status: 'open', data: {at_ms: 0}, by: 'ro'},
                   {id: 71, lane: L.lane, shot_id: null, kind: 'not_registered', status: 'open', data: {at_ms: 1}, by: 'ro'}];
  const two = sheet('director');
  assert(two.includes('did not register either') && two.includes('data-act="mcmove" data-id="' + L.device_id + '"'), 'twice: Move offered right there');
  assert(two.includes('data-k="settle" data-corr="70"'), 'lane items can be settled');
  const st = sheet('director', {form: {kind: 'settle', corr: 70, outcome: 'found'}});
  assert(st.includes('value="found"') && st.includes('value="not_found"') && st.includes('data-fx="value"') && !st.includes('value="upheld"'), 'outcomes of a shot that did not register; a value when found');
  L.corrections = L.corrections.slice(0, 1);
  assert(!sheet('director').includes('did not register either'), 'once: no Move yet');
  const dl = sheet('director', {form: {kind: 'double_load', shot: L.shots[0].id}});
  assert(dl.includes('data-fx="other_shot"') && !dl.includes('<option value="' + L.shots[0].id + '"'), 'double load: the other shot, not itself');
  console.log('phase E OK');
}

// the range incident report page and its CSV
{
  const {incidentReport, incidentCsv, statusLine} = X;
  const r = {match_id: 3, name: '<b>N</b>', format_name: 'F', rulebook: 'CMP', rows: [{at_ms: 0, lane: 2, competitor: 'AMES', what: 'Penalty', detail: '-2 points; =cmd', rule: 'CMP 7.22.1', by: 'md'}]};
  const page = incidentReport(r);
  assert(page.includes('Range incident report') && page.includes('&lt;b&gt;N') && page.includes('CMP 7.22.1') && page.includes('Match director / Jury'));
  assert(incidentReport({error: 'Log in'}).includes('Log in') && incidentReport({match_id: 1, name: 'n', format_name: 'f', rulebook: 'ISSF', rows: []}).includes('Nothing to report'));
  const csv = incidentCsv(r);
  assert(csv.startsWith('\ufeffTime,') && csv.includes(',2,AMES,Penalty,-2 points; =cmd,') === false && csv.includes("'-2 points; =cmd"), 'a formula-like cell is kept as text');
  assert(statusLine({results_posted_ms: 1, protest_until_ms: Date.now() + 120000}).includes('protests until') && statusLine({}).includes('Provisional'));
  console.log('phase F OK');
}

// phase G: interruptions, malfunctions and late arrival on the console
{
  const {lateSheet} = X;
  const lanesUI = (d, mc, director) => d.lanes.map(l => X.laneCard(d, l, {}, director) + X.laneSheet({status: {role: director ? 'director' : 'officer'}, detail: d, lanep: l.device_id})).join('');   // what the console shows: each lane's card and sheet
  const rd = JSON.parse(JSON.stringify(D.ready)), l = rd.lanes.find(x => x.device_id !== 'comp-4');
  rd.state = 'running'; rd.clock.kind = 'record';
  const p = lanesUI(rd, {}, false);
  assert(p.includes('data-act="mclint" data-a="interrupt" data-id="' + l.device_id + '"') && p.includes('data-a="malfunction"'), 'interruption and malfunction per firing point');
  l.own = 'moving'; l.stop = 'interrupt'; l.own_remaining_ms = 300000;
  const q = lanesUI(rd, {}, false);
  assert(q.includes('<b>Interrupted</b> · 5:00 kept') && q.includes('data-a="interrupt_end" data-id="' + l.device_id + '">Interruption ended') && !q.includes('data-act="mclready" data-id="' + l.device_id + '"'));
  l.stop = 'malfunction';
  assert(lanesUI(rd, {}, false).includes('>Repaired<'), 'NRA disabled rifle: Repaired');
  const det = Object.assign({}, rd, {competition_id: 1});
  const ls = lateSheet({detail: det, latep: {people: [{id: 1, name: 'AMES', relay: 1}, {id: 2, name: '<b>BELL</b>', relay: null}]}, targets: D.mtargets});
  assert(ls.includes('&lt;b&gt;BELL') && !ls.includes('>AMES<') && ls.includes('ISSF 6.11.4'), 'only competitors on no relay');
  assert(lateSheet({detail: Object.assign({}, rd, {competition_id: null}), latep: {}, targets: D.mtargets}).includes('data-latename'), 'a single match: a name');
  console.log('phase G OK');
}

// finals: the competition panel, the console's standings and shoot-off, the results table
{
  const {finalsPanel, finalPanel, finalTable} = X;
  const comp = {competitors: [{class: 'Sporter'}, {class: 'Precision'}], relays: [{match_id: 4, relay: 1, state: 'done'}, {match_id: 5, relay: 2, state: 'running'}], finals: [],
    rb: {name: 'CMP Air Gun', title: 'CMP AG', book: 'CMP-AG'}, finals_allowed: [{kind: 'airgun', name: 'CMP Air Gun Final (CMP AG 10.2)', draw: true, elim: true, relay: false}]};
  const p = finalsPanel(comp, {targets: [{device_id: 't1', name: 'Lane 1', in_match: false}, {device_id: 't2', name: '<b>L2</b>', in_match: true}], fin: {}}, true);
  assert(p.includes('data-fintgt="t1"') && !p.includes('data-fintgt="t2"') && p.includes('value="Precision"') && /data-act="mcfinal" disabled/.test(p), 'free targets, classes; nothing picked yet');
  assert(!p.includes('mcfinalrelay') && p.includes('random draw') && !p.includes('data-v="standard"'), 'Air Gun rules: only its final; no relay finals; a draw');
  const none = finalsPanel(Object.assign({}, comp, {rb: {name: 'NRA'}, finals_allowed: []}), {targets: [], fin: {}}, true);
  assert(none.includes('No final of the NRA rules is built for this event') && !none.includes('mcfinkind'), 'nothing to offer: said so');
  const par = Object.assign({}, comp, {rb: {name: 'CMP 3PAR', book: 'CMP-3PAR'}, finals_allowed: [
    {kind: 'standard', name: 'CMP Standard Final (CMP 3PAR 10.4)', draw: false, elim: false, relay: true},
    {kind: 'sfz_3p', name: 'CMP Three-Position Start-from-Zero Final (CMP 3PAR 10.3)', draw: true, elim: true, relay: false}]});
  const p3 = finalsPanel(par, {targets: [], fin: {kind: 'sfz_3p'}}, true);
  assert(p3.includes('10 kneeling in 400 s') && p3.includes('data-v="sfz_3p" aria-pressed="true"') && !p3.includes('mcfinalrelay'), 'the 3P Start-from-Zero final: chosen, explained, no relay finals');
  const ps = finalsPanel(par, {targets: [{device_id: 't1', name: 'Lane 1', in_match: false}], fin: {kind: 'airgun'}}, true);
  assert(ps.includes('data-act="mcfinalrelay" data-id="4"') && !ps.includes('data-id="5"'), 'Standard: a final for a finished relay only');
  assert(!ps.includes('data-v="airgun"') && ps.includes('CMP Standard Final (CMP 3PAR 10.4)') && ps.includes('data-v="standard" aria-pressed="true"'), 'only what the server allows; an unknown choice falls back to the first');
  assert(!finalsPanel(comp, {targets: []}, false).includes('mcfinal'), 'officers see the list only');
  const f = {name: 'L - final', shoot_off_needed: [[1, 2]], rows: [
    {place: 1, tied: true, pos: 'A', name: '<i>AMES</i>', qual: 208.4, final: 104.1, shots: 10, total: 312.5, shoot_off: [], dq: null, counts: true},
    {place: 1, tied: true, pos: 'B', name: 'BELL', qual: 208.4, final: 104.1, shots: 10, total: 312.5, shoot_off: [], dq: null, counts: true},
    {place: null, tied: false, pos: 'C', name: 'COLE', qual: 200, final: 0, shots: 0, total: 200, shoot_off: [], dq: {rule: 'x'}, counts: true},
    {place: 4, tied: false, pos: 'D', name: 'DUNN', qual: 150, final: 90, shots: 10, total: 240, shoot_off: [], dq: null, counts: false}]};
  const t = finalTable(f, false);
  assert(t.includes('1=') && t.includes('&lt;i&gt;AMES') && t.includes('<b>DQ</b>') && t.includes('For information') && t.indexOf('DUNN') > t.indexOf('For information'));
  Object.assign(f, {so_s: 50, so_rule: 'CMP 3PAR 10.2.9 n', tie_places: 3});
  const cp = finalPanel({final: f}, true);
  assert(cp.includes('Tied for a medal place: a one-shot shoot-off, 50 seconds (CMP 3PAR 10.2.9 n)'), 'the final\'s own rule');
  assert(finalPanel({final: Object.assign({}, f, {so_s: 75, so_rule: 'NRA 7.1.2 q', tie_places: 8})}, true).includes('Tied for a place: a one-shot shoot-off, 75 seconds (NRA 7.1.2 q)'), 'NRA: any place, 75 s');
  assert(cp.includes('data-act="mcshootoff" data-lanes="1,2"') && !finalPanel({final: f}, false).includes('mcshootoff'), 'the director starts the shoot-off');
  assert(finalPanel({final: null}, true) === '');
  assert(finalPanel({id: 12, final: f}, false).includes('href="#/tv/board?m=12"'), 'the TV board for this final');
  console.log('finals OK');
}

// the Air Gun Final's standings and the redraw
{
  const {finalTable, finalPanel} = X;
  const f = {name: 'L - final', kind: 'airgun', elim: true, draw: true, state: 'running', shoot_off_needed: [], rows: [
    {place: 1, out: null, pos: 'B', name: 'BELL', qual: 210, final: 215.3, shots: 22, total: 215.3, shoot_off: [], dq: null},
    {place: 3, out: 3, pos: 'A', name: '<i>AMES</i>', qual: 212, final: 210.1, shots: 22, total: 210.1, shoot_off: [10.1], dq: null}]};
  const t = finalTable(f, false);
  assert(t.includes('(so far)') && t.includes('&lt;i&gt;AMES') && t.includes('<th>Shoot-off</th>') && !t.includes('<th>Total</th>'), 'final only, provisional places marked');
  assert(finalPanel({final: f, state: 'ready'}, true).includes('data-act="mcredraw"') && !finalPanel({final: f, state: 'running'}, true).includes('mcredraw'));
  assert(!finalPanel({final: Object.assign({}, f, {draw: false}), state: 'ready'}, true).includes('mcredraw'), 'no draw, no redraw');
  const issfT = finalTable(Object.assign({}, f, {kind: 'issf'}), false);
  assert(issfT.includes('(so far)') && !issfT.includes('<th>Total</th>'), 'any elimination final: the final alone');
  const old = finalTable(Object.assign({}, f, {elim: undefined}), false);
  assert(old.includes('(so far)'), 'a saved copy from before (no elim field): the Air Gun Final still reads right');
  console.log('air gun final OK');
}

// rulebooks: local copies on the server, the publishers' pages; a match links its own book
{
  const {mcRulebooks, bookLink, bookFile} = X;
  const R = D.rulebooks, base = {status: {user: 'md', role: 'director'}, rulebooks: R};
  const pg = mcRulebooks(base);
  assert(R.docs.length === 6 && pg.includes('NRA Smallbore Rifle Rules') && pg.includes('USA Shooting Rules') && pg.includes('ISSF Rule Book 2026'), 'every document, USA Shooting listed separately');
  assert(pg.includes('href="/api/v1/rulebooks/cmp-ag-2026.pdf"') && !pg.includes('/api/v1/rulebooks/issf-2026.pdf'), 'Open only for stored copies');
  assert.strictEqual(count(pg, /<b>Open<\/b>/g), 1, 'one stored copy, one Open');
  assert(pg.includes('A different file than the edition FeT Monitor follows') && pg.includes('uploaded by &lt;b&gt;md&lt;/b&gt;'), 'a different file is marked; who stored it, escaped');
  assert(pg.includes('cannot reach &lt;b&gt;competitions.nra.org') && pg.includes('Not stored'), 'the last download error');
  assert(pg.includes('href="https://thecmp.org/competitions/cmp-competitions-rulebooks/"') && pg.includes('Where the publishers keep their rulebooks'), 'the repositories');
  assert(pg.includes('data-act="mcrbdl" data-id="nra-par-2025"') && pg.includes('data-act="mcrbup"'), 'directors download or upload');
  const ro = mcRulebooks(Object.assign({}, base, {status: {user: 'ro', role: 'officer'}}));
  assert(!ro.includes('mcrbdl') && !ro.includes('mcrbup') && ro.includes('cmp-ag-2026.pdf'), 'range officers read only');
  const ag = {doc: 'cmp-ag-2026', name: 'CMP Air Gun', url: 'https://thecmp.org/competitions/cmp-competitions-rulebooks/'};
  assert(bookLink(base, ag).includes('href="/api/v1/rulebooks/cmp-ag-2026.pdf"') && !bookLink(base, ag).includes('not stored'), 'stored: the local copy');
  const nra = {doc: 'nra-par-2025', name: 'NRA', url: 'https://competitions.nra.org/competition-resources/rule-books/'};
  assert(bookLink(base, nra).includes('href="https://competitions.nra.org/') && bookLink(base, nra).includes('not stored here'), 'not stored: the publisher, marked');
  assert.strictEqual(bookLink(base, {doc: null, name: 'No rulebook'}), '', 'no rulebook: no link');
  const det = {state: 'running', clock: {label: 'S'}, rb: ag, lanes: [{device_id: 'd1', lane: 1, target: 'T'}], unplaced: [],
    flags: [{shot_id: 1, device_id: 'd1', lane: 1, n: 1, stream: 'scored', why: 'w', miss: false, decimal: 9, decision: null, guide: {rule: 'CMP AG 7.11.8', text: 't', suggest: null, todo: null, url: ag.url}}]};
  assert(X.flagSheet(Object.assign({}, base, {detail: det, flagp: {shot: 1}})).includes('href="/api/v1/rulebooks/cmp-ag-2026.pdf"') &&
    X.flagSheet({status: {role: 'director'}, detail: det, flagp: {shot: 1}}).includes('href="' + ag.url + '"'), 'guidance opens the local copy, else the publisher');
  console.log('rulebooks OK');
}

// the finals TV board: live places, last shots, eliminations, medals, shoot-offs, the next decision
{
  const {tvFinalBoard, tvBoard, ORD} = X;
  assert.deepStrictEqual([1, 2, 3, 4, 11, 12, 13, 21, 22].map(ORD), ['1st', '2nd', '3rd', '4th', '11th', '12th', '13th', '21st', '22nd']);
  const row = (o) => Object.assign({place: null, tied: false, pos: 'A', name: 'X', lane: 1, qual: 200.0, final: 100.0, total: 100.0, shots: 14, shoot_off: [], dq: null, out: null, last: 10.4}, o);
  const b = {id: 9, name: 'League - final', format_name: 'ISSF 10m Air Rifle Final', state: 'running', clock: {label: 'Shoot-off 1', remaining_ms: 40000, phase: 40},
    final: {title: 'ISSF 10m Air Rifle Final (ISSF 6.17.2)', elim: true, shots_done: 22, shots_total: 24, now: 'Shoot-off 1', shoot_off: [2, 3],
      next_out: {after: 22, places: [3]}, rows: [row({place: 1, name: '<b>AMES</b>', lane: 1, last: 10.9}), row({place: 2, name: 'BELL', lane: 2, shoot_off: [10.1]}),
        row({place: 3, name: 'COLE', lane: 3, shoot_off: [10.1]}), row({place: 4, name: 'DUNN', lane: 4, out: 4, last: 9.8})]}};
  const t = tvBoard([b], []);
  assert(t === tvFinalBoard(b), 'a final gets the finals board');
  assert(t.includes('Shot 22 of 24 fired') && t.includes('3rd place is decided after shot 22') && t.includes('Shoot-off: BELL and COLE'), t);
  assert(t.includes('&lt;b&gt;AMES') && t.includes('<td class="ser num last">10.9</td>') && count(t, /SHOOT-OFF<\/span>/g) === 2, 'names escaped; last shots; shoot-off marked');
  assert(t.includes('class="out"') && t.includes('Out, 4th') && !t.includes('class="medal'), 'eliminated 4th: muted; no medals before they are decided');
  assert(/<tr class=" so low">[\s\S]*?COLE[\s\S]*?Lowest: out after shot 22 if still lowest/.test(t) && count(t, / low"/g) === 1, 'the lowest still in, and when they go out');
  assert(!tvFinalBoard(Object.assign({}, b, {state: 'done'})).includes('Lowest:'), 'over: nobody is lowest');
  const medal = tvFinalBoard(Object.assign({}, b, {final: Object.assign({}, b.final, {shoot_off: null, next_out: {after: 24, places: [2]},
    rows: [row({place: 1, name: 'P1', lane: 1}), row({place: 2, name: 'P2', lane: 2}), row({place: 3, name: 'P3', lane: 3, out: 3})]})}));
  assert(/<tr class=" low">[\s\S]*?P2/.test(medal) && !/ low">[\s\S]{0,200}P3/.test(medal), 'a medal place already decided is not the lowest still in');
  const done = tvFinalBoard(Object.assign({}, b, {state: 'done', final: Object.assign({}, b.final, {shoot_off: null, next_out: null, shots_done: 24,
    rows: [row({place: 1, out: 1}), row({place: 2, out: 2, lane: 2}), row({place: 3, out: 3, lane: 3}), row({place: 4, out: 4, lane: 4})]})}));
  assert(done.includes('class="medal m1"') && done.includes('class="medal m3"') && !done.includes('class="out"') && done.includes('Shot 24 of 24'), 'medals at the end');
  const nra = tvFinalBoard(Object.assign({}, b, {final: {title: 'NRA Final (NRA 7.1.2)', elim: false, shots_done: 4, shots_total: 10, next_out: null, shoot_off: null,
    rows: [row({place: 1, total: 300.4, qual: 196, final: 104.4}), row({place: 1, tied: true, lane: 2, total: 300.4})]}}));
  assert(nra.includes('<th class="ser">Qualification</th>') && nra.includes('300.4') && nra.includes('added to the qualification') && !nra.includes('medal'), 'added finals: totals; no medal while running');
  { // each finalist's single shots (user 2026-11-12): a row under each finalist, the newest bright while it runs
    const one = v => ({v, n: 1, of: 1}), S = (v, n) => ({v, n, of: 5});
    const sb = Object.assign({}, b, {final: Object.assign({}, b.final, {rows: [row({place: 1, name: 'AMES', lane: 1, series: [S(52.1, 5), S(51.0, 5), one(9.2), one(10.9)], last: 10.9}),
      row({place: 2, name: 'DUNN', lane: 4, out: 4, series: [S(50.3, 5), S(30.0, 3)]}), row({place: 3, name: 'COLE', lane: 3})]})});
    const h = tvFinalBoard(sb);
    assert(h.includes('<th class="fshots">Shots</th>') && count(h, /<td class="fshots">/g) === 3 && !h.includes('<tr class="fshots'), 'a Shots column on each finalist\'s own row');
    assert(/AMES[\s\S]*?<td class="fshots"><span class="ser5" title="5 of 5 shots">52.1<\/span><span class="ser5" title="5 of 5 shots">51.0<\/span><span class="lowsh">9.2<\/span><span class="new">10.9<\/span><\/td>/.test(h),
      'series as totals, then each single shot; the newest bright, a low single dimmed');
    const dunn = h.split('DUNN')[1].split('</tr>')[0];
    assert(dunn.includes('<span class="ser5 part" title="3 of 5 shots">30.0</span>') && !/class="[^"]*new/.test(dunn), 'a series being fired is marked; an eliminated finalist: nothing bright');
    assert(!tvFinalBoard(b).includes('fshots'), 'no shots yet: no column');
    assert(!/class="[^"]*new/.test(tvFinalBoard(Object.assign({}, sb, {state: 'done'}))), 'over: no newest');
  }
  console.log('final board OK');
}

// Range Control: the Pi itself (System page)
{
  const {systemPanel} = X;
  const v = {helper_installed: true, busy: false, clock_ms: Date.now() - 3600000, zones: ['UTC', 'Europe/Berlin'], networks: [{ssid: '<b>Club</b>', signal: 70, secure: true}],
    status: {state: 'failed', action: 'network', message: 'could not join <i>Club</i>: wrong WiFi password; nothing changed', time: Date.now()},
    facts: {hostname: 'range', timezone: 'Europe/Berlin', ntp: false, ssh: false, connections: [{name: 'fet-wifi', ssid: 'Club <5>', type: 'wifi', lease: {ip: '192.168.1.20', gateway: '192.168.1.1'}},
      {name: 'fet-range', ssid: 'FeTMonitor-Range', type: 'wifi', own: true, lease: null}, {name: 'Wired connection 1', type: 'cable', lease: null}]}};
  const h = systemPanel(v, {sysf: {network: {mode: 'wifi'}}});
  assert(h.includes('Not done: could not join &lt;i&gt;Club') && h.includes('<option selected>Europe/Berlin</option>'), 'status escaped; current time zone chosen');
  assert(h.includes('differs from this device') && h.includes('data-a="clock"'), 'clock an hour off and no internet time: offer this device');
  assert(h.includes('192.168.1.20') && h.includes('Own range network') && h.includes('&lt;b&gt;Club'), 'connections listed; WiFi names escaped');
  assert(h.includes('WiFi <b>Club &lt;5&gt;</b>: <b>192.168.1.20</b>') && !h.includes('<b>fet-wifi</b>'), 'the WiFi network\'s own name, not NetworkManager\'s');
  assert(h.includes('Own range network <b>FeTMonitor-Range</b>') && h.includes('<br>Cable</dd>'), 'the range network by its name; a cable by itself');
  assert(['This Pi', 'Network', 'Name and time', 'Access', 'Software', 'Power'].every(x => h.includes('<h3>' + x + '</h3>')), 'one section per job');
  assert(h.indexOf('<dl class="facts">') < h.indexOf('<h3>Network</h3>'), 'the facts first, at a glance');
  assert(h.includes('http://range.local/ ') && !h.includes('range.local:8080'), 'the .local name for phones and laptops (port 80)');
  assert(h.includes('SSH is <b>off</b>') && h.includes('data-on="1"'), 'SSH: the switch turns it on');
  assert(!/data-act="rcsys"[^>]*disabled/.test(h) && h.includes('id="sy_psk"'), 'ready: buttons enabled; WiFi password field');
  const busy = systemPanel(Object.assign({}, v, {busy: true, facts: Object.assign({}, v.facts, {ntp: true})}), {sysf: {network: {mode: 'own'}}});
  assert(!/data-a="restart" disabled/.test(busy) && busy.includes('Working on the last change') && busy.includes('id="sy_ossid"') && !busy.includes('data-a="clock"') && busy.includes('from the internet'), 'busy: said so (not disabled: a focused field would keep it stuck); own network fields; internet time: no clock button');
  const none = systemPanel(Object.assign({}, v, {helper_installed: false}), {});
  assert(none.includes('System service is not installed') && /data-a="hostname" disabled/.test(none), 'old install: said so, nothing to press');
  const fixed = systemPanel(v, {sysf: {network: {mode: 'cable', fixed: true}}});
  assert(fixed.includes('id="sy_ip"') && fixed.includes('id="sy_gw"') && !fixed.includes('id="sy_psk"'), 'cable with a fixed address');
  assert.strictEqual(systemPanel(null, {}), '');
  const {osPart} = X;
  assert(osPart({}, '').includes('Not updated on this Pi yet') && !osPart({}, '').includes('class="bad"'), 'never updated: a note');
  const o = osPart({last_ok_ms: Date.now() - 31 * 86400000, age_days: 31, old: true, reboot_required: true, result: 'failed', message: 'no internet: <x>'}, '');
  assert(o.includes('31 days ago') && o.includes('Not updated for 31 days') && o.includes('Restart needed') && o.includes('Last attempt: no internet: &lt;x&gt;'), 'old, restart needed, failed attempt');
  const t = osPart({last_ok_ms: Date.now(), age_days: 0, old: false, result: 'skipped', message: 'skipped tonight: a match is running'}, '');
  assert(t.includes('(today)') && t.includes('class="mut">Last attempt: skipped tonight') && !t.includes('Restart needed'), 'today; a skipped night is not an error');
  assert(osPart({}, ' disabled').includes('data-a="os_update" disabled'), 'no helper: disabled');
  const typed = systemPanel(v, {sysf: {network: {mode: 'wifi'}, vals: {sy_ssid: '<b>Club</b>', sy_psk: 'a"b', sy_host: 'new-name', sy_tz: 'UTC'}}});
  assert(typed.includes('value="a&quot;b"') && typed.includes('value="new-name"') && typed.includes('<option selected>UTC</option>') && typed.includes('<option selected>&lt;b&gt;Club'),
    'typed values come back after a redraw (escaped)');
  console.log('system OK');
}

// Range Control: the flash station
{
  const {flashPanel} = X;
  const port = {port: '/dev/ttyUSB0', adapter: 'CH340', product: 'USB Serial', hint: 'adapter'};
  const f = {ports: [port, {port: '/dev/ttyACM0', adapter: '', product: 'Arduino Mega 2560', hint: 'arduino'}],
    probes: {'/dev/ttyUSB0': {label: 'ESP-01 (1 MB flash), not FeT Bridge (first install)', first_install: true, same: false, offer: {sha256: 'ab', version: '0.2.2'}},
             '/dev/ttyACM0': {label: 'Arduino Mega 2560', offer: null, why_not: 'not offered <yet>'}},
    job: null, backups: [{name: '84f3eb123456-20261028-120000.bin', size: 1048576}]};
  const h = flashPanel(f, {});
  assert(h.includes('data-act="rcflashgo" data-port="/dev/ttyUSB0" data-sha="ab"') && h.includes('Install FeT Bridge 0.2.2') && h.includes('original firmware is saved first'), 'first install offered');
  assert(h.includes('not offered &lt;yet&gt;') && count(h, /rcflashgo/g) === 1, 'the Mega: identified, nothing to install');
  assert(h.includes('data-name="84f3eb123456-20261028-120000.bin"') && h.includes('1024 KB'), 'saved originals listed');
  const run = flashPanel(Object.assign({}, f, {job: {state: 'running', port: '/dev/ttyUSB0', version: '0.2.2', step: 'writing', percent: 60}}), {});
  assert(run.includes('writing · <span class="num">60 %</span>') && run.includes('width:60%') && /rcflashgo[^>]*disabled/.test(run) && /rcflashid[^>]*disabled/.test(run), 'while flashing: progress; nothing else starts');
  const fail = flashPanel(Object.assign({}, f, {job: {state: 'failed', port: '/dev/ttyUSB0', version: '0.2.2', message: 'a different device is plugged in now'}}), {flashMsg: 'x'});
  assert(fail.includes('class="flashjob failed"') && fail.includes('>Failed · ') && fail.includes('a different device'), 'a failure shows');
  const nothing = flashPanel({ports: [], probes: {}, job: null, backups: []}, {});
  assert(nothing.includes('Nothing is plugged in') && !nothing.includes('id="fs_ssid"') && !nothing.includes('All saved'), 'nothing plugged in: what to plug in, no form, no list');
  assert.strictEqual(flashPanel(null, {}), '');
  // settings: Configure needs a WiFi name; Install also configures when the image is 0.3.0 or newer
  const {flashSettings, verAtLeast} = X;
  assert(verAtLeast('0.3.0', '0.3.0') && verAtLeast('0.10.0', '0.3.0') && !verAtLeast('0.2.9', '0.3.0') && !verAtLeast('', '0.3.0'), 'versions compare as numbers');
  const f3 = Object.assign({}, f, {server_host: '192.168.1.20', probes: Object.assign({}, f.probes, {'/dev/ttyUSB0': Object.assign({}, f.probes['/dev/ttyUSB0'], {device: 'esp8266', offer: {sha256: 'cd', version: '0.3.0'}, advice: '1 MB module: <x>'})})});
  const empty = flashPanel(f3, {});
  assert(!/rcflashcfg[^>]*disabled/.test(empty) && empty.includes('and configure it, if the WiFi settings') && empty.includes('value="192.168.1.20"'),
    'buttons do not depend on typed values (no redraw while typing); the Pi address filled in');
  assert(empty.includes('1 MB module: &lt;x&gt;'), 'the 4 MB advice shows');
  assert(count(empty, /rcflashcfg/g) === 1, 'no Configure for the Arduino');
  assert(empty.includes('auto-reset programmer') && empty.includes('PROG/UART switch'), 'both programmer kinds explained');
  const rcf = {flashf: {fs_ssid: ' club ', fs_pass: ' pw with spaces ', fs_name: 'Lane-3', fs_host: '10.42.0.1'}};
  const filled = flashPanel(f3, rcf);
  assert(filled.includes('value="10.42.0.1"') && filled.includes('value=" pw with spaces "'), 'typed values kept');
  assert.deepStrictEqual(flashSettings(rcf, f3), {ssid: 'club', pass: ' pw with spaces ', name: 'Lane-3', host: '10.42.0.1', ip: '', gw: ''});
  assert.strictEqual(flashSettings({flashf: {fs_ssid: 'x'}}, f3).host, '192.168.1.20', 'the address the page reached the Pi on');
  assert.strictEqual(flashSettings({}, f3), null);
  assert(!flashPanel(f, rcf).includes('and configure'), 'a 0.2.2 image takes no settings');
  assert(/rcflashcfg[^>]*disabled/.test(flashPanel(Object.assign({}, f3, {job: {state: 'running', port: 'x'}}), rcf)), 'one job at a time');
  const cfg = flashPanel(Object.assign({}, f3, {job: {state: 'running', kind: 'configure', what: 'Settings', port: '/dev/ttyUSB0', step: 'waiting for FeT Bridge to start', percent: 0}}), rcf);
  assert(cfg.includes('<b>Settings</b><span>waiting for FeT Bridge to start</span>') && !cfg.includes('width:0%'), 'configuring: a step, no progress bar');
  // the Arduino Mega: install, new key, put back; FeT target firmware images
  const megaPortRow = {port: '/dev/ttyACM0', adapter: '', product: 'Arduino Mega 2560', hint: 'arduino', serial: 'ABC'};
  const fm = {ports: [megaPortRow], job: null, server_host: '1.2.3.4',
    probes: {'/dev/ttyACM0': {device: 'mega', label: 'Arduino Mega 2560, freETarget 4.3.1', first_install: true, same: false, can_key: false,
                              offer: {sha256: 'ee', version: '0.1.0'}}},
    backups: [{name: 'mega-ABC-20261031-120000.hex', size: 70000}, {name: 'mega-ABC-20261031-120000.eep', size: 9000},
              {name: 'mega-XYZ-20261030-110000.hex', size: 70000}]};
  const mh = flashPanel(fm, {timages: [{version: '0.1.0', size: 24748, sha256: 'ee'.repeat(32)}]});
  assert(mh.includes('data-act="rcmegago" data-port="/dev/ttyACM0" data-sha="ee"') && mh.includes('Install FeT target 0.1.0'), 'Mega: install offered');
  assert(mh.includes('EEPROM: the calibration') && !mh.includes('rcmegakey'), 'first install explained; no key button for upstream firmware');
  assert(count(mh, /data-act="rcmegarestore"/g) === 1 && mh.includes('data-name="mega-ABC-20261031-120000"'), 'put back: its own (by USB serial), and only where program AND settings were saved');
  assert(!mh.includes('id="fs_ssid"'), 'a Mega alone: no WiFi form');
  assert(mh.includes('All saved original firmware (3)') && mh.includes('mega-XYZ-20261030-110000.hex'), 'every saved original, folded away');
  assert(!mh.includes('rcflashgo') && !mh.includes('rcflashcfg'), 'no ESP buttons on a Mega');
  assert(!mh.includes('data-act="rcmegapick"'), 'images are on the Firmware tab');
  const {targetImages} = X;
  assert(targetImages({timages: [{version: '0.1.0', size: 24748, sha256: 'ee'.repeat(32)}]}).includes('24 KB') && targetImages({}).includes('None on this Pi yet') &&
    targetImages({}).includes('data-act="rcmegapick"'), 'Mega images listed, upload offered');
  fm.probes['/dev/ttyACM0'] = Object.assign({}, fm.probes['/dev/ttyACM0'], {first_install: false, same: true, can_key: true, label: 'Arduino Mega 2560, FeT target 0.1.0 (key ab12cd34)'});
  const mk = flashPanel(fm, {});
  assert(mk.includes('Reinstall FeT target') && mk.includes('data-act="rcmegakey"'), 'ours: reinstall and a new key');
  assert(/rcmegago[^>]*disabled/.test(flashPanel(Object.assign({}, fm, {job: {state: 'running', port: 'x', what: 'y', step: 'z', percent: 1}}), {})), 'one job at a time');
  // the ESP32 board: a first install may skip the 8 MB backup (a batch of identical boards), only when asked
  const e32 = {ports: [{port: '/dev/ttyUSB0', adapter: 'FTDI', product: 'FT231X USB UART', hint: 'esp'}], job: null, server_host: '1.2.3.4',
    probes: {'/dev/ttyUSB0': {device: 'esp32', label: 'ESP32-S3 board (8 MB flash), not FeT target firmware (first install)', first_install: true,
                              same: false, mac: '7c:df:a1:00:11:22', offer: {sha256: 'cc', version: '0.3.1'}}}, backups: []};
  const eh = flashPanel(e32, {});
  assert(eh.includes('data-act="rce32nobk"') && !/rce32nobk"[^>]*checked/.test(eh), 'first install: skip the backup offered, not ticked');
  assert(/rce32nobk"[^>]*checked/.test(flashPanel(e32, {e32NoBackup: true})), 'ticked stays ticked across redraws');
  e32.probes['/dev/ttyUSB0'] = Object.assign({}, e32.probes['/dev/ttyUSB0'], {first_install: false, same: true, running: '0.3.1'});
  assert(!flashPanel(e32, {}).includes('rce32nobk'), 'a reinstall saves nothing anyway: no choice shown');
  console.log('flash OK');
}

// target faces (fetcore/faces.py views, as the server sends them)
{
  const {faceOf, AR10, zoomBar, fullHalf, lowestRing, faceWarning} = X;
  const FC = id => D.faces.find(f => f.id === id);
  const ar = FC('issf-ar10');
  assert.deepStrictEqual(ar.rings.map(r => r.dia_mm), AR10.rings.map(r => r.dia_mm), 'the built-in air rifle face is the server\'s');
  assert.strictEqual(faceOf(null), AR10, 'no face (shots from before faces): air rifle');
  assert.strictEqual(fullHalf(AR10), 26, 'the air rifle view is as before');
  const r50 = FC('issf-r50'), svg = faceSvg([sh(5.3, 0, 99)], {face: r50});
  assert(svg.includes('viewBox="-87.6 -87.6 175.2 175.2"') && svg.includes('Target face: 50 m Rifle'), 'the whole 50 m face: 77.2 + 1.3 rings of 8 mm');
  assert(svg.includes('<circle r="56.2" fill="#111"/>') && svg.includes('<circle r="2.5" fill="none"'), 'its black (112.4 mm) and the 5 mm inner ten');
  const pm = svg.match(/class="pellet latest"[^>]* r="([\d.]+)"[^>]*stroke-width="([\d.]+)"/);
  assert(pm && Math.abs(+pm[1] + pm[2] / 2 - 2.8) < 1e-3, 'the pellet\'s outer edge: a .22 (5.6 mm), not 4.5');
  const am = faceSvg([sh(1, 0, 1)], {}).match(/class="pellet latest"[^>]* r="([\d.]+)"[^>]*stroke-width="([\d.]+)"/);
  assert(am && Math.abs(+am[1] + am[2] / 2 - 2.25) < 1e-3, 'air rifle: a 4.5 mm pellet, as before');
  assert.strictEqual(count(svg, /<text[^>]*>[1-8]<\/text>/g), 32, 'ring values 1 to 8, four times each');
  const a17 = FC('nra-a17');
  assert.strictEqual(lowestRing(a17), 5);
  assert(!zoomBar('auto', a17).includes('data-z="4"') && zoomBar('auto', a17).includes('data-z="5"') && zoomBar('auto', ar).includes('data-z="1"'), 'zoom: the rings the face has');
  assert.strictEqual(halfFor('3', [], 2.8, undefined, a17), fullHalf(a17), 'no 3 ring on the A-17: the whole face');
  assert.strictEqual(autoRing([sh(30, 0)], 2.8, undefined, a17), 0, 'outside the A-17\'s 5 ring: the whole face');
  const wd = {state: 'running', face: r50, lanes: [{target: 'Lane <1>', installed_face: 'issf-ar10'}, {target: 'Lane 2', installed_face: 'issf-r50'}]};
  S.faces = D.faces;
  const w = faceWarning(wd);
  assert(w.includes('Lane &lt;1&gt; (has 10 m Air Rifle (ISSF))') && !w.includes('Lane 2') && w.includes('Set face'), 'the lanes whose mask must be swapped');
  assert.strictEqual(faceWarning(Object.assign({}, wd, {lanes: [wd.lanes[1]]})), '');
  assert.strictEqual(faceWarning(Object.assign({}, wd, {state: 'done'})), '');
  const rcT = rangeView(state({rc: {status: {password_set: true, logged_in: true}, data: {targets: [Object.assign({}, rcData.targets[0], {installed_face: 'nra-a23'})], banned: []}}}));
  const tsh = X.targetSettingsSheet(Object.assign({}, rcData.targets[0], {installed_face: 'nra-a23'}), {targets: []}, {});
  assert(/<option value="nra-a23" selected>50 yd conventional \(NRA A-23\)/.test(tsh) && tsh.includes('id="tsface"') && tsh.includes('data-act="rcface" data-id="'), 'Range Control: each target\'s face in its sheet, Set');
  assert(rcT.includes('id="rcfacepick"') && rcT.includes('data-act="rcface"'), 'and for several at once');
  const ed = matchView(Object.assign(MCS({view: 'format', fdraft: {name: 'S', scoring: 'integer', face: 'nra-a17', phases: []}}), {mcTab: 'formats'}));
  assert(ed.includes('<option value="nra-a17" selected>'), 'the format editor: its face');
  const nm = matchView(Object.assign(MCS({view: 'new', formats: [{id: 'f1', name: 'Smallbore', face: 'issf-r50', phases: [], book_name: 'X'}],
    targets: [{device_id: 'a', name: 'A', online: true, installed_face: 'issf-ar10'}, {device_id: 'b', name: 'B', online: true, installed_face: 'issf-r50'}],
    draft: {format_id: 'f1', lanes: {a: {on: true}, b: {on: true}}}}), {mcTab: 'singles'}));
  assert(nm.includes('Target face: <b>50 m Rifle') && count(nm, /swap its mask and faceplate/g) === 1, 'new match: the face, and which chosen target needs a swap');
  {                                                           // whole rings on NRA conventional faces
    const v0 = D.targets.find(t => t.view.bull_shots.length).view, va = Object.assign({}, v0, {face: a17}), vr = Object.assign({}, v0, {face: ar});
    assert(!shotsTable(va).includes('<th>Int</th>') && shotsTable(vr).includes('<th>Int</th>'), 'one score column on a whole-ring face');
    assert(!lastPanel(va).includes('<th>Decimal</th>') && lastPanel(va).includes('<th>Score</th>') && lastPanel(vr).includes('<th>Decimal</th>'));
    const s0 = v0.bull_shots.find(x => !x.miss);
    assert(strip(va).includes('>' + s0.ring + '</span>') && !strip(va).includes('>' + s0.decimal.toFixed(1) + '</span>'), 'the strip: rings');
    assert(v0.groups.length && X.groupsRow(va).includes('<b>' + v0.groups[0].integer + '</b>') && X.groupsRow(vr).includes('<b>' + dec(v0.groups[0].decimal) + '</b>'),
      'groups: whole rings on the A-17, decimals on air rifle');
  }
  delete S.faces;
  console.log('faces OK');
}

// Range Control: settings of targets that run FeT target firmware
{
  const {targetSettingsChanges, TARGET_SETTINGS} = X;
  const TS1 = t => X.targetSettingsSheet(t, {targets: [t]}, {});
  assert(TS1({device_id: 'a', name: 'A'}).includes('appear here once the target runs FeT target firmware') && TS1({device_id: 'a', name: 'A'}).includes('FeT Bridge 0.4.0'), 'no FeT target firmware: says why');
  assert(TS1({device_id: 'a', name: 'Lane <1>', bridge_fw: '0.2.0'}).includes('this one has 0.2.0, update it under Firmware') && !TS1({device_id: 'b', name: 'B', bridge_fw: '0.4.0'}).includes('this one has'),
    'a bridge too old for it: named');
  assert(!TS1({device_id: 'e', name: 'Esp', bridge_fw: 'esp32/0.1.0'}).includes('this one has'), 'an ESP32 target is not an old FeT Bridge');
  const {esp32Update, esp32Images} = X;
  const e32 = v => ({device_id: 'e1', name: 'E', fet_target: {esp32: true, version: v, key_fp: 'ab12cd34'}});
  const imgs = {e32images: [{version: '0.1.1', size: 1116016, sha256: 'a'.repeat(64)}, {version: '0.2.0', size: 1116016, sha256: 'b'.repeat(64)}]};
  assert(esp32Update(e32('0.1.1'), imgs).includes('Update to 0.2.0'), 'offers the newest image here');
  assert(esp32Update(e32('0.2.0'), imgs).includes('the newest on this Pi') && !esp32Update(e32('0.2.0'), imgs).includes('rctupd'), 'nothing newer');
  assert(esp32Update(e32('0.3.0'), imgs).includes('Go back to 0.2.0'), 'an older image is offered as going back');
  assert(esp32Update(e32('0.1.1'), {}).includes('no ESP32 firmware on this Pi'));
  assert(esp32Update({device_id: 'm', fet_target: {esp32: false, version: '0.1.2'}}, imgs) === '', 'Mega targets update by USB');
  assert(esp32Update(Object.assign(e32('0.1.1'), {fet_target: {esp32: true, version: '0.1.1', key_fp: null}}), imgs).includes(' disabled'), 'no key: no update');
  assert(esp32Images(imgs).includes('0.2.0') && esp32Images({}).includes('None on this Pi yet'));
  const t = {device_id: 'fet-1', name: 'Lane <1>', fet_target: {key_fp: 'ab12cd34', boot: 4, settings_id: '1234abcd',
    settings: {led_pct: 50, wait_ms: 2}, commands: [{verb: 'set', status: 'done', reply: 'out_of_range:led_pct'}, {verb: 'get', status: 'done', reply: 'ok'}]}};
  const TSS = (d, rc) => targetSettingsSheet(d.targets[0], d, rc);   // the sheet a target opens in
  const list = X.targetsTab({targets: [t, Object.assign({}, t, {device_id: 'fet-2', name: 'Two'})], banned: []}, {});
  assert(count(list, /class="trow[^"]*" data-act="rctopen"/g) === 2 && list.includes('data-id="fet-2"') && !list.includes('data-ts='), 'a list; the settings open in a sheet');
  const p = TSS({targets: [t]}, {tsf: {'fet-1:paper_ms': '300'}});
  assert(p.includes('Lane &lt;1&gt;') && p.includes('<span class="num">ab12cd34</span>') && p.includes('start 4'), 'which target, its key and start');
  assert(p.includes('data-ts="fet-1:led_pct"') && p.includes('value="50"') && p.includes('value="300"'), 'reported values, typed values kept');
  assert(p.includes('class="bad">out_of_range:led_pct') && count(p, /data-act="rct(get|set|paper)"/g) === 3, 'the target\'s own answers; three actions');
  assert.strictEqual(TARGET_SETTINGS.length, 8);
  assert(!TARGET_SETTINGS.some(r => /^step/.test(r[0])), 'no stepper settings: no board we support has one');
  assert(TARGET_SETTINGS.every(r => r[5] && (r[6] || p.includes('title="' + esc(r[5]) + '"'))), 'every setting explains itself');
  assert(!p.includes('face_alone_ms'), 'no face sensor: its own option hidden');
  assert(!p.includes('vref_mv') && TSS({targets: [Object.assign({}, t, {fet_target: Object.assign({}, t.fet_target, {esp32: true})})]}, {}).includes('data-ts="fet-1:vref_mv"'),
    'the microphone threshold: ESP32 boards only (the Mega has a trimmer)');
  const withFace = TSS({targets: [t]}, {tsf: {'fet-1:face': '1'}});
  assert(withFace.includes('data-ts="fet-1:face_alone_ms"'), 'face sensor Yes (being chosen): its option shown');
  assert(TSS({targets: [Object.assign({}, t, {fet_target: Object.assign({}, t.fet_target, {settings: {face: 1}})})]}, {}).includes('face_alone_ms'),
    'or as the target reports it');
  assert(/<select id="ts_fet-1_face" data-ts="fet-1:face"><option value="0" selected>No<\/option><option value="1">Yes<\/option><\/select>/.test(p), 'face sensor: No/Yes, No by default');
  assert(TSS({targets: [t]}, {tsf: {'fet-1:face': '1'}}).includes('<option value="1" selected>Yes'), 'a chosen Yes stays chosen');
  const none = TSS({targets: [Object.assign({}, t, {fet_target: Object.assign({}, t.fet_target, {key_fp: null})})]}, {});
  assert(none.includes('its hello has not') && none.includes('New key'), 'no key, no hello yet: said so, and what to do');
  const fk = ft => TSS({targets: [Object.assign({}, t, {fet_target: Object.assign({}, t.fet_target, ft)})]}, {});
  assert(fk({key_fp: null, hello_key_fp: '1a2b3c4d'}).includes('signs with key 1a2b3c4d, which this Pi does not know') &&
         fk({key_fp: null, hello_key_fp: '1a2b3c4d'}).includes('its Arduino Mega'), 'a key from another Pi: named, with the fix');
  assert(!p.includes('Trip point') && !fk({status: {vr: 652}}).includes('Trip point'), 'V_REF is on the target\'s page, not here');
  assert(fk({key_fp: null, hello_key_fp: 'none', esp32: true}).includes('no key yet') && fk({key_fp: null, hello_key_fp: 'none', esp32: true}).includes('ESP32 board'),
         'no key at all (an ESP32 board)');
  // the target's own key against this Pi's (user 2026-11-21: a target given deepTENS's key took no command, shown with ✓)
  const other = fk({hello_key_fp: 'ff228850', esp32: true});
  assert(other.includes('the target signs with ff228850') && other.includes('not this Pi\'s ab12cd34') && other.includes('deeptens.com/setup') &&
         other.includes('New key') && other.includes('ESP32 board') && !other.includes('✓'), 'another key: named, with where it came from and the fix');
  assert(!other.includes('data-act="rcsleepsel"'), 'no sleep or wake it would refuse');
  const lost = fk({hello_key_fp: 'none'});
  assert(lost.includes('the target has no key') && lost.includes('lost its key') && lost.includes('Arduino Mega') && !lost.includes('✓'), 'its key gone: said so');
  for (const h of ['ab12cd34', null, undefined]) {
    const same = fk({hello_key_fp: h});
    assert(same.includes('<span class="ok">✓</span>') && same.includes('data-act="rcsleepsel"') && !same.includes('New key'), 'the same key (or not said yet): ✓ ' + h);
  }
  const said = fk({commands: [{verb: 'sleep', status: 'done', reply: 'key_mismatch'}, {verb: 'status', status: 'done', reply: 'no_key'},
                              {verb: 'wake', status: 'done', reply: 'wrong_boot'}, {verb: 'get', status: 'sent', reply: null}]});
  assert(said.includes('class="bad">refused: the target has another key') && said.includes('class="bad">refused: the target has no key') &&
         said.includes('refused: for an earlier start (sent again for this one)') && said.includes('class="mut">–'), 'why each command was refused');
  const mis = ft => ({device_id: 'x', name: 'X', online: true, lane: 2, fet_target: Object.assign({key_fp: 'ab12cd34', esp32: true, version: '0.1.1'}, ft)});
  assert.strictEqual(sleepers({targets: [mis({}), mis({hello_key_fp: 'ab12cd34'}), mis({hello_key_fp: 'ff228850'}), mis({hello_key_fp: 'none'})]}).length, 2,
    'a target that refuses this Pi\'s key is not offered for sleep or copied settings');
  assert(esp32Update(mis({hello_key_fp: 'ff228850'}), imgs).includes(' disabled') && !esp32Update(mis({hello_key_fp: 'ab12cd34'}), imgs).includes(' disabled'),
    'nor for an update');
  assert.deepStrictEqual(targetSettingsChanges(t, {tsf: {'fet-1:led_pct': '50', 'fet-1:paper_ms': '300', 'fet-1:wait_ms': ''}}),
    {settings: {paper_ms: 300}, errors: []}, 'only what changed');
  const bad = targetSettingsChanges(t, {tsf: {'fet-1:led_pct': '101', 'fet-1:face': '1.5', 'fet-1:ring_ms': 'x'}});
  assert.strictEqual(bad.errors.length, 3, 'out of range, not whole, not a number');
  // copying to other targets: every setting as shown, not the board's own threshold
  const two = {targets: [t, Object.assign({}, t, {device_id: 'fet-2', name: 'Two'}), Object.assign({}, t, {device_id: 'fet-3', name: 'Nokey', fet_target: Object.assign({}, t.fet_target, {key_fp: null})})]};
  const sh = targetSettingsSheet(t, two, {tsApply: {'fet-2': true}});
  assert(sh.includes('data-act="rctapply" data-id="fet-2" checked') && !sh.includes('data-id="fet-3"') && !sh.includes('data-act="rctapply" data-id="fet-1"'),
    'the other targets with a key; not itself');
  assert(sh.includes('Copy these settings to 1 target<') && /data-act="rctcopy"[^>]*disabled/.test(targetSettingsSheet(t, two, {})), 'a count; nothing chosen: disabled');
  const {targetSettingsAll} = X;
  const tv = Object.assign({}, t, {fet_target: Object.assign({}, t.fet_target, {settings: {led_pct: 50, wait_ms: 2, vref_mv: 900}})});
  assert.deepStrictEqual(targetSettingsAll(tv, {tsf: {'fet-1:paper_ms': '300', 'fet-1:led_pct': ''}}), {settings: {led_pct: 50, paper_ms: 300, wait_ms: 2}, errors: []},
    'as shown (typed over reported); the threshold stays with its board');
  assert.strictEqual(targetSettingsAll(tv, {tsf: {'fet-1:led_pct': '101'}}).errors.length, 1);
  console.log('target settings OK');
}

// --- 1.0 foundations: the menu and the section switcher
{
  const {drawerHtml, tabStrip} = X;
  const lane = {device_id: 'fet-<1>', name: 'Lane <3>', lane: 3, lease: {mine: true}}, other = {device_id: 'fet-2', name: 'B', lane: 4, lease: {mine: false}};
  const items = h => Array.from(h.matchAll(/<a class="item[^"]*" href="([^"]+)"[^>]*>([^<]+)/g)).map(m => m[2] + ' ' + m[1]);
  let h = drawerHtml([other], {}, {dark: false, live: 'live'});
  assert.deepStrictEqual(items(h), ['Lanes #/', 'Results #/results', 'Match Control #/match', 'Range Control #/range', 'Coaching #/coaching', 'About #/about'], 'nobody holds a lane here: no Shooting section');
  assert(!h.includes('Shooting') && h.includes('aria-current="page">Lanes') && h.includes('>Dark<') && !h.includes('rcsys'), 'Lanes current; Dark; no power');
  h = drawerHtml([other, lane], {id: 'fet-<1>'}, {dark: true, power: true});
  assert(h.includes('<h2>Shooting</h2>') && h.includes('href="#/t/fet-%3C1%3E"') && h.includes('aria-current="page">My lane<span class="mut">Lane 3</span>'),
    'the lane this phone holds, current when open, its id escaped in the link');
  assert(!/<a class="item on"[^>]*>Lanes/.test(h), 'Lanes not current on a lane');
  assert(h.includes('>Light<') && h.includes('data-a="restart"') && h.includes('data-a="shutdown"'), 'dark now: offers Light; the power for a logged-in Range Manager');
  assert(drawerHtml([], {range: true}, {}).includes('aria-current="page">Range Control'));
  const esch = drawerHtml([{device_id: 'x', name: '<script>z', lease: {mine: true}}], {}, {});
  assert(!esch.includes('<script>z') && esch.includes('&lt;script&gt;z (spare)'), 'names escaped');
  const ts = tabStrip([['a', 'One'], ['b', 'Two & <three>']], 'b', k => '#/r/' + k, 'Range Control');
  assert(ts.includes('<a href="#/r/b" class="on" aria-current="page">') && ts.includes('<option value="#/r/b" selected>Two &amp; &lt;three&gt;</option>') &&
    ts.includes('<option value="#/r/a">One</option>') && ts.includes('data-secsel="1"') && ts.includes('>Range Control<'), 'tabs and the switcher, both on the current section');
  console.log('menu OK');
}

// --- 1.0 spectators: watching lanes (kept on the device, followed by name), density, order; the ranking, a final, results on a phone
{
  const {watchState, watchToggle, watchTargets, watchDensity, placesOf, watchView, watchPick, spectatorView, rankingTab, finalPhone, resultsList, resultsPhone, spectTabs, nameOn} = X;
  const base = D.targets.find(t => t.view && t.view.count) || D.targets[0];
  const mk = (id, lane, name, extra) => Object.assign(JSON.parse(JSON.stringify(base)), {device_id: id, lane: lane, name: 'Lane ' + lane, match: null, athlete: null, shooter: name || '', online: true, view: Object.assign({}, base.view, {shooter: ''})}, extra || {});
  const store = {}; global.localStorage = {getItem: k => k in store ? store[k] : null, setItem: (k, v) => { store[k] = String(v); }};
  // the stored choice: bad data never breaks the page
  assert.deepStrictEqual(watchState('{bad'), {picks: [], team: [], order: 'lane'});
  assert.deepStrictEqual(watchState(JSON.stringify({picks: [{lane: '4'}, {}, null, {name: 'Ann'}], team: ['Ann'], order: 'place'})),
    {picks: [{lane: 4, name: '', dev: ''}, {lane: null, name: 'Ann', dev: ''}], team: ['Ann'], order: 'place'});
  assert.deepStrictEqual(watchState(JSON.stringify({picks: [{dev: 's1'}]})).picks, [{lane: null, name: '', dev: 's1'}], 'a spare by its target');
  assert.strictEqual(watchState('{"order":"evil"}').order, 'lane');
  // density: 1-4 panels, 5-8 two columns, 9+ compact (user, 2026-11-10)
  assert.deepStrictEqual([1, 4, 5, 8, 9, 15].map(watchDensity), ['panels', 'panels', 'tiles', 'tiles', 'dense', 'dense']);
  // a pick follows its athlete by name to another lane; without the name on the range it stays on its lane
  const ts = [mk('a', 1, 'Bo'), mk('b', 2, 'Ann'), mk('c', 3, ''), mk('d', 7, 'Cy')];
  let w = watchState(JSON.stringify({picks: [{lane: 5, name: 'Ann'}, {lane: 3, name: ''}, {lane: 9, name: 'Zed'}], team: [], order: 'lane'}));
  assert.deepStrictEqual(watchTargets(w, ts, {}).map(t => t.device_id), ['b', 'c'], 'Ann moved from lane 5 to 2; lane 3 by lane; Zed and lane 9 not here');
  w = watchState(JSON.stringify({picks: [{lane: 2, name: 'Cy'}], team: [], order: 'lane'}));
  assert.deepStrictEqual(watchTargets(w, ts, {}).map(t => t.device_id), ['d'], 'by name before lane: Cy on lane 7, not whoever is on lane 2');
  w = watchState(JSON.stringify({picks: [{lane: 2, name: 'Nobody'}], team: [], order: 'lane'}));
  assert.deepStrictEqual(watchTargets(w, ts, {}).map(t => t.device_id), ['b'], 'name not on the range: its lane');
  w = watchState(JSON.stringify({picks: [{lane: 1, name: 'Ann'}, {lane: 2, name: ''}], team: [], order: 'lane'}));
  assert.deepStrictEqual(watchTargets(w, ts, {}).map(t => t.device_id), ['b'], 'each target once: Ann found on lane 2 by name; the plain lane-2 pick adds no second copy');
  // order: lane, place, team first
  w = watchState(JSON.stringify({picks: [{lane: 7, name: 'Cy'}, {lane: 1, name: 'Bo'}, {lane: 2, name: 'Ann'}], team: ['Cy'], order: 'lane'}));
  assert.deepStrictEqual(watchTargets(w, ts, {}).map(t => t.lane), [1, 2, 7]);
  w.order = 'place';
  assert.deepStrictEqual(watchTargets(w, ts, {a: 3, b: 1, d: 2}).map(t => t.lane), [2, 7, 1]);
  assert.deepStrictEqual(watchTargets(w, ts, {d: 1}).map(t => t.lane), [7, 1, 2], 'no place: after the placed, by lane');
  w.order = 'team';
  assert.deepStrictEqual(watchTargets(w, ts, {}).map(t => t.lane), [7, 1, 2], 'the team first, then by lane');
  assert.deepStrictEqual(placesOf([{rows: [{device_id: 'a', place: 2}, {device_id: 'b', place: 1}]}, {rows: [{device_id: 'a', place: 1}]}]), {a: 2, b: 1}, 'the first match it is in');
  assert.strictEqual(nameOn(Object.assign(mk('z', 1, 'typed'), {match: {competitor: 'Comp'}, athlete: {public_name: 'Pub'}})), 'Comp');
  assert.strictEqual(nameOn(Object.assign(mk('z', 1, 'typed'), {athlete: {public_name: 'A. B.'}})), 'A. B.', 'the public name, not a full name');
  // the watching page at each density
  const S0 = {targets: [], board: []};
  for (let i = 1; i <= 12; i++) S0.targets.push(mk('t' + i, i, i === 2 ? '<b>Ann' : 'P' + i));
  store.fet_watch = '';
  assert(watchView(S0, true).includes('href="#/watch/pick"') && watchView(S0, true).includes('Choose lanes to watch'), 'nothing chosen: the way to choose');
  const watch = n => { store.fet_watch = JSON.stringify({picks: S0.targets.slice(0, n).map(t => ({lane: t.lane, name: t.shooter})), team: ['P3'], order: 'lane'}); return watchView(S0, true); };
  let h = watch(3);
  assert(h.includes('wgrid w-panels') && count(h, /class="wcard panel/g) === 3 && h.includes('Watching 3 lanes') && h.includes('&lt;b&gt;Ann') && !h.includes('<b>Ann'), 'panels; names escaped');
  assert(/class="wcard panel team"/.test(h) && count(h, /class="wcard panel team"/g) === 1, 'the team outlined');
  h = watch(8); assert(h.includes('w-tiles') && count(h, /class="wcard tiles/g) === 8 && !h.includes('wover'), 'two columns, the name under the face');
  h = watch(12); assert(h.includes('w-dense') && count(h, /class="wcard dense/g) === 12 && count(h, /class="wover"/g) === 12, 'compact: the name over the face');
  h = watch(1); assert(h.includes('Watching 1 lane<') && !h.includes('worder'), 'one lane: no order to choose');
  h = watch(2); assert(h.includes('data-act="worder" data-o="lane" aria-pressed="true" class="sel"'), 'the order chosen shown');
  store.fet_watch = JSON.stringify({picks: [{lane: 1, name: 'P1'}, {lane: 40, name: 'Gone'}], team: [], order: 'lane'});
  assert(watchView(S0, true).includes('1 lane you chose is not reporting now'));
  // choosing: ticks and stars, a search
  store.fet_watch = JSON.stringify({picks: [{lane: 2, name: '<b>Ann'}], team: ['P4'], order: 'lane'});
  h = watchPick(Object.assign({}, S0));
  assert.strictEqual(count(h, /type="checkbox"/g), 12);
  assert(/data-dev="t2" checked/.test(h) && !/data-dev="t3" checked/.test(h) && h.includes('Watch 1 lane<'), 'ticked by name');
  assert(h.includes('data-name="P4" aria-pressed="true"') && h.includes('data-name="P5" aria-pressed="false"'), 'stars');
  // one tick, one target (user 2026-11-22: at a new install one tick ticked them all): spares with no lane and nobody
  // signed in, and the same name on several targets
  {
    const tick = (S, dev) => {                       // what the checkbox does, through the page's own handler code
      const w = watchState(store.fet_watch), x = S.targets.find(y => y.device_id === dev);
      store.fet_watch = JSON.stringify(watchToggle(w, S.targets, x)); return watchPick(S);
    };
    const spares = {targets: [1, 2, 3].map(i => Object.assign(mk('s' + i, null, ''), {view: Object.assign({}, base.view, {shooter: '', count: 3})})), board: []};
    store.fet_watch = '';
    let hp = tick(spares, 's2');
    assert(/data-dev="s2" checked/.test(hp) && !/data-dev="s1" checked/.test(hp) && !/data-dev="s3" checked/.test(hp) && hp.includes('Watch 1 lane<'), 'a spare: only it');
    hp = tick(spares, 's3');
    assert(count(hp, / checked/g) === 2 && hp.includes('Watch 2 lanes<'), 'a second spare');
    hp = tick(spares, 's2');
    assert(/data-dev="s3" checked/.test(hp) && !/data-dev="s2" checked/.test(hp), 'unticked: only it');
    assert.deepStrictEqual(watchTargets(watchState(store.fet_watch), spares.targets, {}).map(t => t.device_id), ['s3'], 'and watched: only it');
    const same = {targets: [1, 2, 3].map(i => mk('j' + i, i, 'Jake')), board: []};
    store.fet_watch = '';
    hp = tick(same, 'j2');
    assert(/data-dev="j2" checked/.test(hp) && count(hp, / checked/g) === 1, 'the same name on three lanes: the one ticked');
    hp = tick(same, 'j3');
    assert(/data-dev="j2" checked/.test(hp) && /data-dev="j3" checked/.test(hp) && !/data-dev="j1" checked/.test(hp), 'then another');
    assert.deepStrictEqual(watchTargets(watchState(store.fet_watch), same.targets, {}).map(t => t.device_id), ['j2', 'j3']);
    hp = tick(same, 'j2');
    assert(!/data-dev="j2" checked/.test(hp) && /data-dev="j3" checked/.test(hp), 'unticked: only it');
    // still followed by name: Ann ticked on lane 5 moves to lane 2
    const moved = {targets: [mk('m1', 2, 'Ann'), mk('m2', 5, 'Bo')], board: []};
    store.fet_watch = JSON.stringify({picks: [{lane: 5, name: 'Ann', dev: 'm2'}], team: [], order: 'lane'});
    assert.deepStrictEqual(watchTargets(watchState(store.fet_watch), moved.targets, {}).map(t => t.device_id), ['m1'], 'a name before its old target');
    assert(/data-dev="m1" checked/.test(watchPick(moved)) && !/data-dev="m2" checked/.test(watchPick(moved)), 'ticked where Ann is now');
    const lane3 = watchState(JSON.stringify({picks: [{lane: 3, name: '', dev: 'k1'}], team: [], order: 'lane'}));
    assert.deepStrictEqual(watchTargets(lane3, [mk('k1', 4, ''), mk('k2', 3, '')], {}).map(t => t.device_id), ['k2'], 'no name: its lane, not the target it was');
    assert.deepStrictEqual(watchTargets(lane3, [mk('k1', 4, '')], {}).map(t => t.device_id), [], 'its lane empty: nothing');
  }
  h = watchPick(Object.assign({}, S0, {wfilter: 'p1'}));
  assert.deepStrictEqual(Array.from(h.matchAll(/data-dev="(t\d+)"/g)).map(m => m[1]), ['t1', 't10', 't11', 't12'], 'a search by name');
  h = watchPick(Object.assign({}, S0, {wfilter: '7'}));
  assert.deepStrictEqual(Array.from(h.matchAll(/data-dev="(t\d+)"/g)).map(m => m[1]), ['t7'], 'or by lane number');
  // the tabs; home: Ranking when a match is on, else the lanes
  assert(spectTabs('watch', 3).includes('<a href="#/watch" class="on" aria-current="page">Watching <span class="count num">3</span>'));
  assert(spectatorView(S0, {spect: 'home'}, true).includes('href="#/lanes" class="on"'), 'no match: Lanes');
  const row = (id, lane, place, total, name, last) => ({device_id: id, lane: lane, fp: lane, competitor: name, target: 'Lane ' + lane, place: place, total: total, x: 0, shots: 10, series: [total], last10: [last], dq: false, pending: 0});
  const B = {id: 7, name: 'Club <match>', format_name: 'ISSF 10 m AR 60', state: 'running', record_shots: 60, scoring: 'decimal', clock: {label: 'Match', remaining_ms: 600000}, official_ms: null,
    rows: [row('t2', 2, 1, 104.2, '<b>Ann', 10.9), row('t1', 1, 2, 101.0, 'P1', 9.8)]};
  const S1 = Object.assign({}, S0, {board: [B]});
  h = spectatorView(S1, {spect: 'home'}, true);
  assert(h.includes('href="#/" class="on"') && h.includes('data-clock="tv-7"') && h.includes('Club &lt;match&gt;') && !h.includes('<match>'), 'Ranking, the band');
  assert(h.indexOf('&lt;b&gt;Ann') < h.indexOf('>P1<') && h.includes('last <span class="num">10.9') && h.includes('10 of 60') && h.includes('Provisional'), 'in place order');
  assert(h.includes('<h2>Also on the range</h2>') && h.includes('href="#/t/t12"') && !/Also on the range[\s\S]*href="#\/t\/t2"/.test(h), 'the other lanes, not those in the match');
  assert(rankingTab(Object.assign({}, S1, {board: [Object.assign({}, B, {state: 'done', official_ms: 1})]})).includes('Official.'));
  h = rankingTab(Object.assign({}, S1, {board: [Object.assign({}, B, {rows: [row('t2', 2, 1, 4, 'A', 4), Object.assign(row('t1', 1, 2, 0, 'B', 0), {shots: 0, last10: []})]})]}));
  assert(/place first">1<\/b>/.test(h) && /class="num place"><\/b>[\s\S]*?>B</.test(h) && !h.includes('last <span class="num">0'), 'no place and no last shot before a first shot');
  // a final: who is still in, the lowest, who is out
  const fr = (name, place, fin, out, last) => ({name: name, place: place, tied: false, pos: 'A', last: last, final: fin, shots: 12, qual: null, total: fin, out: out, dq: false, lane: place, shoot_off: []});
  const F = Object.assign({}, B, {final: {elim: true, title: 'Final', now: 'Elimination', shots_done: 10, shots_total: 24, next_out: {after: 14, places: [8]}, shoot_off: null,
    rows: [fr('Ann', 1, 125.0, null, 10.4), fr('Bo', 2, 124.1, null, 9.9), fr('Cy', 3, 120.0, null, 8.7), fr('Di', 8, 100.2, 8, 9.0)]}});
  h = finalPhone(F, new Set(['Bo']));
  assert(h.includes('Elimination · 8th decided after shot 14'), 'the next decision');
  assert(/class="rrow danger"[\s\S]*?Cy[\s\S]*?out after shot 14/.test(h) && count(h, /danger/g) === 1, 'the lowest still in');
  assert(h.includes('<h3>Eliminated</h3>') && /class="rrow out"><b class="num place">8th<\/b>[\s\S]*Di/.test(h) && !/danger[^"]*"[^>]*>[\s\S]{0,80}Di/.test(h), 'Di out');
  assert(/class="rrow team"/.test(h), 'the team');
  assert(!finalPhone(Object.assign({}, F, {state: 'done'}), new Set()).includes('danger'), 'over: nobody in danger');
  // results: the list by month with its state; one result on a phone
  const L = [{key: 'c1', kind: 'competition', name: 'Winter League', at_ms: Date.UTC(2026, 10, 3, 12), format_name: 'x', active: false, official: true},
    {key: 'm4', kind: 'match', name: 'Practice <match>', at_ms: Date.UTC(2026, 10, 9, 12), format_name: 'y', active: true, official: false},
    {key: 'a2', kind: 'frozen', name: 'Old', at_ms: Date.UTC(2026, 8, 9, 12), format_name: 'z', active: false, official: false}];
  h = resultsList(L, {});
  assert(count(h, /class="month"/g) === 2 && h.includes('Official</span>') && h.includes('Live</span>') && h.includes('Saved copy') && h.includes('Practice &lt;match&gt;'));
  assert(!resultsList(L, {resKind: 'comp'}).includes('Practice') && resultsList(L, {resKind: 'single'}).includes('Practice') && !resultsList(L, {resKind: 'single'}).includes('Winter'));
  assert(resultsList(L, {resQ: 'wint'}).includes('Winter') && !resultsList(L, {resQ: 'wint'}).includes('Old') && resultsList(L, {resQ: 'qqq'}).includes('No results match'));
  const ent = (name, place, total, cls) => ({name: name, place: place, tied: false, fired: true, dq: false, total: total, x: 3, series: [50.1, 51.2], team: '', relay: 1, lane: 2});
  const R = {key: 'c1', name: 'Winter', format_name: 'f', scoring: 'decimal', book_name: 'ISSF', tie_rules: 'issf', state: 'done', official_ms: 1,
    classes: [{name: 'Junior', individuals: [ent('<i>Jo', 1, 101.3)]}, {name: 'Open', individuals: [ent('Al', 1, 103.0), ent('Bea', 2, 100.0)]}], teams: []};
  try {
    h = resultsPhone(R, {});
    assert(count(h, /<details class="rres">/g) === 3 && h.includes('&lt;i&gt;Jo') && h.includes('>Junior</h2>') && h.includes('data-act="rescls" data-c="Open"'), 'every class, by class');
    h = resultsPhone(R, {resClass: 'Open'});
    assert(count(h, /<details class="rres">/g) === 2 && !h.includes('Jo') && h.includes('S2</span><b class="num">51.2'), 'one class; the series open');
    assert(!h.includes('3x') && resultsPhone(Object.assign({}, R, {scoring: 'integer'}), {}).includes('3x</span>'), 'the X count for whole-ring scoring only');
  } catch (e) { if (!(e instanceof assert.AssertionError)) throw new Error('resultsPhone with sample data: ' + e.stack); throw e; }
  // against the real server's results (field names checked, not only sample data)
  h = resultsPhone(D.comp, {});
  const indiv = D.comp.classes.reduce((n, cl) => n + cl.individuals.length, 0);
  assert(indiv > 0 && count(h, /<details class="rres">/g) === indiv && !/undefined|NaN/.test(h), 'a row per competitor from real results');
  h = resultsList(D.listing, {});
  assert(D.listing.length && count(h, /class="rlist"/g) === D.listing.length && !/undefined|NaN|Invalid Date/.test(h) && h.includes('Saved copy'), 'the real listing');
  assert(D.listing.every(c => typeof c.official === 'boolean'), 'the server says whether each is official');
  delete global.localStorage;
  console.log('spectators OK');
}

// --- 1.0 the Range Officer's console: the lanes that need a look first, the band's next step, the sheets
{
  const {laneNeeds, roBand, laneCard, flagSheet, laneSheet, mcConsole} = X;
  const L = (id, fp, o) => Object.assign({device_id: id, lane: fp, fp: fp, target: 'Lane ' + fp, competitor: 'C' + fp, online: true, sighters: 0, record: 2, in_record: true}, o || {});
  const fl = (id, dev, o) => Object.assign({shot_id: id, device_id: dev, lane: +dev.slice(1), n: id, stream: 'scored', why: 'too soon', miss: false, decimal: 9.1, decision: null}, o || {});
  const D0 = (o) => Object.assign({id: 4, name: 'M', state: 'running', format: {name: 'F', phases: [{kind: 'record', label: 'Match', seconds: 600, shots: 20}], scoring: 'decimal'}, record_shots: 20,
    clock: {state: 'running', paced: 'spoken', phase: 0, label: 'Match', kind: 'record', remaining_ms: 61000, next: null, extra_ms: 0, warnings: []},
    lanes: [L('l3', 3), L('l1', 1), L('l2', 2, {online: false}), L('l4', 4, {own: 'moving', own_remaining_ms: 1000})], flags: [fl(5, 'l3'), fl(6, 'l1', {decision: 'count'})], unplaced: []}, o || {});
  const d = D0();
  assert.deepStrictEqual(d.lanes.map(l => laneNeeds(d, l)), ['1 flagged shot to decide', '', 'Target not reporting', 'Moving to another target'], 'decided flags need nothing');
  assert.strictEqual(laneNeeds(D0({state: 'done'}), d.lanes[2]), '', 'a silent target after the match needs nothing');
  assert.strictEqual(laneNeeds(D0({unplaced: [{id: 1, device_id: 'l1', lane: 1, why: 'heard', decision: null}]}), d.lanes[1]), '1 flagged shot to decide', 'heard, not placed too');
  const con = mcConsole({status: {role: 'director'}, detail: d, speak: false});
  const order = Array.from(con.matchAll(/<b class="rlfp">Lane (\d+)/g)).map(m => +m[1]);
  assert.deepStrictEqual(order, [2, 3, 4, 1], 'needing a look first (by lane), then the others');
  assert(con.indexOf('Needs a look first') < con.indexOf('Lane 2') && con.indexOf('>Shooting<') > con.indexOf('Lane 4'));
  assert(!mcConsole({status: {role: 'director'}, detail: D0({lanes: [L('l1', 1)], flags: []}), speak: false}).includes('Needs a look first'), 'nothing to look at: no such heading');
  assert(!mcConsole({status: {role: 'director'}, detail: D0({lanes: [L('l1', 1)], flags: [fl(1, 'l1')]}), speak: false}).includes('class="rosec">Shooting'), 'every lane needs a look: no empty heading');
  assert(mcConsole({status: {role: 'director'}, detail: D0({lanes: [L('l1', 1)], flags: []}), speak: false}).includes('Lanes · all well'));
  // a lane's flags: two shown, then how many more (opening the third)
  const many = D0({flags: [1, 2, 3, 4].map(i => fl(i, 'l1'))});
  const lc = laneCard(many, many.lanes[1], {}, true);
  assert.strictEqual(count(lc, /data-act="mcflag"/g), 3);
  assert(lc.includes('and 2 more flagged') && /data-act="mcflag" data-id="3"><span>and 2 more/.test(lc), 'the third opens from "more"');
  assert(!laneCard(many, many.lanes[1], {}, false).includes('data-act'.concat('="mcflag"')), 'officers: no decision buttons');
  // the totals come from the ranking
  assert(laneCard(d, d.lanes[1], {rows: {l1: {shots: 2, total: 19.2}}}, true).includes('· <span class="num">19.2</span>'));
  assert(laneCard(Object.assign({}, d, {format: Object.assign({}, d.format, {scoring: 'integer'})}), d.lanes[1], {rows: {l1: {shots: 2, total: 19}}}, true).includes('· <span class="num">19</span>'), 'whole rings');
  assert(!laneCard(d, d.lanes[1], {rows: {l1: {shots: 0, total: 0}}}, true).includes('class="num">0'), 'no total before a shot counts');
  // the band: the one next step for each state
  const nb = o => roBand(D0(o), {});
  assert(nb({state: 'ready'}).includes('data-act="mcstart"'));
  assert(nb({state: 'holding', clock: Object.assign({}, D0().clock, {state: 'holding'})}).includes('data-a="go"'));
  assert(nb({state: 'paused', interrupted: true}).includes('data-a="interrupt_end"') && !nb({state: 'paused', interrupted: true}).includes('data-a="resume"'), 'an interruption ends with its own button');
  assert(nb({state: 'paused'}).includes('data-a="resume"') && nb({}).includes('data-a="pause"'));
  assert(nb({clock: Object.assign({}, D0().clock, {paced: 'officer', next: 'STOP'})}).includes('>Next: STOP<') && !nb({clock: Object.assign({}, D0().clock, {next: 'STOP'})}).includes('class="ronext"'), 'Next only when the officer reads the commands');
  assert(nb({state: 'done'}).includes('data-a="discharge"') && !nb({state: 'done', discharged_ms: 1}).includes('class="ronext"'));
  // the flag sheet: the pair, what the rulebook suggests, the choice, Save only when something changed
  const pair = D0({flags: [fl(9, 'l1', {pair: {shot_id: 8, n: 8}, guide: {rule: '6.11.2', text: 'Two <holes>', suggest: 'annul', url: 'https://x'}})]});
  let h = flagSheet({status: {role: 'director'}, detail: pair, flagp: {shot: 9}});
  assert(h.includes('Shots 8 and 9') && h.includes('Two &lt;holes&gt;') && /value="annul" data-flagpick="1"><span><b>[^<]+<\/b><span class="mut">What the rulebook suggests/.test(h), 'the pair and the suggestion');
  assert.strictEqual(count(h, /What the rulebook suggests/g), 1, 'only the suggested choice');
  assert(h.includes('data-act="mcdouble"') && h.includes('data-other="8"') && /data-act="mcflagsave" disabled/.test(h), 'nothing chosen: Save waits');
  h = flagSheet({status: {role: 'director'}, detail: pair, flagp: {shot: 9, choice: 'annul'}});
  assert(/value="annul" data-flagpick="1" checked/.test(h) && !/mcflagsave" disabled/.test(h));
  assert.strictEqual(flagSheet({status: {role: 'director'}, detail: pair, flagp: {shot: 99}}), '', 'gone meanwhile: no sheet');
  h = flagSheet({status: {role: 'director'}, detail: D0({unplaced: [{id: 3, device_id: 'l1', lane: 1, why: 'heard but not placed', decision: 'miss'}]}), flagp: {unp: 3}});
  assert(h.includes('A shot heard, not placed') && /value="miss" data-flagpick="1" checked/.test(h) && h.includes('Heard but not placed.'));
  // the lane sheet: its actions; a moving shooter gets Shooter ready with the extra time
  const ls = laneSheet({status: {role: 'officer'}, detail: d, lanep: 'l1'});
  assert(ls.includes('data-act="mclint" data-a="malfunction" data-id="l1"') && ls.includes('data-act="mcmove"') && ls.includes('data-act="mcshots" data-lane="1"') && !ls.includes('Lane 1 · Lane 1'));
  const mv = laneSheet({status: {role: 'officer'}, detail: d, lanep: 'l4'});
  assert(mv.includes('id="rdy_l4"') && mv.includes('data-act="mclready" data-id="l4"') && !mv.includes('data-act="mcmove"'.concat(' data-id="l4"x')));
  assert.strictEqual(laneSheet({status: {role: 'officer'}, detail: d, lanep: 'zz'}), '');
  const stop = D0({lanes: [L('l5', 5, {own: 'moving', stop: 'interrupt', own_remaining_ms: 5000})]});
  const st = laneSheet({status: {role: 'officer'}, detail: stop, lanep: 'l5'});
  assert(st.includes('data-a="interrupt_end" data-id="l5"') && st.includes('>Interruption ended<') && !st.includes('mclready'), 'interrupted: its end, not Shooter ready');
  console.log('RO console OK');
}

// --- 1.0 a new match: how it will run (editable times, the total), the band's way to Match Control
{
  const {howItRuns, liveBand} = X;
  const f = {name: 'F', edition: 'Book <1>', scoring: 'decimal', phases: [{kind: 'sight', label: 'Sighting', seconds: 900, shots: 0, rule: 'r1'}, {kind: 'record', label: 'Match', seconds: 3000, shots: 40, rule: 'r2'}]};
  let h = howItRuns(f, {});
  assert(h.includes('data-mct="0" value="15"') && h.includes('data-mct="1" value="50"') && h.includes('about 65 minutes') && h.includes('Book &lt;1&gt;') && h.includes('40 shots'), 'the rulebook times and the total');
  h = howItRuns(f, {1: 600});
  assert(h.includes('data-mct="1" value="10"') && h.includes('about 25 minutes'), 'a changed time counts');
  const B = [{id: 3, name: 'M', state: 'running', clock: {label: 'Match', remaining_ms: 1000}}];
  const keep = X.S.mc;
  X.S.mc = null; assert(!liveBand(B).includes('href="#/match"'), 'not logged in: no link');
  X.S.mc = {status: {logged_in: true}}; assert(liveBand(B).includes('href="#/match"'), 'Match Control staff: the way there');
  X.S.mc = keep;
  assert.strictEqual(liveBand([{id: 1, name: 'x', state: 'done', clock: {}}]), '', 'nothing being shot: no band');
  console.log('new match OK');
}

// --- 1.0 a competition, the lists, your own match, the score card
{
  const {compQual, mcCompPage, mcFormatEditor, mcList, scoreCards} = X;
  const ent = (name, place, total, o) => Object.assign({name: name, place: place, tied: false, fired: true, dq: null, total: total, team: '', relay: 1}, o || {});
  const res = {scoring: 'decimal', classes: [{name: 'Open', individuals: Array.from({length: 10}, (_, i) => ent('P' + (i + 1), i + 1, 600 - i)).concat([ent('Late', 11, 0, {fired: false})])}]};
  const c = {id: 5, finals_allowed: [{kind: 'issf'}], relays: [{state: 'running'}]};
  let h = compQual(c, res);
  assert(h.indexOf('>P8<') < h.indexOf('Final line: top 8') && h.indexOf('Final line: top 8') < h.indexOf('>P9<'), 'the final line after the 8th');
  assert(!h.includes('>Late<') && h.includes('provisional'), 'only those who fired; relays still shooting said');
  assert(!compQual(Object.assign({}, c, {finals_allowed: []}), res).includes('Final line'), 'no final: no line');
  assert.strictEqual(compQual(c, null), '');
  assert(compQual(c, {scoring: 'decimal', classes: [{name: 'A', individuals: [ent('Q', 1, 1, {dq: {rule: 'x'}})]}, {name: 'B', individuals: [ent('R', 1, 2)]}]}).includes('<h4>A</h4>'), 'each class its own list');
  // the competition: relay cards with their state, competitors by relay
  const det = {id: 5, name: '<b>Open</b>', format: {name: 'F'}, record_shots: 60, rb: {}, team_size: 4, paced: 'spoken', finals_allowed: [], finals: [],
    relays: [{match_id: 11, relay: 1, state: 'running', lanes: [{competitor_id: 1}, {competitor_id: null, competitor: ''}]}, {match_id: 12, relay: 2, state: 'done', lanes: []}],
    competitors: [{id: 1, name: 'AMES Al', family: 'Ames', relay: 1, lane: 3, fp: 3, class: 'J'}, {id: 2, name: 'BELL <i>', family: 'Bell', relay: null}]};
  h = mcCompPage({comp: det, status: {role: 'director'}, targets: []});
  assert(h.includes('&lt;b&gt;Open') && /class="relaycard running" data-act="mcopen" data-id="11"><span><b>Relay 1<\/b><span class="mut">1 on the line/.test(h) && h.includes('>Shooting<') && h.includes('>Finished<'), 'relays: state and who is on the line');
  assert(h.indexOf('<h4>Relay 1') < h.indexOf('AMES Al') && h.indexOf('Not on a relay') < h.indexOf('BELL &lt;i&gt;'), 'competitors under their relay');
  assert(h.includes('data-act="mcpedit" data-id="2"') && h.includes('aria-label="Edit BELL &lt;i&gt;"'));
  // your own match: a card per phase, up/down where it can move
  const fe = mcFormatEditor({fdraft: {name: 'X', scoring: 'decimal', team_size: 4, phases: [{kind: 'sight', label: 'S', minutes: 10}, {kind: 'record', label: 'R', minutes: 30, shots: 20}]}});
  assert(/data-act="mcpmove" data-i="0" data-d="-1"[^>]*disabled/.test(fe) && !/data-act="mcpmove" data-i="0" data-d="1"[^>]*disabled/.test(fe) && /data-act="mcpmove" data-i="1" data-d="1"[^>]*disabled/.test(fe), 'the ends cannot move further');
  assert(fe.includes('About 40 minutes on the range · 20 record shots') && /data-mcp="0:shots" value=""disabled|data-mcp="0:shots" value="" disabled/.test(fe), 'the total; shots only where shots are fired');
  assert(mcFormatEditor({fdraft: {name: 'X', scoring: 'decimal', team_size: 4, phases: [{kind: 'sight', label: 'S', minutes: 10, shots: 5}, {kind: 'record', label: 'R', minutes: 30, shots: 20}]}}).includes('· 20 record shots'), 'shots typed on a sighting phase are not record shots');
  // lists as cards
  const lst = mcList({status: {role: 'director'}, matches: [{id: 3, name: 'N', state: 'running', format_name: 'F', clock: {label: 'Match'}}], msel: {}}, 'singles');
  assert(lst.includes('<ul class="mclist">') && lst.includes('Shooting · Match') && /data-msel="m3" disabled/.test(lst), 'a running match: listed, not deletable');
  // the score card: the facts, the total, official or not
  const card = scoreCards(Object.assign({}, D.comp, {official_ms: 1}), null);
  assert(card.includes('<dt>Place</dt>') && card.includes('class="sctot"') && card.includes('>Official'), 'facts, total, official');
  assert(scoreCards(Object.assign({}, D.comp, {official_ms: null}), null).includes('>Provisional'));
  const ofn = JSON.parse(JSON.stringify(D.comp)), cl0 = ofn.classes.find(x => x.individuals.length > 1);
  const ranked = cl0.individuals.filter(x => x.fired && !x.dq).length;
  cl0.individuals.push(Object.assign({}, cl0.individuals[0], {id: 999, fired: false, dq: null, name: 'Nobody'}));
  assert(scoreCards(ofn, String(cl0.individuals[0].id)).includes(' of ' + ranked + '</dd>'), 'place of those ranked, not of everyone entered');
  console.log('competition OK');
}

// --- 1.0 Range Control: what needs attention, the old tab addresses, staff sign-in, About
{
  const {rcAttention, staffSignIn, aboutView, rcTab, boardOf} = X;
  {
    const at = ft => rcAttention({targets: [{device_id: 'x', name: 'X', online: true, lane: 2, fet_target: Object.assign({key_fp: 'ab12cd34'}, ft)}]});
    assert(at({hello_key_fp: 'ff228850'}).some(r => r[0].includes('its key is not this Pi') && r[1].includes('New key')), 'another key needs attention');
    assert(at({hello_key_fp: 'none'}).some(r => r[0].includes('its key is not this Pi')), 'no key on the target too');
    assert(!at({hello_key_fp: 'ab12cd34'}).length && !at({}).length, 'the same key: nothing to see');
  }
  const T = o => Object.assign({device_id: 'd', name: 'N', lane: 1, online: true, last_seen: '2026-11-10T10:00:00Z', delivery: null}, o);
  assert.deepStrictEqual(rcAttention({targets: [T({})]}), [], 'all well: nothing');
  assert(rcAttention({targets: [T({online: false})]})[0][0].includes('is not reporting'));
  assert.deepStrictEqual(rcAttention({targets: [T({online: false, lane: null})]}), [], 'a spare not reporting is not news');
  assert(rcAttention({targets: [T({fet_target: {key_fp: null}})]})[0][0].includes('no key'));
  assert(rcAttention({targets: [T({delivery: {over_goal: 2}})]})[0][1].includes('2 shot(s) took over 5 s'));
  assert.deepStrictEqual(rcAttention({targets: [T({online: false, delivery: {over_goal: 2}})]}).length, 1, 'silent: only that');
  assert.deepStrictEqual(rcAttention({targets: [T({online: false, fet_target: {key_fp: null}})]}).length, 1, 'silent and no key: only that it is silent');
  assert.deepStrictEqual(['#/range', '#/range/settings', '#/range/updates', '#/range/flash', '#/range/nope'].map(rcTab), ['targets', 'targets', 'pi', 'flash', 'targets'], 'old addresses open the right tab');
  const h = X.targetsTab({targets: [T({online: false})], banned: []}, {});
  assert(h.includes('Needs attention') && h.includes('data-act="rctopen" data-id="d"'), 'each item opens the target');
  assert(!X.targetsTab({targets: [T({})], banned: []}, {}).includes('Needs attention'));
  assert.deepStrictEqual([boardOf({fet_target: {esp32: true}}), boardOf({fet_target: {}, bridge_fw: '0.4.0'}), boardOf({bridge_fw: '0.4.0'}), boardOf({})],
    ['ESP32 board', 'Arduino Mega + ESP-01', 'ESP-01 (FeT Bridge)', '']);
  // staff sign-in: the Pi's own form always; deepTENS first when linked (its form then folded)
  const keep = X.S.dt;
  X.S.dt = null;
  let s = staffSignIn('Range Control', 'range', '<i>local</i>', '<b>bad</b>');
  assert(s.includes('<i>local</i>') && !s.includes('dtsignin') && s.includes('&lt;b&gt;bad') && !s.includes('<details'), 'not linked: the password form');
  X.S.dt = {linked: true, roster_ok: true, range: {name: '<b>R</b>'}};
  s = staffSignIn('Match Control', 'match', '<i>local</i>', '');
  assert(s.includes('data-act="dtsignin" data-to="match"') && s.includes('id="dt_pc_match"') && /<details class="rodet"><summary><b>This Pi's own users/.test(s) && s.includes('&lt;b&gt;R'), 'linked: deepTENS, offline passcode, own users folded');
  assert(/<details class="rodet" open>/.test(staffSignIn('Match Control', 'match', 'x', 'wrong')), 'a failed local login stays open');
  X.S.dt = keep;
  // About: the rulebooks the Pi reports (publishers, once each)
  const a = aboutView({version: '1.0.0', aboutBooks: {docs: [{publisher: 'ISSF'}, {publisher: 'NRA'}, {publisher: 'NRA'}, {publisher: 'CMP (National Three-Position Air Rifle Council)'}]}});
  assert(a.includes('ISSF · NRA · CMP') && a.includes('1.0.0') && a.includes('Compatible with freETarget targets') && !a.includes('Backups'));
  console.log('range control OK');
}

// --- sign-in posters: a claim waiting on the lane, the posters, the Range Control button
{
  const {laneClaim, printPosters, posterUrl} = X;
  assert.strictEqual(laneClaim({claim: null}), '');
  const c = laneClaim({claim: {public_name: '<b>Ann</b>', left_ms: 112000, ends: 5}});
  assert(c.includes('&lt;b&gt;Ann&lt;/b&gt;: fire a shot to claim this lane') && c.includes('>1:52<') && c.includes('data-claimends="5"') && c.includes('data-act="lnclaimx"'), 'who, the time left, Cancel');
  const dt = {linked: true, url: 'https://deeptens.com/', range: {id: 3, name: '<i>Riverside</i>'}};
  assert.strictEqual(posterUrl(dt), 'https://deeptens.com/join/3/');
  assert.strictEqual(posterUrl(dt, 7), 'https://deeptens.com/join/3/7/');
  const ts = [{lane: 2}, {lane: null}, {lane: 1}];
  const p = printPosters({status: 200, data: dt}, ts);
  assert.strictEqual(count(p, /<section class="poster">/g), 3, 'the entrance and one per lane (not the spare)');
  assert(p.indexOf('>Sign in to shoot<') < p.indexOf('>Lane 1<') && p.indexOf('>Lane 1<') < p.indexOf('>Lane 2<'), 'entrance first, then by lane');
  assert(p.includes('&lt;i&gt;Riverside') && !p.includes('<i>Riverside') && p.includes('https://deeptens.com/join/3/2/') && p.includes('Claim lane 2'), 'escaped; each lane its own address');
  assert(p.includes('within 2 minutes') && p.includes('athlete number and PIN'), 'how to confirm; the offline way');
  assert(printPosters({status: 401, data: {}}, ts).includes('Log in to Range Control'));
  assert(printPosters({status: 200, data: {linked: false}}, ts).includes('need this FeT Monitor to be linked'));
  assert.strictEqual(printPosters(null, ts), '<p>Loading…</p>');
  const tt = X.targetsTab({targets: [], banned: []}, {dt: {linked: true}});
  assert(tt.includes('href="#/print/posters"') && !X.targetsTab({targets: [], banned: []}, {dt: {linked: false}}).includes('print/posters'), 'the button only while linked');
  console.log('posters OK');
}

{ // deepTENS matches this range hosts (fetserver/hosted.py): entrants, a target for each, their matches; not among single matches
  const {mcHostedHtml, mcList} = X;
  const h = {code: 'syncmatch1', name: 'Thanks <giving>', timing: 'sync', starts_ms: 1800003600000, format_name: 'Air Rifle 60', official: false,
    entrants: [{entry_id: 501, athlete: {public_name: 'A. N.'}, class: 'Junior', left: 1, placed: null},
               {entry_id: 502, athlete: {public_name: 'Sam'}, class: '', left: 1, placed: {lane: 3}},
               {entry_id: 503, athlete: {public_name: 'Done'}, class: '', left: 0, placed: null}],
    matches: [{id: 9, state: 'ready'}]};
  const mc = {status: {user: 'md', role: 'director'}, hosted: [h], matches: [{id: 9, name: 'Thanks', format_name: 'F', state: 'ready', competition_id: null, hosted_code: 'syncmatch1', clock: {}}],
    targets: [{device_id: 't1', lane: 1, name: 'North', in_match: false}, {device_id: 't3', lane: 3, in_match: true}, {device_id: 't9', lane: null}]};
  const html = mcHostedHtml(mc);
  assert(html.includes('Thanks &lt;giving&gt;') && html.includes('everyone together'), 'the match, escaped, and how it starts');
  assert.strictEqual(count(html, /data-act="mchplace"/g), 1, 'only the entrant with a run left and no lane gets a button');
  assert(html.includes('data-hsel="syncmatch1:501"') && html.includes('<option value="t1">Lane 1 · North</option>'), 'free targets with a lane only');
  assert(!html.includes('value="t3"') && !html.includes('value="t9"'), 'not a target in a match, not a spare');
  assert(html.includes('Lane 3') && html.includes('no run left') && html.includes('Junior · 1 run left'), 'where each entrant is');
  assert(html.includes('data-act="mcopen" data-id="9"'), 'its match opens here');
  const ro = mcHostedHtml(Object.assign({}, mc, {status: {user: 'ro', role: 'officer'}}));
  assert(!ro.includes('mchplace'), 'a range officer sees them, the Match Director places them');
  assert.strictEqual(mcHostedHtml({hosted: []}), '', 'nothing hosted: nothing shown');
  const singles = mcList(mc, 'singles');
  assert(singles.startsWith(html) && !singles.includes('<b>Thanks</b>'), 'above the single matches, not among them');
  const official = mcHostedHtml(Object.assign({}, mc, {hosted: [Object.assign({}, h, {official: true})]}));
  assert(!official.includes('mchplace') && official.includes('results official'), 'official results: no more lanes');
  console.log('hosted OK');
}

// the 12 V supply (ESP32 boards, FeT target 0.4.2+): yellow, never a fault colour, when a board runs from USB alone
{
  const {powerLine, dotOn, powerBadge} = X;
  const on = {online: true, power: {volts: 11.9, ok: true, at: null}, fet_target: {esp32: true}};
  const usb = {online: true, power: {volts: 0.8, ok: false, at: null}, fet_target: {esp32: true}};
  assert.strictEqual(dotOn(on), ' on'); assert.strictEqual(dotOn(usb), ' on nopower', 'online without 12 V: the yellow dot');
  assert.strictEqual(dotOn(Object.assign({}, usb, {online: false})), '', 'not reporting: as before');
  assert.strictEqual(dotOn({online: true, power: null}), ' on', 'not measured (the Mega, older firmware): green');
  assert(powerBadge(usb).includes('No 12 V') && powerBadge(on) === '' && powerBadge(Object.assign({}, usb, {online: false})) === '');
  assert(powerLine(on).includes('<b>11.9 V</b>') && !powerLine(on).includes('not connected'));
  assert(powerLine(usb).includes('not connected') && powerLine(usb).includes('0.8 V') && powerLine(usb).includes('connect its 12 V supply'));
  assert(powerLine({online: true, power: null, fet_target: {esp32: false}}).includes('not measured'), 'the Mega says it cannot');
  assert.strictEqual(powerLine({online: true, power: null, fet_target: {esp32: true}}), '', 'an ESP32 board before 0.4.2: nothing');
  assert.strictEqual(powerLine({online: true, power: null}), '', 'the original firmware: nothing');
  assert(/\.dot\.on\.nopower\{background:var\(--warn-line\)\}/.test(html) && !/nopower\{[^}]*(--bad|--last)/.test(html), 'yellow, not red or orange');
  console.log('power OK');
}

// the flash station step by step (as deeptens.com/setup): which target, one step at a time, each with the cards it needs
{
  const {flashPanel, flashWizard, WIZ, wizWatch} = X;
  const ports = [{port: '/dev/ttyUSB0', product: 'USB Serial', hint: 'adapter'}, {port: '/dev/ttyACM0', product: 'Arduino Mega 2560', hint: 'arduino'},
    {port: '/dev/ttyUSB1', product: 'FT232R', hint: 'unknown'}];
  const f = {ports, probes: {'/dev/ttyACM0': {device: 'mega', label: 'Arduino Mega 2560 with freETarget 4.3.0', first_install: true, can_key: false, offer: {sha256: 'cd', version: '0.1.4'}},
    '/dev/ttyUSB0': {device: 'esp8266', label: 'ESP-01S (4 MB flash)', first_install: true, offer: {sha256: 'ab', version: '0.5.0'}}}, job: null, backups: [], server_host: '192.168.1.20'};
  const home = flashPanel(f, {});
  assert(home.includes('data-act="rcwiz" data-k="mega"') && home.includes('data-act="rcwiz" data-k="esp32"') && home.includes('Which one is it?'), 'the way in: which target');
  const at = (k, step, rc) => flashPanel(f, Object.assign({fwiz: {k, step}}, rc || {}));
  assert.strictEqual(WIZ.mega.steps.length, 6); assert.strictEqual(WIZ.esp32.steps.length, 4);
  const m0 = at('mega', 0);
  assert(m0.includes('Step 1 of 6') && m0.includes('What you need') && !m0.includes('data-act="rcmegago"') && !m0.includes('rcwiz" data-k') && /data-act="rcwizstep" data-d="-1" disabled/.test(m0),
    'step 1: what you need, no device cards, no Back');
  const m1 = at('mega', 1);
  assert(m1.includes('data-act="rcmegago" data-port="/dev/ttyACM0"') && m1.includes('/dev/ttyUSB1') && !m1.includes('data-act="rcflashgo"'),
    'connect the Mega: its card, and a port not identified yet; not the WiFi module');
  assert(!m1.includes('id="fs_ssid"'), 'no WiFi form before it is needed');
  const m4 = at('mega', 4);
  assert(m4.includes('data-act="rcflashgo" data-port="/dev/ttyUSB0"') && !m4.includes('rcmegago') && m4.includes('id="fs_ssid"') && count(m4, /id="fs_ssid"/g) === 1 &&
    m4.includes('value="192.168.1.20"'), 'the WiFi module: its card and the WiFi form (once), the Pi\'s address filled in');
  const m5 = at('mega', 5);
  assert(m5.includes('Put it back and test') && m5.includes('data-act="rcwizclose">Done') && !m5.includes('data-d="1"'), 'the last step: Done');
  const e2 = at('esp32', 2, {flashMsg: 'busy <now>'});
  assert(e2.includes('/dev/ttyUSB1') && !e2.includes('/dev/ttyACM0') && e2.includes('id="fs_ssid"') && e2.includes('busy &lt;now&gt;'), 'ESP32: its port, the form, a message');
  const gone = flashPanel(Object.assign({}, f, {ports: [], probes: {}}), {fwiz: {k: 'mega', step: 1}});
  assert(gone.includes('Plug the target') && gone.includes('USB cable into the Pi'), 'nothing plugged in: says what to do');
  const run = flashPanel(Object.assign({}, f, {job: {state: 'running', port: '/dev/ttyACM0', what: 'FeT target 0.1.4', step: 'writing', percent: 40}}), {fwiz: {k: 'mega', step: 2}});
  assert(run.includes('Running now') && run.includes('40 %') && /data-act="rcmegago"[^>]*disabled/.test(run), 'a job: its progress in the step, buttons wait');
  assert(at('mega', 99).includes('Step 6 of 6') && at('mega', -3).includes('Step 1 of 6'), 'a step out of range: kept in range');
  const now = new Date().toISOString(), old = new Date(Date.now() - 600000).toISOString();
  const w = wizWatch([{device_id: 'a', name: 'New-one', online: true, last_seen: now, fet_target: {version: '0.4.2', key_fp: 'x'}, power: {volts: 0.8, ok: false}},
    {device_id: 'b', name: 'Old-one', online: true, last_seen: old}, {device_id: 'c', name: 'Off-one', online: false, last_seen: now}]);
  assert(w.includes('New-one') && w.includes('its key is known here') && w.includes('No 12 V') && !w.includes('Old-one') && !w.includes('Off-one'), 'reporting now: only the last minutes');
  assert(wizWatch([]).includes('Waiting for your target to report'), 'none yet: waiting');
  console.log('flash wizard OK');
}

// a CYD shot monitor at the flash station: FeT Display, the target it shows, no code to type
{
  const {flashPanel, displayRow, displayImages, firmwareTab, WIZ} = X;
  const p = {port: '/dev/ttyUSB2', product: 'USB Serial', hint: 'adapter', adapter: 'CH340'};
  const ts = [{device_id: 'fet-a', name: 'Lane <one>', lane: 1}, {device_id: 'fet-b', name: 'Two', lane: 2}];
  const fresh = {device: 'display', label: 'CYD shot monitor (ESP32-D0WD-V3, 4 MB flash), not FeT Display (first install)', first_install: true,
    configurable: false, offer: {sha256: 'dd', version: '0.2.0'}};
  let h = displayRow(p, fresh, false, false, {data: {targets: ts}});
  assert(h.includes('data-act="rcdisgo" data-port="/dev/ttyUSB2" data-sha="dd"') && h.includes('Install FeT Display 0.2.0'), 'install offered');
  assert(h.includes('the whole chip is erased') && !h.includes('rcdiserase') && !h.includes('rcdiscfg'), 'a first install erases; nothing to configure yet');
  assert(h.includes('<option value="fet-a">') && h.includes('Lane 1') && !h.includes('<one>'), 'the targets to choose, escaped');
  h = displayRow(p, Object.assign({}, fresh, {first_install: false, same: true, configurable: true, running: '0.2.0'}), false, false,
                 {data: {targets: ts}, flashf: {fs_disp_target: 'fet-b'}, disErase: true});
  assert(h.includes('Reinstall FeT Display') && /data-act="rcdiserase" checked/.test(h) && h.includes('data-act="rcdiscfg"'), 'an update: erase is a choice; Configure');
  assert(h.includes('<option value="fet-b" selected>'), 'the chosen target kept across redraws');
  h = displayRow(p, Object.assign({}, fresh, {offer: null, why_not: 'no FeT Display image on this Pi yet'}), true, false, {data: {targets: ts}});
  assert(h.includes('no FeT Display image') && !h.includes('rcdisgo'), 'no image: says so');
  const f = {ports: [p], probes: {'/dev/ttyUSB2': fresh}, job: null, backups: [], server_host: '192.168.1.20'};
  const home = flashPanel(f, {data: {targets: ts}});
  assert(home.includes('data-act="rcdisgo"') && home.includes('id="fs_ssid"') && home.includes('data-k="display"'), 'on the station: the card, the WiFi form, the guide');
  assert.strictEqual(WIZ.display.steps.length, 4);
  const w2 = flashPanel(f, {fwiz: {k: 'display', step: 2}, data: {targets: ts}});
  assert(w2.includes('data-act="rcdisgo"') && w2.includes('id="fs_ssid"') && w2.includes('Install FeT Display and choose its target'), 'the guide\'s install step');
  const other = flashPanel(Object.assign({}, f, {probes: {'/dev/ttyUSB2': {device: 'mega', label: 'Mega'}}}), {fwiz: {k: 'display', step: 1}});
  assert(!other.includes('/dev/ttyUSB2'), 'a Mega is not offered in the display guide');
  assert(displayImages({}).includes('None on this Pi yet') && displayImages({}).includes('data-act="rcdisgh"'), 'images: none, Check GitHub');
  assert(displayImages({dimages: [{version: '0.2.0', size: 1716736, sha256: '0dc3a7f873da'}]}).includes('0.2.0'), 'images listed');
  const fw = firmwareTab({targets: []}, {dimages: [{version: '0.2.0', size: 1716736, sha256: '0dc3a7f873da'}]});
  assert(fw.includes('FeT Display (CYD shot monitor)') && fw.includes('FeT Display, CYD shot monitors'), 'the Firmware tab: a card and its images');
  console.log('display flashing OK');
}

// --- review: the next and previous session (user 2026-11-22: "we need a 'next session' button when reviewing sessions")
{
  const {reviewSiblings, sessionNav} = X;
  const list = [{id: 9}, {id: 7}, {id: 4}];                 // newest first, as the server lists them
  assert.deepStrictEqual(reviewSiblings(list, 7), {prev: 4, next: 9});
  assert.deepStrictEqual(reviewSiblings(list, 9), {prev: 7, next: null}, 'the newest: nothing after it');
  assert.deepStrictEqual(reviewSiblings(list, 4), {prev: null, next: 7}, 'the oldest: nothing before it');
  assert.deepStrictEqual(reviewSiblings([{id: 4}, {id: 9}, {id: 7}], 7), {prev: 4, next: 9}, 'by id, whatever the order');
  assert.deepStrictEqual(reviewSiblings(list, 5), {prev: null, next: null}, 'not in the list');
  const top = sessionNav({count: 1, full_count: 20}, {prev: 4, next: 9});
  assert(/data-act="rgo" data-sid="4"[^>]*>&lsaquo; Previous session/.test(top) && /data-sid="9"[^>]*>Next session/.test(top), 'both ways at the top');
  assert(!/Previous/.test(sessionNav({count: 1, full_count: 20}, {prev: null, next: 9})), 'no previous for the oldest');
  assert.strictEqual(sessionNav({count: 1, full_count: 20}, {prev: null, next: null}), '', 'a single session: nothing');
  assert.strictEqual(sessionNav({count: 19, full_count: 20}, {prev: 4, next: 9}, true), '', 'not yet at the end');
  assert(/data-sid="9"[^>]*>Next session/.test(sessionNav({count: 20, full_count: 20}, {prev: 4, next: 9}, true)), 'at the last shot: next session');
  assert.strictEqual(sessionNav({count: 20, full_count: 20}, {prev: 4, next: null}, true), '', 'the newest: back to live is enough');
  console.log('session navigation OK');
}

// --- Commands sent: what the WiFi module said when the target did not answer (user 2026-11-22)
{
  const {cmdText, cmdTrouble} = X;
  assert.strictEqual(cmdText({status: 'done', result: 'sent', reply: 'ok'}), 'ok');
  assert.strictEqual(cmdText({status: 'done', result: 'sent', reply: 'key_mismatch'}), 'refused: the target has another key');
  assert.strictEqual(cmdText({status: 'sent', result: null, reply: null}), '–', 'on its way');
  assert.strictEqual(cmdText({status: 'done', result: 'sent', reply: null}), '–', 'given to the target, no answer yet');
  assert.strictEqual(cmdText({status: 'done', result: 'already done', reply: null}), 'no answer: its WiFi module ran it before a restart');
  assert.strictEqual(cmdText({status: 'failed', result: 'refused: not a target command line', reply: null}), 'not sent: refused: not a target command line');
  assert.strictEqual(cmdText({status: 'failed', result: null, reply: null}), 'not sent: its WiFi module refused it');
  assert.deepStrictEqual([{reply: 'ok'}, {reply: 'old_command'}, {status: 'done', result: 'sent'}, {status: 'done', result: 'already done'}, {status: 'failed'}].map(cmdTrouble),
                         [false, true, false, true, true]);
  console.log('commands sent OK');
}

// --- Range Control: sights on the lane display (user 2026-11-22: clicks only, never rings; default 4 per ring)
{
  const {sightsSection, clickWords} = X;
  assert.strictEqual(clickWords({x: -2, y: -1}), 'Down 1 click, Left 2 clicks');
  assert.strictEqual(clickWords({x: 3, y: 0}), 'Right 3 clicks');
  assert.strictEqual(clickWords({x: 0, y: 0}), 'No adjustment');
  assert.strictEqual(sightsSection({device_id: 'l1', mode: 'record', sights: null}), '', 'practice only');
  const off = sightsSection({device_id: 'l1', mode: 'practice', sights: null, sights_cpr: 4});
  assert(/id="cpr_l1"[^>]*value="4"/.test(off) && /data-a="start"/.test(off), 'clicks per ring (the lane\'s last, 4) and Sights');
  const est = sightsSection({device_id: 'l1', mode: 'practice', sights: {show: false, ready: true, shots: 5, misses: 0, min_shots: 3, cpr: 8, clicks: null}});
  assert(/value="8"/.test(est) && /data-a="show"/.test(est) && /the shooter estimates/.test(est) && /data-a="group"/.test(est) && /data-a="end"/.test(est));
  const shown = sightsSection({device_id: 'l1', mode: 'practice', sights: {show: true, ready: true, shots: 5, misses: 1, min_shots: 3, cpr: 4, clicks: {x: -2, y: -1}}});
  assert(/Down 1 click, Left 2 clicks/.test(shown) && /data-a="hide"/.test(shown) && /1 missed/.test(shown));
  assert(!/ring/i.test(shown.replace(/Clicks per ring/g, '')), 'nothing but the setting mentions rings');
  const few = sightsSection({device_id: 'l1', mode: 'practice', sights: {show: false, ready: false, shots: 1, misses: 0, min_shots: 3, cpr: 4, clicks: null}});
  assert(/needs 3 shots on paper/.test(few));
  console.log('sights in Range Control OK');
}

// --- the flash station: where an ESP32 board's WiFi side reports, and its saved command number (user 2026-11-22)
{
  const {e32Bridge} = X;
  assert.strictEqual(e32Bridge({port: '/dev/ttyUSB0', bridge: null}), '', 'older firmware: nothing');
  const b = e32Bridge({port: '/dev/ttyUSB0', bridge: {url: 'https://devices.deeptens.com:443', cmd: 51234}});
  assert(/reports to <b>https:\/\/devices\.deeptens\.com:443<\/b>/.test(b) && /51234/.test(b) && /data-act="rce32forget" data-port="\/dev\/ttyUSB0"/.test(b));
  assert(!/rce32forget/.test(e32Bridge({port: 'p', bridge: {url: null, cmd: 0}})) && /no server yet/.test(e32Bridge({port: 'p', bridge: {url: null, cmd: 0}})), 'nothing to forget');
  assert(!/<script/.test(e32Bridge({port: 'p', bridge: {url: '<script>', cmd: 1}})), 'escaped');
  console.log('flash station command number OK');
}
// Every overlay closes with Escape or a click outside it (user 2026-11-29: "That should be the default for any overlay
// we build or have built"): each sheet marks its close button data-dismiss; dismissOverlay runs it.
{
  const src = require('fs').readFileSync(__dirname + '/../fetserver/web/dashboard.html', 'utf8');
  const fns = src.split(/\nfunction /).filter(f => /'<div class="sheet[ "]/.test(f));
  assert(fns.length >= 9, 'the sheets were found: ' + fns.length);
  for (const f of fns) {
    const name = f.slice(0, f.indexOf('('));
    const sheets = (f.match(/'<div class="sheet[ "]/g) || []).length, marks = (f.match(/data-dismiss/g) || []).length;
    assert(marks >= sheets, name + ': every sheet it draws has a data-dismiss button (' + sheets + ' sheets, ' + marks + ' marked)');
  }
  const clicked = [], blurred = [];
  const btn = d => ({disabled: d, click: () => clicked.push(1)});
  const ov = (open, b, holds) => ({classList: {contains: c => c === 'open' && open}, querySelector: q => q === '[data-dismiss]' ? b : null, contains: () => holds});
  global.document = {activeElement: {blur: () => blurred.push(1)}};
  try {
    assert.strictEqual(X.dismissOverlay(ov(true, btn(false), true)), true);
    assert.deepStrictEqual([clicked.length, blurred.length], [1, 1], 'its close button runs; the field being typed in lets go first');
    assert.strictEqual(X.dismissOverlay(ov(false, btn(false), false)), false, 'nothing open: nothing done');
    assert.strictEqual(X.dismissOverlay(ov(true, null, false)), false, 'no close button: stays');
    assert.strictEqual(X.dismissOverlay(ov(true, btn(true), false)), false, 'a disabled close button: stays');
    assert.strictEqual(X.dismissOverlay(null), false);
    assert.strictEqual(clicked.length, 1);
  } finally { delete global.document; }
}
