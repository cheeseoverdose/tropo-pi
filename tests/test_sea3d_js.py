#!/usr/bin/env python3
# test_sea3d_js.py - the sums behind the 3D sea floor's page (pi/sea3d/), in node. geo.js: positions both ways against
# PROJ's, which way the grid leans, and the tide against LINZ's own printed tables, months of which weren't used to work
# it out. pace.js: how many dots a phone draws while the map moves, for a quick phone, a slow one, and one that isn't held
# up by dots. radio.js: a boat that moves smoothly between the radio's answers and never far from where it is, a radio
# that lies still, one that loses its position, the page put away and brought back, the Pi out of reach. reader.js: a
# square read back as it was packed, with holes in it. track.js: where you've been as pieces of line, a day at a time, in
# New Zealand's days; the days a browser keeps, and the Pi's own (the radio's track, the days of it on this map, a day
# deleted). labels.js: a name slides along beside a button and never hops over it. controls.js: a map held by its far edge
# goes at much the same pace as one held in the middle; the way to a place far off goes up, over and down on it. And
# nothing over the map is solid (index.html says why). Needs node; skipped without it.
#
#   python3 -m unittest tests.test_sea3d_js

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
PI = os.path.join(HERE, "..", "pi")
CELLS, EDGE = 512, 6
SIDE = CELLS + 1 + 2 * EDGE
STEP, OFFSET, NONE = (0.01, 0.01, 0.01, 0.02, 0.02, 0.02), (299, 299, 299, 600, 600, 600), 65535


def pack(h, kind, level):
    """A square of the map as its file is: h metres (NaN: nothing there), kind what each cell is, both SIDE x SIDE"""
    n = np.where(np.isfinite(h), np.round((np.nan_to_num(h) + OFFSET[level]) / STEP[level]), NONE).astype(np.int64)
    up = np.vstack([np.zeros((1, SIDE), np.int64), n[:-1]])
    d = n - up
    left = np.hstack([d[:, :1], np.diff(d, axis=1)])
    left = (left + 32768) % 65536 - 32768               # (the reader's sums are 16 bits wide, and go round)
    z = np.where(left < 0, -2 * left - 1, 2 * left) % 65536
    im = np.vstack([z >> 8, z & 255, kind]).astype(np.uint8)
    f = io.BytesIO()
    Image.fromarray(im, "L").save(f, "PNG")
    return f.getvalue()


def node(script, *args):
    """What a script says, as JSON"""
    r = subprocess.run(["node", "-e", script, PI, *args], capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise AssertionError(r.stderr[-3000:])
    return json.loads(r.stdout)


HEAD = r"""
const fs = require("fs"), path = require("path"), args = process.argv.slice(1), lib = f => path.join(args[0], "sea3d", f);
const { Geo, Tide } = require(lib("geo.js"));
"""


@unittest.skipUnless(shutil.which("node"), "node not found")
class TestGeo(unittest.TestCase):
    # WGS84 latitude and longitude, UTM zone 60 south east and north, by PROJ
    PROJ = [[-37.2829, 176.2529, 433772.559, 5873482.302], [-37.3222, 176.2208, 430962.911, 5869099.334],
            [-37.2, 176.35, 442317.050, 5882742.777], [-36.8485, 174.7633, 300578.738, 5919598.794],
            [-41.2866, 174.7756, 313731.108, 5427040.405], [-37.787, 175.279, 348459.079, 5816422.583],
            [-37.0, 177.0, 500000.000, 5905127.630], [-38.6, 178.3, 613202.511, 5726809.033]]

    def test_positions(self):
        r = node(HEAD + r"""
const rows = JSON.parse(args[1]); let xy = 0, ll = 0, lean = 0;
for (const [la, lo, x, y] of rows) {
  const q = Geo.toXY(la, lo), b = Geo.toLL(x, y), n = Geo.toXY(la + 0.001, lo);
  xy = Math.max(xy, Math.hypot(q[0] - x, q[1] - y));
  ll = Math.max(ll, Math.abs(b[0] - la), Math.abs(b[1] - lo));
  lean = Math.max(lean, Math.abs(Math.atan2(n[0] - q[0], n[1] - q[1]) + Geo.lean(la, lo)));
}
const edge = Geo.toXY(-35.999999999, 175.9999999995);
console.log(JSON.stringify({ xy, ll, lean, text: Geo.text(433772.559, 5873482.302), east: Geo.text(312345, 5900000), round: Geo.text(...edge) }));
""", json.dumps(self.PROJ))
        self.assertLess(r["xy"], 0.002)             # metres
        self.assertLess(r["ll"], 2e-8)              # degrees: 2 mm
        self.assertLess(r["lean"], 2e-5)            # radians: a thousandth of a degree
        self.assertEqual(r["text"], "37°16.974′S  176°15.174′E")
        self.assertRegex(r["east"], r"^37°0\d\.\d{3}′S  174°\d\d\.\d{3}′E$")
        self.assertEqual(r["round"], "36°00.000′S  176°00.000′E")      # (never 35°60.000′)

    def test_tides(self):
        """The highs and lows at Tauranga against LINZ's table, the constants being the ones the Pi's map has"""
        tides, ref = os.path.join(HERE, "sea3d_tides.json"), os.path.join(HERE, "sea3d_tide_ref.json")
        with open(tides, "rb") as f, open(os.path.join(PI, "maps", "sea3d.json"), encoding="utf-8") as g:
            self.assertEqual(json.load(g)["files"]["tides.json"][1], hashlib.sha256(f.read()).hexdigest())
        r = node(HEAD + r"""
Tide.load(JSON.parse(fs.readFileSync(args[1]))); const H = 3600e3; let t = 0, h = 0, n = 0, wrong = 0;
for (const [at, m] of JSON.parse(fs.readFileSync(args[2])).rows) {
  const ms = at * 1000, q = Tide.turns(ms - 3 * H, ms + 3 * H).sort((a, b) => Math.abs(a.t - ms) - Math.abs(b.t - ms))[0];
  t = Math.max(t, Math.abs(q.t - ms) / 60000); h = Math.max(h, Math.abs(q.h - m)); n++; if (q.high !== (m > 1.13)) wrong++;
}
// A month of minutes at the open coast: no jump, always between the turns said to come
let jump = 0, last = null, bad = 0, high = -9, low = 9;
for (let ms = Date.UTC(2027, 0, 5); ms < Date.UTC(2027, 1, 4); ms += 60000) {
  const q = Tide.at(ms);
  if (!q.known || q.next.t <= ms || q.after.t <= q.next.t || q.rising !== q.next.high || q.next.high === q.after.high) bad++;
  if (last !== null) jump = Math.max(jump, Math.abs(q.h - last));
  last = q.h; high = Math.max(high, q.h); low = Math.min(low, q.h);
}
const here = Tide.at(Date.UTC(2027, 0, 5)), there = Tide.turns(Date.UTC(2027, 0, 4, 18), Date.UTC(2027, 0, 5, 12)).find(q => q.high === here.next.high && Math.abs(q.t - here.next.t) < H);
Tide.load({}); const none = Tide.at(Date.now()), never = Tide.at(NaN);
console.log(JSON.stringify({ t, h, n, wrong, jump, bad, high, low, none, never, early: (there.t - here.next.t) / 60000,
  range: (here.next.h - 1.1) / (there.h - 1.13) }));
""", tides, ref)
        self.assertGreater(r["n"], 200)
        self.assertEqual((r["wrong"], r["bad"]), (0, 0))
        self.assertLess(r["t"], 3.0)                # minutes
        self.assertLess(r["h"], 0.09)               # metres, 0.05 of it the table's own rounding
        self.assertLess(r["jump"], 0.01)            # metres in a minute
        self.assertTrue(1.8 < r["high"] < 2.4 and -0.2 < r["low"] < 0.4, r)
        # Moturiki, as LINZ says to work it out: high water 23 minutes earlier, or low water 17, 1.18 times as far
        self.assertLess(min(abs(r["early"] - 23), abs(r["early"] - 17)), 0.05)
        self.assertAlmostEqual(r["range"], 1.18, 4)
        self.assertEqual((r["none"], r["never"]), ({"h": 1.1, "known": False},) * 2)


@unittest.skipUnless(shutil.which("node"), "node not found")
class TestPace(unittest.TestCase):
    SCRIPT = HEAD + r"""
const Pace = require(lib("pace.js"));
// A phone that takes base + dots * full ms for a picture, on a screen that shows one every 16.7 ms; the map moves for a
// while, rests, and moves again -> [the dots after each second of moving, how often they changed]
function phone(base, full, seconds, kept = 0) {
  const p = new Pace(kept), out = []; let t = 1000, changes = 0;
  for (let s = 0; s < seconds; s += 5) {
    p.start();
    for (const end = t + 5000; t < end;) {
      const ms = base + full * p.scale ** 2;
      t += Math.max(1, Math.ceil(ms / 16.67 - 0.02)) * 16.67;
      if (p.tick(t)) changes++;
    }
    out.push(p.scale); t += 800;
  }
  return { out, changes, end: p.scale, i: p.i };
}
console.log(JSON.stringify({ quick: phone(3, 9, 60), slow: phone(4, 24, 120), slower: phone(4, 60, 60), other: phone(40, 2, 60),
  kept: phone(4, 24, 10, 3), odd: [new Pace(99).i, new Pace(-1).i, new Pace("x").i, new Pace(undefined).i] }));
"""

    def test_dots(self):
        r = node(self.SCRIPT)
        self.assertEqual((r["quick"]["end"], r["quick"]["changes"]), (1, 0))        # it keeps up: every dot, always
        self.assertLessEqual(r["slow"]["out"][0], 0.7)                              # settled within five seconds
        self.assertTrue(all(0.48 <= v <= 0.84 for v in r["slow"]["out"]), r["slow"])
        self.assertLessEqual(r["slow"]["changes"], 16)                              # and not for ever trying again
        self.assertEqual(r["slower"]["end"], 0.48)
        self.assertEqual(r["other"]["end"], 1)          # fewer dots don't help it: a fine picture then
        self.assertLessEqual(r["other"]["changes"], 6)
        self.assertLessEqual(r["kept"]["out"][0], 0.7)                              # right from the start the next time
        self.assertEqual(r["odd"], [4, 0, 0, 0])


@unittest.skipUnless(shutil.which("node"), "node not found")
class TestRadio(unittest.TestCase):
    HEAD = HEAD + r"""
global.Geo = Geo; const Radio = require(lib("radio.js"));
let clock = 0; const M = { cx: 433900, cy: 5873000 }, told = [], R = () => new Radio(null, f => told.push(f), M);
// (somewhere off the island, in metres on the map) as the Pi would say it
const say = (x, y, kmh, course, age = 0.3, more = {}) => { const [lat, lon] = Geo.toLL(x + M.cx, y + M.cy);
  return { state: "connected", live: true, age, fix: { lat, lon, speed_kmh: kmh, course, sats: 9, hdop: 1 }, ...more }; };
let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
"""

    def test_under_way(self):
        """22 km/h, turning, an answer every second or so, some late: smooth, and close to where it is"""
        r = node(self.HEAD + r"""
const r = R(), v = 22 / 3.6; let truth = { x: 1000, y: -2000 }, course = 40, next = 0, last = null, worst = 0, back = 0, jerk = 0, n = 0, was = null;
const trail = [];
for (let ms = 0; ms < 90000; ms += 16) {
  if (ms > 30000 && ms < 40000) course += 6 * 0.016;                         // a turn of 60 degrees in ten seconds
  const a = course * Math.PI / 180; truth = { x: truth.x + v * Math.sin(a) * 0.016, y: truth.y + v * Math.cos(a) * 0.016 };
  trail.push({ ms, ...truth, course });
  if (ms >= next) {                                                          // read by the Pi up to a second ago
    const old = trail[Math.max(0, trail.length - 1 - Math.floor(rnd() * 60))], g = [rnd() - 0.5, rnd() - 0.5];
    r.hear(say(old.x + g[0], old.y + g[1], 22, Math.round(old.course + Geo.lean(-37.3, 176.26) * 180 / Math.PI), (ms - old.ms) / 1000), ms);
    next = ms + 800 + rnd() * 500;
  }
  const on = r.step(ms, 0.016); if (!on) throw new Error("stopped at " + ms);
  if (ms > 4000) {
    worst = Math.max(worst, Math.hypot(r.at.x - truth.x, r.at.y - truth.y));
    const d = [r.at.x - last.x, r.at.y - last.y], h = r.at.heading; if (d[0] * Math.sin(h) + d[1] * Math.cos(h) < -0.002) back++;
    const s = Math.hypot(...d) / 0.016; if (was !== null) jerk = Math.max(jerk, Math.abs(s - was)); was = s; n++;
  }
  last = { x: r.at.x, y: r.at.y };
}
console.log(JSON.stringify({ worst, back, jerk, n, heading: r.at.heading * 180 / Math.PI, course }));
""")
        self.assertLess(r["worst"], 5.5)            # metres, 0.7 of them the wobble it was given
        self.assertEqual(r["back"], 0)
        self.assertLess(r["jerk"], 4)               # metres a second from one picture to the next
        self.assertAlmostEqual(r["heading"], r["course"], delta=1.5)

    def test_lying_still(self):
        """No picture is asked for between the answers, and a slow drift isn't taken for a course"""
        r = node(self.HEAD + r"""
const r = R(); let asked = 0; const h = [];
for (let s = 0; s < 60; s++) {
  r.hear(say(500 + rnd() * 2, 500 + rnd() * 2, s % 7 ? 1 : 2, Math.floor(rnd() * 360)), s * 1000);
  for (let k = 1; k < 5; k++) if (r.step(s * 1000 + k * 100, 0.1)) asked++;
  h.push(r.at.heading);
}
const off = Math.hypot(r.at.x - r.fix.x, r.at.y - r.fix.y);
r.hear(say(530, 500, 0, null), 61000); const glide = []; for (let k = 1; k < 80; k++) glide.push(r.step(61000 + k * 50, 0.05));
console.log(JSON.stringify({ asked, off, heads: h.filter(v => v !== null).length, glides: glide[0], ends: glide[78], x: r.at.x }));
""")
        self.assertEqual((r["asked"], r["off"], r["heads"]), (0, 0, 0))
        self.assertTrue(r["glides"])                # 30 m: seen to go there
        self.assertFalse(r["ends"])
        self.assertAlmostEqual(r["x"], 530, delta=0.5)

    def test_lost_and_found(self):
        r = node(self.HEAD + r"""
const r = R(), out = {}; r.hear(say(0, 0, 36, 90), 1000);
for (let ms = 1000; ms < 12000; ms += 50) r.step(ms, 0.05);
out.halted = [r.at.x, r.step(12000, 0.05)];                                        // no answer since: it doesn't sail on for ever
r.hear({ state: "connected", live: false, age: 20, fix: null }, 21000); out.lost = [r.live, r.state, r.fix.sats, Math.round(r.age(21000))];
told.length = 0; r.hear(say(4000, 0, 36, 90), 600000); r.step(600000, 0.05); out.back = [r.live, Math.round(r.at.x), told.slice()];
r.hear(say(4000, 0, 36, 90, 1.3), 601000); out.same = told[1];                     // the same position again: nothing new
r.hear({ state: "no cable", live: false, age: 3, fix: say(4000, 0, 36, 90).fix }, 603000); out.unplugged = [r.live, r.state];
for (let i = 0; i < 2; i++) r.hear(null, 604000 + i); out.once = r.state; r.hear(null, 606000); out.gone = [r.live, r.state];
r.hear(say(4100, 0, 36, 90), 607000); out.again = [r.live, r.state, r.misses];
const e = R(); e.hear({ state: "off", live: false, age: null, fix: null }, 0); out.never = [e.live, e.state, e.fix, e.at, e.step(100, 0.1), e.age(5) === Infinity];
console.log(JSON.stringify(out));
""")
        self.assertAlmostEqual(r["halted"][0], 40, delta=2)     # four seconds at 10 m/s
        self.assertFalse(r["halted"][1])
        self.assertEqual(r["lost"], [False, "connected", 9, 20])
        self.assertEqual((r["back"][0], r["back"][2]), (True, [True]))
        self.assertAlmostEqual(r["back"][1], 4003, delta=1)     # there at once, not across the whole map
        self.assertFalse(r["same"])
        self.assertEqual(r["unplugged"], [False, "no cable"])
        self.assertEqual((r["once"], r["gone"], r["again"]), ("no cable", [False, "lost"], [True, "connected", 0]))
        self.assertEqual(r["never"], [False, "off", None, None, False, True])


@unittest.skipUnless(shutil.which("node"), "node not found")
class TestHand(unittest.TestCase):
    """What a finger on the map does, on a phone 393 points wide with 692 of map"""
    HEAD = r"""
const fs = require("fs"), path = require("path"), vm = require("vm"), dir = path.join(process.argv[1], "sea3d");
globalThis.document = { createElement: () => ({ getContext: () => ({ measureText: t => ({ width: 7 * t.length }) }) }) };
vm.runInThisContext(["view.js", "labels.js", "controls.js"].map(f => fs.readFileSync(path.join(dir, f), "utf8")).join("\n") +
  "\nglobalThis.View = View; globalThis.Labels = Labels; globalThis.Controls = Controls;");
const W = 393, H = 692;
"""

    def test_a_name_beside_a_button(self):
        r = node(self.HEAD + r"""
const L = Object.create(Labels.prototype); L.w = W;
const half = 50, most = 60, button = [10, 100, 135, 150], other = [240, 90, 330, 130], room = (x, was, aim, boxes = [button]) => L.room(boxes, x, half, 110, 130, most, was, aim);
const out = { clear: room(250, 0), under: L.room([button], 60, half, 160, 180, most, 0), edge: room(380, 0), none: room(60, 0), pair: room(188, 0, 0, [button, other]) };
// carried to the left past the button a point at a time: it stays beside it, and only ever moves as far as the map does
let was = 0, worst = 0, touched = 0, steps = 0;
for (let x = 250; x > 100; x--) {
  const s = room(x, was);
  if (s === null) break;
  if (x + s - half < button[2] - 1e-9) touched++;
  worst = Math.max(worst, Math.abs(s - was)); was = s; steps++;
}
console.log(JSON.stringify({ ...out, worst, touched, steps, last: was,
  side: L.room([[180, 100, 220, 150]], 201, 30, 110, 130, 90, -51, 0), other: L.room([[180, 100, 220, 150]], 201, 30, 110, 130, 90, 0, 0) }));
""")
        self.assertEqual((r["clear"], r["under"], r["none"]), (0, 0, None))     # nothing in its way, the button above it, no room
        self.assertEqual(r["edge"], 393 - 50 - 1 - 380)                         # all of it on the screen
        self.assertEqual(r["pair"], 0)                                          # just between two of them
        self.assertEqual((r["worst"], r["touched"], r["last"]), (1, 0, 60))
        self.assertGreater(r["steps"], 100)
        self.assertEqual((r["side"], r["other"]), (-51, 49))                    # it doesn't change sides for a trifle

    def test_a_drag_by_the_horizon(self):
        r = node(self.HEAD + r"""
const v = Object.create(View.prototype), out = []; Object.assign(v, { lift: 0, cv: {} }); v.size(W, H, 1);
for (const [dist, tilt] of [[6500, 1.12], [13200, 0.85], [900, 1.48], [40000, 1.1], [5000, 0.2]]) {
  v.cam = { x: 0, y: 0, z: -20, dist, yaw: 0.3, tilt };
  const c = Object.create(Controls.prototype); c.v = v;
  // how far ten points of a finger move the map, up or down and sideways, from the middle to the top of the screen
  const stride = (y, dx, dy) => { const a = c.level(196, y, -20), b = c.level(196 + dx, y + dy, -20); return Math.hypot(a[0] - b[0], a[1] - b[1]); };
  const up = stride(H / 2, 0, 10), side = stride(H / 2, 10, 0); let most = 0, wide = 0, jump = 0, last = up;
  for (let y = H / 2 - 5; y >= 0; y -= 5) { const s = stride(y, 0, 10); most = Math.max(most, s / up); wide = Math.max(wide, stride(y, 10, 0) / side); jump = Math.max(jump, Math.abs(s - last) / up); last = s; }
  out.push([most, wide, jump]);
}
console.log(JSON.stringify(out));
""")
        for most, wide, jump in r:
            self.assertLess(most, 3.2)
            self.assertLess(wide, 2.8)
            self.assertLess(jump, 0.25)                 # and nowhere does its pace leap

    def test_the_way_to_a_wreck(self):
        r = node(self.HEAD + r"""
const out = [], views = { mayor: { x: 250, y: -350, z: -120, dist: 13200, yaw: 0.42, tilt: 0.85 }, taioma: { x: 15226, y: -40162, z: -50, dist: 260, yaw: 0.6, tilt: 0.95 },
  buffalo: { x: -49393, y: 50596, z: 0, dist: 2800, yaw: 3.9, tilt: 0.95 }, near: { x: 15300, y: -40100, z: -50, dist: 300, yaw: 0.6, tilt: 0.95 }, all: { x: 0, y: 0, z: 0, dist: 430000, yaw: 0, tilt: 0.2 } };
for (const [a, b] of [["mayor", "taioma"], ["taioma", "buffalo"], ["buffalo", "mayor"], ["taioma", "near"], ["taioma", "all"], ["all", "taioma"]]) {
  const c = Object.create(Controls.prototype), to = views[b], from = views[a]; c.v = { cam: { ...from } }; c.calm = () => false;
  let ms = 0, fast = 0, closer = 0, top = 0, first = null, was = { ...from };
  c.go = (t, f) => { ms = t; const n = Math.round(t / 16.7); for (let i = 0; i <= n; i++) { const k = i / n; f(k < 0.5 ? 4 * k * k * k : 1 - Math.pow(2 - 2 * k, 3) / 2); const q = c.v.cam;
    if (!first) first = Math.hypot(q.x - from.x, q.y - from.y) + Math.abs(q.dist - from.dist);
    fast = Math.max(fast, Math.hypot(q.x - was.x, q.y - was.y) / Math.min(q.dist, was.dist)); closer = Math.max(closer, Math.abs(Math.log(q.dist / was.dist))); top = Math.max(top, q.dist); was = { ...q }; } };
  c.travel(to); const q = c.v.cam, turn = Math.abs(Math.sin((q.yaw - to.yaw) / 2));
  out.push({ way: a + " to " + b, ms, fast, closer, first, top, far: Math.hypot(to.x - from.x, to.y - from.y), off: Math.hypot(q.x - to.x, q.y - to.y, q.z - to.z, q.dist - to.dist, q.tilt - to.tilt) + turn });
}
console.log(JSON.stringify(out));
""")
        for q in r:
            with self.subTest(q["way"]):
                self.assertLess(q["first"], 0.01)       # it starts where the view is, and ends where it should
                self.assertLess(q["off"], 1e-6)
                self.assertLess(q["fast"], 0.2)         # and nothing on the screen rushes by
                self.assertLess(q["closer"], 0.25)
                self.assertTrue(900 <= q["ms"] <= 2600)
        self.assertTrue(0.6 * r[0]["far"] < r[0]["top"] < 1.4 * r[0]["far"])    # from far enough off to see both ends of the way
        self.assertLess(r[3]["top"], 301)                                       # but straight there where it isn't far

    def test_the_shore(self):
        """The shore's lines for the graphics chip: whole close in, simpler from farther off and never further out than that
        allows, an open one (a 0 first) left open; in parts that say where they lie"""
        r = node(self.HEAD.replace('["view.js"', '["terrain.js", "view.js"') + r"""
const box = (x, y, side) => [[x, y], [x + side, y], [x + side, y + side], [x, y + side]], open = [0];
for (let i = 0; i <= 600; i++) open.push([434900 + 100 * i, 5874000 + 60 * Math.sin(i / 2) + 900 * Math.sin(i / 40)]);
const sets = View.coast([box(433900, 5873000, 300), box(440000, 5880000, 5000), open], 2.4, { width: 1.7 }), out = [];
const mid = eval("vm.runInThisContext('[SCENE.cx, SCENE.cy]')"), way = open.slice(1).map(p => [p[0] - mid[0], p[1] - mid[1]]);
for (const s of sets) {
  let off = 0, gap = 0, outside = 0, joined = 0; const d = s.data, n = d.length / 6;
  for (let k = 0; k < n; k++) if (k && d[6 * k] === d[6 * k - 3] && d[6 * k + 1] === d[6 * k - 2]) joined++;
  for (const [first, many, w, so, e, no] of s.parts) for (let k = first; k < first + many; k++) for (const o of [0, 3]) {
    const x = d[6 * k + o], y = d[6 * k + o + 1]; if (x < w - 1 || x > e + 1 || y < so - 1 || y > no + 1) outside++; }
  // how far each place of the open line is from what is drawn of it
  for (const [x, y] of way) { let near = 1e9; for (let k = 0; k < n; k++) { const ax = d[6 * k], ay = d[6 * k + 1], dx = d[6 * k + 3] - ax, dy = d[6 * k + 4] - ay, l = dx * dx + dy * dy;
    const q = l ? Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / l)) : 0; near = Math.min(near, Math.hypot(x - ax - q * dx, y - ay - q * dy)); } off = Math.max(off, near); }
  out.push({ n, parts: s.parts.reduce((a, p) => a + p[1], 0), most: Math.max(...s.parts.map(p => p[1])), off, outside, joined, from: s.from, upto: s.upto, width: s.width, high: d[2] });
}
console.log(JSON.stringify(out));
""")
        self.assertEqual(r[0]["n"], 4 + 4 + 600)                    # the two rings closed, the open one not
        self.assertEqual([q["from"] for q in r[1:]], [q["upto"] for q in r[:-1]])       # always one of them, whatever the distance
        for q, most, rings in zip(r, (0.1, 110, 380, 800), (2, 1, 1, 1)):       # (300 m of an islet is too small to see from 90 km)
            self.assertEqual((q["parts"], q["outside"], q["width"]), (q["n"], 0, 1.7))
            self.assertLessEqual(q["off"], most + 0.1)
            self.assertLessEqual(q["most"], 128)
            self.assertEqual(q["joined"], q["n"] - rings - 1)       # each line's pieces run on from one to the next
            self.assertAlmostEqual(q["high"], 2.4, places=5)
        self.assertEqual(sorted((q["n"] for q in r), reverse=True), [q["n"] for q in r])
        self.assertLess(r[1]["n"], r[0]["n"] / 8)

    def test_nothing_solid_over_the_map(self):
        with open(os.path.join(PI, "sea3d", "index.html"), encoding="utf-8") as f:
            page = f.read()
        glass = re.search(r"--glass:rgba\(([^)]*)\)", page).group(1)
        self.assertLess(float(glass.split(",")[3]), 1)
        for name in (r"\.sheet", r"#card\.top"):
            rule = re.search(name + r" \{([^}]*)\}", page).group(1)
            self.assertLess(float(re.search(r"background:rgba\(([^)]*)\)", rule).group(1).split(",")[3]), 1, name)
        self.assertIn("::-webkit-scrollbar { width:10px; background:transparent; }", page)


@unittest.skipUnless(shutil.which("node"), "node not found")
class TestReader(unittest.TestCase):
    def test_a_square(self):
        y, x = np.mgrid[0:SIDE, 0:SIDE].astype(np.float64)
        h = -60 + 40 * np.sin(x / 37) * np.cos(y / 29) + 0.03 * x
        h[200:260, 100:180] = np.nan                    # nothing measured
        kind = np.where(h > -40, 2, 1)
        kind[0:140, 300:460] = 16 + 25                  # five metres of bush
        kind[~np.isfinite(h)] = 0
        png = pack(h, kind, 1)
        want = np.where(np.isfinite(h), np.round((np.nan_to_num(h) + 299) / 0.01), NONE).astype(np.uint16)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name, data in (("png", png), ("h", want.tobytes()), ("k", kind.astype(np.uint8).tobytes())):
            with open(os.path.join(tmp.name, name), "wb") as f:
                f.write(data)
        r = node(r"""
const fs = require("fs"), path = require("path"), args = process.argv.slice(1), Sq = require(path.join(args[0], "sea3d", "reader.js"));
const file = n => Uint8Array.from(fs.readFileSync(path.join(args[1], n)));
(async () => {
  const b = file("png"), q = Sq.heights(await Sq.bytes(b.buffer), 1, 0.01, 299);
  const want = new Uint16Array(file("h").buffer), kind = file("k");
  let wrong = 0, moved = 0; for (let i = 0; i < want.length; i++) { if (q.h[i] !== want[i] || q.k[i] !== kind[i]) wrong++;
    if (want[i] !== 65535) moved = Math.max(moved, Math.abs(q.even[i] - want[i]) / 100); else if (q.even[i] !== 65535) wrong++; }
  const bush = q.lean[4 * (100 * 525 + 400) + 3], refused = [];
  for (const bad of [b.slice(0, 900), new TextEncoder().encode("nothing like it, not at all, nothing at all"), b.slice(0, b.length - 4000)]) {
    try { await Sq.bytes(bad.buffer); refused.push(false); } catch (e) { refused.push(true); }
  }
  console.log(JSON.stringify({ n: q.h.length, wrong, moved, bush, holes: Array.from(q.holes), mm: Array.from(q.mm), off: Array.from(q.off), refused }));
})();
""", tmp.name)
        self.assertEqual((r["n"], r["wrong"]), (SIDE * SIDE, 0))
        self.assertLessEqual(r["moved"], 0.2 + 0.006)       # the lines' own depths: never further out than the survey's
        self.assertEqual(r["bush"], 25)
        self.assertEqual(r["refused"], [True] * 3)
        # Its sixteen parts, 128 cells to a side, from the north-west: the lowest and highest, and which have holes
        inner = want[EDGE:-EDGE, EDGE:-EDGE]
        for p in range(16):
            part = inner[p // 4 * 128:p // 4 * 128 + 129, p % 4 * 128:p % 4 * 128 + 129]
            real = part[part != NONE]
            self.assertLessEqual(r["mm"][2 * p], real.min() + 21)
            self.assertGreaterEqual(r["mm"][2 * p + 1], real.max() - 21)
            self.assertEqual(bool(r["holes"][p]), bool((part == NONE).any()), p)
            of = r["off"][4 * p:4 * p + 4]
            self.assertLess(of[0], of[3])                   # a coarser mesh strays further

    def test_the_plain_map(self):
        """Round the surveys, sea whose depth isn't known (252) and land whose height isn't (251): the heights they have stay as
        they are to the last step, no bush comes of their kinds, and the parts of a square they are in are drawn with those
        that have holes (view.js, shaders.js: HOLES)"""
        y, x = np.mgrid[0:SIDE, 0:SIDE]
        h = np.where((x // 3 + y // 3) % 2, -60.0, -40.0)
        kind = np.full((SIDE, SIDE), 252)
        kind[:, EDGE + 256:] = 11                       # the east half surveyed, after a fashion
        kind[EDGE + 384:, EDGE + 384:] = 251            # and one part of it land
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with open(os.path.join(tmp.name, "png"), "wb") as f:
            f.write(pack(h, kind, 4))
        r = node(r"""
const fs = require("fs"), path = require("path"), args = process.argv.slice(1), Sq = require(path.join(args[0], "sea3d", "reader.js"));
(async () => {
  const q = Sq.heights(await Sq.bytes(Uint8Array.from(fs.readFileSync(args[1])).buffer), 7, 0.02, 600); let moved = 0, evened = 0, bush = 0;
  for (let i = 0; i < q.h.length; i++) { const plain = q.k[i] > 250; if (q.even[i] !== q.h[i]) { if (plain) moved++; else evened++; } bush = Math.max(bush, q.lean[4 * i + 3]); }
  console.log(JSON.stringify({ moved, evened, bush, holes: Array.from(q.holes), mm: Array.from(q.mm) }));
})();
""", os.path.join(tmp.name, "png"))
        self.assertEqual((r["moved"], r["bush"]), (0, 0))
        self.assertGreater(r["evened"], 60000)
        # (a part has the first row and column of the next ones too)
        self.assertEqual(r["holes"], [1, 1, 0, 0, 1, 1, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1])
        self.assertTrue(all(b > a for a, b in zip(r["mm"][::2], r["mm"][1::2])))        # they have ground to draw all the same

    def test_old_sonar(self):
        """The shipping lane's old sonar (254) is noisy in deep water: there its lines are evened out over further than a newer survey's (1), and may move by more;
        in the shallows it is treated much as they are. The depths themselves stay as they are, and none of it counts as bush"""
        y, x = np.mgrid[0:SIDE, 0:SIDE].astype(np.float64)
        noise = np.random.default_rng(4).normal(0, 1.5, (SIDE, SIDE))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        left = {}
        for name, deep, kind in (("deep", 500, 254), ("newer", 500, 1), ("shallow", 40, 254)):
            floor = -deep - 0.2 * x
            with open(os.path.join(tmp.name, name), "wb") as f:
                f.write(pack(np.clip(floor + noise, -599, -1), np.full((SIDE, SIDE), kind), 4))
            r = node(r"""
const fs = require("fs"), path = require("path"), args = process.argv.slice(1), Sq = require(path.join(args[0], "sea3d", "reader.js"));
(async () => {
  const q = Sq.heights(await Sq.bytes(Uint8Array.from(fs.readFileSync(args[1])).buffer), 4, 0.02, 600); let s = 0, n = 0, bush = 0, most = 0;
  for (let y = 60; y < 460; y++) for (let x = 60; x < 460; x++) { const i = y * 525 + x, d = q.even[i] * 0.02 - 600 + Number(args[2]) + 0.2 * x; s += d * d; n++; bush = Math.max(bush, q.lean[4 * i + 3]);
    most = Math.max(most, Math.abs(q.even[i] - q.h[i]) * 0.02); }
  console.log(JSON.stringify({ left: Math.sqrt(s / n), bush, most, raw: q.h[60 * 525 + 60] * 0.02 - 600 }));
})();
""", os.path.join(tmp.name, name), str(deep))
            self.assertEqual(r["bush"], 0)
            self.assertAlmostEqual(r["raw"], floor[60, 60] + noise[60, 60], delta=0.011)
            left[name] = r
        self.assertLess(left["deep"]["left"], 0.2)          # metres, of the 1.5 m there was
        self.assertGreater(left["newer"]["left"], 0.7)
        self.assertLessEqual(left["newer"]["most"], 0.61)
        self.assertLessEqual(left["shallow"]["most"], 0.2 + 0.008 * 160)


@unittest.skipUnless(shutil.which("node"), "node not found")
class TestWorld(unittest.TestCase):
    """terrain.js, shaders.js and labels.js as the page has them, one after another in one place: a map that says how
    big it is, and the colours it can be shown in"""
    SCRIPT = r"""
const fs = require("fs"), path = require("path"), vm = require("vm"), args = process.argv.slice(1);
const box = { screen: { width: 390, height: 844 }, performance, console, document: { createElement: () => ({ getContext: () => ({}) }) } };
vm.createContext(box);
for (const f of ["terrain.js", "shaders.js", "labels.js", "controls.js"]) vm.runInContext(fs.readFileSync(path.join(args[0], "sea3d", f), "utf8"), box, { filename: f });
const run = s => vm.runInContext(s, box);
const out = { before: run("({ levels: LEVELS, side: SCENE.side, steps: STEP.length, mid: MID(), open: !!SCENE.open })") };
out.sets = run("Object.fromEntries(Object.entries(COLOURS).map(([k, c]) => [k, { name: c.name, keys: Object.keys(c).sort(), ink2: Object.keys(c.ink2).sort(), tints: c.tints.length, edges: c.edges.length, lit: c.lit.length, sky: c.sky }]))");
out.first = run("PAL.name");
run("setColours('sharp')"); out.sharp = run("PAL.name");
run("setColours('no such set')"); out.other = run("PAL.name");
out.looks = run("Object.values(Labels.LOOK).every(l => l[0] in PAL.ink2)");
out.shader = run("ground(false).includes('uSky') && !ground(true).includes('NIGHT')");
run("setWorld(undefined)"); out.same = run("LEVELS") === out.before.levels;
// (the map grew to the west and the south once: its squares' names count from where its corner was, 524,288 m in)
run("setWorld({ x: -245760, y: 5242880, side: 1048576, from: 524288, levels: 12, cx: 433900, cy: 5873000, step: [0.01, 0.01, 0.01, 0.02, 0.02, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1], offset: [299, 299, 299, 600, 600, 4000.05, 4000.05, 4000.05, 4000.05, 4000.05, 4000.05, 4000.05], top: 2800 })");
out.after = run("({ levels: LEVELS, side: SCENE.side, steps: STEP.length, mid: MID(), open: !!SCENE.open, top: SCENE.top })");
// Mayor Island's own 32 m square, and a 2 m square of the Coromandel survey, where the bigger map has them
out.tiles = run(`(() => { const t = Object.create(Terrain.prototype); t.tiles = []; t.grid = STEP.map(() => ({ i: 0, j: 0, w: 0, h: 0, t: [] }));
  t.index([[11, 0, 0, -3300, 2550], [10, 0, 0, -3300, 1550], [10, -1, -1, -60, 2550], [7, -5, -3, -60, 900], [7, -1, 0, -60, 90], [5, 9, 6, -226, 355], [1, 135, 125, -80, -40], [2, 116, 39, -353.67, 284.44], [2, 115, 39, -177.06, 321.75], [4, 11, 18, 21.34, 723.23], [1, 5, 5, -299, 356.34]]);
  const at = (l, x, y) => { const q = t.under(l, x, y); return q ? q.key : null; };
  const named = k => t.tiles.find(q => q.key === k.join("_")), counts = (...k) => [named(k).step, named(k).zero];
  return { counts: [counts(2, 116, 39), counts(2, 115, 39), counts(4, 11, 18), counts(1, 5, 5), counts(10, 0, 0)], root: at(10, 300000, 5800000), mayor: at(5, 433900, 5873000), wedge: at(1, 278528 + 135.5 * 1024, 5767168 + 125.5 * 1024), none: at(1, 433900, 5873000), grids: t.grid.map(g => g.t.length),
    west: at(7, 278528 - 65536 * 4.5, 5767168 - 65536 * 2.5), beside: at(7, 278528 - 1, 5767168 + 1), top: at(11, -245760, 5242880), out: [at(11, -245761, 5242880), at(7, 278528 - 65536 * 5.1, 5767168 - 65536 * 2.5)],
    each: t.tiles.every(q => t.tile(q.l, q.i, q.j) === q && t.under(q.l, q.x, q.y) === q && t.under(q.l, q.x + q.side - 1, q.y + q.side - 1) === q),
    westAt: [named([7, -5, -3]).x, named([7, -5, -3]).y], mayorAt: [named([5, 9, 6]).x, named([5, 9, 6]).y, named([5, 9, 6]).side] }; })()`);
// what a cell is, whatever covers it: White Island's ash, crater floor, pale ground and lake; bush; and the shipping lane's old sonar
out.kinds = run("Object.fromEntries([1, 3, 6, 8, 12, 13, 14, 15, 16, 41, 254].map(k => [k, Terrain.prototype.kindOf(k)]))");
out.plain = run("[251, 252].map(k => [Terrain.prototype.kindOf(k), unknown(k)])"); out.told = run("[1, 6, 9, 11, 254].some(unknown)");
out.metres = run("[1, 6, 10, 11, 254].filter(inMetres)");
// how far the middle of the view may be taken: round a ring, or each way in a square
out.edge = run(`(() => { const c = Object.create(Controls.prototype), go = (edge, x, y) => { c.v = { cam: { x, y } }; c.edge = edge; c.keep(); return [Math.round(c.v.cam.x), Math.round(c.v.cam.y)]; };
  const ring = { x: 100, y: 0, r: 1000 }, square = { ...ring, square: true }, tall = { ...square, ry: 3000 };
  return { tall: go(tall, 3100, 4000), low: go(tall, 300, -2500), in: go(ring, 700, 700), ring: go(ring, 3100, 4000), corner: go(square, 3100, 4000), side: go(square, -5000, 30), inside: go(square, 1090, -990) }; })()`);
console.log(JSON.stringify(out));
"""

    def test_a_bigger_map_and_its_colours(self):
        r = node(self.SCRIPT)
        # as the page starts: Mayor Island's own 16 km and six sizes of cell
        self.assertEqual((r["before"]["levels"], r["before"]["side"], r["before"]["steps"], r["before"]["open"]), (6, 16384, 6, False))
        self.assertTrue(r["same"])
        self.assertEqual((r["after"]["levels"], r["after"]["side"], r["after"]["steps"], r["after"]["open"], r["after"]["top"]),
                         (12, 1048576, 12, True, 2800))
        self.assertNotEqual(r["before"]["mid"], r["after"]["mid"])
        t = r["tiles"]
        self.assertEqual((t["root"], t["mayor"], t["wedge"], t["none"]), ("10_0_0", "5_9_6", "1_135_125", None))
        self.assertEqual(t["mayorAt"], [425984, 5865472, 16384])        # where Mayor Island's own map began
        # west and south of where the corner was a name has numbers under nought
        self.assertEqual((t["west"], t["beside"], t["top"], t["out"]), ("7_-5_-3", "7_-1_0", "11_0_0", [None, None]))
        self.assertEqual(t["westAt"], [278528 - 5 * 65536, 5767168 - 3 * 65536])
        self.assertTrue(t["each"])
        self.assertEqual((t["grids"][0], t["grids"][7], t["grids"][10], t["grids"][11]), (0, 5 * 4, 4, 1))  # no bigger than what there is
        # a square that goes deeper (by White Island) or higher (a hill) than its level's numbers reach counts as the 32 m ones do; the rest as
        # their level does, to the very ends of what it reaches
        self.assertEqual(t["counts"], [[0.1, 4000.05], [0.01, 299], [0.1, 4000.05], [0.01, 299], [0.1, 4000.05]])
        what = {k: (v["kind"], v["bush"]) for k, v in r["kinds"].items()}
        self.assertEqual({k: v for k, v in what.items() if k != "41"}, {"1": (1, 0), "3": (3, 0), "6": (6, 0), "8": (8, 0), "12": (3, 0), "13": (3, 0), "14": (3, 0),
                                                                        "15": (8, 0), "16": (3, 0), "254": (254, 0)})
        self.assertEqual((what["41"][0], round(what["41"][1], 6)), (3, 5))
        self.assertEqual(r["metres"], [10, 254])
        # the plain map's land and sea: kinds of their own, no bush, and nothing of their height is told
        self.assertEqual(r["plain"], [[{"kind": k, "bush": 0}, True] for k in (251, 252)])
        self.assertFalse(r["told"])
        self.assertEqual(r["edge"], {"tall": [1100, 3000], "low": [300, -2500], "in": [700, 700], "ring": [700, 800], "corner": [1100, 1000], "side": [-900, 30], "inside": [1090, -990]})
        # three sets of colours, each with all that the others have
        self.assertEqual([s["name"] for s in r["sets"].values()], ["Dark", "Bright", "High contrast"])
        dark = r["sets"]["dark"]
        for k, s in r["sets"].items():
            self.assertEqual((s["keys"], s["ink2"], s["tints"], s["edges"], s["lit"]), (dark["keys"], dark["ink2"], 8, 7, 3), k)
        self.assertEqual((r["first"], r["sharp"], r["other"]), ("Dark", "High contrast", "Dark"))
        self.assertGreater(sum(r["sets"]["bright"]["sky"]), 600)        # a pale sky, for the sun
        self.assertTrue(r["looks"])
        self.assertTrue(r["shader"])


def node_nz(script, *args):
    """... with New Zealand's clock, as the Pi's is set (install.sh)"""
    r = subprocess.run(["node", "-e", script, PI, *args], capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, TZ="Pacific/Auckland"))
    if r.returncode:
        raise AssertionError(r.stderr[-3000:])
    return json.loads(r.stdout)


@unittest.skipUnless(shutil.which("node"), "node not found")
class TestTrack(unittest.TestCase):
    HEAD = HEAD + r"""
const Track = require(lib("track.js"));
const mem = () => ({ v: null, getItem() { return this.v; }, setItem(k, v) { this.v = v; } });
"""

    def test_pieces_and_days(self):
        """A day's points are one line until ten minutes pass, or a point is marked as a new start, or lies too far
        off to have been reached; a point by itself is no line. Days are New Zealand's"""
        r = node_nz(self.HEAD + r"""
const rows = [[0, 0, 0, 1], [10, 30, 40, 0], [20, 60, 80, 0], [1000, 60, 90, 0], [1010, 60, 190, 0], [1020, 5000, 190, 0],
  [1030, 5000, 290, 0], [1040, 5000, 390, 1]];
const p = Track.pieces(rows), at = (y, m, d, h, min) => Date.UTC(y, m - 1, d, h, min) / 1000;
console.log(JSON.stringify({ p, length: Track.length(p), none: Track.pieces([]), one: Track.pieces([[5, 1, 1, 1]]),
  // 11:30 UTC on the 24th is half past midnight on the 25th in a New Zealand summer; 12:30 UTC in June is half past midnight too
  days: [Track.day(at(2026, 12, 24, 10, 59)), Track.day(at(2026, 12, 24, 11, 30)), Track.day(at(2026, 6, 30, 11, 59)), Track.day(at(2026, 6, 30, 12, 30))],
  names: [Track.name("2026-12-25", new Date(2026, 11, 25, 9)), Track.name("2026-12-24", new Date(2026, 11, 25, 9)),
    /22/.test(Track.name("2026-12-22", new Date(2026, 11, 25, 9))), /2025/.test(Track.name("2025-12-22", new Date(2026, 11, 25, 9))),
    /2026/.test(Track.name("2026-12-22", new Date(2026, 11, 25, 9)))],
  far: [Track.far(0), Track.far(644), Track.far(999), Track.far(12449), Track.far(123456)] }));
""")
        self.assertEqual(r["p"], [[0, 0, 30, 40, 60, 80], [60, 90, 60, 190], [5000, 190, 5000, 290]])
        self.assertEqual(r["length"], 300)
        self.assertEqual((r["none"], r["one"]), ([], []))
        self.assertEqual(r["days"], ["2026-12-24", "2026-12-25", "2026-06-30", "2026-07-01"])
        self.assertEqual(r["names"], ["Today", "Yesterday", True, True, False])
        self.assertEqual(r["far"], ["0 m", "640 m", "1000 m", "12.4 km", "123 km"])

    def test_kept_in_a_browser(self):
        """A point is kept once you have moved on; it is all there after the page is opened again; a day deleted is
        gone and what comes next is a new piece; no more than MOST points are ever kept"""
        r = node_nz(self.HEAD + r"""
(async () => {
  const s = mem(); let t = Date.UTC(2026, 11, 24, 20, 0) / 1000;              // nine in the morning of the 25th
  const a = new Track.Browser(s, () => t), kept = [];
  for (let i = 0; i < 400; i++) { t += 1; kept.push(!!a.add(i * 5, 0, false)); }      // 5 m a second for 2 km
  const n1 = a.count; a.save();
  const b = new Track.Browser(s, () => t), l1 = await b.list(), again = b.add(1995, 0, false), on = b.add(2100, 0, false);
  t += 86400; b.add(0, 500, true); b.add(0, 600, false); const l2 = await b.list();
  const gone = await b.remove([l2[1].day, "2020-01-01"]), l3 = await b.list(), next = b.add(0, 700, false);
  // a store that can't be read, and one that keeps nothing
  const odd = mem(); odd.v = "{\"v\":1,\"days\":{\"nonsense\":[[1,2,3]],\"2026-12-25\":[[1,2],[\"a\",2,3],[7,8,9,1]]}}";
  const c = new Track.Browser(odd), no = new Track.Browser({ getItem() { throw new Error("no"); }, setItem() { throw new Error("no"); } });
  no.add(1, 1, true);
  // more than it keeps: one day is thinned, two lose the older
  const big = new Track.Browser(mem(), () => t); for (let i = 0; i <= Track.MOST + 500; i++) big.add(i * 20, 0, i === 700);
  const day = Object.keys(big.days)[0], rows = big.days[day], many = big.count;
  const two = new Track.Browser(mem(), () => t); for (let i = 0; i < 10; i++) two.add(i * 20, 0, false, t - 86400);
  for (let i = 0; i <= Track.MOST; i++) two.add(i * 20, 0, false, t);
  console.log(JSON.stringify({ kept: kept.filter(Boolean).length, n1, l1, again, on: !!on, l2: l2.map(d => [d.day, d.points, Math.round(d.dist_m)]),
    gone, l3: l3.map(d => [d.day, d.points]), next, c: await c.list(), saved: no.save(), noCount: no.count,
    many, most: Track.MOST, firstFresh: rows[0][3], freshes: rows.filter(q => q[3]).length, twoDays: Object.keys(two.days).length, step: Track.STEP_M }));
})();
""")
        self.assertEqual(r["kept"], 400 * 5 // r["step"] + 1)                       # one each 15 m, and the first
        self.assertEqual(r["l1"][0]["points"], r["n1"])
        self.assertEqual((r["l1"][0]["day"], round(r["l1"][0]["dist_m"])), ("2026-12-25", 1995))
        self.assertEqual((r["again"], r["on"]), (None, True))                       # hardly moved since the page was shut: not kept
        self.assertEqual([d[0] for d in r["l2"]], ["2026-12-26", "2026-12-25"])     # newest first
        self.assertEqual(r["l2"][0][1:], [2, 100])
        self.assertEqual(r["gone"], {"deleted": 1, "said": ""})
        self.assertEqual(r["l3"], [["2026-12-26", 2]])
        self.assertEqual(r["next"][3], 1)                                           # a new piece after a delete
        self.assertEqual([(d["day"], d["points"]) for d in r["c"]], [("2026-12-25", 1)])
        self.assertEqual((r["saved"], r["noCount"]), (False, 1))
        self.assertLessEqual(r["many"], r["most"])
        self.assertGreater(r["many"], r["most"] // 2 - 2)
        self.assertEqual((r["firstFresh"], r["freshes"]), (1, 2))                   # its pieces still start where they did
        self.assertEqual(r["twoDays"], 1)

    def test_the_pis_own(self):
        """The radio's track as the Pi keeps it: only the days that come onto this map, their points put on the map,
        and a day deleted asked of the Pi as its GPS page asks, with what it says of the radio"""
        r = node_nz(self.HEAD + r"""
(async () => {
  const M = { cx: 433900, cy: 5873000 }, asked = [];
  const day = (d, lat, lon) => ({ day: d, points: 3, segs: 1, first_t: 100, last_t: 200, dist_m: 1234.5, min_lat: Math.round((lat - 0.01) * 1e7),
    max_lat: Math.round((lat + 0.01) * 1e7), min_lon: Math.round((lon - 0.01) * 1e7), max_lon: Math.round((lon + 0.01) * 1e7) });
  let link = { state: "connected", radio: { id: "x", forgets: true } }, forgets = { here: { days: 1, spans: 1 }, away: { days: 0, spans: 0 }, firmware: false };
  const api = async (url, how) => { asked.push([url, how ? how.body : null]);
    if (url === "/api/gps") return { link, days: [day("2026-12-25", -37.28, 176.27), day("2026-12-20", -39.3, 175.5), day("2026-12-19", -36.6, 175.8)] };
    if (url === "/api/gps/day/2026-12-25") return { points: [[100, -372800000, 1762700000, 3, 1], [150, -372810000, 1762700000, 3, 0]] };
    if (url === "/api/gps/delete") return { ok: true, deleted: how.body.days.length, forgets };
    throw new Error("what?"); };
  const toXY = (lat, lon) => { const q = Geo.toXY(lat, lon); return [q[0] - M.cx, q[1] - M.cy]; };
  // a map of the coast from Coromandel to Tauranga, in degrees
  const p = new Track.Pi(api, toXY, [-38.2, 174.5, -35.85, 177.5]);
  const list = await p.list(), pts = await p.points("2026-12-25"), back = Geo.toLL(pts[0][1] + M.cx, pts[0][2] + M.cy);
  const words = [p.goes(true)]; const d1 = await p.remove(["2026-12-25"]);
  link = { state: "connected", radio: { id: "x", forgets: false } }; await p.list(); words.push(p.goes(false));
  forgets = { here: { days: 2, spans: 1 }, away: { days: 0, spans: 0 }, firmware: true }; const d2 = await p.remove(["2026-12-25", "2026-12-19"]);
  link = { state: "no cable" }; await p.list(); words.push(p.goes(true));
  forgets = { here: { days: 0, spans: 0 }, away: { days: 1, spans: 1 }, firmware: false }; const d3 = await p.remove(["2026-12-19"]);
  console.log(JSON.stringify({ list, pts, back, south: Math.round(pts[0][2] - pts[1][2]), words, d1, d2, d3, asked: asked.filter(a => a[1]), stays: p.stays }));
})();
""")
        self.assertEqual([d["day"] for d in r["list"]], ["2026-12-25", "2026-12-19"])       # the walk inland isn't this map's
        self.assertEqual((r["list"][0]["points"], r["list"][0]["dist_m"], r["list"][0]["first_t"]), (3, 1234.5, 100))
        self.assertEqual([(q[0], q[3]) for q in r["pts"]], [(100, 1), (150, 0)])
        self.assertAlmostEqual(r["back"][0], -37.28, places=6)
        self.assertAlmostEqual(r["back"][1], 176.27, places=6)
        self.assertEqual(r["south"], 111)                                                   # a thousandth of a degree of latitude
        self.assertEqual(r["words"][0], "the Pi and the radio.")
        self.assertIn("firmware update", r["words"][1])
        self.assertIn("they go", r["words"][1])
        self.assertIn("next time it's on the cable", r["words"][2])
        self.assertEqual(r["d1"], {"deleted": 1, "said": ". The radio is deleting it too"})
        self.assertEqual(r["d2"], {"deleted": 2, "said": " from the Pi. Still on the radio until its firmware is updated"})
        self.assertEqual(r["d3"], {"deleted": 1, "said": " from the Pi. The radio deletes it when it's next on the cable"})
        self.assertEqual(r["asked"][0], ["/api/gps/delete", {"days": ["2026-12-25"]}])
        self.assertEqual(r["stays"], " Waypoints and courses stay.")


if __name__ == "__main__":
    unittest.main()
