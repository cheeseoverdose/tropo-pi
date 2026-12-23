#!/usr/bin/env python3
# test_map_js.py - the GPS page's map (pi/map.js) reads the radio's own map files as the radio does. For the files in
# pi/maps, every vertex and point of the basemap and every height of the height map come out with the CRC-32 the
# firmware's readers give (tropo: core/navigate/basemap.c through a dump, and tests/host/topoTool check);
# for any other copy of them, every line and name lies in the North Island's box, the water's rings close and every
# height tile decodes. The NZTM2000 grid is the radio's own (core/navigate/nav_nz.c) to a centimeter, and back. The
# sea floor's tiles (the T-Deck's map, map_packs.py) lie where they belong on it, and the map asks for those there are.
# So do the aerial photos', whose tiles go out to zoom 8, where one is laid in pieces for the grid's bend under it.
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
  credit: { offsetWidth: 100, offsetHeight: 20 }, over: { stations: [], sel: null, fix: null, waypoints: [], tracks: [],
    places: [], place: null } });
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
  const map = { layerId: "sea", kick() {} }, keys = ["16/64768/39936", "16/64831/39999"];
  sea.maps.add(map); sea.want(map, keys); sea.want(map, keys);
  await new Promise(done => setTimeout(done, 20));
  out.there = [!!sea.tile(16, 64768, 39936), !!sea.tile(16, 64831, 39999), sea.tile(16, 1, 1), sea.going, map.dirty];
  pi["/api/maps"] = { ok: true, sea: null };          // removed: nothing any more
  await sea.read(); out.gone = [sea.info, sea.has(16, 64768, 39936), sea.tile(16, 64768, 39936)];
  console.log(JSON.stringify(out));
})();
"""


# The sea floor's names on a map of 390 x 500, a letter 7 pixels wide in the smaller letters and 8 in the bigger: what is
# drawn, and whether any is over another, over what is placed already, over a rock's cross or off the map
SEANAMES = r"""
const path = require("path"), TM = require(path.join(process.argv[process.argv.length - 1], "map.js")), L = TM.lib;
const out = {};
let drawn = [], rects = [], round = [];
const ctx = { measureText: t => ({ width: (ctx.font.includes("14px") ? 8 : 7) * t.length }), strokeText: (t, x, y) => round.push([t, x, y]),
  fillText: (t, x, y) => drawn.push({ t, x, y, px: ctx.font.includes("14px") ? 14 : 12, color: ctx.fillStyle }), fillRect: (...r) => rects.push(r) };
const line = (lat, lon, kind, rank, z0, z1, name) => [lat, lon, kind, rank, z0, z1, name].join("\t") + "\n";
const W = 390, H = 500, taken = [[326, 0, 390, 250], [0, 464, 230, 500]];
const m = Object.assign(Object.create(TM.prototype), { ctx, w: W, h: H, widths: new Map(), view: { x: 0, y: 0, r: 4 } });
const width = (t, font) => { ctx.font = font; return ctx.measureText(t).width; };
const look = (lat, lon, z) => { const g = L.grid(lat, lon);
  m.view = { x: g[0], y: g[1], r: 40075016.686 / 256 * Math.cos(lat * Math.PI / 180) / 2 ** z }; };
const show = () => { drawn = []; rects = []; round = []; const placed = taken.map(b => b.slice()); m.seaNames(placed, width); return placed; };
const texts = () => drawn.map(d => d.t);
// How many things are wrong with a picture
const wrongs = () => {
  const box = d => [d.x, d.y - d.px * 0.86, d.x + d.t.length * (d.px === 14 ? 8 : 7), d.y - d.px * 0.86 + d.px + 2];
  const meet = (a, b) => a[0] < b[2] - 0.01 && a[2] > b[0] + 0.01 && a[1] < b[3] - 0.01 && a[3] > b[1] + 0.01;
  const bs = drawn.map(box); let n = drawn.length === round.length ? 0 : 1;
  bs.forEach((b, i) => {
    n += b[0] < 0 || b[1] < 0 || b[2] > W || b[3] > H;
    n += taken.filter(t => meet(b, t)).length + bs.slice(i + 1).filter(c => meet(b, c)).length;
    if (drawn[i].color !== "#be1010") n += rects.filter(r => meet(b, [r[0], r[1], r[0] + r[2], r[1] + r[3]])).length;
  });
  return n;
};

// The list: each kind, a long name in its lines, long vowels as they are, and what is wrong left out
const read = L.SeaFloor.readNames;
const list = read("# names 1\n" + line(-36.7, 175.85, "x", 0, 11, 22, "A Reserve:|no fishing") + line(-36.71, 175.86, "W", 1, 13, 13, "T\u016bhua Bay") +
  line(-36.7, 175.85, "q", 0, 11, 22, "no such kind") + line("x", 175.85, "p", 0, 11, 22, "no place") + line("", "", "p", "", "", "", "nor here") +
  line(-91, 175.85, "p", 0, 11, 22, "off the world") + line(-36.7, 181, "p", 0, 11, 22, "and here") +
  line(-36.7, 175.85, "p", 0, 11, 22, "") + "short\tone\n\n" + line(-36.72, 175.87, "p", 2, 14, 22, "CRLF\r") + "-36.7\t175.8\tcut");
out.list = list.map(n => [n.kind, n.rank, n.z0, n.z1, n.lines.join("/")]);
out.at = [list[0].x, list[0].y].map((v, i) => Math.abs(v - L.grid(-36.7, 175.85)[i]) < 0.01);
const at = "-36.71,175.8625", had = read("# names 1\n" + ["a<", "w>", "A^", "Wv", "ao", "p<", "x>", "a=", "a<<", "<", "ap"].map(k => k + at).concat("a", "a<", "a<-36.7", "a<,175.8",
  "a<" + at + ",1", "a<-96.7,175.8", "a<nan,1").map(k => line(-36.7, 175.85, k, 1, 1, 9, k)).join(""));
out.kinds = had.map(n => n.kind + n.side); out.had = had.map(n => [n.hx, n.hy].every((v, i) => Math.abs(v - L.grid(...(n.side ? [-36.71, 175.8625] : [-36.7, 175.85]))[i]) < 0.01));
out.other = [read("").length, read("# names 2\n" + line(-36.7, 175.8, "p", 0, 1, 22, "x")).length];

// Which show at which zoom, how, and where: a rock's to the right of its cross, a bay's over its middle
L.SEA.names = read("# names 1\n" + line(-36.7, 175.85, "p", 0, 12, 22, "Never Fail Rock") + line(-36.704, 175.85, "w", 2, 14, 22, "Some Bay") +
  line(-36.696, 175.85, "W", 1, 13, 13, "Printed Bay") + line(-36.708, 175.85, "x", 0, 11, 22, "A Reserve:|no fishing"));
out.zooms = {};
for (let z = 8; z <= 18; z++) { look(-36.702, 175.85, z); show(); out.zooms[z] = texts().sort(); if (wrongs()) out.zooms[z].push("WRONG"); }
look(-36.7, 175.85, 15); show();
const rock = drawn.find(d => d.t === "Never Fail Rock"); look(-36.704, 175.85, 15); show(); const bay = drawn.find(d => d.t === "Some Bay");
out.rock = [Math.round(rock.x - W / 2), Math.round(rock.y - H / 2), rock.px, rock.color]; out.bay = [Math.round(bay.x + bay.t.length * 3.5 - W / 2), bay.px, bay.color];
out.closed = drawn.filter(d => d.color === "#be1010").map(d => d.t);
// Moved to the edge the rock's name goes to the other side of it, and stays there until the zoom changes
look(-36.7, 175.85, 14); show(); look(-36.7, 175.85, 15); const side = () => { show(); const d = drawn.find(d => d.t === "Never Fail Rock"); return d && Math.sign(d.x + 60 - m.sx(L.SEA.names[0].x)); };
const mid = m.view.x; out.sides = [side()]; m.view.x = mid - 120 * m.view.r; out.sides.push(side()); m.view.x = mid; out.sides.push(side());
look(-36.7, 175.85, 16); out.sides.push(side());

// Where the topo map had it: a name ends there, starts there, stands on it or hangs from it; in two lines, up against it
L.SEA.names = read("# names 1\n" + line(-36.7, 175.853, "a<-36.7,175.85", 1, 12, 22, "Shoe Island|(Motuhoa)") + line(-36.7, 175.849, "a>-36.7,175.851", 1, 12, 22, "Right Island") +
  line(-36.712, 175.85, "a^-36.71,175.85", 1, 12, 22, "On It") + line(-36.713, 175.85, "wv-36.715,175.85", 1, 12, 22, "Under It"));
look(-36.705, 175.85, 13); show();
const box = t => { const d = drawn.find(d => d.t === t), w = d.t.length * (d.px === 14 ? 8 : 7); return [d.x, d.x + w, d.y - d.px * 0.86, d.y + d.px * 0.14 + 2].map(Math.round); };
const px = i => [m.sx(L.SEA.names[i].hx), m.sy(L.SEA.names[i].hy)].map(Math.round), own = i => [m.sx(L.SEA.names[i].x), m.sy(L.SEA.names[i].y)].map(Math.round);
const middle = () => (box("Shoe Island")[2] + box("(Motuhoa)")[3]) / 2 - px(0)[1];
out.ends = [box("Shoe Island")[1] - px(0)[0], box("(Motuhoa)")[1] - px(0)[0], middle()];
out.starts = box("Right Island")[0] - px(1)[0]; out.on = [box("On It")[3] - px(2)[1], (box("On It")[0] + box("On It")[1]) / 2 - px(2)[0]]; out.under = box("Under It")[2] - px(3)[1];
// That 10 off the left edge: the one that starts there is moved in; the one that ends there goes to the other side of its
// place, as far off; further off, and its place too, it has gone
look(-36.705, 175.85, 15); m.view.x = L.SEA.names[1].hx + (W / 2 + 10) * m.view.r; show();
out.past = [px(1)[0], texts().includes("Right Island") && box("Right Island")[0]];
const over = 2 * own(0)[0] - px(0)[0]; out.across = [px(0)[0] < 0, over > 0, box("Shoe Island")[0] - over, box("(Motuhoa)")[0] - over, middle()];
m.view.x += 12 * m.view.r; show(); out.past.push(texts().includes("Right Island"));
m.view.x = L.SEA.names[0].x + (W / 2 + 90) * m.view.r; show(); out.across.push(texts().includes("Shoe Island"));
// Off the bottom: what stood there is under its place, as far off (from its place's other side)
look(-36.7, 175.85, 15); m.view.y = L.SEA.names[3].hy + (H / 2 + 20) * m.view.r; show(); out.up = [px(3)[1] > H, box("Under It")[3] - (2 * own(3)[1] - px(3)[1])];
// No room where the topo map had it (the buttons are there): the other side of its place, in its own letters
L.SEA.names = read("# names 1\n" + line(-36.7, 175.852, "a>-36.7,175.8527", 1, 12, 22, "Some Island")); look(-36.7, 175.85, 15);
const free = taken.splice(0); show(); out.room = [drawn[0].x + 1 > px(0)[0] && drawn[0].px]; taken.push([px(0)[0] - 20, 0, W, H]); show();
out.room.push(drawn.length && Math.round(drawn[0].x + drawn[0].t.length * 8 - (2 * own(0)[0] - px(0)[0])), drawn.length && drawn[0].px);
taken.push([0, 0, own(0)[0], H]); show(); out.room.push(drawn.length); taken.splice(0, 2, ...free); show(); out.room.push(drawn.length);
// but not for other names: a big one there, and all round about
L.SEA.names = read("# names 1\n" + line(-36.703, 175.86, "a>-36.703,175.8527", 0, 12, 22, "A Big One|Of Many|Lines|All Round|About It|As It Is") +
  line(-36.703, 175.852, "a>-36.703,175.8527", 1, 12, 22, "Some Island")); show(); out.room.push(drawn.length);
// An island bigger than the map, with its name printed off it: over the island
L.SEA.names = read("# names 1\n" + line(-36.7, 175.85, "a<-36.7,175.8", 1, 12, 22, "Big Island")); look(-36.7, 175.85, 15); show();
out.big = [px(0)[0] < -300, (box("Big Island")[0] + box("Big Island")[1]) / 2 - own(0)[0]];

// Any names, anywhere, at any zoom: none over another, none off the map, no rock hidden from zoom 13 in
let seed = 5; const rnd = n => (seed = (seed * 16807) % 2147483647) % n;
out.bad = 0; out.shown = 0;
for (let k = 0; k < 150; k++) {
  let t = "# names 1\n";
  for (let i = 0; i < 120; i++) t += line(-36.7 + (rnd(400) - 200) * 1e-4, 175.85 + (rnd(400) - 200) * 1.2e-4, ["p", "w", "a", "x", "P", "W", "A"][rnd(7)].replace(/[wa]/i, k => rnd(2) ? k : k + "<>^vo"[rnd(5)] + (-36.7 + (rnd(400) - 200) * 1e-4).toFixed(6) + "," +
    (175.85 + (rnd(400) - 200) * 1.2e-4).toFixed(6)), rnd(3), 10 + rnd(4), 14 + rnd(6),
    Array.from({ length: 1 + rnd(3) }, () => "ABCDEFGHIJKLMNOPQRSTUVW".slice(0, 2 + rnd(20))).join("|"));
  L.SEA.names = read(t);
  for (let z = 10; z <= 17; z++) { look(-36.7 + (rnd(100) - 50) * 1e-4, 175.85, z); show(); out.bad += wrongs(); out.shown += drawn.length; }
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class TestSeaNames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run(["node", "-e", SEANAMES, "--", PI], capture_output=True, text=True, timeout=120)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout)

    def test_the_list(self):
        self.assertEqual(self.out["list"], [["x", 0, 11, 22, "A Reserve:/no fishing"], ["w", 1, 13, 13, "T\u016bhua Bay"],
                                            ["p", 2, 14, 22, "CRLF"]])
        self.assertEqual((self.out["at"], self.out["other"]), ([True, True], [0, 0]))
        self.assertEqual(self.out["kinds"], ["a<", "w>", "a^", "wv", "ao", "a"])        # where it was only after a w or an a
        self.assertEqual(self.out["had"], [True] * 6)

    def test_at_each_zoom(self):
        closed, rock = ["A Reserve:", "no fishing"], "Never Fail Rock"
        want = {8: [], 9: [], 10: [], 11: closed, 12: closed + [rock], 13: closed + [rock, "Printed Bay"]}
        want.update({14: closed + [rock, "Some Bay"], 15: closed + [rock, "Some Bay"]})
        want.update({16: [rock, "Some Bay"], 17: [rock]})   # the reserve's middle is off the map, then the bay's by the scale
        for z in range(8, 18):
            self.assertEqual(self.out["zooms"][str(z)], sorted(want[z]), z)

    def test_where_they_go(self):
        self.assertEqual(self.out["rock"], [7, 4, 14, "#000"])          # beside its cross, level with it
        self.assertEqual(self.out["bay"], [0, 12, "#003896"])
        self.assertEqual(self.out["closed"], ["A Reserve:", "no fishing"])
        self.assertEqual(self.out["sides"], [1, -1, -1, 1])

    def test_on_a_side(self):
        ends = self.out["ends"]
        self.assertTrue(ends[0] == ends[1] == 0 and abs(ends[2]) <= 1, ends)    # both lines end at it, level with it
        self.assertEqual(self.out["starts"], 0)
        self.assertTrue(abs(self.out["on"][0]) <= 1 and abs(self.out["on"][1]) <= 1 and abs(self.out["under"]) <= 1, self.out)
        self.assertEqual(self.out["past"], [-10, 4, False])

    def test_off_the_map(self):
        across = self.out["across"]     # that has gone off it, the other side of the island hasn't: both lines start there
        self.assertTrue(across[0] and across[1] and across[2] == across[3] == 0 and abs(across[4]) <= 1 and across[5] is False, across)
        self.assertTrue(self.out["up"][0] and abs(self.out["up"][1]) <= 1, self.out["up"])
        self.assertTrue(self.out["big"][0] and abs(self.out["big"][1]) <= 1, self.out["big"])

    def test_no_room(self):
        room = self.out["room"]
        self.assertTrue(room[0] == 14 and abs(room[1]) <= 1 and room[2] == 14, room)    # it ends as far off, as big
        self.assertEqual(room[3:], [0, 1, 6])                   # and with none there either it isn't shown

    def test_none_over_another(self):
        self.assertEqual(self.out["bad"], 0)
        self.assertGreater(self.out["shown"], 10000)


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


# The aerial photos: a tile of a zoom far out laid in pieces, the zoom for the screen's own pixels, and what a map
# showing them asks the Pi for
AERIAL = r"""
const path = require("path"), TropoMap = require(path.join(process.argv[process.argv.length - 1], "map.js")), L = TropoMap.lib;
const out = { n: {}, off: {}, whole: {} };
// Where a piece's far corner and its middle are from where laying it by three corners puts them, in pixels of the tile:
// the worst of a tile's pieces, and of the tile laid whole, at each zoom, from the Far North to Wellington and East Cape
const err = (z, x, y, k) => {
  const [nw, ne, sw] = L.Pack.cornersOf(z, x, y, k), m = Math.hypot(ne[0] - nw[0], ne[1] - nw[1]) / (256 / k);
  let w = 0;
  for (const [u, v] of [[1, 1], [0.5, 0.5]]) {
    const g = L.grid(L.tileLat(y + v / k, z), L.tileLon(x + u / k, z));
    w = Math.max(w, Math.hypot(nw[0] + (ne[0] - nw[0]) * u + (sw[0] - nw[0]) * v - g[0],
                               nw[1] + (ne[1] - nw[1]) * u + (sw[1] - nw[1]) * v - g[1]) / m);
  }
  return w;
};
for (let z = 8; z <= 15; z++) {
  const n = out.n[z] = L.Pack.pieces(z);
  out.off[z] = out.whole[z] = 0;
  for (const [lat, lon] of [[-34.6, 172.9], [-36.97, 176.08], [-41.3, 174.8], [-37.7, 178.5], [-39.3, 174.1]]) {
    const x = Math.floor(L.tileX(lon, z)), y = Math.floor(L.tileY(lat, z));
    out.whole[z] = Math.max(out.whole[z], err(z, x, y, 1));
    for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) out.off[z] = Math.max(out.off[z], err(z, x + i / n, y + j / n, n));
  }
}
const one = L.SEA.corners(15, 32384, 19968), same = L.Pack.cornersOf(15, 32384, 19968, 1);
out.same = JSON.stringify(one) === JSON.stringify(same);
// What the Pi says there is, read as the page does: the photos and the sea floor each from its own place
const pi = JSON.parse(process.env.PI);
let asked = [];
globalThis.fetch = async url => { asked.push(url); return { json: async () => pi[url], text: async () => "" }; };
globalThis.Image = class { set src(u) { out.src = (out.src || []).concat(u); setTimeout(() => this.onload(), 0); } };
const idle = async p => { for (let i = 0; i < 400 && (p.going || p.queue.length); i++) await new Promise(done => setTimeout(done, 5)); };
(async () => {
  const A = L.AERIAL;
  await A.read(); await L.SEA.read();
  out.asked = asked.slice(); out.sea = L.SEA.info; out.names = A.names.length;
  out.has = [A.has(8, 253, 156), A.has(8, 252, 156), A.has(15, 32384, 19968), A.has(16, 64768, 39936)];
  out.zoom = [1, 1.5, 2, 3].map(d => [2000, 480, 60, 10, 5, 1.9, 0.5].map(r => A.zoom(r, -36.6, d)));
  out.sea_zoom = [1, 3].map(d => { L.SEA.info = { zmin: 8, zmax: 15 }; return [480, 7.6].map(r => L.SEA.zoom(r, -36.6, d)); });
  // A map showing them is drawn again as its tiles come, each asked for once; a map showing something else isn't
  const map = { layerId: "aerial", kick() {} }, other = { layerId: "sea", kick() {} }, keys = ["8/253/156", "15/32384/19968"];
  A.maps.add(map); A.maps.add(other); A.want(map, keys); A.want(map, keys);
  await idle(A);
  out.there = [!!A.tile(8, 253, 156), !!A.tile(15, 32384, 19968), A.tile(15, 1, 1), map.dirty === true, "dirty" in other];
  // A big screen has more tiles in view than are usually kept: none of them is dropped while it wants them
  const many = [];
  for (let i = 0; i < 300; i++) many.push("15/" + (32000 + i) + "/19968");
  A.want(map, many); await idle(A);
  out.kept = many.filter(k => A.tiles.has(k)).length;
  A.want(map, keys); A.want(map, ["15/1/1"]); await idle(A);       // and back to a phone's few: the rest go
  out.after = A.tiles.size;
  console.log(JSON.stringify(out));
})();
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class TestAerial(unittest.TestCase):
    def test_photos_where_they_belong(self):
        from test_map_packs import AERIAL as FILES, AERIAL_INFO, listing
        import map_packs
        with tempfile.TemporaryDirectory() as tmp:
            p = map_packs.Pack(tmp, "aerial")
            j = p.start(listing(FILES))
            for n in j["send"]:
                p.put(j["id"], n, 0, FILES[n])
            info, have = p.finish(j["id"], AERIAL_INFO), p.have()
        pi = {"/api/maps": {"ok": True, "sea": None, "aerial": info}, "/maps/aerial/%s/have.json" % info["v"]: have}
        r = subprocess.run(["node", "-e", AERIAL, "--", PI], capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, PI=json.dumps(pi)))
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["n"], {"8": 4, "9": 4, "10": 2, "11": 2, "12": 1, "13": 1, "14": 1, "15": 1})
        for z, off in out["off"].items():                   # in pieces, a third of a pixel at the worst
            self.assertLess(off, 0.35, z)
        self.assertGreater(out["whole"]["8"], 3)            # whole, a zoom 8 tile's corner would be pixels out
        self.assertTrue(out["same"])                        # (and a piece that is all of a tile is the tile)
        self.assertEqual(out["asked"], ["/api/maps", "/maps/aerial/%s/have.json" % info["v"], "/api/maps"])
        self.assertEqual((out["sea"], out["names"]), (None, 0))
        self.assertEqual(out["has"], [True, False, True, False])
        # At 2 km, 480, 60, 10, 5, 1.9 and 0.5 m a pixel, on screens of 1, 1.5, 2 and 3 pixels to one: the zoom whose
        # pixel is nearest the screen's (zoom 14's is 7.7 m there, 15's 3.8), within the zooms there are
        self.assertEqual(out["zoom"], [[8, 8, 11, 14, 15, 15, 15], [8, 9, 12, 14, 15, 15, 15],
                                       [8, 9, 12, 15, 15, 15, 15], [8, 9, 12, 15, 15, 15, 15]])
        self.assertEqual(out["sea_zoom"], [[8, 14], [8, 14]])           # the sea floor's doesn't go by the screen
        self.assertEqual(out["src"][:2], ["/maps/aerial/%s/%s" % (info["v"], k) for k in ("8/253/156", "15/32384/19968")])
        self.assertEqual(out["there"], [True, True, None, True, False])
        self.assertEqual(out["kept"], 300)
        self.assertLess(out["after"], 200)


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
