// terrain.js - the surface of the 3D sea floor (index.html): squares of 512 x 512 cells at six sizes of cell (1 to
// 32 m), fetched from the Pi as they come into view, read by reader.js and drawn by the phone's graphics chip
// (view.js). Heights are metres above chart datum everywhere; only the picture is stretched.
//
// A square, once here: h its heights as surveyed (every number shown comes from these) and k what each cell is; and for
// the picture even (h with the noise evened out) and lean (which way each cell faces), let go once the graphics chip
// has them, and of each of its sixteen parts mm (the lowest and highest), holes, and off (how far coarser meshes stray)
"use strict";
// The south-west corner of it all and its side, on the survey's grid; and the middle that everything is drawn from
const SCENE = { x: 425984, y: 5865472, side: 16384, cx: 433900, cy: 5873000 };
const CELLS = 512, EDGE = 6, SIDE = CELLS + 1 + 2 * EDGE, NONE = 65535;
let LEVELS = 6; // how many sizes of cell there are: 1 m to 32 m, unless the map says otherwise
// A height is n * STEP - OFFSET, by level; but a square that goes deeper or higher than its level's numbers reach counts as the 32 m
// ones do (Terrain.index), as the sea does by White Island
let STEP = [0.01, 0.01, 0.01, 0.02, 0.02, 0.02], OFFSET = [299, 299, 299, 600, 600, 600];
// How far in from the map's corner, east and north, the place is that its squares' names count from: it grew to the west
// and the south once, and nothing it had changed its name for that. So a name can have numbers under nought in it
let FROM_ = 0;
const nameShift = l => Math.floor(FROM_ / (CELLS << l));
// A map of more than Mayor Island's own 16 km says where it lies, how big it is and how its coarser squares count their
// heights (about.json: world), before anything is made. top: its highest ground; open: it has sea nobody has sounded, and
// land that is only a rough shape, round what was surveyed
function setWorld(w) {
  if (!w) return;
  Object.assign(SCENE, { x: w.x, y: w.y, side: w.side, cx: w.cx, cy: w.cy, top: w.top || 360, open: true });
  FROM_ = w.from || 0;
  LEVELS = w.levels;
  STEP = w.step;
  OFFSET = w.offset;
}
const KIND = { SHIP: 1, LASER: 2, LAND: 3, CLOSED: 4, GUESS: 5, GRID: 6, ISLET: 7, LAKE: 8, ROUGH: 9, SWATH: 10, OCEAN: 11,
  BARE: 251, BLANK: 252, LANE: 254 };
// What a cell is, whatever covers it: White Island has kinds of its own for bare ash (12), the crater's floor (13), pale ground (14) and the crater's lake (15)
// ... and ship sonar with a depth every 20 m is a kind of its own (254, LANE), past the highest bush
// ... and round it all is a plain map of the North Island, to stand in until there is better: land whose height isn't
// known (251, BARE) and sea whose depth isn't (252, BLANK). What they have for a height is for the picture alone
const unknown = k => k === KIND.BARE || k === KIND.BLANK;
const plainKind = k => k === KIND.LANE || unknown(k) ? k : k === 15 ? KIND.LAKE : k >= 12 ? KIND.LAND : k;
const inMetres = k => k === KIND.SWATH || k === KIND.LANE; // ships' sonar that is good to a metre or two: told in whole metres
const estimated = k => k === KIND.GRID || k === KIND.OCEAN; // run in between old soundings, not a survey: told in whole metres, its lines broken

// Has the squares' files read: by two workers, or on the page itself in a browser too old for that
class Reader {
  constructor() {
    this.jobs = new Map();
    this.n = 0;
    this.old = typeof DecompressionStream === "undefined";
    this.workers = this.old ? [] : [0, 1].map(() => this.worker());
  }
  worker() {
    const w = new Worker(window.SEA3D_READER || "/3d/reader.js");
    w.onmessage = e => {
      const j = this.jobs.get(e.data.id);
      this.jobs.delete(e.data.id);
      if (!j) return;
      if (e.data.bad) j[1](new Error(e.data.bad));
      else j[0](e.data.r);
    };
    w.onerror = e => {
      for (const j of this.jobs.values()) j[1](new Error("the reader stopped: " + e.message));
      this.jobs.clear();
    };
    return w;
  }
  async read(buf, { l: level, step, zero }) {
    if (this.old) {
      const im = await createImageBitmap(new Blob([buf], { type: "image/png" })), c = document.createElement("canvas");
      c.width = im.width;
      c.height = im.height;
      const g = c.getContext("2d", { willReadFrequently: true });
      g.drawImage(im, 0, 0);
      const d = g.getImageData(0, 0, c.width, c.height).data, p = new Uint8Array(d.length / 4);
      for (let i = 0; i < p.length; i++) p[i] = d[4 * i];
      return SquareReader.heights(p, level, step, zero);
    }
    return new Promise((ok, no) => {
      const id = ++this.n;
      this.jobs.set(id, [ok, no]);
      this.workers[id % this.workers.length].postMessage({ id, buf, level, step, zero }, [buf]);
    });
  }
}

class Terrain {
  constructor(gl, url, onChange) {
    this.gl = gl;
    this.url = url;
    this.onChange = onChange;
    this.reader = new Reader();
    this.tiles = [];
    // each level's squares by row and column, for looking a height up fast: {i, j: the first column and row there is,
    // w, h: how many, t: the squares}
    this.grid = STEP.map(() => ({ i: 0, j: 0, w: 0, h: 0, t: [] }));
    this.queue = new Map();
    this.going = 0;
    this.frame = 0;
    this.failed = 0; // squares that didn't come, one after another
    this.got = 0;
    this.spare = 99; // how many squares may still go to the graphics chip in this picture
    const phone = Math.min(screen.width, screen.height) < 600;
    this.keep = phone ? 56 : 210; // squares kept at once: a phone has less room
    // The finest level drawn. The 1 m squares are the island's (the ship's depths are every 2 m): a phone's picture of
    // it does with 2 m, for a map that moves more smoothly. A tap still reads the finest there is
    this.finest = phone ? 1 : 0;
    this.size = 0; // how many there are
  }
  // rows: [level, column, row from the south, lowest, highest]
  index(rows) {
    this.grid.forEach((g, l) => {
      const q = rows.filter(r => r[0] === l), most = k => q.reduce((a, r) => Math.max(a, r[k]), -Infinity);
      const least = k => q.reduce((a, r) => Math.min(a, r[k]), Infinity);
      if (!q.length) return;
      g.i = least(1) + nameShift(l);
      g.j = least(2) + nameShift(l);
      g.w = most(1) - least(1) + 1;
      g.h = most(2) - least(2) + 1;
      g.t = new Array(g.w * g.h).fill(null);
    });
    for (const [l, ni, nj, lo, hi] of rows) {
      const cell = 1 << l, side = CELLS * cell, key = l + "_" + ni + "_" + nj; // (its name)
      const i = ni + nameShift(l), j = nj + nameShift(l); // ... and where it is
      const x = SCENE.x + i * side, y = SCENE.y + j * side;
      const own = lo >= -OFFSET[l] && hi <= 65534 * STEP[l] - OFFSET[l] ? l : 5, step = STEP[own], zero = OFFSET[own];
      const t = { key, l, i, j, cell, side, x, y, lo, hi, step, zero, h: null, k: null, used: 0 };
      this.tiles.push(t);
      const g = this.grid[l];
      g.t[(j - g.j) * g.w + i - g.i] = t;
    }
    this.size = this.tiles.length;
  }
  tile(l, i, j) {
    const g = this.grid[l], a = i - g.i, b = j - g.j;
    return a >= 0 && b >= 0 && a < g.w && b < g.h ? g.t[b * g.w + a] : null;
  }
  // The square of a level that a place is on, if there is one
  under(l, x, y) {
    const s = CELLS << l;
    return this.tile(l, Math.floor((x - SCENE.x) / s), Math.floor((y - SCENE.y) / s));
  }
  want(t, order) {
    if (t.h || t.busy || t.later > performance.now()) return;
    const o = this.queue.get(t);
    if (o === undefined || order < o) this.queue.set(t, order);
  }
  pump() {
    if (!this.queue.size || this.going >= 6) return;
    for (const [t] of [...this.queue].sort((a, b) => a[1] - b[1])) {
      if (this.going >= 6) break;
      this.queue.delete(t);
      this.fetch(t);
    }
    this.queue.clear(); // what is still wanted is asked for again with the next picture
  }
  async fetch(t) {
    if (t.h) return t;
    if (t.busy) return t.busy;
    this.going++;
    t.busy = (async () => {
      const stop = new AbortController(), late = setTimeout(() => stop.abort(), 25000);
      try {
        const r = await fetch(this.url + t.key + ".png", { signal: stop.signal });
        if (!r.ok) throw new Error(t.key + ": " + r.status);
        const buf = await r.arrayBuffer();
        clearTimeout(late);
        Object.assign(t, await this.reader.read(buf, t));
        t.tries = 0;
        this.got++;
        this.failed = 0;
      } catch (e) { // out of the Wi-Fi's reach, or the Pi restarting: asked for again, less and less often
        clearTimeout(late);
        t.tries = (t.tries || 0) + 1;
        this.failed++;
        console.warn(e);
        const wait = Math.min(15000, 600 * 2 ** (t.tries - 1));
        t.later = performance.now() + wait;
        setTimeout(() => this.onChange(t), wait + 50);
      }
      this.going--;
      t.busy = null;
      this.onChange(t);
      return t;
    })();
    return t.busy;
  }
  // Whether a square can be drawn: it's on the graphics chip, or may go there now. A few to a picture while the map
  // moves, since each holds the picture up
  ready(t) {
    if (!t || !t.h) return false;
    if (!t.on && this.spare > 0) {
      this.spare--;
      this.upload(t);
    }
    return !!t.on;
  }
  // To the graphics chip: its even heights, what it is, and how it leans (run together between cells by the chip)
  upload(t) {
    const gl = this.gl;
    const make = (fmt, f, type, data, how) => {
      const x = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, x);
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texImage2D(gl.TEXTURE_2D, 0, fmt, SIDE, SIDE, 0, f, type, data);
      for (const p of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, p, how);
      for (const p of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, p, gl.CLAMP_TO_EDGE);
      return x;
    };
    t.on = [make(gl.R16UI, gl.RED_INTEGER, gl.UNSIGNED_SHORT, t.even, gl.NEAREST),
      make(gl.R8UI, gl.RED_INTEGER, gl.UNSIGNED_BYTE, t.k, gl.NEAREST),
      make(gl.RGBA8, gl.RGBA, gl.UNSIGNED_BYTE, t.lean, gl.LINEAR)];
    t.even = t.lean = null;
  }
  // (gone: the chip's memory went with the page's picture, so there's nothing there to delete)
  drop(t, gone) {
    if (t.on && !gone) for (const x of t.on) this.gl.deleteTexture(x);
    t.on = t.h = t.k = t.even = t.lean = null;
  }
  tidy() {
    const have = this.tiles.filter(t => t.h && t.l < LEVELS - 2);
    if (have.length <= this.keep) return;
    have.sort((a, b) => a.used - b.used);
    for (const t of have.slice(0, have.length - this.keep)) if (t.used < this.frame - 2) this.drop(t);
  }
  // The height at a place, from the finest square that is here (or no finer than a level): {h, kind, cell}, or null
  // where nothing has been measured
  at(x, y, finest = 0) {
    for (let l = finest; l < LEVELS; l++) {
      const t = this.under(l, x, y);
      if (!t || !t.h) continue;
      const fx = (x - t.x) / t.cell + EDGE, fy = (t.y + t.side - y) / t.cell + EDGE;
      const i = Math.floor(fx), j = Math.floor(fy), u = fx - i, v = fy - j, p = j * SIDE + i;
      const a = t.h[p], b = t.h[p + 1], c = t.h[p + SIDE], d = t.h[p + SIDE + 1];
      if (a === NONE || b === NONE || c === NONE || d === NONE) { // the edge of what was measured: the nearest that was
        let near = -1, most = 0;
        for (const [q, w] of [[p, (1 - u) * (1 - v)], [p + 1, u * (1 - v)], [p + SIDE, (1 - u) * v], [p + SIDE + 1, u * v]]) {
          if (t.h[q] !== NONE && w >= most) [near, most] = [q, w];
        }
        if (near < 0) continue;
        return { h: t.h[near] * t.step - t.zero, ...this.kindOf(t.k[near]), cell: t.cell };
      }
      const h = ((a * (1 - u) + b * u) * (1 - v) + (c * (1 - u) + d * u) * v) * t.step - t.zero;
      return { h, ...this.kindOf(t.k[Math.round(fy) * SIDE + Math.round(fx)]), cell: t.cell };
    }
    return null;
  }
  // On land the kind has the height of the bush in it as well: 16, and a fifth of a metre a step
  kindOf(k) { return { kind: plainKind(k), bush: k >= 16 && k < KIND.BARE ? (k - 16) * 0.2 : 0 }; }
  // The same once the finest square there is has come
  async sure(x, y) {
    for (let l = 0; l < LEVELS; l++) {
      const t = this.under(l, x, y);
      if (!t) continue;
      if (!t.h) await this.fetch(t);
      const r = this.at(x, y, l);
      if (r) return r;
    }
    return this.at(x, y);
  }
  // The finest squares under a place kept at hand however far off the view is: where the radio is, whose depth has to
  // be the best there is. Those not here yet are asked for
  hold(x, y) {
    for (let l = 0; l < LEVELS; l++) {
      const t = this.under(l, x, y);
      if (!t) continue;
      t.used = this.frame;
      if (!t.h && !t.busy && !(t.later > performance.now())) this.fetch(t);
      if (l > 0 && t.h) return; // the one at 1 m has holes, over the deeper water; the next has none that matter
    }
  }
}
