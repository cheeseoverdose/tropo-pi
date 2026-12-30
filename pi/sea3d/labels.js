// labels.js - the names and numbers over the 3D sea floor (index.html), on a canvas of their own above the picture:
// names on a stalk over their place, spot depths on the sea floor, the most important first where there isn't room for
// all, none under a button or on another, none for a place behind a hill.
//
// To keep up with a finger, each is written once, into a sheet that is copied from after that; and while the map moves,
// which of them show is worked out a few times a second, and those that do move with their places in between. None of
// them hops or blinks: a name with something in its way slides along beside it, one that shows already has the first
// call on its room, and they come and go over a tenth of a second.
"use strict";
const FONT = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';

// Text written once, white or coloured with a dark edge: get() says where on which sheet it is
class Sheets {
  constructor(d) {
    this.d = d; // the screen's dots to a point
    this.side = 1024;
    this.sheets = [];
    this.at = new Map();
    this.pen = document.createElement("canvas").getContext("2d");
  }
  wide(text, size, weight) {
    this.pen.font = `${weight} ${size}px ${FONT}`;
    return this.pen.measureText(text).width;
  }
  // parts: [{text, size, weight, colour, x: from the left, y: its foot, from the top}], w x h points in all.
  // -> {c: the sheet, x, y, w, h: in its dots}
  get(key, parts, w, h) {
    let s = this.at.get(key);
    if (s) return s;
    const d = this.d, a = Math.ceil(w * d), b = Math.ceil(h * d);
    let q = this.sheets[this.sheets.length - 1];
    if (q && q.x + a > this.side) {
      q.x = 0;
      q.y += q.tall;
      q.tall = 0;
    }
    if (!q || q.y + b > this.side) {
      const c = document.createElement("canvas");
      c.width = c.height = this.side;
      q = { c, pen: c.getContext("2d"), x: 0, y: 0, tall: 0 };
      this.sheets.push(q);
    }
    const p = q.pen;
    p.setTransform(d, 0, 0, d, q.x, q.y);
    p.lineJoin = "round";
    p.lineWidth = 3.6;
    p.strokeStyle = PAL.ink2.edge;
    for (const ink of [false, true]) {
      for (const t of parts) {
        p.font = `${t.weight} ${t.size}px ${FONT}`;
        p.fillStyle = t.colour;
        if (ink) p.fillText(t.text, t.x, t.y);
        else p.strokeText(t.text, t.x, t.y);
      }
    }
    s = { c: q.c, x: q.x, y: q.y, w: a, h: b };
    this.at.set(key, s);
    q.x += a;
    q.tall = Math.max(q.tall, b);
    return s;
  }
}

class Labels {
  // How each kind of name looks: its colour, size and weight. i an island, w water, a a point, h a hill, l a lake,
  // r a reef, s a small thing, x no fishing, p a pinnacle
  static LOOK = { i: ["text", 15, 600], w: ["water", 14, 500], a: ["text", 13, 500], h: ["text", 13, 500],
    l: ["water", 13, 500], r: ["text", 14, 700], s: ["small", 12, 400], x: ["closed", 14, 700],
    p: ["text", 13, 700], t: ["text", 13, 600] };
  // How far off each rank of them still shows, metres (a name can have its own: far)
  static NEAR = [40000, 9000, 6500, 2600];

  constructor(canvas, view) {
    this.cv = canvas;
    this.v = view;
    this.pen = canvas.getContext("2d");
    this.names = []; // {name, second, x, y, kind, rank, main: the island's own, known, stands}
    this.spots = []; // {x, y, d, rank, whole: told in whole metres}, in order of rank
    this.pins = []; // your own points: {id, name, kind, x, y, open: its card shows}
    this.mark = null; // draws a pin: (pen, x, y, kind, open) (places.js)
    this.shown = []; // the names and pins on the screen: {n, p: where its place is, x, y: where a tap on it lands}
    this.laid = [];
    // How each of them looks just now, by its name or depth: {q: as laid, to, at: how far to one side it belongs, and
    // is, g: its height, lit: 0 to 1, out: it is on its way out}
    this.live = new Map();
    this.fixed = []; // the boxes nothing may be written on, but for those of the names themselves
    this.again = null; // asks for one more picture of the names alone, while any of them is still on its way
    this.calm = typeof matchMedia === "function" ? matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
    this.when = 0;
    this.last = 0;
    this.most = 150; // spot depths at once
  }
  size(w, h, d) {
    this.w = w;
    this.h = h;
    const a = Math.round(w * d), b = Math.round(h * d);
    if (this.cv.width !== a) this.cv.width = a;
    if (this.cv.height !== b) this.cv.height = b;
    if (!this.ink || this.ink.d !== d) {
      this.ink = new Sheets(d);
      this.live.clear();
    }
    this.when = 0;
  }
  // A place's height, as well as it's known so far
  height(n) {
    const v = this.v;
    if (n.sure && !v.missing && n.g !== undefined) return n.g;
    const r = v.land.at(n.x + SCENE.cx, n.y + SCENE.cy);
    n.g = r ? r.h : SCENE.open ? 0 : null; // (over sea nobody has sounded, a name sits on the water)
    n.sure = !!r && r.cell <= 4;
    return n.g;
  }
  // Other colours (shaders.js: setColours): everything written so far is written again
  recolour() {
    if (this.ink) this.ink = new Sheets(this.ink.d);
    this.plus = null;
    this.when = 0;
  }
  // Some ground has come: the heights are looked up again
  stale() {
    for (const n of [...this.names, ...this.pins]) n.sure = false;
    this.when = 0;
  }
  // Every picture: names, spots: whether they show; taken: the boxes nothing may be written on, [x0, y0, x1, y1], asked
  // for only when it matters; moving: the map is on the move; same: the picture under them is the one before's
  draw({ names, spots, taken, moving, same }) {
    const now = performance.now(), pen = this.pen, v = this.v, Z = v.stretch, d = this.ink.d;
    const since = now - this.last, dt = since > 100 ? 16 : since, still = !this.again || this.calm.matches;
    const ease = still ? 1 : 1 - Math.exp(-dt / 55), fade = still ? 1 : dt / 120;
    this.last = now;
    if (!this.when || !same && (!moving || now - this.when > 130)) {
      this.lay(names, spots, taken(), moving ? now : Infinity);
      this.when = now;
    }
    pen.setTransform(1, 0, 0, 1, 0, 0);
    pen.clearRect(0, 0, this.cv.width, this.cv.height);
    this.shown = [];
    let busy = false;
    const snap = q => moving ? q : Math.round(q); // sharp once it's still
    for (const [key, s] of this.live) {
      const q = s.q;
      s.g += (q.g - s.g) * ease;
      const p = v.project(q.x, q.y, s.g * Z);
      if (p[2] <= 0) {
        this.live.delete(key);
        continue;
      }
      let gone = s.out, to = s.to;
      if (moving && q.most) { // between one look at them all and the next: clear of the buttons and the screen's edges
        const top = p[1] - q.up - q.tall + 1;
        to = this.room(this.fixed, p[0], q.half - 3, top, top + q.tall - 1, q.most, s.to, s.to);
        if (to === null) {
          gone = true;
          to = s.to;
        }
      }
      s.lit = Math.max(0, Math.min(1, s.lit + (gone ? -fade : fade)));
      if (!s.lit && s.out) {
        this.live.delete(key);
        continue;
      }
      s.at += (to - s.at) * ease;
      if (Math.abs(to - s.at) < 0.3) s.at = to;
      if (s.at !== to || s.lit !== (gone ? 0 : 1) || Math.abs(q.g - s.g) > 0.05) busy = true;
      if (!s.lit) continue;
      pen.globalAlpha = s.lit;
      if (q.stalk) {
        const bend = q.most ? Math.max(-q.wide / 2, Math.min(q.wide / 2, s.at)) * 0.5 : q.foot;
        const from = [(p[0] + bend) * d, (p[1] - q.up + 2) * d];
        for (const [wide, colour] of [[3, PAL.ink2.stalk[0]], [1.2, PAL.ink2.stalk[1]]]) {
          pen.lineWidth = wide * d;
          pen.strokeStyle = colour;
          pen.beginPath();
          pen.moveTo(...from);
          pen.lineTo(p[0] * d, p[1] * d);
          pen.stroke();
        }
      }
      if (q.pin) {
        pen.fillStyle = PAL.ink2.dot;
        pen.beginPath();
        pen.arc(p[0] * d, p[1] * d, 2.2 * d, 0, 7);
        pen.fill();
      }
      const c = q.s, x = p[0] + s.at + q.dx;
      pen.drawImage(c.c, c.x, c.y, c.w, c.h, snap(x * d), snap((p[1] + q.dy) * d), c.w, c.h);
      if (q.n && !gone) this.shown.push({ n: q.n, p, x: x + c.w / d / 2, y: p[1] - (q.pin ? q.up : q.up / 2) });
    }
    pen.globalAlpha = 1;
    if (busy && this.again) this.again();
  }
  // How far to one side of its place a name sits: as near over it as there is room, or null where there is none within
  // `most`. x: its place; half: half its width; was: the side it is on now, which it doesn't change for a trifle; aim:
  // where it would sit if it could
  room(boxes, x, half, top, foot, most, was, aim = 0) {
    const lo = Math.max(-most, half + 1 - x), hi = Math.min(most, this.w - half - 1 - x), cuts = [];
    if (lo > hi) return null;
    for (const q of boxes) {
      if (top >= q[3] || foot <= q[1]) continue;
      const a = q[0] - half - x, b = q[2] + half - x;
      if (b > lo && a < hi) cuts.push([a, b]);
    }
    let best = null, least = Infinity;
    const at = s => {
      const far = Math.abs(s - aim) + (s * was < 0 ? 30 : 0);
      if (s < lo || s > hi || far >= least || cuts.some(q => s > q[0] && s < q[1])) return;
      best = s;
      least = far;
    };
    at(Math.max(lo, Math.min(hi, aim)));
    for (const q of cuts) {
      at(q[0]);
      at(q[1]);
    }
    return best;
  }
  // Which of them show, and where each sits by its place. now: the time while the map moves, when one that has just gone
  // stays away for half a second, or it would blink
  lay(names, spots, boxes, now) {
    const v = this.v, W = this.w, H = this.h, Z = v.stretch, out = this.laid = [], live = this.live;
    const on = key => { // it shows now, and isn't on its way out
      const s = live.get(key);
      return s && !s.out ? s : null;
    };
    const free = (a, b, c, d, less = 0) => {
      for (const q of boxes) if (a + less < q[2] && c - less > q[0] && b + less < q[3] && d - less > q[1]) return false;
      boxes.push([a, b, c, d]);
      return true;
    };
    this.fixed = boxes.slice();
    const mine = this.layPins(boxes, free, on), seen = [];
    if (names) {
      for (const n of this.names) {
        if (n.shown && !n.shown() || n.away > now && !on(n)) continue;
        const g = this.height(n);
        if (g === null) continue;
        const p = v.project(n.x, n.y, g * Z), k = on(n) ? 1.06 : 1;
        if (n.main && p[2] < 3800) continue;
        if (n.far && v.cam.dist < 6000) continue; // (the towns of the rough map round it: only from far enough off to see them)
        // (nor where the ground under it has faded away)
        if (p[2] <= 0 || p[2] > k * Math.min(n.far || Labels.NEAR[n.rank], 1.2 * v.far)) continue;
        if (p[0] < -40 || p[0] > W + 40 || p[1] < -10 || p[1] > H + 40) continue;
        seen.push([n, p, g]);
      }
    }
    seen.sort((a, b) => a[0].rank - b[0].rank || (b[0].known || 0) - (a[0].known || 0) ||
      (on(b[0]) ? 1 : 0) - (on(a[0]) ? 1 : 0) || (b[0].stands || 0) - (a[0].stands || 0) || a[1][2] - b[1][2]);
    for (const [n, p, g] of seen) {
      if (n.kind === "+") { // a rock: a cross on it
        if (!v.seen(n.x, n.y, g * Z + 2, on(n) ? 2 : 1)) continue;
        out.push({ key: n, x: n.x, y: n.y, g, s: this.cross(), dx: -7, dy: -7, up: 0, n: null });
        continue;
      }
      const [hue, small, weight] = Labels.LOOK[n.kind] || Labels.LOOK.a, big = n.kind === "i" && n.rank === 0, colour = PAL.ink2[hue];
      const size = big ? 18 : small, size2 = n.kind === "p" ? 13.5 : 12.5, weight2 = n.kind === "p" ? 600 : 400;
      const flat = n.kind === "w" || n.kind === "x", up = flat ? 0 : big ? 34 : 17;
      if (!n.wide) {
        n.wide1 = this.ink.wide(n.name, size, weight);
        n.wide2 = n.second ? this.ink.wide(n.second, size2, weight2) : 0;
        n.wide = Math.max(n.wide1, n.wide2);
      }
      const wide = n.wide, tall = size + (n.second ? 15 : 0), y = p[1] - up;
      if (y - tall < 2 || p[0] < -20 || p[0] > W + 20) continue;
      const was = on(n), less = was ? 3 : 0, half = wide / 2 + 4;
      if (!n.main && !v.seen(n.x, n.y, g * Z + 3, was ? 2 : 1)) continue;
      // straight above it, or as far to one side as something in the way makes it; all of it on the screen
      const most = flat ? 0 : wide * 0.55 + 6;
      let side;
      if (flat) {
        side = Math.max(half + 1, Math.min(W - half - 1, p[0])) - p[0];
        if (Math.abs(side) >= 40 || !free(p[0] + side - half, y - tall - 2, p[0] + side + half, y + 3, less)) continue;
      } else {
        side = this.room(boxes, p[0], half - less, y - tall - 2 + less, y + 3 - less, most, was ? was.to : 0);
        if (side === null) continue;
        boxes.push([p[0] + side - half, y - tall - 2, p[0] + side + half, y + 3]);
      }
      const w = wide + 8, h = tall + 10, foot = n.second ? h - 19 : h - 5;
      const parts = [{ text: n.name, size, weight, colour, x: (w - n.wide1) / 2, y: foot }];
      const two = { text: n.second, size: size2, weight: weight2, colour, x: (w - n.wide2) / 2, y: h - 5 };
      if (n.second) parts.push(two);
      const s = this.ink.get(n.kind + n.rank + n.name + "/" + (n.second || ""), parts, w, h);
      out.push({ key: n, x: n.x, y: n.y, g, s, side, dx: -w / 2, dy: -up - 1 - (h - 5), up, stalk: up > 0, foot: 0,
        wide, half, tall, most, n });
    }
    if (spots) this.laySpots(free, out, on, now);
    out.push(...mine);
    this.keep(out);
  }
  // Your own points: all their pins, on stalks, the names of those there's room for; over everything else, and kept
  // clear of by it
  layPins(boxes, free, on) {
    const v = this.v, W = this.w, H = this.h, Z = v.stretch, R = 10, UP = 27, out = [], here = [];
    for (const n of this.pins) {
      const g = this.height(n) || 0, p = v.project(n.x, n.y, g * Z);
      if (p[2] <= 0 || p[0] < -30 || p[0] > W + 30 || p[1] < -10 || p[1] > H + UP + 20) continue;
      if (n.open || v.seen(n.x, n.y, g * Z + 3)) here.push([n, p, g]);
    }
    // the nearer over the further, the open one over them all
    here.sort((a, b) => (a[0].open ? 1 : 0) - (b[0].open ? 1 : 0) || b[1][2] - a[1][2]);
    for (const [n, p, g] of here) {
      const s = this.pin(n.kind, n.open), half = s.w / this.ink.d / 2;
      out.push({ key: n, x: n.x, y: n.y, g, s, dx: -half, dy: -UP - half, up: UP, stalk: true, foot: 0, pin: true, n });
      boxes.push([p[0] - R - 3, p[1] - UP - R - 3, p[0] + R + 3, p[1] - UP + R + 3]);
    }
    for (const [n, p, g] of here.slice().reverse()) {
      if (!n.name) continue;
      const wide = this.ink.wide(n.name, 13, 700), y = p[1] - UP, r = R + (n.open ? 7 : 0), was = on("mine/" + n.id);
      const spots = [[r + 6, 5], [-r - 6 - wide, 5], [-wide / 2, -r - 7], [-wide / 2, r + 16]].map((q, i) => [...q, i]);
      if (was) spots.unshift(spots[was.q.spot]); // where it is now, while there's room for it there
      for (const [dx, dy, spot] of spots) {
        const x = p[0] + dx;
        if (x < 2 || x + wide > W - 2 || y + dy < 14) continue;
        if (!free(x - 3, y + dy - 13, x + wide + 3, y + dy + 4, was ? 3 : 0)) continue;
        const s = this.ink.get("mine/" + n.name, [{ text: n.name, size: 13, weight: 700, colour: PAL.ink2.text, x: 4, y: 17 }],
          wide + 8, 23);
        out.push({ key: "mine/" + n.id, x: n.x, y: n.y, g, s, dx: dx - 4, dy: dy - UP - 17, up: 0, spot, n: null });
        break;
      }
    }
    return out;
  }
  pin(kind, open) {
    const d = this.ink.d, key = kind + (open ? "+" : "") + d;
    if (!this.drawn) this.drawn = new Map();
    if (this.drawn.has(key)) return this.drawn.get(key);
    const c = document.createElement("canvas"), pen = c.getContext("2d"), side = Math.ceil(38 * d);
    c.width = c.height = side;
    pen.scale(d, d);
    if (this.mark) this.mark(pen, 19, 19, kind, !!open);
    const s = { c, x: 0, y: 0, w: side, h: side };
    this.drawn.set(key, s);
    return s;
  }
  // What has been laid, against what shows now: which are new, which go, and which only move. Those that go are drawn
  // first, under the rest
  keep(out) {
    const was = this.live, live = this.live = new Map(), stay = new Set(out.map(q => q.key));
    for (const [key, s] of was) {
      if (stay.has(key)) continue;
      if (!s.out && typeof key === "object") key.away = performance.now() + 500;
      s.out = true;
      live.set(key, s);
    }
    for (const q of out) {
      const s = was.get(q.key), to = q.side || 0;
      if (s && !s.lit) s.at = to;
      live.set(q.key, s ? Object.assign(s, { q, to, out: false }) : { q, to, at: to, g: q.g, lit: 0, out: false });
    }
  }
  laySpots(free, out, on, now) {
    const v = this.v, W = this.w, H = this.h, Z = v.stretch, k = H / (2 * v.ty), high = v.cam.dist;
    let left = this.most;
    for (const s of this.spots) {
      const size = 1024 >> s.rank; // each is the shallowest of a square this many metres across
      // (they are in order of rank: none closer together than this fits)
      if (left <= 0 || size * k / Math.max(1, high * 0.35) < 62) break;
      const p = v.project(s.x, s.y, -s.d * Z);
      const was = !!on(s);
      if (!was && s.away > now) continue;
      if (p[2] <= 0 || size * k / p[2] < (was ? 57 : 62)) continue;
      if (p[0] < 4 || p[0] > W - 4 || p[1] < 8 || p[1] > H - 4) continue;
      const whole = String(Math.floor(s.d + 1e-6));
      // (one from satellite photos is good to a metre or two: whole metres)
      const tenth = s.whole || s.d >= 31 ? "" : String(Math.floor((s.d * 10 + 1e-6) % 10));
      const wide = whole.length * 7.4 + (tenth ? 5.6 : 0);
      if (!free(p[0] - wide / 2 - 5, p[1] - 8, p[0] + wide / 2 + 5, p[1] + 8, was ? 3 : 0)) continue;
      if (!v.seen(s.x, s.y, -s.d * Z + 1.5, was ? 2 : 1)) continue;
      left--;
      const colour = PAL.ink2.spot, parts = [{ text: whole, size: 13, weight: 500, colour, x: 4, y: 15 }];
      if (tenth) parts.push({ text: tenth, size: 10, weight: 500, colour, x: 4.5 + whole.length * 7.4, y: 18 });
      const ink = this.ink.get("." + whole + "." + tenth, parts, wide + 10, 23);
      out.push({ key: s, x: s.x, y: s.y, g: -s.d, s: ink, dx: -wide / 2 - 4, dy: -10.5, up: 0, n: null });
    }
  }
  cross() {
    const d = this.ink.d;
    if (this.plus && this.plus.d === d) return this.plus;
    const c = document.createElement("canvas"), pen = c.getContext("2d");
    c.width = c.height = Math.ceil(14 * d);
    pen.scale(d, d);
    for (const [wide, colour] of [[3.4, PAL.ink2.cross[0]], [1.5, PAL.ink2.cross[1]]]) {
      pen.lineWidth = wide;
      pen.strokeStyle = colour;
      pen.beginPath();
      pen.moveTo(3, 7);
      pen.lineTo(11, 7);
      pen.moveTo(7, 3);
      pen.lineTo(7, 11);
      pen.stroke();
    }
    return this.plus = { c, d, x: 0, y: 0, w: c.width, h: c.height };
  }
}
