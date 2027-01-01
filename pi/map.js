// map.js - the GPS and APRS pages' map (panel.html): the North Island as the radio's own map draws it, from the same
// two files the radio has: the firmware's built-in basemap (coast, water, rivers, roads, DOC's tracks and huts, towns,
// peaks and spot heights) and the height map its contour lines come from. The Pi keeps both in maps/ and only serves
// them; the phone draws the map, and fetches and reads the files once for both pages. On top: the radio's tracks,
// waypoints and position; on the APRS page the stations heard, their trails, a tap picking one; and on both the places
// you have put on the map yourself (hold a spot, or the pin button; a tap on one opens it). Drag to pan, pinch or
// scroll to zoom, double-tap to zoom in. The button at the top left picks the layer: the topo map; the sea floor, in a
// bare map, the same with no contour lines on it; or the aerial photos over the topo map (both the T-Deck's own maps,
// once they're on the Pi: map_packs.py). Under all of it, and round it as far as one cares to go, lies the whole world:
// the land in the colours satellites see it in, the water, and the countries' borders (maps/world.map, World).
//
// The files' formats are the firmware's (cheeseoverdose/tropo, docs/spec/navigate.md 7 and 9): the
// readers here do what its basemap.c and topo.c do, and tests/test_map_js.py checks them against what the radio's
// readers give. The map is drawn on the NZTM2000 grid, as the Topo50 maps are, so the height map needs no turning; out
// at sea round New Zealand that grid goes over into the map of the world that everybody knows (grid()).
//
// Sources, as the firmware credits them: Toitū Te Whenua LINZ (the 8 m DEM, the Gazetteer, Topo50's lakes, rivers and
// streams) and the Department of Conservation (huts, tracks), CC BY 4.0; Natural Earth (rivers, roads, towns), public
// domain.
"use strict";
(function (root) {

// The map's credits, as its sources ask for them (maps/README.md): always in its corner, the whole of them a tap away
const CREDIT = "Sourced from LINZ, DOC. CC BY 4.0 ⓘ";
const CREDITS =
  "<p><b>Map data</b></p>" +
  "<p>Sourced from the LINZ Data Service and licensed by Toitū Te Whenua Land Information New Zealand for re-use " +
  "under the Creative Commons Attribution 4.0 International licence: the heights and contour lines (NZ " +
  "Contour-Interpolated 8m DEM), the coast, lakes, rivers and streams, peak and town names (NZ Gazetteer).</p>" +
  "<p>Crown Copyright: Department of Conservation Te Papa Atawhai 2026, licensed under the Creative Commons " +
  "Attribution 4.0 International licence: huts and tracks (DOC Huts, DOC Walking Experiences), as DOC listed them " +
  "in December 2026. They may now be out of date: check with DOC before you count on a hut or a track.</p>" +
  "<p>Natural Earth (public domain): rivers away from the tracks, roads, the larger towns.</p>" +
  "<p>The rest of the world: coasts, lakes, rivers and borders are Natural Earth's (public domain), New Zealand's " +
  "coast and larger lakes LINZ's; the colour of the land is NASA's Blue Marble (Reto Stöckli, NASA Earth " +
  "Observatory), as it is in summer. A border is where Natural Earth has it; dashed, it is in dispute.</p>" +
  "<p>Changed from the originals: simplified, cut to the North Island, put on the NZTM2000 grid and packed in the " +
  "radio's map formats; contour lines and spot heights worked out from the heights. Not endorsed by LINZ or DOC.</p>" +
  "<p>Licence: creativecommons.org/licenses/by/4.0</p>" +
  "<p>An overview, not a map to navigate by: carry the 1:50,000 map and a compass, and don't rely on a GPS alone.</p>";

// --- NZTM2000: the transverse Mercator projection as LINZ publishes it (LINZG25700), as the radio's nav_nz.c ---
const OX = 1800000, OY = 5800000;      // the map's own origin on the grid: coordinates near it keep their precision
const GA = 6378137, GF = 1 / 298.257222101, E2 = 2 * GF - GF * GF, K0 = 0.9996, FE = 1600000, FN = 10000000, LON0 = 173;
const E4 = E2 * E2, E6 = E4 * E2;
const MA0 = 1 - E2 / 4 - 3 * E4 / 64 - 5 * E6 / 256, MA2 = 3 / 8 * (E2 + E4 / 4 + 15 * E6 / 128),
  MA4 = 15 / 256 * (E4 + 3 * E6 / 4), MA6 = 35 * E6 / 3072;
// Degrees to [east, north] in meters on the grid, less the map's origin
function nztm(latDeg, lonDeg) {
  const phi = latDeg * Math.PI / 180, w = (lonDeg - LON0) * Math.PI / 180;
  const s = Math.sin(phi), c = Math.cos(phi), t2 = (s / c) * (s / c);
  const den = 1 - E2 * s * s, nu = GA / Math.sqrt(den), psi = den / (1 - E2);
  const m = GA * (MA0 * phi - MA2 * Math.sin(2 * phi) + MA4 * Math.sin(4 * phi) - MA6 * Math.sin(6 * phi));
  const w2 = w * w, c2 = c * c, p2 = psi * psi, p3 = p2 * psi;
  const e = nu * w * c * (1 + w2 * c2 / 6 * (psi - t2) +
    w2 * w2 * c2 * c2 / 120 * (4 * p3 * (1 - 6 * t2) + p2 * (1 + 8 * t2) - 2 * psi * t2 + t2 * t2));
  const n = m + nu * s * c * w2 / 2 * (1 + w2 * c2 / 12 * (4 * p2 + psi - t2) +
    w2 * w2 * c2 * c2 / 360 * (8 * p2 * p2 * (11 - 24 * t2) - 28 * p3 * (1 - 6 * t2) + p2 * (1 - 32 * t2) - 2 * psi * t2 + t2 * t2));
  return [FE + K0 * e - OX, FN + K0 * n - OY];
}
// The rest of the world. The further from New Zealand the more that grid bends, and a quarter of the way round the world
// it comes apart. So in the sea round the country, from some 990 km off its middle to 1950, it goes over into Mercator's
// map of the world, as web maps have it, as large as the grid is at 41 degrees south: New Zealand is on its own grid
// exactly, Australia and all beyond it on the other, and what little is in between is only pulled a little
const HOME = -41, NEAR = 8.9, FAR = 17.5;      // degrees from there; a degree of longitude counts for 0.76 of one
const KM = K0 * GA / Math.sqrt(1 - E2 * Math.sin(HOME * Math.PI / 180) ** 2) * Math.cos(HOME * Math.PI / 180);
const HX = FE - OX, HY = nztm(HOME, LON0)[1], AROUND = 2 * Math.PI * KM;       // (once round the world, on the map)
const psi = lat => Math.asinh(Math.tan(lat * Math.PI / 180)), PSI = psi(HOME), HOME_Y = HY - KM * PSI;
const off = (lat, d) => Math.hypot(lat - HOME, 0.76 * d);
const ENDS = [HOME_Y + KM * psi(-85), HOME_Y + KM * psi(85)];        // of the map of the world, down and up
// Degrees to the map: anywhere (lonDeg goes on past 180, for whoever goes on past there: gridOn())
function gridOn(latDeg, lonDeg) {
  const turns = Math.round((lonDeg - LON0) / 360) * 360, d = lonDeg - LON0 - turns, t = off(latDeg, d), on = turns / 360 * AROUND;
  if (t <= NEAR) { const g = nztm(latDeg, LON0 + d); g[0] += on; return g; }
  const x = HX + KM * d * Math.PI / 180, y = HOME_Y + KM * psi(latDeg);
  if (t >= FAR) return [x + on, y];
  const g = nztm(latDeg, LON0 + d), s = (t - NEAR) / (FAR - NEAR), w = s * s * s * (s * (s * 6 - 15) + 10);
  return [g[0] + (x - g[0]) * w + on, g[1] + (y - g[1]) * w];
}
const grid = (latDeg, lonDeg) => gridOn(latDeg, lonDeg - Math.round((lonDeg - LON0) / 360) * 360);
// And back: the latitude and longitude of a point of the map, to a centimeter all over New Zealand (guess, see where
// that is, correct)
function ungrid(x, y) {
  x -= Math.round((x - HX) / AROUND) * AROUND;
  let lat = Math.atan(Math.sinh((y - HOME_Y) / KM)) * 180 / Math.PI, lon = LON0 + (x - HX) / KM * 180 / Math.PI;
  if (off(lat, lon - LON0) < FAR + 5) for (let i = 0; i < 50; i++) {
    const g = grid(lat, lon), dx = x - g[0], dy = y - g[1];
    lat += dy / 110950;
    lon += dx / (111320 * Math.cos(lat * Math.PI / 180));
    if (Math.abs(dx) + Math.abs(dy) < 1e-4) break;
  }
  return [lat, lon > 180 ? lon - 360 : lon < -180 ? lon + 360 : lon];
}
// How many meters on the ground one of the map's is there: one in New Zealand
function meters(x, y) {
  const a = ungrid(x - 500, y), b = ungrid(x + 500, y), k = Math.PI / 180, d = ((b[1] - a[1] + 540) % 360 - 180) * k * Math.cos((a[0] + b[0]) / 2 * k);
  return Math.hypot(d, (b[0] - a[0]) * k) * 6371.0088;
}

// --- The basemap (navigate.md 7.2): its lines, named points and spot heights ---
const BM = { COAST: 0, LAKE: 1, RIVER: 2, HIGHWAY: 3, ROAD: 4, TRACK: 5, EDGE: 6, TOWN: 0, PEAK: 1, HUT: 2 };

// Every line's vertices in the blob's order, as the radio's basemap_lines gives them: vertex(kind, cls, first, lat,
// lon, chunk) with lat and lon in 1e-7 degree (first: a line starts; chunk: so does one of the blob's chunks); then
// every named point, as basemap_points: point(kind, cls, lat, lon, height, name); then the spot heights, spot(cls, lat,
// lon, height)
function walkBasemap(buf, vertex, point, spot) {
  const b = new Uint8Array(buf), dv = new DataView(buf instanceof ArrayBuffer ? buf : b.buffer, b.byteOffset, b.length);
  const u16 = o => b[o] | (b[o + 1] << 8), u32 = o => dv.getUint32(o, true);
  if (b.length < 64 || u32(0) !== 0x4D424E54 || b[4] !== 3 || u16(6) !== 64 || u16(16) === 0)
    throw new Error("that isn't a basemap of version 3");
  const LAT = dv.getInt32(8, true), LON = dv.getInt32(12, true), U = u16(16);
  const lo = u32(28), ll = u32(32), po = u32(36), pl = u32(40), se = u32(44), so = u32(60);
  if (lo < 64 || lo + ll > b.length || po < 64 || po + pl > b.length) throw new Error("the basemap is damaged");
  // Lines: chunks of a 16-byte header and Exp-Golomb deltas
  for (let p = lo, end = lo + ll; end - p >= 16;) {
    const kc = b[p], kind = kc & 15, cls = kc >> 4, k = b[p + 1] & 7, next = p + 16 + u16(p + 2);
    if (next > end) break;
    let la = u16(p + 12), ln = u16(p + 14), q = p + 16, byte = 0, left = 0;
    vertex(kind, cls, true, LAT + la * U, LON + ln * U, true);
    const bit = () => {
      if (left === 0) {
        if (q >= next) return -1;
        byte = b[q++]; left = 8;
      }
      left--;
      return (byte >> left) & 1;
    };
    const eg = () => {      // a zig-zag Exp-Golomb code of order k, or null at the end
      let z = 0, c;
      while ((c = bit()) === 0) if (++z > 24) return null;
      if (c < 0) return null;
      let w = 1;
      for (let i = z + k; i > 0; i--) {
        if ((c = bit()) < 0) return null;
        w = w * 2 + c;
      }
      const v = w - (1 << k);
      return v % 2 ? -(v + 1) / 2 : v / 2;
    };
    let up = false;
    for (;;) {
      const dla = eg();
      if (dla === null) break;
      const dlo = eg();
      if (dlo === null) break;
      if (!up && dla === 0 && dlo === 0) { up = true; continue; }    // the pen lifts: the next pair moves
      la += dla; ln += dlo;
      vertex(kind, cls, up, LAT + la * U, LON + ln * U, false);
      up = false;
    }
    p = next;
  }
  // Named points: kind and class, latitude and longitude in steps, a peak's height, the name
  for (let p = po, end = po + pl; end - p >= 5;) {
    const kind = b[p] & 15, cls = b[p] >> 4, la = u16(p + 1), ln = u16(p + 3);
    let q = p + 5, height = 0;
    if (kind === BM.PEAK) {
      if (end - q < 2) break;
      height = u16(q); q += 2;
    }
    let name = "";
    while (q < end && b[q] !== 0) name += String.fromCharCode(b[q++]);
    if (q >= end) break;
    point(kind, cls, LAT + la * U, LON + ln * U, height, name);
    p = q + 1;
  }
  // Spot heights: class 2's, then class 3's, each by latitude
  if ((b[5] & 2) && so >= po + pl && so + 4 <= se && se <= b.length) {
    let s = so + 4;
    for (const [cls, n] of [[2, u16(so)], [3, u16(so + 2)]]) {
      let la = 0;
      for (let i = 0; i < n && s < se; i++) {
        let v = 0, sh = 0;
        for (; s < se && sh <= 28; sh += 7) {
          const c = b[s++];
          v += (c & 0x7f) * Math.pow(2, sh);
          if (!(c & 0x80)) break;
        }
        la += v;
        if (se - s < 3) break;
        const w = b[s] | (b[s + 1] << 8) | (b[s + 2] << 16);
        s += 3;
        spot(cls, LAT + la * U, LON + (w & 0x7fff) * U, (w >>> 15) * 10);
      }
    }
  }
}

// The basemap as the map draws it: on the grid, each of the blob's chunks with its box, and the water's rings whole
// (the blob has them in pieces: a ring goes on from one chunk to the next, and a wide river's ring has pieces of two
// kinds, which the blob keeps apart)
function readBasemap(buf) {
  const lines = [], points = [], spots = [], pieces = [];
  let cur = null, piece = null;
  const end = () => {
    if (cur) { cur.xy = Float32Array.from(cur.xy); cur.start = Int32Array.from(cur.start); cur.box = boxOf(cur.xy); lines.push(cur); }
    cur = null;
  };
  walkBasemap(buf, (kind, cls, first, lat, lon, chunk) => {
    const [x, y] = grid(lat * 1e-7, lon * 1e-7);
    if (chunk) { end(); cur = { kind, cls, xy: [], start: [], n: 0 }; }
    if (first) cur.start.push(cur.n);
    cur.xy.push(x, y); cur.n++;
    if (kind === BM.COAST || kind === BM.LAKE || kind === BM.EDGE) {
      const key = lat + "," + lon;
      if (first) { piece = { kind, cls, xy: [], first: key }; pieces.push(piece); }
      piece.xy.push(x, y); piece.last = key;
    } else piece = null;
  }, (kind, cls, lat, lon, h, name) => {
    const [x, y] = grid(lat * 1e-7, lon * 1e-7);
    points.push({ kind, cls, x, y, h, name, la: lat * 1e-7, lo: lon * 1e-7 });
  }, (cls, lat, lon, h) => {
    const [x, y] = grid(lat * 1e-7, lon * 1e-7);
    spots.push({ cls, x, y, h, la: lat * 1e-7, lo: lon * 1e-7 });
  });
  end();
  return { lines, rings: stitch(pieces), points, spots };
}

// Pieces of rings into whole rings: each piece goes on with the one of its class that starts where it ends
function stitch(pieces) {
  const rings = [], open = new Map();
  const ring = (xy, cls, outline) => { const a = Float32Array.from(xy); rings.push({ cls, outline, xy: a, box: boxOf(a) }); };
  for (const p of pieces) {
    if (p.first === p.last && p.xy.length >= 8) { ring(p.xy, p.cls, p.kind === BM.EDGE && p.cls === 0); continue; }
    const k = p.cls + ":" + p.first;
    if (!open.has(k)) open.set(k, []);
    open.get(k).push(p);
  }
  for (const list of open.values()) {
    for (const p of list) {
      if (p.used) continue;
      p.used = true;
      const xy = p.xy.slice();
      let last = p.last, outline = p.kind === BM.EDGE && p.cls === 0;
      for (let guard = 0; last !== p.first && guard < 100000; guard++) {
        const q = (open.get(p.cls + ":" + last) || []).find(c => !c.used);
        if (!q) break;
        q.used = true;
        for (let i = 2; i < q.xy.length; i++) xy.push(q.xy[i]);
        last = q.last;
        outline = outline || (q.kind === BM.EDGE && q.cls === 0);
      }
      if (xy.length >= 6) ring(xy, p.cls, outline);
    }
  }
  return rings;
}

function boxOf(xy) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (let i = 0; i < xy.length; i += 2) {
    const x = xy[i], y = xy[i + 1];
    if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
  }
  return [x0, y0, x1, y1];
}

// --- The height map (navigate.md 9): blocks of 2.4 km on the NZTM2000 grid, each a base tile of 160 m squares and up
// to nine fine tiles of 32 m squares, each tile's heights in a code of its own ---
const T_BASE = 15, T_SUB = 3, T_FINE = 25, T_RATIO = 5, T_MAX = 4095;
const RUN_BITS = [0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 9, 10, 11, 12, 13, 14, 15];
const UNIT = [1, 1, 1, 1, 3, 5, 7, 9];
const START = [[0, 4, 8, 16, 12, 10, 10, 10, 4, 8, 12, 24, 16, 12, 12, 12, 8], [0, 2, 3, 5, 3, 2, 2, 2, 5, 5, 5, 10, 6, 5, 4, 4, 1]];
const EDGE = 8, AFTER_RUN = 16, MODELS = 17;
const roughClass = r => r === 0 ? 0 : r < 3 ? 1 : r < 6 ? 2 : r < 11 ? 3 : r < 22 ? 4 : r < 34 ? 5 : r < 45 ? 6 : 7;
const clamp = v => v < 0 ? 0 : v > T_MAX ? T_MAX : v;

class Topo {
  constructor(buf) {
    const b = this.b = new Uint8Array(buf);
    const g32 = o => (b[o] | (b[o + 1] << 8) | (b[o + 2] << 16) | (b[o + 3] << 24)) >>> 0;
    this.g24 = o => b[o] | (b[o + 1] << 8) | (b[o + 2] << 16);
    if (b.length < 64 || String.fromCharCode(b[0], b[1], b[2], b[3]) !== "TNTP" || b[4] !== 1 || b[18] !== T_BASE ||
        b[19] !== T_SUB || b[22] !== T_FINE || b[5] === 0)
      throw new Error("that isn't a height map of version 1");
    this.step = b[5];
    this.cell = b[6] | (b[7] << 8);
    this.west = g32(8) | 0; this.north = g32(12) | 0;
    this.sx = b[16]; this.sy = b[17]; this.across = b[20]; this.down = b[21];
    this.length = g32(24); this.data = g32(36);
    if (this.length > b.length || this.cell % T_RATIO || this.data > this.length) throw new Error("the height map is damaged");
    this.bx = this.across * this.sx; this.by = this.down * this.sy;
    this.blockM = this.cell * T_BASE;
    this.fineM = this.cell / T_RATIO;
    this.blocks = new Map();    // block index -> its tables (null: sea, or none)
  }
  // A block's tiles: which fine ones it has, each tile's code (offset, length); null for sea
  block(bx, by) {
    if (bx < 0 || by < 0 || bx >= this.bx || by >= this.by) return null;
    const key = by * this.bx + bx;
    if (this.blocks.has(key)) return this.blocks.get(key);
    let out = null;
    const b = this.b, g24 = this.g24;
    const sheet = Math.floor(by / this.sy) * this.across + Math.floor(bx / this.sx);
    const t = 64 + sheet * 4, table = (b[t] | (b[t + 1] << 8) | (b[t + 2] << 16) | (b[t + 3] << 24)) >>> 0;
    const blocks = this.sx * this.sy, k = (by % this.sy) * this.sx + bx % this.sx;
    if (table && table <= this.data && this.data - table >= (blocks + 1) * 3) {
      const at = g24(table + k * 3), end = g24(table + k * 3 + 3);
      if (at >= this.data && end <= this.length && end > at && end - at >= 4) {
        const mask = b[at] | (b[at + 1] << 8), len = [b[at + 2] | (b[at + 3] << 8)];
        let n = 0;
        for (let i = 0; i < 9; i++) if ((mask >> i) & 1) n++;
        if (!(mask >> 9) && end - at >= 4 + 2 * n) {
          let sum = len[0];
          for (let i = 0, j = 0; i < 9; i++) {
            let l = 0;
            if ((mask >> i) & 1) { l = b[at + 4 + 2 * j] | (b[at + 5 + 2 * j] << 8); j++; }
            len.push(l); sum += l;
          }
          if (sum <= end - at - 4 - 2 * n) out = { bx, by, mask, len, codes: at + 4 + 2 * n, tiles: new Map() };
        }
      }
    }
    this.blocks.set(key, out);
    return out;
  }
  // A tile's heights, row by row from the north, in steps (tile -1 the base tile, 0 to 8 the fine ones): a
  // Uint16Array of side by side, or null
  tile(blk, tile) {
    if (!blk || !blk.len[tile + 1]) return null;
    if (blk.tiles.has(tile)) return blk.tiles.get(tile);
    let at = blk.codes;
    for (let i = 0; i < tile + 1; i++) at += blk.len[i];
    const out = decodeTile(this.b, at, at + blk.len[tile + 1], tile < 0 ? T_BASE + 1 : T_FINE + 1, tile >= 0);
    blk.tiles.set(tile, out);
    return out;
  }
}

// A tile's code back into its heights: what topo.c's topo_tile does, with topo_code.h's guesses and models
function decodeTile(b, at, end, side, fine) {
  let p = at, cur = 0, left = 0, bad = false;
  const bit = () => {
    if (left === 0) {
      if (p >= end) { bad = true; return 0; }
      cur = b[p++]; left = 8;
    }
    left--;
    return (cur >> left) & 1;
  };
  const bits = n => { let v = 0; while (n-- > 0) v = v * 2 + bit(); return v; };
  const rice = k => {
    let q = 0;
    while (q < 20 && bit()) q++;
    return q === 20 ? bits(13) : q * (1 << k) + bits(k);
  };
  const sum = START[fine ? 1 : 0].slice(), count = new Array(MODELS).fill(4);
  let run = 0;
  const kOf = c => { let k = 0; while (count[c] * (1 << k) < sum[c] && k < 12) k++; return k; };
  const learn = (c, size) => {
    sum[c] += size > 2047 ? 2047 : size;
    if (++count[c] >= 32) { sum[c] >>= 1; count[c] >>= 1; }
  };
  const countOf = v => v % 2 ? -(v + 1) / 2 : v / 2;
  const s = new Uint16Array(side * side), last = side - 1;
  for (let y = 0; y < side; y++) {
    const r = y * side, u = r - side, u2 = r - 2 * side;
    let x = 0;
    if (y === 0) s[x++] = clamp(bits(12));
    while (x < side) {
      let guess, model, unit, flat = 0;
      if (x === 0 || y === 0 || x === last || y === last) {
        let p1, p2, corner;
        if (x === 0 || (x === last && y !== 0 && y !== last)) {
          p1 = s[u + x]; p2 = y >= 2 ? s[u2 + x] : p1; corner = y === last;
        } else {
          p1 = s[r + x - 1]; p2 = x >= 2 ? s[r + x - 2] : p1; corner = x === last;
        }
        const c = roughClass(3 * Math.abs(p1 - p2));
        guess = clamp(p1 + Math.trunc(7 * (p1 - p2) / 8));
        model = EDGE + c; unit = corner ? 1 : UNIT[c];
      } else {
        const w = s[r + x - 1], n = s[u + x], nw = s[u + x - 1], ne = s[u + x + 1];
        const ww = x >= 2 ? s[r + x - 2] : w, nn = y >= 2 ? s[u2 + x] : n;
        const c = roughClass(Math.abs(w - nw) + Math.abs(n - nw) + Math.abs(ne - n));
        const g = 14 * w + 9 * n - 4 * nw + 4 * ne - 3 * ww - 4 * nn + 8;
        guess = g < 0 ? 0 : clamp(g >> 4);
        model = c; unit = UNIT[c]; flat = w;
      }
      if (model !== 0) {
        const cnt = countOf(rice(kOf(model)));
        s[r + x++] = clamp(guess + cnt * unit);
        learn(model, Math.abs(cnt));
        continue;
      }
      // Flat ground inside the tile: a run at that height
      const room = side - 1 - x;
      let len = 0, cut = false;
      while (len < room) {
        const block = 1 << RUN_BITS[run];
        if (bit()) {
          if (len + block > room) len = room;
          else { len += block; if (run < 31) run++; }
          continue;
        }
        len += bits(RUN_BITS[run]);
        if (run > 0) run--;
        cut = true;
        break;
      }
      if (len > room || (cut && len === room)) { bad = true; len = room; cut = false; }
      while (len-- > 0) s[r + x++] = flat;
      if (cut) {
        const down = bit(), size = rice(kOf(AFTER_RUN));
        s[r + x++] = clamp(down ? flat - size - 1 : flat + size + 1);
        learn(AFTER_RUN, size);
      }
    }
    if (bad) return null;
  }
  return s;
}

// The contour lines of a tile's heights (marching squares, navigate.md 9.4): segments as x0, y0, x1, y1 in the map's
// meters, lines every `every` meters, those on a multiple of five times that apart. A sample of s steps stands for
// s + 1/2, so no corner is ever on a line; a saddle is told by the mean of its four corners. skip(i, j) leaves a
// square out
function contours(h, side, x0, y0, cell, step, every, skip) {
  const lines = [], index = [];
  const H = i => h[i] * step + step / 2;
  for (let j = 0; j < side - 1; j++) {
    for (let i = 0; i < side - 1; i++) {
      if (skip && skip(i, j)) continue;
      const a = H(j * side + i), bb = H(j * side + i + 1), c = H((j + 1) * side + i + 1), d = H((j + 1) * side + i);
      const lo = Math.min(a, bb, c, d), hi = Math.max(a, bb, c, d);
      let L = Math.ceil(lo / every) * every;
      if (L > hi) continue;
      const xa = x0 + i * cell, xb = xa + cell, ya = y0 - j * cell, yb = ya - cell;
      for (; L < hi; L += every) {
        const cs = (a > L ? 8 : 0) | (bb > L ? 4 : 0) | (c > L ? 2 : 0) | (d > L ? 1 : 0);
        if (cs === 0 || cs === 15) continue;
        const out = L % (5 * every) === 0 ? index : lines;
        const top = () => [xa + (L - a) / (bb - a) * cell, ya], right = () => [xb, ya - (L - bb) / (c - bb) * cell];
        const bottom = () => [xa + (L - d) / (c - d) * cell, yb], leftE = () => [xa, ya - (L - a) / (d - a) * cell];
        const seg = (p, q) => out.push(p[0], p[1], q[0], q[1]);
        switch (cs) {
          case 1: case 14: seg(leftE(), bottom()); break;
          case 2: case 13: seg(bottom(), right()); break;
          case 3: case 12: seg(leftE(), right()); break;
          case 4: case 11: seg(top(), right()); break;
          case 6: case 9: seg(top(), bottom()); break;
          case 7: case 8: seg(top(), leftE()); break;
          case 5: case 10: {
            const above = (a + bb + c + d) / 4 > L;
            // b and d above (5), a and c (10): joined through the middle when it is above
            if ((cs === 5) === above) { seg(top(), leftE()); seg(bottom(), right()); }
            else { seg(top(), right()); seg(leftE(), bottom()); }
            break;
          }
        }
      }
    }
  }
  return { lines: Float32Array.from(lines), index: Float32Array.from(index) };
}

// --- The T-Deck's own maps (map_packs.py), each one for every map on the page: Web Mercator tiles of 256 pixels,
// only where the pack has them. The sea floor: only where there are depths, with the land in its tiles bare (the coast,
// roads and tracks, no contour lines); and its names, written over them by the map itself (seaNames) so they're as sharp
// at any zoom. The aerial photos: LINZ's, as the T-Deck shows them ---
const MERC = 40075016.686 / 256;       // meters a pixel at zoom 0, on the equator
const TILES_KEPT = 140, FETCHES = 6;
const SEA_CREDIT = "Not for navigation<br>LINZ, DOC CC BY 4.0; NIWA ⓘ";       // as on the T-Deck; info.txt has the rest
const AERIAL_CREDIT = "Sourced from LINZ. CC BY 4.0 ⓘ";                         // as on the T-Deck, over the photos
const AERIAL_ABOUT = ["Aerial imagery published by Toitū Te Whenua LINZ as open data (LINZ Basemaps), CC BY 4.0: " +
  "sourced from LINZ. Packed as the T-Deck's map builder packs it; not endorsed by LINZ.",
  "The photos were flown in different years: a track, a slip or a building may have changed since."];
const SEA_DETAIL = 17;                                  // from this zoom in it has tiles only where a survey is that fine
const SEA_NAMES = 200, ALL_ROCKS = 13;                  // names shown at once; the zoom from which no rock is left out
// Where a name may go, the best first (main/names.c on the T-Deck has the same): which side of a rock; and in quarters of
// the name's own width and height, off the middle of a bay or an island; further from the place it ends or starts at,
// and up or down; and to the side, and further from the place it stands on or hangs from
const BY_ROCK = [[1, 0], [-1, 0], [0, -1], [0, 1], [1, -1], [1, 1], [-1, -1], [-1, 1]];
const ON_AREA = [[0, 0], [0, -3], [0, 3], [0, -6], [0, 6], [2, 0], [-3, 0], [-3, -3]];
const BESIDE = [[0, 0], [0, -3], [0, 3], [2, 0], [0, -5], [0, 5], [2, -3], [2, 3]];
const ALONG = [[0, 0], [-2, 0], [2, 0], [0, 3], [-2, 3], [2, 3], [-3, 0], [3, 0]];
const OTHER = { "<": ">", ">": "<", "^": "v", "v": "^" };
const tileX = (lon, z) => (lon + 180) / 360 * Math.pow(2, z);
const tileY = (lat, z) => (1 - Math.asinh(Math.tan(lat * Math.PI / 180)) / Math.PI) / 2 * Math.pow(2, z);
const tileLon = (x, z) => x / Math.pow(2, z) * 360 - 180;
const tileLat = (y, z) => Math.atan(Math.sinh(Math.PI * (1 - 2 * y / Math.pow(2, z)))) * 180 / Math.PI;

class Pack {
  // name: "sea" or "aerial", the Pi's name for it (/api/maps, /maps/<name>/...) and the layer's on a map (layerId)
  constructor(name) { this.name = name; this.maps = new Set(); this.dark = false; this.keep = TILES_KEPT; this.clear(); }
  clear() {
    this.info = null; this.blocks = new Map(); this.names = [];
    this.forget();
  }
  // Its tiles' pictures, which are of one set of colours
  forget() { this.tiles = new Map(); this.queue = []; this.going = 0; this.turn = (this.turn || 0) + 1; }
  // The map's other colours (colours.txt: "Dark"), where it has any and they're picked: {title, land, sea, ink, halo,
  // water, closed}
  get other() { return this.dark && this.info && this.info.dark || null; }
  setDark(on) { if (on !== this.dark) { this.dark = on; this.forget(); } }
  // What the Pi has now (null: none), and which tiles: asked again after one is loaded or removed
  async read() {
    const j = await (await fetch("/api/maps", { cache: "no-store" })).json();
    const info = j[this.name] && j[this.name].v ? j[this.name] : null, at = "/maps/" + this.name + "/";
    if (info && this.info && info.v === this.info.v) { this.info = info; return; }
    const have = info ? await (await fetch(at + info.v + "/have.json")).json() : {};
    const names = info && info.names ? await (await fetch(at + info.v + "/names.txt")).text() : "";
    this.clear();
    for (const k in have) this.blocks.set(k, Uint8Array.from(atob(have[k]), c => c.charCodeAt(0)));
    this.names = Pack.readNames(names);
    this.info = info;
  }
  // names.txt (write_names() in Tropo Deck's tools/mappack/sea.py): a name a line, the most important first, between
  // tabs its latitude, longitude, kind (p a rock or a reef, w water, a an island, a point or a town, x an area closed to
  // fishing; in capitals when the topo map has it too, too small to read at these zooms), rank, first and last zoom, and
  // the name, with a | where a long one goes on in a new line. After a w or an a may come where the topo map had the name, a
  // side and a latitude and longitude, as in a<-36.993500,175.901000: < it ends there, > it starts there, ^ it stands on
  // it, v it hangs from it, o its middle is there.
  // {x, y (on the map's grid), kind, side ("" when there's none), hx, hy (that), rank, z0, z1, lines}
  static readNames(text) {
    const rows = text.split("\n"), out = [];
    if (rows.shift() !== "# names 1") return out;
    for (const row of rows) {
      const f = row.split("\t"), [lat, lon, , rank, z0, z1] = f.map(v => v === "" ? NaN : Number(v));
      const lines = f.slice(6).join(" ").replace(/[\r\t]/g, " ").split("|").map(t => t.trim()).filter(Boolean);
      const k = /^(?:([pxwaPWA])|([waWA])([<>^vo])(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?))$/.exec(f[2] || "");
      if (f.length < 7 || !k || !lines.length || ![rank, z0, z1].every(isFinite)) continue;
      const at = [[lat, lon]].concat(k[3] ? [[Number(k[4]), Number(k[5])]] : []);
      if (!at.every(([a, o]) => Math.abs(a) <= 85 && Math.abs(o) <= 180)) continue;
      const [x, y] = grid(lat, lon), [hx, hy] = k[3] ? grid(...at[1]) : [x, y];
      out.push({ x, y, kind: (k[1] || k[2]).toLowerCase(), side: k[3] || "", hx, hy, rank, z0, z1, lines });
    }
    return out;
  }
  // The Pi has this tile
  has(z, x, y) {
    const b = this.blocks.get(z + "/" + (x >> 6) + "_" + (y >> 6)), i = (y & 63) * 64 + (x & 63);
    return !!b && ((b[i >> 3] >> (i & 7)) & 1) === 1;
  }
  // The zoom to show at r meters a pixel here. The sea floor: a tile's pixel at least about the screen's own, up to
  // twice that (its depths' numbers are five pixels wide). The photos: the zoom whose pixel is nearest the screen's real
  // one (dpr of them to a pixel here, two at the most), so a photo is never enlarged by half again, on a phone either
  zoom(r, lat, dpr) {
    const z = this.name !== "aerial" ? Pack.level(r, lat) :
      Math.round(Math.log2(MERC * Math.cos(lat * Math.PI / 180) * Math.min(Math.max(dpr || 1, 1), 2) / r));
    return Math.max(this.info.zmin, Math.min(this.info.zmax, z));
  }
  // The same, however far that is from the zooms there are
  static level(r, lat) { return Math.floor(Math.log2(MERC * Math.cos(lat * Math.PI / 180) / r) + 0.15); }
  // Where a tile lies on the map: its north-west, north-east and south-west corners. It is laid by those three: turned
  // a degree or two against the grid, and from zoom 12 in its fourth is within a quarter of a pixel of where that puts it
  corners(z, x, y) { return Pack.cornersOf(z, x, y, 1); }
  // And the same of a piece of one: x and y may be parts of a tile, the piece 1/n of it across
  static cornersOf(z, x, y, n) {
    const t = tileLat(y, z), s = tileLat(y + 1 / n, z), w = tileLon(x, z), e = tileLon(x + 1 / n, z);
    return [grid(t, w), grid(t, e), grid(s, w)];
  }
  // How many pieces across a tile of this zoom is laid in. Further out than zoom 12 the grid bends under a tile, which
  // is as much as 120 km across at zoom 8: laid whole, its far corner would be five of its pixels out, and a gap or an
  // overlap would show beside its neighbours. In pieces, each by its own corners, none is a third of a pixel out
  static pieces(z) { return z >= 12 ? 1 : z >= 10 ? 2 : 4; }
  // Its box on the map's grid, all of it
  box() {
    const [w, s, e, n] = this.info.box, p = [grid(n, w), grid(n, e), grid(s, w), grid(s, e)];
    const xs = p.map(q => q[0]), ys = p.map(q => q[1]);
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  }
  tile(z, x, y) {
    const t = this.tiles.get(z + "/" + x + "/" + y);
    if (t) t.used = performance.now();
    return t && t.img ? t : null;
  }
  // The tiles a map wants, the ones to fetch first at the front: they take the place of what it wanted before
  want(map, keys) {
    this.keep = Math.max(TILES_KEPT, 2 * keys.length + 20);        // a big screen of photos has more than that in view
    this.queue = this.queue.filter(q => q.map !== map);
    const now = performance.now();
    for (const key of keys) {
      const t = this.tiles.get(key);
      if (!t || (t.failed && now - t.failed > 4000)) this.queue.push({ map, key });
    }
    this.fetch();
  }
  fetch() {
    while (this.going < FETCHES && this.queue.length) {
      const { key } = this.queue.shift(), had = this.tiles.get(key), turn = this.turn;
      if (had && !had.failed) continue;
      const t = { img: null, used: performance.now(), failed: 0 }, im = new Image();
      this.tiles.set(key, t); this.going++;
      const end = good => {
        if (turn !== this.turn) return;                 // another map has been loaded since
        this.going--;
        if (good) t.img = im; else { t.failed = performance.now(); setTimeout(() => this.show(), 4100); }
        this.show(); this.fetch();
      };
      im.onload = () => end(true); im.onerror = () => end(false);
      im.src = "/maps/" + this.name + "/" + this.info.v + "/" + key + (this.other ? "?c=dark" : "");
    }
    if (this.tiles.size > this.keep) {
      const old = [...this.tiles.entries()].filter(e => e[1].img).sort((a, b) => a[1].used - b[1].used);
      for (const [k] of old.slice(0, this.tiles.size - this.keep + 20)) this.tiles.delete(k);
    }
  }
  show() { for (const m of this.maps) if (m.layerId === this.name) { m.dirty = true; m.kick(); } }
}
class SeaFloor extends Pack { constructor() { super("sea"); } }
const SEA = new SeaFloor(), AERIAL = new Pack("aerial"), PACKS = { sea: SEA, aerial: AERIAL };

// --- The world under it all (maps/world.map, which Tropo Deck's tools/world makes): the land in the colours satellites
// see it in, and as lines the coasts, lakes, rivers and countries' borders. No names, no roads. A tile of the map has it
// drawn on first, as sharp as the tile is: the colours get soft from close by, a coast stays a line.
//
// The file, of which only what is in sight is fetched: "TWM1", how many pieces it has, how long the text is, and for each
// piece its key (what << 28 | zoom << 24 | y << 12 | x), where it begins and how long it is; the text (whose it all is);
// the pieces, those near each other on the map near each other there. They are web maps' tiles. What 0 is a picture, of
// zooms 0 to 6, where there is land; it goes on a way into the sea, as a coast is sharper than its dots. What 1 is
// lines, of zooms 0, 2, 4, 6 and, for New Zealand, 9, each for the zooms up to the next: groups of a byte (0: all of it is
// land; 1 land, 2 lakes, 3 to 5 rivers, the great ones first, 6 borders, 7 those in dispute) and how many bytes; then each
// line's count of points, and the steps from one to the next in 4096ths of the tile, which its lines go a little beyond.
// Numbers are of 7 bits a byte, the steps zigzag. No such piece, or an empty one: sea
const LEVELS = [9, 6, 4, 2, 0], COLOUR = 6, AGAIN_MS = 20000;
const sheet = (w, h) => {
  const c = typeof document === "undefined" ? new OffscreenCanvas(w, h) : document.createElement("canvas");
  c.width = w; c.height = h;
  return c;
};
class World {
  constructor() {
    this.maps = new Set(); this.at = null; this.off = 0; this.url = null; this.all = null;
    this.lines = new Map(); this.colours = new Map(); this.coming = new Map(); this.sheets = [];
  }
  // The file's list of what there is, once for all the maps of the page; onHere: told when more of it has come
  load(url) {
    this.url = this.url || url;
    if (this.at || this.asking || performance.now() < this.off) return;
    this.asking = true;
    (async () => {
      const b = await this.part(0, 131072), v = new DataView(b), n = v.getUint32(4, true), end = 12 + 12 * n;
      if (v.getUint32(0, true) !== 0x314D5754 || n > 100000) throw new Error("that isn't a map of the world");
      const w = end <= b.byteLength ? v : new DataView(await this.part(0, end)), at = new Map();
      for (let i = 0, p = 12; i < n; i++, p += 12) at.set(w.getUint32(p, true), [w.getUint32(p + 4, true), w.getUint32(p + 8, true)]);
      this.at = at;
    })().catch(e => this.failed(e)).then(() => { this.asking = false; this.here(); });
  }
  here() { for (const m of this.maps) { m.dirty = true; m.kick(); } }
  // It wouldn't come: the map does without for a while, then asks again
  failed(e) {
    console.warn("The map of the world:", e);
    this.off = performance.now() + AGAIN_MS;
    setTimeout(() => { for (const m of this.maps) m.flush(); }, AGAIN_MS + 50);
  }
  async part(a, b) {
    if (this.all) return this.all.slice(a, b);
    const r = await fetch(this.url, { headers: { Range: "bytes=" + a + "-" + (b - 1) } });
    if (!r.ok) throw new Error("HTTP " + r.status);
    const got = await r.arrayBuffer();
    if (r.status === 206) return got;
    this.all = got;                     // (a server that gives nothing less than all of it)
    return got.slice(a, b);
  }
  piece(what, z, x, y) { return this.at.get(what * 2 ** 28 + z * 2 ** 24 + y * 4096 + x); }

  // What a tile of the map needs of it (box: its [x0, y0, x1, y1] on the grid; r: meters a pixel of the screen's own): the
  // lines' tiles, and the colours'. Their columns go on past the ends of the map of the world, as gridOn()'s degrees do
  under(box, r) {
    let W = Infinity, E = -Infinity, N = -Infinity, S = Infinity;
    for (let i = 0; i <= 8; i++) for (let j = 0; j <= 8; j++) {
      if (i % 8 && j % 8 && (i % 4 || j % 4)) continue;
      const x = box[0] + (box[2] - box[0]) * i / 8, [lat, lon] = ungrid(x, box[1] + (box[3] - box[1]) * j / 8);
      const l = LON0 + (lon - LON0 + 540) % 360 - 180 + 360 * Math.round((x - HX) / AROUND);
      W = Math.min(W, l); E = Math.max(E, l); N = Math.max(N, lat); S = Math.min(S, lat);
    }
    const o = r / 111e3, z = Math.max(0, Math.round(Math.log2(AROUND / 256 / r))), cut = v => Math.max(-85.05, Math.min(85.05, v));
    const rows = (q, edge) => {
      const n = 2 ** q, out = [], y0 = tileY(cut(N + o), q) - edge, y1 = tileY(cut(S - o), q) + edge;
      if (N < -85.05 || S > 85.05) return out;
      for (let y = Math.max(0, Math.floor(y0)); y <= Math.min(n - 1, Math.floor(y1)); y++)
        for (let x = Math.floor(tileX(W - o, q) - edge); x <= Math.floor(tileX(E + o, q) + edge); x++) out.push([x, y]);
      return out;
    };
    let q = LEVELS.find(q => q <= z), lines = rows(q, 0);
    const n = 2 ** q;
    if (q === LEVELS[0] && lines.some(([x, y]) => !this.piece(1, q, (x % n + n) % n, y))) lines = rows(q = LEVELS[1], 0);      // (not New Zealand)
    const c = Math.min(z, COLOUR);
    return { z, q, lines, c, colours: rows(c, 1.5 / 256) };
  }
  // Is all of that here? What isn't is fetched
  ready(u) {
    const want = [], had = (what, kept, z, [x, y]) => {
      const n = 2 ** z, X = (x % n + n) % n, key = z + "/" + X + "/" + y, k = kept.get(key);
      if (k !== undefined) { kept.delete(key); kept.set(key, k); return true; }       // (the ones used last are kept longest)
      const at = this.piece(what, z, X, y);
      if (!at || !at[1]) return true;
      if (!this.coming.has(what + "/" + key)) want.push({ what, z, x: X, y, key, at });
      return false;
    };
    let all = true;
    for (const t of u.lines) all = had(1, this.lines, u.q, t) && all;
    if (all) for (const t of u.colours) all = had(0, this.colours, u.c, t) && all; else for (const t of u.colours) had(0, this.colours, u.c, t);
    this.fetch(want);
    return all;
  }
  fetch(want) {
    want.sort((a, b) => a.at[0] - b.at[0]);
    for (let i = 0; i < want.length;) {
      const run = [want[i]], from = want[i].at[0];
      let to = from + want[i++].at[1];
      while (i < want.length && want[i].at[0] - to < 6000 && want[i].at[0] - from < 300000) { to = want[i].at[0] + want[i].at[1]; run.push(want[i++]); }
      for (const w of run) this.coming.set(w.what + "/" + w.key, 1);
      this.part(from, to).then(b => Promise.all(run.map(async w => {
        const own = new Uint8Array(b, w.at[0] - from, w.at[1]);
        if (w.what) this.keep(this.lines, w.key, this.read(own, w.z, w.x, w.y), 90);
        else this.keep(this.colours, w.key, await createImageBitmap(new Blob([own])), 60);
      }))).catch(e => this.failed(e)).then(() => { for (const w of run) this.coming.delete(w.what + "/" + w.key); this.here(); });
    }
  }
  keep(kept, key, v, most) {
    kept.set(key, v);
    if (kept.size > most) { const [k, old] = kept.entries().next().value; kept.delete(k); if (old && old.close) old.close(); }
  }
  // A tile's lines on the map's grid, from its first corner: { x, y (that corner), land (all of it is), 1 .. 7: [{ xy, box }] }
  read(b, z, x, y) {
    const n = 2 ** z, [ox, oy] = gridOn(tileLat(y, z), tileLon(x, z)), d = { x: ox, y: oy, land: false };
    let p = 0;
    const count = () => { let v = 0, s = 0, a; do { a = b[p++]; v |= (a & 127) << s; s += 7; } while (a > 127); return v; };
    const step = () => { const v = count(); return v >> 1 ^ -(v & 1); };
    while (p < b.length) {
      const what = b[p++];
      if (!what) { d.land = true; continue; }
      const end = count() + p, runs = d[what] = [];
      for (let px = 0, py = 0; p < end;) {
        const m = count(), xy = new Float32Array(2 * m), box = [Infinity, Infinity, -Infinity, -Infinity];
        for (let i = 0; i < m; i++) {
          px += step(); py += step();
          const g = gridOn(tileLat(y + py / 4096, z), tileLon(x + px / 4096, z)), X = g[0] - ox, Y = g[1] - oy;
          xy[2 * i] = X; xy[2 * i + 1] = Y;
          if (X < box[0]) box[0] = X; if (X > box[2]) box[2] = X;
          if (Y < box[1]) box[1] = Y; if (Y > box[3]) box[3] = Y;
        }
        runs.push({ xy, box });
      }
    }
    return d;
  }
  // It on a canvas (px dots a side) that has this box of the map; look: LOOKS' colours. Only once ready(u)
  paint(ctx, px, box, u, look) {
    const k = px / (box[2] - box[0]), X0 = box[0], Y1 = box[3], dot = px / 256, n = 2 ** u.q, parts = [];
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = look.water; ctx.fillRect(0, 0, px, px);
    for (const [x, y] of u.lines) {
      const d = this.lines.get(u.q + "/" + (x % n + n) % n + "/" + y);
      if (d) parts.push({ x, y, d, ox: (d.x + Math.floor(x / n) * AROUND - X0) * k, oy: (Y1 - d.y) * k });
    }
    // Each tile's lines count only as far as it goes, and a dot more: they end a little beyond it
    const edge = ({ x, y }) => {
      const p = new Path2D(), at = [], m = 12, o = 1.2 / k / (AROUND / n), y0 = y ? y - o : y - 0.01, y1 = y < n - 1 ? y + 1 + o : y + 1.01;
      for (let i = 0; i < m; i++) at.push([x - o + (1 + 2 * o) * i / m, y0]);
      for (let i = 0; i < m; i++) at.push([x + 1 + o, y0 + (y1 - y0) * i / m]);
      for (let i = m; i > 0; i--) at.push([x - o + (1 + 2 * o) * i / m, y1]);
      for (let i = m; i > 0; i--) at.push([x - o, y0 + (y1 - y0) * i / m]);
      at.forEach(([a, b], i) => { const g = gridOn(tileLat(b, u.q), tileLon(a, u.q)); p[i ? "lineTo" : "moveTo"]((g[0] - X0) * k, (Y1 - g[1]) * k); });
      p.closePath();
      return p;
    };
    const path = (part, what, close, by) => {
      const runs = part.d[what], { ox, oy } = part;
      if (!runs) return null;
      const p = new Path2D(), a = (-by - ox) / k, b = (px + by - ox) / k, c = (oy - px - by) / k, d = (oy + by) / k;
      let any = false;
      for (const { xy, box } of runs) {
        if (box[0] > b || box[2] < a || box[1] > d || box[3] < c) continue;
        p.moveTo(ox + xy[0] * k, oy - xy[1] * k);
        for (let i = 2; i < xy.length; i += 2) p.lineTo(ox + xy[i] * k, oy - xy[i + 1] * k);
        if (close) p.closePath();
        any = true;
      }
      return any ? p : null;
    };
    for (const p of parts) if (parts.length > 1 || u.lines.length > 1) p.edge = edge(p);
    const each = (c, draw) => { for (const p of parts) { c.save(); if (p.edge) c.clip(p.edge); draw(p, c); c.restore(); } };
    // The land: its shape on a sheet of its own, the colours only where that is
    const land = this.sheets[0] = this.sheets[0] || sheet(px, px), g = land.getContext("2d", { willReadFrequently: ctx.getContextAttributes && ctx.getContextAttributes().willReadFrequently });
    if (land.width !== px) land.width = land.height = px;
    g.setTransform(1, 0, 0, 1, 0, 0); g.globalCompositeOperation = "source-over"; g.clearRect(0, 0, px, px);
    let any = false;
    each(g, p => {
      const s = p.d.land ? 1 : path(p, 1, true, 4);
      if (!s) return;
      any = true; g.fillStyle = look.land;
      if (s === 1) g.fillRect(0, 0, px, px); else g.fill(s, "evenodd");
    });
    if (any) {
      g.globalCompositeOperation = "source-atop";
      this.colour(g, px, box, u, k);
      if (look.veil) { g.globalAlpha = look.veil[1]; g.fillStyle = look.veil[0]; g.fillRect(0, 0, px, px); g.globalAlpha = 1; }
      ctx.drawImage(land, 0, 0);
    }
    ctx.lineJoin = "round"; ctx.lineCap = "round";
    const line = (c, p, color, width, dash) => { c.strokeStyle = color; c.lineWidth = width * dot; c.setLineDash((dash || []).map(v => v * dot)); c.stroke(p); };
    each(ctx, (p, c) => {
      const lakes = path(p, 2, true, 4), shore = path(p, 1, true, 4);
      if (lakes) { c.fillStyle = look.water; c.fill(lakes, "evenodd"); }
      if (u.z >= 3) for (const [what, w] of [[5, 0.5], [4, 0.8], [3, 1.2]]) {
        const r = (what < 5 || u.z >= 7) && path(p, what, false, 4);
        if (r) line(c, r, look.river, w * (u.z < 6 ? 0.8 : 1));
      }
      if (shore) line(c, shore, look.shore, 0.9);
      if (lakes) line(c, lakes, look.shore, 0.6);
    });
    each(ctx, (p, c) => {
      for (const what of [6, 7]) {
        const b = path(p, what, false, 6), w = u.z < 3 ? 0.7 : u.z < 5 ? 1 : 1.4;
        if (!b) continue;
        line(c, b, look.edge, w + 1.6);
        line(c, b, look.border, w, what === 7 ? [4, 3] : null);
      }
    });
    ctx.setLineDash([]);
    // Past its ends, near the poles, there is nothing
    ctx.fillStyle = look.nodata;
    const top = Math.round((Y1 - ENDS[1]) * k), foot = Math.round((Y1 - ENDS[0]) * k);
    if (top > 0) ctx.fillRect(0, 0, px, top);
    if (foot < px) ctx.fillRect(0, foot, px, px - foot);
  }
  // The satellites' colours laid on it, in pieces small enough that the grid's bend doesn't show
  colour(g, px, box, u, k) {
    const xs = u.colours.map(t => t[0]), ys = u.colours.map(t => t[1]), x0 = Math.min(...xs), y0 = Math.min(...ys), n = 2 ** u.c;
    const w = Math.max(...xs) - x0 + 1, h = Math.max(...ys) - y0 + 1;
    if (!xs.length || w * h > 64) return;
    const all = this.sheets[1] = this.sheets[1] || sheet(256, 256), c = all.getContext("2d");
    if (all.width !== w * 256 || all.height !== h * 256) { all.width = w * 256; all.height = h * 256; } else c.clearRect(0, 0, all.width, all.height);
    for (const [x, y] of u.colours) {
      const i = this.colours.get(u.c + "/" + (x % n + n) % n + "/" + y);
      if (i) c.drawImage(i, (x - x0) * 256, (y - y0) * 256);
    }
    const m = 8, P = px / m, at = (i, j) => {
      const x = box[0] + i * P / k, [lat, lon] = ungrid(x, box[3] - j * P / k);
      const l = LON0 + (lon - LON0 + 540) % 360 - 180 + 360 * Math.round((x - HX) / AROUND);
      return [(tileX(l, u.c) - x0) * 256, (tileY(Math.max(-85.05, Math.min(85.05, lat)), u.c) - y0) * 256];
    };
    const pts = [];
    for (let j = 0; j <= m; j++) for (let i = 0; i <= m; i++) pts.push(at(i, j));
    g.imageSmoothingEnabled = true; g.imageSmoothingQuality = "high";
    for (let j = 0; j < m; j++) for (let i = 0; i < m; i++) {
      const [a, b] = pts[j * (m + 1) + i], [c1, d1] = pts[j * (m + 1) + i + 1], [e, f] = pts[(j + 1) * (m + 1) + i];
      const xa = Math.round(i * P), xb = Math.round((i + 1) * P), ya = Math.round(j * P), yb = Math.round((j + 1) * P);
      // from the sheet to the tile: the other way round than those three corners say
      const A = (c1 - a) / P, B = (d1 - b) / P, C = (e - a) / P, D = (f - b) / P, det = A * D - B * C;
      if (!(Math.abs(det) > 1e-14)) continue;
      const q = [D / det, -B / det, -C / det, A / det];
      g.save();
      g.beginPath(); g.rect(xa, ya, xb - xa, yb - ya); g.clip();
      g.setTransform(q[0], q[1], q[2], q[3], i * P - (q[0] * a + q[2] * b), j * P - (q[1] * a + q[3] * b));
      g.drawImage(all, 0, 0);
      g.restore();
    }
  }
}
const WORLD = new World();

// --- The map ---
const COL = {
  nodata: "#0b0f12", land: "#151b18", water: "#10304a", shore: "#2d6e9c", river: "#3d8fd1", highway: "#d7d2c4",
  road: "#9d9a90", track: "#efe6cf", contour: "#70481E", index: "#B07634", text: "#e6eee9", dim: "#9fb0a8",
  halo: "rgba(10,14,12,0.85)", peak: "#d8d3c6", hut: "#ffb454", town: "#ffffff", trk: "#ff5c8a", wpt: "#ffd23f",
  fix: "#4da3ff",
};
// The same round the sea floor: the land and the sea as its tiles have them, so there's no edge where they end. (Round
// the dark one they are the map's own: setLayer())
const LIGHT = Object.assign({}, COL, {
  nodata: "#dbe6ea", land: "#efefe7", water: "#d6e7f7", shore: "#3f97c6", river: "#3f97c6", highway: "#d8703a",
  road: "#6f6b62", track: "#3c3c38", text: "#17211d", dim: "#51605a", halo: "rgba(255,255,255,0.92)", peak: "#33342f",
  hut: "#a24f00", town: "#10161a", trk: "#e0245e", wpt: "#8a5d00", fix: "#1c78d8",
});
// Is this box of the map wholly inside what the basemap is of? (round that it has nothing, and there the world is seen)
function covers(B, box) {
  const [x0, y0, x1, y1] = box, rings = B ? B.rings.filter(g => g.outline) : [];
  for (const { xy } of rings) for (let i = 0; i < xy.length; i += 2) if (xy[i] >= x0 && xy[i] <= x1 && xy[i + 1] >= y0 && xy[i + 1] <= y1) return false;
  const inside = (x, y) => rings.some(({ xy }) => {
    let odd = false;
    for (let i = 0, j = xy.length - 2; i < xy.length; j = i, i += 2) {
      if ((xy[i + 1] > y) !== (xy[j + 1] > y) && x < (xy[j] - xy[i]) * (y - xy[i + 1]) / (xy[j + 1] - xy[i + 1]) + xy[i]) odd = !odd;
    }
    return odd;
  });
  return inside(x0, y0) && inside(x1, y0) && inside(x0, y1) && inside(x1, y1);
}

// How the world looks: under the dark map a little darker than the satellites see it, under the light one paler, and round
// the aerial photos as it is
const LOOKS = {
  dark: c => ({ nodata: c.nodata, water: c.water, land: c.land, shore: c.shore, river: c.shore, veil: ["#10181a", 0.32], border: "#f1e4c3", edge: "rgba(8,12,14,0.55)" }),
  light: c => ({ nodata: c.nodata, water: c.water, land: c.land, shore: c.shore, river: c.river, veil: [c.land, 0.55], border: "#5a3f33", edge: "rgba(255,255,255,0.6)" }),
  aerial: c => ({ nodata: c.nodata, water: c.water, land: c.land, shore: c.shore, river: c.shore, veil: null, border: "#ffe9a8", edge: "rgba(0,0,0,0.5)" }),
};
const TILE = 256, RES0 = 0.5, ZMAX = 17;     // a tile's side in CSS pixels; meters a pixel at zoom 0; at the last, the world
// From so many meters a pixel New Zealand is the world map's as well: from BARE its land has the satellites' colours under
// its own lines, from ALONE there is nothing on the world but the towns, and those up to NAMED
const BARE = 362, ALONE = 1448, NAMED = 4200;
// The places put on the map by hand (the Pi's places_store.py): each kind's colour. A disc of it, ringed in white, with a
// white picture in it (placeMark()): seen on the dark map, the light one and both of the sea floor's
const PLACE = { spot: "#8e44d6", fish: "#0a8f6a", dive: "#f4f6f7", rock: "#6b4f35", anchor: "#1f55d0", camp: "#d96f00",
  hazard: "#15191c" };
const PLACE_R = 10, PLACE_HIT = 22, HOLD_MS = 550;      // a pin's size; how near a tap is one; how long a hold is
const PIN = '<svg viewBox="0 0 24 24"><path d="M12 21.5s-6.5-6.6-6.5-11.6a6.5 6.5 0 1113 0c0 5-6.5 11.6-6.5 11.6z"/>' +
  '<path d="M12 7v6M9 10h6"/></svg>';
// The two files, fetched and read once for every map on the page (the height map is 6 MB)
const FILES = new Map();
function once(key, make) {
  if (!FILES.has(key)) FILES.set(key, make().catch(e => { FILES.delete(key); throw e; }));
  return FILES.get(key);
}
// What each scale draws (meters a pixel; the radio's scales a little closer in, for a bigger screen)
const lineClass = r => r <= 40 ? 3 : r <= 200 ? 2 : r <= 1000 ? 1 : 0;     // lines, rings, towns
const markClass = r => r <= 40 ? 3 : r <= 100 ? 2 : r <= 400 ? 1 : 0;      // peaks, huts, spot heights
const contourEvery = r => r <= 8 ? 20 : r <= 16 ? 50 : r <= 32 ? 100 : r <= 64 ? 200 : 0;

class TropoMap {
  // opts: onNoFix() (the ◎ button with nothing to show), onPick(id or null) (a tap on a station, or off them),
  // onNoSea() (the sea floor picked with none on the Pi), onOldSea() (its dark colours picked, and the map on the Pi
  // is from before it had any), onNoAerial() (the aerial photos picked with none on the Pi),
  // onPlace(id) (a tap on a place of your own), onHold({lat, lon})
  // (a spot held, or clicked with the other mouse button), onAim() (the pin button: with it the map has that button),
  // key (where the view is kept between visits), bounds ([x0, y0, x1, y1]: where its middle may go)
  constructor(el, opts = {}) {
    this.el = el; this.opts = opts;
    this.key = opts.key || "tmap.view"; this.bounds = opts.bounds || null;
    el.classList.add("tmap");
    el.innerHTML = '<canvas></canvas><div class="tm-btns"><button data-a="in" aria-label="Zoom in">+</button>' +
      '<button data-a="out" aria-label="Zoom out">−</button><button data-a="me" aria-label="The radio">◎</button>' +
      '<button data-a="full" aria-label="Full screen">⤢</button>' +
      (opts.onAim ? '<button data-a="aim" aria-label="Add a point of interest">' + PIN + '</button>' : '') + '</div>' +
      '<div class="tm-aim" hidden><span></span><div><button data-a="aim-no">Cancel</button>' +
      '<button class="primary" data-a="aim-ok"></button></div></div>' +
      '<div class="tm-layers"><button class="tm-layer" aria-haspopup="true" aria-expanded="false"><svg viewBox="0 0 24 24">' +
      '<path d="M12 3l9 5-9 5-9-5zM3.5 12.5L12 17l8.5-4.5M3.5 16.5L12 21l8.5-4.5"/></svg><span></span></button>' +
      '<div class="tm-menu" role="radiogroup" aria-label="Map layer" hidden></div></div><div class="tm-note"></div>' +
      '<button class="tm-credit" aria-label="Where the map comes from">' + CREDIT + '</button>' +
      '<div class="tm-about" hidden><button class="tm-x" aria-label="Close">✕</button><div class="tm-sea" hidden></div>' +
      CREDITS + '</div>';
    this.cv = el.querySelector("canvas"); this.ctx = this.cv.getContext("2d");
    this.credit = el.querySelector(".tm-credit"); this.about = el.querySelector(".tm-about");
    this.credit.addEventListener("click", () => { this.about.hidden = !this.about.hidden; });
    el.querySelector(".tm-x").addEventListener("click", () => { this.about.hidden = true; });
    this.note = el.querySelector(".tm-note");
    this.layer = el.querySelector(".tm-layer"); this.menu = el.querySelector(".tm-menu");
    this.drawLayers();
    this.base = null; this.topo = null;
    this.tiles = new Map(); this.queue = []; this.cont = new Map();
    this.view = this.restore();
    this.restored = !!this.view;
    if (!this.view) this.view = { x: 60000, y: -50000, r: 900 };      // the North Island, near enough
    this.over = { tracks: [], waypoints: [], fix: null, stations: [], sel: null, places: [], place: null };
    this.aim = null;                    // while a spot is picked under the cross: what ends it
    this.ptrs = new Map(); this.widths = new Map();
    this.dirty = true; this.frame = 0;
    this.bind();
    this.resize();
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(() => this.resize()).observe(el);
    else addEventListener("resize", () => this.resize());
  }

  // The two files: the basemap first (the map is there at once), then the height map's 6 MB (the contour lines)
  async load(baseUrl, topoUrl) {
    this.worldUrl = baseUrl.replace(/[^/]*$/, "world.map");
    for (const k in PACKS) PACKS[k].maps.add(this);
    WORLD.maps.add(this);
    TropoMap.packs().catch(() => { /* a map without its button */ });
    this.say("Loading the map…");
    try {
      this.base = await once("base " + baseUrl, async () => readBasemap(await (await this.fetchOk(baseUrl)).arrayBuffer()));
      // A first look with no day picked: where the radio is, else the whole North Island
      const o = this.base.rings.find(g => g.outline);
      if (!this.restored && !this.over.tracks.length && !this.fitted) {
        if (this.over.fix) this.center(this.over.fix[0], this.over.fix[1], 32);
        else if (o) this.fitBox(...o.box, 5000);
      }
      this.flush(); this.say("");
    } catch (e) { this.say("No map: " + e.message); return; }
    try {
      this.say("Loading the contour lines…");
      this.topo = await once("topo " + topoUrl, async () => new Topo(await (await this.fetchOk(topoUrl)).arrayBuffer()));
      this.flush(); this.say("");
    } catch (e) { this.say("No contour lines: " + e.message); }
  }
  async fetchOk(url) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(r.status === 404 ? "the Pi has no " + url.split("/").pop() : "HTTP " + r.status);
    return r;
  }
  say(t) { this.note.textContent = t; this.note.hidden = !t; }

  // --- The layers: the topo map; the sea floor (in either of its colours), in a bare map; the aerial photos ---
  // The button says which is showing; its menu has them all, those the Pi hasn't got too (picking one then says how to
  // load it)
  drawLayers() {
    const no = "Not on the Pi yet: tap to load ";
    const rows = [["topo", "Topo map", "Contours, tracks and huts", !this.pack],
      ["sea", "Sea floor", SEA.info ? "Depths and reefs, on a bare map" : no + "it", this.seaOn && !SEA.other]];
    // the same map in its other colours, where it has any; a map from before it had them says so (picking it then
    // says what to do)
    if (SEA.info && SEA.info.dark) rows.push(["dark", "Sea floor: " + SEA.info.dark.title.toLowerCase(),
      "Black water, bright lines", this.seaOn && !!SEA.other]);
    else if (SEA.info) rows.push(["dark", "Sea floor: dark", "Not in this map: it needs a newer one", false]);
    rows.push(["aerial", "Aerial photos", AERIAL.info ? "The land from the air" : no + "them", this.pack === AERIAL]);
    const name = rows.find(r => r[3])[1];
    this.layer.querySelector("span").textContent = name;
    this.layer.setAttribute("aria-label", "Map layer: " + name);
    this.menu.textContent = "";
    for (const [id, title, what, on] of rows) {
      const b = document.createElement("button");
      b.dataset.layer = id; b.setAttribute("role", "radio"); b.setAttribute("aria-checked", on ? "true" : "false");
      b.appendChild(document.createElement("b")).textContent = title;
      b.appendChild(document.createElement("small")).textContent = what;
      this.menu.appendChild(b);
    }
    // ... and under them the way to the 3D sea floor, which is a page of its own and not a layer of this map
    const a = document.createElement("a");
    a.href = "/3d"; a.className = "tm-3d";
    a.appendChild(document.createElement("b")).textContent = "3D sea floor";
    a.appendChild(document.createElement("small")).textContent = "Opens its own page";
    this.menu.appendChild(a);
  }
  openLayers(open) { this.menu.hidden = !open; this.layer.setAttribute("aria-expanded", open ? "true" : "false"); }
  // What the Pi has of the T-Deck's maps (again: after one is loaded or removed): every map on the page shows the layer
  // it did last time on this device, if the Pi still has it
  static async packs() {
    await Promise.all(Object.values(PACKS).map(p => p.read()));
    let on = false, dark = false, air = false;
    try {
      on = localStorage.getItem("tmap.sea") === "1"; dark = localStorage.getItem("tmap.dark") === "1";
      air = localStorage.getItem("tmap.aerial") === "1";
    } catch (e) { /* no storage here */ }
    SEA.setDark(dark);
    for (const m of SEA.maps) m.setLayer(air ? "aerial" : on ? "sea" : "topo");
    return { sea: SEA.info, aerial: AERIAL.info };
  }
  static async sea() { return (await TropoMap.packs()).sea; }
  // The layer showing: "topo", or "sea" (in the colours picked: SEA.setDark()) or "aerial" while the Pi has that one
  setLayer(id) {
    const P = PACKS[id] && PACKS[id].info ? PACKS[id] : null, sea = P === SEA, about = this.el.querySelector(".tm-sea");
    this.el.classList.toggle("tm-light", sea && !SEA.other);
    this.credit.innerHTML = sea ? SEA_CREDIT : P ? AERIAL_CREDIT : CREDIT;
    about.hidden = !P; about.textContent = "";
    const lines = P ? [sea ? "The sea floor" : "Aerial photos"].concat(P.info.lines, sea ? [] : AERIAL_ABOUT) : [];
    for (const [i, t] of lines.entries()) {
      const p = document.createElement("p"), q = p.appendChild(document.createElement(i ? "span" : "b"));
      q.textContent = t;
      about.appendChild(p);
    }
    this.layerId = P ? id : "topo"; this.pack = P; this.seaOn = sea;
    const o = SEA.other;                // round the dark sea floor the page's own dark map, on the tiles' land and sea
    this.c = !sea ? COL : o ? Object.assign({}, COL, { land: o.land, water: o.sea }) : LIGHT;
    this.look = LOOKS[P === AERIAL ? "aerial" : this.c === LIGHT ? "light" : "dark"](this.c);
    this.drawLayers();
    this.flush();
  }
  // A layer picked, for every map on the page. The sea floor or the photos with none of them in view, or the whole a
  // speck on the screen: the map goes to them
  pickLayer(id) {
    const on = id === "sea" || id === "dark", air = id === "aerial", P = on ? SEA : air ? AERIAL : null;
    this.openLayers(false);
    if (on && !SEA.info) { if (this.opts.onNoSea) this.opts.onNoSea(); return; }
    if (id === "dark" && !SEA.info.dark) { if (this.opts.onOldSea) this.opts.onOldSea(); return; }
    if (air && !AERIAL.info) { if (this.opts.onNoAerial) this.opts.onNoAerial(); return; }
    try {
      localStorage.setItem("tmap.sea", on ? "1" : "0");
      localStorage.setItem("tmap.aerial", air ? "1" : "0");
      if (on) localStorage.setItem("tmap.dark", id === "dark" ? "1" : "0");
    } catch (e) { /* no storage here */ }
    if (on) SEA.setDark(id === "dark");
    for (const m of SEA.maps) m.setLayer(P ? P.name : "topo");
    if (!P) return;
    const b = P.box(), r = this.view.r, big = (b[2] - b[0]) / r > this.w / 3 || (b[3] - b[1]) / r > this.h / 3;
    const here = this.wanted();
    if (!big || !(here.want.length + here.under.length)) this.fitBox(...b, on ? 400 : 4000);
  }
  // The showing pack's tiles in view, the middle ones first: {z, want: [[x, y], ...], under: [[x, y, d], ...]}. under:
  // where the sea floor has none at a zoom that only has them where a survey is fine enough, the tile d zooms further
  // out that covers the place
  wanted() {
    const P = this.pack, v = this.view, W = this.w, H = this.h;
    const at = [[0, 0], [W, 0], [0, H], [W, H]].map(p => ungrid(this.mx(p[0]), this.my(p[1])));
    const mid = ungrid(v.x, v.y), z = P.zoom(v.r, mid[0], this.dpr), want = [], under = [];
    const xs = at.map(p => tileX(p[1], z)), ys = at.map(p => tileY(p[0], z));
    const cx = tileX(mid[1], z) - 0.5, cy = tileY(mid[0], z) - 0.5;
    for (let y = Math.floor(Math.min(...ys)); y <= Math.floor(Math.max(...ys)); y++)
      for (let x = Math.floor(Math.min(...xs)); x <= Math.floor(Math.max(...xs)); x++) {
        if (P.has(z, x, y)) { want.push([x, y]); continue; }
        if (P !== SEA) continue;
        for (let d = 1; d <= z - SEA_DETAIL + 1; d++) if (SEA.has(z - d, x >> d, y >> d)) { under.push([x, y, d]); break; }
      }
    want.sort((a, b) => Math.hypot(a[0] - cx, a[1] - cy) - Math.hypot(b[0] - cx, b[1] - cy));
    return { z, want, under };
  }
  seaWanted() { return this.wanted(); }
  drawPack() {
    const P = this.pack, { z, want, under } = this.wanted();
    if (this.seaOn) this.seaZ = z;
    const keys = new Set();
    for (const [x, y, d] of under) {
      const t = P.tile(z - d, x >> d, y >> d), n = 1 << d;
      if (t) this.lay(t.img, (x % n) * 256 / n, (y % n) * 256 / n, 256 / n, z, x, y);
      keys.add((z - d) + "/" + (x >> d) + "/" + (y >> d));
    }
    for (const [x, y] of want) {
      let t = P.tile(z, x, y);
      if (t) { this.lay(t.img, 0, 0, 256, z, x, y); continue; }
      // Not here yet: its part of a tile further out stands in
      for (let d = 1; d <= 5 && z - d >= P.info.zmin; d++) {
        t = P.tile(z - d, x >> d, y >> d);
        if (!t) continue;
        const n = 1 << d;
        this.lay(t.img, (x % n) * 256 / n, (y % n) * 256 / n, 256 / n, z, x, y);
        break;
      }
    }
    P.want(this, want.map(([x, y]) => z + "/" + x + "/" + y).concat([...keys]));
  }
  // A square of a picture (side pixels of it from sx, sy) on a tile's place: by its corners, and half a pixel over on
  // each side, so no line shows between two. A tile of a zoom far out goes in pieces (Pack.pieces)
  lay(img, sx, sy, side, z, x, y) {
    const v = this.view, k = this.dpr / v.r, ox = this.w / 2 * this.dpr, oy = this.h / 2 * this.dpr;
    const n = Pack.pieces(z), S = 256 / n, part = side / n;
    this.ctx.imageSmoothingQuality = "high";
    for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
      const [nw, ne, sw] = Pack.cornersOf(z, x + i / n, y + j / n, n)
        .map(p => [(p[0] - v.x) * k + ox, (v.y - p[1]) * k + oy]);
      const a = (ne[0] - nw[0]) / S, b = (ne[1] - nw[1]) / S, c = (sw[0] - nw[0]) / S, d = (sw[1] - nw[1]) / S;
      const o = 0.5 / Math.hypot(a, b);
      this.ctx.setTransform(a, b, c, d, nw[0], nw[1]);
      this.ctx.drawImage(img, sx + i * part, sy + j * part, part, part, -o, -o, S + 2 * o, S + 2 * o);
    }
  }
  // The sea floor covers this place of the map's own (a town, a peak): its tile has the name already
  underSea(p) {
    const z = this.seaZ;
    const x = Math.floor(tileX(p.lo, z)), y = Math.floor(tileY(p.la, z));
    return this.seaOn && (SEA.has(z, x, y) || (z >= SEA_DETAIL && SEA.has(SEA_DETAIL - 1, x >> (z - SEA_DETAIL + 1), y >> (z - SEA_DETAIL + 1))));
  }

  // What goes on top: tracks as lists of [lat, lon, new segment] (1e-7 degree), waypoints {lat, lon, name} (1e-7
  // degree), the radio's fix {lat, lon} (degrees) or null; APRS stations {id, name, lat, lon (degrees), icon (a
  // picture: an emoji or a character), code (the symbol's, when there's no picture), overlay, color, faded, course
  // (degrees, while it moves), trail [[lat, lon], ...]} and the one picked (sel: its id)
  setOverlay(o) {
    if (o.tracks) {
      this.over.tracks = o.tracks.map(t => {
        const xy = new Float32Array(t.length * 2), brk = new Uint8Array(t.length);
        t.forEach((p, i) => { const g = grid(p[0] * 1e-7, p[1] * 1e-7); xy[2 * i] = g[0]; xy[2 * i + 1] = g[1]; brk[i] = p[2] ? 1 : 0; });
        return { xy, brk, box: boxOf(xy) };
      });
    }
    if (o.waypoints) this.over.waypoints = o.waypoints.map(w => { const g = grid(w.lat * 1e-7, w.lon * 1e-7); return { x: g[0], y: g[1], name: w.name }; });
    if ("fix" in o) this.over.fix = o.fix ? grid(o.fix.lat, o.fix.lon) : null;
    if (o.stations) {
      const on = g => isFinite(g[0]) && isFinite(g[1]);
      this.over.stations = [];
      for (const st of o.stations) {
        if (st.lat === null || st.lat === undefined) continue;
        const g = grid(st.lat, st.lon), xy = [];
        if (!on(g)) continue;
        for (const p of st.trail || []) { const q = grid(p[0], p[1]); if (on(q)) xy.push(q[0], q[1]); }
        this.over.stations.push(Object.assign({}, st, { x: g[0], y: g[1], xy }));
      }
      // Drawn in an order that doesn't change as they're heard again (the page's list's does, the one heard last at
      // its top): the faded under the rest, then by name, the first on top. So where pictures overlap, the same one
      // stays on top rather than the one heard last
      this.over.stations.sort((a, b) => (b.faded ? 1 : 0) - (a.faded ? 1 : 0) || (a.name < b.name ? 1 : a.name > b.name ? -1 : 0));
    }
    if ("sel" in o) this.over.sel = o.sel;
    this.dirty = true; this.kick();
  }
  // The places put on the map by hand: [{id, lat, lon (1e-7 degree), name, kind}], and the one that is open (its id)
  setPlaces(list, open) {
    if (list) this.over.places = list.map(p => { const g = grid(p.lat * 1e-7, p.lon * 1e-7);
      return { id: p.id, x: g[0], y: g[1], name: p.name, kind: p.kind }; });
    if (open !== undefined) this.over.place = open;
    this.dirty = true; this.kick();
  }
  // The place at a point of the screen: the nearest whose pin is under a finger there, or null
  placeAt(px, py) {
    let best = null, near = PLACE_HIT;
    for (const p of this.over.places) {
      const d = Math.hypot(this.sx(p.x) - px, this.sy(p.y) - py);
      if (d < near) { near = d; best = p; }
    }
    return best;
  }
  // Where a point of the screen is: {lat, lon} in degrees
  whereAt(px, py) { const g = ungrid(this.mx(px), this.my(py)); return { lat: g[0], lon: g[1] }; }
  // A spot picked with the map itself: a cross stays in its middle while the map is dragged and zoomed under it, and a
  // bar says what for (text) with Cancel and a button (ok). Resolves {lat, lon} of the cross, or null for Cancel; at
  // (a place's [x, y] on the grid, or nothing) is where the map goes first. A finger is as wide as a reef: this isn't
  aimFor(text, ok, at) {
    if (this.aim) this.aim(null);
    const bar = this.el.querySelector(".tm-aim");
    bar.firstChild.textContent = text; bar.querySelector('[data-a="aim-ok"]').textContent = ok;
    bar.hidden = false;
    if (at) this.center(at[0], at[1], Math.min(this.view.r, 4));
    this.dirty = true; this.kick();
    return new Promise(done => {
      this.aim = yes => { this.aim = null; bar.hidden = true; this.dirty = true; this.kick();
        done(yes ? this.whereAt(this.w / 2, this.h / 2) : null); };
    });
  }
  cross() {
    const ctx = this.ctx, x = Math.round(this.w / 2) + 0.5, y = Math.round(this.h / 2) + 0.5;
    for (const [w, c] of [[5, "rgba(0,0,0,0.55)"], [2, "#fff"]]) {
      ctx.lineWidth = w; ctx.strokeStyle = c; ctx.lineCap = "round"; ctx.beginPath();
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]]) { ctx.moveTo(x + dx * 7, y + dy * 7); ctx.lineTo(x + dx * 26, y + dy * 26); }
      ctx.stroke();
    }
    ctx.beginPath(); ctx.arc(x, y, 2, 0, 7); ctx.fillStyle = "#fff"; ctx.fill(); ctx.lineWidth = 1; ctx.strokeStyle = "#000"; ctx.stroke();
    ctx.lineCap = "butt";
  }
  // Zoom to the tracks (and waypoints), or to the fix
  fit() {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
    const add = (x, y) => { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); };
    for (const t of this.over.tracks) { add(t.box[0], t.box[1]); add(t.box[2], t.box[3]); }
    for (const w of this.over.waypoints) add(w.x, w.y);
    const st = this.over.stations.filter(s => Math.abs(s.x) < 3e6 && Math.abs(s.y) < 3e6);     // (one on the other side of the world doesn't take the map there)
    for (const s of st) add(s.x, s.y);
    if ((x0 === Infinity || st.length) && this.over.fix) add(...this.over.fix);
    if (x0 === Infinity) return false;
    if (st.length) {                    // stations: at least 3 km across, so one alone isn't the whole screen
      const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, hx = Math.max((x1 - x0) / 2, 1500), hy = Math.max((y1 - y0) / 2, 1500);
      x0 = cx - hx; x1 = cx + hx; y0 = cy - hy; y1 = cy + hy;
      this.fitBox(x0, y0, x1, y1, 4000, [44, 76, 96, 56]);     // their pictures and names clear of the buttons
    } else this.fitBox(x0, y0, x1, y1, 400, [30, 66, 80, 44]);  // a track clear of the buttons and the scale
    return true;
  }
  // The view on a box of the grid, the box within the screen less pad ([left, top, right, bottom] pixels)
  fitBox(x0, y0, x1, y1, most, pad = [30, 30, 30, 30]) {
    const w = this.w || 360, h = this.h || 400, fw = Math.max(w - pad[0] - pad[2], 50), fh = Math.max(h - pad[1] - pad[3], 50);
    const r = Math.min(Math.max((x1 - x0) / fw, (y1 - y0) / fh, 2), most);
    const dx = (pad[0] + (w - pad[2])) / 2 - w / 2, dy = (pad[1] + (h - pad[3])) / 2 - h / 2;
    this.view = { x: (x0 + x1) / 2 - dx * r, y: (y0 + y1) / 2 + dy * r, r };
    this.fitted = true;                 // (the first look, once the basemap is in, leaves this view alone)
    this.moved();
  }
  // A view asked for (a station shown, the radio): the first look, once the basemap is in, leaves it alone too
  center(x, y, r) { this.view = { x, y, r: r || this.view.r }; this.fitted = true; this.moved(); }

  // --- The canvas ---
  resize() {
    const w = this.el.clientWidth, h = this.el.clientHeight;
    if (!w || !h) return;
    this.dpr = Math.min(window.devicePixelRatio || 1, 3);       // names as sharp as the screen; the tiles at 2 do
    this.w = w; this.h = h;
    this.cv.width = Math.round(w * this.dpr); this.cv.height = Math.round(h * this.dpr);
    this.cv.style.width = w + "px"; this.cv.style.height = h + "px";
    const t = Math.min(this.dpr, 2);
    if (this.tdpr !== t) { this.tdpr = t; this.flush(); }
    this.dirty = true; this.kick();
  }
  flush() { this.tiles.clear(); this.queue = []; this.dirty = true; this.kick(); }
  kick() { if (!this.frame) this.frame = requestAnimationFrame(() => { this.frame = 0; this.draw(); }); }
  moved() {
    const v = this.view;
    v.r = this.within(v.r);
    const b = this.bounds, half = (this.h || 400) / 2 * v.r;
    if (b) { v.x = Math.min(Math.max(v.x, b[0]), b[2]); v.y = Math.min(Math.max(v.y, b[1]), b[3]); }
    else {                              // round the world as often as one likes; up and down to its ends
      v.x -= Math.round((v.x - HX) / AROUND) * AROUND;
      v.y = ENDS[1] - ENDS[0] < 2 * half ? (ENDS[0] + ENDS[1]) / 2 : Math.min(Math.max(v.y, ENDS[0] + half), ENDS[1] - half);
    }
    this.dirty = true; this.kick();
    clearTimeout(this.saveT); this.saveT = setTimeout(() => this.save(), 500);
  }
  // As close as it goes, and as far out: until the world is as wide as the map
  within(r) { return Math.min(Math.max(r, RES0), this.bounds ? 4096 : AROUND / Math.max(this.w || 360, 240)); }
  save() { try { localStorage.setItem(this.key, JSON.stringify(this.view)); } catch (e) { /* no storage here */ } }
  restore() {
    try { const v = JSON.parse(localStorage.getItem(this.key)); return v && isFinite(v.x) && isFinite(v.r) ? v : null; }
    catch (e) { return null; }
  }
  // Screen pixels (CSS) of a point on the map, and back
  at(x) { return (x - this.view.x) / this.view.r + this.w / 2; }
  // (what lies on the map: what is nearer the other way round the world is there)
  sx(x) { const d = x - this.view.x; return (Math.abs(d) > AROUND / 2 ? d - Math.round(d / AROUND) * AROUND : d) / this.view.r + this.w / 2; }
  sy(y) { return (this.view.y - y) / this.view.r + this.h / 2; }
  mx(px) { return this.view.x + (px - this.w / 2) * this.view.r; }
  my(py) { return this.view.y - (py - this.h / 2) * this.view.r; }

  draw() {
    if (!this.w) return;
    const ctx = this.ctx, v = this.view, d = this.dpr;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = this.c.nodata; ctx.fillRect(0, 0, this.cv.width, this.cv.height);
    if (this.base) {
      const z = Math.max(0, Math.min(ZMAX, Math.round(Math.log2(v.r / RES0)))), tr = RES0 * Math.pow(2, z), T = TILE * tr;
      const x0 = this.mx(0), x1 = this.mx(this.w), y0 = this.my(this.h), y1 = this.my(0);
      const want = [];
      for (let ty = Math.floor(y0 / T); ty <= Math.floor(y1 / T); ty++)
        for (let tx = Math.floor(x0 / T); tx <= Math.floor(x1 / T); tx++) want.push([tx, ty]);
      // Tiles not drawn yet: those of the next zoom out stand in, scaled, until they are
      for (const [tx, ty] of want) {
        const t = this.tiles.get(z + "/" + tx + "/" + ty);
        if (t && t.done) { this.blit(t, tx, ty, T); continue; }
        if (!t) this.ask(z, tx, ty);
        for (const dz of [1, 2, -1]) {
          const zz = z + dz;
          if (zz < 0 || zz > ZMAX) continue;
          const TT = TILE * RES0 * Math.pow(2, zz);
          const p = this.tiles.get(zz + "/" + Math.floor(tx * T / TT) + "/" + Math.floor(ty * T / TT));
          if (p && p.done) { ctx.save(); this.clipTo(tx, ty, T); this.blit(p, Math.floor(tx * T / TT), Math.floor(ty * T / TT), TT); ctx.restore(); break; }
        }
      }
      this.work(z, want);
    }
    if (this.pack) this.drawPack();
    // The radio's tracks and the stations' trails, then the map's marks and names over them (the stations' and the
    // waypoints' first), then the waypoints, the stations and the radio's position on top
    ctx.setTransform(d, 0, 0, d, 0, 0);
    this.tracks();
    this.trails();
    if (this.base || this.over.stations.length || this.pack) this.marks();
    this.pins();
    if (this.aim) this.cross();
    this.scale();
    this.dirty = false;
  }
  clipTo(tx, ty, T) {
    const ctx = this.ctx, d = this.dpr;
    const xa = Math.round(this.at(tx * T) * d), xb = Math.round(this.at((tx + 1) * T) * d);
    const ya = Math.round(this.sy((ty + 1) * T) * d), yb = Math.round(this.sy(ty * T) * d);
    ctx.beginPath(); ctx.rect(xa, ya, xb - xa, yb - ya); ctx.clip();
  }
  blit(t, tx, ty, T) {
    const d = this.dpr;
    const xa = Math.round(this.at(tx * T) * d), xb = Math.round(this.at((tx + 1) * T) * d);
    const ya = Math.round(this.sy((ty + 1) * T) * d), yb = Math.round(this.sy(ty * T) * d);
    this.ctx.drawImage(t.cv, xa, ya, xb - xa, yb - ya);
  }
  ask(z, tx, ty) {
    const key = z + "/" + tx + "/" + ty;
    this.tiles.set(key, { z, tx, ty, done: false, used: performance.now() });
    this.queue.push(key);
  }
  // Tiles drawn a few at a time, the ones in view first; old ones dropped past a hundred or so
  work(z, want) {
    const inView = new Set(want.map(([tx, ty]) => z + "/" + tx + "/" + ty));
    this.queue = this.queue.filter(k => {
      if (inView.has(k)) return true;
      const t = this.tiles.get(k);
      if (t && !t.done) this.tiles.delete(k);     // gone from view before it was drawn
      return false;
    });
    const t0 = performance.now(), later = [];
    let drawn = 0;
    while (this.queue.length && performance.now() - t0 < 14) {
      const key = this.queue.shift(), t = this.tiles.get(key);
      if (!t) continue;
      const u = this.under(t);
      if (u === null) { later.push(key); continue; }        // its part of the world is on its way: it calls
      this.render(t, u); drawn++;
    }
    const more = this.queue.length;
    this.queue.push(...later);
    const now = performance.now();
    for (const k of inView) { const t = this.tiles.get(k); if (t) t.used = now; }
    if (this.tiles.size > 120) {
      const old = [...this.tiles.entries()].filter(e => e[1].done).sort((a, b) => a[1].used - b[1].used);
      for (const [k] of old.slice(0, this.tiles.size - 100)) this.tiles.delete(k);
    }
    if (more || drawn) this.kick();
  }

  // What of the world goes under a tile: nothing (false) where the island's own map covers it, or the world's can't be had;
  // null: that isn't here yet
  under(t) {
    const r = RES0 * Math.pow(2, t.z), T = TILE * r, box = [t.tx * T, t.ty * T, (t.tx + 1) * T, (t.ty + 1) * T];
    if (performance.now() < WORLD.off || (r <= BARE && covers(this.base, box))) return false;
    if (!WORLD.at) { WORLD.load(this.worldUrl); return null; }
    const u = WORLD.under(box, r / this.tdpr);
    return WORLD.ready(u) ? u : null;
  }
  // --- A tile: the world, the water, the contour lines (the topo map's only), then the lines, as the radio draws them ---
  render(t, u) {
    const r = RES0 * Math.pow(2, t.z), T = TILE * r, d = this.tdpr, px = Math.round(TILE * d);
    const cv = t.cv || (t.cv = document.createElement("canvas"));
    cv.width = cv.height = px;
    const ctx = cv.getContext("2d"), k = d / r, X0 = t.tx * T, Y1 = (t.ty + 1) * T;
    const box = [X0, Y1 - T, X0 + T, Y1], pad = 30 * r;
    const near = b => b[2] >= box[0] - pad && b[0] <= box[2] + pad && b[3] >= box[1] - pad && b[1] <= box[3] + pad;
    if (u) WORLD.paint(ctx, px, box, u, this.look); else { ctx.fillStyle = this.c.nodata; ctx.fillRect(0, 0, px, px); }
    if (r > ALONE && u) { t.done = true; this.dirty = true; return; }
    ctx.setTransform(k, 0, 0, -k, -X0 * k, Y1 * k);
    const lc = lineClass(r), B = this.base;
    // The water: the region's outline is land, then the sea, the lakes and the wide rivers inside an odd number of
    // rings
    const rings = B.rings.filter(g => g.cls <= lc && near(g.box));
    const ringPath = list => {
      const p = new Path2D();
      for (const g of list) {
        p.moveTo(g.xy[0], g.xy[1]);
        for (let i = 2; i < g.xy.length; i += 2) p.lineTo(g.xy[i], g.xy[i + 1]);
        p.closePath();
      }
      return p;
    };
    const outline = rings.filter(g => g.outline);
    if (outline.length && !(u && r > BARE)) { ctx.fillStyle = this.c.land; ctx.fill(ringPath(outline), "nonzero"); }
    if (rings.length) { ctx.fillStyle = this.c.water; ctx.fill(ringPath(rings), "evenodd"); }
    if (u && outline.length) { ctx.strokeStyle = this.c.water; ctx.lineWidth = 1.6 * r; ctx.stroke(ringPath(outline)); }     // (its edge runs through the sea, and isn't seen there)
    // The contour lines, over the land and under everything else (not round the sea floor, whose map is bare, nor under
    // the photos, which cover them)
    const every = this.topo && !this.pack ? contourEvery(r) : 0;
    if (every) this.contourTile(ctx, box, r, every);
    // The lines
    const stroke = (kinds, maxCls, color, width, dash, cap) => {
      const p = new Path2D();
      let any = false;
      for (const l of B.lines) {
        if (!kinds.includes(l.kind) || l.cls > maxCls || !near(l.box)) continue;
        for (let s = 0; s < l.start.length; s++) {
          const a = l.start[s], b = s + 1 < l.start.length ? l.start[s + 1] : l.n;
          p.moveTo(l.xy[2 * a], l.xy[2 * a + 1]);
          for (let i = a + 1; i < b; i++) p.lineTo(l.xy[2 * i], l.xy[2 * i + 1]);
        }
        any = true;
      }
      if (!any) return;
      ctx.strokeStyle = color; ctx.lineWidth = width * r; ctx.setLineDash(dash ? dash.map(v => v * r) : []);
      ctx.lineCap = cap || "round"; ctx.lineJoin = "round";
      ctx.stroke(p);
    };
    stroke([BM.COAST, BM.LAKE], lc, this.c.shore, 0.8);
    stroke([BM.RIVER], Math.min(lc, 1), this.c.river, r < 100 ? 1.6 : 1.1);
    if (lc >= 2) stroke([BM.RIVER], 3, this.c.river, r < 20 ? 1.1 : 0.8);
    stroke([BM.ROAD], lc, this.c.road, 1.2, [4, 3], "butt");
    stroke([BM.HIGHWAY], lc, this.c.highway, r < 200 ? 1.8 : 1.2);
    stroke([BM.TRACK], Math.min(lc, 2), this.c.track, r < 50 ? 1.8 : 1.3, [3, 2.5], "butt");
    if (lc >= 3) stroke([BM.TRACK], 3, this.c.track, 1.2, [2, 2.5], "butt");
    ctx.setLineDash([]);
    t.done = true;
    this.dirty = true;
  }
  contourTile(ctx, box, r, every) {
    const tp = this.topo, bm = tp.blockM, fine = r <= 16;
    const bx0 = Math.floor((box[0] + OX - tp.west) / bm), bx1 = Math.floor((box[2] + OX - tp.west) / bm);
    const by0 = Math.floor((tp.north - (box[3] + OY)) / bm), by1 = Math.floor((tp.north - (box[1] + OY)) / bm);
    const lines = new Path2D(), index = new Path2D();
    const add = (p, seg) => { for (let i = 0; i < seg.length; i += 4) { p.moveTo(seg[i], seg[i + 1]); p.lineTo(seg[i + 2], seg[i + 3]); } };
    for (let by = Math.max(0, by0 - 1); by <= Math.min(tp.by - 1, by1); by++) {
      for (let bx = Math.max(0, bx0); bx <= Math.min(tp.bx - 1, bx1 + 1); bx++) {
        const blk = tp.block(bx, by);
        if (!blk) continue;
        for (const seg of this.blockContours(blk, every, fine)) { add(lines, seg.lines); add(index, seg.index); }
      }
    }
    ctx.lineCap = "round"; ctx.lineJoin = "round"; ctx.setLineDash([]);
    ctx.strokeStyle = this.c.contour; ctx.lineWidth = (r <= 4 ? 1.1 : 0.9) * r; ctx.stroke(lines);
    ctx.strokeStyle = this.c.index; ctx.lineWidth = (r <= 4 ? 1.6 : 1.3) * r; ctx.stroke(index);
  }
  // A block's contour lines at an interval: the fine tiles' where it has them (and fine is wanted), the base tile's
  // elsewhere; kept for the next tile that needs them
  blockContours(blk, every, fine) {
    const key = blk.by * this.topo.bx + blk.bx + ":" + every + ":" + (fine ? 1 : 0);
    let out = this.cont.get(key);
    if (out) return out;
    const tp = this.topo, x0 = tp.west + blk.bx * tp.blockM - OX, y0 = tp.north - blk.by * tp.blockM - OY;
    out = [];
    const mask = fine ? blk.mask : 0;
    const base = tp.tile(blk, -1);
    if (base) out.push(contours(base, T_BASE + 1, x0, y0, tp.cell, tp.step, every,
      mask ? (i, j) => (mask >> (3 * Math.floor(j / T_RATIO) + Math.floor(i / T_RATIO))) & 1 : null));
    for (let f = 0; f < 9 && mask; f++) {
      if (!((mask >> f) & 1)) continue;
      const h = tp.tile(blk, f);
      if (!h) continue;
      const fx = x0 + (f % 3) * T_FINE * tp.fineM, fy = y0 - Math.floor(f / 3) * T_FINE * tp.fineM;
      out.push(contours(h, T_FINE + 1, fx, fy, tp.fineM, tp.step, every, null));
    }
    if (this.cont.size > 3000) this.cont.clear();
    this.cont.set(key, out);
    return out;
  }

  // --- On top, every frame: the points' symbols, then their names where they fit (clear of each other, the symbols,
  // the buttons and the scale), the waypoints' names first ---
  marks() {
    const ctx = this.ctx, v = this.view, B = this.base, lc = lineClass(v.r), mc = markClass(v.r), W = this.w, H = this.h;
    const x0 = this.mx(-40), x1 = this.mx(W + 40), y0 = this.my(H + 20), y1 = this.my(-20);
    const cw = this.credit.offsetWidth + 12, ch = this.credit.offsetHeight + 8;
    const lw = this.layer ? this.layer.offsetWidth + 18 : 0;
    const placed = [[W - 64, 0, W, 250], [0, 0, lw, 62], [0, H - 36, 230, H], [W - cw, H - ch, W, H]];
    const free = (a, b, c, d) => {
      if (a < 2 || b < 2 || c > W - 2 || d > H - 2) return false;
      for (const p of placed) if (a < p[2] && c > p[0] && b < p[3] && d > p[1]) return false;
      return true;
    };
    const width = (text, font) => {
      const key = font + text;
      let w = this.widths.get(key);
      if (w === undefined) { ctx.font = font; w = ctx.measureText(text).width; this.widths.set(key, w); }
      return w;
    };
    let names = [];
    const name = (text, px, py, font, color, how, key) => names.push({ text, px, py, font, color, how, key });
    const inView = p => p.x >= x0 && p.x <= x1 && p.y >= y0 && p.y <= y1;
    // Each name in turn where it fits: beside its mark (a waypoint's to the right or left, a town's and a peak's
    // above or below, a hut's below or above)
    const tries = { side: [[8, 4, 0], [-8, 4, 1]], above: [[0, -7, 0.5], [0, 15, 0.5]], below: [[0, 15, 0.5], [0, -7, 0.5]],
      station: [[17, 4, 0], [-17, 4, 1], [0, -19, 0.5], [0, 28, 0.5]], pin: [[14, 4, 0], [-14, 4, 1], [0, -15, 0.5], [0, 25, 0.5]] };
    // Your own places: their pins are kept clear, and their names come before the map's own
    const mine = () => {
      const R = PLACE_R + 2, here = this.over.places.filter(inView);
      for (const p of here) placed.push([this.sx(p.x) - R, this.sy(p.y) - R, this.sx(p.x) + R, this.sy(p.y) + R]);
      for (const p of here) if (p.name) name(p.name, this.sx(p.x), this.sy(p.y), "700 12px system-ui, sans-serif", this.c.text, "pin");
    };
    // A name with a key tries where it was on the last frame first (last: key -> {i: which try, k: its turn}), and
    // where it goes now is kept (in now)
    const place = (last, now) => {
      ctx.lineJoin = "round";
      for (const n of names) {
        const w = width(n.text, n.font), tr = tries[n.how], had = last && n.key !== undefined && last.get(n.key);
        const order = (had ? [had.i] : []).concat([...tr.keys()].filter(i => !had || i !== had.i));
        for (const i of order) {
          const [dx, dy, c] = tr[i], x = n.px + dx - w * c, y = n.py + dy;
          if (!free(x - 2, y - 10, x + w + 2, y + 3)) continue;
          placed.push([x - 2, y - 10, x + w + 2, y + 3]);
          if (now && n.key !== undefined) now.set(n.key, { i, k: now.size });
          ctx.font = n.font; ctx.lineWidth = 3; ctx.strokeStyle = this.c.halo; ctx.strokeText(n.text, x, y);
          ctx.fillStyle = n.color; ctx.fillText(n.text, x, y);
          break;
        }
      }
      names = [];
    };
    // The map's own marks in view. With stations on it their places are kept first, so no station's name goes over
    // one (the GPS page's waypoint names may: they come first there)
    const shows = p => (p.kind === BM.TOWN ? p.cls <= lc : p.cls <= mc) && inView(p) && !this.underSea(p);
    const pts = B && this.view.r <= NAMED ? B.points.filter(shows) : [];
    const box = p => [this.sx(p.x) - 5, this.sy(p.y) - 5, this.sx(p.x) + 5, this.sy(p.y) + 5];
    if (this.over.stations.length) for (const p of pts) placed.push(box(p));
    // The stations' names first, each beside its picture, none over another's. Where two want the same room, which
    // gets it doesn't follow the list's order (the one heard last first, so it changes as they're heard again, and
    // the names swapped and blinked): the one picked first, the faded last, those named on the last frame before the
    // rest, as they were then, the rest by name. Each tries its last frame's place first, so names stay where they
    // are while they fit, panning and zooming too
    const st = this.over.stations.filter(s => { const px = this.sx(s.x), py = this.sy(s.y);
      return px > -20 && py > -20 && px < W + 20 && py < H + 20; });
    for (const s of st) placed.push([this.sx(s.x) - 13, this.sy(s.y) - 13, this.sx(s.x) + 13, this.sy(s.y) + 13]);
    if (this.over.fix) { const fx = this.sx(this.over.fix[0]), fy = this.sy(this.over.fix[1]); placed.push([fx - 10, fy - 10, fx + 10, fy + 10]); }
    const last = this.named || new Map(), named = new Map(), turn = s => (last.get(s.id) || { k: Infinity }).k;
    st.sort((a, b) => (b.id === this.over.sel) - (a.id === this.over.sel) || (a.faded ? 1 : 0) - (b.faded ? 1 : 0) ||
      turn(a) - turn(b) || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    for (const s of st) name(s.name, this.sx(s.x), this.sy(s.y), "600 12px system-ui, sans-serif", s.faded ? this.c.dim : this.c.text, "station", s.id);
    place(last, named);
    this.named = named;
    if (!B) { mine(); place(); if (this.seaOn) this.seaNames(placed, width); return; }
    // The radio's waypoints' names next, and your own places': they may cover the map's own marks
    for (const w of this.over.waypoints) {
      if (!inView(w)) continue;
      placed.push([this.sx(w.x) - 6, this.sy(w.y) - 6, this.sx(w.x) + 6, this.sy(w.y) + 6]);
      if (w.name) name(w.name, this.sx(w.x), this.sy(w.y), "600 12px system-ui, sans-serif", this.c.wpt, "side");
    }
    mine();
    place();
    if (this.seaOn) this.seaNames(placed, width);
    ctx.lineWidth = 1.4;
    for (const p of pts) {
      const px = this.sx(p.x), py = this.sy(p.y);
      if (!this.over.stations.length) placed.push(box(p));
      if (p.kind === BM.TOWN) {
        ctx.strokeStyle = this.c.town; ctx.beginPath(); ctx.arc(px, py, p.cls === 0 ? 4 : 3, 0, 7); ctx.stroke();
        name(p.name, px, py, (p.cls <= 1 ? "600 13px" : "12px") + " system-ui, sans-serif", this.c.town, "above");
      } else if (p.kind === BM.PEAK) {
        ctx.fillStyle = this.c.peak; ctx.beginPath(); ctx.moveTo(px, py - 4); ctx.lineTo(px + 4, py + 3); ctx.lineTo(px - 4, py + 3); ctx.fill();
        name(p.name ? p.name + " " + p.h : String(p.h), px, py, "11px system-ui, sans-serif", this.c.peak, "above");
      } else if (p.kind === BM.HUT) {
        ctx.fillStyle = this.c.hut; ctx.beginPath();
        ctx.moveTo(px - 4, py + 3); ctx.lineTo(px - 4, py - 1); ctx.lineTo(px, py - 5); ctx.lineTo(px + 4, py - 1); ctx.lineTo(px + 4, py + 3);
        ctx.closePath(); ctx.fill();
        name(p.name, px, py, "11px system-ui, sans-serif", this.c.hut, "below");
      }
    }
    place();
    // The spot heights where theirs fit: a dot and the height beside it, dim. They go with the contour lines
    if (mc >= 2 && !this.pack) {
      const font = "10px system-ui, sans-serif";
      ctx.font = font;
      for (const sp of B.spots) {
        if (sp.cls > mc || !inView(sp)) continue;
        const px = this.sx(sp.x), py = this.sy(sp.y), t = String(sp.h), w = width(t, font);
        if (!free(px - 2, py - 8, px + 6 + w, py + 5)) continue;
        placed.push([px - 2, py - 8, px + 6 + w, py + 5]);
        ctx.fillStyle = this.c.dim; ctx.fillRect(px - 1.5, py - 1.5, 3, 3);
        ctx.lineWidth = 3; ctx.strokeStyle = this.c.halo; ctx.strokeText(t, px + 4, py + 4); ctx.fillText(t, px + 4, py + 4);
      }
    }
  }
  // Where on the screen a name of this size is held, and how (held() in main/names.c on the T-Deck is the same): by where
  // the topo map had it (0), by as far off on the other side of its own place (1), or by that place (2). null: that isn't
  // on the map, nor as good as, with most of the name
  held(n, { w, h }, by) {
    let x = this.sx(n.x), y = this.sy(n.y), from = "";
    if (by < 2) {
      const x0 = x, y0 = y;
      if (!n.side || (by && !OTHER[n.side])) return null;       // it had it nowhere, or over its place
      x = this.sx(n.hx); y = this.sy(n.hy); from = n.side;
      if (by) {
        from = OTHER[from];
        if (from === "<" || from === ">") x = 2 * x0 - x; else y = 2 * y0 - y;
      }
    }
    // how far off the map that may be: to the left, the right, up and down
    const off = n.kind === "p" || (by === 2 && n.side) ? [0, 0, 0, 0] : from === "<" ? [0, w / 5, h / 2, h / 2] :
      from === ">" ? [w / 5, 0, h / 2, h / 2] : from === "^" ? [w / 3, w / 3, 0, h / 3] :
      from === "v" ? [w / 3, w / 3, h / 3, 0] : [w / 3, w / 3, h / 2, h / 2];
    return x >= -off[0] && x <= this.w + off[1] && y >= -off[2] && y <= this.h + off[3] ? { px: x, py: y, from, by } : null;
  }
  // The sea floor's names (names.txt) that show at this zoom, over its tiles: a cross on a rock or a reef and its name
  // beside it, a bay's or an island's where the topo map had it, or over its middle, or a little off that, in from the
  // edge of the map; the most important first, none over another or over what is placed already, in smaller letters where
  // that makes room. From zoom 13 in no rock's cross is covered; further out it gives way
  seaNames(placed, width) {
    const ctx = this.ctx, z = SeaFloor.level(this.view.r, ungrid(this.view.x, this.view.y)[0]), W = this.w, H = this.h;
    const all = z >= ALL_ROCKS, here = [];
    if (this.spotsZ !== z) { this.spots = new Map(); this.spotsZ = z; }       // where each went last: tried first
    const meets = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];
    const size = (n, small) => {
      const big = !small && (n.kind === "x" ? z >= 13 : n.rank <= 1 || z >= 16), px = big ? 14 : 12;
      const font = "600 " + px + "px system-ui, sans-serif";
      return { font, px, w: Math.max(...n.lines.map(t => width(t, font))), h: n.lines.length * (px + 2) };
    };
    for (const n of SEA.names) {
      if (z < n.z0 || z > n.z1) continue;
      // where the topo map had it; or, with that off the map, the other side of its place, or over a big island
      const s = size(n), at = this.held(n, s, 0) || this.held(n, s, 1) || this.held(n, s, 2);
      if (!at) continue;
      here.push({ n, s, ...at, cross: n.kind === "p" ? [at.px - 5, at.py - 5, at.px + 5, at.py + 5] : null });
      if (here.length === SEA_NAMES) break;
    }
    const rocks = all ? here.filter(p => p.cross).map(p => p.cross) : [], draw = [], given = placed.slice();
    // Room for a name by where it is held, the best spot first: in its letters, in the smaller ones, and an area closed to
    // fishing after that over the rocks too
    const fits = p => {
      const spots = this.spots.get(p.n) || [0, 0, 0], last = spots[p.by];
      const order = [last].concat(BY_ROCK.map((_, i) => i).filter(i => i !== last));
      p.shut = false;                                   // the best spot for it is what was there first: a button, the scale
      for (const pass of p.n.kind === "x" ? [0, 1, 2] : [0, 1]) {
        p.s = size(p.n, pass > 0);
        const { w, h } = p.s;
        for (const i of order) {
          let x, y, side = 0;
          if (p.cross) {
            const [dx, dy] = BY_ROCK[i], g = dx && dy ? 4 : 7;
            side = -dx;
            x = dx > 0 ? p.px + g : dx < 0 ? p.px - g - w : p.px - w / 2;
            y = dy > 0 ? p.py + g : dy < 0 ? p.py - g - h : p.py - h / 2;
          } else {
            const at = p.from;
            if (at === "<" || at === ">") {
              side = at === "<" ? 1 : -1;
              x = p.px - (side > 0 ? w : 0) - side * BESIDE[i][0] * w / 4; y = p.py - h / 2 + BESIDE[i][1] * h / 4;
            } else if (at === "^" || at === "v") {
              x = p.px - w / 2 + ALONG[i][0] * w / 4;
              y = at === "v" ? p.py + ALONG[i][1] * h / 4 : p.py - h - ALONG[i][1] * h / 4;
            } else { x = p.px - w / 2 + ON_AREA[i][0] * w / 4; y = p.py - h / 2 + ON_AREA[i][1] * h / 4; }
            x = Math.max(4, Math.min(W - w - 4, x)); y = Math.max(4, Math.min(H - h - 4, y));
          }
          const b = [x - 2, y - 1, x + w + 2, y + h + 1];
          if (i === 0) p.shut = given.some(q => meets(b, q));
          if (b[0] < 0 || b[1] < 0 || b[2] > W || b[3] > H || placed.some(q => meets(b, q))) continue;
          if (pass < 2 && rocks.some(q => q !== p.cross && meets(b, q))) continue;
          placed.push(b); spots[p.by] = i; this.spots.set(p.n, spots);
          p.at = { x, y, side };
          return true;
        }
      }
      return false;
    };
    for (const p of here) {
      if (p.cross && !all) {
        if (placed.some(b => meets(p.cross, b))) continue;
        rocks.push(p.cross);
      }
      draw.push(p);
      // no room where the topo map had it, for the map's own buttons: the other side of its place. It isn't sent there by
      // other names, for in a crowd it would be too far off
      if (!fits(p) && !p.by && p.shut) {
        const at = this.held(p.n, size(p.n), 1);
        if (at) fits(Object.assign(p, at));
      }
      if (p.cross && !all) placed.push(p.cross);
    }
    for (const c of rocks) placed.push(c);
    ctx.lineJoin = "round"; ctx.textBaseline = "alphabetic";
    const o = SEA.other;                                // the names' colours on a dark map
    for (const p of draw.reverse()) {                   // the most important last, on top
      if (p.cross) for (const [color, a, b] of [[o ? o.halo : "#fff", 5.5, 2.8], [o ? o.ink : "#000", 4, 1.2]]) {
        ctx.fillStyle = color;
        ctx.fillRect(p.px - a, p.py - b, 2 * a, 2 * b); ctx.fillRect(p.px - b, p.py - a, 2 * b, 2 * a);
      }
      if (!p.at) continue;
      const { font, px, w } = p.s;
      ctx.font = font; ctx.strokeStyle = o ? o.halo : "#fff"; ctx.lineWidth = 4;
      ctx.fillStyle = p.n.kind === "w" ? (o ? o.water : "#003896") : p.n.kind === "x" ? (o ? o.closed : "#be1010") : o ? o.ink : "#000";
      const rows = p.n.lines.map((t, i) => {
        const room = w - width(t, font);
        return [t, p.at.x + (p.at.side < 0 ? 0 : p.at.side > 0 ? room : room / 2), p.at.y + i * (px + 2) + px * 0.86];
      });
      ctx.font = font;                                  // (measuring a line for the first time may have changed it)
      for (const [t, x, y] of rows) ctx.strokeText(t, x, y);
      for (const [t, x, y] of rows) ctx.fillText(t, x, y);
    }
  }
  // The radio's tracks
  tracks() {
    const ctx = this.ctx;
    for (const t of this.over.tracks) {
      ctx.beginPath();
      for (let i = 0; i < t.xy.length / 2; i++) {
        const x = this.sx(t.xy[2 * i]), y = this.sy(t.xy[2 * i + 1]);
        if (i === 0 || t.brk[i]) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.lineCap = "round"; ctx.lineJoin = "round";
      ctx.strokeStyle = "rgba(0,0,0,0.55)"; ctx.lineWidth = 5.5; ctx.stroke();
      ctx.strokeStyle = this.c.trk; ctx.lineWidth = 3; ctx.stroke();
      if (t.xy.length >= 2) {
        const end = t.xy.length - 2;
        for (const [i, c] of [[0, "#5cd65c"], [end, "#ff3b3b"]]) {
          ctx.beginPath(); ctx.arc(this.sx(t.xy[i]), this.sy(t.xy[i + 1]), 5, 0, 7);
          ctx.fillStyle = c; ctx.fill(); ctx.lineWidth = 2; ctx.strokeStyle = "#0b0f12"; ctx.stroke();
        }
      }
    }
  }
  // The stations' trails: where each has been in the time shown, dashed, in its colour
  trails() {
    const ctx = this.ctx;
    ctx.lineCap = "round"; ctx.lineJoin = "round";
    for (const s of this.over.stations) {
      const n = s.xy.length / 2;
      if (!n || (n === 1 && Math.hypot(s.xy[0] - s.x, s.xy[1] - s.y) < 1)) continue;
      ctx.beginPath();
      for (let i = 0; i < n; i++) {
        const X = this.sx(s.xy[2 * i]), Y = this.sy(s.xy[2 * i + 1]);
        if (i) ctx.lineTo(X, Y); else ctx.moveTo(X, Y);
      }
      ctx.lineTo(this.sx(s.x), this.sy(s.y));
      ctx.globalAlpha = s.faded ? 0.45 : 0.9;
      ctx.strokeStyle = "rgba(0,0,0,0.6)"; ctx.lineWidth = 4.5; ctx.stroke();
      ctx.setLineDash([6, 4]); ctx.strokeStyle = s.color; ctx.lineWidth = 2.2; ctx.stroke(); ctx.setLineDash([]);
      ctx.globalAlpha = 1;
    }
  }
  // A station's picture: a dark disc ringed in its colour (how it was heard), its symbol's picture (or code) in it, an
  // overlay's letter on a tag, an arrow the way it's going, a white ring when it's the one picked
  station(s) {
    const ctx = this.ctx, px = this.sx(s.x), py = this.sy(s.y);
    if (px < -30 || py < -30 || px > this.w + 30 || py > this.h + 30) return;
    ctx.globalAlpha = s.faded ? 0.6 : 1;
    if (s.course) {
      const a = (s.course - 90) * Math.PI / 180, pt = (r, da) => [px + Math.cos(a + da) * r, py + Math.sin(a + da) * r];
      ctx.beginPath(); ctx.moveTo(...pt(21, 0)); ctx.lineTo(...pt(12, -0.5)); ctx.lineTo(...pt(12, 0.5)); ctx.closePath();
      ctx.fillStyle = s.color; ctx.fill(); ctx.lineWidth = 1; ctx.strokeStyle = "rgba(0,0,0,0.7)"; ctx.stroke();
    }
    ctx.beginPath(); ctx.arc(px, py, 12, 0, 7); ctx.fillStyle = "rgba(14,19,23,0.93)"; ctx.fill();
    ctx.lineWidth = 2.5; ctx.strokeStyle = s.color; ctx.stroke();
    if (s.id === this.over.sel) { ctx.beginPath(); ctx.arc(px, py, 16.5, 0, 7); ctx.lineWidth = 2.5; ctx.strokeStyle = "#fff"; ctx.stroke(); }
    ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillStyle = "#fff";
    if (s.icon) { ctx.font = '14px system-ui, "Apple Color Emoji", "Noto Color Emoji", sans-serif'; ctx.fillText(s.icon, px, py + 1); }
    else { ctx.font = "700 12px system-ui, sans-serif"; ctx.fillText(s.code || "•", px, py + 0.5); }
    if (s.overlay) {
      ctx.beginPath(); ctx.arc(px + 9, py + 9, 6.5, 0, 7); ctx.fillStyle = "#fff"; ctx.fill();
      ctx.font = "800 9px system-ui, sans-serif"; ctx.fillStyle = "#0b0f12"; ctx.fillText(s.overlay, px + 9, py + 9.5);
    }
    ctx.textAlign = "start"; ctx.textBaseline = "alphabetic"; ctx.globalAlpha = 1;
  }
  // The one nearest a point on the screen, within a finger's reach: a station, or null
  stationAt(px, py) {
    let best = null, d0 = 24;
    for (const s of this.over.stations) {     // the nearest; of two as near, the one drawn over the other
      const d = Math.hypot(this.sx(s.x) - px, this.sy(s.y) - py);
      if (d < d0 || (best && d === d0)) { d0 = d; best = s; }
    }
    return best;
  }
  // A place's pin: a disc in its kind's colour, ringed in white with a dark edge, a white picture of the kind in it;
  // the one that is open has a ring round it
  placeMark(px, py, kind, open) {
    const ctx = this.ctx, R = PLACE_R;
    if (open) { ctx.beginPath(); ctx.arc(px, py, R + 5, 0, 7); ctx.lineWidth = 3; ctx.strokeStyle = "#fff"; ctx.stroke();
      ctx.lineWidth = 1; ctx.strokeStyle = "rgba(0,0,0,0.7)"; ctx.beginPath(); ctx.arc(px, py, R + 7, 0, 7); ctx.stroke(); }
    ctx.beginPath(); ctx.arc(px, py, R + 1.5, 0, 7); ctx.fillStyle = "rgba(0,0,0,0.55)"; ctx.fill();
    ctx.beginPath(); ctx.arc(px, py, R, 0, 7); ctx.fillStyle = PLACE[kind] || PLACE.spot; ctx.fill();
    ctx.lineWidth = 1.6; ctx.strokeStyle = "#fff"; ctx.stroke();
    ctx.fillStyle = "#fff"; ctx.strokeStyle = "#fff"; ctx.lineWidth = 1.6; ctx.lineCap = "round"; ctx.lineJoin = "round";
    ctx.beginPath();
    if (kind === "fish") {              // a fish, swimming left
      ctx.ellipse(px - 1.5, py, 4.6, 2.7, 0, 0, 7); ctx.moveTo(px + 2.2, py); ctx.lineTo(px + 6.2, py - 3.2); ctx.lineTo(px + 6.2, py + 3.2);
      ctx.closePath(); ctx.fill();
    } else if (kind === "dive") {       // the diver's flag on white: red, a white band from its top corner
      const fw = 6.4, fh = 4.6;
      ctx.fillStyle = "#d92b2b"; ctx.fillRect(px - fw, py - fh, 2 * fw, 2 * fh);
      ctx.save(); ctx.beginPath(); ctx.rect(px - fw, py - fh, 2 * fw, 2 * fh); ctx.clip();
      ctx.beginPath(); ctx.moveTo(px - fw - 1.4, py - fh + 1.4); ctx.lineTo(px - fw + 1.4, py - fh - 1.4);
      ctx.lineTo(px + fw + 1.4, py + fh - 1.4); ctx.lineTo(px + fw - 1.4, py + fh + 1.4);
      ctx.closePath(); ctx.fillStyle = "#fff"; ctx.fill(); ctx.restore();
    } else if (kind === "rock") {       // a rock standing out of the water
      ctx.moveTo(px - 5.6, py + 3.8); ctx.lineTo(px - 1.6, py - 4.6); ctx.lineTo(px + 1, py - 0.6); ctx.lineTo(px + 2.6, py - 2.4); ctx.lineTo(px + 5.6, py + 3.8);
      ctx.closePath(); ctx.fill();
    } else if (kind === "anchor") {
      ctx.moveTo(px, py - 3.4); ctx.lineTo(px, py + 5); ctx.moveTo(px - 2.6, py - 1.4); ctx.lineTo(px + 2.6, py - 1.4);
      ctx.moveTo(px - 5, py + 1.4); ctx.quadraticCurveTo(px - 4.4, py + 5.2, px, py + 5.2); ctx.quadraticCurveTo(px + 4.4, py + 5.2, px + 5, py + 1.4);
      ctx.stroke(); ctx.beginPath(); ctx.arc(px, py - 4.8, 1.5, 0, 7); ctx.lineWidth = 1.3; ctx.stroke();
    } else if (kind === "camp") {       // a tent
      ctx.moveTo(px - 6, py + 4.4); ctx.lineTo(px, py - 5); ctx.lineTo(px + 6, py + 4.4); ctx.closePath(); ctx.fill();
      ctx.beginPath(); ctx.moveTo(px - 1.8, py + 4.6); ctx.lineTo(px, py + 0.6); ctx.lineTo(px + 1.8, py + 4.6); ctx.closePath();
      ctx.fillStyle = PLACE.camp; ctx.fill();
    } else if (kind === "hazard") {     // !
      ctx.fillStyle = "#ffd23f"; ctx.moveTo(px - 1.5, py - 5.6); ctx.lineTo(px + 1.5, py - 5.6); ctx.lineTo(px + 0.9, py + 1.6); ctx.lineTo(px - 0.9, py + 1.6);
      ctx.closePath(); ctx.fill(); ctx.beginPath(); ctx.arc(px, py + 4.4, 1.4, 0, 7); ctx.fill();
    } else { ctx.arc(px, py, 3, 0, 7); ctx.fill(); }
    ctx.lineCap = "butt"; ctx.lineJoin = "miter";
  }
  // The same pin as a picture for the page (its list of places, the kinds to pick from)
  static placeIcon(kind) {
    const c = document.createElement("canvas"), d = Math.min(window.devicePixelRatio || 1, 3), S = 2 * PLACE_R + 6;
    c.width = c.height = Math.round(S * d); c.style.width = c.style.height = S + "px"; c.className = "tm-pin";
    const ctx = c.getContext("2d");
    ctx.scale(d, d);
    TropoMap.prototype.placeMark.call({ ctx }, S / 2, S / 2, kind, false);
    return c;
  }
  // The radio's waypoints, your own places (the one that is open on top), the stations (the one picked on top) and the
  // radio's position
  pins() {
    const ctx = this.ctx;
    for (const w of this.over.waypoints) {
      ctx.beginPath(); ctx.arc(this.sx(w.x), this.sy(w.y), 4.5, 0, 7);
      ctx.fillStyle = this.c.wpt; ctx.fill(); ctx.lineWidth = 1.5; ctx.strokeStyle = "#0b0f12"; ctx.stroke();
    }
    const open = this.over.place, seen = p => { const px = this.sx(p.x), py = this.sy(p.y);
      return px > -30 && py > -30 && px < this.w + 30 && py < this.h + 30; };
    for (const p of this.over.places) if (p.id !== open && seen(p)) this.placeMark(this.sx(p.x), this.sy(p.y), p.kind, false);
    for (const p of this.over.places) if (p.id === open && seen(p)) this.placeMark(this.sx(p.x), this.sy(p.y), p.kind, true);
    const sel = this.over.sel;
    for (const s of this.over.stations) if (s.id !== sel) this.station(s);
    for (const s of this.over.stations) if (s.id === sel) this.station(s);
    if (this.over.fix) {
      const [x, y] = this.over.fix, px = this.sx(x), py = this.sy(y);
      ctx.beginPath(); ctx.arc(px, py, 11, 0, 7); ctx.fillStyle = "rgba(77,163,255,0.22)"; ctx.fill();
      ctx.beginPath(); ctx.arc(px, py, 6, 0, 7); ctx.fillStyle = this.c.fix; ctx.fill();
      ctx.lineWidth = 2.5; ctx.strokeStyle = "#fff"; ctx.stroke();
    }
  }
  scale() {
    const ctx = this.ctx, r = this.view.r, g = r * meters(this.view.x, this.view.y);        // (on the ground, in the middle of the map)
    const nice = [5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000, 1000000, 2000000, 5000000];
    const m = nice.find(n => n / g >= 60) || 5000000, px = m / g, x = 12, y = this.h - 14;
    ctx.lineWidth = 4; ctx.strokeStyle = this.c.halo; ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + px, y); ctx.stroke();
    ctx.lineWidth = 2; ctx.strokeStyle = this.c.text; ctx.stroke();
    ctx.font = "600 11px system-ui, sans-serif"; ctx.lineWidth = 3; ctx.strokeStyle = this.c.halo;
    const txt = m >= 1000 ? m / 1000 + " km" : m + " m";
    ctx.strokeText(txt, x, y - 6); ctx.fillStyle = this.c.text; ctx.fillText(txt, x, y - 6);
    const every = this.topo && !this.pack ? contourEvery(Math.pow(2, Math.round(Math.log2(r / RES0))) * RES0) : 0;
    if (every || this.seaOn) {
      const c = this.seaOn ? "depths in metres" : "contours every " + every + " m";
      const at = x + ctx.measureText(txt).width + 8;
      ctx.font = "11px system-ui, sans-serif";
      ctx.strokeText(c, at, y - 6); ctx.fillStyle = this.c.dim; ctx.fillText(c, at, y - 6);
    }
  }

  // --- Hands: drag, pinch, scroll, double-tap; the buttons ---
  bind() {
    const cv = this.cv;
    cv.style.touchAction = "none";
    for (const ev of ["gesturestart", "gesturechange"]) this.el.addEventListener(ev, e => e.preventDefault());
    const pos = e => { const b = cv.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top]; };
    let last = null, tap = null, press = null, hold = 0, other = null;
    // A finger held still on the map is a place to be (onHold), or on a place of your own that place (onPlace): told
    // once, and that press is then no tap and no drag. A mouse's other button does the same (a mouse's own button
    // held is the start of a drag, and nothing else)
    const holdAt = (px, py) => {
      clearTimeout(hold); hold = 0; press = null; tap = null; last = null; this.ptrs.clear();
      const mine = this.opts.onPlace && this.placeAt(px, py);
      if (mine) this.opts.onPlace(mine.id);
      else if (this.opts.onHold) this.opts.onHold(this.whereAt(px, py));
    };
    const held = () => { hold = 0; if (press && this.ptrs.size === 1 && !this.aim) holdAt(press.x, press.y); };
    const pinch = () => {
      const p = [...this.ptrs.values()];
      if (p.length < 2) return null;
      return { x: (p[0][0] + p[1][0]) / 2, y: (p[0][1] + p[1][1]) / 2, d: Math.hypot(p[0][0] - p[1][0], p[0][1] - p[1][1]) };
    };
    cv.addEventListener("pointerdown", e => {
      cv.setPointerCapture(e.pointerId);
      if (e.pointerType === "mouse") cv.style.cursor = "grabbing";
      this.ptrs.set(e.pointerId, pos(e));
      last = pinch() || { x: pos(e)[0], y: pos(e)[1], d: 0 };
      const now = performance.now(), [px, py] = pos(e);
      other = e.button === 2 ? { x: px, y: py } : null;
      press = this.ptrs.size === 1 ? { id: e.pointerId, t: now, x: px, y: py, other: !!other } : null;
      if (this.ptrs.size === 1 && !other && tap && now - tap.t < 320 && Math.hypot(px - tap.x, py - tap.y) < 30) {
        this.zoomAt(px, py, 0.5); tap = null; press = null;
      } else if (this.ptrs.size === 1 && !other) tap = { t: now, x: px, y: py };
      clearTimeout(hold); hold = 0;
      if (press && !other && e.pointerType !== "mouse" && (this.opts.onHold || this.opts.onPlace)) hold = setTimeout(held, HOLD_MS);
    });
    // The browser's own menu: a mouse's other button (where it comes as the button goes down, and where it comes as it
    // is let go: not after a drag with it), or a finger held where the phone has a menu for that (it is still: a
    // finger that moved is no press any more)
    cv.addEventListener("contextmenu", e => {
      if (!this.opts.onHold && !this.opts.onPlace) return;
      e.preventDefault();
      const [px, py] = pos(e), still = other ? Math.hypot(px - other.x, py - other.y) <= 8 : !!press;
      other = null;
      if (still && !this.aim) holdAt(px, py);
    });
    cv.addEventListener("pointermove", e => {
      if (!this.ptrs.has(e.pointerId)) {
        // A mouse over the map: a hand over a station that can be picked
        if (e.pointerType === "mouse" && (this.opts.onPick || this.opts.onPlace)) {
          const [px, py] = pos(e);
          cv.style.cursor = (this.opts.onPlace && this.placeAt(px, py)) || (this.opts.onPick && this.stationAt(px, py)) ? "pointer" : "";
        }
        return;
      }
      this.ptrs.set(e.pointerId, pos(e));
      if (press && Math.hypot(pos(e)[0] - press.x, pos(e)[1] - press.y) > 8) press = null;
      if (!press) { clearTimeout(hold); hold = 0; }
      const now = pinch() || { x: pos(e)[0], y: pos(e)[1], d: 0 };
      if (last) {
        const v = this.view;
        if (now.d && last.d) {
          const k = last.d / now.d, mx = this.mx(last.x), my = this.my(last.y);
          v.r *= k;
          v.x = mx - (now.x - this.w / 2) * v.r; v.y = my + (now.y - this.h / 2) * v.r;
        } else {
          v.x -= (now.x - last.x) * v.r; v.y += (now.y - last.y) * v.r;
        }
        if (Math.hypot(now.x - last.x, now.y - last.y) > 2) tap = tap && Math.hypot(now.x - tap.x, now.y - tap.y) < 30 ? tap : null;
        this.moved();
      }
      last = now;
    });
    const up = e => {
      clearTimeout(hold); hold = 0;
      if (e.type === "pointerup" && press && press.id === e.pointerId && !press.other && performance.now() - press.t < 500 && !this.aim) {
        // a tap: on a place of your own first (it opens), then on a station
        const mine = this.opts.onPlace && this.placeAt(press.x, press.y);
        if (mine) { tap = null; this.opts.onPlace(mine.id); }
        else if (this.opts.onPick) { const s = this.stationAt(press.x, press.y); this.opts.onPick(s ? s.id : null); }
      }
      press = null;
      this.ptrs.delete(e.pointerId);
      if (e.pointerType === "mouse") cv.style.cursor = "";
      last = pinch() || (this.ptrs.size ? { x: [...this.ptrs.values()][0][0], y: [...this.ptrs.values()][0][1], d: 0 } : null);
    };
    cv.addEventListener("pointerup", up);
    cv.addEventListener("pointercancel", up);
    cv.addEventListener("wheel", e => {
      e.preventDefault();
      const [px, py] = pos(e);
      this.zoomAt(px, py, Math.exp(e.deltaY * (e.deltaMode === 1 ? 0.05 : 0.0025)));
    }, { passive: false });
    this.layer.addEventListener("click", () => this.openLayers(this.menu.hidden));
    this.menu.addEventListener("click", e => { const b = e.target.closest("[data-layer]"); if (b) this.pickLayer(b.dataset.layer); });
    // The menu closes at a touch anywhere else, and at Esc (which then closes nothing more)
    document.addEventListener("pointerdown", e => { if (!this.menu.hidden && !e.target.closest(".tm-layers")) this.openLayers(false); });
    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && !this.menu.hidden) { this.openLayers(false); e.stopImmediatePropagation(); }
    }, true);
    this.el.querySelector(".tm-btns").addEventListener("click", e => {
      const a = e.target.closest("button");
      if (!a) return;
      if (a.dataset.a === "in") this.zoomAt(this.w / 2, this.h / 2, 0.5);
      else if (a.dataset.a === "out") this.zoomAt(this.w / 2, this.h / 2, 2);
      else if (a.dataset.a === "me") {
        if (this.over.fix) this.center(this.over.fix[0], this.over.fix[1], Math.min(this.view.r, 8));
        else if (!this.fit() && this.opts.onNoFix) this.opts.onNoFix();
      } else if (a.dataset.a === "full") {
        const on = this.el.classList.toggle("tm-full");
        a.textContent = on ? "✕" : "⤢";
        document.body.classList.toggle("tm-noscroll", on);
        this.resize();
      } else if (a.dataset.a === "aim" && this.opts.onAim) this.opts.onAim();
    });
    this.el.querySelector(".tm-aim").addEventListener("click", e => {
      const a = e.target.closest("button");
      if (a && this.aim) this.aim(a.dataset.a === "aim-ok");
    });
  }
  zoomAt(px, py, k) {
    const v = this.view, mx = this.mx(px), my = this.my(py);
    v.r = this.within(v.r * k);
    v.x = mx - (px - this.w / 2) * v.r; v.y = my + (py - this.h / 2) * v.r;
    this.moved();
  }
}

// A map's colours and its layer, the topo map, until setLayer()
Object.assign(TropoMap.prototype, { c: COL, look: LOOKS.dark(COL), layerId: "topo", pack: null, seaOn: false });
TropoMap.lib = { gridOn, meters, AROUND, World, WORLD, LOOKS, BARE, ALONE, NAMED, covers, grid, ungrid, walkBasemap, readBasemap, Topo, decodeTile, contours, OX, OY, Pack, SeaFloor, SEA, AERIAL,
  PACKS, tileX, tileY, tileLon, tileLat, PLACE };
root.TropoMap = TropoMap;
if (typeof module !== "undefined") module.exports = TropoMap;
})(typeof window !== "undefined" ? window : globalThis);
