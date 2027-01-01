#!/usr/bin/env python3
# test_world_map.py - the world under the GPS page's map (pi/map.js, World; pi/maps/world.map). In node: every piece of the
# file is where its list says and reads to its end; land, sea, lakes and borders are where they are in the world; and the
# map's grid is the radio's own round New Zealand, runs on round the world and back without a jump, and turns back into the
# degrees it was made of. In a headless Chrome: the page's map goes out until the world is as wide as it is, with the
# satellites' colours on the land and the water round it, goes on past 180 degrees, and fetches only what is in sight.
#
# Needs node, and Python's playwright with a Chrome or Chromium; what there isn't is skipped:
#   python3 -m unittest tests.test_world_map

import json
import os
import shutil
import subprocess
import sys
import threading
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PI = os.path.join(HERE, "..", "pi")
sys.path[:0] = [p for p in (HERE, PI) if p not in sys.path]

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None

SCRIPT = r"""
const fs = require("fs"), path = require("path"), PI = process.argv[process.argv.length - 1];
const L = require(path.join(PI, "map.js")).lib, file = fs.readFileSync(path.join(PI, "maps", "world.map"));
const W = new L.World(), out = { size: file.length, pictures: {}, lines: {}, bad: [] };
W.all = file.buffer.slice(file.byteOffset, file.byteOffset + file.length);
W.load("world.map");
const inside = (runs, X, Y) => {
  let odd = false;
  for (const { xy } of runs || []) for (let i = 0, j = xy.length - 2; i < xy.length; j = i, i += 2)
    if ((xy[i + 1] > Y) !== (xy[j + 1] > Y) && X < (xy[j] - xy[i]) * (Y - xy[i + 1]) / (xy[j + 1] - xy[i + 1]) + xy[i]) odd = !odd;
  return odd;
};
const near = (runs, X, Y) => {
  let least = Infinity;
  for (const { xy } of runs || []) for (let i = 2; i < xy.length; i += 2) {
    const ax = xy[i - 2], ay = xy[i - 1], dx = xy[i] - ax, dy = xy[i + 1] - ay, t = Math.max(0, Math.min(1, ((X - ax) * dx + (Y - ay) * dy) / (dx * dx + dy * dy || 1)));
    least = Math.min(least, Math.hypot(X - ax - t * dx, Y - ay - t * dy));
  }
  return least;
};
// What is at a place, by the lines of a level: "land", "sea" or "lake", and how far the next border is, in km
const at = (lat, lon, z) => {
  const n = 2 ** z, x = Math.floor((lon + 180) / 360 * n), y = Math.floor((1 - Math.asinh(Math.tan(lat * Math.PI / 180)) / Math.PI) / 2 * n), p = W.piece(1, z, x, y);
  if (!p) return ["sea", null];
  const d = W.read(new Uint8Array(W.all, p[0], p[1]), z, x, y), g = L.gridOn(lat, lon), X = g[0] - d.x, Y = g[1] - d.y, k = L.meters(g[0], g[1]) / 1000;
  const b = Math.min(near(d[6], X, Y), near(d[7], X, Y));
  return [!(d.land || inside(d[1], X, Y)) ? "sea" : inside(d[2], X, Y) ? "lake" : "land", isFinite(b) ? b * k : null];
};
setTimeout(() => {
  const all = [...W.at.entries()].sort((a, b) => a[1][0] - b[1][0]);
  let end = 12 + 12 * all.length;
  out.text = Buffer.from(W.all.slice(end, all[0][1][0])).toString();
  end = all[0][1][0];
  const seen = new Set();
  for (const [key, [from, long]] of all) {
    const what = Math.floor(key / 2 ** 28), z = Math.floor(key / 2 ** 24) % 16, y = Math.floor(key / 4096) % 4096, x = key % 4096, b = new Uint8Array(W.all, from, long);
    // (one after the other with nothing between, but for the empty ones, and those that are the same as an earlier one)
    if (x >= 2 ** z || y >= 2 ** z || !(from === end || !long || seen.has(from + "+" + long))) out.bad.push([what, z, x, y, from, end]);
    end = Math.max(end, from + long); seen.add(from + "+" + long);
    const by = what ? out.lines : out.pictures;
    by[z] = (by[z] || 0) + 1;
    if (!what) { if (String.fromCharCode(...b.slice(8, 12)) !== "WEBP" && b[0] !== 0xFF && b[0] !== 0x89) out.bad.push(["not a picture", z, x, y]); continue; }
    const d = W.read(b, z, x, y), span = L.AROUND / 2 ** z;
    for (let k = 1; k < 8; k++) for (const r of d[k] || []) if (!r.xy.every(isFinite) || r.xy.length < 4 || r.box[2] - r.box[0] > span * 1.7) out.bad.push(["a line", k, z, x, y]);
  }
  out.end = end;
  out.at = {};
  for (const [name, lat, lon, z] of JSON.parse(process.env.PLACES)) out.at[name] = at(lat, lon, z);
  // The grid, round the world and back, and no jump anywhere on the way
  out.back = 0; out.jump = 0;
  for (let lat = -84; lat <= 84; lat += 3) for (let lon = -180, last = null; lon <= 180; lon += 0.5) {
    const g = L.gridOn(lat, lon), u = L.ungrid(g[0], g[1]), m = L.meters(g[0], g[1]);
    out.back = Math.max(out.back, Math.abs(u[0] - lat) + Math.abs((u[1] - lon + 540) % 360 - 180) * Math.cos(lat * Math.PI / 180));
    if (last && lon < 180) { const step = Math.hypot(g[0] - last[0], g[1] - last[1]) * m, real = 0.5 * Math.PI / 180 * 6371000 * Math.cos(lat * Math.PI / 180); out.jump = Math.max(out.jump, Math.abs(step / real - 1)); }
    last = g;
  }
  out.home = [[-36.9, 174.75], [-34.6, 172.9], [-41.29, 174.77]].map(([a, o]) => { const g = L.gridOn(a, o); return [g[0] + L.OX, g[1] + L.OY, L.meters(g[0], g[1])]; });
  out.round = L.gridOn(10, 200)[0] - L.gridOn(10, -160)[0] - L.AROUND;
  console.log(JSON.stringify(out));
}, 50);
"""
HOME = [(1755918.613, 5914790.929), (1590830.652, 6171309.413), (1748208.429, 5427538.509)]
# name: latitude, longitude, level of the lines; what is there, and how far off a border may be (km; None: none near)
PLACES = {
    "Canberra": (-35.3, 149.1, 6, "land", None), "the Tasman Sea": (-38, 160, 6, "sea", None), "Paris": (48.85, 2.35, 6, "land", None),
    "Lake Superior": (47.7, -88.0, 6, "lake", None), "Taupo": (-38.8, 175.9, 9, "lake", None), "Hamilton": (-37.79, 175.28, 9, "land", None),
    "the Pyrenees": (42.72, 0.6, 6, "land", 15), "Niagara Falls": (43.08, -79.07, 6, "land", 15), "the middle of the Pacific": (-10, -150, 4, "sea", None),
    "the Sahara": (23, 10, 4, "land", None), "the South Pole's land": (-82, 90, 2, "land", None), "Hawaii": (19.6, -155.5, 6, "land", None),
}


@unittest.skipUnless(shutil.which("node"), "needs node")
class TestTheFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run(["node", "-e", SCRIPT, "--", PI], capture_output=True, text=True, timeout=300,
                           env=dict(os.environ, PLACES=json.dumps([[n, *p[:3]] for n, p in PLACES.items()])))
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout)

    def test_every_piece(self):
        o = self.out
        self.assertEqual(o["bad"], [])
        self.assertEqual(o["end"], o["size"])
        self.assertEqual(sorted(map(int, o["pictures"])), list(range(7)))
        self.assertEqual(sorted(map(int, o["lines"])), [0, 2, 4, 6, 9])
        for whose in ("Natural Earth", "NASA", "LINZ"):
            self.assertIn(whose, o["text"])

    def test_places(self):
        for name, (_, _, _, what, border) in PLACES.items():
            got, off = self.out["at"][name]
            self.assertEqual(got, what, name)
            if border is not None:
                self.assertTrue(off is not None and off < border, (name, off))

    def test_grid(self):
        o = self.out
        self.assertLess(o["back"], 1e-6)
        self.assertLess(o["jump"], 0.25)            # (in the sea round New Zealand, where the one grid goes over into the other)
        self.assertLess(abs(o["round"]), 1e-3)
        # (the radio's own millimetres for those three, as in test_map_js.py)
        for (e, n, m), (le, ln) in zip(o["home"], HOME):
            self.assertAlmostEqual(e, le, delta=0.02)
            self.assertAlmostEqual(n, ln, delta=0.02)
            self.assertAlmostEqual(m, 1, delta=0.003)


@unittest.skipUnless(sync_playwright, "needs playwright")
class TestTheMap(unittest.TestCase):
    def setUp(self):
        import test_map_packs  # noqa: F401  (first: it gives the panel a folder of ours when it's run alone)
        import tropo_pi
        from werkzeug.serving import make_server
        srv = make_server("127.0.0.1", 0, tropo_pi.app, threaded=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        for kw in ({}, {"channel": "chrome"}):
            try:
                b = pw.chromium.launch(args=["--no-sandbox"], **kw)
                break
            except Error:
                continue
        else:
            self.skipTest("needs a Chrome or Chromium")
        self.addCleanup(b.close)
        g = self.page = b.new_page(viewport={"width": 1000, "height": 800})
        self.errors, self.got = [], []
        g.on("pageerror", lambda e: self.errors.append(str(e)))
        g.on("response", lambda r: self.got.append(r) if r.url.endswith("/world.map") else None)
        g.goto("http://127.0.0.1:%d/#gps" % srv.server_port)
        g.click('nav button[data-s="s-gps"]')
        g.wait_for_function("gmap && gmap.base")

    def look(self, lat, lon, r):
        self.page.evaluate("([a, o, r]) => { const [x, y] = TropoMap.lib.grid(a, o); gmap.view = { x, y, r }; gmap.moved(); }", [lat, lon, r])
        self.page.wait_for_function("!gmap.dirty && !gmap.queue.length && !gmap.frame && !TropoMap.lib.WORLD.coming.size", timeout=60000)
        self.page.wait_for_timeout(200)

    def colour(self, lat, lon):
        """The middle one of the dots round that place"""
        return self.page.evaluate("""([a, o]) => { const [x, y] = TropoMap.lib.grid(a, o), d = gmap.cv.width / gmap.w, px = Math.round(gmap.sx(x) * d), py = Math.round(gmap.sy(y) * d);
          const q = gmap.ctx.getImageData(px - 2, py - 2, 5, 5).data, of = c => [...q].filter((v, i) => i % 4 === c).sort((m, n) => m - n)[12]; return [0, 1, 2].map(of); }""", [lat, lon])

    def test_the_world(self):
        g = self.page
        self.look(0, 175, 1e9)
        r, w, around = g.evaluate("[gmap.view.r, gmap.w, TropoMap.lib.AROUND]")
        self.assertAlmostEqual(r * w / around, 1, delta=0.001)          # (the whole of it)
        sea = self.colour(-38, 160)
        self.assertEqual(sea, [16, 48, 74])
        for lat, lon in ((10, -150), (-30, 80), (35, -40), (0, -25)):
            self.assertEqual(self.colour(lat, lon), sea, (lat, lon))
        desert, forest, ice = self.colour(23, 10), self.colour(-4, -63), self.colour(-78, 100)
        self.assertTrue(desert[0] > desert[2] + 25 and desert[0] > 110, desert)
        self.assertTrue(forest[1] > forest[2] and max(forest) < 90, forest)
        self.assertTrue(min(ice) > 110 and max(ice) - min(ice) < 25, ice)
        # Of eight megabytes only what is in sight has come, in parts
        self.assertEqual({r.status for r in self.got}, {206})
        self.assertLess(sum(int(r.headers["content-length"]) for r in self.got), 1500000)
        # On past 180 degrees: Fiji's far side, and South America to its right
        self.look(-17, 179.9, 2000)
        self.assertEqual(self.colour(-17, -177), sea)
        self.assertNotEqual(self.colour(-17.8, 178.0), sea)
        # The sea off New Zealand, whose own pieces are there and have nothing in them
        self.look(-35.2, 171.9, 100)
        self.assertEqual(self.colour(-35.17, 171.95), sea)
        self.assertEqual({r.status for r in self.got}, {206})
        # New Zealand close by is its own map's, without the world under it
        n = len(self.got)
        self.look(-38.3, 175.6, 30)
        self.assertEqual(self.colour(-38.42, 175.45)[2] < 90, True)
        self.assertEqual(len(self.got), n)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
