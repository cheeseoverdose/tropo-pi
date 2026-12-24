#!/usr/bin/env python3
# test_sea3d_js.py - the sums behind the 3D sea floor's page (pi/sea3d/), in node. geo.js: positions both ways against
# PROJ's, which way the grid leans, and the tide against LINZ's own printed tables, months of which weren't used to work
# it out. pace.js: how many dots a phone draws while the map moves, for a quick phone, a slow one, and one that isn't held
# up by dots. radio.js: a boat that moves smoothly between the radio's answers and never far from where it is, a radio
# that lies still, one that loses its position, the page put away and brought back, the Pi out of reach. reader.js: a
# square read back as it was packed, with holes in it. Needs node; skipped without it.
#
#   python3 -m unittest tests.test_sea3d_js

import hashlib
import io
import json
import os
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
console.log(JSON.stringify({ xy, ll, lean, text: Geo.text(433772.559, 5873482.302), east: Geo.text(312345, 5900000) }));
""", json.dumps(self.PROJ))
        self.assertLess(r["xy"], 0.002)             # metres
        self.assertLess(r["ll"], 2e-8)              # degrees: 2 mm
        self.assertLess(r["lean"], 2e-5)            # radians: a thousandth of a degree
        self.assertEqual(r["text"], "37°16.974′S  176°15.174′E")
        self.assertRegex(r["east"], r"^37°0\d\.\d{3}′S  174°\d\d\.\d{3}′E$")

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


@unittest.skipUnless(shutil.which("node"), "node not found")
class TestWorld(unittest.TestCase):
    """terrain.js, shaders.js and labels.js as the page has them, one after another in one place: a map that says how
    big it is, and the colours it can be shown in"""
    SCRIPT = r"""
const fs = require("fs"), path = require("path"), vm = require("vm"), args = process.argv.slice(1);
const box = { screen: { width: 390, height: 844 }, performance, console, document: { createElement: () => ({ getContext: () => ({}) }) } };
vm.createContext(box);
for (const f of ["terrain.js", "shaders.js", "labels.js"]) vm.runInContext(fs.readFileSync(path.join(args[0], "sea3d", f), "utf8"), box, { filename: f });
const run = s => vm.runInContext(s, box);
const out = { before: run("({ levels: LEVELS, side: SCENE.side, steps: STEP.length, mid: MID(), open: !!SCENE.open })") };
out.sets = run("Object.fromEntries(Object.entries(COLOURS).map(([k, c]) => [k, { name: c.name, keys: Object.keys(c).sort(), ink2: Object.keys(c.ink2).sort(), tints: c.tints.length, edges: c.edges.length, lit: c.lit.length, sky: c.sky }]))");
out.first = run("PAL.name");
run("setColours('sharp')"); out.sharp = run("PAL.name");
run("setColours('no such set')"); out.other = run("PAL.name");
out.looks = run("Object.values(Labels.LOOK).every(l => l[0] in PAL.ink2)");
out.shader = run("ground(false).includes('uSky') && !ground(true).includes('NIGHT')");
run("setWorld(undefined)"); out.same = run("LEVELS") === out.before.levels;
run("setWorld({ x: 278528, y: 5767168, side: 262144, levels: 10, cx: 433900, cy: 5873000, step: [0.01, 0.01, 0.01, 0.02, 0.02, 0.02, 0.05, 0.05, 0.05, 0.05], offset: [299, 299, 299, 600, 600, 600, 600, 600, 600, 600], top: 960 })");
out.after = run("({ levels: LEVELS, side: SCENE.side, steps: STEP.length, mid: MID(), open: !!SCENE.open, top: SCENE.top })");
// Mayor Island's own 32 m square, and a 2 m square of the Coromandel survey, where the bigger map has them
out.tiles = run(`(() => { const t = Object.create(Terrain.prototype); t.tiles = []; t.grid = STEP.map((_, l) => new Array((SCENE.side / (CELLS << l)) ** 2).fill(null));
  t.index([[9, 0, 0, -140, 940], [5, 9, 6, -226, 355], [1, 135, 125, -80, -40]]);
  const at = (l, x, y) => { const q = t.under(l, x, y); return q ? q.key : null; };
  return { root: at(9, 300000, 5800000), mayor: at(5, 433900, 5873000), wedge: at(1, 278528 + 135.5 * 1024, 5767168 + 125.5 * 1024), none: at(1, 433900, 5873000), grids: t.grid.map(g => g.length),
    mayorAt: [t.tile(5, 9, 6).x, t.tile(5, 9, 6).y, t.tile(5, 9, 6).side] }; })()`);
console.log(JSON.stringify(out));
"""

    def test_a_bigger_map_and_its_colours(self):
        r = node(self.SCRIPT)
        # as the page starts: Mayor Island's own 16 km and six sizes of cell
        self.assertEqual((r["before"]["levels"], r["before"]["side"], r["before"]["steps"], r["before"]["open"]), (6, 16384, 6, False))
        self.assertTrue(r["same"])
        self.assertEqual((r["after"]["levels"], r["after"]["side"], r["after"]["steps"], r["after"]["open"], r["after"]["top"]),
                         (10, 262144, 10, True, 960))
        self.assertNotEqual(r["before"]["mid"], r["after"]["mid"])
        t = r["tiles"]
        self.assertEqual((t["root"], t["mayor"], t["wedge"], t["none"]), ("9_0_0", "5_9_6", "1_135_125", None))
        self.assertEqual(t["mayorAt"], [425984, 5865472, 16384])        # where Mayor Island's own map began
        self.assertEqual(t["grids"][0], 512 * 512)
        self.assertEqual(t["grids"][9], 1)
        # three sets of colours, each with all that the others have
        self.assertEqual([s["name"] for s in r["sets"].values()], ["Dark", "Bright", "High contrast"])
        dark = r["sets"]["dark"]
        for k, s in r["sets"].items():
            self.assertEqual((s["keys"], s["ink2"], s["tints"], s["edges"], s["lit"]), (dark["keys"], dark["ink2"], 8, 7, 3), k)
        self.assertEqual((r["first"], r["sharp"], r["other"]), ("Dark", "High contrast", "Dark"))
        self.assertGreater(sum(r["sets"]["bright"]["sky"]), 600)        # a pale sky, for the sun
        self.assertTrue(r["looks"])
        self.assertTrue(r["shader"])


if __name__ == "__main__":
    unittest.main()
