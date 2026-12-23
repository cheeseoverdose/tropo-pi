#!/usr/bin/env python3
# test_map_js.py - the GPS page's map (pi/map.js) reads the radio's own map files as the radio does. For the files in
# pi/maps, every vertex and point of the basemap and every height of the height map come out with the CRC-32 the
# firmware's readers give (tropo: core/navigate/basemap.c through a dump, and tests/host/topoTool check);
# for any other copy of them, every line and name lies in the North Island's box, the water's rings close and every
# height tile decodes. The NZTM2000 grid is the radio's own (core/navigate/nav_nz.c) to a centimeter, and back. The
# sea floor's tiles (the T-Deck's map, map_packs.py) lie where they belong on it, and the map asks for those there are.
# Needs node; skipped without it.
#
#   python3 -m unittest discover -s tests

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PI = os.path.join(HERE, "..", "pi")
sys.path[:0] = [p for p in (HERE, PI) if p not in sys.path]
MAPS = os.path.join(PI, "maps")

# The files the radio's readers were run on: pi/maps as committed (the firmware at 357ffa1)
BASEMAP_SHA256 = "d276e59609babaadcc5a572b3da895bfbbfb06a26c64a96b78a07daf603e70a5"
TOPO_SHA256 = "e89d81a3c007c9482debfbde27233bed99c87b28ed3dfc30772b50e6c0dd28ad"


def sha256(name):
    with open(os.path.join(MAPS, name), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()

SCRIPT = r"""
const fs = require("fs"), path = require("path");
const L = require(path.join(process.argv[process.argv.length - 1], "map.js")).lib;
function crc32(crc, bytes) {
  crc = ~crc >>> 0;
  for (const b of bytes) { crc ^= b; for (let k = 0; k < 8; k++) crc = (crc >>> 1) ^ (0xEDB88320 & -(crc & 1)); crc >>>= 0; }
  return ~crc >>> 0;
}
const le32 = v => [v & 255, (v >> 8) & 255, (v >> 16) & 255, (v >>> 24) & 255];
const ab = b => b.buffer.slice(b.byteOffset, b.byteOffset + b.length);
const out = {};
const bm = fs.readFileSync(path.join(process.argv[process.argv.length - 1], "maps", "basemap.bin"));
let lc = 0, pc = 0, outside = 0, names = 0, badName = 0;
const kinds = Array(7).fill(0), spots = [];
// The region: 172.30 to 178.95 degrees east, 34.10 to 41.95 south
const away = (lat, lon) => lat < -419500000 || lat > -341000000 || lon < 1723000000 || lon > 1789500000;
L.walkBasemap(ab(bm), (kind, cls, first, lat, lon) => {
    lc = crc32(lc, [kind, first ? 1 : 0, ...le32(lat), ...le32(lon)]); kinds[kind]++; if (away(lat, lon)) outside++;
  },
  (kind, cls, lat, lon, h, name) => {
    pc = crc32(pc, [kind, cls, ...le32(lat), ...le32(lon), h & 255, h >> 8, ...Buffer.from(name, "latin1"), 0]);
    if (away(lat, lon)) outside++;
    if (name) names++;
    if (/[\x00-\x1f]/.test(name)) badName++;
  },
  (cls, lat, lon, h) => { spots.push([cls, lat, lon, h]); if (away(lat, lon)) outside++; });
for (const [cls, lat, lon, h] of spots) pc = crc32(pc, [3, cls, ...le32(lat), ...le32(lon), h & 255, h >> 8, 0]);
out.lines = lc; out.points = pc; out.kinds = kinds; out.spots = spots.length;
out.outside = outside; out.names = names; out.badName = badName;
const B = L.readBasemap(ab(bm));
out.rings = B.rings.length; out.outline = B.rings.filter(r => r.outline).length;
out.open = B.rings.filter(r => Math.hypot(r.xy[0] - r.xy[r.xy.length - 2], r.xy[1] - r.xy[r.xy.length - 1]) > 1).length;
const tb = fs.readFileSync(path.join(process.argv[process.argv.length - 1], "maps", "north-island.topo")), tp = new L.Topo(ab(tb));
let crc = 0, base = 0, fine = 0, bad = 0, top = 0;
for (let by = 0; by < tp.by; by++) for (let bx = 0; bx < tp.bx; bx++) {
  const blk = tp.block(bx, by);
  if (!blk) continue;
  for (let k = -1; k < 9; k++) {
    if (k < 0 ? !blk.len[0] : !((blk.mask >> k) & 1)) continue;
    const s = tp.tile(blk, k);
    if (!s) { bad++; continue; }
    crc = crc32(crc, new Uint8Array(s.buffer.slice(0)));
    for (const v of s) if (v > top) top = v;
    if (k < 0) base++; else fine++;
  }
  blk.tiles.clear();
}
out.topo = crc; out.base = base; out.fine = fine; out.bad = bad; out.top = top * tp.step + tp.step / 2;
out.grid = [[-39.2812345, 175.5678901], [-36.9, 174.75], [-41.29, 174.77], [-34.6, 172.9], [-38.0, 178.0]]
  .map(([la, lo]) => L.grid(la, lo).map((v, i) => v + (i ? L.OY : L.OX)));
const c = L.contours(new Uint16Array([10, 30, 10, 30]), 2, 0, 0, 32, 1, 20, null);
out.contour = Array.from(c.lines).map(v => Math.round(v * 100) / 100);
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class TestMapReaders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run(["node", "-e", SCRIPT, "--", PI], capture_output=True, text=True, timeout=300)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout)

    def test_basemap(self):
        # Any basemap: everything in the region, the names readable, the water's rings whole (one outline, none open)
        self.assertGreater(sum(self.out["kinds"]), 10000)
        self.assertEqual(self.out["outside"], 0)
        self.assertGreater(self.out["names"], 1000)
        self.assertEqual(self.out["badName"], 0)
        self.assertEqual((self.out["outline"], self.out["open"]), (1, 0))
        self.assertGreater(self.out["rings"], 100)

    def test_basemap_as_the_radio(self):
        if sha256("basemap.bin") != BASEMAP_SHA256:
            self.skipTest("pi/maps/basemap.bin isn't the one the radio's reader was run on")
        # The radio's basemap_lines and basemap_points over the whole region, every record in order
        self.assertEqual("%08X" % self.out["lines"], "E70E8481")
        self.assertEqual("%08X" % self.out["points"], "18BD8DD5")
        self.assertEqual(self.out["kinds"], [6883, 10906, 47021, 224, 1271, 36561, 286])
        self.assertEqual(self.out["spots"], 3200)
        self.assertEqual(self.out["rings"], 885)

    def test_heights(self):
        # Any height map: every tile decodes, and the highest is Ruapehu's (2797 m), give or take the code's steps
        self.assertEqual(self.out["bad"], 0)
        self.assertGreater(self.out["base"], 10000)
        self.assertTrue(2700 < self.out["top"] < 2800, self.out["top"])

    def test_heights_as_the_radio(self):
        if sha256("north-island.topo") != TOPO_SHA256:
            self.skipTest("pi/maps/north-island.topo isn't the one topoTool check was run on")
        # topoTool check: 20426 base tiles and 22923 fine tiles, the samples' CRC-32 29D2735C
        self.assertEqual((self.out["base"], self.out["fine"]), (20426, 22923))
        self.assertEqual("%08X" % self.out["topo"], "29D2735C")

    def test_grid(self):
        # nav_nztm_mm's millimeters for the same places
        radio = [(1821490.038, 5648870.149), (1755918.613, 5914790.929), (1748208.429, 5427538.509),
                 (1590830.652, 6171309.413), (2039122.411, 5782371.760)]
        for (e, n), (x, y) in zip(radio, self.out["grid"]):
            self.assertAlmostEqual(x, e, delta=0.01)
            self.assertAlmostEqual(y, n, delta=0.01)

    def test_contour(self):
        # A square 32 m a side, 10.5 m on its west side and 30.5 m on its east: the 20 m line runs north to south,
        # 9.5 / 20 of the way across
        self.assertEqual(self.out["contour"], [15.2, 0, 15.2, -32])


if __name__ == "__main__":
    unittest.main()


# The APRS page's names, as the map draws them on a frame: stations that want the same room (three on one spot, seven
# along a road), drawn 40 times, each time one of them heard again and so at the top of the page's list
NAMES = r"""
const path = require("path"), TM = require(path.join(process.argv[process.argv.length - 1], "map.js"));
const drawn = [];
const ctx = { measureText: t => ({ width: 7 * t.length }), strokeText() {}, fillText: (t, x, y) => drawn.push([t, Math.round(x), Math.round(y)]) };
const m = Object.create(TM.prototype);
Object.assign(m, { ctx, w: 390, h: 500, view: { x: 1800000, y: 5800000, r: 12 }, base: null, widths: new Map(),
  credit: { offsetWidth: 100, offsetHeight: 20 }, over: { stations: [], sel: null, fix: null, waypoints: [], tracks: [] } });
let seed = 7;
const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const at = (dx, dy) => ({ x: m.view.x + dx * m.view.r, y: m.view.y - dy * m.view.r });
const cases = { spot: [0, 1, 2].map(() => at(rnd() * 4, rnd() * 4)), road: [0, 1, 2, 3, 4, 5, 6].map(i => at(-120 + 40 * i, 12 * (i % 2))) };
const out = {};
for (const [name, pts] of Object.entries(cases)) {
  const st = pts.map((p, i) => Object.assign({ id: "ZL2C" + i, name: "ZL2C" + i + "-9", faded: false, xy: [] }, p));
  let order = st.map((s, i) => i), last = null, changes = 0;
  for (let k = 0; k < 40; k++) {
    if (k) { const i = Math.floor(rnd() * st.length); order = [i].concat(order.filter(j => j !== i)); }
    m.over.stations = order.map(i => st[i]); drawn.length = 0; m.marks();
    const now = JSON.stringify(drawn.slice().sort());
    if (last !== null && now !== last) changes++;
    last = now;
  }
  out[name] = { changes, shown: drawn.length };
}
// The order they're drawn in (the last on top), as the page's list comes in three orders
m.kick = () => {};
const three = [["B", false], ["A", true], ["C", false]].map(([c, faded]) => ({ id: c, name: "ZL2" + c, lat: -38.7, lon: 176.08, faded }));
out.drawn = [[0, 1, 2], [2, 1, 0], [1, 2, 0]].map(o => { m.setOverlay({ stations: o.map(i => three[i]) }); return m.over.stations.map(s => s.id).join(""); });
console.log(JSON.stringify(out));
"""


SEA = r"""
const path = require("path"), TropoMap = require(path.join(process.argv[process.argv.length - 1], "map.js")), L = TropoMap.lib;
const out = { back: 0, off: {}, tiles: 0 };
// The grid and back: all over New Zealand
for (let lat = -47.2; lat < -34; lat += 0.7) for (let lon = 166.5; lon < 178.7; lon += 0.6) {
  const g = L.grid(lat, lon), b = L.ungrid(g[0], g[1]);
  out.back = Math.max(out.back, Math.abs(b[0] - lat) * 111000, Math.abs(b[1] - lon) * 111000 * Math.cos(lat * Math.PI / 180));
}
// Tiles there and back, and where a tile's fourth corner and its middle are from where laying it by three puts them
// (pixels of the tile), at each zoom, round the Aldermen and Cuvier
const sea = new L.SeaFloor();
for (let z = 10; z <= 16; z++) {
  let worst = 0;
  for (const [lat, lon] of [[-36.97, 176.08], [-36.435, 175.77], [-37.4, 175.95]]) {
    const x = Math.floor(L.tileX(lon, z)), y = Math.floor(L.tileY(lat, z));
    if (!(L.tileLon(x, z) <= lon && lon < L.tileLon(x + 1, z) && L.tileLat(y + 1, z) < lat && lat <= L.tileLat(y, z))) throw new Error("tile " + z);
    const [nw, ne, sw] = sea.corners(z, x, y), m = Math.hypot(ne[0] - nw[0], ne[1] - nw[1]) / 256;
    for (const [u, v] of [[1, 1], [0.5, 0.5]]) {
      const g = L.grid(L.tileLat(y + v, z), L.tileLon(x + u, z));
      worst = Math.max(worst, Math.hypot(nw[0] + (ne[0] - nw[0]) * u + (sw[0] - nw[0]) * v - g[0], nw[1] + (ne[1] - nw[1]) * u + (sw[1] - nw[1]) * v - g[1]) / m);
    }
  }
  out.off[z] = worst;
}
// What the Pi says there is, read as the page does
const pi = JSON.parse(process.env.PI);
let asked = [];
globalThis.fetch = async url => { asked.push(url); return { json: async () => pi[url] }; };
globalThis.Image = class { set src(u) { out.src = (out.src || []).concat(u); setTimeout(() => this.onload(), 0); } };
(async () => {
  await sea.read(); await sea.read();
  out.asked = asked.slice(); out.v = sea.info.v;
  for (let z = 15; z <= 16; z++) for (let y = 39900 >> (16 - z); y <= 40100 >> (16 - z); y++) for (let x = 64700 >> (16 - z); x <= 64900 >> (16 - z); x++)
    if (sea.has(z, x, y)) out.tiles++;
  out.has = [sea.has(16, 64768, 39936), sea.has(16, 64769, 39936), sea.has(16, 64831, 39999), sea.has(14, 16192, 9984)];
  out.zoom = [[0.5, 16], [1.9, 16], [3.8, 15], [7.6, 15], [400, 15]].map(([r]) => sea.zoom(r, -36.6));
  out.box = sea.box().map(Math.round);
  // The tiles a map wants: six at a time, each once, the picture there after
  const map = { seaOn: true, kick() {} }, keys = ["16/64768/39936", "16/64831/39999"];
  sea.maps.add(map); sea.want(map, keys); sea.want(map, keys);
  await new Promise(done => setTimeout(done, 20));
  out.there = [!!sea.tile(16, 64768, 39936), !!sea.tile(16, 64831, 39999), sea.tile(16, 1, 1), sea.going, map.dirty];
  pi["/api/maps"] = { ok: true, sea: null };          // removed: nothing any more
  await sea.read(); out.gone = [sea.info, sea.has(16, 64768, 39936), sea.tile(16, 64768, 39936)];
  console.log(JSON.stringify(out));
})();
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class TestSeaFloor(unittest.TestCase):
    def test_tiles_where_they_belong(self):
        from test_map_packs import INFO, SEA as FILES, listing
        import map_packs
        with tempfile.TemporaryDirectory() as tmp:
            p = map_packs.Pack(tmp)
            j = p.start(listing(FILES))
            for n in j["send"]:
                p.put(j["id"], n, 0, FILES[n])
            info, have = p.finish(j["id"], INFO), p.have()
        pi = {"/api/maps": {"ok": True, "sea": info}, "/maps/sea/%s/have.json" % info["v"]: have}
        r = subprocess.run(["node", "-e", SEA, "--", PI], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, PI=json.dumps(pi)))
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertLess(out["back"], 0.01)                  # meters
        for z, off in out["off"].items():                   # a pixel at zoom 10, a fiftieth of one at 16
            self.assertLess(off, 1.3 * 2 ** (10 - int(z)), z)
        self.assertEqual(out["asked"], ["/api/maps", "/maps/sea/%s/have.json" % info["v"], "/api/maps"])     # once
        self.assertEqual((out["v"], out["tiles"], out["has"]), (info["v"], info["tiles"], [True, False, True, False]))
        self.assertEqual(out["zoom"], [16, 16, 15, 15, 15])
        x0, y0, x1, y1 = out["box"]
        self.assertTrue(20000 < x1 - x0 < 40000 and 20000 < y1 - y0 < 40000, out["box"])
        self.assertEqual(out["src"], ["/maps/sea/%s/%s" % (info["v"], k) for k in ("16/64768/39936", "16/64831/39999")])
        self.assertEqual(out["there"], [True, True, None, 0, True])
        self.assertEqual(out["gone"], [None, False, None])


@unittest.skipUnless(shutil.which("node"), "needs node")
class TestStationNames(unittest.TestCase):
    def test_names_stay_put(self):
        # Where names want the same room, which gets it went by the page's list, the station heard last at its top:
        # as stations were heard again the names swapped sides and blinked. They stay put now
        r = subprocess.run(["node", "-e", NAMES, "--", PI], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        for case in ("spot", "road"):
            self.assertGreater(out[case]["shown"], 1, case)
            self.assertEqual(out[case]["changes"], 0, case)
        # Their pictures too: where they overlap the same one stays on top (the faded under the rest, then by name)
        self.assertEqual(out["drawn"], ["ACB"] * 3)
